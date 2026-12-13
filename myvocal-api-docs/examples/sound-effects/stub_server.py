#!/usr/bin/env python3
"""Local stand-in for the Sound Effects API. It does not call MyVocal or a provider.

Keys:
    stub-401         HTTP 200 with {"code":401,"message":"Key verification failed"} and no Content-Type
    stub-drop        the first create response is dropped after the task is stored
    stub-json-audio  the audio URL returns JSON instead of MP3
    anything else    create, poll once as QUEUED, then SUCCEEDED, then MP3
"""

import json
import os
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PREFIX = "/sound_clone/api/v1/sound-effects"
HERE = os.path.dirname(os.path.abspath(__file__))
MP3 = os.path.join(HERE, "..", "_stub", "fixtures", "sample.mp3")
TASK = {
    "status": "SUCCEEDED",
    "financialState": "SETTLED",
    "durationMode": "AUTO",
    "durationSeconds": None,
    "durationMs": 1234,
    "loop": False,
    "promptInfluence": 0.35,
    "planKey": "STANDARD",
    "rateVersion": "sfx-v1",
    "reservedCharacters": 280,
    "chargedCharacters": 280,
    "errorCode": None,
    "createdAt": "2026-12-13T04:00:00Z",
}


class Handler(BaseHTTPRequestHandler):
    store = {}

    def log_message(self, fmt, *args):
        return

    def _session(self):
        key = self.headers.get("accessKey") or ""
        return self.store.setdefault(key, {
            "items": {}, "by_request": {}, "reads": {}, "creates": 0, "posts": 0, "dropped": False})

    def _send(self, payload, status=200, content_type="application/json", extra=None):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _denied(self):
        body = json.dumps({"code": 401, "message": "Key verification failed"}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        return json.loads(raw.decode("utf-8"))

    def _view(self, item, status):
        data = dict(TASK)
        data.update(item)
        data["status"] = status
        data["financialState"] = "SETTLED" if status == "SUCCEEDED" else "RESERVED"
        data["chargedCharacters"] = data["reservedCharacters"] if status == "SUCCEEDED" else 0
        data["durationMs"] = 1234 if status == "SUCCEEDED" else None
        data["effectiveText"] = item["text"] if status == "SUCCEEDED" else None
        return {"code": 1, "message": "Success", "data": data}

    def do_GET(self):
        key = self.headers.get("accessKey") or ""
        if key == "stub-401":
            return self._denied()
        session = self._session()
        path = self.path.split("?", 1)[0]
        if path == PREFIX + "/capabilities":
            return self._send({"code": 1, "message": "Success", "data": {
                "planKey": "STANDARD", "availableCharacters": 2000, "rateVersion": "sfx-v1",
                "autoCharacters": 280, "manualCharactersPerSecond": 56,
                "defaults": {"durationMode": "AUTO", "durationSeconds": None, "loop": False, "promptInfluence": 0.35},
                "limits": {"minDurationSeconds": 0.5, "maxDurationSeconds": 30,
                           "minPromptInfluence": 0, "maxPromptInfluence": 1}}})
        if path.startswith(PREFIX + "/generations/") and path.endswith("/audio"):
            generation_id = path[len(PREFIX + "/generations/"):-len("/audio")]
            item = session["items"].get(generation_id)
            if item is None or key == "stub-json-audio":
                return self._send({"code": -1, "message": None, "data": {"errorCode": "SFX_MEDIA_UNAVAILABLE"}})
            audio = open(MP3, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Content-Disposition", 'attachment; filename="MyVocal-Sound-Effect-%s.mp3"' % generation_id)
            self.send_header("Content-Length", str(len(audio)))
            self.end_headers()
            self.wfile.write(audio)
            return
        if path.startswith(PREFIX + "/generations/"):
            generation_id = path[len(PREFIX + "/generations/"):]
            item = session["items"].get(generation_id)
            if item is None:
                return self._send({"code": -1, "message": None, "data": {"errorCode": "SFX_NOT_FOUND"}})
            seen = session["reads"].get(generation_id, 0) + 1
            session["reads"][generation_id] = seen
            return self._send(self._view(item, "QUEUED" if seen == 1 else "SUCCEEDED"))
        if path.startswith(PREFIX + "/requests/"):
            request_id = path[len(PREFIX + "/requests/"):]
            item = session["by_request"].get(request_id)
            if item is None:
                return self._send({"code": -1, "message": None, "data": {"errorCode": "SFX_NOT_FOUND"}})
            return self._send(self._view(item, "QUEUED"))
        if path == PREFIX + "/generations":
            return self._send({"code": 1, "message": "Success", "data": {
                "page": 1, "pageSize": 20, "total": len(session["items"]),
                "items": [self._view(item, "SUCCEEDED")["data"] for item in session["items"].values()]}},
                extra={"X-Stub-Posts": str(session.get("posts", 0))})
        self._send({"code": -1, "message": None, "data": {"errorCode": "SFX_NOT_FOUND"}}, 404)

    def do_POST(self):
        key = self.headers.get("accessKey") or ""
        if key == "stub-401":
            return self._denied()
        session = self._session()
        path = self.path.split("?", 1)[0]
        body = self._read_json()
        if path == PREFIX + "/quotes":
            seconds = body.get("durationSeconds")
            total = 280 if seconds is None else 560
            return self._send({"code": 1, "message": "Success", "data": {
                "planKey": "STANDARD", "rateVersion": "sfx-v1",
                "durationMode": "AUTO" if seconds is None else "MANUAL",
                "durationSeconds": seconds, "totalCharacters": total}})
        if path != PREFIX + "/generations":
            return self._send({"code": -1, "message": None, "data": {"errorCode": "SFX_NOT_FOUND"}}, 404)
        session["posts"] += 1
        request_id = self.headers.get("Idempotency-Key") or ""
        existing = session["by_request"].get(request_id)
        if existing:
            if existing["body"] != body:
                return self._send({"code": -1, "message": None, "data": {"errorCode": "SFX_IDEMPOTENCY_CONFLICT"}})
            return self._send(self._view(existing, "QUEUED"))
        item = {
            "id": str(uuid.uuid4()),
            "clientRequestId": request_id,
            "text": body.get("text"),
            "body": body,
            "durationMode": "AUTO" if body.get("durationSeconds") is None else "MANUAL",
            "durationSeconds": body.get("durationSeconds"),
            "loop": bool(body.get("loop", False)),
            "promptInfluence": 0.35 if body.get("promptInfluence") is None else body.get("promptInfluence"),
            "reservedCharacters": 280 if body.get("durationSeconds") is None else 560,
        }
        session["items"][item["id"]] = item
        session["by_request"][request_id] = item
        session["creates"] += 1
        if key == "stub-drop" and not session["dropped"]:
            session["dropped"] = True
            self.close_connection = True
            return
        self._send(self._view(item, "QUEUED"))


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8766)
    args = parser.parse_args()
    ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
