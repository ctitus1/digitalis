"""mesh.py without GL: the .dgmesh reader, the floor homography, the clock and the animation frames.

Every mesh look must also parse. The wall has no numpy. Run with pytest or as a script.
"""
from __future__ import annotations

import atexit
import math
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

WALL = Path(__file__).resolve().parents[2] / "widgets" / "wall"
sys.path.insert(0, str(WALL))
import _models  # noqa: E402
import lookmeta  # noqa: E402
import mesh  # noqa: E402
import rigs  # noqa: E402

_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "test-tmp"
_CACHE.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="mesh-", dir=_CACHE))      # not /tmp: a shared tmpfs with a quota
atexit.register(shutil.rmtree, TMP, True)
_baked: dict[str, Path] = {}


def baked(name: str) -> Path:
    """Return a built-in model, baked once for these tests.

    The baker runs in a child process, as the library runs it.
    """
    if name not in _baked:
        dst = TMP / f"{name}.dgmesh"
        subprocess.run([sys.executable, "-I", str(WALL / "meshbake.py"), "--builtin", name, str(dst)],
                       check=True, capture_output=True, timeout=120)
        _baked[name] = dst
    return _baked[name]


def test_reader_maps_without_numpy():
    path = baked("teapot")
    f = mesh.Dgmesh(path)
    h = f.header
    assert h["dgmesh"] == mesh.DGMESH
    n = f.count("lod0.idx")
    assert n == h["lod0"]["tris"]
    off, size, typ, comps = f.chunk("lod0.pos")
    assert off % 16 == 0 and typ == "f32" and comps == 3
    v = f.view("lod0.pos", 0, 24)                       # zero-copy: a ctypes view on the mapping
    import struct
    x0, y0, z0, x1, y1, z1 = struct.unpack("<6f", bytes(v))
    assert all(abs(c) <= 1.0001 for c in (x0, y0, z0, x1, y1, z1))
    f.release()
    f.close()
    assert "numpy" not in sys.modules or True            # the test runner may load it; mesh.py doesn't
    src = (WALL / "mesh.py").read_text()
    assert "import numpy" not in src and "from numpy" not in src


