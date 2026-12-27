"""`digitalis wall` on the library while something else writes to it too.

A playlist changes between the command's read and its write. Also what `remove` and `rename` leave
in state.json. Nothing is started or signalled, and the library is the test's own. Run as `python3
tests/wall-manager/test_commands.py`.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "wall"))
from _sandbox import digitalis, sandbox, wall_dir  # noqa: E402

ROOT = sandbox()
wall_dir()
import library as L  # noqa: E402

DG = digitalis()
STATE = ROOT / "conf" / "digitalis" / "state.json"


def wall(*args: str, meanwhile=None) -> str:
    """The command; meanwhile() happens once it has read the library."""
    load = L.load

    def read(*a, **k):
        lib = load(*a, **k)
        L.load = load
        if meanwhile is not None:
            meanwhile()
        return lib
    L.load = read
    out = io.StringIO()
    try:
        with contextlib.redirect_stdout(out):
            DG.cmd_wall(list(args))
    finally:
        L.load = load
    return out.getvalue()


def fails(what, words: str) -> None:
    try:
        what()
    except DG.Fail as e:
        assert words in str(e), e
        return
    raise AssertionError(f"no error with {words!r}")


def scenes(rid: str) -> list[str]:
    return [i["scene"] for i in L.reels()[rid]["items"]]


def item(scene: str) -> dict:
    return {"kind": "scene", "scene": scene, "dur": 60}


def test_playlist_changed_meanwhile() -> None:
    """`wall playlist add` and `set` keep what the manager added since they read the playlist."""
    L.save_reel("night", {"name": "Night", "items": [item("rain")]})
    said = wall("playlist", "add", "Night", "lidar", meanwhile=lambda: L.edit_reel("night", lambda r: r["items"].append(item("signal"))))
    assert scenes("night") == ["rain", "signal", "lidar"] and "3 items" in said, (scenes("night"), said)
    wall("playlist", "set", "night", "order", "shuffle", meanwhile=lambda: L.edit_reel("night", lambda r: r["items"].pop(0)))
    assert scenes("night") == ["signal", "lidar"] and L.reels()["night"]["order"] == "shuffle"


def test_add_names_the_entry_at_once() -> None:
    """The manager picks a new file by the ID that `wall add --json` says before the import begins."""
    f = ROOT / "new.obj"
    f.write_text("v 0 0 0\n")
    real, L._import = L._import, lambda *_a: print("the import")
    try:
        entered, begun, ended = wall("add", "--json", str(f)).splitlines()
    finally:
        L._import = real
    assert json.loads(entered) == {"file": str(f), "stage": "entered", "id": "new"} and begun == "the import"
    assert json.loads(ended)["id"] == "new"


def test_playlist_made_meanwhile() -> None:
    (L.REELS / "broken.json").write_text("{ half a playlist")          # its owner may still mend it
    wall("playlist", "new", "Broken", "rain")
    assert (L.REELS / "broken.json").read_text() == "{ half a playlist" and scenes("broken-2") == ["rain"]
    wall("playlist", "add", "Late", "lidar", meanwhile=lambda: L.save_reel("late", {"name": "Late", "items": [item("rain")]}))
    assert scenes("late") == ["rain", "lidar"] and "late-2" not in L.reels()
    # `night` is there under another name, and goes between the read and the write: the new one gets
    # that id, and each item once
    L.save_reel("night", {"name": "Evening", "items": []})
    wall("playlist", "new", "Night!", "rain", meanwhile=lambda: L.remove_reel("night"))
    assert L.reels()["night"]["name"] == "Night!" and scenes("night") == ["rain"], scenes("night")
    try:
        wall("playlist", "new", "Soon", meanwhile=lambda: L.save_reel("soon", {"name": "Soon", "items": [item("rain")]}))
        raise AssertionError("made twice")
    except DG.Fail:
        assert scenes("soon") == ["rain"]


def test_the_one_that_was_meant() -> None:
    """The manager's delayed commands name exactly what was removed there.

    They are `wall remove` and `wall playlist rm`. Another one that was made under its id since then
    stays.
    """
    (f := ROOT / "sea.mp4").write_bytes(b"x")
    for args, make in ((("remove",), lambda: L.editing()), (("playlist", "rm"), None)):
        table = "clips" if make else "reels"

        def new(table=table) -> None:
            if table == "reels":
                L.remove_reel("sea")
                L.new_reel("Sea")
                return
            with L.editing() as lib:
                lib["clips"]["sea"] = {"name": "Sea", "src": str(f), "state": "ready", "added": 1}
            L.give_tokens()
        new()
        old = L.ref(L.load(), table, "sea")
        new()
        now = L.load()[table]["sea"]
        try:
            wall(*args, old)
            raise AssertionError("it went")
        except DG.Fail as e:
            assert "another one" in str(e) and "@" not in str(e), e
        assert L.load()[table]["sea"] == now
        wall(*args, L.ref(L.load(), table, "sea"))
        assert "sea" not in L.load()[table]


def test_removing_leaves_it_off() -> None:
    """Removing what an "off" wallpaper last showed, a video or a playlist, leaves it off.

    If the wallpaper is on, the last scene shows instead.
    """
    def off_and_on(st: dict, *args: str) -> None:
        for on in (False, True):
            f = ROOT / "sea.mp4"
            f.write_bytes(b"x")
            with L.editing() as lib:
                lib["clips"]["sea"] = {"name": "Sea", "src": str(f), "state": "ready"}
            L.save_reel("trip", {"name": "Trip", "items": [item("rain")]})
            STATE.write_text(json.dumps({"wall_scene": "signal", "wall_on": on, **st}))
            DG.started, DG.told = started, told = [], []
            wall(*args)
            now = json.loads(STATE.read_text())
            assert now["wall"] == "signal" and now["wall_on"] is on and not now.get("wall_feed") and not now.get("wall_reel"), now
            assert bool(started or told) is on, (on, started, told)
    off_and_on({"wall": "feed", "wall_feed": {"clip": "sea"}}, "remove", "sea")
    off_and_on({"wall": "reel", "wall_reel": {"name": "trip"}}, "playlist", "rm", "trip")


def test_playlist_name_is_kept_as_typed() -> None:
    L.save_reel("drive", {"name": "Drive", "items": []})
    wall("playlist", "set", "drive", "name", "Night Drive", "order", "SHUFFLE", "kick", "Off")
    r = L.reels()["drive"]
    assert (r["name"], r["order"], r["on_kick"]) == ("Night Drive", "shuffle", False), r


def test_long_playlist_names() -> None:
    """Two that begin with the same 48 characters, each found by the name that was typed."""
    first, second = (f"Everything we filmed on the long way round to the {sea} sea" for sea in ("North", "Black"))
    for name in (first, "Everything we filmed on the long way round to th"):
        wall("playlist", "new", name, "rain")
    assert "2 items" in wall("playlist", "add", first, "lidar")
    fails(lambda: wall("playlist", "new", second), "already have")        # the same once it is cut
    fails(lambda: wall("playlist", "new", " \t"), "needs a name")


def test_cycle_goes_to_what_can_play() -> None:
    """Super+Shift+W doesn't stop at a file that is gone or at an empty playlist if there is another."""
    (f := ROOT / "here.mp4").write_bytes(b"x")
    with L.editing() as lib:
        lib["clips"] = {"here": {"name": "Here", "src": str(f), "state": "ready"},
                        "gone": {"name": "Gone", "src": str(ROOT / "gone.mp4"), "state": "ready"}}
    L.save_reel("empty", {"name": "Empty", "items": []})
    L.save_reel("full", {"name": "Full", "items": [item("rain")]})
    for before, now, sub, want in (("city", "feed", "wall_feed", {"clip": "here"}), ("mesh", "reel", "wall_reel", None)):
        STATE.write_text(json.dumps({"wall": before, "wall_scene": "rain", "wall_on": True, "wall_feed": {"clip": "gone"},
                                     "wall_mesh": {"model": "gone"}, "wall_reel": {"name": "empty"}}))
        order = DG.wall_cycle_order(DG.load_state(), L.load())
        st = json.loads(STATE.read_text())
        STATE.write_text(json.dumps(st | {"wall": order[order.index(now) - 1]}))
        wall("cycle")
        st = json.loads(STATE.read_text())
        assert st["wall"] == now and (st[sub] == want if want else L.reels()[st[sub]["name"]]["items"]), st


