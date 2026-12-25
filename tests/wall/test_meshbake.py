# long, covers: widgets/wall/meshbake.py
"""meshbake.py: every model bakes to a unit bounding sphere, and huge ones are decimated.

Broken files give errors of one line, Draco is refused, and a bake is deterministic. Needs numpy,
like the baker. The models are made here. Well-known ones are baked as well if the library has a folder
`test` with them. Run as `python3 tests/wall/test_meshbake.py`.
"""
from __future__ import annotations

import atexit
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

WALL = Path(__file__).resolve().parents[2] / "widgets" / "wall"
sys.path.insert(0, str(WALL))
import _models  # noqa: E402
import meshbake as mb  # noqa: E402

MODELS = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "digitalis/wall/media/models/test"
TEST_MODELS = ("fox/Fox.glb", "suzanne/suzanne.obj", "teapot/teapot.obj", "spot/spot_triangulated.obj",
               "spot/spot_quadrangulated.obj", "helmet/DamagedHelmet.glb", "bust/marble_bust_01_2k.gltf",
               "bunny/bunny/reconstruction/bun_zipper.ply", "bunny/stanford-bunny.obj",
               "dragon/dragon_recon/dragon_vrip.ply")
# Not in /tmp: that is a tmpfs with a quota, shared by all tests, and the bakes take tens of MB.
_CACHE = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "test-tmp"
_CACHE.mkdir(parents=True, exist_ok=True)
TMP = Path(tempfile.mkdtemp(prefix="meshbake-", dir=_CACHE))
atexit.register(shutil.rmtree, TMP, True)


def run(*args) -> tuple[int, dict, list[str]]:
    """The baker as the library runs it: a child, python3 -I, its last line JSON."""
    p = subprocess.run([sys.executable, "-I", str(WALL / "meshbake.py"), *map(str, args)],
                       capture_output=True, text=True, timeout=300)
    lines = p.stdout.strip().splitlines()
    return p.returncode, json.loads(lines[-1]) if lines else {}, lines[:-1]


def check_file(path: Path, header: dict) -> None:
    h, a = mb.read_dgmesh(path)
    assert h == {**header, "chunks": h["chunks"]}
    P = a["lod0.pos"].astype(np.float64)
    T = a["lod0.idx"]
    assert len(T) == h["lod0"]["tris"] and len(P) == h["lod0"]["verts"]
    assert T.max() < len(P) and h["lod0"]["tris"] <= mb.LOD0_TRIS
    r = np.linalg.norm(P, axis=1).max()
    if "skin" not in h:                                  # a skinned model's bounds cover its animations
        assert abs(r - 1.0) < 1e-3, r
    else:
        assert r <= 1.0 + 1e-3
    l1 = a.get("lod1.idx", T)
    assert len(l1) <= mb.LOD1_TRIS
    assert a["edges"].max() < len(a.get("lod1.pos", P))
    assert len(a["edges"]) <= mb.MAX_EDGES
    assert len(a["samples.pos"]) == h["samples"]
    assert 6 <= len(h["pois"]) <= 12
    for name, (off, _size, _t, _c) in h["chunks"].items():
        assert off % 16 == 0, name
    n = mb.oct_decode(a["lod0.nrm"])
    assert np.allclose(np.linalg.norm(n, axis=1), 1.0, atol=1e-6)


def test_a_model_that_moves():
    """GLB, and glTF with its data beside it: the skin, the names of the animations, and flat shading without normals."""
    heads = []
    for name in ("walker.glb", "walker.gltf"):
        dst = TMP / f"{name}.dgmesh"
        rc, h, progress = run(_models.walker(TMP / name), dst)
        assert rc == 0 and "error" not in h, (name, h)
        assert progress and all(line.startswith("p ") for line in progress)
        check_file(dst, h)
        assert h["skin"]["joints"] == 5 and tuple(a["name"] for a in h["skin"]["anims"]) == _models.ANIMS, h["skin"]
        assert h["lod0"]["flat"] and h["lod0"]["tris"] == 480, h["lod0"]
        heads.append((h["bbox"], h["skin"]))
    assert heads[0] == heads[1], "the same model in two files"


