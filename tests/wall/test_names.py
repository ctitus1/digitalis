"""The wallpaper's names: one table in labels.py, which every surface reads.

The CLI takes the ids and the aliases. An alias written by hand in state.json reads back as its id.
`wall list --json` names everything. Nothing is started or signalled. Run as `python3
tests/wall/test_names.py` or with pytest.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _sandbox import REPO, digitalis, sandbox  # noqa: E402

sandbox()                                        # before labels, which reads the user's scenes at once
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets/wall")]
from common import labels  # noqa: E402

NAMES = {"rain": "Rain · Spectrum", "soundbar": "Rain · Equaliser", "lidar": "LiDAR · City",     # in the order shown
         "highway": "LiDAR · Highway", "sound-city": "Sound · City", "sound-highway": "Sound · Highway", "descent": "LiDAR · Descent", "signal": "Circuit · Signal",
         "field": "Field · Solar Wind"}


def test_table() -> None:
    assert dict(labels.WALLS) == NAMES and [i for i, _n in labels.WALLS] == list(NAMES), labels.WALLS
    assert labels.WALL_IDS == (*NAMES, "feed", "mesh", "reel")
    for word, sid in (("spectrum", "rain"), ("Equaliser", "soundbar"), ("equalizer", "soundbar"), ("EQ", "soundbar"),
                      ("city", "lidar"), ("circuit", "signal"), ("board", "signal"), ("hwy", "highway"),
                      ("powder", "descent"), ("mountain", "descent"), ("solarwind", "field"), ("track", "descent"), ("video", "feed"), ("3d", "mesh"),
                      ("playlist", "reel"), ("rain", "rain"), ("nonsense", "")):
        assert labels.wall_id(word) == sid, (word, labels.wall_id(word), sid)
    # no alias is a look's or another family's word (DETECT, not TRACK: design §1.1)
    assert not set(labels.WALL_ALIASES) & set(NAMES)
    # a scene that is gone has a successor, and no list offers the old name
    assert not set(labels.WALL_RETIRED) & {*NAMES, *labels.WALL_ALIASES} and set(labels.WALL_RETIRED.values()) <= set(NAMES)
    lib = {"clips": {"bad-apple": {"name": "Bad Apple"}}, "models": {"bunny": {"name": "Bunny"}},
           "reels": {"night-shift": {"name": "Night shift"}}}
    assert labels.wall_name({"wall": "rain"}) == "Rain · Spectrum"
    assert labels.wall_name({"wall": "soundbar"}, caps=True) == "RAIN · EQUALISER"
    # the words people say on every surface; the ids (feed, mesh, reel) stay state.json's and the
    # CLI's
    assert labels.wall_name({"wall": "feed", "wall_feed": {"clip": "bad-apple", "look": "glyph"}}, lib) == "Video · Bad Apple · Glyph"
    assert labels.wall_name({"wall": "mesh", "wall_mesh": {"model": "bunny", "look": "scan"}}, lib) == "Model · Bunny · Scan"
    assert labels.wall_name({"wall": "reel", "wall_reel": {"name": "night-shift"}}, lib) == "Playlist · Night shift"
    assert labels.wall_name({"wall": "feed", "wall_feed": {"clip": "bad-apple", "look": "glyph", "layers": ["rain", "scanlines"]}},
                            lib) == "Video · Bad Apple · Glyph + Code rain + Scanlines"
    assert dict(labels.KINDS) == {"scene": "Scene", "feed": "Video", "mesh": "Model", "reel": "Playlist"}
    for word, known in (("effect", "look"), ("fx", "look"), ("camera", "rig"), ("videos", "feeds"), ("models", "meshes"),
                        ("playlists", "reels"), ("effects", "looks")):
        assert labels.WALL_WORDS[word] == known, word


def test_a_line_about_each() -> None:
    """Every built-in has its one line (or none, said as ""): a sentence that fits a menu's foot."""
    sandbox()                                # first: the package takes its paths as it is imported
    dg = digitalis()
    for table, ids in ((labels.MODE_ABOUT, labels.BUILTIN_MODES), (labels.SCENE_ABOUT, NAMES), (labels.FX_ABOUT, dict(labels.FX)),
                       (labels.KBD_ABOUT, dg.KBD_EFFECTS)):
        assert set(table) == set(ids), set(table) ^ set(ids)
        for sid, line in table.items():
            assert not line or line.endswith(".") and len(line) <= 60 and line[0].isupper(), (sid, line)


