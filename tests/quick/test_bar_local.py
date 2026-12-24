#!/usr/bin/env python3
"""The bar's own-readout command: it follows the file, and goes with the shell the bar ran it in."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from _rig import REPO, run, world

root = world(display=False)


def tails() -> list[str]:
    """The processes still following this test's file."""
    found = []
    for p in Path("/proc").iterdir():
        try:
            if p.name.isdigit() and f"{root}/run/digitalis/local.json".encode() in (p / "cmdline").read_bytes().split(b"\0"):
                found.append(p.name)
        except OSError:
            pass
    return found


def command() -> str:
    text = (REPO / "templates" / "waybar-config.jsonc").read_text()
    return json.loads('"' + re.search(r'"custom/local": \{\s*"exec": "((?:[^"\\]|\\.)*)"', text)[1] + '"')


def test_a_shell_gone_before_it_is_tied() -> None:
    """The bar ends just before setpriv asks to hear of it. Nothing is left following the file."""
    real = shutil.which("setpriv")
    if real is None:
        return                                       # the bar runs it only where there is one
    slow, started, go = root / "slow", root / "started", root / "go"
    slow.mkdir()
    (slow / "setpriv").write_text(f"#!/bin/sh\necho $$ > {started}.new\nmv {started}.new {started}\n"
                                  f"while [ ! -e {go} ]; do sleep 0.01; done\nexec {real} \"$@\"\n")
    (slow / "setpriv").chmod(0o755)
    p = subprocess.Popen(["sh", "-c", command()], stdout=subprocess.DEVNULL, env={**os.environ, "PATH": f"{slow}:{os.environ['PATH']}"})
    end = time.monotonic() + 5
    while not started.exists() and time.monotonic() < end:
        time.sleep(0.005)
    assert started.exists(), "it never got as far as setpriv"
    p.kill()
    p.wait()
    go.touch()                                       # now setpriv is run, its shell gone
    helper = Path(f"/proc/{started.read_text().strip()}")
    end = time.monotonic() + 5
    while helper.exists() and not tails() and time.monotonic() < end:
        time.sleep(0.005)
    left = tails()
    for pid in left:
        os.kill(int(pid), 15)
    assert not left and not helper.exists()


def test_follows_and_goes() -> None:
    cmd = command()
    f = root / "run" / "digitalis" / "local.json"
    assert f.exists()                                # made by the run before: nothing waits for one to come
    f.write_text('{"alt": "A", "text": "1"}\n')
    p = subprocess.Popen(["sh", "-c", cmd], stdout=subprocess.PIPE, text=True)
    try:
        assert json.loads(p.stdout.readline())["text"] == "1"
        with f.open("a") as w:
            w.write('not json\n{"alt": "A", "text": "2"}\n')
        assert json.loads(p.stdout.readline())["text"] == "2"
        assert tails()
    finally:
        p.kill()
        p.wait()
    end = time.monotonic() + 2
    while tails() and time.monotonic() < end:
        time.sleep(0.01)
    left = tails()
    for pid in left:
        os.kill(int(pid), 15)
    assert not left


if __name__ == "__main__":
    run(globals())
