"""The made-up readings of the bar in the box (_bar.py).

The box's copy of lib/digitalis/bar_modules.py ends with a call of into(). The figures then come from
the file NOW, and how they are drawn doesn't change.
"""
from __future__ import annotations

import json
from pathlib import Path

NOW = Path("/run/box/bar.json")
# Each figure of the system module (SYSTEM in bar_modules.py) needs one here.
READS = {"cpu": 12, "mem": 35, "temp": 58, "igpu": 18, "dgpu": "off", "net": ["17K", "2K"], "llm": "Qwen3", "week": 67.0, "kbd": True}
UNITS = {"temp": "°"}                                # other numbers are per cent. A text stays as it is


def now(key: str):
    return json.loads(NOW.read_text())[key]


def into(m) -> None:
    """Have the module bar_modules read NOW."""
    turn = [0]

    class SystemFigures(m.SystemFigures):
        def read(self) -> dict:
            out = {}
            for key, *_ in m.SYSTEM:
                v = now(key)
                if key == "dgpu":
                    self.dgpu_at = -1e9              # it is asked each time, not every 5 s
                    out[key] = super().read()[key]
                elif v is not None:
                    out[key] = v if isinstance(v, str) else f"{v}{UNITS.get(key, '%')}", m.labels.level(key, v) if key in m.labels.LEVELS else ""
            return out

    def dgpu():
        v = now("dgpu")
        return lambda: ("suspended" if v == "off" else "active", [], {"temp": 60, "util": int(v[:-1])} if v.endswith("%") else None)

    def rate(_bps: float) -> str:
        turn[0] += 1
        return now("net")[(turn[0] - 1) % 2]
    m.SystemFigures, m.dgpu_reader, m.rate_short = SystemFigures, dgpu, rate
    m.default_iface = lambda: "lo"
    m.have = lambda name: bool(now("llm")) if name == "ollama" else True
    m.ollama_loaded = lambda *_a: [{"name": now("llm")}] if now("llm") != "idle" else []
    m.kbd_present = lambda: now("kbd")
    m.running_pid = lambda _name: 1
    m.claude_present = lambda: now("week") is not None
    m.claude_usage = lambda: {"ok": True, "limits": [{"name": "WEEK", "pct": now("week")}], "week": now("week")}
