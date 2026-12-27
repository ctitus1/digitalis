"""A window is pinned as Hyprland does it only on a screen that can't go (lib/digitalis/pins.py)."""
from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()

PANEL, TV = {"id": 0, "name": "eDP-1", "activeWorkspace": {"id": 1, "name": "1"}}, {"id": 1, "name": "DP-1", "activeWorkspace": {"id": 4, "name": "4"}}
OFF, ON = "dispatch tagwindow -pinned address:a", "dispatch tagwindow +pinned address:a"
PIN = "dispatch pin address:a"


def told(screen: dict, pinned: bool, tag: bool, ws: int = 0, rules: str = "", **more) -> list[str]:
    c = {"address": "a", "monitor": screen["id"], "pinned": pinned, "tags": ["pinned"] * tag, "floating": True, "fullscreen": 0,
         "workspace": {"id": ws or screen["activeWorkspace"]["id"]}, **more}
    return dg.steps([c], [PANEL, TV], dg.fate(rules))


def test_pinned_only_where_the_screen_stays() -> None:
    assert told(PANEL, True, False) == []
    assert told(TV, True, False) == [PIN, ON]                                   # it could be unplugged
    assert told(PANEL, True, False, rules="monitor = eDP-1, disable") == [PIN, ON]
    assert told(PANEL, True, False, rules="monitor = eDP-1, preferred, auto, 1, mirror, DP-1") == [PIN, ON]
    assert told(PANEL, False, True) == [OFF, PIN]                               # back on the panel


def test_it_comes_along() -> None:
    assert told(TV, False, True) == [] and told(TV, False, False, ws=9) == []
    assert told(TV, False, True, ws=9)[0] == "dispatch movetoworkspacesilent 4,address:a"
    assert told(TV, False, True, ws=9, fullscreen=2) == []


def test_the_key_takes_the_pin_off_again() -> None:
    assert told(TV, True, True) == [PIN, OFF]
    assert told(TV, False, True, floating=False) == [OFF]


run(dict(globals()))
