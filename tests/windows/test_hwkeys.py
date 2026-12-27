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
        (bin_ / "wpctl").write_text(f'#!/bin/sh\ncase "$1" in get-volume) cat {t}/level;; inspect) cat {t}/inspect;; *) echo "$*" >> {did};; esac\n')
        (home / "digitalis").write_text(f'#!/bin/sh\n[ "$1" = osd ] || echo "$*" >> {did}\n')
        (t / "level").write_text("Volume: 0.40\n")
        (t / "inspect").write_text('  * media.class = "Audio/Source"\n')
        led = t / "leds" / "x::kbd_backlight"
        led.mkdir(parents=True)
        (led / "max_brightness").write_text("3\n")
        (led / "brightness").write_text("2\n")
        keys = t / "hwkeys.sh"
        text = KEYS.read_text().replace("/sys/class/leds", str(t / "leds"))
        assert "i < 50" in text                      # 5 s for the display's card to come back
        keys.write_text(text.replace("i < 50", "i < 2"))
        keys.chmod(0o755)
        (bin_ / "busctl").write_text(f'#!/bin/sh\necho "$*" | grep -o "leds.*" >> {did}\n')
        for f in (bin_ / "wpctl", bin_ / "busctl", home / "digitalis"):
            f.chmod(0o755)
        os.mkfifo(fifo)
        env = {**os.environ, "XDG_RUNTIME_DIR": str(t / "run"), "HOME": str(t), "PATH": f"{bin_}:{os.environ['PATH']}"}

        def press(state: str, key: str) -> str:
            did.write_text("")
            try:
                subprocess.run([str(keys), *key.split()], env=env, timeout=2, check=False)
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
            for level, key, want, line in (
                    ("Volume: 0.40 [MUTED]", "raise", volume["raise"] + "\nset-mute @DEFAULT_AUDIO_SINK@ 0", b"vol 45 0\n"),
                    ("Volume: 1.00 [MUTED]", "raise", "set-mute @DEFAULT_AUDIO_SINK@ 0", b"vol 100 0\n"),
                    ("Volume: 0.40 [MUTED]", "lower", "set-volume @DEFAULT_AUDIO_SINK@ 0.35", b"vol 35 1\n"),
                    ("", "mute", "set-mute @DEFAULT_AUDIO_SINK@ toggle", b"vol none\n")):
                (t / "level").write_text(f"{level}\n")
                assert press("being read", key) == want, f"{level} {key}: {did.read_text()!r}"
                assert os.read(fd, 4096) == line, (level, key)
            for key, new, line in (("up", 3, b"light 100\n"), ("down", 1, b"light 33\n"), ("toggle", 0, b"light 0\n")):
                assert press("being read", f"keyboard-light {key}") == f"leds x::kbd_backlight {new}", did.read_text()
                assert os.read(fd, 4096) == line, f"keyboard-light {key}"
            (t / "inspect").write_text('  * media.class = "Audio/Sink"\n')           # the loudspeakers, as there is no microphone
            assert press("being read", "mic-mute") == "", did.read_text()
            assert os.read(fd, 4096) == b"mic none\n"
        finally:
            osd.kill()
            osd.wait()


if __name__ == "__main__":
    main()
