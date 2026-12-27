# long, covers: widgets/wall/
"""The manager's window, off screen: keys in each pane, playlists, undo, removing, the foot's fit.

It has a broadway display, a runtime folder and a library of its own. `digitalis` is a script that
writes down what it was asked. Skipped without gtk4-broadwayd. Run as `python3
tests/wall-manager/test_window.py`.
"""
from __future__ import annotations

import gc
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wall"))
from _sandbox import sandbox, wall_dir  # noqa: E402

if not shutil.which("gtk4-broadwayd"):
    print("skipped: no gtk4-broadwayd (sudo apt install libgtk-4-bin)")
    sys.exit(0)
ROOT = sandbox()
RUN = Path(os.environ["XDG_RUNTIME_DIR"])
RUN.chmod(0o700)
for v in ("WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "DIGITALIS_WALL_HOME"):
    os.environ.pop(v, None)
N = 100 + os.getpid() % 800                             # a display number of our own
os.environ.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=f":{N}", GTK_A11Y="none", NO_AT_BRIDGE="1",
                  GSETTINGS_BACKEND="memory")
broadway = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "gtk4-broadwayd", f":{N}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(100):
    if (RUN / f"broadway{N + 1}.socket").exists():
        break
    time.sleep(0.02)
wall_dir()
import library as L  # noqa: E402
import manager  # noqa: E402
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402
from manage import base, files, keys, pictures  # noqa: E402

# `digitalis wall SCENE` sets state.json as the command would; every call is a line of ASKED
ASKED = ROOT / "asked"
fake = ROOT / "dg"
fake.write_text(f"""#!{sys.executable}
import json, sys, time
from pathlib import Path
a = sys.argv[1:]
with open({str(ASKED)!r}, "a") as f: f.write(json.dumps(a) + "\\n")
if a[1] == "add":                       # the import is over once there is a file GO
    print(json.dumps(dict(stage="entered", id="owl")), flush=True)
    while not Path({str(ROOT / "go")!r}).exists(): time.sleep(0.01)
    print(json.dumps(dict(stage="done", id="owl", name="Owl")), flush=True)
if a[1] in ("rain", "lidar", "highway", "soundbar", "signal"):
    time.sleep(0.05); Path({str(base.STATE)!r}).write_text(json.dumps(dict(wall=a[1], wall_scene=a[1], wall_on=True)))
""")
fake.chmod(0o755)
base.DG = files.DG = str(fake)
pictures.FxRenders._run = lambda *_a: None
L.missing_strips = lambda lib=None: []
base.STATE.parent.mkdir(parents=True, exist_ok=True)
base.STATE.write_text(json.dumps({"wall": "rain", "wall_scene": "rain", "wall_on": True}))
with L.editing() as _lib:
    for _k in ("bunny", "fox"):
        _f = L.MODELS / f"{_k}.obj"
        _f.parent.mkdir(parents=True, exist_ok=True)
        _f.write_text("v 0 0 0\n")
        _lib["models"][_k] = {"name": _k.title(), "src": str(_f), "state": "ready", "added": 1}

app = manager.Manager()
app.set_flags(app.get_flags() | Gio.ApplicationFlags.NON_UNIQUE)
CTRL = Gdk.ModifierType.CONTROL_MASK


def until(pred, cap: float = 5.0) -> bool:
    c, end = GLib.MainContext.default(), time.monotonic() + cap
    while time.monotonic() < end:
        while c.iteration(False):
            pass
        if pred():
            return True
        time.sleep(0.002)
    return False


def turn(s: float = 0.03) -> None:
    until(lambda: False, s)


def key(kv: int, mods=Gdk.ModifierType(0)) -> bool:
    done = app.key_pressed(None, kv, 0, mods)
    turn()
    return done


def asked() -> list:
    return [json.loads(x) for x in ASKED.read_text().splitlines()] if ASKED.exists() else []


def on_the_wallpaper(kind: str, key: str) -> None:
    st = {"wall": key if kind == "scene" else kind, "wall_scene": "rain", "wall_on": True}
    base.STATE.write_text(json.dumps(st | ({} if kind == "scene" else {"wall_mesh": {"model": key}})))
    app.reload(first=True)


def saved() -> str:
    until(lambda: not app.committing)
    return json.loads(base.STATE.read_text())["wall"]


def playlist(*scenes: str) -> None:
    L.save_reel("three", {"name": "Three", "items": [{"kind": "scene", "scene": s, "dur": 60} for s in scenes]})
    app.reload(first=True)
    app.show_tab("reels")
    app.reel_sel = "three"
    app.fill_items()
    app.select_reel_row()
    app.inspect_reel()
    turn()


def length_chip(w):
    """An item's length, wherever in its row it stands (a narrow window has it under the name)."""
    if w.has_css_class("wm-dur"):
        return w
    c = w.get_first_child()
    while c is not None:
        if (hit := length_chip(c)) is not None:
            return hit
        c = c.get_next_sibling()
    return None


def items() -> list[str]:
    return [i["scene"] for i in L.reels()["three"]["items"]]


