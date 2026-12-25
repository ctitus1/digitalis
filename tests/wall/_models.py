"""The models that the wallpaper tests bake, made with NumPy: this isn't a test."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import numpy as np

ANIMS = ("Survey", "Walk", "Run")


def walker(path: Path, joints: int = 5, around: int = 12) -> Path:
    """Write a bent tube as GLB: a chain of `joints` bones with a skin and three animations, without normals.

    With another ending than .glb it's a .gltf with its data in a file beside it.
    """
    rings = joints * 4 + 1
    y, a = np.meshgrid(np.linspace(0, joints, rings), np.linspace(0, 2 * np.pi, around, endpoint=False), indexing="ij")
    r = 0.4 + 0.15 * np.sin(y * 2)
    pos = np.stack([r * np.cos(a), y, r * np.sin(a)], -1).reshape(-1, 3).astype("<f4")
    i, j = np.meshgrid(np.arange(rings - 1), np.arange(around), indexing="ij")
    p, q = i * around + j, i * around + (j + 1) % around
    idx = np.concatenate([np.stack([p, p + around, q], -1), np.stack([q, p + around, q + around], -1)]).reshape(-1).astype("<u2")
    at = np.clip(y.reshape(-1) - 0.5, 0, joints - 1 - 1e-6)                 # each point between the two nearest bones
    low = at.astype(int)
    bones, weights = np.zeros((len(pos), 4), "u1"), np.zeros((len(pos), 4), "<f4")
    bones[:, 0], bones[:, 1], weights[:, 0], weights[:, 1] = low, low + 1, 1 - (at - low), at - low
    inverse = np.tile(np.eye(4, dtype="<f4"), (joints, 1, 1))
    inverse[:, 3, 1] = -np.arange(joints)                                   # a column-major matrix has its move in the last row

    blob, views, accessors = b"", [], []

    def put(data: np.ndarray, kind: str, bounds: bool = False) -> int:
        nonlocal blob
        blob += b"\0" * (-len(blob) % 4)
        views.append({"buffer": 0, "byteOffset": len(blob), "byteLength": data.nbytes})
        blob += data.tobytes()
        accessors.append({"bufferView": len(views) - 1, "type": kind, "count": data.size // {"SCALAR": 1, "VEC3": 3, "VEC4": 4, "MAT4": 16}[kind],
                          "componentType": {"f4": 5126, "u2": 5123, "u1": 5121}[data.dtype.str[1:]]}
                         | ({"min": data.min(0).tolist(), "max": data.max(0).tolist()} if bounds else {}))
        return len(accessors) - 1

    mesh = {"attributes": {"POSITION": put(pos, "VEC3", True), "JOINTS_0": put(bones, "VEC4"), "WEIGHTS_0": put(weights, "VEC4")}, "indices": put(idx, "SCALAR")}
    skin = {"joints": list(range(1, joints + 1)), "inverseBindMatrices": put(inverse, "MAT4")}
    anims = []
    for k, name in enumerate(ANIMS):
        t = np.linspace(0, 3.0 / (k + 1), 9).reshape(-1, 1).astype("<f4")
        angle = 0.25 * (k + 1) * np.sin(np.linspace(0, 2 * np.pi, 9))
        turn = np.stack([np.zeros(9), np.zeros(9), np.sin(angle / 2), np.cos(angle / 2)], -1).astype("<f4")
        anims.append({"name": name, "samplers": [{"input": put(t, "SCALAR", True), "output": put(turn, "VEC4")}],
                      "channels": [{"sampler": 0, "target": {"node": n, "path": "rotation"}} for n in range(2, joints + 1)]})
    nodes = [{"mesh": 0, "skin": 0}, *({"translation": [0, float(n > 0), 0]} | ({"children": [n + 2]} if n < joints - 1 else {}) for n in range(joints))]
    doc = {"asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": [0, 1]}], "nodes": nodes, "meshes": [{"primitives": [mesh]}], "skins": [skin],
           "animations": anims, "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(blob)}]}
    if path.suffix != ".glb":
        path.with_suffix(".bin").write_bytes(blob)
        doc["buffers"][0]["uri"] = path.with_suffix(".bin").name
        path.write_text(json.dumps(doc))
        return path
    text = json.dumps(doc).encode()
    text += b" " * (-len(text) % 4)
    blob += b"\0" * (-len(blob) % 4)
    path.write_bytes(struct.pack("<4sII", b"glTF", 2, 28 + len(text) + len(blob)) + struct.pack("<II", len(text), 0x4E4F534A) + text
                     + struct.pack("<II", len(blob), 0x004E4942) + blob)
    return path
