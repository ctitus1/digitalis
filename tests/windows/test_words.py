"""Each word sent to a widget arrives, and none can hold up the next.

The keys, dg.sh and `digitalis` send them. The real widgets run in a Hyprland of their own
(nest.py). What a word would do is replaced by a line in a file. Takes about 5 s.
"""
import json
import re
import shutil
import socket
import subprocess
import sys
import time

from nest import REPO, Nest, Unavailable

DG = REPO / "config/hypr/scripts/dg.sh"
# what is run -> the widget it is for, and the words the widget takes
KEYS = {
    "overview": ("overview", "toggle"), "overview toggle": ("overview", "toggle"), "overview open": ("overview", "open"),
    "overview close": ("overview", "close"),
    "shot": ("snap", "toggle shot"), "shot ui": ("snap", "toggle shot"), "shot region": ("snap", "toggle shot area"),
    "shot area": ("snap", "toggle shot area"), "shot screen": ("snap", "screen"), "shot full": ("snap", "screen"),
    "shot window": ("snap", "window"), "shot record": ("snap", "toggle rec"), "shot rec": ("snap", "toggle rec"),
    "shot stop": ("snap", "stop"),
    "quick close": ("quick", "close"), "quick hush PERF": ("quick", "hush PERF"),
    **{f"quick {p}": ("quick", f"toggle {p}") for p in ("audio", "display", "network", "bluetooth", "power", "calendar",
                                                       "lighting", "system", "ai", "media", "local")},
    "snap l": ("zones", "snap l"), "snap r": ("zones", "snap r"), "snap u": ("zones", "snap u"), "snap d": ("zones", "snap d"),
    "equalize": ("zones", "equalize"),
}
BY_ITSELF = ("snap l", "snap r", "snap u", "snap d", "equalize")       # `digitalis` does these without zones
SILENT = 3                                                              # clients that connect and say nothing


def widget(name: str, out: str) -> None:
    """Run one widget here.

    What its words do is replaced: they are written to a file, with the time.
    """
    sys.path[:0] = [str(REPO / "widgets" / name), str(REPO / "widgets/zones"), str(REPO / "widgets")]

    def heard(words) -> None:
        with open(out, "a") as f:
            f.write(json.dumps([time.monotonic(), words if isinstance(words, str) else " ".join(words)]) + "\n")
    if name == "zones":
        import zones
        zones.place.half_key = lambda side: heard(f"snap {side}")
        zones.tiles.equalize = lambda: heard("equalize")
        zones.Zones().run([])
    elif name == "hud":
        import hud
        hud.Hud.toggle = lambda _self: heard("toggle")
        hud.Hud().run([])
    else:
        if name == "overview":
            from overview import Overview as App
        elif name == "snap":
            from snap import Snap as App
        else:
            from panels.app import Quick as App
        App.command = lambda _self, words, *_a: heard(words)
        App(None).run([])


class Widget:
    def __init__(self, n: Nest, name: str) -> None:
        self.n, self.name, self.out, self.read = n, name, n.dir / f"{name}.heard", 0
        self.out.touch()
        self.p = n.start("tests/windows/test_words.py", name, str(self.out),
                         env={"DIGITALIS_NO_HOVER": "1", "DBUS_SYSTEM_BUS_ADDRESS": "unix:path=/nonexistent"})

    def ready(self) -> None:
        assert self.n.wait(self.answers, 20), f"no {self.name}: {self.n.tail()}"

    def answers(self) -> bool:
        try:
            self.connect().close()
            return True
        except OSError:
            return False

    def connect(self) -> socket.socket:
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(3)
        s.connect(str(self.n.rundir / f"{self.name}.sock"))
        return s

    def heard(self) -> list:
        """What came since this was last asked: [when, words]."""
        lines = self.out.read_text().splitlines()[self.read:]
        self.read += len(lines)
        return [json.loads(x) for x in lines]

    def wait(self, words: str, why: str) -> float:
        """Wait for these words and no others. Return when they were handled."""
        assert self.n.wait(lambda: len(self.out.read_text().splitlines()) > self.read, 10), f"{why}: {self.name} heard nothing. {self.n.tail()}"
        got = self.heard()
        assert [w for _t, w in got] == [words], f"{why}: {self.name} heard {got}, not {words!r}"
        return got[0][0]


