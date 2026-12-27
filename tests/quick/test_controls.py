#!/usr/bin/env python3
"""The panels' controls while a command is slow, fails or can't be read.

The last choice counts. An error is shown under its control until the panel opens again, and nothing
stays armed after the panel closes.
"""
import json
import os
import threading
import time

from _rig import App, panels, run, spin, world

world()
ai, clock, lighting, power, values = (panels(m) for m in ("ai", "clock", "lighting", "power", "values"))
STATUS = {"device": True, "writable": True, "effect": "flow", "layers": ["flow", "keys"], "brightness": 80, "speed": 50}


def lit(seg) -> list[str]:
    return [k for k, b in seg.btns.items() if b.has_css_class("on")]


def test_only_the_last_choice_is_sent() -> None:
    did, done, go = [], [], threading.Event()

    def command(v):
        did.append(v)
        assert go.wait(3)
        return v
    to = values.Choice(command, done.append)
    for v in "abcd":
        to(v)
    go.set()
    assert spin(lambda: done) and did == ["a", "d"] and done == ["d"] and not to.busy


def test_nothing_armed_outlives_the_panel() -> None:
    p = power.Power(App())
    armed = lambda: [k for k, (b, _t, _x) in p.act_btns.items() if b.has_css_class("armed")]     # noqa: E731
    p.session("reboot")
    p.session("poweroff")
    assert armed() == ["poweroff"] and p.act_btns["reboot"][1].get_text() == "RESTART"
    p.closed()
    assert not armed() and not p.arm
    did = []
    power.launch = lambda *cmd: did.append(cmd)
    p.pressed["poweroff"] = float("inf")               # a click, not a key held down
    p.session("poweroff")
    assert armed() == ["poweroff"] and not did


def test_a_profile_that_cant_be_set_says_so() -> None:
    p = power.Power(App())
    p.read_battery = lambda: {}
    says = ["balanced"]
    p.profile_reader.read = lambda: says[0]
    assert not p.profile.get_sensitive()
    p.profile_reader()
    assert spin(p.profile.get_sensitive) and lit(p.profile) == ["balanced"]
    power.run = lambda *_a, **_k: (False, "no")
    p.profile.btns["performance"].emit("clicked")
    assert spin(p.profile_note.get_visible) and spin(lambda: lit(p.profile) == ["balanced"])
    p.show_profile("balanced")                         # a live read leaves the note
    assert p.profile_note.get_visible()
    p.opened()
    assert not p.profile_note.get_visible()
    p.show_profile("")
    assert not p.profile.get_sensitive() and p.profile_note.get_visible()


def test_a_machine_without_a_battery() -> None:
    """Without a battery there is no figure and no row for the charger.

    Its timers always count (hold_awake in lib/digitalis/watch.py).
    """
    real = power.hw.batteries
    try:
        for bats, there in (([], False), ([power.hw.Path("/nowhere/BAT1")], True)):
            power.hw.batteries = lambda bats=bats: bats
            p = power.Power(App())
            assert p.ac_seg.is_ancestor(p.body) == there == p.level.is_ancestor(p.body)
            assert p.lock_seg.is_ancestor(p.body) and p.sleep_seg.is_ancestor(p.body)
    finally:
        power.hw.batteries = real


def test_a_battery_of_odd_figures() -> None:
    p = power.Power(App())
    p.show_battery({"cap": 24.9, "status": "Discharging", "pw": float("nan"), "en": None, "full": "x"})
    assert p.pct.get_text() == "24%" and p.pct.has_css_class("warn") and p.level.has_css_class("warn")
    p.show_battery({"cap": None, "status": None})
    assert p.pct.get_text() == "—" and not p.level.get_visible() and not p.pct.has_css_class("warn")


def test_lighting_says_only_what_it_knows() -> None:
    p = lighting.Lighting(App())
    segs = lambda: [k for s in p.rows for k in lit(s)]                 # noqa: E731
    assert not p.controls.get_sensitive() and p.bright.val.get_text() == "—"
    p.show(STATUS)
    assert segs() == ["flow", "keys"] and p.controls.get_sensitive() and p.bright.val.get_text() == "80%"
    p.show({**STATUS, "effect": "stopped"})
    assert segs() == [] and p.controls.get_sensitive() and not p.bright.get_sensitive() and not p.speed.get_sensitive()
    p.show({**STATUS, "layers": None, "brightness": None, "speed": "nan"})
    assert segs() == ["none"] and p.bright.val.get_text() == p.speed.val.get_text() == "—"
    p.show(STATUS)
    p.show(json.JSONDecodeError("x", "", 0))
    assert segs() == [] and not p.controls.get_sensitive()


def test_lighting_clicks_add_up_and_a_failure_is_under_its_row() -> None:
    did, go = [], threading.Event()

    def kbd(*args) -> None:
        did.append(args)
        assert go.wait(3)
        if len(did) == 2:
            raise RuntimeError("no answer")
    lighting.Lighting.kbd = staticmethod(kbd)
    p = lighting.Lighting(App())
    p.reader.read = lambda: STATUS
    p.show(STATUS)
    for r, k in ((0, "solid"), (1, "rainbow"), (2, "wave")):
        p.rows[r].btns[k].emit("clicked")
    p.show(STATUS)                                     # read before they landed: it changes nothing
    go.set()
    assert spin(p.errs["tops"].get_visible) and not p.errs["beds"].get_visible()
    assert did == [("flow+solid+keys",), ("flow+solid+rainbow+wave+keys",)], did
    assert spin(lambda: lit(p.rows[0]) == ["flow"])
    p.opened()
    assert not p.errs["tops"].get_visible()


