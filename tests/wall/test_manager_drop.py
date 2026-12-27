"""The manager's drag and drop, and the command line that a pick is saved with.

A Gdk.FileList made here goes to the handler that the drop target calls. It imports the local files
in it and refuses a list with none. No window opens: the application is made but never run.
GDK_BACKEND names no display, so no GPU is touched. Run as `python3 tests/wall/test_manager_drop.py`
or with pytest.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ["GDK_BACKEND"] = "none-for-tests"            # GTK starts with no display at all
os.environ.pop("WAYLAND_DISPLAY", None)
os.environ.pop("DISPLAY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _sandbox import sandbox, wall_dir  # noqa: E402

sandbox()
wall_dir()
import gi  # noqa: E402

gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio  # noqa: E402

import manager  # noqa: E402
from manage import base, files as importer  # noqa: E402


def make():
    m = manager.Manager()
    m.imported, m.notes = [], []
    m.skipped, m.picks = [], []
    m.import_files = lambda paths, skipped=(), pick=False: (m.imported.append(list(paths)), m.skipped.extend(skipped), m.picks.append(pick)) and True
    m.note = lambda text, bad=False, tip="": m.notes.append((text, bad))
    return m


def test_drop_imports_local_files() -> None:
    m = make()
    files = Gdk.FileList.new_from_list([Gio.File.new_for_path("/tmp/a clip.mp4"), Gio.File.new_for_path("/tmp/bunny.ply"),
                                        Gio.File.new_for_uri("https://example.org/remote.mp4")])
    assert m.files_dropped(files) is True
    assert m.imported == [["/tmp/a clip.mp4", "/tmp/bunny.ply"]], m.imported
    assert m.picks == [False]
    assert m.files_dropped(files.get_files()[:1]) and m.picks[1:] == [True], "one file alone is picked"
    assert len(m.skipped) == 1 and m.skipped[0].startswith("remote.mp4"), m.skipped      # said, beside the others


def test_added_or_converted_again() -> None:
    """A clip that the library has isn't "added" if only its converted copy was missing.

    The scan on opening finds such a clip.
    """
    m = make()
    m.lib["clips"]["sea"] = {"name": "Sea", "src": "/tmp/sea.mp4"}
    real, importer.DG = importer.DG, "true"
    try:
        for given in (["/tmp/sea.mp4"], ["/tmp/sea.mp4", "/tmp/new.mp4"]):
            manager.Manager.import_files(m, given)
    finally:
        importer.DG = real
    assert [t for t, _bad in m.notes] == ["Converting 1 file…", "Adding 2 files…"], m.notes


def test_drop_without_local_files() -> None:
    m = make()
    files = Gdk.FileList.new_from_list([Gio.File.new_for_uri("https://example.org/remote.mp4")])
    assert m.files_dropped(files) is False and not m.imported
    assert m.notes and m.notes[-1][1] is True, m.notes


def test_drop_actions() -> None:
    """Files offers a drag to another app only as a move, so the window's target must take that.

    A target that takes only copies never lights up and refuses the drop. It answers with a copy
    when one is offered.
    """
    assert base.DROP_ACTIONS & Gdk.DragAction.MOVE and base.DROP_ACTIONS & Gdk.DragAction.COPY
    assert base.drop_action(Gdk.DragAction.MOVE) == Gdk.DragAction.MOVE
    assert base.drop_action(Gdk.DragAction.COPY | Gdk.DragAction.MOVE) == Gdk.DragAction.COPY
    assert int(base.drop_action(Gdk.DragAction.ASK)) == 0


def test_item_args() -> None:
    """An item as the command that saves it.

    That is the effect, its layers, a layer's settings under its id, and the camera's under rig. An
    item without layers names none, and an empty stack is `none`.
    """
    a = base.item_args({"kind": "feed", "clip": "bad-apple", "look": "glyph", "fit": "panel", "overlay": True,
                           "params": {"glyph": {"density": 0.4, "invert": False}, "grade": {"pull": 1}}})
    assert a == ["feed", "bad-apple", "look", "glyph", "fit", "panel", "overlay", "on", "density=0.4", "invert=off"], a
    a = base.item_args({"kind": "feed", "clip": "bad-apple", "look": "glyph", "fit": "fill", "overlay": False,
                           "layers": ["rain", "scanlines"],
                           "params": {"glyph": {"react": 1.0}, "rain": {"react": 0.5}, "boxes": {"max": 4}}})
    assert a == ["feed", "bad-apple", "look", "glyph", "layers", "rain+scanlines", "fit", "fill", "react=1.0",
                 "rain.react=0.5"], a
    a = base.item_args({"kind": "feed", "clip": "c", "look": "grade", "fit": "fill", "layers": [], "params": {}})
    assert a == ["feed", "c", "look", "grade", "layers", "none", "fit", "fill"], a
    a = base.item_args({"kind": "mesh", "model": "bunny", "look": "scan", "rig": "cinema", "floor": "none",
                           "params": {"rig": {"speed": 1.5}}})
    assert a == ["mesh", "bunny", "look", "scan", "rig", "cinema", "floor", "none", "rig.speed=1.5"], a
    assert base.item_args({"kind": "scene", "scene": "soundbar"}) == ["soundbar"]
    a = base.item_args({"kind": "scene", "scene": "rain", "layers": ["rings", "hud"], "params": {"rings": {"react": 1.0}}})
    assert a == ["rain", "layers", "rings+hud", "rings.react=1.0"], a
    assert base.item_args({"kind": "scene", "scene": "rain", "layers": [], "params": {}}) == ["rain", "layers", "none"]
    assert base.item_args({"kind": "reel", "name": "night"}) == ["reel", "night"]
    assert base.dur_word(60) == "1 min" and base.dur_word("clip") == "1 play" and base.dur_word(45) == "45 s"
    assert base.dur_word("2x") == "2 plays" and base.dur_word("rig") == "1 round"


def test_dur_choices() -> None:
    """The menu under an item's length has the same words as its chip.

    The item's present length is always in it and lit.
    """
    def lit(it):
        rows = base.dur_choices(it)
        assert [w for _d, w, on in rows if on] == [base.dur_word(it.get("dur", 60), it)], rows
        return [w for _d, w, _on in rows]
    assert lit({"kind": "scene"}) == ["5 s", "30 s", "1 min", "2 min", "5 min"]
    assert lit({"kind": "feed", "dur": "clip"})[-2:] == ["1 play", "2 plays"]
    assert lit({"kind": "scene", "dur": 45}) == ["5 s", "30 s", "45 s", "1 min", "2 min", "5 min"]
    assert "3 plays" in lit({"kind": "feed", "dur": "3x"})
    assert lit({"kind": "mesh", "rig": "orbit", "dur": "rig"})[-1] == "1 round"
    assert lit({"kind": "mesh", "rig": "still", "dur": "rig"}) == ["5 s", "30 s", "1 min", "2 min", "5 min"]


def test_words_on_the_controls() -> None:
    """No button shows a setting's bare token (fg, x, luma).

    The message for a failed write has no error number.
    """
    import errno
    import lookmeta
    shown = {base.CHOICE_NAMES.get(c, c) for m in (*lookmeta.looks().values(), *lookmeta.layers().values())
             for p in m.params if p.kind == "enum" for c in p.choices}
    assert not shown & {"fg", "bayer", "x", "y", "radial", "luma", "colormap"} and "Brightness" in shown, shown
    assert base.reason(OSError(errno.ENOSPC, "No space left on device", "/x/y.json")) == "No space left on device"
    assert base.reason(ValueError("The items changed.")) == "The items changed."


def test_scene_tiles() -> None:
    """The scenes fill their pane, 200 to 320 px each with 12 between them."""
    for room in range(200, 2000, 7):
        n, w = base.scene_tiles(room)
        assert n * w + (n - 1) * base.SCENE_GAP <= room and w <= base.SCENE_MAX, (room, n, w)
        assert w >= base.SCENE_MIN and (room - (n * w + (n - 1) * base.SCENE_GAP) < n or n == 1 or w == base.SCENE_MAX), (room, n, w)
    assert base.scene_tiles(496)[0] == 2 and base.scene_tiles(832)[0] == 3


def test_numbers() -> None:
    """A setting's value: decimals by its range, thousands apart, its unit."""
    from manage.settings import number
    assert [number(0.5, 1), number(12.4, 30), number(20000, 40000, True), number(45, 90, unit="°"), number(3, 5, unit=" s")] \
        == ["0.50", "12", "20,000", "45°", "3.00 s"]