def open_window() -> None:
    class Line:
        def get_arguments(self):
            return ["manager"]
    app.register(None)
    app.hold()
    app.do_command_line(Line())
    assert until(lambda: "rain" in app.tiles["scenes"] and app.sel.get("scenes") == "rain"), app.sel


def test_undo_of_a_pick_not_saved_yet() -> None:
    app.history.clear()
    app.focus_grid()
    key(Gdk.KEY_Right)
    assert app.edit["scene"] != "rain" and app.commit_due
    key(Gdk.KEY_z, CTRL)
    assert app.edit["scene"] == "rain" and not app.commit_due and saved() == "rain"


def test_undo_of_a_pick_while_off() -> None:
    """Ctrl+Z while the wallpaper is off takes back a pick that isn't saved yet.

    It must not say "Nothing to undo", and the pick must not turn the wallpaper on a moment later.
    """
    app.history.clear()
    base.STATE.write_text(json.dumps({"wall": "rain", "wall_scene": "rain", "wall_on": False}))
    app.reload(first=True)
    app.show_tab("scenes")
    app.focus_grid()
    turn()
    n = len(asked())
    key(Gdk.KEY_Right)
    assert app.commit_due and app.edit
    key(Gdk.KEY_z, CTRL)
    assert not app.commit_due and not app.committing and app.edit is None and app.sel["scenes"] is None
    assert len(asked()) == n and "stays off" in app.foot_note.get_text(), app.foot_note.get_text()
    on_the_wallpaper("scene", "rain")


def test_enter_is_a_click() -> None:
    opened = []
    app.add_files = lambda: opened.append(1)
    app.show_tab("meshes")
    turn()
    app.tiles["meshes"]["+add"].get_parent().grab_focus()
    key(Gdk.KEY_Return)
    del app.add_files
    assert opened, "Enter on + ADD"
    app.tiles["meshes"]["fox"].get_parent().grab_focus()
    n = len(asked())
    app.key_pressed(None, Gdk.KEY_Return, 0, Gdk.ModifierType(0))
    assert app.sel["meshes"] == "fox" and app.edit["model"] == "fox"
    assert app.committing and not app.commit_due          # saved now, not when it has stood a moment
    assert until(lambda: not app.committing) and [a[:3] for a in asked()[n:]] == [["wall", "mesh", "fox"]], asked()[n:]


def test_remove_says_which_kind() -> None:
    """A video and a model under one id: the model's tile removes the model."""
    with L.editing() as lib:
        lib["clips"]["fox"] = {"name": "Fox film", "src": lib["models"]["fox"]["src"], "state": "ready", "added": 1}
    app.reload(first=True)
    app.show_tab("meshes")
    app.pick("fox")
    turn()
    app.focus_grid()
    kids = [c.get_child().key for c in app.shown_tiles()]
    key(Gdk.KEY_Delete)
    after = [k for k in kids if k != "fox"][kids.index("fox")]
    assert "fox" not in app.tiles["meshes"] and app.win.get_focus() is app.tiles["meshes"][after].get_parent(), after
    app.empty_trash()
    assert until(lambda: ["wall", "remove", L.ref(L.load(), "models", "fox")] in asked())
    with L.editing() as lib:
        del lib["clips"]["fox"]


def test_delete_twice_takes_one() -> None:
    """Delete on fox and Delete again, with bunny on the wallpaper, removes only fox.

    bunny is then the one picked, because it plays. The keys on + ADD remove nothing either.
    """
    on_the_wallpaper("mesh", "bunny")
    app.show_tab("meshes")
    assert until(lambda: app.sel["meshes"] == "bunny")
    app.focus_grid()
    app.tiles["meshes"]["+add"].get_parent().grab_focus()
    key(Gdk.KEY_Delete)
    assert app.trash is None
    app.grids["meshes"].emit("child-activated", app.tiles["meshes"]["fox"].get_parent())      # a click
    app.committing = app.commit_again = False
    app.drop_timers()
    for _ in range(3):
        key(Gdk.KEY_Delete)
        app.reload(first=True)                            # as the next look at the state does
        turn()
    assert app.trash and app.trash["id"] == "fox" and "bunny" in app.tiles["meshes"], app.trash
    assert app.sel["meshes"] is None and app.edit is None
    app.remove()                                          # REMOVE clicked twice: there is nothing to remove
    assert app.trash["id"] == "fox" and until(lambda: isinstance(app.win.get_focus().get_child(), manager.Tile))
    app.untrash()
    assert app.sel["meshes"] == "bunny" and "fox" in app.tiles["meshes"]
    on_the_wallpaper("scene", "rain")


