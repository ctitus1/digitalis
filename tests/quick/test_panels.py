#!/usr/bin/env python3
"""What the panels say when something can't be read, and a panel taller than its screen."""
import contextlib
import io
import json
import os
import subprocess
import threading
import time

from _rig import App, panels, run, spin, world

world()
audio, display, ui, base, hover = (panels(m) for m in ("audio", "display", "ui", "base", "hover"))
from common import labels  # noqa: E402
from gi.repository import GLib, Gtk  # noqa: E402


def test_the_reason_in_words() -> None:
    """A program's own answer is shown; an error of Python's never is."""
    assert base.why(KeyError("info")) == "" and base.why(TypeError("x")) == ""
    assert base.why(base.Unread("No answer")) == "No answer"
    assert base.why(subprocess.TimeoutExpired(["/usr/bin/nmcli", "dev"], 3)) == "nmcli didn't answer"


def test_a_failed_read() -> None:
    """The head says that a read failed, and the reason is below.

    The log has it once, and the next good read clears it.
    """
    p = audio.Audio(App())
    log = io.StringIO()
    with contextlib.redirect_stderr(log):
        p.show(KeyError("info"))
        assert p.last_sub == "Couldn't refresh" and p.sub_bad and not p.problem_note.get_visible()
        p.show(base.Unread("Couldn't read sound devices. Retrying…"))
        p.show(base.Unread("Couldn't read sound devices. Retrying…"))
        assert p.problem_note.get_visible() and "sound devices" in p.problem_note.get_text()
    assert log.getvalue().count("Unread") == 1 and "KeyError" in log.getvalue()
    p.show({"out": None, "in": None, "sinks": [], "sources": [], "apps": []})
    assert not p.sub_bad and not p.problem_note.get_visible()


def test_no_device_no_slider() -> None:
    p = audio.Audio(App())
    p.show({"out": None, "in": None, "sinks": [(1, "Speakers", "", True)], "sources": [], "apps": []})
    assert p.out.get_visible() and not p.out.get_sensitive()   # there, and its volume unknown: never 0 %
    assert not p.mic.get_visible()


def test_a_colour_without_a_name() -> None:
    p = display.Display(App())
    ran, real = [], display.bg
    display.bg = lambda fn, done=None: ran.append(fn)
    try:
        p.save()
        assert ran == [] and p.name_entry.has_css_class("bad")
        p.name_entry.set_text("teal")
        p.save()
        assert len(ran) == 1
    finally:
        display.bg = real


def test_a_background_of_its_own_is_kept() -> None:
    """The card names it, and SAVE takes it along. Without one, there is no row for it."""
    p = display.Display(App())
    display.THEMES.parent.mkdir(parents=True, exist_ok=True)
    ran, real = [], (display.bg, display.run, display.state)
    display.bg, display.run = lambda fn, done=None: fn(), lambda *cmd: ran.append(cmd[1:]) or (True, "")
    try:
        for entry, said in (({"hue": 182, "ground": 250, "strength": 70}, ("--ground", "250", "--strength", "70")), ({"hue": 182}, ())):
            display.THEMES.write_text(json.dumps({"saved": {"lagoon": entry}}))
            display.state = lambda: {**real[2](), "mode": "lagoon"}
            p.refresh()
            assert p.ground_row.get_visible() == bool(said)
            p.name_entry.set_text("mine")
            p.save()
            assert ran.pop() == ("theme", "save", "mine", "182", *said)
    finally:
        display.bg, display.run, display.state = real
        display.THEMES.unlink()


def test_quick_clicks_run_in_their_order() -> None:
    """The first command is slow: the last choice still comes last, and each step of a playlist counts."""
    p, ran, first = display.Display(App()), [], threading.Event()

    def slow(*cmd, **_k):
        if not ran:
            first.wait(5)
        ran.append(cmd[1:])
        return True, ""
    real, display.run = display.run, slow
    try:
        for cmd in (("wall", "rain"), ("wall", "city"), ("wall", "lidar"), ("wall", "reel", "next"), ("wall", "reel", "next")):
            p.wall.scenes.hold()
            p.dg(*cmd, held=p.wall.scenes)
        p.dg("fx", "crt")
        assert p.wall.scenes.held()
        first.set()
        assert spin(lambda: len(ran) == 5 and not p.wall.scenes.held()), ran
        assert [c for c in ran if c[0] == "wall"] == [("wall", "rain"), ("wall", "lidar"), *[("wall", "reel", "next")] * 2], ran
    finally:
        display.run = real


def test_a_clicked_chip_stays_where_it_is() -> None:
    """A click makes a video the latest one, and the chips keep their order until the panel closes."""
    p = display.Display(App())
    lib = {"clips": {f"c{i}": {"name": f"c{i}", "state": "ready", "used": i} for i in range(20)}, "models": {},
           "reels": {f"r{i}": {"name": f"r{i}", "items": []} for i in range(20)}}
    p.wall.library = lambda: lib
    show = lambda c: (p.wall.show({"wall": "feed", "wall_on": True, "wall_feed": {"clip": c}}), list(p.wall.chips.chips))[1]     # noqa: E731
    was = show("c19")
    assert was == [*(f"c{i}" for i in range(19, 12, -1)), "+add"]
    lib["clips"]["c15"]["used"] = 99
    assert show("c15") == was
    p.closed()
    assert show("c15")[:2] == ["c15", "c19"]
    p.wall.show({"wall": "reel", "wall_on": True, "wall_reel": {"name": "r17"}})
    assert "r17" in p.wall.chips.chips and p.wall.chips.chips["r17"].has_css_class("on")


