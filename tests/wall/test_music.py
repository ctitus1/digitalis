# long, covers: widgets/wall/looks/ widgets/wall/shaders.py
"""A look's MUSIC setting (its `react` param) governs all that the music moves in it.

At 0 nothing moves with the music, in between it moves in proportion, and at 1 fully. For this, a
look reads the music only through the helpers of common.glsl, which take its react: music(),
musicLevel(), musicKick(), musicKickAt(), musicRing(), musicHeard(), musicClock() and musicKickId().

Two checks run on every look, mesh (looks/mesh), image (looks/image) and layer (looks/layer):

  - The text has no audio uniform and no raw reading of the music outside those helpers. Every helper
    gets uP_react, which a layer's names turn into its own uL_<id>_react.
  - With a Wayland display, the pictures: at MUSIC 0 a look drawn to music (kicks, a sweeping
    spectrum) is the look drawn in silence, and at MUSIC 1 the music shows. Image looks are drawn on
    the test card, layers over GRADE on it.

Run as `python3 tests/wall/test_music.py`.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WALL = ROOT / "widgets" / "wall"
MESH = WALL / "looks" / "mesh"
IMAGE = WALL / "looks" / "image"
LAYER = WALL / "looks" / "layer"
# The perception overlay follows a CPU tracker that reads the picture back two frames late. Its
# boxes depend on the GPU's timing and not on the music, so their pictures can't be compared.
TRACKED = {"detect", "boxes"}
sys.path.insert(0, str(WALL))
sys.path.insert(0, str(ROOT / "widgets"))

RAW = re.compile(r"\b(uBands|uBass|uHigh|uMusic|uKickAge|uKickAmp|uLv|uPulse|uEq|uHist|uHistHead|uFlow|uRF)\b"
                 r"|\b(kick|kickRing|band|level|pulse|heard)\s*\(")
HELPER = re.compile(r"\b(music|musicLevel|musicKick|musicKickAt|musicRing|musicHeard|musicClock)\s*\(")


def code(path: Path) -> str:
    """The file without its comments and its header."""
    return "\n".join(line.split("//", 1)[0] for line in path.read_text().splitlines())


def calls(text: str, at: int) -> str:
    """The arguments of the call whose '(' is at `at`."""
    depth = 0
    for i in range(at, len(text)):
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        if depth == 0:
            return text[at + 1:i]
    return text[at + 1:]


def lint(files) -> list[str]:
    bad = []
    for f in files:
        text = code(f)
        for m in RAW.finditer(text):
            bad.append(f"{f.name}:{text[:m.start()].count(chr(10)) + 1}: reads {m.group(0).strip('( ')} itself")
        for m in HELPER.finditer(text):
            args = calls(text, m.end() - 1)
            if "uP_react" not in args:
                bad.append(f"{f.name}:{text[:m.start()].count(chr(10)) + 1}: {m.group(1)}() without uP_react")
        if HELPER.search(text) and "//! param react" not in f.read_text():
            bad.append(f"{f.name}: moves with the music but has no `react` (Music) param")
    return bad


def test_mesh_looks_read_the_music_through_react() -> None:
    bad = lint(sorted(MESH.glob("*.glsl")))
    assert not bad, "\n".join(bad)


def test_image_looks_and_layers_read_the_music_through_react() -> None:
    bad = lint(sorted(IMAGE.glob("*.glsl")) + sorted(LAYER.glob("*.glsl")))
    assert not bad, "\n".join(bad)


def test_the_picture_is_read_by_level_in_loops() -> None:
    """A look must not leave the level of src() to the GPU inside a loop.

    The picture has mipmaps, and the GPU works the level out from a pixel's neighbours. That is
    undefined in a loop that some of them have left, and a few pixels then differ every time.
    """
    bad = []
    for path in sorted(IMAGE.glob("*.glsl")) + sorted(LAYER.glob("*.glsl")) + sorted((WALL / "looks" / "mesh").glob("*.glsl")):
        code = re.sub(r"//[^\n]*", "", path.read_text())
        for m in re.finditer(r"\bfor\s*\([^;{]*;[^;{]*;[^;{]*\)\s*\{", code):
            depth, i = 1, m.end()
            while depth and i < len(code):
                depth += {"{": 1, "}": -1}.get(code[i], 0)
                i += 1
            if re.search(r"\bsrc\s*\(", code[m.end():i]):
                bad.append(f"{path.name}: src() in a loop: srcLod()")
    assert not bad, "\n".join(bad)


def test_a_speed_goes_on_from_where_it_is() -> None:
    """A step of a speed's slider doesn't move the picture, and one that stays is the plain product.

    uTime times the setting would jump by a minute after an hour on the clock. No look has that.
    """
    import types

    import media
    look, rows = types.SimpleNamespace(id="x"), lambda t: [7.65 * t * (1 + b / 10) for b in range(20)]
    at = lambda runs, t, speed, react: runs.at(look, {"uP_speed": speed, "uP_react": react}, t, rows(t), ["uR_speed", "uRB_speed"])
    runs = media.Runs()
    was = at(runs, 3600.0, 0.5, 0.5)
    assert was["uR_speed"] == 1800.0 and abs(was["uRB_speed"][10] - 0.5 * 3600 * 1.5) < 0.1, was
    for speed, react in ((0.6, 0.5), (0.6, 1.0), (0.0, 0.0), (1.0, 0.0)):
        now = at(runs, 3600.0, speed, react)
        assert abs(now["uR_speed"] - 1800.0) < 1e-6 and all(abs(a - b) < 0.01 for a, b in zip(now["uRB_speed"], was["uRB_speed"])), (speed, react)
    assert at(runs, 3601.0, 1.0, 0.0)["uR_speed"] == 1801.0
    assert at(runs, 2.0, 1.0, 0.0)["uR_speed"] == 2.0                        # the clock started again
    bad = [f"{f.parent.name}/{f.name}: {m[0]}" for d in (IMAGE, MESH, LAYER) for f in sorted(d.glob("*.glsl"))
           for m in re.finditer(r"(?:uTime|musicClock\([^;]*?\))\s*\*\s*(?:uP_|\([^()]*uP_)\w*", code(f))]
    assert not bad, "\n".join(bad)


def pictures(cases: dict) -> None:
    """Draw each case in silence and to music.

    At MUSIC 0 the music must not show, and at MUSIC 1 it must. A case is a name and its item at a
    MUSIC level.
    """
    try:
        import numpy as np
        from PIL import Image
    except ImportError:
        print("skipped: the pictures: no numpy/PIL")
        return
    if not os.environ.get("WAYLAND_DISPLAY"):
        print("skipped: the pictures: no Wayland display")
        return
    import video
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "test-tmp"
    cache.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="music-", dir=cache))         # not /tmp: a tmpfs with a quota
    jobs = []
    for name, item in cases.items():
        # Silence twice: if the same frame doesn't come out the same, a leak can't be told from
        # noise.
        for react, audio in ((0.0, None), (0.0, "again"), (0.0, "kicks"), (0.0, "levels"), (1.0, "kicks")):
            jobs.append({"item": item(react), "out": str(out / f"{name}-{react}-{audio}.png"), "size": "320x200",
                         "frames": 3, "fps": 10, "time": 3.0, "fake_audio": None if audio == "again" else audio})
    (out / "jobs.json").write_text(json.dumps(jobs))
    # The default colours, not those of the mode that is on: how much a look changes goes by them.
    env = {**os.environ, "XDG_CONFIG_HOME": str(out), **{k: v for k, v in video.igpu_env().items() if k.startswith(("__EGL", "VK_", "LIBVA"))}}
    r = subprocess.run([sys.executable, str(WALL / "wall.py"), "--render-batch", str(out / "jobs.json")],
                       capture_output=True, text=True, timeout=900, env=env)
    res = [json.loads(ln) for ln in r.stdout.splitlines() if ln.startswith("{")]
    errs = [x for x in res if x.get("error")]
    assert not errs and len(res) == len(jobs), (errs[:3], r.stderr[-800:])

    def img(name, react, audio):
        return np.asarray(Image.open(out / f"{name}-{react}-{audio}.png").convert("L"), float)

    leaks, deaf = [], []
    for name in cases:
        quiet = img(name, 0.0, None)
        again = np.abs(img(name, 0.0, "again") - quiet)
        # The GPU rounds up to 10 pixels of WAX by up to 5 of 255 differently each time. A sparkle is
        # brighter than that.
        assert (again > 6).sum() <= 8 and again.max() <= 24, (
            f"{name}: the same frame twice, {(again > 6).sum()} pixels different, by up to {again.max():.0f}")
        for audio in ("kicks", "levels"):
            d = np.abs(img(name, 0.0, audio) - quiet)
            if (d > 6).mean() > 0.0005:                 # a few pixels' rounding is not the music
                leaks.append(f"{name} ({audio}): {(d > 6).mean() * 100:.2f}% of the picture moves at MUSIC 0")
        if np.abs(img(name, 1.0, "kicks") - quiet).mean() < 0.03:             # RINGS, a few thin lines, has 0.05
            deaf.append(name)
    assert not leaks, "\n".join(leaks)
    assert not deaf, f"MUSIC 1 shows nothing of the music in: {', '.join(deaf)}"
    for f in out.iterdir():
        f.unlink()
    out.rmdir()


def render_check() -> None:
    """At MUSIC 0, the camera's too, each mesh look drawn to music is the look drawn in silence.

    At MUSIC 1 it isn't.
    """
    import lookmeta
    looks = sorted(k for k, m in lookmeta.looks("mesh").items() if not m.error and m.path.parent == MESH)
    pictures({lid: (lambda react, lid=lid: {"kind": "mesh", "model": "knot", "look": lid, "rig": "orbit",
                                            "floor": "grid", "params": {lid: {"react": react}, "rig": {"react": 0.0}}})
              for lid in looks})


def render_check_feeds() -> None:
    """The same for every image look on the test card, and every layer on it.

    The layers lie over GRADE at MUSIC 0.
    """
    import lookmeta
    looks = sorted(k for k, m in lookmeta.looks("feed").items()
                   if not m.error and m.path.parent == IMAGE and k not in TRACKED)
    layers = sorted(k for k, m in lookmeta.layers("feed").items()
                    if not m.error and m.path.parent == LAYER and k not in TRACKED)
    card = {"kind": "feed", "clip": "test-pattern", "fit": "fill"}
    cases = {lid: (lambda react, lid=lid: {**card, "look": lid, "params": {lid: {"react": react}}}) for lid in looks}
    cases.update({f"layer-{lid}": (lambda react, lid=lid: {**card, "look": "grade", "layers": [lid],
                                                          "params": {"grade": {"react": 0.0}, lid: {"react": react}}})
                  for lid in layers})
    pictures(cases)


if __name__ == "__main__":
    fails = 0
    for name, fn in (("lint (mesh)", test_mesh_looks_read_the_music_through_react),
                     ("lint (image, layer)", test_image_looks_and_layers_read_the_music_through_react),
                     ("lint (levels)", test_the_picture_is_read_by_level_in_loops),
                     ("speeds", test_a_speed_goes_on_from_where_it_is),
                     ("pictures (mesh)", render_check), ("pictures (image, layer)", render_check_feeds)):
        try:
            fn()
            print("ok  ", name)
        except AssertionError as e:
            fails += 1
            print("FAIL", name, str(e)[:4000])
    sys.exit(1 if fails else 0)