def test_surfaces_read_the_table() -> None:
    """No surface has a copy of the table in labels.

    The panel, the console, the CLI and the manager take their lists from it. No old name is left,
    and the CLI's help has the table's names.
    """
    uses = {"widgets/quick/panels/wallpaper.py": "labels.SCENES", "widgets/hud/hud.py": "labels.scene_ids(",
            "widgets/wall/manager.py": "labels.scenes()", "lib/digitalis/wall.py": "labels.scene_ids("}
    for f, ref in uses.items():
        assert ref in (REPO / f).read_text(), f"{f} doesn't read {ref}"
    for f in ("widgets/quick/panels/wallpaper.py", "widgets/hud/hud.py", "lib/digitalis/wall.py", "lib/digitalis/menus.py", "README.md", "docs/reference/wallpapers.md"):
        text = (REPO / f).read_text()
        for old in ('"Soundbar"', "'Soundbar'", "SOUNDBAR</b>", "**Soundbar**"):
            assert old not in text, f"{f} still says {old}"
    said = " ".join((REPO / "lib" / "digitalis" / "commands.py").read_text().split())
    for name in NAMES.values():
        assert name in said, name


def test_cli_aliases_and_state() -> None:
    sandbox()
    dg = digitalis()
    assert dict(labels.WALLS) == NAMES
    for word, sid in (("spectrum", "rain"), ("equaliser", "soundbar"), ("eq", "soundbar"), ("city", "lidar"),
                      ("powder", "descent"), ("lidar-scan", "lidar"), ("highway", "highway")):
        assert dg.main(["wall", word]) == 0
        st = json.loads(dg.STATE_FILE.read_text())
        assert st["wall"] == sid and st["wall_scene"] == sid and st["wall_on"], (word, st)
    # a hand-written alias reads back as its id; nonsense falls back to the default
    st = json.loads(dg.STATE_FILE.read_text())
    st["wall"] = "spectrum"
    dg.STATE_FILE.write_text(json.dumps(st))
    assert dg.load_state()["wall"] == "rain"
    # what was saved under the name of a scene that is gone shows its successor
    dg.STATE_FILE.write_text(json.dumps({"wall": "powder", "wall_scene": "powder"}))
    got = dg.load_state()
    assert got["wall"] == got["wall_scene"] == "descent" and labels.wall_name({"wall": "powder"}) == NAMES["descent"], got
    dg.STATE_FILE.write_text(json.dumps({"wall": "feed", "wall_scene": "powder"}))
    assert dg.load_state()["wall_scene"] == "descent"
    import library
    others = [{"kind": "scene", "scene": "gone"}, {"kind": "feed", "clip": "x"}]
    reel = library.clean_reel({"items": [{"kind": "scene", "scene": "powder", "dur": 9}, *others]})
    assert reel["items"] == [{"kind": "scene", "scene": "descent", "dur": 9}, *others], reel
    st["wall"] = "fishtank"
    st["wall_feed"] = "not a dict"
    dg.STATE_FILE.write_text(json.dumps(st))
    got = dg.load_state()
    assert got["wall"] == "rain" and "wall_feed" not in got
    # a new desktop starts with the first scene of the table, and so does whatever finds no state at
    # all
    dg.STATE_FILE.unlink()
    got = dg.load_state()
    assert (got["wall"], got["wall_scene"], labels.wall_name({})) == ("rain", "rain", "Rain · Spectrum"), got
    # Super+Shift+W goes round the scenes and says where it went, by name
    dg.main(["wall", "soundbar"])
    dg.notes.clear()
    assert dg.main(["wall", "cycle"]) == 0
    assert dg.load_state()["wall"] == "lidar" and dg.notes == ["LiDAR · City"], dg.notes
    order = dg.wall_cycle_order(dg.load_state(), {"clips": {}, "models": {}, "reels": {}})
    assert order[:len(NAMES)] == list(NAMES) and "feed" not in order, order       # no clip yet: no feed in the round
    with contextlib.redirect_stderr(io.StringIO()):
        assert dg.main(["wall", "fishtank"]) == 2, "an unknown scene was accepted"


