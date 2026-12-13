#!/usr/bin/env node
/**
 * MyVocal Sound Effects quickstart (Node.js 18+, no dependencies).
 *
 * Creates one sound effect from text, polls that task, and saves the MP3.
 * No quote is required. A lost create response is recovered with the original
 * Idempotency-Key. The state file stores that key and a hash of the body, not
 * the API key or the text.
 *
 * Exit codes: 0 = MP3 saved; 1 = API or media error; 2 = wait expired.
 */

import { createHash, randomBytes } from "node:crypto";
import { mkdirSync, readFileSync, renameSync, writeFileSync, existsSync } from "node:fs";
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
const statePath = join(config.output, "sound_effect_state.json");
const audioPath = join(config.output, "sound-effect.mp3");

function saveState(state) {
  const temporary = statePath + ".tmp";
  writeFileSync(temporary, JSON.stringify(state, null, 2) + "\n");
  renameSync(temporary, statePath);
}

function loadState() {
  if (!existsSync(statePath)) return null;
  return JSON.parse(readFileSync(statePath, "utf8"));
}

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
  const contentType = response.headers.get("content-type") || "";
  if (contentType.toLowerCase().includes("json")) {
    const parsed = await response.json();
    if (parsed.code !== 1) {
      const detail = parsed.data || {};
      throw new Error("code=" + parsed.code + " errorCode=" + detail.errorCode);
    }
    return { kind: "json", parsed };
  }
  return { kind: contentType, bytes: Buffer.from(await response.arrayBuffer()) };
}

async function createOrRecover(state, body) {
  let result;
  try {
    result = await call("POST", PREFIX + "/generations", body, state.idempotencyKey);
  } catch (failure) {
    if (!String(failure.message).startsWith("request failed:")) throw failure;
    result = await call("GET", PREFIX + "/requests/" + encodeURIComponent(state.idempotencyKey));
  }
  if (result.kind !== "json") throw new Error("creation returned non-JSON");
  state.generationId = result.parsed.data.id;
  saveState(state);
  return result.parsed.data;
}

async function poll(id) {
  const deadline = Date.now() + config.maxWait * 1000;
  for (;;) {
    const result = await call("GET", PREFIX + "/generations/" + encodeURIComponent(id));
    if (result.kind !== "json") throw new Error("status returned non-JSON");
    const data = result.parsed.data;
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
  const result = await call("GET", PREFIX + "/generations/" + encodeURIComponent(id) + "/audio");
  if (typeof result.kind !== "string" || !result.kind.toLowerCase().includes("audio/mpeg")) {
    throw new Error("download content type " + result.kind + " is not audio/mpeg");
  }
  writeFileSync(audioPath, result.bytes);
  return audioPath;
}

const body = buildBody();
const digest = createHash("sha256").update(JSON.stringify(body)).digest("hex");
let state = loadState();
if (!state) {
  state = { idempotencyKey: randomBytes(16).toString("hex"), bodySha256: digest, generationId: null };
  saveState(state);
} else if (state.bodySha256 !== digest) {
  fail("The saved Idempotency-Key is bound to a different request body");
}

try {
  const generation = state.generationId ? { id: state.generationId } : await createOrRecover(state, body);
  const ready = await poll(generation.id);
  console.log(await download(ready.id));
} catch (failure) {
  fail(failure.message, failure.timeout ? 2 : 1);
}