def test_double_click_on_delete() -> None:
    for i in ("one", "two"):
        L.save_reel(i, {"name": i, "items": []})
    playlist("rain")
    gone = app.side_acts.get_last_child()
    for _ in range(3):                                    # each on the button that is there by then
        b = app.side_acts.get_last_child()
        assert b.get_label() == "DELETE"
        b.emit("clicked")
    assert b is not gone and app.trash["id"] == "three" and set(app.lib["reels"]) == {"one", "two"}, app.trash
    app.untrash()
    # Delete held with the keys on + NEW, which stays where it is as the playlists go
    app.reel_new.get_next_sibling().grab_focus()
    for _ in range(3):
        key(Gdk.KEY_Delete)
    assert app.trash is None and len(app.lib["reels"]) == 3, app.trash
    for on in (lambda: app.reel_list, lambda: app.reel_list.get_selected_row()):
        on().grab_focus()                                 # the list, as the tab opens, or the row: that playlist
        for _ in range(3):
            key(Gdk.KEY_Delete)
        assert app.trash["id"] == "three" and len(app.lib["reels"]) == 2, app.trash
        app.untrash()
    for i in ("one", "two"):
        L.remove_reel(i)
    app.reload(first=True)


def test_pictures_are_of_this_import() -> None:
    """fox is imported again from the command line between two looks at the index.

    Its effects are drawn again. A renderer that still works on the old file has another name for
    them.
    """
    on_the_wallpaper("mesh", "fox")
    asks = []

    def now() -> tuple:
        return "fox", L.load()["models"]["fox"]["import"]
    real, app.fx_renders.ask = app.fx_renders.ask, lambda _k, key, _l, _cb, made: asks.append((key, made))
    try:
        app.show_tab("meshes")
        first = now()
        assert app.sel["meshes"] == "fox" and asks == [first], (app.sel, asks)
        app.reload(first=True)
        assert asks == [first]
        with L.editing() as lib:
            lib["models"]["fox"]["import"] = "5" * 16
        app.reload(first=True)
        assert asks == [first, now()] and first != now(), asks
        # imported again while its name is being typed, and Esc: the settings alone were made again
        app.rename_start()
        with L.editing() as lib:
            lib["models"]["fox"]["import"] = "6" * 16
        app.reload(first=True)
        assert len(asks) == 2
        key(Gdk.KEY_Escape)
        app.reload(first=True)
        assert asks[2:] == [now()], asks
    finally:
        app.fx_renders.ask = real
        on_the_wallpaper("scene", "rain")
    m = L.looks("mesh")["scan"]
    paths = {str(pictures.FxRenders.path(k, "fox", "scan", m, made)) for k in ("feed", "mesh") for made in ("1", "2")}
    assert len(paths) == 4 and all(L._fx_owner(Path(p).name, ["fox"]) == "fox" for p in paths)


def test_locate_stays_with_its_kind() -> None:
    """A video and a model have one id, and the tab has changed by the time the file is chosen.

    The model is imported, in one command.
    """
    with L.editing() as lib:
        lib["clips"]["fox"] = {"name": "Fox film", "src": lib["models"]["fox"]["src"], "state": "ready", "added": 1}
    app.reload(first=True)
    app.show_tab("meshes")
    chosen = []

    class Dialog:
        def __init__(self, **_k):
            pass

        def open(self, _w, _c, done) -> None:
            chosen.append(lambda: done(self, None))

        def open_finish(self, _r):
            return Gio.File.new_for_path("/x/moved.obj")
    real, files.Gtk.FileDialog = files.Gtk.FileDialog, Dialog
    try:
        app.locate("fox")
        app.show_tab("feeds")
        chosen[0]()
    finally:
        files.Gtk.FileDialog = real
    assert until(lambda: ["wall", "retry", L.ref(L.load(), "models", "fox"), "/x/moved.obj"] in asked()), asked()[-3:]
    with L.editing() as lib:
        del lib["clips"]["fox"]
    app.reload(first=True)


def test_playlist_not_saved() -> None:
    playlist("rain", "lidar")
    real = L.edit_reel

    def full(*_a):
        raise OSError(28, "No space left on device")
    L.edit_reel = full
    try:
        app.tagged["order:shuffle"].emit("clicked")
        turn()
        sw = app.tagged["beat"]
        sw.set_active(not sw.get_active())
        turn()
    finally:
        L.edit_reel = real
    assert "on" in app.tagged["order:loop"].get_css_classes() and "on" not in app.tagged["order:shuffle"].get_css_classes()
    assert app.tagged["beat"].get_active() is L.reels()["three"]["on_kick"]


def test_no_effects_drawn_for_a_tab_left() -> None:
    app.show_tab("meshes")
    app.pick("fox")
    assert app.fx_renders.due
    app.show_tab("scenes")
    assert not app.fx_renders.due
    until(lambda: not app.committing)
    on_the_wallpaper("mesh", "fox")
    app.show_tab("meshes")
    assert app.fx_renders.due and app.fx_left             # and asked for again on the way back
    on_the_wallpaper("scene", "rain")


def test_length_menu_goes_when_closed() -> None:
    playlist("rain")
    chip = length_chip(app.items.get_row_at_index(0))
    freed = []
    for _ in range(3):
        app.dur_menu(chip, 0)
        pop = chip.get_last_child()
        assert isinstance(pop, base.Gtk.Popover)
        pop.weak_ref(lambda: freed.append(1))
        pop.popdown()
        del pop
        until(lambda: isinstance(chip.get_last_child(), base.Gtk.Label), 1)
    gc.collect()
    until(lambda: len(freed) == 3, 1)
    assert len(freed) == 3, freed