def test_well_known_models_bake():
    for rel in TEST_MODELS:
        src = MODELS / rel
        if not src.exists():
            continue
        dst = TMP / (src.stem + ".dgmesh")
        rc, h, progress = run(src, dst)
        assert rc == 0 and "error" not in h, (rel, h)
        assert progress and all(line.startswith("p ") for line in progress)
        check_file(dst, h)
        if rel.endswith("Fox.glb"):
            assert h["skin"]["joints"] == 24 and [a["name"] for a in h["skin"]["anims"]] == ["Survey", "Walk", "Run"]
            assert h["lod0"]["flat"]                     # 576 triangles and no normals: faceted
        if "dragon" in rel:
            assert h["lod1"]["tris"] <= mb.LOD1_TRIS and not h["lod1"]["same"]


def test_builtins():
    for name in mb.BUILTINS:
        dst = TMP / f"builtin-{name}.dgmesh"
        rc, h, _ = run("--builtin", name, dst)
        assert rc == 0, h
        check_file(dst, h)
        _, a = mb.read_dgmesh(dst)
        P, T = a["lod0.pos"].astype(np.float64), a["lod0.idx"].astype(np.int64)
        vol = np.einsum("ij,ij->i", P[T[:, 0]], mb.face_normals(P, T)).sum() / 6
        assert vol > 0.01, (name, vol)                   # closed and wound outward


def test_deterministic():
    src = TMP / "det.ply"
    write_sphere_ply(src, 40, 60)
    a, b = TMP / "det-a.dgmesh", TMP / "det-b.dgmesh"
    assert run(src, a)[0] == 0 and run(src, b)[0] == 0
    assert a.read_bytes() == b.read_bytes()
    rc, _, _ = run("--builtin", "knot", TMP / "k1.dgmesh")
    rc2, _, _ = run("--builtin", "knot", TMP / "k2.dgmesh")
    assert (TMP / "k1.dgmesh").read_bytes() == (TMP / "k2.dgmesh").read_bytes()


def test_huge_model_is_decimated():
    # ~3 M triangles, baked in this process (a 57 MB PLY would be written for nothing)
    P, T = sphere_arrays(1225, 1225)
    dst = TMP / "sphere3m.dgmesh"
    h = mb.bake_mesh(mb.Mesh(P, T), dst, {"file": "sphere", "format": "ply", "bytes": 0, "sha1": "0" * 40})
    del P, T
    assert h["tris_src"] > 2_900_000
    assert h["lod0"]["tris"] <= mb.LOD0_TRIS and h["lod0"]["tris"] > 0.7 * mb.LOD0_TRIS
    assert h["lod1"]["tris"] <= mb.LOD1_TRIS
    assert any("reduced" in n for n in h["notes"])
    check_file(dst, h)


