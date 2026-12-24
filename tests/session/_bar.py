"""The bar in the box, with readings that the test gives it.

`enter_bar(__file__)`, `Bar()`, then `bar.say(cpu=9, …)`, `bar.power(…)`. Waybar and the modules are
the real ones. Only the source of the numbers is made up.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

from _rig import PANEL, REPO, SAY, Path, Session, enter, running, until

NOW = SAY / "bar.json"
POWER = "/sys/class/power_supply"
MODULES = "lib/digitalis/bar_modules.py"
CONFIG = "templates/waybar-config.jsonc"
QUIET = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
SINK = "{ factory.name=support.null-audio-sink node.name=nowhere media.class=Audio/Sink object.linger=true audio.position=[FL FR] }"
READS = {"cpu": 12, "mem": 35, "temp": 58, "igpu": 18, "dgpu": "off", "net": ["17K", "2K"], "llm": "Qwen3", "week": 67.0, "kbd": True}
# appended to the box's copy of bar_modules.py: the readings come from NOW, how they are drawn
# doesn't
FAKE = f'''

def _now():
    return json.loads(Path("{NOW}").read_text())
def _dgpu():
    v = _now()["dgpu"]
    return lambda: ("suspended" if v == "off" else "active", [], {{"temp": 60, "util": int(v[:-1])}} if v.endswith("%") else None)
dgpu_reader = _dgpu
default_iface = lambda: "lo"
_turn = [0]
def rate_short(_bps):
    _turn[0] += 1
    return _now()["net"][(_turn[0] - 1) % 2]
have = lambda name: bool(_now()["llm"]) if name == "ollama" else True
ollama_loaded = lambda *a: [{{"name": _now()["llm"]}}] if _now()["llm"] != "idle" else []
kbd_present = lambda: _now()["kbd"]
running_pid = lambda name: 1
def _claude():
    w = _now()["week"]
    return {{"ok": True, "limits": [{{"name": "WEEK", "pct": w}}], "week": w}}
claude_present = lambda: _now()["week"] is not None
claude_usage = _claude
'''


def enter_bar(file: str, seconds: float = 90, *writable: str) -> None:
    enter(file, seconds, writable=(MODULES, *writable), binds={POWER: "power"})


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
        f = Path.home() / "digitalis" / MODULES
        text = f.read_text()
        meter = "            ig = igpu.read()\n"
        assert text.count(meter) == 1
        f.write_text(text.replace(meter, meter + '            n = _now()\n            cpu, mem, temp, ig, gpu_at = n["cpu"], n["mem"], n["temp"], (n["igpu"],), 0.0\n').replace(
            "gpu_at >= 5", "gpu_at >= 0") + FAKE)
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