def test_a_board_that_isnt_set_up_shows_nothing_it_isnt_doing() -> None:
    p = lighting.Lighting(App())
    p.show({**STATUS, "writable": False})
    assert not any(map(lit, p.rows)) and not p.controls.get_sensitive() and not p.about.get_visible()
    assert p.bright.val.get_text() == p.speed.val.get_text() == lighting.NONE and p.last_sub == "not set up"
    p.show(STATUS)
    assert lit(p.rows[0]) == ["flow"] and p.controls.get_sensitive() and p.bright.val.get_text() == "80%"


def test_the_limits() -> None:
    p = ai.AI(App())
    p.show_claude({"limits": [{"name": "WEEK", "pct": 43}, {"name": "WEEK", "pct": 93.55}, {"name": "X", "pct": "nan"}, {"name": "Y"}, 3]})
    said = [(v.get_text(), v.has_css_class("bad"), lv.get_value(), when.get_visible()) for v, lv, when in p.lrows]
    assert said == [("43%", False, 43.0, False), ("93.5%", True, 93.5, False)], said
    p.show_claude({"limits": [{"name": "WEEK", "pct": 99.97}]})
    assert p.lrows[0][0].get_text() == "99.9%"
    p.show_claude({"limits": {"name": "WEEK"}, "error": "off: `digitalis claude-usage on` shows <it>"})
    assert not p.lrows and p.c_err.get_text() == "Off: digitalis claude-usage on shows <it>"


def test_where_a_model_is_and_the_keyboards_place() -> None:
    os.environ["OLLAMA_HOST"] = "127.0.0.1:9"          # the panel has its models only where there is an Ollama
    p = ai.AI(App())
    del os.environ["OLLAMA_HOST"]
    win = ai.Gtk.Window(child=p.box)
    p.has_claude = False
    d = {"up": True, "count": 3, "loaded": [{"name": n, "size_vram": v} for n, v in (("a", 2**30), ("b", 0), ("c", None))]}
    p.show_ollama(d)
    row = {n: p.model_rows.rows[n][1] for n in "abc"}
    assert [row[n][1].get_text() for n in "abc"] == ["1.0 GiB", "CPU", "—"]
    ai.ollama_get = lambda *_a: {}
    p.ollama.read = lambda: d
    win.present()
    for n, then in (("a", "b"), ("c", "b")):
        row[n][0].grab_focus()
        p.unload(n)
        assert win.get_focus() is row[then][0] and not row[n][0].has_css_class("current"), n
    row["b"][2].press()
    assert row["b"][2].on()
    p.closed()
    assert not row["b"][2].on()
    win.destroy()


def test_the_calendar_is_to_look_at() -> None:
    p = clock.Calendar(App())
    win = clock.Gtk.Window(child=p.box)
    win.present()
    p.refresh()
    assert "week" not in p.date.get_text() and not p.dnd.get_sensitive()
    stops, w = [], None
    for _ in range(4):
        win.child_focus(clock.Gtk.DirectionType.TAB_FORWARD)
        w = win.get_focus()
        stops.append(w)
    assert all(isinstance(w, clock.Gtk.Button) and not w.get_has_tooltip() for w in stops) and len(set(stops)) == 4, stops
    clock.run = lambda *_a, **_k: (False, "no")
    p.show_dnd((False, [], []))
    p.dnd_reader.read = lambda: (False, [], [])
    p.dnd.set_active(True)
    assert spin(p.dnd_err.get_visible) and spin(lambda: not p.dnd.get_active())
    told = lambda: p.missed.get_visible() and p.missed_note.get_text()     # noqa: E731
    for on, gone, there, said in ((True, [3], [4], False), (True, [3, 4, 5, 6], [7], False), (False, [3, 4, 5, 6], [7], "2 notifications came meanwhile"),
                                  (False, [4, 5], [6, 7], "1 notification came meanwhile"), (True, [1], [], False), (False, [1], [], False)):
        p.show_dnd((on, gone, there))
        assert told() == said, (on, gone, there, told())
    win.destroy()


def test_do_not_disturb_outlives_mako() -> None:
    """The panels started while it was on, as after an update. Then mako starts anew, without it."""
    did, on = [], [True]
    was = clock.Calendar.read_dnd, clock.run
    clock.Calendar.read_dnd = staticmethod(lambda: (on[0], [], []))
    clock.run = lambda *cmd, **_k: (did.append(cmd), (True, ""))[1]
    try:
        p = clock.Calendar(App())
        p.mako_came()                                  # as GLib says at the start
        assert spin(lambda: p.quiet) and not did
        on[0] = False
        p.mako_came()
        assert spin(lambda: did) and did == [("makoctl", "mode", "-a", "dnd")], did
    finally:
        clock.Calendar.read_dnd, clock.run = staticmethod(was[0]), was[1]


def test_the_time_panel_follows_a_new_time_zone() -> None:
    """The panel stays loaded from login on.

    (TZ stands in for /etc/localtime: the C library keeps both.)
    """
    was = os.environ.get("TZ")
    p = clock.Calendar(App())
    try:
        for zone in ("AAA+11", "BBB-12"):              # 23 h apart: the day differs at almost any time
            os.environ["TZ"] = zone
            p.opened()
            away = time.gmtime(time.time() - 3600 * int(zone[3:]))
            assert p.last_sub == zone[:3] and p.time.get_text()[:2] == f"{away.tm_hour:02}", (zone, p.time.get_text())
            assert p.cal.get_date().get_day_of_month() == away.tm_mday, zone
    finally:
        p.closed()
        os.environ.pop("TZ") if was is None else os.environ.update(TZ=was)
        time.tzset()


if __name__ == "__main__":
    run(globals())