def test_the_scenes_are_pictures() -> None:
    """Each scene has a tile with its full name, and its picture is read once.

    The visible scene is lit, unless a click still waits.
    """
    p = display.Display(App())
    w = p.wall
    w.library = lambda: {"clips": {}, "models": {}, "reels": {}}
    lit = lambda: [k for k, b in w.scenes.chips.items() if b.has_css_class("on")]     # noqa: E731
    w.show({"wall": "lidar", "wall_on": True})
    assert w.scenes.get_visible() and not w.chips.get_visible() and lit() == ["lidar"]
    assert list(w.scenes.chips) == [s for s, *_ in labels.SCENES]
    pictures = [b.get_child().get_first_child() for b in w.scenes.chips.values()]
    assert spin(lambda: all(s.texture for s in pictures))
    ran = []
    p.dg = lambda *cmd, **_k: ran.append(cmd)
    w.scenes.chips["rain"].emit("clicked")
    w.show({"wall": "lidar", "wall_on": True})                    # a read from before the command
    assert ran == [("wall", "rain")] and lit() == ["rain"]
    w.scenes.settle()
    w.show({"wall": "rain", "wall_on": False})
    assert lit() == []


def test_what_an_empty_kind_says() -> None:
    p = display.Display(App())
    lib = {"clips": {}, "models": {}, "reels": {}}
    p.wall.library = lambda: lib
    st = {"wall": "feed", "wall_feed": {"clip": "a"}, "wall_on": True}
    p.wall.show(st)
    assert p.wall.empty.get_text() == "No videos yet" and p.wall.chips.get_visible() and not p.wall.scenes.get_visible()
    lib["clips"]["a"] = {"name": "Harbour", "state": "importing"}
    p.wall.show(st)
    assert p.wall.empty.get_text() == "No video is ready yet\nImporting Harbour…"


def test_what_the_brightness_says() -> None:
    p = display.Display(App())
    with contextlib.redirect_stderr(io.StringIO()):
        p._brightness_said(OSError("gone"))
        assert p.bright_err.get_text() == "The brightness didn't change."
        p._brightness_said(display.GLib.Error("GDBus.Error:org.freedesktop.DBus.Error.AccessDenied: no", "g-dbus-error-quark", 9))
    assert p.bright_err.get_text() == "The brightness didn't change. The system refused it."
    p._brightness_said(None)
    assert not p.bright_err.get_visible()


def test_iridium_among_the_modes() -> None:
    """IRIDIUM's accent passes through every mode's.

    In a list it has the text colour unless it is on.
    """
    m = {"name": "IRIDIUM", "drift": True, "fg": "#eeeeee", "primary_text": "#ff0000"}
    assert "#ff0000" in labels.mode_markup(m) and "#eeeeee" in labels.mode_markup(m, on=False)
    assert "#ff0000" in labels.mode_markup({**m, "drift": False}, on=False)


def test_a_card_that_closed_unheard() -> None:
    """The first list after a login can still hold the menu's surface, and no event follows.

    The bar would then ignore hover. While something covers a bar, the list is read again.
    """
    h, up = hover.Hover(App()), [{"namespace": "digitalis-menu"}]
    kept, hover.hypr = hover.hypr, lambda what: json.dumps({"j/layers": {"eDP-1": {"levels": {"3": up}}}, "j/locked": {"locked": False}}.get(what, []))
    try:
        h.read_covers()
        assert h.covered["eDP-1"] and not h.covers_due
        up.clear()
        h.look_around(0.0)
        assert h.covers_due
        h.read_covers()
        h.look_around(0.0)
        assert not h.covered["eDP-1"] and not h.covers_due
    finally:
        hover.hypr = kept


def test_a_card_closing_while_the_panels_start() -> None:
    """What the first list has was there before, so it doesn't close a panel. What comes later does."""
    closed, app, up = [], App(), [{"namespace": "digitalis-menu"}]
    app.close = lambda: closed.append(True)
    h = hover.Hover(app)
    kept, hover.hypr = hover.hypr, lambda _what: json.dumps({"eDP-1": {"levels": {"3": up}}})
    try:
        for there, want in ((True, 0), (False, 0), (True, 1)):
            up[:] = [{"namespace": "digitalis-menu"}] if there else []
            h.read_covers()
            while GLib.MainContext.default().iteration(False):
                pass
            assert len(closed) == want, (there, closed)
    finally:
        hover.hypr = kept


def test_a_window_dragged_before_the_clock_went_back() -> None:
    """The bar opens nothing during a drag. A mark from 2 hours ahead kept its panels shut for 2 hours."""
    hover.DRAG_MARK.parent.mkdir(parents=True, exist_ok=True)
    hover.DRAG_MARK.touch()
    try:
        assert hover.Hover.dragging()
        os.utime(hover.DRAG_MARK, (time.time() + 7200,) * 2)
        assert not hover.Hover.dragging()
    finally:
        hover.DRAG_MARK.unlink()


def test_a_body_higher_than_its_limit() -> None:
    body = Gtk.Box()
    body.set_size_request(300, 900)
    s = ui.Scroller(body)
    vertical = Gtk.Orientation.VERTICAL
    assert s.measure(vertical, 300)[1] == 900
    s.reach.limit = 500
    s.queue_resize()
    assert s.measure(vertical, 300)[1] == 500


if __name__ == "__main__":
    run(globals())
