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


def run(command, output, key, extra=None):
    env = os.environ.copy()
    env.update({
        "MYVOCAL_API_KEY": key,
        "MYVOCAL_API_BASE_URL": BASE,
        "MYVOCAL_OUTPUT_DIR": output,
        "MYVOCAL_TEXT": "Soft rain on a window, no voices.",
        "MYVOCAL_MAX_WAIT_SECONDS": "10",
        "MYVOCAL_POLL_SECONDS": "0.05",
        "MYVOCAL_REQUEST_TIMEOUT": "5",
    })
    if extra:
        env.update(extra)
    return subprocess.run(command, cwd=HERE, env=env, text=True, capture_output=True, timeout=30)


def assert_saved(output, code, completed):
    audio = os.path.join(output, "sound-effect.mp3")
    if code != 0 or not os.path.exists(audio):
        raise SystemExit("client failed\n%s\n%s" % (completed.stdout, completed.stderr))
    if open(audio, "rb").read() != open(MP3, "rb").read():
        raise SystemExit("saved bytes are not the fixture MP3")
    state = json.load(open(os.path.join(output, "sound_effect_state.json"), encoding="utf-8"))
    blob = json.dumps(state)
    if "MYVOCAL_API_KEY" in blob or "Soft rain" in blob or "accessKey" in blob:
        raise SystemExit("state file kept secret or customer text: %s" % blob)


def assert_not_saved(output, completed):
    if os.path.exists(os.path.join(output, "sound-effect.mp3")):
        raise SystemExit("client saved a non-audio response\n%s" % completed.stderr)
    if completed.returncode == 0:
        raise SystemExit("client reported success for a failed download")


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
            completed = run(command, output, "stub-happy")
            assert_saved(output, 0, completed)
            creates = json.loads(urllib.request.urlopen(
                urllib.request.Request(BASE + "/sound_clone/api/v1/sound-effects/generations",
                                       headers={"accessKey": "stub-happy"})).read())
            shutil.rmtree(output)
            print(name, "saved", creates["data"]["total"], "visible")

        dropped = tempfile.mkdtemp(prefix="sfx-drop-")
        completed = run([sys.executable, "quickstart.py"], dropped, "stub-drop")
        assert_saved(dropped, 0, completed)
        listing = json.loads(urllib.request.urlopen(urllib.request.Request(
            BASE + "/sound_clone/api/v1/sound-effects/generations",
            headers={"accessKey": "stub-drop"})).read())
        if listing["data"]["total"] != 1:
            raise SystemExit("lost response created %s tasks" % listing["data"]["total"])
        shutil.rmtree(dropped)
        print("drop recovered one task")

        for key in ("stub-401", "stub-json-audio"):
            output = tempfile.mkdtemp(prefix="sfx-fail-")
            completed = run([sys.executable, "quickstart.py"], output, key)
            assert_not_saved(output, completed)
            shutil.rmtree(output)
            print(key, "did not save mp3")
    finally:
        proc.terminate()
        proc.wait(timeout=5)


if __name__ == "__main__":
    main()