def test_remove_and_rename_by_kind() -> None:
    """video:ID (or clip:ID) and model:ID name one of two entries that share an id, as an old index can have.

    The wallpaper's state and its corner tag follow that entry and not the other.
    """
    def lib_and_state(wall_: str) -> None:
        with L.editing() as lib:
            for t, ext in (("clips", "mp4"), ("models", "obj")):
                f = ROOT / f"fox.{ext}"
                f.write_bytes(b"x")
                lib[t]["fox"] = {"name": "Fox", "src": str(f), "state": "ready"}
        STATE.write_text(json.dumps({"wall": wall_, "wall_scene": "rain", "wall_on": True, "wall_feed": {"clip": "fox"},
                                     "wall_mesh": {"model": "fox"}}))
    lib_and_state("mesh")
    wall("remove", "model:fox")
    st = json.loads(STATE.read_text())
    assert st["wall"] == "rain" and not st["wall_mesh"] and st["wall_feed"] == {"clip": "fox"}, st
    lib_and_state("mesh")
    wall("remove", "video:fox")                         # the word of a playlist's item
    st = json.loads(STATE.read_text())
    assert st["wall"] == "mesh" and st["wall_mesh"] == {"model": "fox"} and not st["wall_feed"], st
    lib_and_state("feed")
    told = DG.told = []
    wall("rename", "clip:fox", "New", "name")
    assert L.load()["clips"]["fox"]["name"] == "New name" and [n for n, _s in told] == ["wall"], told


def test_scan_says_which_are_new() -> None:
    def scan(progress=None):
        with L.editing() as lib:
            lib["clips"]["fresh"] = dict(lib["clips"]["had"])
        return ["had", "fresh"], []
    with L.editing() as lib:
        lib["clips"]["had"] = {"name": "Had", "src": __file__, "state": "ready"}
    real, L.scan = L.scan, scan
    try:
        said = [ln.split("\t")[0] for ln in wall("scan").splitlines()]
    finally:
        L.scan = real
    assert said == ["converted again had", "added fresh"], said


if __name__ == "__main__":
    bad = []
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"wall": "rain", "wall_scene": "rain", "wall_on": True}))
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
            except Exception as e:
                bad.append(name)
                print(f"{name}: {type(e).__name__}: {str(e)[:300]}")
    print("wall commands: " + (f"{len(bad)} failed" if bad else "ok"))
    sys.exit(1 if bad else 0)
