#!/usr/bin/env python3
"""POWER: SLEEP runs `digitalis sleep` and never systemctl.

That suspends only a session that Hyprland says is locked (tests/core).
"""
import types

from pathlib import Path

from _rig import panels, run, world

world(display=False)
q = panels("power")


def test_what_the_buttons_start() -> None:
    did = []
    q.launch = lambda *cmd: did.append(cmd) or True
    q.GLib = types.SimpleNamespace(timeout_add=lambda _ms, then: then())
    panel = types.SimpleNamespace(app=types.SimpleNamespace(close=lambda: None), arm={},
                                  act_btns=dict.fromkeys(("lock", "suspend"), (None, None, "")))
    for key in ("lock", "suspend"):
        q.Power.session(panel, key)
    assert [Path(cmd[0]).name for cmd in did] == ["lock.sh", "dg"] and did[1] == (q.DG, "sleep"), did


def test_the_charger_has_a_mark() -> None:

    from common import charge, labels
    assert {k: charge.STATES.get(k) for k in labels.BATTERY} == {
        k: {"Charging": "charging", "Full": "plugged", "Not charging": "plugged"}.get(k) for k in labels.BATTERY}
    bar = (Path(charge.MARKS).parents[1] / "templates" / "waybar-config.jsonc").read_text()
    assert "\uf0e7</span>" in bar and "\uf1e6</span>" in bar
    for name in set(charge.STATES.values()):
        assert (charge.MARKS / f"{name}-symbolic.svg").is_file(), name


if __name__ == "__main__":
    run(globals())