def every_word(n: Nest, up: dict) -> None:
    """Send each word the way a key does.

    A home without `digitalis` shows a word that dg.sh couldn't deliver.
    """
    home = n.dir / "home"
    home.mkdir()
    (n.conf / "digitalis").mkdir(parents=True, exist_ok=True)
    (n.conf / "digitalis/quick.local.py").touch()                  # `quick local` needs one
    cli = [sys.executable, str(REPO / "bin/digitalis")]
    for said, (name, words) in KEYS.items():
        if shutil.which("nc"):
            subprocess.run([str(DG), *said.split()], env={**n.env, "HOME": str(home)}, timeout=5, check=True)
            up[name].wait(words, f"dg.sh {said}")
        if said not in BY_ITSELF:
            subprocess.run([*cli, *said.split()], env=n.env, timeout=10, check=True)
            up[name].wait(words, f"digitalis {said}")


def nobody_waits(w: Widget, words: str) -> None:
    """A word is handled while silent clients are still connected, and those are then dropped."""
    quiet = [w.connect() for _ in range(SILENT)]
    began = time.monotonic()
    with w.connect() as s:
        s.sendall(words.encode())
    took = w.wait(words, "behind silent clients") - began
    print(f"  {w.name}: {took * 1000:.1f} ms behind {SILENT} silent clients")
    for s in quiet:
        s.setblocking(False)
    assert not any(map(left, quiet)), f"{w.name}: a silent client was waited for ({took:.2f} s)"
    assert w.n.wait(lambda: all(map(left, quiet)), 3), f"{w.name}: a silent client is never let go of"
    for s in quiet:
        s.close()


def left(s: socket.socket) -> bool:
    """Whether the widget has closed its end."""
    try:
        return s.recv(1) == b""
    except BlockingIOError:
        return False


def ask(w: Widget, words: str) -> dict:
    with w.connect() as s:
        s.sendall(words.encode())
        return json.loads(s.makefile().readline() or "{}")


def answered(n: Nest, w: Widget, words: str) -> None:
    """A ping is answered, a wrong word is refused, and neither does anything."""
    assert ask(w, "ping") == {"ok": True}, w.name
    assert "nonsense" in ask(w, "nonsense x").get("error", ""), w.name
    assert n.wait(lambda: re.search(rf"{w.name}.*nonsense", (n.dir / "log").read_text(errors="replace")), 3), f"{w.name}: not in its log"
    w.connect().close()                               # it came and went: nothing was asked
    with w.connect() as s:
        s.sendall(b"\n")
    if words:
        with w.connect() as s:
            s.sendall(words.encode() + b"\n")
        w.wait(words, "after what isn't a word")


def main() -> None:
    with Nest() as n:
        n.screen("A", "1280x800@60,0x0,1")
        up = {name: Widget(n, name) for name in ("overview", "snap", "quick", "zones", "hud")}
        for w in up.values():
            w.ready()
            w.heard()
        every_word(n, up)
        for name, words in (("overview", "toggle"), ("snap", "toggle shot"), ("quick", "toggle audio"), ("zones", "snap l")):
            nobody_waits(up[name], words)
            answered(n, up[name], words)
        answered(n, up["hud"], "")
        up["hud"].p.send_signal(10)                   # SIGUSR1: the key's own way in
        up["hud"].wait("toggle", "SIGUSR1")
        for w in up.values():
            w.p.terminate()
            w.p.wait(5)
            assert not (n.rundir / f"{w.name}.sock").exists(), f"{w.name} left its socket behind"


if __name__ == "__main__":
    if len(sys.argv) > 1:
        widget(*sys.argv[1:])
    else:
        try:
            main()
        except Unavailable as e:
            print(f"skipped: {e}")
