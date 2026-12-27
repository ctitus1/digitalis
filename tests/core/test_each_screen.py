"""Each screen's own settings: what is taken from state.json, and the rules that Hyprland gets."""
from __future__ import annotations

import contextlib
import fcntl
import io
import json
import os
import sys
import types

from _sandbox import digitalis, patched, run, sandbox

root = sandbox()
dg = digitalis()
PORTS = {"eDP-1": True, "HDMI-A-1": False, "DP-1": False}


def out(name: str, n: int, desc: str = "", **more) -> dict:
    return {"id": n, "name": name, "description": desc, "width": 1920, "height": 1080, "refreshRate": 60.0, "scale": 1.0, "x": 1920 * n, "y": 0,
            "transform": 0, "mirrorOf": "none", "disabled": False, "availableModes": ["1920x1080@60.00Hz", "1920x1080@59.94Hz"], **more}


PANEL, TV, DESK = out("eDP-1", 0, "BOE Panel"), out("HDMI-A-1", 1, "LG TV 123"), out("DP-1", 2, "Dell U27 9")


def rules(screens: dict, *outs: dict, mode: str = "extend") -> dict[str, str]:
    d = dg.display_settings({"display": {"mode": mode, "screens": screens}})
    return dict(r.split(", ", 1) for r in dg.screen_rules(d, list(outs)))


def own(how: str, **more) -> dict:
    return {"as": how, "res": "1920x1080@60", "scale": "1", "at": "0x0", "turn": 0, **more}


def test_what_is_taken() -> None:
    d = dg.display_settings({"display": {"screens": {"A, B": own("off"), "x": 3, "ok": {"as": "mirror:", "res": "big", "scale": "9", "at": "1,2", "turn": 9},
                                                     "tv": own("mirror:ok", turn=3)}}})["screens"]
    assert d == {"ok": dg.SCREEN_DEFAULT, "tv": own("mirror:ok", turn=3)}, d
    assert dg.display_settings({"display": {"screens": [1]}})["screens"] == {}


def test_a_screen_keeps_its_settings_on_another_port() -> None:
    assert dg.screen_keys([PANEL, TV]) == {"eDP-1": "BOE Panel", "HDMI-A-1": "LG TV 123"}
    twins = [out("DP-1", 1, "Dell"), out("DP-2", 2, "Dell"), out("DP-3", 3, "a, b"), out("DP-4", 4)]
    assert dg.screen_keys(twins) == {n: n for n in ("DP-1", "DP-2", "DP-3", "DP-4")}      # can't be told apart, or can't stand in a rule
    assert "HDMI-A-1" in rules({"LG TV 123": own("extend")}, PANEL, TV)
    assert "desc:LG TV 123" in rules({"LG TV 123": own("extend")}, PANEL)                 # away: right at once when it comes
    assert "DP-4" in rules({"DP-4": own("extend")}, PANEL)
    # desc:LG TV also fits LG TV 123, and Hyprland takes the last rule that fits
    order = list(rules({"LG TV 123": own("extend"), "LG TV 12": own("off"), "LG TV": own("off")}, PANEL, TV))
    assert order == ["desc:LG TV", "desc:LG TV 12", "HDMI-A-1"], order


def test_mirroring_any_screen() -> None:
    r = rules({"LG TV 123": own("mirror:Dell U27 9"), "Dell U27 9": own("extend", at="1920x0")}, PANEL, TV, DESK)
    assert r["HDMI-A-1"] == "1920x1080@60, auto, 1, mirror, DP-1", r
    assert "mirror" not in r["DP-1"] and "1920x0" in r["DP-1"]
    chain = rules({"LG TV 123": own("mirror:Dell U27 9"), "Dell U27 9": own("mirror:BOE Panel")}, PANEL, TV, DESK)
    assert all(v.endswith("mirror, eDP-1") for v in chain.values()), chain                # Hyprland can't mirror a mirror
    ring = rules({"LG TV 123": own("mirror:Dell U27 9"), "Dell U27 9": own("mirror:LG TV 123")}, PANEL, TV, DESK)
    assert not any("mirror" in v for v in ring.values()), ring
    assert "mirror" not in rules({"LG TV 123": own("mirror:Dell U27 9")}, PANEL, TV)["HDMI-A-1"]       # it isn't there
    assert "mirror" not in rules({"LG TV 123": own("mirror:BOE Panel"), "BOE Panel": own("off")}, PANEL, TV)["HDMI-A-1"]


