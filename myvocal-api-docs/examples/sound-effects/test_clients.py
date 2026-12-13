#!/usr/bin/env python3
"""Run the Sound Effects example clients against the local stub only."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
STUB = os.path.join(HERE, "stub_server.py")
MP3 = os.path.join(HERE, "..", "_stub", "fixtures", "sample.mp3")
LIST = "/sound_clone/api/v1/sound-effects/generations"


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def wait_until(url):
    deadline = time.time() + 10
    while time.time() < deadline:
        try:
            urllib.request.urlopen(url, timeout=1).read()
            return
        except Exception:
            time.sleep(0.05)
    raise RuntimeError("stub did not start")


def run(command, output, key, text):
    env = os.environ.copy()
    env.update({
        "MYVOCAL_API_KEY": key,
        "MYVOCAL_API_BASE_URL": BASE,
        "MYVOCAL_OUTPUT_DIR": output,
        "MYVOCAL_TEXT": text,
        "MYVOCAL_MAX_WAIT_SECONDS": "10",
        "MYVOCAL_POLL_SECONDS": "0.05",
        "MYVOCAL_REQUEST_TIMEOUT": "5",
    })
    return subprocess.run(command, cwd=HERE, env=env, text=True, capture_output=True, timeout=30)


def listing(key):
    response = urllib.request.urlopen(urllib.request.Request(BASE + LIST, headers={"accessKey": key}))
    payload = json.loads(response.read())
    return payload, response.headers.get("X-Stub-Posts")


def assert_audio(output, completed):
    audio = os.path.join(output, "sound-effect.mp3")
    if completed.returncode != 0 or not os.path.exists(audio):
        raise SystemExit("client failed\n%s\n%s" % (completed.stdout, completed.stderr))
    if open(audio, "rb").read() != open(MP3, "rb").read():
        raise SystemExit("saved bytes are not the fixture MP3")
    if os.path.exists(os.path.join(output, "sound_effect_state.json")):
        raise SystemExit("a cross-run state file was written")


def main():
    global BASE
    port = free_port()
    BASE = "http://127.0.0.1:%s" % port
    proc = subprocess.Popen([sys.executable, STUB, "--port", str(port)], cwd=HERE)
    try:
        wait_until(BASE + "/sound_clone/api/v1/sound-effects/capabilities")
        bash = os.environ.get("BASH", r"C:\Program Files\Git\bin\bash.exe")
        clients = [
            ("python", [sys.executable, "quickstart.py"]),
            ("node", ["node", "quickstart.mjs"]),
            ("curl", [bash, "quickstart.sh"]),
        ]
        for name, command in clients:
            output = tempfile.mkdtemp(prefix="sfx-%s-" % name)
            key = "stub-seq-" + name
            for index, text in enumerate(("rain", "wind", "rain"), start=1):
                completed = run(command, output, key, text)
                assert_audio(output, completed)
                payload, posts = listing(key)
                texts = [item["text"] for item in payload["data"]["items"]]
                if texts != ["rain", "wind", "rain"][:index]:
                    raise SystemExit("%s texts %s after %s" % (name, texts, text))
                if posts != str(index):
                    raise SystemExit("%s posts %s after run %s" % (name, posts, index))
            print(name, "rain wind rain created", posts)

            before = open(os.path.join(output, "sound-effect.mp3"), "rb").read()
            failed = run(command, output, "stub-json-audio", "rain")
            if failed.returncode == 0:
                raise SystemExit("%s treated JSON audio as success" % name)
            after = open(os.path.join(output, "sound-effect.mp3"), "rb").read()
            if after != before:
                raise SystemExit("%s JSON download replaced the saved MP3" % name)
            shutil.rmtree(output)
            print(name, "kept the saved MP3")

        dropped = tempfile.mkdtemp(prefix="sfx-drop-")
        completed = run([sys.executable, "quickstart.py"], dropped, "stub-drop", "rain")
        assert_audio(dropped, completed)
        payload, posts = listing("stub-drop")
        if payload["data"]["total"] != 1 or posts != "1":
            raise SystemExit("lost response posted %s and stored %s" % (posts, payload["data"]["total"]))
        if payload["data"]["items"][0]["text"] != "rain":
            raise SystemExit("lost response changed the text")
        shutil.rmtree(dropped)
        print("drop looked up one task")

        for name, command in clients:
            output = tempfile.mkdtemp(prefix="sfx-401-")
            completed = run(command, output, "stub-401", "rain")
            if os.path.exists(os.path.join(output, "sound-effect.mp3")) or completed.returncode == 0:
                raise SystemExit("%s 401 saved an mp3\n%s" % (name, completed.stderr))
            if "code=401" not in completed.stderr or "creation returned non-JSON" in completed.stderr:
                raise SystemExit("%s auth error: %s" % (name, completed.stderr))
            shutil.rmtree(output)
            print(name, "reported code 401")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
