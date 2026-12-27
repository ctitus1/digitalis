"""lookmeta.py: every built-in look's header parses, and its parameters' defaults are in range.

clean() clamps and fills, and an error in a header names the line at fault. Pure Python. Run with
pytest or as `python3 tests/wall/test_lookmeta.py`.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets" / "wall"))
import lookmeta  # noqa: E402

GOOD = """//! look demo
//! name "Demo"
//! about "a test"
//! sources feed mesh
//! needs image
//! scale 0.5
//! history 8 0.5
//! motion always
//! cost medium
//! param density float 0.2 1.0 0.6 "Density"
//! param steps int 4 12 8 "Steps"
//! param ink enum accent,fg accent "Ink"
//! param edges bool on "Edges"
float shared_helper(float x) { return x; }
//! pass cells cells
void main() { outColor = vec4(1.0); }
//! pass dots screen points 1000 blend=add
//! vertex
void main() { gl_Position = vec4(0.0); gl_PointSize = 2.0; }
//! fragment
void main() { outColor = vec4(shared_helper(1.0)); }
//! pass show screen
void main() { outColor = vec4(finish(vec3(0.5)), 1.0); }
"""


def test_builtin_looks_parse() -> None:
    found = lookmeta.looks(user_dir=Path("/nonexistent"))
    assert found, "no looks found"
    for lid, m in found.items():
        assert not m.error, f"{lid}: {m.error}"
        assert m.id == lid
        assert m.passes and any(p.target == "screen" for p in m.passes), lid
        for p in m.params:
            if p.kind in ("float", "int"):
                assert p.lo <= p.default <= p.hi, (lid, p.name)
            elif p.kind == "enum":
                assert p.default in p.choices, (lid, p.name)
        assert lookmeta.clean(m, {}) == {p.name: p.default for p in m.params}, lid


def test_image_looks_cover_feeds() -> None:
    feed = lookmeta.looks("feed", user_dir=Path("/nonexistent"))
    for want in ("grade",):
        assert want in feed, want
        assert feed[want].needs == "image"


def test_parse_everything() -> None:
    m = lookmeta.parse(GOOD, "demo.glsl")
    assert (m.id, m.name, m.sources, m.scale, m.history, m.history_scale, m.motion, m.cost) == \
        ("demo", "Demo", ("feed", "mesh"), 0.5, 8, 0.5, "always", "medium")
    assert [p.name for p in m.params] == ["density", "steps", "ink", "edges"]
    assert m.param("ink").choices == ("accent", "fg")
    assert m.param("edges").default is True
    assert [p.name for p in m.passes] == ["cells", "dots", "show"]
    dots = m.passes[1]
    assert (dots.draw, dots.count, dots.blend, dots.target) == ("points", 1000, "add", "screen")
    assert "gl_PointSize" in dots.vertex and "shared_helper" in dots.fragment
    assert "shared_helper(float x)" in m.shared


def test_geometry_and_still() -> None:
    m = lookmeta.parse(GOOD.replace("//! pass cells cells", "//! pass cells cells still").replace(
        "//! fragment", "//! geometry\nvoid main() { EmitVertex(); }\n//! fragment"), "demo.glsl")
    cells, dots = m.passes[:2]
    assert cells.still and not cells.new and not dots.still
    assert "EmitVertex" in dots.geometry and "EmitVertex" not in dots.vertex + dots.fragment and not cells.geometry


def test_clean_and_uniforms() -> None:
    m = lookmeta.parse(GOOD, "demo.glsl")
    c = lookmeta.clean(m, {"density": 9, "steps": "5.6", "ink": 1, "edges": "off", "nope": 1})
    assert c == {"density": 1.0, "steps": 6, "ink": "fg", "edges": False}
    c = lookmeta.clean(m, {"density": float("nan"), "ink": "purple"})
    assert c["density"] == 0.6 and c["ink"] == "accent"
    for odd in (float("nan"), float("inf"), float("-inf"), 10 ** 400):      # what Python's JSON reads
        c = lookmeta.clean(m, {"density": odd, "steps": odd, "ink": odd})
        assert 0 <= c["density"] <= 1 and c["ink"] == "accent", (odd, c)
    u = lookmeta.uniforms(m, {"ink": "fg", "edges": True})
    assert u == {"uP_density": 0.6, "uP_steps": 8.0, "uP_ink": 1.0, "uP_edges": 1.0}
    assert lookmeta.react(m, {}) == 0.0


def test_units() -> None:
    m = lookmeta.parse(GOOD.replace('"Density"', '"Turn" °').replace('"Steps"', '"Between shots (s)"'), "demo.glsl")
    assert (m.param("density").label, m.param("density").unit) == ("Turn", "°")
    assert (m.param("steps").label, m.param("steps").unit) == ("Between shots", " s")


def test_errors_name_the_line() -> None:
    bad = {
        "//! param x float 0 1 2\n//! pass s screen\nvoid main(){}": "line 1",
        "//! pass s nowhere\nvoid main(){}": "target",
        "//! pass s screen\n//! geometry\nvoid main(){}\n//! fragment\nvoid main(){}": "geometry",
        "//! pass a widex0\nvoid main(){}\n//! pass s screen\nvoid main(){}": "target",    # was the whole screen
        "//! pass a 0x4\nvoid main(){}\n//! pass s screen\nvoid main(){}": "target",
        "//! pass a work\nvoid main(){}": "no pass draws to the screen",
        "//! scale 3\n//! pass s screen\nvoid main(){}": "scale",
        "//! param ink enum a red\n//! pass s screen\nvoid main(){}": "enum",
        "//! pass s screen points\nvoid main(){}": "points needs a count",
    }
    for text, want in bad.items():
        try:
            lookmeta.parse(text, "bad.glsl")
        except lookmeta.LookError as e:
            assert want in str(e), (want, str(e))
        else:
            raise AssertionError(f"accepted: {text!r}")


def test_mesh_variants() -> None:
    """looks/mesh/X.glsl beside looks/image/X.glsl is X's mesh variant: picked for a mesh only."""
    real = lookmeta.BUILTIN
    with tempfile.TemporaryDirectory() as d:
        for sub in ("image", "mesh"):
            Path(d, sub).mkdir()
        Path(d, "image", "dither.glsl").write_text(GOOD.replace("//! look demo", "//! look dither"))
        Path(d, "mesh", "dither.glsl").write_text(GOOD.replace("//! look demo", "//! look dither")
                                                  .replace("sources feed mesh", "sources mesh")
                                                  .replace('name "Demo"', 'name "Mesh demo"'))
        Path(d, "mesh", "holo.glsl").write_text(GOOD.replace("//! look demo", "//! look holo")
                                                .replace("sources feed mesh", "sources mesh"))
        lookmeta.BUILTIN = Path(d)
        try:
            none = Path(d, "none")
            assert lookmeta.looks("mesh", user_dir=none)["dither"].path.parent.name == "mesh"
            assert lookmeta.looks("feed", user_dir=none)["dither"].path.parent.name == "image"
            assert lookmeta.looks(None, user_dir=none)["dither"].path.parent.name == "image"
            assert "holo" not in lookmeta.looks("feed", user_dir=none)
            assert "holo" in lookmeta.looks(None, user_dir=none)
            Path(d, "user").mkdir()
            Path(d, "user", "dither.glsl").write_text(GOOD.replace("//! look demo", "//! look dither"))
            for src in ("mesh", "feed", None):
                assert lookmeta.looks(src, user_dir=Path(d, "user"))["dither"].user, src
        finally:
            lookmeta.BUILTIN = real