def test_one_screen_is_always_on() -> None:
    off = {"BOE Panel": own("off"), "LG TV 123": own("extend")}
    assert rules(off, PANEL, TV)["eDP-1"] == "disable"
    assert rules(off, PANEL)["eDP-1"] != "disable"                                        # unplugged: the panel comes back
    with patched(kernel_ports=lambda: PORTS):
        dg.write_display_conf({"display": {"screens": off}}, outs=[])
    assert "disable" not in (dg.CURRENT / "display.conf").read_text()


def test_places_hold_together() -> None:
    """The one in the middle is unplugged, or a new one comes where another lies: no gap, no overlap."""
    row = {"BOE Panel": own("extend"), "LG TV 123": own("extend", at="1920x0"), "Dell U27 9": own("extend", at="3840x0")}
    at = lambda *outs: {k: v.split(", ")[1] for k, v in rules(row, *outs).items() if not k.startswith("desc:")}
    assert at(PANEL, TV, DESK) == {"eDP-1": "0x0", "HDMI-A-1": "1920x0", "DP-1": "3840x0"}
    assert at(PANEL, DESK) == {"eDP-1": "0x0", "DP-1": "1920x0"}
    row["LG TV 123"] = own("extend", at="100x100")
    assert at(PANEL, TV) == {"eDP-1": "0x0", "HDMI-A-1": "100x1080"}, "the shortest way out"


def test_turned() -> None:
    assert rules({"LG TV 123": own("extend", at="1920x0", turn=1)}, PANEL, TV)["HDMI-A-1"] == "1920x1080@60, 1920x0, 1, transform, 1"


def test_never_from_one_mirror_straight_to_another() -> None:
    """A screen that mirrored another is switched off before it does anything else (leave_mirror says why)."""
    showing = [PANEL, {**TV, "mirrorOf": "2"}, DESK]
    for how, off in (("mirror:Dell U27 9", []), ("mirror:BOE Panel", ["HDMI-A-1,disable"]), ("extend", ["HDMI-A-1,disable"]), ("off", ["HDMI-A-1,disable"])):
        sent = []
        d = dg.display_settings({"display": {"screens": {"LG TV 123": own(how)}}})
        with patched(display_settings=lambda _st=None, d=d: d, kernel_ports=lambda: PORTS, hyprctl=lambda *a, sent=sent: sent.append(a[-1]),
                     hypr_outputs=lambda *_a, **_k: [{**TV, "disabled": True}]):
            dg.leave_mirror(showing, dg.fate(dg.display_conf(outs=showing)))
        assert sent == off, (how, sent)


def said(*args: str, outs: list[dict], stdin: str = "") -> tuple[int, str]:
    text, (r, w) = io.StringIO(), os.pipe()
    os.write(w, stdin.encode())
    os.close(w)
    with patched(hypr_outputs=lambda *_a, **_k: outs, kernel_ports=lambda: PORTS, hyprctl=lambda *_a: None, wait_for=lambda *_a: outs), os.fdopen(r) as sys.stdin, \
            contextlib.redirect_stdout(text), contextlib.redirect_stderr(text):
        try:
            dg.cmd_display(list(args))
        except dg.Fail as e:
            return e.status, str(e)
        except SystemExit as e:
            return int(e.code or 0), text.getvalue()
    return 0, text.getvalue()


def test_the_command() -> None:
    outs = [PANEL, TV, DESK]
    assert said("screen", "hdmi-a-1", "mirror", "DP-1", "res", "1280x720", outs=outs)[0] == 0
    d = dg.display_settings()
    assert d["screens"]["LG TV 123"]["as"] == "mirror:Dell U27 9" and d["screens"]["LG TV 123"]["res"] == "1280x720"
    assert d["screens"]["BOE Panel"]["as"] == "extend", "the others stay as they are"
    for bad in (("HDMI-A-1", "mirror", "HDMI-A-1"), ("HDMI-A-1", "turn", "45"), ("HDMI-A-1", "scale"), ("HDMI-A-1",), ("VGA-1", "off")):
        assert said("screen", *bad, outs=outs)[0], bad
    assert said("screen", "eDP-1", "off", outs=[PANEL])[0] == 1                            # the only one
    assert said("mirror", outs=outs)[0] == 0                                               # Super+P: one choice for all
    d = dg.display_settings()
    assert d["mode"] == "mirror" and d["screens"]["LG TV 123"] == {**dg.SCREEN_DEFAULT, "res": "1280x720", "scale": "1"}, d
    assert "HDMI-A-1, 1280x720, auto, 1, mirror, eDP-1" in (dg.CURRENT / "display.conf").read_text()
    said("external", outs=outs)
    assert "eDP-1, disable" in (dg.CURRENT / "display.conf").read_text() and "eDP-1, 1920" not in (dg.CURRENT / "display.conf").read_text()
    assert said("apply", outs=outs, stdin="[1]")[0] == 2
    assert said("apply", outs=outs, stdin=json.dumps({"LG TV 123": own("off")}))[0] == 0
    assert dg.display_settings()["screens"]["LG TV 123"]["as"] == "off"


