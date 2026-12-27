#!/usr/bin/python3
"""Turn a 3D model file into a .dgmesh for the wallpaper, once, outside the wallpaper's process.

  python3 -I meshbake.py SRC DST [--up auto|y|-y|z|-z|x] [--max-tris N] [--samples N]
  python3 -I meshbake.py --builtin knot|teapot|terrain DST

Prints progress (`p 0.42 stage`), then one JSON line: the file's header, or {"error": ...} with exit
status 1. It runs as a child because the wallpaper never loads numpy. In pure Python a large model
would take minutes, and even with numpy reading it would stall a frame.

Reads OBJ (also with a colour after each position), PLY, STL and glTF 2.0: .glb, or .gltf with its
.bin beside it or as data: URIs. Skins and animations are kept, materials and textures ignored.
Refuses Draco, meshopt, sparse accessors, and files over MAX_FILE or MAX_FACES_READ.

All that it writes is centred on the bounding box, scaled to a bounding sphere of radius 1, Y up:
  lod0     at most LOD0_TRIS triangles, with normals: the file's own, else flat below FLAT_BELOW
           triangles, else smooth and split at CREASE; the file's vertex colours if it has them
  lod1     at most LOD1_TRIS triangles, for the sensor and the edges; left out if lod0 is that small
  edges    lod1's, sharpest first; the header counts those above each angle in EDGE_STEPS
  samples  points on the surface with normals, shuffled so that any first N are spread evenly
  pois     points of interest for the CINEMA rig, in the header
  skin     joints and weights for each vertex and sample, and animations as joint matrices

.dgmesh, little-endian: "DGMESH1" and a zero byte | u32 length of the header | JSON header | chunks.
Each chunk starts at a multiple of 16 bytes. The header's "chunks" has {name: [offset from the start
of the file, bytes, type, components]}. mesh.py reads it. A new layout needs a new FORMAT here and a
new DGMESH there. The same input always gives the same bytes: no clock, and a fixed random seed.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import struct
import sys
from pathlib import Path

for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")      # leave the other cores to the desktop

import numpy as np  # noqa: E402

MAGIC = b"DGMESH1\0"
FORMAT = 2                              # the header's "dgmesh"; mesh.py's DGMESH
BUILTINS = ("knot", "teapot", "terrain")
MAX_FILE = 1 << 30                      # 1 GiB
MAX_FACES_READ = 20_000_000
TOO_MANY = f"This model has more than {MAX_FACES_READ // 1_000_000} million faces, which is the most Digitalis takes."
# The most triangles drawn. At this number they are a few pixels each when a model fills a 2560x1600
# screen. Smaller ones can't be seen, but each is still shaded as a 2x2 quad: 871,000 took twice as
# long in the G-buffer.
LOD0_TRIS = 300_000
LOD1_TRIS = 100_000
MAX_EDGES = 200_000
SAMPLES = 300_000
FLAT_BELOW = 3_000
CREASE = 40.0
EDGE_STEPS = (60, 45, 35, 20, 10)
ANIM_FPS = 30.0
ANIM_MOST_S = 600.0      # each second is ANIM_FPS matrices for each joint
MAX_JOINTS = 64


class BakeError(Exception):
    """A model that can't be baked. The message is one line for the user."""


def _progress(cb, f: float, stage: str) -> None:
    if cb:
        cb(f, stage)


# ════════════════════════════════════════════════════════════════════ readers
class Mesh:
    """What a reader returns: positions (N,3) and triangles (M,3).

    Optional, for each vertex: normals (N,3), colours (N,4) uint8, joints and weights (N,4).
    """

    def __init__(self, pos, tris, nrm=None, col=None, joints=None, weights=None):
        self.pos = np.asarray(pos, dtype=np.float64).reshape(-1, 3)
        self.tris = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
        self.nrm = None if nrm is None else np.asarray(nrm, dtype=np.float64).reshape(-1, 3)
        self.col = None if col is None else np.asarray(col, dtype=np.uint8).reshape(-1, 4)
        self.joints = None if joints is None else np.asarray(joints, dtype=np.int64).reshape(-1, 4)
        self.weights = None if weights is None else np.asarray(weights, dtype=np.float64).reshape(-1, 4)
        self.skin: dict | None = None   # glTF: nodes, joints, inverse binds, animations
        self.faces_read = len(self.tris)


def _fan(polys_flat: list[int], counts: list[int]) -> np.ndarray:
    """Return triangles from polygons, as a fan from the first vertex of each."""
    out = []
    i = 0
    for n in counts:
        a = polys_flat[i]
        for k in range(1, n - 1):
            out.append((a, polys_flat[i + k], polys_flat[i + k + 1]))
        i += n
    return np.array(out, dtype=np.int64).reshape(-1, 3)


def read_obj(data: bytes) -> Mesh:
    text = data.decode("utf-8", errors="replace")
    vs, vns, faces_p, faces_n, counts = [], [], [], [], []
    vcols = []
    have_all_normals = True
    nfaces = 0
    for line in text.splitlines():
        if not line or line[0] not in "vf":
            continue
        parts = line.split()
        if not parts:
            continue
        tag = parts[0]
        if tag == "v":
            if len(parts) < 4:
                raise BakeError(f"A vertex in this OBJ hasn't got three coordinates: {line[:60]!r}")
            vs.append(parts[1:4])
            vcols.append(parts[4:7] if len(parts) >= 7 else None)
        elif tag == "vn":
            vns.append(parts[1:4])
        elif tag == "f":
            nfaces += 1
            if nfaces > MAX_FACES_READ:
                raise BakeError(TOO_MANY)
            refs = parts[1:]
            if len(refs) < 3:
                continue
            nv = len(vs)
            nn = len(vns)
            for r in refs:
                bits = r.split("/")
                try:
                    p = int(bits[0])
                except ValueError:
                    raise BakeError(f"A face in this OBJ names a vertex by something that isn't a number: {r!r}") from None
                faces_p.append(p - 1 if p > 0 else nv + p)
                if len(bits) >= 3 and bits[2]:
                    n = int(bits[2])
                    faces_n.append(n - 1 if n > 0 else nn + n)
                else:
                    have_all_normals = False
                    faces_n.append(-1)
            counts.append(len(refs))
    if not vs:
        raise BakeError("This OBJ has no vertices, so there's nothing to draw.")
    try:
        pos = np.array(vs, dtype=np.float64)
    except ValueError:
        raise BakeError("A vertex in this OBJ has a coordinate that isn't a number.") from None
    col = None
    if all(c is not None for c in vcols):
        try:
            c = np.array(vcols, dtype=np.float64)
            c = c / 255.0 if c.max() > 1.0 else c
            col = np.concatenate([np.clip(np.round(c * 255), 0, 255), np.full((len(c), 1), 255)], 1)
        except ValueError:
            col = None
    tri_p = _fan(faces_p, counts)
    if have_all_normals and vns and faces_n:
        nrm_src = np.array(vns, dtype=np.float64)
        tri_n = _fan(faces_n, counts)
        if tri_n.min(initial=0) < 0 or tri_n.max(initial=0) >= len(nrm_src):
            raise BakeError("A face in this OBJ uses a normal that isn't there.")
        _check_indices(tri_p, len(pos))
        # One vertex for each pair of position and normal that the faces use.
        pairs = np.stack([tri_p.ravel(), tri_n.ravel()], 1)
        uniq, inv = np.unique(pairs, axis=0, return_inverse=True)
        m = Mesh(pos[uniq[:, 0]], inv.reshape(-1, 3), nrm_src[uniq[:, 1]],
                 None if col is None else col[uniq[:, 0]])
    else:
        m = Mesh(pos, tri_p, None, col)
    m.faces_read = nfaces
    return m


PLY_TYPES = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2",
             "ushort": "u2", "uint16": "u2", "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4",
             "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}