LAYER = """//! look veil
//! name "Veil"
//! role layer
//! sources feed mesh
//! slot 20
//! over image holo
//! except thermal
//! param react float 0.0 1.0 0.5 "Music"
float helper(float x) { return x; }
//! pass cells cells
void main() { outColor = vec4(helper(1.0)); }
//! layer
vec4 layer(vec2 frag) { return vec4(vec3(uP_react * uMix), 1.0); }
"""


def test_layers() -> None:
    """A `//! role layer` look: its header, what it can lie over, and an item's stack made clean."""
    m = lookmeta.parse(LAYER, "veil.glsl")
    assert (m.role, m.slot, m.over, m.excepted, m.group, m.needs) == ("layer", 20, ("image", "holo"), ("thermal",), "layers", "none")
    assert "vec4 layer(vec2 frag)" in m.layer and [p.name for p in m.passes] == ["cells"]
    for text, want in ((LAYER.replace("//! layer\n", ""), "//! layer section"),
                       (LAYER.replace("pass cells cells", "pass cells screen"), "can't draw to the screen"),
                       (GOOD + "//! layer\nvec4 layer(vec2 f) { return vec4(0.0); }\n", "isn't `//! role layer`"),
                       (GOOD.replace("//! pass show screen", "//! pass more =nowhere"), "no earlier pass")):
        try:
            lookmeta.parse(text, "bad.glsl")
        except lookmeta.LookError as e:
            assert want in str(e), (want, str(e))
        else:
            raise AssertionError(f"accepted: {text[-120:]!r}")
    # a pass may draw on over an earlier one's target, swap, and keep mipmaps
    g = lookmeta.parse(GOOD.replace("//! pass show screen", "//! pass more =cells blend=add\nvoid main() {}\n"
                                    "//! pass sim 64x40 float swap mip\nvoid main() {}\n//! pass show screen"), "g.glsl")
    assert g.passes[2].onto() == "cells" and g.passes[3].swap and g.passes[3].mip and g.passes[3].size() == (64, 40)
    real = lookmeta.BUILTIN
    with tempfile.TemporaryDirectory() as d:
        for sub in ("image", "mesh", "layer"):
            Path(d, sub).mkdir()
        Path(d, "image", "grade.glsl").write_text(GOOD.replace("//! look demo", "//! look grade"))
        Path(d, "image", "thermal.glsl").write_text(GOOD.replace("//! look demo", "//! look thermal"))
        Path(d, "mesh", "holo.glsl").write_text(GOOD.replace("//! look demo", "//! look holo").replace(
            "sources feed mesh", "sources mesh").replace("needs image", "needs geometry"))
        Path(d, "mesh", "xray.glsl").write_text(GOOD.replace("//! look demo", "//! look xray").replace(
            "sources feed mesh", "sources mesh").replace("needs image", "needs geometry"))
        Path(d, "layer", "veil.glsl").write_text(LAYER)
        Path(d, "layer", "top.glsl").write_text(LAYER.replace("look veil", "look top").replace("slot 20", "slot 90")
                                                .replace("//! over image holo\n", "").replace("//! except thermal\n", ""))
        Path(d, "layer", "eye.glsl").write_text(LAYER.replace("look veil", "look eye").replace("slot 20", "slot 5")
                                                .replace("//! over image holo", "//! over any\n//! needs image")
                                                .replace("sources feed mesh", "sources feed mesh"))
        lookmeta.BUILTIN = Path(d)
        none = Path(d, "none")
        try:
            assert list(lookmeta.layers(user_dir=none)) == ["eye", "veil", "top"]            # by slot
            assert "veil" not in lookmeta.looks(user_dir=none)                                # a layer is no look
            looks = lookmeta.looks(user_dir=none)
            veil, eye = lookmeta.layers(user_dir=none)["veil"], lookmeta.layers(user_dir=none)["eye"]
            assert lookmeta.stackable(veil, looks["grade"], "feed")                           # an image look
            assert not lookmeta.stackable(veil, looks["thermal"], "feed")                     # excepted
            assert lookmeta.stackable(veil, looks["holo"], "mesh")                            # by id
            assert not lookmeta.stackable(veil, looks["xray"], "mesh")                        # neither
            assert not lookmeta.stackable(eye, looks["holo"], "mesh")                         # no picture to read
            ids, params = lookmeta.clean_stack("feed", "grade", "top+veil+nope+veil", {"veil": {"react": 7}}, none)
            assert ids == ["veil", "top"] and params == {"veil": {"react": 1.0}, "top": {"react": 0.5}}, (ids, params)
            assert lookmeta.clean_stack("feed", "thermal", ["veil", "top"], None, none)[0] == ["top"]
            assert lookmeta.clean_stack("feed", None, ["veil", "top", "eye"], None, none)[0] == ["eye", "veil", "top"]
            assert lookmeta.clean_stack("feed", "grade", "off", None, none) == ([], {})
            # over a procedural scene: only layers that list `scene`, and not where they are
            # excepted
            Path(d, "layer", "sky.glsl").write_text(LAYER.replace("look veil", "look sky").replace(
                "sources feed mesh", "sources feed mesh scene").replace("//! over image holo", "//! over any")
                .replace("//! except thermal", "//! except rain"))
            assert list(lookmeta.layers("scene", none)) == ["sky"]
            assert lookmeta.clean_stack("scene", "lidar", ["sky", "veil"], None, none)[0] == ["sky"]
            assert lookmeta.clean_stack("scene", "rain", ["sky"], None, none)[0] == []
            assert "sky" not in lookmeta.looks("feed", user_dir=none)
        finally:
            lookmeta.BUILTIN = real


def test_descriptions() -> None:
    """Each built-in effect and layer has a description.

    It fits a line or two of the settings pane. It says what is seen, and the docs are filled from
    it.
    """
    files = [p for d in ("image", "mesh", "layer") for p in sorted((lookmeta.BUILTIN / d).glob("*.glsl"))]
    assert len(files) > 50
    for p in files:
        about = lookmeta.load(p).about
        assert about.endswith(".") and len(about) <= 100 and "kick" not in about.lower(), (p.stem, about)


def test_user_look_replaces_and_breaks_safely() -> None:
    with tempfile.TemporaryDirectory() as d:
        Path(d, "grade.glsl").write_text(GOOD.replace("//! look demo", "//! look grade"))
        Path(d, "broken.glsl").write_text("//! pass s nowhere\n")
        found = lookmeta.looks(user_dir=Path(d))
        assert found["grade"].user and found["grade"].name == "Demo"
        assert found["broken"].error and found["broken"].user


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