def test_a_size_of_its_own_stays_and_that_is_said() -> None:
    """After the Screens window every screen has one, and `display res` said that it had set it."""
    outs = [PANEL, TV, DESK]
    said("apply", outs=outs, stdin=json.dumps({"LG TV 123": own("extend"), "Dell U27 9": own("extend", res="1280x720@60")}))
    code, text = said("res", "1280x720@60", outs=outs)
    assert code == 0 and "HDMI-A-1 keeps its own, 1920x1080@60." in text and "display screen HDMI-A-1 res 1280x720@60" in text and "DP-1 keeps" not in text, text
    assert "display screen DP-1 scale auto" in said("scale", "default", outs=outs)[1]
    said("res", "default", outs=outs)


def test_what_nobody_keeps_goes_back() -> None:
    outs = [PANEL, TV]
    said("extend", outs=outs)
    before, new = dg.display_settings(), json.dumps({"LG TV 123": own("off")}) + "\n"
    assert said("apply", "9", outs=outs, stdin=new)[1].split() == ["applied", "undone"], "the window that asked is gone"
    assert dg.display_settings() == before
    assert said("apply", "9", outs=outs, stdin=new + "keep\n")[1].split() == ["applied", "kept"]
    assert dg.display_settings()["screens"]["LG TV 123"]["as"] == "off"
    assert said("apply", "0", outs=outs, stdin=new)[0] == 2