def read_ply(data: bytes) -> Mesh:
    end = data.find(b"end_header")
    if not data.startswith(b"ply") or end < 0:
        raise BakeError("This PLY's header is missing or cut short.")
    nl = data.find(b"\n", end)
    body = data[nl + 1:]
    header = data[:end].decode("ascii", errors="replace").splitlines()
    fmt, elements = None, []
    for line in header:
        p = line.split()
        if not p:
            continue
        if p[0] == "format":
            fmt = p[1]
        elif p[0] == "element":
            elements.append({"name": p[1], "count": int(p[2]), "props": []})
        elif p[0] == "property" and elements:
            if p[1] == "list":
                if p[2] not in PLY_TYPES or p[3] not in PLY_TYPES:
                    raise BakeError(f"This PLY has a type of list Digitalis can't read: {line}")
                elements[-1]["props"].append((p[4], "list", PLY_TYPES[p[2]], PLY_TYPES[p[3]]))
            else:
                if p[1] not in PLY_TYPES:
                    raise BakeError(f"This PLY has a type of number Digitalis can't read: {line}")
                elements[-1]["props"].append((p[2], "scalar", PLY_TYPES[p[1]], None))
    if fmt not in ("ascii", "binary_little_endian", "binary_big_endian"):
        raise BakeError(f"This PLY says its format is {fmt}. Digitalis reads ASCII and binary ones.")
    nf = sum(e["count"] for e in elements if e["name"] == "face")
    if nf > MAX_FACES_READ:
        raise BakeError(TOO_MANY)
    verts, faces = None, None
    if fmt == "ascii":
        lines = body.split(b"\n")
        row = 0
        for e in elements:
            rows = lines[row:row + e["count"]]
            row += e["count"]
            if len(rows) < e["count"]:
                raise BakeError(f"This PLY ends early: {len(rows):,} of {e['count']:,} rows are there.")
            if e["name"] == "vertex":
                ncol = len(e["props"])
                try:
                    arr = np.array(b" ".join(rows).split(), dtype=np.float64)
                except ValueError:
                    raise BakeError("A vertex in this PLY has something in it that isn't a number.") from None
                if arr.size != ncol * e["count"]:
                    raise BakeError("This PLY's vertices aren't what its header says they are.")
                verts = (e, arr.reshape(-1, ncol))
            elif e["name"] == "face":
                faces = _ply_ascii_faces(e, rows)
    else:
        end_ch = "<" if fmt == "binary_little_endian" else ">"
        off = 0
        for e in elements:
            if all(kind == "scalar" for _, kind, _, _ in e["props"]):
                dt = np.dtype([(n, end_ch + t) for n, _, t, _ in e["props"]])
                size = dt.itemsize * e["count"]
                if off + size > len(body):
                    raise BakeError("This PLY ends early.")
                arr = np.frombuffer(body, dtype=dt, count=e["count"], offset=off)
                off += size
                if e["name"] == "vertex":
                    verts = (e, np.stack([arr[n].astype(np.float64) for n, _, _, _ in e["props"]], 1))
            else:
                tris, off = _ply_binary_lists(e, body, off, end_ch)
                if e["name"] == "face":
                    faces = tris
    if verts is None:
        raise BakeError("This PLY has no vertices, so there's nothing to draw.")
    if faces is None or not len(faces):
        raise BakeError("This PLY has no faces, and Digitalis needs a surface to draw.")
    e, arr = verts
    names = [n for n, _, _, _ in e["props"]]

    def col_of(*cands):
        for c in cands:
            if c in names:
                return names.index(c)
        return None
    ix, iy, iz = col_of("x"), col_of("y"), col_of("z")
    if None in (ix, iy, iz):
        raise BakeError("This PLY's vertices don't say where they are: x, y or z is missing.")
    pos = arr[:, [ix, iy, iz]]
    nrm = None
    inx, iny, inz = col_of("nx"), col_of("ny"), col_of("nz")
    if None not in (inx, iny, inz):
        nrm = arr[:, [inx, iny, inz]]
    col = None
    ir, ig, ib = col_of("red", "r", "diffuse_red"), col_of("green", "g", "diffuse_green"), col_of("blue", "b", "diffuse_blue")
    if None not in (ir, ig, ib):
        c = arr[:, [ir, ig, ib]]
        kind = dict((n, t) for n, _, t, _ in e["props"])[names[ir]]
        if kind.startswith("f"):
            c = c * 255.0 if c.max() <= 1.0 else c
        col = np.concatenate([np.clip(np.round(c), 0, 255), np.full((len(c), 1), 255)], 1)
    _check_indices(faces, len(pos))
    m = Mesh(pos, faces, nrm, col)
    m.faces_read = nf
    return m


def _corners(n) -> int:
    """Return the length of a PLY's list. Below zero, a reader would go back in the file, and never end."""
    if (n := int(n)) < 0:
        raise BakeError("A face in this PLY has fewer than no corners.")
    return n


def _ply_ascii_faces(e, rows) -> np.ndarray:
    li = [i for i, p in enumerate(e["props"]) if p[1] == "list" and p[0] in ("vertex_indices", "vertex_index")]
    if not li:
        raise BakeError("This PLY's faces don't say which vertices they use (vertex_indices).")
    if len(e["props"]) == 1:
        try:
            arr = np.array(b" ".join(rows).split(), dtype=np.int64)
        except ValueError:
            raise BakeError("A face in this PLY has something in it that isn't a number.") from None
        if arr.size == 4 * len(rows) and np.all(arr[0::4] == 3):
            return arr.reshape(-1, 4)[:, 1:]
        # Mixed polygons.
        flat, counts, i = [], [], 0
        while i < arr.size:
            n = _corners(arr[i])
            counts.append(n)
            flat.extend(arr[i + 1:i + 1 + n].tolist())
            i += 1 + n
        return _fan(flat, counts)
    flat, counts = [], []
    for r in rows:
        p = r.split()
        k = 0
        for j, prop in enumerate(e["props"]):
            if prop[1] == "list":
                n = _corners(p[k])
                if j == li[0]:
                    counts.append(n)
                    flat.extend(int(x) for x in p[k + 1:k + 1 + n])
                k += 1 + n
            else:
                k += 1
    return _fan(flat, counts)


def _ply_binary_lists(e, body: bytes, off: int, end_ch: str):
    """Read an element with list properties. Return its triangles (or None) and the offset after it.

    If all faces are triangles, the rows have one size and are read at once. Else walk the rows.
    """
    props = e["props"]
    if (len(props) == 1 and props[0][1] == "list"):
        _, _, ct, it = props[0]
        dt = np.dtype([("n", end_ch + ct), ("i", end_ch + it, (3,))])
        if off + dt.itemsize * e["count"] <= len(body):
            arr = np.frombuffer(body, dtype=dt, count=e["count"], offset=off)
            if np.all(arr["n"] == 3):
                return arr["i"].astype(np.int64), off + dt.itemsize * e["count"]
    flat, counts = [], []
    for _ in range(e["count"]):
        for name, kind, t, it in props:
            if kind == "scalar":
                off += np.dtype(t).itemsize
                continue
            ct = np.dtype(end_ch + t)
            if off + ct.itemsize > len(body):
                raise BakeError("This PLY ends early, in the middle of its faces.")
            n = _corners(np.frombuffer(body, ct, 1, off)[0])
            off += ct.itemsize
            vt = np.dtype(end_ch + it)
            if off + vt.itemsize * n > len(body):
                raise BakeError("This PLY ends early, in the middle of its faces.")
            vals = np.frombuffer(body, vt, n, off)
            off += vt.itemsize * n
            if name in ("vertex_indices", "vertex_index"):
                counts.append(n)
                flat.extend(int(v) for v in vals)
    return (_fan(flat, counts) if counts else None), off


def read_stl(data: bytes) -> Mesh:
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if 84 + 50 * n == len(data):
            if n > MAX_FACES_READ:
                raise BakeError(TOO_MANY)
            dt = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
            arr = np.frombuffer(data, dtype=dt, count=n, offset=84)
            pos = arr["v"].reshape(-1, 3).astype(np.float64)
            m = Mesh(pos, np.arange(len(pos)).reshape(-1, 3))
            m.faces_read = n
            return m
    text = data.decode("ascii", errors="replace")
    if not text.lstrip().startswith("solid"):
        raise BakeError("This STL doesn't read as a binary one or as an ASCII one.")
    vals = [line.split()[1:4] for line in text.splitlines() if line.strip().startswith("vertex")]
    if not vals or len(vals) % 3:
        raise BakeError("A triangle in this STL hasn't got three corners.")
    try:
        pos = np.array(vals, dtype=np.float64)
    except ValueError:
        raise BakeError("A corner in this STL has something in it that isn't a number.") from None
    return Mesh(pos, np.arange(len(pos)).reshape(-1, 3))


# ---------------------------------------------------------------- glTF 2.0
GL_COMP = {5120: "i1", 5121: "u1", 5122: "i2", 5123: "u2", 5125: "u4", 5126: "f4"}
GL_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}
GL_TYPE = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT2": 4, "MAT3": 9, "MAT4": 16}
REFUSED_EXT = {"KHR_draco_mesh_compression": "This model is packed with Draco, which Digitalis can't unpack. Export it without compression.",
               "EXT_meshopt_compression": "This model is packed with meshopt, which Digitalis can't unpack. Export it without compression.",
               "KHR_meshopt_compression": "This model is packed with meshopt, which Digitalis can't unpack. Export it without compression."}


