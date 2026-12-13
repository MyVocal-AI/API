#!/usr/bin/env bash
# MyVocal Sound Effects quickstart (curl).
# Creates one sound effect from text, polls that task, and saves the MP3.
# No quote is required. A lost create response is recovered with the same
# Idempotency-Key. The state file does not store the API key or the text.
set -euo pipefail

: "${MYVOCAL_API_KEY:?MYVOCAL_API_KEY is required}"
BASE="${MYVOCAL_API_BASE_URL:-https://api.myvocal.ai}"
BASE="${BASE%/}"
OUT="${MYVOCAL_OUTPUT_DIR:-.}"
MAX_WAIT="${MYVOCAL_MAX_WAIT_SECONDS:-180}"
POLL="${MYVOCAL_POLL_SECONDS:-2}"
TIMEOUT="${MYVOCAL_REQUEST_TIMEOUT:-30}"
PREFIX="/sound_clone/api/v1/sound-effects"
mkdir -p "$OUT"
STATE="$OUT/sound_effect_state.json"
AUDIO="$OUT/sound-effect.mp3"
BODY_FILE="$(mktemp)"
RESP="$(mktemp)"
HDR="$(mktemp)"
trap 'rm -f "$BODY_FILE" "$RESP" "$HDR"' EXIT

python - "$BODY_FILE" <<'PY'
import hashlib, json, os, sys
body = {"text": os.environ.get("MYVOCAL_TEXT", "Soft rain on a window, no voices.")}
raw = os.environ.get("MYVOCAL_DURATION_SECONDS")
if raw:
    body["durationSeconds"] = json.loads(raw)
loop = os.environ.get("MYVOCAL_LOOP")
if loop:
    body["loop"] = loop.lower() == "true"
influence = os.environ.get("MYVOCAL_PROMPT_INFLUENCE")
if influence:
    body["promptInfluence"] = json.loads(influence)
encoded = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
open(sys.argv[1], "wb").write(encoded)
PY
DIGEST="$(python - "$BODY_FILE" <<'PY'
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PY
)"

if [[ ! -f "$STATE" ]]; then
  KEY="$(python - <<'PY'
import secrets
print(secrets.token_hex(16))
PY
)"
  python - "$STATE" "$KEY" "$DIGEST" <<'PY'
import json, sys
json.dump({"idempotencyKey": sys.argv[2], "bodySha256": sys.argv[3], "generationId": None}, open(sys.argv[1], "w"), indent=2)
open(sys.argv[1], "a").write("\n")
PY
else
  python - "$STATE" "$DIGEST" <<'PY'
import json, sys
state = json.load(open(sys.argv[1], encoding="utf-8"))
if state.get("bodySha256") != sys.argv[2]:
    raise SystemExit("The saved Idempotency-Key is bound to a different request body")
PY
fi
KEY="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["idempotencyKey"])' "$STATE")"
GEN="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8")).get("generationId") or "")' "$STATE")"

json_ok() {
  python - "$RESP" <<'PY'
import json, sys
parsed = json.load(open(sys.argv[1], encoding="utf-8"))
if parsed.get("code") != 1:
    detail = parsed.get("data") or {}
    raise SystemExit("code=%s errorCode=%s" % (parsed.get("code"), detail.get("errorCode")))
print(parsed["data"]["id"] if isinstance(parsed.get("data"), dict) and "id" in parsed["data"] else "")
PY
}

if [[ -z "$GEN" ]]; then
  set +e
  curl --silent --show-error --max-time "$TIMEOUT" --dump-header "$HDR" --output "$RESP" \
    --request POST "$BASE$PREFIX/generations" \
    --header "accessKey: $MYVOCAL_API_KEY" \
    --header "Content-Type: application/json" \
    --header "Accept: application/json" \
    --header "Idempotency-Key: $KEY" \
    --data-binary "@$BODY_FILE"
  CREATE_STATUS=$?
  set -e
  if [[ "$CREATE_STATUS" -ne 0 ]]; then
    ENC="$(python -c 'import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1], safe=""))' "$KEY")"
    curl --silent --show-error --fail --max-time "$TIMEOUT" --output "$RESP" \
      --header "accessKey: $MYVOCAL_API_KEY" --header "Accept: application/json" \
      "$BASE$PREFIX/requests/$ENC"
  fi
  GEN="$(json_ok)"
  python - "$STATE" "$GEN" <<'PY'
import json, sys
state = json.load(open(sys.argv[1], encoding="utf-8"))
state["generationId"] = sys.argv[2]
json.dump(state, open(sys.argv[1], "w"), indent=2)
open(sys.argv[1], "a").write("\n")
PY
fi

ENC_ID="$(python -c 'import urllib.parse,sys; print(urllib.parse.quote(sys.argv[1], safe=""))' "$GEN")"
START="$(date +%s)"
while true; do
  curl --silent --show-error --fail --max-time "$TIMEOUT" --output "$RESP" \
    --header "accessKey: $MYVOCAL_API_KEY" --header "Accept: application/json" \
    "$BASE$PREFIX/generations/$ENC_ID"
  STATUS="$(python -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["data"]["status"])' "$RESP")"
  if [[ "$STATUS" == "SUCCEEDED" ]]; then
    break
  fi
  if [[ "$STATUS" == "FAILED" ]]; then
    python -c 'import json,sys; data=json.load(open(sys.argv[1], encoding="utf-8"))["data"]; raise SystemExit("FAILED errorCode=%s financialState=%s" % (data.get("errorCode"), data.get("financialState")))' "$RESP"
  fi
  NOW="$(date +%s)"
  if (( NOW - START >= MAX_WAIT )); then
    echo "Timed out waiting for $GEN" >&2
    exit 2
  fi
  sleep "$POLL"
done

curl --silent --show-error --max-time "$TIMEOUT" --dump-header "$HDR" --output "$AUDIO" \
  --header "accessKey: $MYVOCAL_API_KEY" --header "Accept: audio/mpeg, application/json" \
  "$BASE$PREFIX/generations/$ENC_ID/audio"
python - "$HDR" "$AUDIO" <<'PY'
import sys
header = open(sys.argv[1], encoding="utf-8", errors="replace").read().lower()
content_type = ""
for line in header.splitlines():
    if line.startswith("content-type:"):
        content_type = line.split(":", 1)[1].strip()
if "audio/mpeg" not in content_type:
    open(sys.argv[2], "wb").close()
    import os
    os.remove(sys.argv[2])
    raise SystemExit("download content type %s is not audio/mpeg" % content_type)
PY
echo "$AUDIO"
