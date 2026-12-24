"""The volume, brightness and display keys work whatever state the indicator is in.

Its FIFO can have no reader (it is ending, or not there yet) or be full (it is stuck). That must
neither block the key nor pass for an indicator that took it. The runtime folder, wpctl, digitalis
and the indicator are made up here. No sound and no backlight is touched.
"""
import contextlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
KEYS = REPO / "config" / "hypr" / "scripts" / "hwkeys.sh"


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        t = Path(t)
        run, bin_, home = t / "run" / "digitalis", t / "bin", t / ".local" / "bin"
        for d in (run, bin_, home):
            d.mkdir(parents=True)
        did, fifo = t / "did", run / "osd.fifo"
        (bin_ / "wpctl").write_text(f'#!/bin/sh\n[ "$1" = get-volume ] && echo "Volume: 0.40" || echo "$*" >> {did}\n')
        (home / "digitalis").write_text(f'#!/bin/sh\n[ "$1" = osd ] || echo "$*" >> {did}\n')
        for f in (bin_ / "wpctl", home / "digitalis"):
            f.chmod(0o755)
        os.mkfifo(fifo)
        env = {**os.environ, "XDG_RUNTIME_DIR": str(t / "run"), "HOME": str(t), "PATH": f"{bin_}:{os.environ['PATH']}"}

        def press(state: str, key: str) -> str:
            did.write_text("")
            try:
                subprocess.run([str(KEYS), *key.split()], env=env, timeout=2, check=False)
            except subprocess.TimeoutExpired:
                raise SystemExit(f"{key}: the key hangs on a FIFO {state}") from None
            return did.read_text().strip()
        volume = {"raise": "set-volume @DEFAULT_AUDIO_SINK@ 0.45", "mic-mute": "set-mute @DEFAULT_AUDIO_SOURCE@ 1"}
        # alive, named as the indicator, and never opening the FIFO
        osd = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "/x/osd.py", "x"])
        try:
            (run / "osd.pid").write_text(str(osd.pid))
            alone = {**volume, "brightness up": "brightness up", "display": "display next"}
            for key, want in alone.items():
                assert press("nobody reads", key) == want, f"{key}, nobody there: {did.read_text()!r}"
            fd = os.open(fifo, os.O_RDWR | os.O_NONBLOCK)          # as the indicator opens it
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.write(fd, b"x" * 4096)
            for key, want in alone.items():
                assert press("that is full", key) == want, f"{key}, a full FIFO: {did.read_text()!r}"
            with contextlib.suppress(BlockingIOError):
                while True:
                    os.read(fd, 4096)
            for key, want, line in (("raise", volume["raise"], b"vol 45 0\n"), ("brightness up", "", b"brt up\n"), ("display", "", b"disp\n")):
                assert press("being read", key) == want, f"{key}: {did.read_text()!r}"
                assert os.read(fd, 4096) == line, key
        finally:
            osd.kill()
            osd.wait()


if __name__ == "__main__":
    main()
