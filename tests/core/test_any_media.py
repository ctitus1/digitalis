"""Models and videos with damage: an import makes a sound file or gives a reason in plain words.

The importers run in this process and not in the child of their own. ffprobe's answers are made up. Needs numpy, like the baker.

    python3 tests/core/test_any_media.py SEED [TIMES]     other damage, or that many times as much
"""
from __future__ import annotations

import contextlib
import io
import json
import math
import random
import struct
import sys
import warnings

import numpy as np
from _any import BITS, BYTES, Check, cut, main, values
from _sandbox import REPO, digitalis, sandbox

home = sandbox()
digitalis()
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets/wall")]
import library  # noqa: E402
import mesh  # noqa: E402
import meshbake  # noqa: E402

from digitalis import wall_core  # noqa: E402

meshbake._limits = lambda: None         # memory and time, for a process of its own
mesh.log = lambda *_a: None

f3 = "property float x\nproperty float y\nproperty float z\n"
face = "facet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 {} {}\nendloop\nendfacet\n"
BUFFERS = [struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0), struct.pack("<4H", 0, 1, 2, 0), struct.pack("<2f", 0, 1), struct.pack("<8f", 0, 0, 0, 1, 0, 0.7, 0, 0.7),
           np.eye(4, dtype="<f4").tobytes(), bytes(12), struct.pack("<12f", *[1, 0, 0, 0] * 3)]
GLTF = {
    "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0]}], "buffers": [{"byteLength": sum(map(len, BUFFERS))}],
    "nodes": [{"mesh": 0, "skin": 0, "children": [1], "translation": [0, 0, 1]}, {"rotation": [0, 0, 0, 1], "scale": [1, 1, 1]}],
    "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 5, "WEIGHTS_0": 6}, "indices": 1, "material": 0, "mode": 4}]}],
    "materials": [{"pbrMetallicRoughness": {"baseColorFactor": [1, 0, 0, 1]}}], "skins": [{"joints": [1], "inverseBindMatrices": 4, "skeleton": 1}],
    "animations": [{"channels": [{"sampler": 0, "target": {"node": 1, "path": "rotation"}}], "samplers": [{"input": 2, "output": 3, "interpolation": "LINEAR"}]}],
    "accessors": [{"bufferView": i, "componentType": c, "count": n, "type": t} for i, (c, n, t) in enumerate((
        (5126, 3, "VEC3"), (5123, 3, "SCALAR"), (5126, 2, "SCALAR"), (5126, 2, "VEC4"), (5126, 1, "MAT4"), (5121, 3, "VEC4"), (5126, 3, "VEC4")))],
    "bufferViews": [{"buffer": 0, "byteOffset": sum(map(len, BUFFERS[:i])), "byteLength": len(b)} for i, b in enumerate(BUFFERS)]}


def glb(header: object) -> bytes:
    head, body = json.dumps(header).encode(), b"".join(BUFFERS)
    head += b" " * (-len(head) % 4)
    return struct.pack("<4sIII4s", b"glTF", 2, 28 + len(head) + len(body), len(head), b"JSON") + head + struct.pack("<I4s", len(body), b"BIN\0") + body


MODELS = {
    "x.obj": b"mtllib a.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1 1 0.5 0\nvn 0 0 1\nvt 0 0\ng a\nusemtl m\nf 1 2 3\nf 1/1/1 2/1/1 4/1/1\nf -1 -2 -3\nf 1//1 3//1 4//1 2//1\n",
    "x.ply": f"ply\nformat ascii 1.0\nelement vertex 4\n{f3}element face 2\nproperty list uchar int vertex_indices\nend_header\n0 0 0\n1 0 0\n0 1 0\n0 0 1\n3 0 1 2\n4 0 1 2 3\n".encode(),
    "y.ply": f"ply\nformat binary_little_endian 1.0\nelement vertex 3\n{f3}element face 1\nproperty list uchar int vertex_indices\nend_header\n".encode()
             + BUFFERS[0] + struct.pack("<B3i", 3, 0, 1, 2),
    "x.stl": f"solid x\n{face.format(1, 0)}{face.format(0, 1)}endsolid x\n".encode(),
    "y.stl": bytes(80) + struct.pack("<I", 2) + (struct.pack("<12f", 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1, 0) + b"\0\0") * 2,
    "x.glb": glb(GLTF),
}
VIDEO = {"streams": [{"codec_type": "video", "codec_name": "h264", "profile": "High", "width": 1920, "height": 1080, "r_frame_rate": "30/1", "avg_frame_rate": "30000/1001",
                      "duration": "12.5", "nb_read_packets": "375", "pix_fmt": "yuv420p", "bits_per_raw_sample": "8", "sample_aspect_ratio": "1:1", "color_range": "tv",
                      "side_data_list": [{"rotation": -90}]}, {"codec_type": "audio"}], "format": {"format_name": "mov,mp4", "duration": "12.5"}}
SAID = ["0", "-1", "N/A", "0/0", "1/0", "0/1", "90000/1", "1/1000000", "0:1", "1:100000", "100000:1", "0.000001", "1e300", "nan", "unknown", "gif", "gbrp10le"]


