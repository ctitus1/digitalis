"""The bar in the box, with readings that the test gives it.

`enter_bar(__file__)`, `Bar()`, then `bar.say(cpu=9, …)`, `bar.power(…)`. Waybar and the modules are
the real ones. Only the source of the numbers is made up.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from collections import Counter

from _reads import NOW, READS
from _rig import PANEL, REPO, SAY, Path, Session, enter, running, until

POWER = "/sys/class/power_supply"
MODULES, TABS = "lib/digitalis/bar_modules.py", "widgets/common/tabs.py"
CONFIG = "templates/waybar-config.jsonc"
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
SINK = "{ factory.name=support.null-audio-sink node.name=nowhere media.class=Audio/Sink object.linger=true audio.position=[FL FR] }"
# Put at the end of the box's copies: the readings are made up, and the bar is asked for its room more
# often, so that it settles in a second.
MADE_UP = "\n\nsys.path.append('{}')\n__import__('_reads').into(sys.modules[__name__])\n"
SOON = "\n\nRECHECK, RETRY, SCREENS = (0.3, 0.3), 0.2, 0.3\n"


def enter_bar(file: str, seconds: float = 90, *writable: str, own: bool = False) -> None:
    enter(file, seconds, writable=(MODULES, TABS, *writable), binds={POWER: "power"}, own=own)


def supply(name: str, **said) -> None:
    d = SAY / "power" / name
    d.mkdir(parents=True, exist_ok=True)
    for k, v in said.items():
        (d / k).write_text(f"{v}\n")


class Bar(Session):
    def __init__(self, state: dict | None = None, **reads) -> None:
        self.reads = dict(READS)
        self.stand: subprocess.Popen | None = None
        self.power("Discharging", 68)
        for name, more in ((MODULES, MADE_UP.format(Path(__file__).parent)), (TABS, SOON)):
            with open(Path.home() / "digitalis" / name, "a") as f:
                f.write(more)
        self.say(**reads)
        super().__init__({"kbd_on": True, "kbd": "flow", **(state or {})})
        sys.path.insert(0, str(REPO / "widgets"))
        from common.tabs import BarSpace
        self.space = BarSpace()
        until(self.space.bars, 8)

    def say(self, **reads) -> None:
        """Set new readings.

        The system and the network show them within 2 s, Claude's and the keyboard's at once.
        """
        self.reads.update(reads)
        tmp = NOW.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.reads))
        tmp.replace(NOW)
        for pid in running("waybar"):
            for sig in ("1", "7"):
                subprocess.run(["kill", f"-RTMIN+{sig}", str(pid)], check=False)

    @staticmethod
    def power(status: str, capacity: int) -> None:
        """What the kernel says of the charger and the battery."""
        there = status != "Discharging"
        supply("ADP1", type="Mains", online=int(there), uevent="")
        supply("BAT1", type="Battery", present=1, status=status, capacity=capacity, charge_now=capacity * 1000, charge_full=100000,
               charge_full_design=100000, current_now=1000, voltage_now=15000000, uevent="")

    def player(self, title: str = "", icons: tuple = ()) -> None:
        """Something plays, and apps have tray icons (none: neither)."""
        if self.stand:
            self.stand.kill()
            self.stand.wait()
            self.stand = None
        if title or icons:
            self.stand = subprocess.Popen([sys.executable, str(Path(__file__).with_name("_stand.py")), title, *icons])

    def screen(self, w: int, h: int, scale: float) -> None:
        self.ask(f"keyword monitor {PANEL},{w}x{h}@60,0x0,{scale}")
        until(lambda: abs((self.frame() or (0,))[0] - w / scale) < 2, 6)

    def frame(self):
        got = self.space.bars()
        return got[0] if got else None

    def texts(self) -> list[tuple[int, int, str]]:
        """Every label on show: (x, width, text)."""
        f = self.frame()
        return [*f[2], *f[3]] if f else []

    def settled(self, seconds: float = 8.0, still: int = 4) -> list[tuple[int, int, str]]:
        """The labels once they have stood still for a moment."""
        last, n = None, 0

        def same() -> bool:
            nonlocal last, n
            now = [(x, w) for x, w, _t in self.texts()]
            last, n = now, n + 1 if now == last else 0
            return n >= still
        until(same, seconds, 0.25)
        return self.texts()

    def fit(self) -> dict:
        """Return what the watcher of the tabs says of this bar: its width, and what has given way."""
        try:
            return json.loads((self.dg / "ws" / PANEL / "fit").read_text())
        except (OSError, ValueError):
            return {}

    def fitted(self, width: float, seconds: float = 12.0, still: float = 1.2) -> bool:
        """Wait until the bar has the width of the screen, and its readings stand still. `unrest` says why not."""
        last, since, was = None, 0.0, {}
        flips, moves = Counter(), Counter()

        def same() -> bool:
            nonlocal last, since, was
            frame, fit = self.frame(), self.fit()
            now = frame and (frame[0], [(x, w) for x, w, _t in frame[3]], fit)
            if now != last:
                wide = {t.split()[0]: w for _x, w, t in frame[3] if t.split()} if frame else {}
                if now and last:
                    flips.update(set(fit.get("out", ())) ^ set(last[2].get("out", ())))
                    moves.update(k for k, w in wide.items() if was.get(k, w) != w)
                last, since, was = now, time.monotonic(), wide
            return bool(now) and abs(frame[0] - width) < 2 and abs(fit.get("width", 0) - width) < 2 and time.monotonic() - since > still
        ok, frame, fit = bool(until(same, seconds, 0.1)), self.frame(), self.fit()
        often = lambda c: ", ".join(k.upper() for k, n in c.most_common() if n > 2)
        self.unrest = "" if ok else (
            "there is no bar" if not frame else
            f"it is too wide: {frame[0]:.0f} px on a screen of {width:.0f}" if frame[0] - width >= 2 else
            f"it is {frame[0]:.0f} px on a screen of {width:.0f}" if width - frame[0] >= 2 else
            f"what gives way comes and goes: {often(flips)}" if often(flips) else
            f"the width of {often(moves)} keeps changing" if often(moves) else
            f"it has made its room for {fit.get('width', 0):.0f} px, on a screen of {width:.0f}")
        return ok

    def sound(self) -> None:
        """A sound server with nowhere to play, at 40 %: VOL has something to say."""
        def asks(*cmd: str) -> bool:
            try:
                return subprocess.run(cmd, **QUIET, timeout=2).returncode == 0
            except subprocess.TimeoutExpired:
                return False
        if shutil.which("pipewire") is None:
            return
        for cmd in (["pipewire"], ["wireplumber", "-p", "policy"], ["pipewire-pulse"]):
            subprocess.Popen(cmd, **QUIET)
            until(lambda: False, 0.7)
        asks("pw-cli", "create-node", "adapter", SINK)
        until(lambda: asks("wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.40") and any(t.startswith("VOL 40") for *_, t in self.texts()), 8, 0.2)