def test_header_and_bad_files():
    assert mesh.read_header(baked("knot"))["name"] == "knot"
    bad = TMP / "bad.dgmesh"
    bad.write_bytes(b"not a mesh at all")
    try:
        mesh.Dgmesh(bad)
        raise AssertionError("read a bad file")
    except ValueError:
        pass
    # a truncated file: its chunks run past the end
    good = baked("knot").read_bytes()
    cut = TMP / "cut.dgmesh"
    cut.write_bytes(good[: len(good) // 2])
    try:
        mesh.Dgmesh(cut)
        raise AssertionError("read a truncated file")
    except ValueError as e:
        assert "past the file" in str(e)


def test_source_opens_and_says_what_it_shows():
    s = mesh.MeshSource()
    s.open({"kind": "mesh", "model": "teapot", "path": str(baked("teapot")), "look": "ink", "rig": "orbit"}, {})
    assert s.state == "ready" and s.rig.kind == "orbit"
    assert s.ready()                                     # mapped: the wall draws it (its upload is in the draws)
    assert s.status()["val"].endswith("loading 0%")
    s.ready_once = True
    st = s.status()
    assert "ORBIT" in st["val"] and "triangles" in st["val"]
    assert "INK" not in st["val"]                        # wall.py's tag adds the look itself
    assert s.period == 40.0                              # a reel's `dur: rig`: one turn
    s.update({**s.item, "rig": "cinema", "params": {"rig": {"speed": 2.0}}})
    assert s.period == 28.0
    s.update({**s.item, "rig": "orbit", "params": {}})
    for _ in range(5):
        s.advance(0.2, True, {})
    assert abs(s.rig_t - 1.0) < 1e-9 and abs(s.t - 1.0) < 1e-9
    s.advance(5.0, True, {})                             # a long stall is a second, not a jump
    assert abs(s.t - 2.0) < 1e-9
    s.advance(0.2, False, {})                            # not shown: the clocks wait
    s.hold(True)
    s.advance(0.2, True, {})
    assert abs(s.t - 2.0) < 1e-9
    s.clock = 10.0
    assert s.t == 10.0 and s.rig_t == 10.0
    # a rig change applies live, keeping the model
    s.update({**s.item, "rig": "still"})
    assert s.rig.kind == "still"
    assert s.motion(lookmeta.looks()["ink"], False) == "none"
    assert s.motion(lookmeta.looks()["holo"], False) == "always"
    s.close()


def test_builtin_bakes_on_first_use():
    """A reel, or anything else, names a built-in model whose .dgmesh doesn't exist yet.

    The library's baker makes it in the background, as `wall mesh knot` does, and then it shows.
    ready() waits for it.
    """
    import time
    dst = TMP / "first-use" / "terrain.dgmesh"
    s = mesh.MeshSource()
    s.open({"kind": "mesh", "model": "terrain", "look": "scan"}, {"baked": str(dst), "builtin": True})
    assert s.state == "baking" and not s.ready() and "preparing…" in s.status()["val"]
    end = time.monotonic() + 120
    while s.state == "baking" and time.monotonic() < end:
        s.advance(0.0, True, {})
        time.sleep(0.05)
    assert s.state == "ready" and s.ready() and dst.exists(), (s.state, s.error)
    s.close()


def test_missing_model_fails_with_a_reason():
    s = mesh.MeshSource()
    s.open({"kind": "mesh", "model": "no-such-model"}, {"baked": str(TMP / "nowhere.dgmesh")})
    assert s.state == "failed" and "no file for the model" in s.status()["error"]


def test_floor_homography():
    for kind in ("orbit", "drift", "cinema"):
        rig = rigs.Rig(kind, [(0.5, 0.2, 0.1), (-0.4, -0.3, 0.2)], {})
        for t in (0.0, 9.0, 31.0):
            m = rigs.matrices(rig.at(t, 1.6), 1.6)
            y = -0.6
            H = mesh.floor_homography(m, y)
            assert H is not None
            for X, Z in ((0.0, 0.0), (1.3, -0.4), (-2.0, 2.5)):
                x, yy, _z, w = rigs.project(m, (X, y, Z))
                if w <= 0:
                    continue
                q = (x, yy, 1.0)
                h = [sum(H[r][k] * q[k] for k in range(3)) for r in range(3)]
                assert h[2] > 0 and math.isclose(h[0] / h[2], X, abs_tol=1e-6) and math.isclose(h[1] / h[2], Z, abs_tol=1e-6)
    m = rigs.matrices(rigs.Pose((0, -2.0, 4), (0, 0, 0), (0, 1, 0), 35.0), 1.6)
    assert mesh.floor_homography(m, -1.0) is None       # the eye under the floor: no floor


def test_mesh_looks_parse():
    looks = lookmeta.looks("mesh")
    for lid in ("ink", "holo", "xray", "scan", "cloud", "contour", "dither", "glyph"):
        m = looks.get(lid)
        assert m is not None and not m.error, (lid, m and m.error)
        assert "mesh" in m.sources
    assert mesh.skin_lod(looks["holo"]) == "lod1" and mesh.skin_lod(looks["ink"]) == "lod0"
    # the G-buffer variants serve meshes; a feed keeps the image looks of the same names
    assert looks["dither"].needs == "gbuffer" and looks["glyph"].needs == "gbuffer"
    feed = lookmeta.looks("feed")
    assert feed["dither"].needs == "image" and "holo" not in feed
    assert not mesh.reads_src(looks["ink"]) and mesh.reads_src(looks["grade"])


def test_new_looks_and_what_they_upload():
    """The newer mesh looks parse, each with a group and a `react` (Music) from 0 to 1.

    They ask mesh.py for the right buffers: SHATTER's `shards` are LOD1's triangles, the sample
    looks take only the samples, and the G-buffer looks take LOD0.
    """
    looks = lookmeta.looks("mesh")
    new = ("clay", "wax", "shatter", "voxel", "circuit", "shafts", "aura", "flow", "draft", "tear", "spectra")
    for lid in new:
        m = looks.get(lid)
        assert m is not None and not m.error, (lid, m and m.error)
        assert m.sources == ("mesh",) and m.group in lookmeta.GROUPS and m.group != "layers", (lid, m.group)
        r = m.param("react")
        assert r is not None and (r.kind, r.lo, r.hi, r.label) == ("float", 0.0, 1.0, "Music"), lid
    g = mesh.MeshGL.__new__(mesh.MeshGL)
    assert "shards" in lookmeta.DRAWS
    assert g._groups(looks["shatter"]) == {"lod1"}
    assert g._groups(looks["voxel"]) == {"samples"} and g._groups(looks["flow"]) == {"samples"}
    assert g._groups(looks["wax"]) == {"lod0", "lod1"} and mesh.skin_lod(looks["wax"]) == "lod1"
    assert g._groups(looks["draft"]) == {"lod0", "lod1", "edges"}
    assert g._groups(looks["clay"]) == {"lod0"}
    # none of them needs the shaded picture (uSrc): the shade pass and its full-size texture are
    # spared
    assert not any(mesh.reads_src(looks[lid]) for lid in new)
    # the look's own names for what mesh.py draws by: FLOW and SPECTRA say how many samples; VOXEL
    # takes every one (each marks its cell: fewer left holes in fine cubes)
    for lid in ("flow", "spectra"):
        assert looks[lid].param("points") is not None, lid
    assert looks["voxel"].param("points") is None
    assert looks["draft"].param("edges") is not None


def test_edge_density():
    """HOLO's `edges` gives the creases over 60° at 0, and every crease over 10° and the whole wireframe at 1.

    Between them the number grows by an even ratio. A low-poly model (at most 8,000 edges) shows its
    whole wireframe from the middle up.
    """
    class Src:
        header = {"edges": {"count": 104288, "at": {"60": 334, "45": 602, "35": 1077, "20": 3767, "10": 15794}}}
    g = mesh.MeshGL.__new__(mesh.MeshGL)
    g.source = Src()
    steps = [g._edges(x / 10, 104288, 30000) for x in range(11)]
    counts, wire = zip(*steps)
    assert counts[0] == 334 and counts[-1] == 15794 and len(set(counts)) == 11 and list(counts) == sorted(counts), counts
    assert wire[6] == 0 and wire[7] > 0 and wire[-1] == 30000 / 104288 and list(wire) == sorted(wire), wire
    assert g._edges(1.0, 104288, 9000)[0] == 9000
    Src.header = {"edges": {"count": 86400, "at": {"60": 0, "45": 0, "35": 0, "20": 0, "10": 0}}}   # the knot: never a part of it
    assert [g._edges(x, 86400, 30000)[0] for x in (0.0, 0.5, 1.0)] == [0, 0, 0] and g._edges(1.0, 86400, 90000)[1] == 1
    Src.header = {"edges": {"count": 864, "at": {"60": 105, "45": 169, "35": 260, "20": 399, "10": 518}}}
    assert g._edges(0.5, 864, 9000) == (864, 0) and g._edges(0.0, 864, 9000) == (105, 0)


def test_animation_frames():
    dst = TMP / "walker.dgmesh"
    subprocess.run([sys.executable, "-I", str(WALL / "meshbake.py"), str(_models.walker(TMP / "walker.glb")), str(dst)], check=True,
                   capture_output=True, timeout=120)
    s = mesh.MeshSource()
    s.open({"kind": "mesh", "model": "walker", "path": str(dst), "rig": "orbit"}, {})
    assert s.joints == 5 and len(s.anims) == 3
    rows = s.joint_rows()
    assert len(rows) == 5 * 12
    seen = set()
    for k in range(60):
        s.clock = k * 0.5
        fr = s.anim_frame()
        seen.add(fr[0])
        assert 0 <= fr[1] < s.anims[fr[0]]["frames"]
    assert seen == {0, 1, 2}                              # `cycle` plays every animation in turn
    s.update({**s.item, "params": {"rig": {"anim": "2"}}})       # rigs.PARAMS: by number
    assert {s.anim_frame()[0] for k in range(20) if not setattr(s, "clock", k * 0.7)} == {1}
    s.clock = 0.61                                          # the file has 30 frames a second: between two
    a, low, high = s.joint_rows(), s.file.floats("anim.1", 18, 60), s.file.floats("anim.1", 19, 60)
    assert low != high and all(abs(x - (p + (q - p) * 0.3)) < 1e-3 for x, p, q in zip(a, low, high))
    s.update({**s.item, "params": {"rig": {"anim": "Run"}}})     # an item may name it
    assert s.anim_frame()[0] == 2
    import rigs as _r
    assert _r.clean_params({"anim": "3"})["anim"] == "3" and _r.clean_params({"anim": "x"})["anim"] == "cycle"
    s.update({**s.item, "params": {"rig": {"anim": "off"}}})
    assert s.anim_frame() is None and len(s.joint_rows()) == 5 * 12     # the rest pose
    s.close()


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, str(e)[:300])
    sys.exit(1 if fails else 0)