def test_corrupt_inputs():
    cases = {}
    rnd = np.random.default_rng(1).integers(0, 256, 4096, dtype=np.uint8).tobytes()
    (TMP / "noise.obj").write_bytes(rnd)
    cases["noise.obj"] = "no vertices"
    (TMP / "noise.ply").write_bytes(rnd)
    cases["noise.ply"] = "header is missing or cut short"
    (TMP / "bad-index.ply").write_text("ply\nformat ascii 1.0\nelement vertex 3\nproperty float x\nproperty float y\n"
                                       "property float z\nelement face 1\nproperty list uchar int vertex_indices\nend_header\n"
                                       "0 0 0\n1 0 0\n0 1 0\n3 0 1 99999\n")
    cases["bad-index.ply"] = "refers to vertex 99999"
    (TMP / "short.ply").write_text("ply\nformat ascii 1.0\nelement vertex 30\nproperty float x\nproperty float y\n"
                                   "property float z\nend_header\n0 0 0\n")
    cases["short.ply"] = "ends early"
    js = json.dumps({"asset": {"version": "2.0"}, "extensionsUsed": ["KHR_draco_mesh_compression"],
                     "extensionsRequired": ["KHR_draco_mesh_compression"], "meshes": []}).encode()
    js += b" " * (-len(js) % 4)
    (TMP / "draco.glb").write_bytes(b"glTF" + struct.pack("<II", 2, 20 + len(js)) + struct.pack("<II", len(js), 0x4E4F534A) + js)
    cases["draco.glb"] = "Draco"
    (TMP / "empty.stl").write_bytes(b"")
    cases["empty.stl"] = "empty"
    (TMP / "outside.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": "../../etc/passwd",
                                                                                          "byteLength": 4}]}))
    cases["outside.gltf"] = "outside the model's folder"
    # pointing at what isn't there, in ways that no reader looks for
    (TMP / "no-mesh.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "nodes": [{"mesh": 3}],
                                                  "scenes": [{"nodes": [0]}]}))
    cases["no-mesh.gltf"] = "damaged"
    (TMP / "bad-normal.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nvn 0 0 1\nf 1//x 2//1 3//1\n")
    cases["bad-normal.obj"] = "damaged"
    (TMP / "deep.gltf").write_text("[" * 200_000 + "]" * 200_000)
    cases["deep.gltf"] = "nested too deep"
    if os.geteuid():                                    # root reads anything
        (TMP / "shut.gltf").write_text(json.dumps({"asset": {"version": "2.0"}, "buffers": [{"uri": "shut.bin", "byteLength": 4}]}))
        (TMP / "shut.bin").write_bytes(b"1234")
        cases["shut.gltf"] = "can't be read, shut.bin"
        (TMP / "shut.obj").write_text("v 0 0 0\n")
        cases["shut.obj"] = "can't read or write shut.obj"
        for f in ("shut.bin", "shut.obj"):
            (TMP / f).chmod(0)
    (TMP / "x.fbx").write_bytes(b"Kaydara FBX Binary")
    cases["x.fbx"] = "isn't a model format"
    for name, words in cases.items():
        rc, h, _ = run(TMP / name, TMP / (name + ".dgmesh"))
        assert rc == 1 and "error" in h, (name, h)
        assert words in h["error"] and "\n" not in h["error"], (name, h["error"])
        assert not (TMP / (name + ".dgmesh")).exists()


def test_formats_agree():
    """One mesh bakes to the same shape from every format.

    They are ASCII and binary PLY (both endians), binary and ASCII STL, and OBJ.
    """
    P, T = sphere(12, 18)
    files = {"a.ply": ply_ascii(P, T), "b.ply": ply_binary(P, T, "<"), "c.ply": ply_binary(P, T, ">"),
             "d.stl": stl_binary(P, T), "e.stl": stl_ascii(P, T), "f.obj": obj(P, T)}
    boxes = []
    for name, data in files.items():
        (TMP / name).write_bytes(data)
        rc, h, _ = run(TMP / name, TMP / (name + ".dgmesh"), "--up", "y")
        assert rc == 0, (name, h)
        boxes.append(np.array(h["bbox"]))
        assert h["lod0"]["tris"] == len(T), (name, h["lod0"])
    for b in boxes[1:]:
        assert np.allclose(b, boxes[0], atol=1e-5)


def test_up_axis():
    P, T = sphere(12, 18)
    P = P * [1.0, 1.0, 3.0]                                # tall along z
    (TMP / "tall.obj").write_bytes(obj(P, T))
    _, hy, _ = run(TMP / "tall.obj", TMP / "tall-y.dgmesh")
    _, hz, _ = run(TMP / "tall.obj", TMP / "tall-z.dgmesh", "--up", "z")
    assert hy["bbox"][1][2] > 0.9 and hz["bbox"][1][1] > 0.9


# ---------------------------------------------------------------- synthetic models
def sphere(nu: int, nv: int):
    th = np.linspace(0, np.pi, nu + 1)[1:-1]
    ph = np.linspace(0, 2 * np.pi, nv, endpoint=False)
    P = [(0.0, 1.0, 0.0)]
    for t in th:
        for p in ph:
            P.append((np.sin(t) * np.cos(p), np.cos(t), np.sin(t) * np.sin(p)))
    P.append((0.0, -1.0, 0.0))
    P = np.array(P) * 0.37 + [0.5, 2.0, -1.0]             # off-centre, not unit: normalisation is tested
    T = []
    ring = lambda i, j: 1 + i * nv + (j % nv)              # noqa: E731
    for j in range(nv):
        T.append((0, ring(0, j + 1), ring(0, j)))
    for i in range(len(th) - 1):
        for j in range(nv):
            a, b, c, d = ring(i, j), ring(i, j + 1), ring(i + 1, j + 1), ring(i + 1, j)
            T += [(a, b, c), (a, c, d)]
    last = len(P) - 1
    for j in range(nv):
        T.append((last, ring(len(th) - 1, j), ring(len(th) - 1, j + 1)))
    return P, np.array(T)