def model(R: random.Random) -> tuple[str, object]:
    """Return a file's name, and its bytes or the header of a .glb."""
    name = R.choice([*MODELS, "x.glb"])
    if name == "x.glb" and R.random() < 0.7:
        return name, values(R, GLTF)
    return name, cut(R, MODELS[name], BYTES + [b.encode() for b in BITS])


def bake(case: tuple[str, object]) -> None:
    name, data = case
    if name not in MODELS:                  # while it is made smaller
        return
    source, made, said = home / name, home / "x.dgmesh", io.StringIO()
    source.write_bytes(data if isinstance(data, bytes) else glb(data))
    made.unlink(missing_ok=True)
    with np.errstate(all="ignore"), warnings.catch_warnings(), contextlib.redirect_stdout(said):
        warnings.simplefilter("ignore")
        failed = meshbake.main([str(source), str(made), "--samples", "1000"])
    if failed:
        why = json.loads(said.getvalue().splitlines()[-1])["error"]
        assert why and not any(w in why for w in ("NoneType", "ndarray", "Errno", "' object", "axis", "memory")), f"no plain words: {why}"
        return
    header, arrays = meshbake.read_dgmesh(made)
    odd = [n for n, a in arrays.items() if a.dtype.kind == "f" and not np.isfinite(a).all()]
    assert not odd and np.isfinite(header["bbox"]).all(), f"numbers that aren't finite in {odd or 'bbox'}"


def answer(R: random.Random) -> object:
    """Return what ffprobe could say: another value for up to four fields of the video, or none, and for the file's length."""
    video = dict(VIDEO["streams"][0])
    for key in R.sample(list(video), R.randint(0, 4)):
        if isinstance(video[key], str):
            video[key] = R.choice(SAID)
        elif isinstance(video[key], int):
            video[key] = R.choice((0, 1, 100000))
        if R.random() < 0.2:
            del video[key]
    return {"streams": [{**video, "codec_type": "video"}, VIDEO["streams"][1]], "format": {"format_name": "mov,mp4", "duration": R.choice(["12.5", *SAID])}}


def probe(said: object) -> None:
    library._run = lambda *_a, **_k: (0, json.dumps(said).encode(), "")
    (home / "v.mp4").touch()
    try:
        info = library.probe(home / "v.mp4")
    except library.ImportFailed as e:
        assert str(e)
        return
    assert info["w"] > 0 and info["h"] > 0 and math.isfinite(info["fps"]) and 0 < info["dur"] < 1e9, info
    library.proxy_reason(info, (2560, 1600))
    library._sdr(info)
    wall_core.wall_entry_meta({"state": "ready", "probe": info}, "clips")


meshbake.bake_builtin("knot", home / "right.dgmesh")
RIGHT = (home / "right.dgmesh").read_bytes()


HEAD_END = 12 + struct.unpack_from("<I", RIGHT, 8)[0]


def damage(R: random.Random) -> object:
    """Return the header of a converted model with damage, as JSON or as bytes. It names what follows and where."""
    return values(R, json.loads(RIGHT[12:HEAD_END])) if R.random() < 0.5 else cut(R, RIGHT[:HEAD_END], BYTES)


def converted(head: object) -> None:
    if not isinstance(head, bytes):
        head = json.dumps(head).encode()
        head = RIGHT[:8] + struct.pack("<I", len(head)) + head
    (home / "bad.dgmesh").write_bytes(head + RIGHT[HEAD_END:])
    source = mesh.MeshSource()
    source.entry, source.mid = {}, "x"
    source._map(home / "bad.dgmesh")
    assert source.state in ("ready", "failed"), source.state
    library.mesh_facts(source.header)


def changed(**parts: object) -> tuple[str, dict]:
    return "x.glb", GLTF | parts


# what once failed: a count that goes back in the file, or asks for more than there is, and numbers that are none
ONCE = (*MODELS.items(), ("x.ply", MODELS["x.ply"].replace(b"4 0 1 2 3", b"-1 1 2 3 0")),
        changed(accessors=[{"componentType": 5126, "count": 10 ** 9, "type": "VEC3"}, *GLTF["accessors"][1:]]),
        changed(accessors=[*GLTF["accessors"][:5], {**GLTF["accessors"][5], "type": "SCALAR"}, GLTF["accessors"][6]]),
        ("x.glb", glb(GLTF).replace(BUFFERS[2], struct.pack("<2f", 0, 1e9))), ("x.glb", glb(GLTF).replace(BUFFERS[4], BUFFERS[4][:60] + struct.pack("<f", 1e30))))
short = {**VIDEO, "streams": [{**VIDEO["streams"][0], "duration": ".0001"}]}


if __name__ == "__main__":
    sys.exit(main({"models": Check(model, bake, 1500, ONCE), "videos": Check(answer, probe, 3000, (VIDEO, short)), "converted models": Check(damage, converted, 500, (RIGHT[:HEAD_END], {"chunks": {"": None}}, {"source": {"sha1": "x"}}, {"tris": math.inf}, {"notes": 1.5}))}))