def test_a_trial_that_nobody_ends_goes_back() -> None:
    """`display apply` was killed, or the power went: what it asked about is still in state.json."""
    outs = [PANEL, TV]
    said("extend", outs=outs)
    before = dg.display_settings()
    with patched(hypr_outputs=lambda *_a, **_k: outs, kernel_ports=lambda: PORTS, hyprctl=lambda *_a: None, wait_for=lambda *_a: outs):
        with open(dg.RUN / "trial.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            dg.save_screens({"LG TV 123": own("off")}, trial=True)
            assert dg.on_trial() and dg.display_settings()["screens"]["LG TV 123"]["as"] == "off", "whoever asked is still there"
        dg.display_sync()
    assert not dg.on_trial() and dg.display_settings() == before
    said("apply", "9", outs=outs, stdin=json.dumps({"LG TV 123": own("off")}) + "\nkeep\n")
    assert not dg.on_trial(), "kept"


def test_the_others_stay_where_they_are() -> None:
    """One screen alone in what `display apply` reads: it isn't the only one there is."""
    said("extend", outs=[PANEL, TV])
    assert said("apply", outs=[PANEL, TV], stdin=json.dumps({"LG TV 123": {**own("extend"), "res": "1920x1080@60", "scale": "2", "at": "2048x0"}}))[0] == 0
    at = {k: v["at"] for k, v in dg.display_settings()["screens"].items()}
    assert at["LG TV 123"].partition("x")[0] != "0", at


def test_no_answer_is_not_no_screens() -> None:
    said("external", outs=[PANEL, TV])
    conf = dg.CURRENT / "display.conf"
    was = conf.read_text()
    assert "monitor" in was
    with patched(in_hyprland=lambda: True, kernel_ports=lambda: PORTS, hypr=types.SimpleNamespace(get=lambda *_a, **_k: None)):
        for ask in (dg.display_sync, lambda: dg.cmd_display(["extend"])):
            try:
                ask()
            except dg.Fail:
                continue
            raise AssertionError("it went on without knowing the screens")
    assert conf.read_text() == was and dg.display_settings()["mode"] == "external"


def test_cards_look_again() -> None:
    """Slides fill the TV, and Hyprland is too busy to say so at first."""
    slides = {"workspace": {"id": 2}, "fullscreen": 2, "mapped": True}
    outs, windows, sent = [{**PANEL, "activeWorkspace": {"id": 1}}, {**TV, "activeWorkspace": {"id": 2}}], [None, [slides]], []
    w = dg.DisplayWatch.__new__(dg.DisplayWatch)
    w.sync_at, w.aside, w.cards_at, w.CARDS_AGAIN, w.stream, w.changed, w.missed = None, None, 0.0, 0.0, None, False, False
    with patched(hypr_outputs=lambda *_a, **_k: outs, windows_now=lambda: windows.pop(0),
                 sh=lambda *a, **_k: sent.append(a) or types.SimpleNamespace(returncode=0)):
        w.fire()
        assert w.due is not None and not sent, "no answer isn't that nothing is fullscreen"
        w.fire()
    assert sent == [("makoctl", "mode", "-a", "aside")] and w.due is None


def test_cards_have_a_screen_to_go_to() -> None:
    """The kernel names no built-in screen, as in a virtual machine. With an empty name, the cards were over the slides."""
    from digitalis import own_parts
    hw = own_parts.hw()
    was, hw.panel_port = hw.panel_port, lambda: ""
    try:
        assert own_parts.mako_tokens(str)[0]["cards.panel"] == "eDP-1"
    finally:
        hw.panel_port = was


def test_the_person_goes_elsewhere_while_a_busy_hyprland_answers() -> None:
    """A screen has come, and what had the focus is to get it back. Not if the person moves on while that is asked."""
    def shown(on: str) -> list[dict]:
        return [{**o, "activeWorkspace": {"id": i, "name": str(i)}, "focused": o["name"] == on, "disabled": False} for i, o in enumerate((PANEL, TV), 1)]
    panel, tv = PANEL["name"], TV["name"]
    for event in (None, b"focusedmonv2>>x,2", b"monitorremovedv2>>1,x,"):
        w, sent, asked = dg.DisplayWatch.__new__(dg.DisplayWatch), [], []
        w.sync_at, w.cards_at, w.changed, w.went, w.missed, w.under, w.outs = 1.0, None, True, False, False, {}, shown(panel)
        w.stream = types.SimpleNamespace(lines=lambda _t, event=event, asked=asked: [event] if event and asked and not asked.clear() else [])

        def desks(outs: list[dict], asked=asked) -> dict:
            asked.append(1)                                  # the event comes during this request
            return {panel: {"shows": "1", "has": ["1"]}, tv: {"shows": "2", "has": ["2"]}}
        with patched(hypr_outputs=lambda *_a, **_k: shown(tv), desks_now=desks, dispatch=lambda *a, sent=sent: sent.append(a), display_sync=lambda _b: True,
                     hypr_json=lambda _w: {}, on_trial=lambda: False):
            w.fire()
        assert sent == ([] if event else [("workspace", "1")]), (event, sent)
        assert (w.sync_at is not None and w.changed) == (event is not None and event.startswith(b"monitor")), "another screen's event is not lost"


def test_one_of_two_alike() -> None:
    """Each has its settings under its port, and the one that is left has them there still."""
    one, two = out("DP-1", 1, "Dell"), out("DP-2", 2, "Dell")
    mine = {"DP-1": own("extend"), "DP-2": own("off")}
    assert rules(mine, one, two)["DP-2"] == "disable"
    assert rules(mine, two)["DP-2"] != "disable", "the only one there is"
    assert rules(mine, PANEL, two)["DP-2"] == "disable"


def test_laptop_only_needs_the_panel() -> None:
    d = dg.display_settings({"display": {"mode": "panel"}})
    ports = {"eDP-1": True, "HDMI-A-1": True}
    assert "HDMI-A-1, disable" in dg.display_rules(d, [PANEL, TV], ports)
    assert "HDMI-A-1, disable" not in dg.display_rules(d, [TV], ports), "Hyprland doesn't drive the panel"


def test_a_virtual_screen() -> None:
    """One that a program makes is a screen like any other: it's in the list while it's there, and keeps its settings."""
    wall = {**out("WALL", 1), "description": "", "make": "", "model": "", "availableModes": ["1920x1080@0.06Hz"]}
    rows = json.loads(said("json", outs=[PANEL, wall])[1])["screens"]
    assert [r["name"] for r in rows] == ["Built-in screen", "WALL"], rows
    slow = {**wall, "refreshRate": 0.06}
    assert json.loads(said("json", outs=[PANEL, slow])[1])["screens"][1]["now"]["res"] == "1920x1080", "its size counts, and 0.06 Hz doesn't"
    assert rows[0]["modes"] == ["1920x1080@60", "1920x1080@59.94"] and rows[1]["modes"] == list(dg.VIRTUAL_MODES)
    assert said("screen", "wall", "mirror", "eDP-1", "res", "2560x1440@120", outs=[PANEL, wall])[0] == 0
    assert dg.display_settings()["screens"]["WALL"]["as"] == "mirror:BOE Panel"
    assert [r["name"] for r in json.loads(said("json", outs=[PANEL])[1])["screens"]] == ["Built-in screen"], "gone with its program"
    away = rules({"WALL": own("extend")}, PANEL)
    assert "WALL" in away and "desc:WALL" in away, "its rule waits for it, whether that is a name or a description"
    assert said("screen", "wall", "off", outs=[PANEL])[0] == 2


run(globals())