def test_length_menu_opens_on_the_length_there_is() -> None:
    """...and gives the keys back to the length it was opened from."""
    playlist("rain")
    chip = length_chip(app.items.get_row_at_index(0))
    chip.grab_focus()
    app.dur_menu(chip, 0)
    assert until(lambda: isinstance(app.win.get_focus(), base.Gtk.Button) and app.win.get_focus() is not chip, 2)
    assert app.win.get_focus().has_css_class("on"), app.win.get_focus().get_label()
    chip.get_last_child().popdown()
    assert until(lambda: app.win.get_focus() is chip, 2), app.win.get_focus()


def test_keys_taken_back_only_where_the_window_is() -> None:
    """After a menu, Hyprland can leave no window with the keyboard, and this one takes it.

    It doesn't if the user is on another workspace by then.
    """
    asking = lambda: any("ask" in t.name for t in threading.enumerate())    # noqa: E731
    assert until(lambda: not asking(), 2)           # the last menu's
    did, was = [], (keys.hypr.answers, keys.hypr.batch)
    keys.hypr.batch = lambda *a: did.append(a)
    try:
        for space, active, takes in ((1, "", True), (3, "", False), (1, "0x1", False)):
            keys.hypr.answers = lambda *_a, s=space, a=active: (
                {"address": a}, {"id": s}, [{"pid": os.getpid(), "workspace": {"id": 1}}], {"int": 0})
            did.clear()
            keys.hypr_focus()
            assert until(lambda: not asking(), 2)
            assert len(did) == takes, (space, active, did)
    finally:
        keys.hypr.answers, keys.hypr.batch = was


def test_head_of_a_narrow_effects_pane() -> None:
    """The search has it to itself: the word and the count ran into it."""
    on_the_wallpaper("mesh", "fox")
    app.show_tab("meshes")
    turn()
    word = app.fx_count.get_prev_sibling()
    for w, shown in ((200, False), (600, True)):
        # Asked each time, because a late layout reports the pane's real width in between.
        assert until(lambda w=w, s=shown: (app.fx_width(w), word.get_visible() is s)[1], 1), w
    on_the_wallpaper("scene", "rain")


def test_narrowed_with_a_slider_in_use() -> None:
    def scale(w):
        while w is not None:
            if isinstance(w, base.Gtk.Scale) or (s := scale(w.get_first_child())) is None:
                if isinstance(w, base.Gtk.Scale):
                    return w
            else:
                return s
            w = w.get_next_sibling()
        return None
    on_the_wallpaper("mesh", "fox")
    app.show_tab("meshes")
    turn()
    assert scale(app.insp.get_first_child()).grab_focus() and app.insp_busy()
    was, wide = app.win_w, app.narrow
    for w, word in ((900, "TO PLAYLIST ▾"), (1400, "ADD TO PLAYLIST ▾")):
        app.win_w = w
        app._fit_due()
        assert app.reel_menu.get_label() == word and app.insp_busy(), (w, app.reel_menu.get_label())
    app.win_w = was
    app._fit_due()
    assert app.narrow is wide
    on_the_wallpaper("scene", "rain")


def test_loading_without_the_name() -> None:
    long = "A model with a name as long as names may be, 48."
    app.answered({"fps": 30, "loading": f"{long} · loading 42%", "title": long})
    assert app.head_state.get_text() == "LOADING 42%", app.head_state.get_text()
    app.answered({"fps": 30, "loading": "", "title": ""})
    assert app.head_state.get_text() == "30 fps"