def write_sphere_ply(path: Path, nu: int, nv: int) -> None:
    P, T = sphere_arrays(nu, nv)
    path.write_bytes(ply_binary(P, T, "<"))


def sphere_arrays(nu: int, nv: int):
    th = np.linspace(0, np.pi, nu + 1)[1:-1]
    ph = np.linspace(0, 2 * np.pi, nv, endpoint=False)
    TH, PH = np.meshgrid(th, ph, indexing="ij")
    P = np.concatenate([[[0, 1, 0]], np.stack([np.sin(TH) * np.cos(PH), np.cos(TH), np.sin(TH) * np.sin(PH)], -1).reshape(-1, 3),
                        [[0, -1, 0]]])
    i, j = np.meshgrid(np.arange(len(th) - 1), np.arange(nv), indexing="ij")
    a = 1 + i * nv + j
    b = 1 + i * nv + (j + 1) % nv
    c = 1 + (i + 1) * nv + (j + 1) % nv
    d = 1 + (i + 1) * nv + j
    T = np.concatenate([np.stack([a, b, c], -1).reshape(-1, 3), np.stack([a, c, d], -1).reshape(-1, 3),
                        np.stack([np.zeros(nv, int), 1 + (np.arange(nv) + 1) % nv, 1 + np.arange(nv)], 1),
                        np.stack([np.full(nv, len(P) - 1), 1 + (len(th) - 1) * nv + np.arange(nv),
                                  1 + (len(th) - 1) * nv + (np.arange(nv) + 1) % nv], 1)])
    return P, T


def ply_ascii(P, T) -> bytes:
    head = (f"ply\nformat ascii 1.0\nelement vertex {len(P)}\nproperty float x\nproperty float y\nproperty float z\n"
            f"element face {len(T)}\nproperty list uchar int vertex_indices\nend_header\n")
    return (head + "".join(f"{x:.7g} {y:.7g} {z:.7g}\n" for x, y, z in P)
            + "".join(f"3 {a} {b} {c}\n" for a, b, c in T)).encode()


def ply_binary(P, T, end: str) -> bytes:
    fmt = "binary_little_endian" if end == "<" else "binary_big_endian"
    head = (f"ply\nformat {fmt} 1.0\nelement vertex {len(P)}\nproperty float x\nproperty float y\nproperty float z\n"
            f"element face {len(T)}\nproperty list uchar int vertex_indices\nend_header\n").encode()
    v = np.asarray(P, dtype=end + "f4").tobytes()
    f = np.zeros(len(T), dtype=[("n", "u1"), ("i", end + "i4", (3,))])
    f["n"], f["i"] = 3, T
    return head + v + f.tobytes()


def stl_binary(P, T) -> bytes:
    rec = np.zeros(len(T), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["v"] = np.asarray(P)[np.asarray(T)]
    return b"\0" * 80 + struct.pack("<I", len(T)) + rec.tobytes()


def stl_ascii(P, T) -> bytes:
    out = ["solid t"]
    for tri in T:
        out.append("facet normal 0 0 0\nouter loop")
        out += [f"vertex {P[k][0]:.7g} {P[k][1]:.7g} {P[k][2]:.7g}" for k in tri]
        out.append("endloop\nendfacet")
    return ("\n".join(out) + "\nendsolid t\n").encode()


def obj(P, T) -> bytes:
    return ("".join(f"v {x:.7g} {y:.7g} {z:.7g}\n" for x, y, z in P)
            + "".join(f"f {a + 1} {b + 1} {c + 1}\n" for a, b, c in T)).encode()


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("ok  ", name)
            except AssertionError as e:
                fails += 1
                print("FAIL", name, str(e)[:400])
    sys.exit(1 if fails else 0)
