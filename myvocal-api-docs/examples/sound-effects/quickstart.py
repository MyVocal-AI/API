#!/usr/bin/env python3
"""MyVocal Sound Effects quickstart (Python, standard library only).

Each run creates one sound effect with a new Idempotency-Key, polls that task,
and saves the MP3. No quote is required. If the create response is lost, the
same key is used to read the original task. The create request is not sent again.

Environment:
    MYVOCAL_API_KEY            required
    MYVOCAL_API_BASE_URL       optional, default https://api.myvocal.ai
    MYVOCAL_OUTPUT_DIR         optional, default the current directory
    MYVOCAL_TEXT               optional description
    MYVOCAL_DURATION_SECONDS   optional number; omit for automatic duration
    MYVOCAL_LOOP               optional true or false
    MYVOCAL_PROMPT_INFLUENCE   optional number from 0 to 1
    MYVOCAL_MAX_WAIT_SECONDS   optional, default 180
    MYVOCAL_POLL_SECONDS       optional, default 2
    MYVOCAL_REQUEST_TIMEOUT    optional seconds, default 30

Exit codes: 0 = MP3 saved; 1 = API or media error; 2 = wait expired.
"""

import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PREFIX = "/sound_clone/api/v1/sound-effects"
EXIT_OK, EXIT_API, EXIT_TIMEOUT = 0, 1, 2


class ApiError(RuntimeError):
    def __init__(self, message):
        super().__init__(message)


def env_number(name):
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return None
    return json.loads(raw)


def build_body():
    body = {"text": os.environ.get("MYVOCAL_TEXT", "Soft rain on a window, no voices.")}
    duration = env_number("MYVOCAL_DURATION_SECONDS")
    if duration is not None:
        body["durationSeconds"] = duration
    loop = os.environ.get("MYVOCAL_LOOP")
    if loop is not None and loop != "":
        body["loop"] = loop.lower() == "true"
    influence = env_number("MYVOCAL_PROMPT_INFLUENCE")
    if influence is not None:
        body["promptInfluence"] = influence
    return body


class Config:
    def __init__(self):
        self.base = os.environ.get("MYVOCAL_API_BASE_URL", "https://api.myvocal.ai").rstrip("/")
        self.api_key = os.environ.get("MYVOCAL_API_KEY", "")
        self.output = os.environ.get("MYVOCAL_OUTPUT_DIR", ".")
        self.max_wait = float(os.environ.get("MYVOCAL_MAX_WAIT_SECONDS", "180"))
        self.poll = float(os.environ.get("MYVOCAL_POLL_SECONDS", "2"))
        self.timeout = float(os.environ.get("MYVOCAL_REQUEST_TIMEOUT", "30"))
        if not self.api_key:
            raise SystemExit("MYVOCAL_API_KEY is required")
        os.makedirs(self.output, exist_ok=True)

    @property
    def audio_path(self):
        return os.path.join(self.output, "sound-effect.mp3")


def request(config, method, path, payload=None, idempotency_key=None):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"accessKey": config.api_key, "Accept": "application/json, audio/mpeg"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    call = urllib.request.Request(config.base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(call, timeout=config.timeout) as response:
            content = response.read()
            content_type = response.headers.get("Content-Type", "")
            status = response.status
    except urllib.error.HTTPError as failure:
        content = failure.read()
        content_type = failure.headers.get("Content-Type", "") if failure.headers else ""
        status = failure.code
    except (urllib.error.URLError, TimeoutError, OSError) as failure:
        raise ApiError("request failed: %s" % failure)
    if status < 200 or status >= 300:
        raise ApiError("HTTP %s" % status)
    if "json" in content_type.lower() or content[:1] in (b"{", b"["):
        parsed = json.loads(content.decode("utf-8"))
        if parsed.get("code") != 1:
            detail = parsed.get("data") or {}
            raise ApiError("code=%s errorCode=%s" % (parsed.get("code"), detail.get("errorCode")))
        return "json", parsed
    return content_type, content


def create(config, body, idempotency_key):
    try:
        kind, parsed = request(config, "POST", PREFIX + "/generations", body, idempotency_key)
    except ApiError as failure:
        if not str(failure).startswith("request failed:"):
            raise
        encoded = urllib.parse.quote(idempotency_key, safe="")
        kind, parsed = request(config, "GET", PREFIX + "/requests/" + encoded)
    if kind != "json":
        raise ApiError("creation returned non-JSON")
    return parsed["data"]


def poll(config, generation_id):
    deadline = time.monotonic() + config.max_wait
    encoded = urllib.parse.quote(generation_id, safe="")
    while True:
        kind, parsed = request(config, "GET", PREFIX + "/generations/" + encoded)
        if kind != "json":
            raise ApiError("status returned non-JSON")
        data = parsed["data"]
        status = data.get("status")
        if status == "SUCCEEDED":
            return data
        if status == "FAILED":
            raise ApiError("FAILED errorCode=%s financialState=%s" % (
                data.get("errorCode"), data.get("financialState")))
        if time.monotonic() >= deadline:
            raise TimeoutError(generation_id)
        time.sleep(config.poll)


def download(config, generation_id):
    path = PREFIX + "/generations/" + urllib.parse.quote(generation_id, safe="") + "/audio"
    call = urllib.request.Request(config.base + path, headers={
        "accessKey": config.api_key, "Accept": "audio/mpeg, application/json"})
    try:
        with urllib.request.urlopen(call, timeout=config.timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            content = response.read()
            status = response.status
    except urllib.error.HTTPError as failure:
        raise ApiError("download HTTP %s" % failure.code)
    except (urllib.error.URLError, TimeoutError, OSError) as failure:
        raise ApiError("download failed: %s" % failure)
    if status < 200 or status >= 300:
        raise ApiError("download HTTP %s" % status)
    if "audio/mpeg" not in content_type.lower():
        raise ApiError("download content type %s is not audio/mpeg" % content_type)
    temporary = config.audio_path + ".part"
    with open(temporary, "wb") as handle:
        handle.write(content)
    os.replace(temporary, config.audio_path)
    return config.audio_path


def main():
    config = Config()
    idempotency_key = secrets.token_hex(16)
    try:
        generation = create(config, build_body(), idempotency_key)
        ready = poll(config, generation["id"])
        saved = download(config, ready["id"])
    except TimeoutError:
        print("Timed out waiting for the generation", file=sys.stderr)
        return EXIT_TIMEOUT
    except ApiError as failure:
        print(failure, file=sys.stderr)
        return EXIT_API
    print(saved)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
