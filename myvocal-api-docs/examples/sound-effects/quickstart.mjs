#!/usr/bin/env node
/**
 * MyVocal Sound Effects quickstart (Node.js 18+, no dependencies).
 *
 * Each run creates one sound effect with a new Idempotency-Key, polls that task,
 * and saves the MP3. No quote is required. If the create response is lost, the
 * same key is used to read the original task. The create request is not sent again.
 *
 * Exit codes: 0 = MP3 saved; 1 = API or media error; 2 = wait expired.
 */

import { randomBytes } from "node:crypto";
import { mkdirSync, renameSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const PREFIX = "/sound_clone/api/v1/sound-effects";

function envNumber(name) {
  const raw = process.env[name];
  if (raw == null || raw === "") return undefined;
  return JSON.parse(raw);
}

function buildBody() {
  const body = { text: process.env.MYVOCAL_TEXT || "Soft rain on a window, no voices." };
  const duration = envNumber("MYVOCAL_DURATION_SECONDS");
  if (duration !== undefined) body.durationSeconds = duration;
  if (process.env.MYVOCAL_LOOP) body.loop = process.env.MYVOCAL_LOOP.toLowerCase() === "true";
  const influence = envNumber("MYVOCAL_PROMPT_INFLUENCE");
  if (influence !== undefined) body.promptInfluence = influence;
  return body;
}

const config = {
  base: (process.env.MYVOCAL_API_BASE_URL || "https://api.myvocal.ai").replace(/\/$/, ""),
  apiKey: process.env.MYVOCAL_API_KEY || "",
  output: process.env.MYVOCAL_OUTPUT_DIR || ".",
  maxWait: Number(process.env.MYVOCAL_MAX_WAIT_SECONDS || "180"),
  poll: Number(process.env.MYVOCAL_POLL_SECONDS || "2"),
  timeout: Number(process.env.MYVOCAL_REQUEST_TIMEOUT || "30") * 1000,
};

function fail(message, code = 1) {
  console.error(message);
  process.exit(code);
}

if (!config.apiKey) fail("MYVOCAL_API_KEY is required");
mkdirSync(config.output, { recursive: true });
const audioPath = join(config.output, "sound-effect.mp3");

async function call(method, path, payload, idempotencyKey) {
  const headers = { accessKey: config.apiKey, Accept: "application/json, audio/mpeg" };
  if (payload !== undefined) headers["Content-Type"] = "application/json";
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  let response;
  try {
    response = await fetch(config.base + path, {
      method,
      headers,
      body: payload === undefined ? undefined : JSON.stringify(payload),
      signal: AbortSignal.timeout(config.timeout),
    });
  } catch (failure) {
    throw new Error("request failed: " + failure.message);
  }
  if (response.status < 200 || response.status >= 300) {
    throw new Error("HTTP " + response.status);
  }
  const parsed = await response.json();
  if (parsed.code !== 1) {
    const detail = parsed.data || {};
    throw new Error("code=" + parsed.code + " errorCode=" + detail.errorCode);
  }
  return parsed;
}

async function create(body, idempotencyKey) {
  let parsed;
  try {
    parsed = await call("POST", PREFIX + "/generations", body, idempotencyKey);
  } catch (failure) {
    if (!String(failure.message).startsWith("request failed:")) throw failure;
    parsed = await call("GET", PREFIX + "/requests/" + encodeURIComponent(idempotencyKey));
  }
  return parsed.data;
}

async function poll(id) {
  const deadline = Date.now() + config.maxWait * 1000;
  const path = PREFIX + "/generations/" + encodeURIComponent(id);
  for (;;) {
    const data = (await call("GET", path)).data;
    if (data.status === "SUCCEEDED") return data;
    if (data.status === "FAILED") {
      throw new Error("FAILED errorCode=" + data.errorCode + " financialState=" + data.financialState);
    }
    if (Date.now() >= deadline) {
      const expired = new Error("Timed out waiting for " + id);
      expired.timeout = true;
      throw expired;
    }
    await new Promise((resolve) => setTimeout(resolve, config.poll * 1000));
  }
}

async function download(id) {
  let response;
  try {
    response = await fetch(config.base + PREFIX + "/generations/" + encodeURIComponent(id) + "/audio", {
      headers: { accessKey: config.apiKey, Accept: "audio/mpeg, application/json" },
      signal: AbortSignal.timeout(config.timeout),
    });
  } catch (failure) {
    throw new Error("download failed: " + failure.message);
  }
  if (response.status < 200 || response.status >= 300) {
    throw new Error("download HTTP " + response.status);
  }
  const contentType = response.headers.get("content-type") || "";
  if (!contentType.toLowerCase().includes("audio/mpeg")) {
    throw new Error("download content type " + contentType + " is not audio/mpeg");
  }
  const temporary = audioPath + ".part";
  writeFileSync(temporary, Buffer.from(await response.arrayBuffer()));
  renameSync(temporary, audioPath);
  return audioPath;
}

try {
  const generation = await create(buildBody(), randomBytes(16).toString("hex"));
  const ready = await poll(generation.id);
  console.log(await download(ready.id));
} catch (failure) {
  fail(failure.message, failure.timeout ? 2 : 1);
}
