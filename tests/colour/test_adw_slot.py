"""libadwaita's accent name for a hue (adw_slot in palette/gtktheme.py).

A custom hue, saved or on the slider, and IRIDIUM's take the nearest of all ten names, so a running
Files is at most about 23 degrees off. A built-in mode keeps its own name. An app that starts now has
the present colours. Only pure functions run: nothing is written or started.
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
HUES = gt.adw_hues(pb)
_names = sorted(HUES.values())
MAX_OFF = max((b - a) % 360 for a, b in zip(_names, [*_names[1:], _names[0]], strict=True)) / 2 + 1    # half the widest gap


def _off(a: float, b: float) -> float:
    return min((a - b) % 360, (b - a) % 360)


def test_custom_and_iridium() -> None:
    worst = 0.0
    for h in range(0, 360, 5):
        m = pb.custom_mode("custom", h)
        hue = pb.hex_to_oklch(m["primary_fill"])[2]
        best = min(_off(hue, x) for x in HUES.values())
        for drift in (False, True):         # the custom hue, IRIDIUM: one mapping
            name = gt.adw_slot("custom", dict(m, drift=drift), pb)
            off = _off(hue, HUES[name])
            assert off <= best + 1e-9, (h, drift, name, off, best)
            assert off <= MAX_OFF, (h, drift, name, off)
            worst = max(worst, off)
    print(f"custom hues 0-355 step 5: worst {worst:.1f} degrees off the nearest of ten")


def test_builtins() -> None:
    for n in gt.adw_builtin(pb):
        assert gt.adw_slot(n, {"primary_fill": "#000000"}, pb) == n


def test_an_app_that_starts_now_has_the_present_colours() -> None:
    fixed = {n: pb.build_mode(n, m)[0] for n, m in pb.SPEC["mode"].items()}
    between = next(h for n, h in HUES.items() if n not in fixed)
    mine = pb.custom_mode("mine", between + 5, 250, 100)
    for h in range(0, 360, 5):
        own = pb.custom_mode("custom", h, 250, 40)
        modes = {**fixed, "mine": mine, "custom": own}
        assert gt.adw_slots(modes, "custom", pb)[gt.adw_slot("custom", own, pb)] == own, h
    # A running app shows a saved mode between the built-in ones as it is. Each built-in one keeps its name.
    for mode in fixed:
        slots = gt.adw_slots(modes, mode, pb)
        assert {n: slots[n] for n in fixed} == fixed and slots[gt.adw_slot("mine", mine, pb)] == mine
    # IRIDIUM's hue has moved on when somebody picks the built-in mode.
    drift = {**pb.custom_mode("rainbow", 224), "drift": True}
    assert gt.adw_slots({**fixed, "rainbow": drift}, "rainbow", pb)["blue"] == fixed["blue"]


if __name__ == "__main__":
    test_custom_and_iridium()
    test_builtins()
    test_an_app_that_starts_now_has_the_present_colours()
    print("ok")