def test_nobodys_own() -> None:
    """The names are the built-in ones, whatever the person who runs this has made."""
    assert "dg-wall-test-" in str(labels.OWN_LOOKS), labels.OWN_LOOKS


def test_list_json() -> None:
    sandbox()
    dg = digitalis()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert dg.main(["wall", "list", "--json"]) == 0
    d = json.loads(out.getvalue())
    assert [s["name"] for s in d["scenes"]] == list(NAMES.values())
    assert {m["id"] for m in d["meshes"]} >= {"knot", "teapot", "terrain"}
    assert d["meshes"][0]["name"].startswith("Model · ")
    assert "layers" in d and all("group" in x and "music" in x for x in d["looks"]), d.keys()
    assert [r["name"] for r in d["rigs"]] == ["Still", "Orbit", "Drift", "Cinema"]


def test_bench_arguments() -> None:
    """`wall bench ITEM… --secs 5 --json`: the flags are flags, not items (B's report)."""
    import socket
    import threading
    root = sandbox()
    dg = digitalis()
    dg.RUN.mkdir(parents=True, exist_ok=True)
    dg.running_pid = lambda name: 4242
    path = str(dg.RUN / "wall.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)

    def serve():                              # a stand-in wall: answers each line in order
        c, _ = srv.accept()
        f = c.makefile("rb")
        for line in f:
            req = json.loads(line)
            if "bench" in req:
                ans = {"bench": {"eDP-1": {"label": "eDP-1", "frames": 300, "passes_ms": {"show": 0.5}, "gpu_ms": 0.6,
                                           "draw_cpu_ms": 0.3}}, "status": {"backend": "gst-va"}}
            else:
                ans = {"ok": True, "scene": "rain"}
            c.sendall(json.dumps(ans).encode() + b"\n")
        c.close()
    threading.Thread(target=serve, daemon=True).start()
    dg.wall_proc_tree = lambda pid: []
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert dg.main(["wall", "bench", "rain", "--secs", "2", "--json"]) == 0
    rows = json.loads(out.getvalue())
    assert len(rows) == 1 and rows[0]["item"] == "Rain · Spectrum" and rows[0]["gpu_ms"] == 0.6, rows
    assert rows[0]["backend"] == "gst-va" and rows[0]["passes"] == {"show": 0.5}, rows
    srv.close()
    del root


def test_menu_rows() -> None:
    sandbox()
    dg = digitalis()
    dg.load_palette = lambda: {"mode": {m: {"label": m.upper(), "glyph": "◢", "primary_text": "#fff"}
                                        for m in (*dg.BUILTIN_MODES,)}}
    rows = [r for r in dg.menu_control()["rows"] if r.get("under") == "Wallpaper"]
    labels_ = [r["label"] for r in rows]
    assert labels_[:len(NAMES)] == list(NAMES.values()), labels_
    assert labels_[-1] == "All wallpapers…"
    eq = next(r for r in rows if r["label"] == "Rain · Equaliser")
    assert "equaliser" in eq["text"] and "eq" in eq["text"].split()
    model = next(r for r in rows if r["label"].startswith("Model · "))        # a built-in: found by either word
    assert "model" in model["text"].split() and "mesh" in model["text"].split(), model


def test_cli_words() -> None:
    """The CLI takes the words that people say and the ones that it had first.

    They are video or feed, model or mesh, playlist or reel, effect, fx or look, and camera or rig.
    `effect a+b` splits into the effect and its layers.
    """
    sandbox()
    dg = digitalis()
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        assert dg.main(["wall", "model", "knot", "effect", "ink", "camera", "still"]) == 0
        assert dg.main(["wall", "mesh", "knot", "look", "holo", "rig", "orbit", "camera.speed=2"]) == 0
    st = dg.load_state()
    assert st["wall"] == "mesh" and st["wall_mesh"]["look"] == "holo" and st["wall_mesh"]["rig"] == "orbit", st["wall_mesh"]
    assert st["wall_mesh"]["params"]["rig"]["speed"] == 2.0, st["wall_mesh"]
    assert out.getvalue().splitlines() == ["Model · Knot · Ink", "Model · Knot · Holo"], out.getvalue()
    with contextlib.redirect_stdout(io.StringIO()):
        assert dg.main(["wall", "fx", "ink"]) == 0
        assert dg.load_state()["wall_mesh"]["look"] == "ink"
        assert dg.main(["wall", "list", "effects"]) == 0 and dg.main(["wall", "list", "playlists", "--json"]) == 0
        assert dg.main(["wall", "playlist", "new", "night", "rain", "model:knot:ink"]) == 0
        assert dg.main(["wall", "playlist", "night"]) == 0
    assert dg.load_state()["wall"] == "reel"
    import library
    if library.layers("scene"):                             # layers over the scenes: state.json's wall_layers
        with contextlib.redirect_stdout(io.StringIO()) as said:
            assert dg.main(["wall", "lidar", "layers", "hud+rings", "rings.react=1"]) == 0
        st = dg.load_state()
        assert st["wall"] == "lidar" and st["wall_layers"]["layers"] == ["rings", "hud"], st.get("wall_layers")
        assert st["wall_layers"]["params"]["rings"]["react"] == 1.0
        assert said.getvalue().strip() == "LiDAR · City + Pulse rings + HUD frame", said.getvalue()
        assert labels.state_item(st)["layers"] == ["rings", "hud"]
        with contextlib.redirect_stdout(io.StringIO()):
            assert dg.main(["wall", "layers", "scanlines"]) == 0
            assert dg.load_state()["wall_layers"]["layers"] == ["scanlines"]
            assert dg.main(["wall", "layers", "none"]) == 0
        assert dg.load_state()["wall_layers"]["layers"] == [] and labels.wall_name(dg.load_state()) == "LiDAR · City"
        with contextlib.redirect_stderr(io.StringIO()):
            try:
                rc = dg.main(["wall", "rain", "layers", "rain"])    # the code rain doesn't go over the rain
            except SystemExit as e:
                rc = e.code
        assert rc == 1 and dg.load_state()["wall"] == "lidar", rc
    if library.layers("mesh"):                              # where the wallpaper has layers
        first = next(iter(library.layers("mesh")))
        with contextlib.redirect_stdout(io.StringIO()):
            assert dg.main(["wall", "model", "knot", "effect", f"ink+{first}"]) == 0
        got = dg.load_state()["wall_mesh"]
        assert got["look"] == "ink" and got.get("layers") in ([first], []), got
        with contextlib.redirect_stdout(io.StringIO()):
            assert dg.main(["wall", "layers", "none"]) == 0
        assert dg.load_state()["wall_mesh"].get("layers") == []


def test_a_setting_that_cannot_be_read() -> None:
    """It's refused with what it takes, and the one that was set before stays. A playlist takes that one along."""
    sandbox()
    dg = digitalis()

    def said(*args) -> tuple[int, str]:
        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            return dg.main(["wall", *args]), err.getvalue().splitlines()[0] if err.getvalue() else ""
    assert said("rain", "layers", "rings+hud", "rings.react=0.9") == (0, "")
    got = said("model", "knot", "effect", "ink+rings", "camera", "orbit", "camera.speed=2", "rings.react=0.8")
    assert got == (0, ""), got
    for value in ("80%", "0,8", "abc", "nan", "", "on", "7", "-1"):
        for args in (("layers", "rings"), ("rain", "layers", "rings")):
            rc, err = said(*args, f"rings.react={value}")
            assert rc == 1 and err == f"digitalis: Pulse rings: react takes 0 to 1, not {value!r}.", (args, err)
    for word, why in (("camera.speed=fast", "The camera: speed takes 0.2 to 3, not 'fast'."), ("camera.between=jump", "between takes cut or glide"),
                      ("camera.sped=2", "The camera has no setting called 'sped'. Did you mean speed?")):
        rc, err = said("effect", "ink", word)
        assert rc == 1 and why in err, err
    assert said("effect", "cycle", "react=1")[0] == 1
    st = dg.load_state()
    assert st["wall_mesh"]["params"]["rings"]["react"] == 0.8 and st["wall_layers"]["params"]["rings"]["react"] == 0.9, st
    import library
    assert said("playlist", "new", "Mine", "lidar", "model:knot:ink+rings:orbit", "model:knot:holo", "field") == (0, "")
    scene, model, bare, field = library.reels()["mine"]["items"]
    assert scene["layers"] == ["rings", "hud"] and scene["params"]["rings"]["react"] == 0.9, scene
    assert field["params"]["rings"]["react"] == 0.9
    assert model["params"]["rings"]["react"] == 0.8 and model["params"]["rig"]["speed"] == 2.0, model
    assert "rings" not in bare["params"] and "rig" not in bare["params"], bare


def test_what_the_commands_refuse() -> None:
    """A refusal is a sentence, not a traceback.

    An empty library and one that can't be read give two different messages.
    """
    sandbox()
    dg = digitalis()

    def said(*args) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = dg.main(["wall", *args])
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()
    assert said("model", "knot", "effect", "ink")[0] == 0
    rc, _out, err = said("effect", "+")
    assert rc == 2 and "wall list effects" in err, (rc, err)
    for args, words in ((("a.mp4", "--name"), "--name needs"), (("a.mp4", "--name", "--json"), "--name needs"),
                        (("a.mp4", "--fast"), "no option --fast")):
        rc, _out, err = said("add", *args)
        assert rc == 2 and words in err, (args, rc, err)
    assert said("status", "--jsno")[0] == 2
    for args, words in ((("effect", "inkk"), "Did you mean ink?"), (("model", "tepot"), "Did you mean teapot?"),
                        (("video",), "haven't added a video yet"),
                        (("model", "/no/such.glb"), "There's no file at /no/such.glb."),
                        (("playlist", "next"), "No playlist is playing"), (("rain", "layers", "ringz"), "no layer called 'ringz'"),
                        (("layers", "ringz"), "no layer called 'ringz'"), (("effect", "ink+ringz"), "no layer called 'ringz'"),
                        (("layers", "boxes"), "Ink can't take boxes as well."),
                        (("playlist", "new", "P", "rain@5x3"), "Can't read '@5x3' as a duration."),
                        (("playlist", "new", "P", "rian"), "Did you mean rain?")):
        rc, _out, err = said(*args)
        assert rc == 1 and words in err.splitlines()[0], (args, rc, err)
    assert "model, scene" in said("list", "layers")[1] and "+scene" not in said("list", "layers")[1]
    assert "No videos yet" in said("list", "videos")[1]
    import library
    library.INDEX.parent.mkdir(parents=True, exist_ok=True)
    library.INDEX.write_text("{ not json")
    rc, out, err = said("list", "videos")
    assert "Couldn't be read" in out and "No videos" not in out and "library.json is damaged" in err, (out, err)


def test_import_facts() -> None:
    sys.path.insert(0, str(REPO / "lib"))
    from digitalis import wall_core as core
    clip = {"state": "ready", "probe": {"dur": 10, "w": 1920, "h": 1080, "fps": 60, "codec": "h264"}}
    assert core.wall_entry_meta(clip, "clips") == "0:10 · 1920 × 1080 · 60 fps · H.264 · original"
    assert core.wall_entry_meta({"state": "ready", "mesh": {"tris": 1}}, "models") == "1 triangle"

    class Tty(io.StringIO):
        def isatty(self) -> bool:
            return True
    err, was = Tty(), os.environ.get("COLUMNS")
    os.environ["COLUMNS"] = "60"                        # a line that wrapped was left behind at every step
    try:
        with contextlib.redirect_stderr(err):
            core.wall_progress("a-very-long-name-" * 6)("proxy", 0.34)
    finally:
        core._progress_line["shown"] = False
        os.environ.pop("COLUMNS") if was is None else os.environ.update(COLUMNS=was)
    line = err.getvalue().removeprefix("\r\033[K")
    assert len(line) == 59 and line.startswith("  Converting the video 34% · a-very") and line.endswith("…"), line


def test_effect_names_anywhere() -> None:
    """The names in the effects' files can also be read by a program that runs from widgets/wall.

    There (the wallpaper, its manager) `wall` is wall.py, and naming an effect must not run that a
    second time.
    """
    for first in ("widgets", "widgets/wall"):
        code = ("import sys\nsys.path[:0] = sys.argv[1:]\nfrom common import labels as l\n"
                "print(l.look_name('xray'), l.look_name('hud', layer=True), l.look_name('rain', layer=True), "
                "l.look_name('no-such'), 'wall' in sys.modules, sep='|')")
        r = subprocess.run([sys.executable, "-c", code, str(REPO / first), str(REPO / "widgets")],
                           capture_output=True, text=True, timeout=30)
        assert r.stdout.strip() == "X-ray|HUD frame|Code rain|No Such|False", (first, r.stdout, r.stderr)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("names: ok")
