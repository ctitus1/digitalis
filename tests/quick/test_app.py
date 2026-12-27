#!/usr/bin/env python3
"""The drop-down itself: opening, switching and closing, whatever a panel does."""
import os
import socket
import sys

from _rig import WIDGETS, panels, run, spin, world

root = world(bus=True)
q = panels("app")
app = q.Quick(None)
app.register(None)
app.activate()


def up() -> bool:
    return app.shown and app.win.get_mapped() and app.rev.get_reveal_child()


def gone() -> bool:
    return not app.shown and not app.win.get_visible()


def test_every_panel_opens_and_closes() -> None:
    for name in q.PANELS:
        app.command(["toggle", name])
        assert spin(up), name
        assert app.current == name and app.pinned
    app.close()
    assert spin(gone)


def test_a_panel_the_pointer_opened_goes_with_it() -> None:
    """A panel that the pointer opened closes once the pointer leaves the module and the card.

    A layer flag must not have the name of the method that says where the pointer is.
    """
    app.hover = ("BAT", "power", 100, "eDP-1")
    app.open("power", pinned=False)
    assert spin(up) and app.over()
    app.on_hover(None)
    assert spin(gone)


def test_only_the_pointer_moves_itself_off_the_card() -> None:
    """A list that gets shorter under a pointer at rest, or an arrow key, leaves the panel open."""
    app.hover = None
    app.open("power", pinned=False)
    assert spin(up)
    x, y, w, h = app.card_rect()
    place, real = (x + w / 2, y + h - 10.0), app.card_rect
    app.pointer_at(*place)
    app.card_rect = lambda: (x, y, w, h // 2)
    try:
        app.pointer_at(*place)                       # GTK says it again after each new layout
        assert app.on_card and not app.grace
        app.pointer_at(place[0] + 1, place[1])
        assert spin(gone)
    finally:
        app.card_rect = real
    app.open("power")
    assert spin(up)
    app.pointer_at(*place)
    app.on_key(None, q.Gdk.KEY_Right, 0, q.Gdk.ModifierType(0))
    app.pointer_at(-5.0, 900.0)
    assert app.shown and not app.met and not app.grace
    app.close()
    assert spin(gone)


def test_no_attribute_hides_a_method() -> None:
    import ast
    for f in (WIDGETS / "quick/panels").glob("*.py"):
        for c in ast.walk(ast.parse(f.read_text())):
            if isinstance(c, ast.ClassDef):
                methods = {n.name for n in c.body if isinstance(n, ast.FunctionDef)}
                hidden = {n.attr for n in ast.walk(c) if isinstance(n, ast.Attribute) and isinstance(n.ctx, ast.Store)
                          and isinstance(n.value, ast.Name) and n.value.id == "self" and n.attr in methods}
                assert not hidden, (f.name, c.name, hidden)


def test_a_panel_that_raises_neither_sticks_nor_dies() -> None:
    said, sys.stderr = sys.stderr, open(os.devnull, "w")
    p = app.build_panel("calendar")

    def broken() -> None:
        raise RuntimeError("test")
    p.opened = p.closed = broken
    try:
        for leave in (app.close, lambda: (app.open("power"), app.close())):
            try:
                app.open("calendar")
            except RuntimeError:
                pass                                 # GLib's caller would have printed it
            assert spin(up), "a panel that raised as it opened never came"
            try:
                leave()
            except RuntimeError:
                pass
            assert spin(gone), "a panel that raised as it closed stayed up"
    finally:
        sys.stderr = said
        del p.opened, p.closed


def test_a_panel_that_cannot_be_built_costs_only_itself() -> None:
    def broken(_app):
        raise TypeError("test")
    for name in ("ai", "lighting"):                    # as at the start: not built yet, the broken one first
        app.stack.remove(app.panels.pop(name).box)
    said, sys.stderr = sys.stderr, open(os.devnull, "w")
    real, q.PANELS["ai"] = q.PANELS["ai"], broken
    try:
        turns = 1
        while app.build_ahead():                       # as its idle callback: until it says it is done
            turns += 1
            assert turns <= len(q.PANELS), "it goes on for ever"
        assert set(q.PANELS) - set(app.panels) == {"ai"}
        app.open("ai")
        assert not app.shown
    finally:
        q.PANELS["ai"], sys.stderr = real, said
    app.open("ai")                                     # mended: the next open has it
    assert spin(up)
    app.close()
    assert spin(gone)


def test_power_with_a_settings_file_edited_into_nonsense() -> None:
    f = root / "conf" / "digitalis" / "state.json"
    f.parent.mkdir(exist_ok=True)
    p = app.panels["power"]
    lit = lambda seg: [k for k, b in seg.btns.items() if b.has_css_class("on")]  # noqa: E731
    for idle in ('"oops"', '{"lock": [], "sleep": {}, "ac": null}', '{"lock": "1y", "sleep": 5}'):
        f.write_text(f'{{"idle": {idle}}}')
        p.show_idle()
        assert (lit(p.lock_seg), lit(p.sleep_seg), lit(p.ac_seg)) == (["5m"], ["30m"], ["awake"]), idle
    f.write_text('{"idle": {"lock": "10m", "ac": "same"}}')
    p.show_idle()
    assert (lit(p.lock_seg), lit(p.sleep_seg), lit(p.ac_seg)) == (["10m"], ["30m"], ["same"])
    f.unlink()


def test_power_says_why_a_timing_was_not_set() -> None:
    import panels.power as power
    p, real = app.panels["power"], power.run
    answers = [(False, "digitalis: Couldn't read state.json. Nothing changed.\n  Too many open files"), (True, "")]
    power.run = lambda *cmd, **_k: answers.pop(0)
    try:
        p.lock_seg.btns["2m"].emit("clicked")
        assert spin(lambda: "Nothing changed" in p.idle_notes["lock"].get_text()) and p.idle_notes["lock"].get_visible()
        p.lock_seg.btns["2m"].emit("clicked")
        assert spin(lambda: not p.idle_notes["lock"].get_visible())
    finally:
        power.run = real


def test_an_old_one_leaves_the_new_ones_files() -> None:
    """A panel that is busy when it is asked to quit does so once its successor is up.

    That is a restart, and the successor's files stay.
    """
    pid, sock = (root / "run" / "digitalis" / f"quick.{x}" for x in ("pid", "sock"))
    assert pid.read_text() == str(os.getpid()) and sock.is_socket()
    pid.write_text("1")                                # the new one: its number, its socket
    sock.unlink()
    new = socket.socket(socket.AF_UNIX)
    new.bind(str(sock))
    app.quit()
    assert pid.read_text() == "1" and sock.is_socket()
    # and with no other, it takes its own away
    sock.unlink()
    q.resident.write_pid("quick")
    mine = q.resident.listen(sock)
    app.quit()
    assert not pid.exists() and not sock.exists()
    mine.close()
    new.close()


if __name__ == "__main__":
    run(globals())
