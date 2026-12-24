"""libadwaita's accent name for a hue (adw_slot in palette/gtktheme.py).

A custom hue, saved or on the slider, and IRIDIUM's take the nearest of all ten names, so a running
Files is at most about 23 degrees off. A built-in mode keeps its own name. Only pure functions run:
nothing is written or started.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "palette" / file)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pb = _load("digitalis_palette", "build.py")
gt = _load("digitalis_gtktheme", "gtktheme.py")
MAX_OFF = 24            # half the widest gap of names (177 to 224), rounded up


def _off(a: float, b: float) -> float:
    return min((a - b) % 360, (b - a) % 360)


def test_custom_and_iridium() -> None:
    worst = 0.0
    for h in range(0, 360, 5):
        m = pb.custom_mode("custom", h)
        hue = pb.hex_to_oklch(m["primary_fill"])[2]
        best = min(_off(hue, x) for x in gt.ADW_HUES.values())
        for drift in (False, True):         # the custom hue, IRIDIUM: one mapping
            name = gt.adw_slot("custom", dict(m, drift=drift), pb)
            off = _off(hue, gt.ADW_HUES[name])
            assert off <= best + 1e-9, (h, drift, name, off, best)
            assert off <= MAX_OFF, (h, drift, name, off)
            worst = max(worst, off)
    print(f"custom hues 0-355 step 5: worst {worst:.1f} degrees off the nearest of ten")


def test_builtins() -> None:
    for n in gt.ADW_BUILTIN:
        assert gt.adw_slot(n, {"primary_fill": "#000000"}, pb) == n


if __name__ == "__main__":
    test_custom_and_iridium()
    test_builtins()
    print("ok")
