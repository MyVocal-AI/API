#!/usr/bin/env bash
# MyVocal Sound Effects quickstart (curl).
# Each run uses a new Idempotency-Key. A lost create response is read back with
# that same key and is not sent again. The MP3 is replaced only after
# Content-Type contains audio/mpeg.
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
AUDIO="$OUT/sound-effect.mp3"
BODY_FILE="$(mktemp)"
RESP="$(mktemp)"
HDR="$(mktemp)"
PART="$AUDIO.part"
trap 'rm -f "$BODY_FILE" "$RESP" "$HDR" "$PART"' EXIT

python - "$BODY_FILE" <<'PY'
import json, os, sys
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
open(sys.argv[1], "wb").write(json.dumps(body, ensure_ascii=False).encode("utf-8"))
PY

KEY="$(python -c 'import secrets; print(secrets.token_hex(16))')"

json_id() {
  python - "$RESP" <<'PY'
import json, sys
parsed = json.load(open(sys.argv[1], encoding="utf-8"))
if parsed.get("code") != 1:
    detail = parsed.get("data") or {}
    raise SystemExit("code=%s errorCode=%s" % (parsed.get("code"), detail.get("errorCode")))
print(parsed["data"]["id"])
PY
}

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
GEN="$(json_id)"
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

curl --silent --show-error --max-time "$TIMEOUT" --dump-header "$HDR" --output "$PART" \
  --header "accessKey: $MYVOCAL_API_KEY" --header "Accept: audio/mpeg, application/json" \
  "$BASE$PREFIX/generations/$ENC_ID/audio"
python - "$HDR" "$PART" "$AUDIO" <<'PY'
import os, shutil, sys
header = open(sys.argv[1], encoding="utf-8", errors="replace").read().lower()
content_type = ""
for line in header.splitlines():
    if line.startswith("content-type:"):
        content_type = line.split(":", 1)[1].strip()
if "audio/mpeg" not in content_type:
    os.remove(sys.argv[2])
    raise SystemExit("download content type %s is not audio/mpeg" % content_type)
os.replace(sys.argv[2], sys.argv[3])
PY
echo "$AUDIO"