class Gltf:
    def __init__(self, data: bytes, src: Path):
        self.src = src
        bin_chunk = None
        if data[:4] == b"glTF":
            if len(data) < 20:
                raise BakeError("This GLB ends early.")
            version, length = struct.unpack_from("<II", data, 4)
            if version != 2:
                raise BakeError(f"This is glTF {version}, and Digitalis reads glTF 2.0.")
            off = 12
            js = None
            while off + 8 <= min(length, len(data)):
                clen, ctype = struct.unpack_from("<II", data, off)
                chunk = data[off + 8:off + 8 + clen]
                if ctype == 0x4E4F534A:
                    js = chunk
                elif ctype == 0x004E4942 and bin_chunk is None:
                    bin_chunk = chunk
                off += 8 + clen + (-clen % 4)
            if js is None:
                raise BakeError("This GLB is missing the part that describes the model.")
        else:
            js = data
        try:
            self.j = json.loads(js.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as e:
            raise BakeError(f"This glTF isn't valid JSON: {e}") from None
        except RecursionError:
            raise BakeError("This glTF is nested too deeply to read.") from None
        ver = str(self.j.get("asset", {}).get("version", "2.0"))
        if not ver.startswith("2"):
            raise BakeError(f"This is glTF {ver}, and Digitalis reads glTF 2.0.")
        for ext in self.j.get("extensionsRequired", []) + self.j.get("extensionsUsed", []):
            if ext in REFUSED_EXT:
                raise BakeError(REFUSED_EXT[ext])
        self.buffers = []
        for i, b in enumerate(self.j.get("buffers", [])):
            uri = b.get("uri")
            if uri is None:
                if bin_chunk is None:
                    raise BakeError(f"Buffer {i} of this glTF has no data. Export it as GLB, which keeps everything in one file.")
                self.buffers.append(bin_chunk)
            elif uri.startswith("data:"):
                head, _, payload = uri.partition(",")
                if len(payload) > 256 * 1024 * 1024 * 4 // 3:
                    raise BakeError("This glTF has more than 256 MiB of data written into its text. Export it as GLB instead.")
                if ";base64" not in head:
                    raise BakeError("This glTF's data isn't base64, the one encoding Digitalis reads. Export it as GLB instead.")
                self.buffers.append(base64.b64decode(payload))
            else:
                self.buffers.append(self._beside(uri))

    def _beside(self, uri: str) -> bytes:
        """Return the buffer file at a relative URI. Refuse one outside the .gltf's folder."""
        from urllib.parse import unquote
        rel = unquote(uri)
        if "://" in rel or rel.startswith(("/", "\\")) or ".." in Path(rel).parts:
            raise BakeError(f"This glTF asks for a file outside the model's folder, and Digitalis won't open it: {uri[:60]!r}")
        p = (self.src.parent / rel).resolve()
        if self.src.parent.resolve() not in p.parents:
            raise BakeError(f"This glTF asks for a file outside the model's folder, and Digitalis won't open it: {uri[:60]!r}")
        if not p.is_file():
            raise BakeError(f"This glTF needs a file that isn't beside it: {rel}")
        try:
            if p.stat().st_size > MAX_FILE:
                raise BakeError("This glTF needs a file of more than 1 GiB, which is the most Digitalis takes.")
            return p.read_bytes()
        except OSError as e:
            raise BakeError(f"This glTF needs a file that can't be read, {rel}: {e.strerror}") from None

    def accessor(self, i: int, as_float: bool = True) -> np.ndarray:
        try:
            a = self.j["accessors"][i]
        except (IndexError, KeyError, TypeError):
            raise BakeError(f"This glTF uses data that isn't in it (accessor {i}).") from None
        if "sparse" in a:
            raise BakeError("This glTF has sparse accessors, which Digitalis can't read. Export it without them.")
        ct = a.get("componentType")
        if ct not in GL_COMP:
            raise BakeError(f"This glTF has a type of number that isn't in the standard: {ct}")
        n = GL_TYPE.get(a.get("type"), 0)
        if not n:
            raise BakeError(f"This glTF has a type of data that isn't in the standard: {a.get('type')}")
        count = int(a.get("count", 0))
        dt = np.dtype("<" + GL_COMP[ct])
        if "bufferView" not in a:
            if not 0 <= count <= sum(map(len, self.buffers)):       # zeros, that no byte of the file stands for
                raise BakeError(f"This glTF asks for more numbers than it has (accessor {i}).")
            arr = np.zeros((count, n), dtype=dt)
        else:
            bv = self.j["bufferViews"][a["bufferView"]]
            buf = self.buffers[bv["buffer"]]
            off = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
            stride = bv.get("byteStride") or dt.itemsize * n
            need = off + (stride * (count - 1) + dt.itemsize * n if count else 0)
            if need > len(buf) or need > bv.get("byteOffset", 0) + bv["byteLength"]:
                raise BakeError(f"This glTF's data ends early (accessor {i}).")
            arr = np.ndarray((count, n), dtype=dt, buffer=buf, offset=off, strides=(stride, dt.itemsize)).copy()
        if not as_float:
            return arr.astype(np.int64)
        out = arr.astype(np.float64)
        if a.get("normalized") and ct in GL_NORM:
            out = np.maximum(out / GL_NORM[ct], -1.0)
        return out

    def node_matrix(self, node: dict) -> np.ndarray:
        if "matrix" in node:
            return np.array(node["matrix"], dtype=np.float64).reshape(4, 4).T
        return trs_matrix(node.get("translation", (0, 0, 0)), node.get("rotation", (0, 0, 0, 1)),
                          node.get("scale", (1, 1, 1)))


def quat_matrix(q) -> np.ndarray:
    x, y, z, w = q
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def trs_matrix(t, r, s) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3] = quat_matrix(r) * np.asarray(s, dtype=np.float64)[None, :]
    m[:3, 3] = t
    return m