def test_a_picture_that_cannot_be_read() -> None:
    """One of the saved pictures is cut short. It is reported and drawn again on the next look.

    This holds if it is the only one to draw.
    """
    app.show_tab("scenes")
    on_the_wallpaper("mesh", "fox")
    looks = L.looks("mesh")
    outs = {lid: pictures.FxRenders.path("mesh", "fox", lid, m, app.made("mesh", "fox")) for lid, m in looks.items()}
    lid = next(iter(looks))
    whole = Gdk.MemoryTexture.new(16, 16, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(bytes(range(256)) * 3), 48).save_to_png_bytes().get_data()
    for k, out in outs.items():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(whole[:len(whole) // 2] if k == lid else whole)
    app.show_tab("meshes")
    assert until(lambda: app.fx_failed == {lid}, 2) and not outs[lid].exists()
    assert not app.fx_tiles[lid].pic.glyph.get_visible() and app.fx_note.get_visible() and app.fx_note_word.get_text().startswith("1 preview")
    assert not app.fx_renders.due and not app.fx_left
    app.show_tab("scenes")
    app.show_tab("meshes")
    assert app.fx_renders.due and app.fx_left == {lid}
    on_the_wallpaper("scene", "rain")


def test_playlist_keys() -> None:
    playlist("rain", "lidar", "signal")
    row = app.items.get_row_at_index(0)
    app.items.select_row(row)
    row.grab_focus()
    key(Gdk.KEY_Delete)
    key(Gdk.KEY_Delete)
    assert items() == ["signal"] and app.trash is None, items()
    key(Gdk.KEY_Delete)                                   # the last one: and one more takes nothing
    key(Gdk.KEY_Delete)
    assert items() == [] and app.trash is None


def test_undo_keeps_what_was_added_since() -> None:
    """An item is removed, the command line adds another, and Ctrl+Z brings the first back.

    The added one stays. Writing the whole old list back would lose it.
    """
    playlist("rain", "lidar", "signal")
    app.remove_item(1)
    L.edit_reel("three", lambda r: r["items"].append({"kind": "scene", "scene": "highway", "dur": 60}))
    app.undo()
    assert items() == ["rain", "lidar", "signal", "highway"], items()
    app.remove_item(0)
    L.remove_reel("three")
    app.undo()
    assert "three" not in L.reels()
    playlist("rain", "lidar")
    app.remove_item(0)
    L.remove_reel("three")
    assert L.new_reel("three", [{"kind": "scene", "scene": "signal", "dur": 60}]) == "three"
    app.undo()
    assert items() == ["signal"], items()                 # another playlist of that name


def test_an_import_takes_the_time_it_takes() -> None:
    """RETRY and LOCATE have no time limit of their own.

    The library's limits, with a second encoder's try, add up to more than four hours.
    """
    given = []
    real, files.run_dg = files.run_dg, lambda *a, timeout=600: given.append((a[1], timeout)) or (True, "")
    try:
        app.show_tab("meshes")
        app.retry("fox")
        app.located(app.ref("fox"), "/x/moved.obj")
        assert until(lambda: len(given) == 2)
    finally:
        files.run_dg = real
    assert given == [("retry", None)] * 2, given


def test_one_file_added_is_picked() -> None:
    """Its tile is the picked one while it is imported. Then it is saved, as after a click.

    Not if another tile was picked meanwhile, and not for two files at once.
    """
    go, file = ROOT / "go", L.MODELS / "owl.obj"
    file.write_text("v 0 0 0\n")

    def entry(**kw) -> None:
        with L.editing() as lib:
            lib["models"]["owl"] = {"name": "Owl", "src": str(file), "added": 2} | kw

    def shown() -> bool:
        return any(a[1:3] == ["mesh", "owl"] for a in asked())
    try:
        for n, another in ((1, False), (1, True), (2, False)):
            ASKED.unlink(missing_ok=True)
            go.unlink(missing_ok=True)
            on_the_wallpaper("mesh", "fox")
            app.show_tab("scenes")
            turn()
            entry(state="importing", stage="bake", p=0.1, pid=os.getpid(), born=L._born(os.getpid()))
            assert app.files_dropped([Gio.File.new_for_path(p) for p in (str(file), "/x/two.obj")[:n]])
            if n == 1:
                assert until(lambda: app.selected_key() == "owl"), "the added file isn't picked"
                app.reload(first=True)
                assert app.selected_key() == "owl" and app.tab == "meshes" and not shown(), "shown before it is ready"
            if another:
                app.pick("bunny")
            entry(state="ready")
            go.touch()
            assert until(lambda: app.foot_note.get_text().startswith(("Added", "Showing"))), app.foot_note.get_text()
            assert until(shown, 0.3 if another or n == 2 else 5) == (n == 1 and not another), (n, another, asked())
            app.drop_timers()
            until(lambda: not app.committing)
    finally:
        go.touch()
        file.unlink()
        with L.editing() as lib:
            lib["models"].pop("owl", None)
        app.drop_timers()
        app.edit = app.edit_for = None
        on_the_wallpaper("scene", "rain")


def test_what_was_removed_is_what_goes() -> None:
    """A playlist and a model are removed here and made again while UNDO shows.

    The command line makes them. The new ones show at once. The command at the end names the old
    ones, so it leaves the new ones alone (test_commands.py).
    """
    playlist("rain")
    app.remove()
    old = app.trash["ref"]
    L.remove_reel("three")
    L.new_reel("three")
    app.reload(first=True)
    assert "three" in app.lib["reels"] and old != L.ref(app.lib, "reels", "three")
    app.empty_trash()
    assert until(lambda: ["wall", "reel", "rm", old] in asked())
    L.remove_reel("three")
    app.show_tab("meshes")
    app.pick("fox")
    app.remove()
    old = app.trash["ref"]
    with L.editing() as lib:
        was = dict(lib["models"]["fox"])
        lib["models"]["fox"]["token"] = "0" * 16
    app.reload(first=True)
    assert "fox" in app.tiles["meshes"]
    app.empty_trash()
    assert until(lambda: ["wall", "remove", old] in asked())
    with L.editing() as lib:
        lib["models"]["fox"] = was
    app.reload(first=True)


def test_a_change_meant_for_another() -> None:
    """The visible playlist and the model being renamed are replaced before the window looks again.

    The new ones are alike, and aren't changed.
    """
    playlist("rain", "lidar")
    new = {"name": "Three", "items": L.reels()["three"]["items"]}
    L.remove_reel("three")
    L.save_reel("three", new)
    app.remove_item(0)
    assert items() == ["rain", "lidar"] and app.reel_back is None and "That playlist is gone" in app.foot_note.get_text()
    app.rename_start()
    L.save_reel("three", new)
    app.reload(first=True)
    ent = app.title_row_box.get_first_child()
    ent.set_text("Another")
    ent.emit("activate")
    assert L.reels()["three"]["name"] == "Three"
    L.remove_reel("three")
    on_the_wallpaper("mesh", "fox")
    app.show_tab("meshes")
    word = app.ref("fox")
    app.rename_start()
    with L.editing() as lib:
        was, lib["models"]["fox"]["token"] = lib["models"]["fox"]["token"], "0" * 16
    app.reload(first=True)
    ent = app.title_row_box.get_first_child()
    ent.set_text("Another")
    ent.emit("activate")
    assert until(lambda: ["wall", "rename", word, "Another"] in asked()), asked()[-1]
    with L.editing() as lib:
        lib["models"]["fox"]["token"] = was
    on_the_wallpaper("scene", "rain")


def test_a_name_being_typed_is_kept() -> None:
    """F2 right after the tab has the keyboard to the end, and a window closed meanwhile saves the name."""
    on_the_wallpaper("mesh", "fox")
    playlist("rain", "lidar")
    real, app.finish = app.finish, lambda destroy=True: None
    try:
        for tab in ("reels", "meshes"):
            app.show_tab(tab)                              # the list gets the keyboard a moment later
            app.rename_start()
            word = app.ref("fox") if tab == "meshes" else ""
            turn()
            assert app.in_text(), (tab, app.win.get_focus())
            app.title_row_box.get_first_child().set_text("Typed")
            app.closing(app.win)
            if tab == "reels":
                assert L.reels()["three"]["name"] == "Typed"
            else:
                assert ["wall", "rename", word, "Typed"] in asked(), asked()[-1]
    finally:
        app.finish = real
        app.win.set_visible(True)
        app.show_tab("reels")
        on_the_wallpaper("scene", "rain")


def test_a_name_being_typed_when_the_tab_goes() -> None:
    """Another tab saves the name, and the field gives up the keyboard before it is removed."""
    on_the_wallpaper("mesh", "fox")
    playlist("rain", "lidar")
    for tab, other in (("meshes", "reels"), ("reels", "meshes")):
        app.show_tab(tab)
        app.rename_start()
        word, ent = app.ref("fox"), app.title_row_box.get_first_child()
        ent.set_text(f"From {tab}")
        turn()
        there: list[bool] = []
        sig = app.win.connect("notify::focus-widget", lambda _w, _p, ent=ent, there=there: there.append(ent.get_parent() is not None))
        app.show_tab(other)
        app.win.disconnect(sig)
        turn()
        assert there[:1] == [True], there
        if tab == "meshes":
            assert until(lambda word=word: ["wall", "rename", word, "From meshes"] in asked()), asked()[-1]
        else:
            assert L.reels()["three"]["name"] == "From reels" and app.edit_for[0] == "meshes", (L.reels()["three"]["name"], app.edit_for)
    app.show_tab("reels")
    on_the_wallpaper("scene", "rain")


def test_a_name_being_typed_when_a_control_is_used() -> None:
    """The field stays for a control beside it, and saves the name once the pane is made again."""
    playlist("rain", "lidar")
    app.show_tab("reels")
    turn()
    app.rename_start()
    app.title_row_box.get_first_child().set_text("From a control")
    app.tagged["order:shuffle"].grab_focus()
    turn()
    app.tagged["order:shuffle"].emit("clicked")
    turn()
    assert (r := L.reels()["three"])["order"] == "shuffle" and r["name"] == "From a control", (r["order"], r["name"])
    on_the_wallpaper("mesh", "fox")
    app.show_tab("meshes")
    assert until(lambda: app.sel["meshes"] == "fox")
    word = app.ref("fox")
    app.rename_start()
    app.title_row_box.get_first_child().set_text("From a click")
    app.side.child_focus(Gtk.DirectionType.TAB_FORWARD)
    f = app.win.get_focus()
    turn()
    app.pick("bunny", now=True)
    assert until(lambda: ["wall", "rename", word, "From a click"] in asked()), (f, asked()[-1])
    assert until(lambda: app.edit_for == ("meshes", "bunny") and not app.committing), app.edit_for
    app.show_tab("reels")
    on_the_wallpaper("scene", "rain")


def test_playlist_pane() -> None:
    playlist("rain", "lidar")
    app.toggle_details()                                  # it built the pane of a model, and raised
    turn()
    assert app.edit_for == ("reels", "three")
    app.toggle_details()
    app.tagged["order:shuffle"].grab_focus()
    app.tagged["order:shuffle"].emit("clicked")
    turn()
    f = app.win.get_focus()
    assert L.reels()["three"]["order"] == "shuffle" and f is app.tagged["order:shuffle"], f
    L.edit_reel("three", lambda r: r["items"].append({"kind": "scene", "scene": "highway"}))
    app.save_reel(lambda r: r.update(transition="fade"))  # over what the window had read last
    assert items() == ["rain", "lidar", "highway"] and L.reels()["three"]["transition"] == "fade"


def test_filter_that_fits_nothing() -> None:
    app.show_tab("meshes")
    app.filter.set_text("zzz")
    turn()
    assert app.nones["meshes"].get_visible()
    key(Gdk.KEY_Escape)
    assert not app.nones["meshes"].get_visible() and app.filter.get_text() == ""


def test_search_folds_what_is_typed() -> None:
    """Accents and capitals don't count, and each word may be anywhere in the name."""
    with L.editing() as lib:
        lib["models"]["fox"]["name"] = "Große Übung"
    app.reload(first=True)
    app.show_tab("meshes")
    try:
        for q, hit in (("grosse", True), ("UBUNG", True), ("übung gro", True), ("grosse zz", False)):
            app.filter.set_text(q)
            assert ("fox" in [c.get_child().key for c in app.shown_tiles()]) is hit, q
    finally:
        app.filter.set_text("")
        with L.editing() as lib:
            lib["models"]["fox"]["name"] = "Fox"
        app.reload(first=True)


def test_a_tile_that_is_not_picked() -> None:
    """Its menu removes and renames it. The wallpaper and the pick on it stay."""
    on_the_wallpaper("mesh", "bunny")
    app.show_tab("meshes")
    assert until(lambda: app.sel["meshes"] == "bunny")
    n = len(asked())
    rows = dict(r[:2] for r in app.tile_rows("fox"))
    rows["Remove from the library"]()
    assert app.trash["id"] == "fox" and app.sel["meshes"] == "bunny" and app.edit["model"] == "bunny", app.sel
    app.untrash()
    rows["Rename"]()
    assert app.edit_for == ("meshes", "fox") and app.in_text()
    key(Gdk.KEY_Escape)
    app.reload(first=True)
    assert app.sel["meshes"] == "bunny" and asked()[n:] == [], asked()[n:]
    on_the_wallpaper("scene", "rain")


def test_playlists_by_name() -> None:
    for i, name in enumerate(("List 10", "ärger", "List 2", "Zoo")):
        L.save_reel(f"n{i}", {"name": name, "items": []})
    try:
        assert [r["name"] for k, r in L.reels().items() if k[0] == "n"] == ["ärger", "List 2", "List 10", "Zoo"]
    finally:
        for i in range(4):
            L.remove_reel(f"n{i}")


def test_foot_fits() -> None:
    def seen() -> int:
        return sum(h.get_visible() for h, *_ in app.key_hints)
    app.show_tab("reels")                                  # the tab whose note has a short form
    app.note_until = 0.0
    assert app.default_note != app.short_note
    for w, whole in ((1400, True), (500, False), (500, False), (1400, True)):
        app.win_w = w
        app.fit_keys()
        assert app.foot_note.get_text() == (app.default_note if whole else app.short_note), w
        assert (seen() == len(app.key_hints)) is whole, (w, seen())


def test_called_up_while_closing() -> None:
    app.show_tab("scenes")
    turn()
    # Not with an arrow, because broadway decides how many are in a row.
    app.pick("highway")
    app.win.close()
    assert app.closing_down and app.committing
    open_line = type("Line", (), {"get_arguments": lambda _s: ["manager"]})()
    app.do_command_line(open_line)
    assert until(lambda: not app.committing) and app.applied()["scene"] == app.edit["scene"] != "rain"
    turn(0.1)
    assert app.win is not None and app.win.get_visible()


def test_enter_twice_makes_one_playlist() -> None:
    app.show_tab("reels")
    turn()
    n = len(L.reels())
    app.reel_new.set_text("Evening")
    app.reel_new.grab_focus()
    assert app.new_reel() and app.reel_new.get_text() == ""
    turn()
    assert app.pane() == "page" and not app.in_text()          # the keys are on the new one
    assert app.new_reel() is None and len(L.reels()) == n + 1, L.reels()


def test_keys_come_back_from_the_playlist_menu() -> None:
    app.show_tab("scenes")
    turn()
    app.focus_grid()
    f = app.win.get_focus()
    key(Gdk.KEY_r)
    assert app.reel_menu_pop.get_visible()
    app.reel_menu_pop.popdown()
    assert until(lambda: app.win.get_focus() is f, 2), app.win.get_focus()


def test_a_library_that_cannot_be_read() -> None:
    """What was in it stays in view, it is said, and nothing is imported into it again."""
    was = L.INDEX.read_bytes()
    L.INDEX.write_text("{ not json")
    app.reload(first=True)
    assert app.trouble and "library.json is damaged" in app.foot_note.get_text() and app.foot_note.has_css_class("bad")
    assert "fox" in app.lib["models"]
    L.INDEX.write_bytes(was)
    app.try_library()
    assert not app.trouble


def test_a_note_ends_with_the_next_pick() -> None:
    app.show_tab("scenes")
    app.undo_until = 0.0
    app.note("Can't remove it", bad=True)
    app.pick(next(k for k in app.tiles["scenes"] if k != app.sel["scenes"]))
    assert not app.foot_note.has_css_class("bad")
    saved()


def test_a_playlist_item_that_is_gone() -> None:
    L.save_reel("three", {"name": "Three", "items": [{"kind": "scene", "scene": "rain", "dur": 60},
                                                    {"kind": "mesh", "model": "nobody", "look": "scan", "dur": 60}]})
    app.reload(first=True)
    app.show_tab("reels")
    app.reel_sel = "three"
    app.fill_items()
    rows = [app.items.get_row_at_index(i) for i in range(2)]
    assert [r.has_css_class("gone") for r in rows] == [False, True]
    on_now = {"wall": "reel", "wall_reel": {"name": "three"}, "wall_on": True}
    was = base.STATE.read_text()
    base.STATE.write_text(json.dumps(on_now))
    app.reload(first=True)
    app.answered({"shown": "rain", "reel": {"id": "three", "index": 0}})
    rows = [app.items.get_row_at_index(i) for i in range(2)]
    assert [r.has_css_class("playing") for r in rows] == [True, False]
    app.answered({"shown": "rain", "reel": {"id": "three", "index": 1}})
    assert [r.has_css_class("playing") for r in rows] == [False, True]
    with L.editing() as lib:                    # the playlist is the same, what it plays is there now
        lib["models"]["nobody"] = {"name": "Nobody", "src": lib["models"]["fox"]["src"], "state": "ready", "added": 2}
    app.reload(first=True)
    assert not app.items.get_row_at_index(1).has_css_class("gone")
    with L.editing() as lib:
        del lib["models"]["nobody"]
    app.reload(first=True)
    assert app.items.get_row_at_index(1).has_css_class("gone")
    app.status = {}
    base.STATE.write_text(was)
    app.reload(first=True)


def test_another_hue_keeps_the_rows() -> None:
    """IRIDIUM's hue moves every second. A playlist's pictures follow it, and its rows stay.

    Rows made again would end a drag and close the menu that is open on one.
    """
    playlist("rain", "lidar")
    rows = [app.items.get_row_at_index(i) for i in range(2)]
    until(lambda: all(r.pic.tex is not None for r in rows))
    was, pal = [r.pic.tex for r in rows], base.CONF / "digitalis" / "current" / "palette.json"
    had = pal.read_text() if pal.exists() else None
    pal.parent.mkdir(parents=True, exist_ok=True)
    pal.write_text(json.dumps({"mode": "blue", "modes": {"blue": {"primary": "#00a5d8", "bg": "#101415"}}}))
    app.recolour()
    assert until(lambda: all(r.pic.tex is not t for r, t in zip(rows, was)))
    assert [app.items.get_row_at_index(i) for i in range(2)] == rows
    pal.write_text(had) if had is not None else pal.unlink()
    app.recolour()


def test_a_tile_names_itself_once() -> None:
    """The pointer over a tile says its name only where the label had to cut it."""
    from gi.repository import Gtk
    app.show_tab("scenes")
    tile = app.tiles["scenes"]["rain"]

    def tips() -> bool:
        return tile.emit("query-tooltip", 5, 5, False, Gtk.Tooltip())
    try:
        assert until(lambda: tile.name.get_width() > 0) and not tips(), tile.name.get_text()
        was = tile.name.get_text()
        tile.name.set_text("A name far too long for the tile that it stands under " * 2)
        assert until(tips, 2)
        tile.name.set_text(was)
        assert until(lambda: not tips(), 2)
    finally:
        tile.sig = None

    def said(w) -> bool:
        return w.emit("query-tooltip", 5, 5, False, Gtk.Tooltip())
    app.pick("rain")

    def chips() -> list:
        return [w for k, w in app.tagged.items() if k.startswith("layer:")]
    assert until(lambda: chips() and all(w.get_width() for w in chips()), 2)
    assert not any(map(said, chips())), [w.get_label() for w in chips() if said(w)]
    app.note("Removed")
    turn(0.05)
    assert not said(app.foot_note)
    app.note("3 files couldn't be added", tip="a.mp4: unreadable")
    assert said(app.foot_note)
    app.quiet()


def test_colours_of_pictures() -> None:
    """A grey picture in the mode's accent.

    Black stays black, white stays white, and between them is the accent's hue. A dark one is
    lifted, but its background stays.
    """
    import numpy as np
    from PIL import Image
    r = pictures.ramp("#f17b00")
    assert (r[0] < 6).all() and (r[-1] > 249).all() and r[150][0] > r[150][2] + 60, r[150]
    assert (np.diff(r.astype(int).sum(axis=1)) >= -2).all()
    f = ROOT / "dark.png"
    a = np.full((40, 40, 3), 20, "uint8")
    a[:4] = 50
    Image.fromarray(a).save(f)
    lifted = pictures.treated(str(f), "", True, "#141414")
    assert lifted[0, 0, 0] >= 95 and lifted[20, 20, 0] == 20, lifted[0, 0]


if __name__ == "__main__":
    bad = []
    raised = []
    sys.excepthook = lambda t, e, tb: raised.append(f"{t.__name__}: {e}")      # in a GTK callback: it goes on
    open_window()
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            raised.clear()
            try:
                fn()
                assert not raised, raised
            except Exception as e:
                bad.append(name)
                print(f"{name}: {type(e).__name__}: {e}")
    print("manager window: " + (f"{len(bad)} failed" if bad else "ok"), flush=True)
    broadway.kill()
    shutil.rmtree(ROOT, ignore_errors=True)
    os._exit(1 if bad else 0)
