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
    """The tails still following this test's file. The shell that becomes one has the same arguments for a moment."""
    found = []
    for p in Path("/proc").iterdir():
        try:
            args = (p / "cmdline").read_bytes().split(b"\0") if p.name.isdigit() else [b""]
            if args[0].endswith(b"tail") and f"{root}/run/digitalis/local.json".encode() in args:
                found.append(p.name)
        except OSError:
            pass
    return found


def command() -> str:
    text = (REPO / "templates" / "waybar-config.jsonc").read_text()
    return re.search(r'"custom/local": \{\s*"exec": "([^"]*)"', text)[1].replace("{{repo}}", str(REPO))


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
        with f.open("a") as w:                       # a line break goes, the n of a folder stays
            w.write(json.dumps({"alt": "A", "text": "C:\\new\nline"}) + "\n")
        assert json.loads(p.stdout.readline())["text"] == "C:\\new line"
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


def test_it_gives_way() -> None:
    """All three kinds are empty while "own" is in `fit`, and local.json's comes back by itself."""
    script, run_dir = REPO / "widgets/bar/own.sh", root / "run/digitalis"
    fit = run_dir / "ws/none/fit"

    def say(*out: str) -> None:
        fit.with_name("new").write_text(json.dumps({"width": 1366.0, "out": list(out)}) + "\n")
        fit.with_name("new").replace(fit)
    say()
    (run_dir / "local.json").write_text('{"alt": "A", "text": "1"}\n')
    p = subprocess.Popen(["sh", "-c", command()], stdout=subprocess.PIPE, text=True)
    try:
        assert json.loads(p.stdout.readline())["text"] == "1"
        say("kbd", "own")
        assert json.loads(p.stdout.readline())["text"] == ""
        say("kbd")
        assert json.loads(p.stdout.readline())["text"] == "1"
        (run_dir / "local.json").unlink()
        assert json.loads(p.stdout.readline())["text"] == ""
    finally:
        p.kill()
        p.wait()
    said = []
    for out in ((), ("own",)):
        say(*out)
        said.append(subprocess.run([script, "once", "echo 'a  b' | cat"], capture_output=True, text=True).stdout)
    assert said == ["a  b\n", ""], said
    say()
    long = subprocess.run([script, "once", "printf '%s' '" + "é" * 60 + "'; exit 3"], capture_output=True, text=True)
    assert (long.stdout, long.returncode) == ("é" * 40 + "…\n", 3), long
    plain = json.dumps({"text": "m" * 60, "class": "warn"})
    said = json.loads(subprocess.run([script, "once", f"echo '{plain}'"], capture_output=True, text=True).stdout)
    assert said == {"text": "m" * 40 + "…", "class": "warn"}, said
    say()
    p = subprocess.Popen([script, "stream", "echo 'a  b'; exec sleep 20"], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "a  b\n"
        say("own")
        assert p.stdout.readline() == "\n"
        say()
        assert p.stdout.readline() == "a  b\n"
    finally:
        p.kill()
        p.wait()


if __name__ == "__main__":
    run(globals())