def test_drop_place() -> None:
    from manage.playlists import drop_place
    # Item 0 dropped under row 2 becomes third, and over row 2 second. Item 3 over row 1 becomes
    # second. Dropped on itself, an item stays.
    assert [drop_place(0, 2, True), drop_place(0, 2, False), drop_place(3, 1, False), drop_place(1, 1, True)] == [2, 1, 1, 1]


def test_undo_steps() -> None:
    """Another wallpaper is an undo step: scene, clip, effect, layer or camera.

    A slider moved on the same one isn't.
    """
    a = {"kind": "feed", "clip": "c", "look": "glyph", "layers": [], "params": {"glyph": {"react": 0.2}}}
    b = {**a, "params": {"glyph": {"react": 0.9}}}
    assert base.ident(a) == base.ident(b) and not base.same(a, b)
    assert base.ident(a) != base.ident({**a, "look": "grade"})
    assert base.ident(a) != base.ident({**a, "layers": ["rain"]})
    assert base.same(a, dict(a)) and not base.same(a, None)


def test_groups_and_words() -> None:
    """Every built-in effect has a group that the picker knows, its own or the table's.

    The tabs carry the words that people say.
    """
    import library
    for src in ("feed", "mesh"):
        for lid, m in library.looks(src).items():
            g = str(getattr(m, "group", "") or base.GROUP_OF.get(lid, ""))
            assert g, f"{src} effect {lid} has no group (its header's `//! group`, or base.GROUP_OF)"
            assert getattr(m, "role", "base") != "layer", f"{lid}: a layer listed as an effect"
    assert [base.TAB_WORD[t] for t, _k in base.TABS] == ["SCENES", "VIDEOS", "MODELS", "PLAYLISTS"]
    assert base.TAB_ARGS == {"videos": "feeds", "models": "meshes", "playlists": "reels"}
    for rig, names in base.RIG_PARAMS.items():
        known = {p[0] for p in library.rig_params()}
        assert set(names) <= known, (rig, set(names) - known)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("manager drop: ok")
