"""The quick panels with readings that the test gives them (quick_shots.py).

It is the real program, but Wi-Fi, Bluetooth, sound, Claude, Ollama and the keyboard are what NOW
says.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
NOW = Path("/run/box/quick.json")
sys.path[:0] = [str(REPO / "widgets" / "quick"), str(REPO / "widgets"), str(REPO / "tests" / "quick")]

from _drives import Monitor, Volume  # noqa: E402
from panels import ai, audio, bluetooth, drives, lighting, network, power, wallpaper  # noqa: E402
from panels.app import Quick  # noqa: E402


def now(key: str):
    return json.loads(NOW.read_text())[key]


def sound() -> dict:
    d = now("audio")
    return {**d, "virtual": {}, "apps": [(i, n, tuple(v)) for i, n, v in d["apps"]], **{k: tuple(d[k]) if d[k] else None for k in ("out", "in")}}


network.Network.read = classmethod(lambda _cls, rescan=False: {**now("network"), "rescan": rescan})
bluetooth.Bluetooth.read = classmethod(lambda _cls: now("bluetooth"))
audio.Audio.read = staticmethod(sound)
ai.AI.read_usage = staticmethod(lambda: now("claude"))
ai.AI.fetch = lambda self: None
ai.AI.read_ollama = staticmethod(lambda: now("ollama"))
power.Power.read_profile = staticmethod(lambda: now("profile"))
wallpaper.WallPicker.library = lambda self: now("library")
drives._monitor = Monitor(*(Volume(name, "/run", mounted) for name, mounted in now("drives")))
drives.follow = lambda: False
real = lighting.out
lighting.out = lambda *cmd, **kw: json.dumps(now("keyboard")) if "kbd" in cmd else real(*cmd, **kw)

if __name__ == "__main__":
    Quick(None).run([])