def read_gltf(data: bytes, src: Path) -> Mesh:
    g = Gltf(data, src)
    j = g.j
    nodes = j.get("nodes", [])
    parents = {}
    for i, n in enumerate(nodes):
        for c in n.get("children", []):
            parents[c] = i
    scene = j.get("scenes", [{}])[j.get("scene", 0)] if j.get("scenes") else {"nodes": [i for i in range(len(nodes)) if i not in parents]}
    world = {}

    def walk(i: int, parent: np.ndarray, depth: int = 0) -> None:
        if depth > 64 or i in world:
            return
        world[i] = parent @ g.node_matrix(nodes[i])
        for c in nodes[i].get("children", []):
            walk(c, world[i], depth + 1)
    for r in scene.get("nodes", []):
        walk(r, np.eye(4))

    P, T, N, C, J, W = [], [], [], [], [], []
    skin_used = None
    have_n, have_c, base = True, True, 0
    for ni, node in enumerate(nodes):
        if "mesh" not in node or ni not in world:
            continue
        mesh = j["meshes"][node["mesh"]]
        skinned = "skin" in node
        if skinned:
            if skin_used is not None and skin_used != node["skin"]:
                skinned = False                         # only the first skin is animated
            else:
                skin_used = node["skin"]
        for prim in mesh.get("primitives", []):
            mode = prim.get("mode", 4)
            if mode not in (4, 5, 6):
                continue                                # points and lines
            at = prim.get("attributes", {})
            if "POSITION" not in at:
                continue
            for ext in prim.get("extensions", {}):
                if ext in REFUSED_EXT:
                    raise BakeError(REFUSED_EXT[ext])
            pos = g.accessor(at["POSITION"])[:, :3]
            nv = len(pos)
            idx = g.accessor(prim["indices"], as_float=False).ravel() if "indices" in prim else np.arange(nv)
            if mode == 5:                               # strip
                k = np.arange(len(idx) - 2)
                tri = np.stack([idx[k], idx[k + 1 + (k % 2)], idx[k + 2 - (k % 2)]], 1)
            elif mode == 6:                             # fan
                k = np.arange(1, len(idx) - 1)
                tri = np.stack([np.full(len(k), idx[0]), idx[k], idx[k + 1]], 1)
            else:
                tri = idx[:len(idx) // 3 * 3].reshape(-1, 3)
            _check_indices(tri, nv)
            nrm = g.accessor(at["NORMAL"])[:, :3] if "NORMAL" in at else None
            col = None
            if "COLOR_0" in at:
                c = g.accessor(at["COLOR_0"])
                c = np.concatenate([c[:, :3], c[:, 3:4] if c.shape[1] > 3 else np.ones((len(c), 1))], 1)
                col = np.clip(np.round(c * 255), 0, 255)
            if skinned and "JOINTS_0" in at and "WEIGHTS_0" in at:
                J.append(g.accessor(at["JOINTS_0"], as_float=False)[:, :4])
                W.append(g.accessor(at["WEIGHTS_0"])[:, :4])
                if not J[-1].shape == W[-1].shape == (nv, 4):
                    raise BakeError("This glTF's skeleton doesn't fit its vertices.")
            elif skin_used is not None or J:
                skinned = False
            if not skinned:
                m = world[ni]
                pos = pos @ m[:3, :3].T + m[:3, 3]
                if nrm is not None:
                    nm = np.linalg.inv(m[:3, :3]).T
                    nrm = nrm @ nm.T
                if np.linalg.det(m[:3, :3]) < 0:
                    tri = tri[:, ::-1]
                if J:                                   # mixed: the rigid part follows the root
                    J.append(np.zeros((nv, 4), dtype=np.int64))
                    W.append(np.tile([1.0, 0, 0, 0], (nv, 1)))
            P.append(pos)
            T.append(tri + base)
            N.append(nrm)
            C.append(col)
            have_n &= nrm is not None
            have_c &= col is not None
            base += nv
    if not P:
        raise BakeError("This glTF has no triangles, and Digitalis needs a surface to draw.")
    m = Mesh(np.concatenate(P), np.concatenate(T),
             np.concatenate(N) if have_n else None, np.concatenate(C) if have_c else None)
    if skin_used is not None and J and len(np.concatenate(J)) == len(m.pos):
        m.joints = np.concatenate(J)
        m.weights = np.concatenate(W)
        m.skin = _gltf_skin(g, skin_used, nodes, parents, world)
        if m.skin is None:
            m.joints = m.weights = None
    return m


def _gltf_skin(g: Gltf, si: int, nodes, parents, world) -> dict | None:
    """Return the skin's joints, its rest pose and its animations as matrices, sampled at ANIM_FPS.

    A joint matrix is global x inverse bind. None if there are more joints than MAX_JOINTS.
    """
    skin = g.j["skins"][si]
    joints = skin.get("joints", [])
    if not joints or len(joints) > MAX_JOINTS:
        return None
    ibm = (g.accessor(skin["inverseBindMatrices"]).reshape(-1, 4, 4).transpose(0, 2, 1)
           if "inverseBindMatrices" in skin else np.tile(np.eye(4), (len(joints), 1, 1)))
    rest = {i: (list(n.get("translation", (0, 0, 0))), list(n.get("rotation", (0, 0, 0, 1))),
                list(n.get("scale", (1, 1, 1))), "matrix" in n) for i, n in enumerate(nodes)}
    anims = []
    for a in g.j.get("animations", []):
        chans = []
        t_end = 0.0
        for ch in a.get("channels", []):
            tgt = ch.get("target", {})
            if "node" not in tgt or tgt.get("path") not in ("translation", "rotation", "scale"):
                continue
            smp = a["samplers"][ch["sampler"]]
            times = g.accessor(smp["input"]).ravel()
            vals = g.accessor(smp["output"])
            interp = smp.get("interpolation", "LINEAR")
            if interp == "CUBICSPLINE":                 # the values without their tangents
                vals = vals.reshape(len(times), 3, -1)[:, 1, :]
            chans.append((tgt["node"], tgt["path"], times, vals, interp))
            if len(times):
                t_end = max(t_end, float(times[-1]))
        if not chans or t_end <= 0:
            continue
        t_end = min(t_end, ANIM_MOST_S)
        frames = max(2, int(math.ceil(t_end * ANIM_FPS)) + 1)
        mats = np.empty((frames, len(joints), 4, 4))
        for f in range(frames):
            t = min(t_end, f / ANIM_FPS)
            local = {i: list(v) for i, v in rest.items()}
            for node, path, times, vals, interp in chans:
                local[node] = list(local[node])
                local[node][{"translation": 0, "rotation": 1, "scale": 2}[path]] = _sample(times, vals, t, interp, path)
            mats[f] = _joint_mats(g, nodes, parents, local, joints, ibm)
        anims.append({"name": str(a.get("name") or f"anim {len(anims) + 1}"), "frames": frames,
                      "dur": round(t_end, 6), "mats": mats})
    restm = _joint_mats(g, nodes, parents, {i: list(v) for i, v in rest.items()}, joints, ibm)
    return {"joints": len(joints), "rest": restm, "anims": anims}


def _sample(times, vals, t, interp, path):
    if len(times) == 1 or t <= times[0]:
        return vals[0].tolist()
    if t >= times[-1]:
        return vals[-1].tolist()
    k = int(np.searchsorted(times, t, side="right")) - 1
    t0, t1 = times[k], times[k + 1]
    if interp == "STEP" or t1 <= t0:
        return vals[k].tolist()
    u = (t - t0) / (t1 - t0)
    a, b = vals[k], vals[k + 1]
    if path == "rotation":
        if np.dot(a, b) < 0:
            b = -b
        d = float(np.clip(np.dot(a, b), -1.0, 1.0))
        if d > 0.9995:
            q = a + (b - a) * u
        else:
            th = math.acos(d)
            q = (math.sin((1 - u) * th) * a + math.sin(u * th) * b) / math.sin(th)
        return (q / (np.linalg.norm(q) or 1.0)).tolist()
    return (a + (b - a) * u).tolist()


def _joint_mats(g, nodes, parents, local, joints, ibm) -> np.ndarray:
    cache = {}

    def glob(i: int, depth: int = 0) -> np.ndarray:
        if i in cache:
            return cache[i]
        t, r, s, has_matrix = local[i]
        m = g.node_matrix(nodes[i]) if has_matrix else trs_matrix(t, r, s)
        if i in parents and depth < 64:
            m = glob(parents[i], depth + 1) @ m
        cache[i] = m
        return m
    return np.stack([glob(jn) @ ibm[k] for k, jn in enumerate(joints)])


def _check_indices(tri: np.ndarray, n: int) -> None:
    if len(tri) and (tri.min() < 0 or tri.max() >= n):
        bad = int(np.argmax((tri < 0).any(1) | (tri >= n).any(1)))
        raise BakeError(f"Face {bad} refers to vertex {int(tri[bad].max() if tri[bad].max() >= n else tri[bad].min())}, "
                        f"but there are only {n:,}.")


def read_any(src: Path) -> tuple[Mesh, str]:
    try:
        size = src.stat().st_size
    except OSError as e:
        raise BakeError(f"{src.name} can't be opened: {e.strerror}") from None
    if size > MAX_FILE:
        raise BakeError("This model is over 1 GiB, which is the most Digitalis takes.")
    if size == 0:
        raise BakeError("This file is empty.")
    data = src.read_bytes()
    ext = src.suffix.lower()
    kind = {".obj": "obj", ".ply": "ply", ".stl": "stl", ".glb": "gltf", ".gltf": "gltf"}.get(ext)
    if data[:4] == b"glTF":
        kind = "gltf"
    elif data[:3] == b"ply":
        kind = "ply"
    if kind == "obj":
        return read_obj(data), kind
    if kind == "ply":
        return read_ply(data), kind
    if kind == "stl":
        return read_stl(data), kind
    if kind == "gltf":
        return read_gltf(data, src), kind
    raise BakeError("This isn't a model format Digitalis knows. It takes OBJ, PLY, STL, glTF 2.0 and GLB.")


# ════════════════════════════════════════════════════════════════════ geometry
def face_normals(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Return the face normals, not normalised: their length is twice the area."""
    return np.cross(P[T[:, 1]] - P[T[:, 0]], P[T[:, 2]] - P[T[:, 0]])


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n > 1e-30, n, 1.0)


def weld(P: np.ndarray, T: np.ndarray, rel: float = 1e-6):
    """Merge vertices at the same position, to `rel` of the model's size: (P, T, map old -> new)."""
    ext = float(np.ptp(P, axis=0).max()) if len(P) else 1.0
    q = np.round(P / ((ext or 1.0) * rel)).astype(np.int64)
    _, first, inv = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv = inv.ravel()
    return P[first], inv[T], inv


def crease_normals(P: np.ndarray, T: np.ndarray, angle: float = CREASE):
    """Return smooth unit normals for each corner (M,3,3), split where faces meet above `angle`.

    A corner's normal is the area-weighted sum of the faces round its vertex that are within `angle`
    of its own face.
    """
    fn = face_normals(P, T)
    fu = _unit(fn)
    M = len(T)
    cv = T.ravel()
    cf = np.repeat(np.arange(M), 3)
    order = np.argsort(cv, kind="stable")
    v, f = cv[order], cf[order]
    starts = np.flatnonzero(np.r_[True, v[1:] != v[:-1]])
    ends = np.r_[starts[1:], len(v)]
    gend = np.repeat(ends, ends - starts)
    acc = fn[f].copy()
    cos_t = math.cos(math.radians(angle))
    idx = np.arange(len(v))
    active = idx[gend - idx > 1]
    k = 1
    while len(active):
        j = active + k
        keep = j < gend[active]
        active, j = active[keep], j[keep]
        if not len(active):
            break
        same = np.einsum("ij,ij->i", fu[f[active]], fu[f[j]]) > cos_t
        a, b = active[same], j[same]
        acc[a] += fn[f[b]]                       # no index twice in a step, so no add.at
        acc[b] += fn[f[a]]
        k += 1
    out = np.empty_like(acc)
    out[order] = acc
    return _unit(out).reshape(M, 3, 3)


def split_by_normals(P, T, cn, extra: dict | None = None):
    """Make one vertex for each position and normal of a corner: (P', T', N', map new -> old)."""
    M = len(T)
    code = oct_encode(cn.reshape(-1, 3)).astype(np.int64)
    q = (code + 32768) >> 5                          # about 1/1000 of the octahedron counts as one normal
    key = (T.ravel().astype(np.int64) << 22) | (q[:, 0] << 11) | q[:, 1]
    _, first, inv = np.unique(key, return_index=True, return_inverse=True)
    src = T.ravel()[first]
    return P[src], inv.reshape(M, 3), cn.reshape(-1, 3)[first], src


def flat_split(P, T):
    M = len(T)
    fu = _unit(face_normals(P, T))
    src = T.ravel()
    return P[src], np.arange(3 * M).reshape(M, 3), np.repeat(fu, 3, axis=0), src


def oct_encode(n: np.ndarray) -> np.ndarray:
    """Return unit normals as octahedral pairs, snorm16."""
    n = _unit(np.asarray(n, dtype=np.float64))
    s = np.abs(n).sum(1, keepdims=True)
    p = n[:, :2] / np.where(s > 0, s, 1.0)
    neg = n[:, 2] < 0
    sgn = np.where(p >= 0, 1.0, -1.0)
    p[neg] = (1.0 - np.abs(p[neg][:, ::-1])) * sgn[neg]
    return np.clip(np.round(p * 32767), -32767, 32767).astype(np.int16)


def oct_decode(e: np.ndarray) -> np.ndarray:
    p = e.astype(np.float64) / 32767.0
    v = np.stack([p[:, 0], p[:, 1], 1.0 - np.abs(p[:, 0]) - np.abs(p[:, 1])], 1)
    t = np.maximum(-v[:, 2], 0)
    v[:, 0] += np.where(v[:, 0] >= 0, -t, t)
    v[:, 1] += np.where(v[:, 1] >= 0, -t, t)
    return _unit(v)


def cluster(P: np.ndarray, T: np.ndarray, target: int, weights: np.ndarray | None = None):
    """Merge the vertices of each cell of a grid at their mean: (P', T', map old -> new).

    The grid is the finest that leaves at most `target` triangles.
    """
    lo = P.min(0)
    ext = float(np.ptp(P, axis=0).max()) or 1.0

    def run(n: int):
        q = np.clip(((P - lo) / ext * n).astype(np.int64), 0, n)
        key = (q[:, 0] * (n + 1) + q[:, 1]) * (n + 1) + q[:, 2]
        _, inv = np.unique(key, return_inverse=True)
        inv = inv.ravel()
        t = inv[T]
        ok = (t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])
        t = t[ok]
        s = np.sort(t, axis=1)
        _, keep = np.unique(s, axis=0, return_index=True)
        return inv, t[np.sort(keep)]
    lo_n, hi_n = 4, 8
    while True:
        inv, t = run(hi_n)
        if len(t) > target or hi_n > 8192:
            break
        lo_n, hi_n = hi_n, hi_n * 2
    best = None
    while hi_n - lo_n > 1:
        mid = (lo_n + hi_n) // 2
        inv, t = run(mid)
        if len(t) <= target:
            lo_n, best = mid, (inv, t)
        else:
            hi_n = mid
    if best is None:
        best = run(lo_n)
    inv, t = best
    k = int(inv.max()) + 1
    w = np.ones(len(P)) if weights is None else weights
    cnt = np.bincount(inv, weights=w, minlength=k)
    P2 = np.stack([np.bincount(inv, weights=P[:, a] * w, minlength=k) for a in range(3)], 1) / np.maximum(cnt, 1e-12)[:, None]
    used = np.unique(t)
    remap = np.full(k, -1, dtype=np.int64)
    remap[used] = np.arange(len(used))
    return P2[used], remap[t], remap[inv]


def transfer_normals(P: np.ndarray, T: np.ndarray, vmap: np.ndarray, n: int) -> np.ndarray:
    """Return normals for a clustered mesh, weighted by area over the vertices merged into each.

    Computed from the clustered triangles, they would show those triangles' folds as false creases.
    """
    fn = face_normals(P, T)
    vn = np.stack([np.bincount(T.ravel(), weights=np.repeat(fn[:, a], 3), minlength=len(P)) for a in range(3)], 1)
    keep = vmap >= 0
    out = np.stack([np.bincount(vmap[keep], weights=vn[keep, a], minlength=n) for a in range(3)], 1)
    return _unit(out)


def edge_table(P: np.ndarray, T: np.ndarray, Tr: np.ndarray):
    """Return each edge of the welded triangles T once, as (render vertices, angle in degrees).

    The angle is between its two faces. Edges with one face or more than two count as 180.
    Tr has the same faces as T, by render vertex.
    """
    M = len(T)
    fu = _unit(face_normals(P, T))
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    er = np.concatenate([Tr[:, [0, 1]], Tr[:, [1, 2]], Tr[:, [2, 0]]])
    f = np.tile(np.arange(M), 3)
    s = np.sort(e, axis=1)
    key = s[:, 0] * (int(T.max()) + 1) + s[:, 1]
    order = np.argsort(key, kind="stable")
    k = key[order]
    starts = np.flatnonzero(np.r_[True, k[1:] != k[:-1]])
    counts = np.diff(np.r_[starts, len(k)])
    f0 = f[order][starts]
    f1 = f[order][np.minimum(starts + 1, len(k) - 1)]
    cos = np.clip(np.einsum("ij,ij->i", fu[f0], fu[f1]), -1.0, 1.0)
    ang = np.where(counts == 2, np.degrees(np.arccos(cos)), 180.0)
    return er[order][starts], ang


def vertex_curvature(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Return 0 where the surface round a vertex is flat, up to 1 where its faces turn every way."""
    fn = face_normals(P, T)
    area = np.linalg.norm(fn, axis=1)
    n = len(P)
    s = np.stack([np.bincount(T.ravel(), weights=np.repeat(fn[:, a], 3), minlength=n) for a in range(3)], 1)
    tot = np.bincount(T.ravel(), weights=np.repeat(area, 3), minlength=n)
    return 1.0 - np.linalg.norm(s, axis=1) / np.maximum(tot, 1e-30)


def surface_samples(P, T, N, count: int, rng: np.random.Generator, bary_out: bool = False):
    """Return points on the triangles, spread by area, with interpolated normals.

    They are shuffled, so that any first N of them are spread evenly too. With bary_out, also return
    each point's corners and their weights.
    """
    fn = face_normals(P, T)
    area = np.linalg.norm(fn, axis=1)
    cum = np.cumsum(area)
    total = float(cum[-1])
    u = (np.arange(count) + rng.random(count)) / count * total
    face = np.minimum(np.searchsorted(cum, u, side="right"), len(T) - 1)
    r1, r2 = rng.random(count), rng.random(count)
    s1 = np.sqrt(r1)
    b = np.stack([1 - s1, s1 * (1 - r2), s1 * r2], 1)
    tri = T[face]
    pos = np.einsum("ij,ijk->ik", b, P[tri])
    nrm = _unit(np.einsum("ij,ijk->ik", b, N[tri]))
    perm = rng.permutation(count)
    if bary_out:
        return pos[perm], nrm[perm], tri[perm], b[perm]
    return pos[perm], nrm[perm]


def points_of_interest(P, T, samples: np.ndarray, rng: np.random.Generator) -> list[list[float]]:
    """Return up to 12 points: the ends of the 3 main axes, then the most curved parts."""
    pts = samples[:20000]
    c = pts.mean(0)
    cov = np.cov((pts - c).T)
    _, vecs = np.linalg.eigh(cov)
    out = []
    for a in range(3)[::-1]:
        ax = vecs[:, a]
        if ax[np.argmax(np.abs(ax))] < 0:
            ax = -ax
        proj = (pts - c) @ ax
        out += [pts[int(np.argmax(proj))], pts[int(np.argmin(proj))]]
    curv = vertex_curvature(P, T)
    if len(P) >= 12:
        k = max(12, int(len(P) * 0.04))
        hot = np.argsort(-curv, kind="stable")[:k]
        H = P[hot]
        centres = [H[0]]
        d = np.linalg.norm(H - H[0], axis=1)
        for _ in range(5):                               # start from points far apart
            i = int(np.argmax(d))
            if d[i] < 0.15:
                break
            centres.append(H[i])
            d = np.minimum(d, np.linalg.norm(H - H[i], axis=1))
        C = np.array(centres)
        for _ in range(12):                              # k-means
            lab = np.argmin(((H[:, None, :] - C[None]) ** 2).sum(2), 1)
            C = np.array([H[lab == j].mean(0) if np.any(lab == j) else C[j] for j in range(len(C))])
        for cc in C:                                     # snapped to the surface
            out.append(H[int(np.argmin(((H - cc) ** 2).sum(1)))])
    res: list[np.ndarray] = []
    for p in out:
        if all(np.linalg.norm(p - q) > 0.08 for q in res):
            res.append(p)
    return [[round(float(x), 5) for x in p] for p in res[:12]]


UP_ROT = {"y": np.eye(3),
          "z": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64),     # +Z up -> +Y
          "-z": np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=np.float64),
          "x": np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], dtype=np.float64),
          "-y": np.array([[1, 0, 0], [0, -1, 0], [0, 0, -1]], dtype=np.float64)}


# ════════════════════════════════════════════════════════════════════ the bake
def bake(src: Path, dst: Path, up: str = "auto", max_tris: int = LOD0_TRIS, samples: int = SAMPLES,
         progress=None) -> dict:
    """Read src, write dst in one step and return its header. Raise BakeError on a bad model."""
    src, dst = Path(src), Path(dst)
    _progress(progress, 0.02, "read")
    raw = src.read_bytes() if src.is_file() else b""
    mesh, kind = read_any(src)
    meta = {"file": src.name, "format": kind, "bytes": len(raw), "sha1": hashlib.sha1(raw).hexdigest()}
    if up == "auto":
        up = {"stl": "z"}.get(kind, "y")
    return bake_mesh(mesh, dst, meta, up, max_tris, samples, progress, name=src.stem)


def bake_mesh(mesh: Mesh, dst: Path, meta: dict, up: str = "y", max_tris: int = LOD0_TRIS,
              samples: int = SAMPLES, progress=None, name: str = "") -> dict:
    if up not in UP_ROT:
        raise BakeError(f"up must be one of {', '.join(UP_ROT)}")
    P, T = mesh.pos, mesh.tris
    if not len(T):
        raise BakeError("This model has no triangles, so there's nothing to draw.")
    if not np.all(np.isfinite(P)):
        raise BakeError("A vertex in this model has a position that isn't a finite number.")
    _progress(progress, 0.15, "normalise")
    R = UP_ROT[up]
    skin = mesh.skin
    if skin is not None:
        # Pose it at rest. The bounds cover all its animations, sampled about 24 times each.
        rest = _skin_points(P, mesh.joints, mesh.weights, skin["rest"])
        allp = [rest] + [_skin_points(P, mesh.joints, mesh.weights, a["mats"][f])
                         for a in skin["anims"] for f in range(0, a["frames"], max(1, a["frames"] // 24))]
        stack = np.concatenate(allp) @ R.T
        P_bind = P
        P = rest
    else:
        stack = None
    P = P @ R.T
    nrm = None if mesh.nrm is None else _unit(mesh.nrm @ R.T)
    box = stack if stack is not None else P
    lo, hi = box.min(0), box.max(0)
    centre = (lo + hi) / 2
    radius = float(np.linalg.norm(box - centre, axis=1).max()) or 1.0
    scale = 1.0 / radius
    P = (P - centre) * scale
    bbox = [((lo - centre) * scale).tolist(), ((hi - centre) * scale).tolist()]
    tris_src = len(T)

    # Tt has the triangles by welded position, Tr by render vertex, which keeps its own normal and
    # colour. Both have the same faces in the same order.
    _progress(progress, 0.25, "weld")
    Pw, Tt, vmap = weld(P, T)
    keep_faces = _clean_mask(Pw, Tt)
    Tt, Tr = Tt[keep_faces], T[keep_faces]
    if not len(Tt):
        raise BakeError("No triangle in this model has any area, so there's nothing to draw.")
    notes = []
    flat = False
    lod0_from = "file"
    if len(Tt) > max_tris:
        _progress(progress, 0.3, "decimate")
        P0, T0, vmap0 = cluster(Pw, Tt, max_tris)
        notes.append(f"{len(Tt):,} triangles reduced to {len(T0):,} (vertex clustering: finer is below a pixel "
                     f"on screen)".replace(",", " "))
        V0, I0, N0, src0 = P0, T0, transfer_normals(Pw, Tt, vmap0, len(P0)), np.arange(len(P0))
        C0 = None
        J0 = W0 = None
        lod0_from = "clustered"
    else:
        if nrm is not None:
            V0, I0, N0, src0 = _compact(P, Tr, _unit(nrm))
            normals = "file"
        elif len(Tt) < FLAT_BELOW:
            V0, I0, N0, src0 = flat_split(P, Tr)
            flat, normals = True, "flat"
        else:
            cn = crease_normals(Pw, Tt)
            V0, I0, N0, srcw = split_by_normals(Pw, Tt, cn)
            # Take colours and joints from the first original vertex at each position.
            first = np.full(len(Pw), -1, dtype=np.int64)
            first[vmap[::-1]] = np.arange(len(vmap))[::-1]
            src0 = first[srcw]
            normals = "smooth"
        C0 = None if mesh.col is None else mesh.col[src0]
        J0 = None if mesh.joints is None else mesh.joints[src0]
        W0 = None if mesh.weights is None else mesh.weights[src0]
        lod0_from = normals
    _progress(progress, 0.45, "lod1")
    if len(I0) > LOD1_TRIS:
        P1w, T1w, vmap1 = cluster(Pw, Tt, LOD1_TRIS)
        notes.append(f"lod1 {len(T1w):,} triangles".replace(",", " "))
        V1, I1, N1 = P1w, T1w, transfer_normals(Pw, Tt, vmap1, len(P1w))
        same1 = False
        topo1 = (P1w, T1w)
    else:
        V1, I1, N1 = V0, I0, N0
        same1 = True
        # The welded triangles of lod0, in the same order as its render triangles.
        topo1 = (Pw, Tt) if lod0_from != "clustered" else (P0, T0)
    # Sort for drawing. The welded triangles keep lod1's order: edge_table() needs both alike.
    if same1:
        fo, vo, I0 = cache_order(V0, I0)
        V0, N0, C0, J0, W0, src0 = (_take(a, vo) for a in (V0, N0, C0, J0, W0, src0))
        topo1 = (topo1[0], topo1[1][fo])
        V1, I1, N1 = V0, I0, N0
    else:
        _fo, vo, I0 = cache_order(V0, I0)
        V0, N0, C0, J0, W0, src0 = (_take(a, vo) for a in (V0, N0, C0, J0, W0, src0))
        fo1, vo1, I1 = cache_order(V1, I1)
        V1, N1 = V1[vo1], N1[vo1]
        topo1 = (topo1[0], topo1[1][fo1])
    _progress(progress, 0.55, "edges")
    E, ang = edge_table(topo1[0], topo1[1], I1)
    order = np.argsort(-ang, kind="stable")
    E, ang = E[order][:MAX_EDGES], ang[order][:MAX_EDGES]
    edge_at = {str(a): int(np.count_nonzero(ang > a)) for a in EDGE_STEPS}
    edge_at["0"] = int(len(E))
    _progress(progress, 0.7, "samples")
    rng = np.random.default_rng(int(meta.get("sha1", "0")[:8] or "0", 16) ^ 0x5EED)
    sk = skin is not None and J0 is not None
    if sk:
        S, SN, stri, sbary = surface_samples(V0, I0, N0, samples, rng, bary_out=True)
        near = stri[np.arange(len(stri)), np.argmax(sbary, 1)]
        SJ, SW = J0[near], W0[near]
    else:
        S, SN = surface_samples(V0, I0, N0, samples, rng)
    _progress(progress, 0.85, "pois")
    pois = points_of_interest(topo1[0], topo1[1], S, rng)

    chunks = [("lod0.pos", V0.astype("<f4"), "f32", 3), ("lod0.nrm", oct_encode(N0).astype("<i2"), "i16", 2),
              ("lod0.idx", I0.astype("<u4"), "u32", 3)]
    if C0 is not None:
        chunks.append(("lod0.col", C0.astype(np.uint8), "u8", 4))
    if not same1:
        chunks += [("lod1.pos", V1.astype("<f4"), "f32", 3), ("lod1.nrm", oct_encode(N1).astype("<i2"), "i16", 2),
                   ("lod1.idx", I1.astype("<u4"), "u32", 3)]
    chunks += [("edges", E.astype("<u4"), "u32", 2), ("samples.pos", S.astype("<f4"), "f32", 3),
               ("samples.nrm", oct_encode(SN).astype("<i2"), "i16", 2)]
    header = {
        "dgmesh": FORMAT, "name": name, "source": meta, "up": up, "format": meta.get("format", ""),
        "centre": [round(float(x), 9) for x in centre], "scale": float(np.float32(scale)), "radius": 1.0,
        "bbox": [[round(float(x), 6) for x in v] for v in bbox],
        "tris_src": int(tris_src),
        "lod0": {"verts": int(len(V0)), "tris": int(len(I0)), "normals": lod0_from, "flat": flat,
                 "colour": C0 is not None},
        "lod1": {"verts": int(len(V1)), "tris": int(len(I1)), "same": same1},
        "edges": {"count": int(len(E)), "at": edge_at},
        "samples": int(len(S)), "pois": pois, "notes": notes,
        # The same again at the top level, for library.py's index (_import_model).
        "tris": int(len(I0)), "verts": int(len(V0)), "lod0_tris": int(len(I0)), "lod1_tris": int(len(I1)),
        "source_tris": int(tris_src),
    }
    if sk:
        # Joint matrices for the normalised model: N x (global x inverse bind) x N^-1.
        Nm = np.eye(4)
        Nm[:3, :3] = R * scale
        Nm[:3, 3] = -centre * scale
        Ninv = np.linalg.inv(Nm)
        # The shader skins from the bind pose, but P is posed at rest. Store the bind positions.
        bind = (((P_bind @ R.T) - centre) * scale)
        bindV0 = bind[src0] if lod0_from != "clustered" else V0
        chunks[0] = ("lod0.pos", bindV0.astype("<f4"), "f32", 3)
        jw = _pack_weights(J0, W0)
        chunks += [("lod0.jnt", jw[0], "u8", 4), ("lod0.wgt", jw[1], "u8", 4)]
        sjw = _pack_weights(SJ, SW)
        # A sample takes the joints of its nearest corner, and goes back to the bind pose with them.
        chunks += [("samples.jnt", sjw[0], "u8", 4), ("samples.wgt", sjw[1], "u8", 4)]
        bind_nrm = _skin_normals_back(N0, J0, W0, skin["rest"], R)
        chunks[1] = ("lod0.nrm", oct_encode(bind_nrm).astype("<i2"), "i16", 2)
        S_bind = _unskin(S, SJ, SW, skin["rest"], Nm, Ninv)
        SN_bind = _skin_normals_back(SN, SJ, SW, skin["rest"], R)
        chunks = [c if c[0] != "samples.pos" else ("samples.pos", S_bind.astype("<f4"), "f32", 3) for c in chunks]
        chunks = [c if c[0] != "samples.nrm" else ("samples.nrm", oct_encode(SN_bind).astype("<i2"), "i16", 2) for c in chunks]
        anims = []
        for a in skin["anims"]:
            m = np.einsum("ij,fkjl,lm->fkim", Nm, a["mats"], Ninv)
            name_a = a["name"]
            chunks.append((f"anim.{len(anims)}", m[:, :, :3, :].astype("<f4").reshape(a["frames"], -1), "f32",
                           skin["joints"] * 12))
            anims.append({"name": name_a, "frames": a["frames"], "dur": a["dur"], "fps": ANIM_FPS})
        header["skin"] = {"joints": skin["joints"], "anims": anims,
                          "rest": [round(float(x), 7) for x in
                                   np.einsum("ij,kjl,lm->kim", Nm, skin["rest"], Ninv)[:, :3, :].ravel()]}
        if lod0_from == "clustered" or not same1:
            header["skin"]["lod1"] = False              # lod1 isn't animated
    _progress(progress, 0.95, "write")
    # Of a skeleton with an odd number in it, or of positions near the largest that a float holds.
    if not all(np.isfinite(a).all() for _name, a, kind, _comps in chunks if kind == "f32"):
        raise BakeError("This model has numbers in it that are no position: not finite, or far too large.")
    header["chunks"] = write_dgmesh(dst, header, chunks)
    _progress(progress, 1.0, "done")
    return header


def _clean_mask(P: np.ndarray, T: np.ndarray) -> np.ndarray:
    """Return a mask of the faces to keep: with an area, and no duplicate of either winding."""
    ok = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])
    ext = float(np.ptp(P, axis=0).max()) or 1.0
    area = np.linalg.norm(face_normals(P, T), axis=1)
    ok &= area > (ext * 1e-9) ** 2
    idx = np.flatnonzero(ok)
    s = np.sort(T[idx], axis=1)
    _, keep = np.unique(s, axis=0, return_index=True)
    mask = np.zeros(len(T), dtype=bool)
    mask[idx[keep]] = True
    return mask


def _compact(P, T, N):
    """Keep only the vertices that faces use."""
    used, inv = np.unique(T.ravel(), return_inverse=True)
    return P[used], inv.reshape(-1, 3), N[used], used


def _skin_points(P, J, W, mats) -> np.ndarray:
    w = W / np.maximum(W.sum(1, keepdims=True), 1e-12)
    M = np.einsum("vk,vkij->vij", w, mats[np.clip(J, 0, len(mats) - 1)])
    return np.einsum("vij,vj->vi", M[:, :3, :3], P) + M[:, :3, 3]


def _skin_normals_back(N, J, W, rest, R):
    """Turn normals of the rest pose back to the bind pose. The shader skins them forward again."""
    w = W / np.maximum(W.sum(1, keepdims=True), 1e-12)
    M = np.einsum("vk,vkij->vij", w, rest[np.clip(J, 0, len(rest) - 1)])[:, :3, :3]
    # In the normalised space the skin matrix is R M R^T. It is nearly a rotation, so its transpose
    # undoes it: the bind normal is R M^T R^T n.
    nb = np.einsum("vji,vj->vi", M, N @ R) @ R.T
    return _unit(nb)


def _unskin(S, J, W, rest, Nm, Ninv):
    """Return sample positions of the rest pose (normalised units) in the bind pose."""
    w = W / np.maximum(W.sum(1, keepdims=True), 1e-12)
    M = np.einsum("vk,vkij->vij", w, rest[np.clip(J, 0, len(rest) - 1)])
    Mn = np.einsum("ij,vjk,kl->vil", Nm, M, Ninv)
    inv = np.linalg.inv(Mn)
    return np.einsum("vij,vj->vi", inv[:, :3, :3], S) + inv[:, :3, 3]


def _pack_weights(J, W):
    w = np.clip(W, 0, None)
    w = w / np.maximum(w.sum(1, keepdims=True), 1e-12)
    q = np.round(w * 255).astype(np.int64)
    q[:, 0] += 255 - q.sum(1)                        # the four must add up to 255
    return np.clip(J, 0, 255).astype(np.uint8), np.clip(q, 0, 255).astype(np.uint8)


def _spread10(x: np.ndarray) -> np.ndarray:
    x = x & 0x3FF
    x = (x | (x << 16)) & 0x030000FF
    x = (x | (x << 8)) & 0x0300F00F
    x = (x | (x << 4)) & 0x030C30C3
    return (x | (x << 2)) & 0x09249249


def cache_order(V: np.ndarray, I: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return a draw order: (face order, vertex order, the new triangles).

    Triangles are sorted by the Morton code of their centres, and vertices by first use. The GPU's
    vertex cache then hits more often: 0.73 vertices shaded for a triangle of a scan, not 1.27.
    """
    if len(I) < 2:
        return np.arange(len(I)), np.arange(len(V)), I
    c = V[I].mean(1)
    lo = c.min(0)
    q = ((c - lo) / (float(np.ptp(c, axis=0).max()) or 1.0) * 1023).astype(np.int64)
    code = _spread10(q[:, 0]) | (_spread10(q[:, 1]) << 1) | (_spread10(q[:, 2]) << 2)
    fo = np.argsort(code, kind="stable")
    flat = I[fo].ravel()
    used, first = np.unique(flat, return_index=True)
    vo = used[np.argsort(first, kind="stable")]
    remap = np.full(len(V), -1, dtype=np.int64)
    remap[vo] = np.arange(len(vo))
    return fo, vo, remap[I[fo]]


def _take(a, order):
    return None if a is None else a[order]


def write_dgmesh(dst: Path, header: dict, chunks: list) -> dict:
    """Write the file in one step and return its chunk table."""
    blobs = [(n, np.ascontiguousarray(a).tobytes(), t, c) for n, a, t, c in chunks]
    hlen = 0
    for _ in range(8):                                   # the offsets depend on the header's length
        off = _align(8 + 4 + hlen)
        table = {}
        for n, b, t, c in blobs:
            table[n] = [off, len(b), t, c]
            off = _align(off + len(b))
        header["chunks"] = table
        hj = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
        if len(hj) == hlen:
            break
        hlen = len(hj)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(f".{dst.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(MAGIC + struct.pack("<I", len(hj)) + hj)
            for n, b, _t, _c in blobs:
                f.write(b"\0" * (table[n][0] - f.tell()))
                f.write(b)
        os.replace(tmp, dst)
    finally:
        if tmp.exists():
            tmp.unlink()
    return table


def _align(n: int, a: int = 16) -> int:
    return (n + a - 1) // a * a


def read_dgmesh(path: Path) -> tuple[dict, dict]:
    """Return (header, {chunk: numpy array}) for the tests. The wallpaper uses mesh.Dgmesh."""
    data = Path(path).read_bytes()
    if data[:8] != MAGIC:
        raise BakeError("not a .dgmesh file")
    hlen = struct.unpack_from("<I", data, 8)[0]
    header = json.loads(data[12:12 + hlen])
    dt = {"f32": "<f4", "i16": "<i2", "u32": "<u4", "u8": "u1", "u16": "<u2"}
    arrays = {n: np.frombuffer(data, dtype=dt[t], count=b // np.dtype(dt[t]).itemsize, offset=o).reshape(-1, c)
              for n, (o, b, t, c) in header["chunks"].items()}
    return header, arrays


# ════════════════════════════════════════════════════════════════════ built-in models
# Newell's teapot (1975, public domain) as GLUT draws it: 10 bicubic patches over 127 control
# points, Z up. TEAPOT_FOLD says how often each is mirrored: 4 for a quarter of the pot, 2 for a
# half (handle and spout, mirrored in y).
TEAPOT_PATCHES = (
    (102, 103, 104, 105, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15),
    (12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27),
    (24, 25, 26, 27, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40),
    (96, 96, 96, 96, 97, 98, 99, 100, 101, 101, 101, 101, 0, 1, 2, 3),
    (0, 1, 2, 3, 106, 107, 108, 109, 110, 111, 112, 113, 114, 115, 116, 117),
    (118, 118, 118, 118, 124, 122, 119, 121, 123, 126, 125, 120, 40, 39, 38, 37),
    (41, 42, 43, 44, 45, 46, 47, 48, 49, 50, 51, 52, 53, 54, 55, 56),
    (53, 54, 55, 56, 57, 58, 59, 60, 61, 62, 63, 64, 28, 65, 66, 67),
    (68, 69, 70, 71, 72, 73, 74, 75, 76, 77, 78, 79, 80, 81, 82, 83),
    (80, 81, 82, 83, 84, 85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95),
)
TEAPOT_FOLD = (4, 4, 4, 4, 4, 4, 2, 2, 2, 2)
TEAPOT_POINTS = (
    (0.2, 0, 2.7), (0.2, -0.112, 2.7), (0.112, -0.2, 2.7), (0, -0.2, 2.7), (1.3375, 0, 2.53125),
    (1.3375, -0.749, 2.53125), (0.749, -1.3375, 2.53125), (0, -1.3375, 2.53125), (1.4375, 0, 2.53125),
    (1.4375, -0.805, 2.53125), (0.805, -1.4375, 2.53125), (0, -1.4375, 2.53125), (1.5, 0, 2.4),
    (1.5, -0.84, 2.4), (0.84, -1.5, 2.4), (0, -1.5, 2.4), (1.75, 0, 1.875), (1.75, -0.98, 1.875),
    (0.98, -1.75, 1.875), (0, -1.75, 1.875), (2, 0, 1.35), (2, -1.12, 1.35), (1.12, -2, 1.35),
    (0, -2, 1.35), (2, 0, 0.9), (2, -1.12, 0.9), (1.12, -2, 0.9), (0, -2, 0.9), (-2, 0, 0.9),
    (2, 0, 0.45), (2, -1.12, 0.45), (1.12, -2, 0.45), (0, -2, 0.45), (1.5, 0, 0.225),
    (1.5, -0.84, 0.225), (0.84, -1.5, 0.225), (0, -1.5, 0.225), (1.5, 0, 0.15), (1.5, -0.84, 0.15),
    (0.84, -1.5, 0.15), (0, -1.5, 0.15), (-1.6, 0, 2.025), (-1.6, -0.3, 2.025), (-1.5, -0.3, 2.25),
    (-1.5, 0, 2.25), (-2.3, 0, 2.025), (-2.3, -0.3, 2.025), (-2.5, -0.3, 2.25), (-2.5, 0, 2.25),
    (-2.7, 0, 2.025), (-2.7, -0.3, 2.025), (-3, -0.3, 2.25), (-3, 0, 2.25), (-2.7, 0, 1.8),
    (-2.7, -0.3, 1.8), (-3, -0.3, 1.8), (-3, 0, 1.8), (-2.7, 0, 1.575), (-2.7, -0.3, 1.575),
    (-3, -0.3, 1.35), (-3, 0, 1.35), (-2.5, 0, 1.125), (-2.5, -0.3, 1.125), (-2.65, -0.3, 0.9375),
    (-2.65, 0, 0.9375), (-2, -0.3, 0.9), (-1.9, -0.3, 0.6), (-1.9, 0, 0.6), (1.7, 0, 1.425),
    (1.7, -0.66, 1.425), (1.7, -0.66, 0.6), (1.7, 0, 0.6), (2.6, 0, 1.425), (2.6, -0.66, 1.425),
    (3.1, -0.66, 0.825), (3.1, 0, 0.825), (2.3, 0, 2.1), (2.3, -0.25, 2.1), (2.4, -0.25, 2.025),
    (2.4, 0, 2.025), (2.7, 0, 2.4), (2.7, -0.25, 2.4), (3.3, -0.25, 2.4), (3.3, 0, 2.4), (2.8, 0, 2.475),
    (2.8, -0.25, 2.475), (3.525, -0.25, 2.49375), (3.525, 0, 2.49375), (2.9, 0, 2.475),
    (2.9, -0.15, 2.475), (3.45, -0.15, 2.5125), (3.45, 0, 2.5125), (2.8, 0, 2.4), (2.8, -0.15, 2.4),
    (3.2, -0.15, 2.4), (3.2, 0, 2.4), (0, 0, 3.15), (0.8, 0, 3.15), (0.8, -0.45, 3.15),
    (0.45, -0.8, 3.15), (0, -0.8, 3.15), (0, 0, 2.85), (1.4, 0, 2.4), (1.4, -0.784, 2.4),
    (0.784, -1.4, 2.4), (0, -1.4, 2.4), (0.4, 0, 2.55), (0.4, -0.224, 2.55), (0.224, -0.4, 2.55),
    (0, -0.4, 2.55), (1.3, 0, 2.55), (1.3, -0.728, 2.55), (0.728, -1.3, 2.55), (0, -1.3, 2.55),
    (1.3, 0, 2.4), (1.3, -0.728, 2.4), (0.728, -1.3, 2.4), (0, -1.3, 2.4), (0, 0, 0),
    (1.425, -0.798, 0), (1.5, 0, 0.075), (1.425, 0, 0), (0.798, -1.425, 0), (0, -1.5, 0.075),
    (0, -1.425, 0), (1.5, -0.84, 0.075), (0.84, -1.5, 0.075),
)


def _grid_tris(nu: int, nv: int, base: int = 0, flip: bool = False) -> np.ndarray:
    i, j = np.meshgrid(np.arange(nu - 1), np.arange(nv - 1), indexing="ij")
    a = (i * nv + j).ravel() + base
    b, c, d = a + nv, a + nv + 1, a + 1
    t = np.concatenate([np.stack([a, b, c], 1), np.stack([a, c, d], 1)])
    return t[:, ::-1] if flip else t


def builtin_teapot(res: int = 24) -> Mesh:
    cp = np.array(TEAPOT_POINTS, dtype=np.float64)
    u = np.linspace(0, 1, res)
    Bm = np.stack([(1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u * u * (1 - u), u ** 3], 1)   # (res, 4)
    P, T = [], []
    base = 0
    for patch, fold in zip(TEAPOT_PATCHES, TEAPOT_FOLD):
        G = cp[list(patch)].reshape(4, 4, 3)
        S = np.einsum("ui,ijk,vj->uvk", Bm, G, Bm)          # (res, res, 3)
        signs = [(1, 1), (-1, 1), (1, -1), (-1, -1)] if fold == 4 else [(1, 1), (1, -1)]
        for sx, sy in signs:
            Q = S * np.array([sx, sy, 1.0])
            P.append(Q.reshape(-1, 3))
            T.append(_grid_tris(res, res, base, flip=(sx * sy) < 0))
            base += res * res
    m = Mesh(np.concatenate(P), np.concatenate(T))
    # GLUT's patches face inward, so turn them. The edges and the sensor read the winding.
    m.tris = m.tris[:, ::-1]
    return m


def builtin_knot(p: int = 3, q: int = 5, segs: int = 720, sides: int = 40) -> Mesh:
    """Return a tube along a (p, q) torus knot, with a frame that doesn't kink."""
    t = np.linspace(0, math.tau, segs, endpoint=False)
    r = 2.0 + np.cos(q * t)
    C = np.stack([r * np.cos(p * t), 0.9 * np.sin(q * t), r * np.sin(p * t)], 1)
    Tg = _unit(np.roll(C, -1, 0) - np.roll(C, 1, 0))
    n = np.cross(Tg[0], [0.0, 1.0, 0.0])
    n = n / np.linalg.norm(n)
    Ns = np.empty_like(C)
    for i in range(segs):                                # parallel transport
        n = n - Tg[i] * np.dot(n, Tg[i])
        n = n / np.linalg.norm(n)
        Ns[i] = n
    # Close the loop: spread the twist that is left over all of it.
    end = Ns[-1] - Tg[0] * np.dot(Ns[-1], Tg[0])
    twist = math.atan2(np.dot(np.cross(_unit(end[None])[0], Ns[0]), Tg[0]), np.dot(_unit(end[None])[0], Ns[0]))
    Bs = np.cross(Tg, Ns)
    a = np.linspace(0, math.tau, sides, endpoint=False)
    ang = a[None, :] + (twist * np.arange(segs) / segs)[:, None]
    rad = 0.42
    off = np.cos(ang)[..., None] * Ns[:, None, :] + np.sin(ang)[..., None] * Bs[:, None, :]
    P = (C[:, None, :] + rad * off).reshape(-1, 3)
    N = off.reshape(-1, 3)
    i, j = np.meshgrid(np.arange(segs), np.arange(sides), indexing="ij")
    a0 = (i * sides + j).ravel()
    a1 = (((i + 1) % segs) * sides + j).ravel()
    a2 = (((i + 1) % segs) * sides + (j + 1) % sides).ravel()
    a3 = (i * sides + (j + 1) % sides).ravel()
    T = np.concatenate([np.stack([a0, a2, a1], 1), np.stack([a0, a3, a2], 1)])
    return Mesh(P, T, N)


def _value_noise(x, y, seed):
    xi, yi = np.floor(x), np.floor(y)
    fx, fy = x - xi, y - yi

    def h(a, b):
        v = np.sin(a * 127.1 + b * 311.7 + seed * 74.7) * 43758.5453
        return v - np.floor(v)
    ux, uy = fx * fx * (3 - 2 * fx), fy * fy * (3 - 2 * fy)
    a, b = h(xi, yi), h(xi + 1, yi)
    c, d = h(xi, yi + 1), h(xi + 1, yi + 1)
    return a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy


def builtin_terrain(n: int = 220) -> Mesh:
    """Return a tile of ridged noise terrain with walls down to a flat base."""
    g = np.linspace(-1.0, 1.0, n)
    X, Z = np.meshgrid(g, g, indexing="ij")
    H = np.zeros_like(X)
    amp, freq = 0.5, 1.6
    for o in range(6):
        v = _value_noise(X * freq + 3.1, Z * freq - 1.7, o * 1.3)
        ridge = 1.0 - np.abs(v * 2 - 1)
        H += amp * (ridge ** 2 if o < 3 else v)
        amp *= 0.5
        freq *= 2.03
    H = (H - H.min()) / (np.ptp(H) or 1.0)
    H = 0.08 + 0.42 * H ** 1.6
    top = np.stack([X, H, Z], -1).reshape(-1, 3)
    T = [_grid_tris(n, n)[:, ::-1]]
    P = [top]
    base = len(top)
    # Four walls, from the edge of the tile down to y = 0.
    edges = [np.arange(n) * n, (n - 1) * n + np.arange(n), np.arange(n), np.arange(n) * n + n - 1]
    for k, e in enumerate(edges):
        upper = top[e]
        lower = upper.copy()
        lower[:, 1] = 0.0
        P.append(np.concatenate([upper, lower]))
        a = np.arange(n - 1) + base
        tri = np.concatenate([np.stack([a, a + 1, a + n], 1), np.stack([a + 1, a + n + 1, a + n], 1)])
        T.append(tri if k in (1, 2) else tri[:, ::-1])
        base += 2 * n
    corners = np.array([[-1, 0, -1], [1, 0, -1], [1, 0, 1], [-1, 0, 1]], dtype=np.float64)
    P.append(corners)
    T.append(np.array([[base, base + 1, base + 2], [base, base + 2, base + 3]]))
    return Mesh(np.concatenate(P), np.concatenate(T))


def bake_builtin(name: str, dst: Path, progress=None) -> dict:
    if name not in BUILTINS:
        raise BakeError(f"no built-in model {name!r} (there are {', '.join(BUILTINS)})")
    _progress(progress, 0.05, "generate")
    mesh = {"knot": builtin_knot, "teapot": builtin_teapot, "terrain": builtin_terrain}[name]()
    up = "z" if name == "teapot" else "y"
    meta = {"file": f"built-in:{name}", "format": "builtin", "bytes": 0,
            "sha1": hashlib.sha1(f"digitalis-builtin-{name}-1".encode()).hexdigest()}
    return bake_mesh(mesh, Path(dst), meta, up, progress=progress, name=name)


# ════════════════════════════════════════════════════════════════════ CLI
def _limits() -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))
        soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        resource.setrlimit(resource.RLIMIT_CPU, (180, hard if hard != resource.RLIM_INFINITY and hard < 180 else 180))
    except (ImportError, ValueError, OSError):
        pass


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="meshbake", description="Bake a 3D model for the Digitalis wallpaper.")
    ap.add_argument("src", nargs="?", help="model file (OBJ, PLY, STL, glTF/GLB)")
    ap.add_argument("dst", nargs="?", help="output .dgmesh")
    ap.add_argument("--builtin", choices=BUILTINS)
    ap.add_argument("--up", default="auto", choices=("auto", *UP_ROT))
    ap.add_argument("--max-tris", type=int, default=LOD0_TRIS)
    ap.add_argument("--samples", type=int, default=SAMPLES)
    args = ap.parse_args(argv)
    _limits()

    def say(f: float, stage: str) -> None:
        print(f"p {f:.2f} {stage}", flush=True)
    try:
        if args.builtin:
            dst = args.dst or args.src
            if not dst:
                raise BakeError("--builtin needs a DST")
            header = bake_builtin(args.builtin, Path(dst), say)
        else:
            if not args.src or not args.dst:
                raise BakeError("usage: meshbake SRC DST [--up y|z|-z|x] [--max-tris N]")
            header = bake(Path(args.src), Path(args.dst), args.up, max(1000, args.max_tris),
                          max(1000, min(SAMPLES, args.samples)), say)
    except BakeError as e:
        print(json.dumps({"error": str(e)}), flush=True)
        return 1
    except OSError as e:                                # the model, its .bin, or a full disk
        what = Path(str(e.filename)).name if e.filename else "the model"
        print(json.dumps({"error": f"Digitalis can't read or write {what}: {e.strerror or e}"}), flush=True)
        return 1
    except MemoryError:
        print(json.dumps({"error": "This model needs more memory than an import is given. A simpler export of it may fit."}), flush=True)
        return 1
    except (ArithmeticError, AttributeError, LookupError, RecursionError, TypeError, ValueError, struct.error,
            np.linalg.LinAlgError):
        print(json.dumps({"error": "Digitalis couldn't make sense of this file. It may be damaged."}), flush=True)
        return 1
    print(json.dumps(header, sort_keys=True, separators=(",", ":")), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
