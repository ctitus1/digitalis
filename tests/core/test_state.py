"""state.json and themes.json: what a damaged file costs, and changes made at the same moment."""
from __future__ import annotations

import contextlib
import io
import json
import threading

from _sandbox import digitalis, run, sandbox, unreadable

root = sandbox()
dg = digitalis()


def put(path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def test_nonsense_falls_back_key_by_key() -> None:
    put(dg.STATE_FILE, json.dumps({"mode": "nvidia", "fx": "sepia", "gaps": "yes", "kbd_brightness": 400, "wall": "spectrum",
                                   "wall_feed": 3, "idle": {"lock": "10m", "sleep": "1y", "x": 1}, "mine": [1]}))
    st = dg.load_state()
    assert (st["mode"], st["fx"], st["gaps"], st["kbd_brightness"], st["wall"]) == ("green", "off", True, 100, "rain"), st
    assert "wall_feed" not in st and st["idle"] == {"lock": "10m"} and st["mine"] == [1], st
    for text in ("", "{", "[]", "null", "\x00"):
        put(dg.STATE_FILE, text)
        assert dg.load_state() == dg.DEFAULT_STATE, text


def test_a_state_from_the_first_release() -> None:
    """It had scenes only: the one on show is the one to come back to after a video."""
    put(dg.STATE_FILE, json.dumps({"mode": "purple", "wall": "rain", "wall_on": True}))
    with dg.state_change() as st:
        st["wall"] = "feed"
    assert dg.load_state()["wall_scene"] == "rain"


def test_a_damaged_file_is_kept() -> None:
    """A state.json that isn't JSON, such as after a hand edit, is kept beside the new one.

    The next change replaces it with the defaults plus that change.
    """
    hand = '{"mode": "green", "gaps": false,, "zones": false}'
    put(dg.STATE_FILE, hand)
    with contextlib.redirect_stderr(io.StringIO()) as err, dg.state_change() as st:
        st["kbd_brightness"] = 40
    assert dg.load_state()["kbd_brightness"] == 40
    assert dg.STATE_FILE.with_name("state.json.broken").read_text() == hand and "state.json.broken" in err.getvalue()
    themes = '{"hue": 10, "saved": {"mine": {"hue": 5}}'
    put(dg.THEMES_FILE, themes)
    with contextlib.redirect_stderr(io.StringIO()):
        dg.save_themes(dg.load_themes())
    assert dg.THEMES_FILE.with_name("themes.json.broken").read_text() == themes
    # nor is it lost when there is no room for the copy
    for f, change in ((dg.STATE_FILE, dg.save_state), (dg.THEMES_FILE, dg.save_themes)):
        put(f, hand)
        broken = f.with_name(f.name + ".broken")
        broken.unlink()
        broken.mkdir()
        (broken / f.name).mkdir()                       # what the copy can't be written to
        try:
            change({})
            raise AssertionError("written over")
        except dg.Fail as e:
            assert "Nothing changed" in str(e)
        assert f.read_text() == hand
        (broken / f.name).rmdir()
        broken.rmdir()
        broken.touch()
        put(f, "{}")
    # JSON, but no settings
    put(dg.STATE_FILE, "[]")
    with contextlib.redirect_stderr(io.StringIO()) as err, dg.state_change():
        pass
    assert dg.STATE_FILE.with_name("state.json.broken").read_text() == "[]" and "holds no settings" in err.getvalue()
    # a good file, and a missing one, leave no copy
    for f in (dg.STATE_FILE, dg.THEMES_FILE):
        f.with_name(f.name + ".broken").unlink()
    dg.save_themes(dg.load_themes())
    dg.STATE_FILE.unlink()
    with dg.state_change():
        pass
    assert not list(dg.STATE_DIR.glob("*.broken"))


def test_a_link_into_a_folder_of_dotfiles_stays() -> None:
    there = root / "dotfiles" / "state.json"
    there.parent.mkdir()
    dg.STATE_FILE.unlink(missing_ok=True)
    dg.STATE_FILE.symlink_to(there)                     # leads nowhere yet
    for gaps in (False, True):
        with dg.state_change() as st:
            st["gaps"] = gaps
        assert dg.STATE_FILE.is_symlink() and json.loads(there.read_text())["gaps"] is gaps
    dg.STATE_FILE.unlink()


def test_a_file_that_cannot_be_read() -> None:
    """No file handle left for a moment: a change waits, and is made to what the file says.

    For longer: nothing is written over it with the defaults.
    """
    saved = {"hue": 10, "rainbow": 25, "saved": {"mine": {"hue": 5}}}
    put(dg.STATE_FILE, json.dumps({"mode": "mine", "gaps": False}))
    put(dg.THEMES_FILE, json.dumps(saved))
    dg.READ_AGAIN_S = 0.2

    def change_themes() -> None:
        th = dg.load_themes(sure=True)
        th["hue"] = 11
        dg.save_themes(th)
    for bad, change in ((dg.STATE_FILE, lambda: zones(False)), (dg.THEMES_FILE, change_themes)):
        before = bad.read_text()
        with unreadable(bad):
            try:
                change()
                raise AssertionError(f"changed from the defaults: {bad.name}")
            except dg.Unread as e:
                assert "Nothing changed" in str(e)
        assert bad.read_text() == before
        with unreadable(bad, 1):
            change()
    assert json.loads(dg.THEMES_FILE.read_text()) == {**saved, "hue": 11}
    st = dg.load_state()
    assert (st["mode"], st["gaps"], st["zones"]) == ("mine", False, False), st


def zones(on: bool) -> None:
    with dg.state_change() as st:
        st["zones"] = on


def test_a_theme_file_that_cannot_be_read_keeps_no_setting_from_changing() -> None:
    """If the file of saved modes can't be read, the mode can't be checked, so it stays."""
    dg.READ_AGAIN_S = 0.1
    for mode in ("green", "custom", "mine"):
        put(dg.STATE_FILE, json.dumps({"mode": mode}))
        with unreadable(dg.THEMES_FILE) as left:
            before = left[0]
            zones(False)
            assert (left[0] == before) == (mode != "mine"), "themes.json has nothing to do with it"
        st = json.loads(dg.STATE_FILE.read_text())
        assert (st["mode"], st["zones"]) == (mode, False), st


def test_changes_at_once_all_stay() -> None:
    dg.STATE_FILE.unlink(missing_ok=True)

    def work(i: int) -> None:
        for n in range(20):
            with dg.state_change() as st:
                st[f"t{i}"] = n
    ts = [threading.Thread(target=work, args=(i,)) for i in range(6)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    st = dg.load_state()
    assert [st[f"t{i}"] for i in range(6)] == [19] * 6, st
    assert not list(dg.STATE_DIR.glob(".*.dgtmp"))


def test_themes_validated() -> None:
    put(dg.THEMES_FILE, json.dumps({"hue": 725.4, "rainbow": True, "saved": {
        "ok": {"hue": 361}, "green": {"hue": 1}, "custom-b": {"hue": 1}, "Bad Name": {"hue": 1}, "nohue": {}, "nan": {"hue": "x"}}}))
    assert dg.load_themes() == {"hue": 5, "rainbow": 25, "saved": {"ok": {"hue": 1}}}
    saved = dg.load_themes()["saved"]
    assert dg.next_mode(dg.BUILTIN_MODES[-1], saved) == "ok" and dg.next_mode("ok", saved) == dg.BUILTIN_MODES[0]
    assert dg.next_mode("custom", saved, -1) == "ok"


def test_a_new_built_in_mode_leaves_a_saved_one() -> None:
    """An update brings a mode with the name of a saved one. The saved one keeps its colour, and stays on."""
    put(dg.THEMES_FILE, json.dumps({"hue": 5, "saved": {"moss": {"hue": 120}, "green": {"hue": 10, "ground": 20, "strength": 30}, "green-2": {"hue": 1},
                                                        "rainbow": {"hue": 3}}}))
    put(dg.STATE_FILE, json.dumps({"mode": "green", "gaps": 3}))
    err = io.StringIO()
    with contextlib.redirect_stderr(err), dg.theme_lock():
        assert dg.load_state()["mode"] == "green-3"
    assert dg.load_themes() == {"hue": 5, "rainbow": 25, "saved": {"moss": {"hue": 120}, "green-3": {"hue": 10, "ground": 20, "strength": 30}, "green-2": {"hue": 1},
                                                                   "rainbow2": {"hue": 3}}}
    assert "green is called green-3" in err.getvalue() and len(err.getvalue().splitlines()) == 2, err.getvalue()
    with dg.state_change() as st:
        st["mode"] = "green"                        # picked now, it is the built-in one
    with contextlib.redirect_stderr(again := io.StringIO()), dg.theme_lock():
        assert dg.load_state()["mode"] == "green" and not again.getvalue()


def test_a_background_of_its_own() -> None:
    put(dg.THEMES_FILE, json.dumps({"hue": 10, "ground": 400, "saved": {
        "full": {"hue": 182, "ground": 250, "strength": 900}, "usual": {"hue": 182, "ground": 250}, "plain": {"hue": 182},
        "bad": {"hue": 182, "ground": "blue", "strength": 50}}}))
    th = dg.load_themes()
    assert {k: th[k] for k in ("hue", "ground", "strength")} == {"hue": 10, "ground": 40, "strength": 40}
    assert th["saved"] == {"full": {"hue": 182, "ground": 250, "strength": 100}, "usual": {"hue": 182, "ground": 250, "strength": 40},
                           "plain": {"hue": 182}, "bad": {"hue": 182}}
    pal = dg.load_palette()["mode"]
    # a mode saved without one is what it always was: greys of its accent's hue, chroma 0.006
    assert {k: pal["plain"][k] for k in ("bg", "fg", "primary")} == {"bg": "#131616", "fg": "#e8eeed", "primary": "#00b9a6"}
    assert pal["usual"]["primary"] == pal["plain"]["primary"] and pal["usual"]["bg"] == "#13161a" and pal["bad"]["bg"] == pal["plain"]["bg"]


def test_wrong_types_inside_a_setting_give_its_default() -> None:
    from common import settings
    for key, bad in (("wall_layers", {"layers": 5}), ("wall_feed", {"params": 5}), ("wall_feed", {"clip": {}}), ("wall_mesh", {"layers": 5})):
        assert not settings.clean({key: bad}).get(key), (key, bad)
    assert settings.own_colour({"hue": 10 ** 400}) == {}
    assert settings.clean({"wall_feed": {"clip": "a", "layers": ["b"]}})["wall_feed"]["clip"] == "a"


run(dict(globals()))
