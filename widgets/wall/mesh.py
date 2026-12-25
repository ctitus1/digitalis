"""3D models as wallpaper sources: a model's file, camera, clocks and GL.

MeshSource, one for the process and without GL, maps the .dgmesh that meshbake.py made and keeps the
clocks of the camera rig, the animation and the virtual LiDAR. MeshGL, one for each screen, uploads
the file and draws. The screen's context must be current for every call of MeshGL.

  G-buffer  normal and depth, light, rim and height, at the look's working size
  shade     the G-buffer in the palette's colours, as the working image (uSrc) that image looks read
  sensor    a cube map of what the LiDAR beside the model sees, which SCAN's points read
  draw()    the model itself in a look's own passes: mesh, xray, edges, samples, shards or sensor

Units: the model's own space, centred, radius 1, Y up, with the floor at uFloor. A look's vertex
shader gets aPos (vec3) and aNrm (vec2, for octDecode) already posed: one transform feedback pass a
frame skins the model for all of them.

The file is uploaded in pieces of CHUNK bytes a frame, so that a large model never stalls one.
No numpy here: docs/decisions/0011-gl-for-the-wallpaper.md.
"""
from __future__ import annotations

import copy
import ctypes
import itertools
import json
import math
import mmap
import os
import struct
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from OpenGL import GL

import rigs
from gl import gl_int

HERE = Path(__file__).resolve().parent
HOME = Path.home()
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "digitalis" / "wall"
MAGIC = b"DGMESH1\0"
DGMESH = 2                       # the header's "dgmesh"; meshbake.py's FORMAT
BUILTINS = ("knot", "teapot", "terrain")
CHUNK = 4 << 20                  # bytes uploaded in one frame at most
CUBE = 512                       # the side of the sensor's cube faces in pixels
CUBE_HZ = 30.0                   # draws of the sensor's view in a second at most
SENSOR_R = 1.75                  # the LiDAR's distance from the model's centre
AZIMUTHS = 1800                  # as the city scene's sensor
MAX_JOINTS = 64

# Attribute locations in a look's vertex shader. Only the skinning pass reads A_JNT and A_WGT.
A_POS, A_NRM, A_COL, A_JNT, A_WGT = 0, 1, 2, 3, 4
U_GBUF, U_GAUX, U_CUBE = 8, 9, 14


def log(msg: str) -> None:
    print(f"wall: mesh: {msg}", file=sys.stderr, flush=True)


# ═══════════════════════════════════════════════════════════════════════════ the file
class Dgmesh:
    """A .dgmesh mapped into memory: its header, and its chunks by name as slices to upload.

    The mapping is copy-on-write because ctypes refuses views of a read-only one.
    """

    TYPES = {"f32": 4, "i16": 2, "u32": 4, "u8": 1, "u16": 2}

    def __init__(self, path: Path):
        self.path = Path(path)
        with open(self.path, "rb") as f:
            head = f.read(12)
            if len(head) < 12 or head[:8] != MAGIC:
                raise ValueError(f"{self.path.name}: not a .dgmesh file")
            (hlen,) = struct.unpack_from("<I", head, 8)
            if hlen > 64 << 20:
                raise ValueError(f"{self.path.name}: header too large")
            self.header = json.loads(f.read(hlen))
            size = os.fstat(f.fileno()).st_size
            self.mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY)
        for name, (off, n, typ, _comps) in self.header.get("chunks", {}).items():
            if off < 12 + hlen or off + n > size or typ not in self.TYPES:
                raise ValueError(f"{self.path.name}: chunk {name} runs past the file")
        self.views: list = []

    def has(self, name: str) -> bool:
        return name in self.header.get("chunks", {})

    def chunk(self, name: str) -> tuple[int, int, str, int]:
        return tuple(self.header["chunks"][name])

    def count(self, name: str) -> int:
        """Return the number of elements in the chunk, each of `comps` values."""
        off, n, typ, comps = self.chunk(name)
        return n // (self.TYPES[typ] * comps)

    def view(self, name: str, start: int, n: int):
        """Return n bytes of the chunk from `start`, without a copy. release() drops all views."""
        off = self.chunk(name)[0]
        v = (ctypes.c_char * n).from_buffer(self.mm, off + start)
        self.views.append(v)
        return v

    def floats(self, name: str, row: int, n: int) -> tuple:
        off, size, typ, comps = self.chunk(name)
        return struct.unpack_from(f"<{n}f", self.mm, off + row * comps * 4)

    def release(self) -> None:
        self.views.clear()

    def close(self) -> None:
        self.views.clear()
        try:
            self.mm.close()
        except (BufferError, ValueError):       # a view is still out; the last one unmaps it
            pass


def read_header(path: Path) -> dict:
    """Return the header of a .dgmesh without mapping the file."""
    with open(path, "rb") as f:
        head = f.read(12)
        if head[:8] != MAGIC:
            raise ValueError("not a .dgmesh file")
        return json.loads(f.read(struct.unpack_from("<I", head, 8)[0]))


# ═══════════════════════════════════════════════════════════════════════════ per process
def _library():
    try:
        import library  # noqa: PLC0415
        return library
    except ImportError:
        return None


def group_name(n: int) -> str:
    return f"{n:,}"


class MeshSource:
    """One model being shown: the mapped file, the rig and the clocks. No GL."""

    kind = "mesh"

    def __init__(self):
        self.item: dict = {}
        self.mid = ""
        self.file: Dgmesh | None = None
        self.header: dict = {}
        self.error = ""
        self.state = "new"                  # new | baking | ready | failed
        self.rig: rigs.Rig | None = None
        self.rig_kind = ""
        self.rig_t = 0.0                    # seconds on the rig's clock, faster with music
        self.t = 0.0                        # seconds shown: the animation, the sensor's orbit
        self.sweep = 0.0
        self.held = False
        self.audio: dict = {}
        self.energy = 0.0                   # the music's energy, eased, for the rig's pace
        self.progress = 0.0                 # the slowest screen's upload, 0 to 1
        self.halves: list = []              # each screen's MeshGL
        self.ready_once = False
        self._bake: threading.Thread | None = None
        self._lock = threading.Lock()
        self._pose_cache: dict = {}
        self.anims: list[dict] = []
        self.joints = 0
        self.entry: dict = {}
        self._rebaked = False

    # Source ---------------------------------------------------------------------
    def open(self, item: dict, lib: dict) -> None:
        """Map the model's .dgmesh. If there is none yet, start a bake and return.

        The bake runs on a thread, and the last wallpaper stays up meanwhile.
        """
        self.item = dict(item)
        self.mid = str(item.get("model") or Path(str(item.get("path", "model"))).stem)
        entry = self.entry = dict(lib or {})
        path = item.get("path") or entry.get("baked") or str(CACHE / "mesh" / f"{self.mid}.dgmesh")
        path = Path(path)
        if path.suffix.lower() != ".dgmesh":           # a model file, not a baked one
            src, path = path, CACHE / "mesh" / f"{self.mid}.dgmesh"
            if not path.exists() or path.stat().st_mtime < src.stat().st_mtime:
                return self._start_bake(path, src=src, up=item.get("up"))
        if path.exists():
            self._map(path)
        elif self.mid in BUILTINS:
            self._start_bake(path, builtin=self.mid)
        elif entry.get("src") and Path(entry["src"]).exists():
            self._start_bake(path, src=Path(entry["src"]), up=entry.get("up"))
        else:
            self._fail(f"There's no file for the model {self.mid} any more.")

    def _map(self, path: Path) -> None:
        try:
            f = Dgmesh(path)
        except (OSError, ValueError) as e:
            log(f"{path.name}: {type(e).__name__}: {e}")
            return self._fail(f"The prepared copy of {self.mid} couldn't be read. wall.log has the details.")
        h = f.header
        if h.get("dgmesh") != DGMESH and not self._rebaked:
            # An older bake can draw several times slower. Bake it again if the model's file is
            # there, else show it as it is.
            src = self.entry.get("src")
            if self.mid in BUILTINS or (src and Path(src).exists()):
                f.close()
                self._rebaked = True
                log(f"{path.name} is an older bake: baking it again")
                return self._start_bake(path, src=None if self.mid in BUILTINS else Path(src),
                                        builtin=self.mid if self.mid in BUILTINS else "", up=self.entry.get("up"))
        self.file, self.header = f, h
        self.anims = list(h.get("skin", {}).get("anims", []))
        self.joints = int(h.get("skin", {}).get("joints", 0))
        self.state = "ready"
        self._make_rig()

    def _start_bake(self, dst: Path, src: Path | None = None, builtin: str = "", up=None) -> None:
        self.state = "baking"

        def work() -> None:
            err, lib = "", None
            try:
                lib = _library()
                if lib is not None and hasattr(lib, "bake"):
                    # The claim stops the bake from overwriting another model that takes this id.
                    claim = lib.Claim("models", self.mid, self.entry.get("import"), importing=False) if src and self.entry else None
                    lib.bake(src, dst, up=up, builtin=builtin, claim=claim)
                else:
                    args = ["--builtin", builtin, str(dst)] if builtin else [str(src), str(dst)] + (["--up", up] if up else [])
                    p = subprocess.run([sys.executable, "-I", str(HERE / "meshbake.py"), *args],
                                       capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
                    last = (p.stdout.strip().splitlines() or ["{}"])[-1]
                    if p.returncode != 0:
                        err = json.loads(last).get("error", "") if last.startswith("{") else last
                        err = err or f"The model importer stopped before it was done (exit {p.returncode})."
            except Exception as e:  # noqa: BLE001  (any failure is the tag's reason, not a crash)
                known = isinstance(e, getattr(lib, "ImportFailed", ()))      # its text is for the user
                err = " ".join(str(e).split())[:200] if known else f"{self.mid} couldn't be prepared. wall.log has the details."
                if not known:
                    log(f"{type(e).__name__}: {e}")
            with self._lock:
                self._baked = (dst, err)
        self._baked = None
        self._bake = threading.Thread(target=work, name="meshbake", daemon=True)
        self._bake.start()

    def _poll_bake(self) -> None:
        if self.state != "baking":
            return
        with self._lock:
            done, self._baked = self._baked, None
        if done is None:
            return
        dst, err = done
        if err:
            self._fail(err)
        else:
            self._map(dst)

    def _fail(self, why: str) -> None:
        self.state = "failed"
        self.error = why
        log(why)

    def _make_rig(self) -> None:
        h = self.header
        params = (self.item.get("params") or {}).get("rig") or {}
        kind = self.item.get("rig") or "orbit"
        seed = int(h.get("source", {}).get("sha1", "0")[:6] or "0", 16)
        bbox = h.get("bbox") or [[-1, -1, -1], [1, 1, 1]]
        self.rig = rigs.Rig(kind, h.get("pois", []), params, seed=seed, bounds=bbox)
        self.rig_kind = self.rig.kind
        self._pose_cache = {}

    def update(self, item: dict) -> bool:
        """Apply a new look, parameters, rig or floor to the same model at once."""
        old = self.item
        self.item = dict(item)
        if self.header and (item.get("rig") != old.get("rig")
                            or (item.get("params") or {}).get("rig") != (old.get("params") or {}).get("rig")):
            keep = self.rig_t if (item.get("rig") == old.get("rig")) else 0.0
            self._make_rig()
            self.rig_t = keep
        return True

    def hold(self, on: bool) -> None:
        self.held = on

    def advance(self, dt: float, visible: bool, audio: dict) -> None:
        self._poll_bake()
        self.audio = audio or {}
        if not visible or self.held or self.state != "ready" or dt <= 0:
            return
        dt = min(dt, 1.0)                               # after a stall, go on instead of jumping
        # Ease the energy, 0.3 s up and 1 s down, or the camera would jerk with every beat.
        e = rigs.energy(self.audio)
        self.energy += (e - self.energy) * (1.0 - math.exp(-dt / (0.3 if e > self.energy else 1.0)))
        if self.rig:
            self.rig_t += dt * self.rig.rate(self.audio, self.energy)
        self.t += dt
        # The sweep keeps its pace. SCAN speeds it up with the music itself, by musicClock().
        self.sweep = (self.sweep + dt * 2.2) % math.tau
        self._pose_cache = {}

    def animated(self) -> bool:
        return bool(self.anims) and self.anim_choice() != "off"

    def motion(self, look, music: bool) -> str:
        if (self.rig and self.rig.moving()) or self.animated():
            return "always"
        if look is not None and look.motion == "always":
            return "always"
        if self.state == "baking" or (self.state == "ready" and not self.ready_once):
            return "always"                             # the bake and the upload need frames to go on
        return "none"

    def clip_fps(self) -> float:
        return 0.0

    def ready(self) -> bool:
        """Return whether the model is mapped. It may not be uploaded yet.

        Only the draws of prepare() upload it, so a screen that waited here for the upload would
        wait forever. prepare() returns None until the upload is complete.
        """
        return self.state == "ready"

    @property
    def period(self) -> float:
        """Seconds of one cycle of the rig at its speed, for a reel's `dur: rig`. 0 if none."""
        if not self.rig or not self.rig.period:
            return 0.0
        return self.rig.period / max(self.rig.p["speed"], 0.05)

    def status(self) -> dict:
        """Return the tag's words: {"val", "error"}, and "loading" until the model is drawn."""
        if self.state == "failed":
            return {"val": self.mid, "error": self.error}
        if self.state == "baking":
            return {"val": f"{self.mid} · preparing…", "loading": f"{self.mid} · preparing…", "error": ""}
        if not self.ready_once:
            msg = f"{self.mid} · loading {int(self.progress * 100)}%"
            return {"val": msg, "loading": msg, "error": ""}
        tris = group_name(int(self.header.get("lod0", {}).get("tris", 0)))
        parts = [self.mid, f"{tris} triangle{'s' * (tris != '1')}", (self.rig_kind or "orbit").upper()]
        if self.rig and self.rig.kind == "cinema":
            shot = self.rig.shot_at(self.rig_t)
            if shot:
                parts[-1] += f" {shot.kind.upper()}"
        return {"val": " · ".join(parts), "error": ""}

    def close(self) -> None:
        """Stop. The file stays mapped until the last screen has let go of its picture of it."""
        self.state = "closed"
        if not self.halves:
            self._unmap()

    def let_go(self, half: "MeshGL") -> None:
        """Drop a screen's MeshGL. After close(), the last one unmaps the file."""
        if half in self.halves:
            self.halves.remove(half)
        if self.state == "closed" and not self.halves:
            self._unmap()

    def _unmap(self) -> None:
        if self.file:
            self.file.close()
            self.file = None

    def gl(self) -> "MeshGL":
        g = MeshGL(self)
        self.halves.append(g)
        return g

    @property
    def clock(self) -> float:
        """Seconds shown. `wall.py --render` sets it, which puts every clock at that time."""
        return self.t

    @clock.setter
    def clock(self, t: float) -> None:
        self.t = float(t)
        self.rig_t = float(t) * (self.rig.p["speed"] if self.rig else 1.0)
        self.sweep = (2.2 * float(t)) % math.tau
        self._pose_cache = {}

    # what the GL halves read ---------------------------------------------------------
    def param(self, look_id: str, name: str, default):
        p = (self.item.get("params") or {}).get(look_id) or {}
        return p.get(name, default)

    def floor_on(self) -> bool:
        return self.item.get("floor", "grid") != "none"

    def pose(self, aspect: float) -> dict:
        """Return the camera now for this aspect, with the sensor's place and its sweep."""
        key = round(aspect, 4)
        m = self._pose_cache.get(key)
        if m is None:
            pose = self.rig.at(self.rig_t, aspect, self.audio)
            m = rigs.matrices(pose, aspect)
            m["sensor"] = self.sensor()
            m["sweep"] = self.sweep
            self._pose_cache[key] = m
        return m

    def sensor(self) -> tuple:
        """Return the LiDAR's position. It circles the model by SCAN's `orbit`, 0 keeps it still."""
        lo, hi = self.bounds()
        speed = float(self.param("scan", "orbit", 0.35))
        a = math.radians(-50.0) + self.t * speed * math.tau / 90.0
        y = lo[1] + 0.8 * (hi[1] - lo[1]) + 0.32          # high enough to see down on a flat model
        return (SENSOR_R * math.sin(a), y, SENSOR_R * math.cos(a))

    def bounds(self) -> tuple:
        b = self.header.get("bbox") or [[-1, -1, -1], [1, 1, 1]]
        return tuple(b[0]), tuple(b[1])

    def anim_choice(self) -> str:
        v = (self.item.get("params") or {}).get("rig", {}).get("anim", "cycle") if self.anims else "off"
        return str(v)

    def anim_frame(self) -> tuple[int, int, int, float, float] | None:
        """Return (animation a, frame, animation b, frame, blend) for now, or None without one.

        `cycle` plays whole loops of each for about 9 s and blends into the next over 0.4 s.
        """
        if not self.animated():
            return None
        choice = self.anim_choice()
        names = [a["name"].lower() for a in self.anims]
        t = self.t
        one = (int(choice) - 1 if choice.isdigit() and 0 < int(choice) <= len(names)
               else names.index(choice.lower()) if choice.lower() in names else None)
        if one is not None:                               # chosen by number or name
            fr = self._frames(one, t)
            return fr + fr + (0.0,)
        lens = [max(1, round(9.0 / max(a["dur"], 1e-3))) * a["dur"] for a in self.anims]
        total = sum(lens)
        u = t % total
        i = 0
        while u >= lens[i]:
            u -= lens[i]
            i += 1
        a0, f0 = self._frames(i, u)
        left = lens[i] - u
        if left < 0.4:                                    # blend into the next one
            j = (i + 1) % len(self.anims)
            a1, f1 = self._frames(j, 0.4 - left)
            return (a0, f0, a1, f1, 1.0 - left / 0.4)
        return (a0, f0, a0, f0, 0.0)

    def _frames(self, i: int, t: float) -> tuple[int, int]:
        a = self.anims[i]
        k = int((t % a["dur"]) * a["fps"]) % a["frames"]
        return (i, k)

    def joint_rows(self) -> tuple | None:
        """Return the joint matrices now, 3 rows of 4 each, in the model's normalised space."""
        if not self.joints or not self.file:
            return None
        n = self.joints * 12
        fr = self.anim_frame()
        if fr is None:
            rest = self.header.get("skin", {}).get("rest")
            return tuple(rest) if rest else None
        a0, f0, a1, f1, w = fr
        m0 = self.file.floats(f"anim.{a0}", f0, n)
        if w <= 0:
            return m0
        m1 = self.file.floats(f"anim.{a1}", f1, n)
        return tuple(x + (y - x) * w for x, y in zip(m0, m1))


# ═══════════════════════════════════════════════════════════════════════════ shaders
OCT = """
vec3 octDecode(vec2 e) {
    vec3 v = vec3(e, 1.0 - abs(e.x) - abs(e.y));
    float t = max(-v.z, 0.0);
    v.x += v.x >= 0.0 ? -t : t;
    v.y += v.y >= 0.0 ? -t : t;
    return normalize(v);
}
"""

GBUF_VS = OCT + """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
uniform mat4 uProj, uView;
uniform float uFloor, uTop;
out vec3 vN;
out vec3 vV;
out float vH;
void main() {
    vec4 v = uView * vec4(aPos, 1.0);
    vV = v.xyz;
    vN = mat3(uView) * octDecode(aNrm);
    vH = (aPos.y - uFloor) / max(uTop - uFloor, 1e-4);
    gl_Position = uProj * v;
}
"""

# The key light, fixed to the camera: every rig and model is lit from the upper left. Several of
# looks/mesh repeat this vector.
KEY = "const vec3 KEY = vec3(-0.6804, 0.6203, 0.3902);\n"

GBUF_FS = KEY + """
in vec3 vN;
in vec3 vV;
in float vH;
uniform float uFlat;
layout(location = 0) out vec4 oG;
layout(location = 1) out vec4 oA;
// kept lean: with a million triangles most are a pixel or two, and every one is shaded as a 2x2 quad.
// Cavity is left at 0.5 here; looks that want it read the normals' turn between neighbouring pixels
void main() {
    vec3 n;
    if (uFlat > 0.5) n = normalize(cross(dFdx(vV), dFdy(vV)));
    else n = normalize(gl_FrontFacing ? vN : -vN);
    vec3 v = normalize(-vV);
    float nv = dot(n, v);
    if (nv < 0.0 && uFlat < 0.5) { n = normalize(n - v * nv * 1.02); nv = dot(n, v); }   // grazing, seen from behind
    oG = vec4(n, -vV.z);
    oA = vec4(max(dot(n, KEY), 0.0), 1.0 - max(nv, 0.0), 0.5, clamp(vH, 0.0, 1.0));
}
"""

FULL_VS = """
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""

# The floor of all mesh looks: a grid of R/4 squares that fades with distance, every 4th line
# stronger, and a soft shadow under the model.
SHADE_COLOURS = ("uBg", "uBg2", "uN4", "uN6", "uN7", "uN9", "uFg", "uAcc")
FLOOR = """
uniform mat4 uView;
uniform float uFloor, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2;      // the screen -> floor homography (floor_homography)
uniform vec2 uFoot;                 // the model's footprint (half extents in x and z)
float gridLine(vec2 g, float spacing) {
    vec2 c = g / spacing;
    vec2 w = max(fwidth(c), vec2(1e-4));
    vec2 a = abs(fract(c - 0.5) - 0.5) / w;
    float line = 1.0 - clamp(min(a.x, a.y), 0.0, 1.0);
    return line * (1.0 - smoothstep(0.12, 0.45, max(w.x, w.y)));
}
// Call it for every pixel, also where the model is. fwidth compares the four pixels of a 2x2 block, and is
// undefined if one of them took another branch or has returned: then the model's outline flickers.
vec3 floorOver(vec3 col, vec2 uv) {
    if (uFloorOn < 0.5) return col;
    vec3 q = vec3(uv * 2.0 - 1.0, 1.0), sky = col;
    float w = dot(uFH2, q);
    vec2 p = vec2(dot(uFH0, q), dot(uFH1, q)) / (abs(w) < 1e-6 ? 1e-6 : w);
    float fade = exp(-length(p) * 0.22);
    col = mix(col, uN4, gridLine(p, 0.25) * 0.5 * fade);
    col = mix(col, uN6, gridLine(p, 1.0) * 0.6 * fade);
    vec2 s = p / max(uFoot * 1.15, vec2(0.05));
    col *= 1.0 - 0.38 * exp(-dot(s, s) * 1.6);             // contact shadow
    return w > 0.0 ? col : sky;
}
"""

SHADE_FS = KEY + "uniform vec3 uBg, uBg2, uN4, uN6, uN7, uN9, uFg, uAcc;\n" + FLOOR + """
in vec2 vUV;
out vec4 outColor;
uniform sampler2D uGbuf, uGaux;
void main() {
    vec4 g = texture(uGbuf, vUV);
    vec4 a = texture(uGaux, vUV);
    vec3 col = floorOver(mix(uBg, uBg2, vUV.y * 0.55), vUV);
    if (g.w > 0.0) {                                     // the model
        vec3 nw = transpose(mat3(uView)) * g.xyz;
        float hemi = 0.5 + 0.5 * nw.y;
        vec3 fill = mix(uBg2, uN4, hemi) * (0.55 + 0.9 * a.b);
        col = fill + uFg * 0.62 * a.r + uAcc * 0.35 * pow(a.g, 3.0);
        col = min(col, vec3(1.0));
    }
    outColor = vec4(col, dot(col, vec3(0.2126, 0.7152, 0.0722)));
}
"""

# The sensor's cube map from the LiDAR's position: world normal and distance.
CUBE_VS = OCT + """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
uniform mat4 uFace;
uniform vec3 uSensor;
out vec3 vN;
out vec3 vP;
void main() {
    vN = octDecode(aNrm);
    vP = aPos;
    gl_Position = uFace * vec4(aPos - uSensor, 1.0);
}
"""
CUBE_FS = """
in vec3 vN;
in vec3 vP;
uniform vec3 uSensor;
out vec4 oC;
void main() {
    vec3 n = normalize(vN);
    vec3 d = vP - uSensor;
    if (dot(n, d) > 0.0) n = -n;                         // the side the beam sees
    oC = vec4(n, length(d));
}
"""

# Skinning, once a frame, into a buffer that every pass reads (transform feedback).
SKIN_VS = OCT + """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
layout(location = 3) in vec4 aJnt;
layout(location = 4) in vec4 aWgt;
uniform vec4 uJoints[192];
out vec3 tPos;
out vec2 tNrm;
vec2 octEncode(vec3 n) {
    n /= abs(n.x) + abs(n.y) + abs(n.z);
    vec2 p = n.xy;
    if (n.z < 0.0) p = (1.0 - abs(p.yx)) * vec2(p.x >= 0.0 ? 1.0 : -1.0, p.y >= 0.0 ? 1.0 : -1.0);
    return p;
}
void main() {
    vec4 r0 = vec4(0.0), r1 = vec4(0.0), r2 = vec4(0.0);
    for (int k = 0; k < 4; k++) {
        int j = int(aJnt[k] + 0.5) * 3;
        float w = aWgt[k];
        r0 += w * uJoints[j]; r1 += w * uJoints[j + 1]; r2 += w * uJoints[j + 2];
    }
    vec4 q = vec4(aPos, 1.0);
    tPos = vec3(dot(r0, q), dot(r1, q), dot(r2, q));
    vec3 n = octDecode(aNrm);
    tNrm = octEncode(normalize(vec3(dot(r0.xyz, n), dot(r1.xyz, n), dot(r2.xyz, n))));
    gl_Position = vec4(0.0);
}
"""
SKIN_FS = "out vec4 o;\nvoid main() { o = vec4(0.0); }\n"

# Shards: the model's triangles taken apart, so that a look can move each as one piece. Transform
# feedback of an indexed draw writes the three corners of each triangle in a row.
SHARD_VS = """
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec3 tPos;
out vec2 tNrm;
void main() {
    tPos = aPos;
    tNrm = aNrm;
    gl_Position = vec4(0.0);
}
"""


# ═══════════════════════════════════════════════════════════════════════════ GL helpers
def _compile(header: str, vs: str, fs: str, varyings: tuple = ()) -> int:
    """Return a linked program. Raise RuntimeError with the driver's log if it won't build."""
    def one(src: str, kind) -> int:
        sh = GL.glCreateShader(kind)
        GL.glShaderSource(sh, header + src)
        GL.glCompileShader(sh)
        if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
            msg = GL.glGetShaderInfoLog(sh)
            GL.glDeleteShader(sh)
            raise RuntimeError(msg.decode(errors="replace") if isinstance(msg, bytes) else str(msg))
        return sh
    v = one(vs, GL.GL_VERTEX_SHADER)
    try:
        f = one(fs, GL.GL_FRAGMENT_SHADER)
    except Exception:
        GL.glDeleteShader(v)
        raise
    p = GL.glCreateProgram()
    GL.glAttachShader(p, v)
    GL.glAttachShader(p, f)
    if varyings:
        arr = (ctypes.c_char_p * len(varyings))(*[s.encode() for s in varyings])
        GL.glTransformFeedbackVaryings(p, len(varyings), ctypes.cast(arr, ctypes.POINTER(ctypes.POINTER(GL.GLchar))),
                                       GL.GL_INTERLEAVED_ATTRIBS)
    GL.glLinkProgram(p)
    GL.glDeleteShader(v)
    GL.glDeleteShader(f)
    if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
        msg = GL.glGetProgramInfoLog(p)
        GL.glDeleteProgram(p)
        raise RuntimeError(msg.decode(errors="replace") if isinstance(msg, bytes) else str(msg))
    return p


class Prog:
    def __init__(self, pid: int):
        self.id = pid
        self.loc: dict[str, int] = {}

    def u(self, name: str) -> int:
        loc = self.loc.get(name)
        if loc is None:
            loc = self.loc[name] = GL.glGetUniformLocation(self.id, name)
        return loc

    def close(self) -> None:
        if self.id:
            GL.glDeleteProgram(self.id)
            self.id = 0


def _tex(w: int, h: int, fmt, fmt_base, typ, filt=GL.GL_LINEAR, mip: bool = False, tex: int = 0) -> int:
    tex = tex or GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, fmt, w, h, 0, fmt_base, typ, None)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR if mip else filt)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
    return tex


@dataclass
class Buf:
    id: int
    size: int
    done: int = 0


def _working_size(w: float, h: float, look, battery: bool) -> tuple[int, int]:
    try:
        import media
        return media.working_size(w, h, look, battery)
    except (ImportError, AttributeError):
        s = getattr(look, "scale", 0.5) * (0.75 if battery else 1.0)
        return max(2, int(w * s) // 2 * 2), max(2, int(h * s) // 2 * 2)


def _frame_class():
    try:
        import media
        return media.Frame
    except ImportError:
        from types import SimpleNamespace
        return lambda *a, **k: SimpleNamespace(**dict(zip(("src", "size", "t", "new"), a)), **k)


def floor_homography(cam: dict, y: float):
    """Return the homography from the screen's NDC (x, y, 1) to the floor's (x, z, w) at height y.

    A pixel's point on the floor is xz / w, and w <= 0 is above the horizon. Three rows, or None if
    the eye is under the floor. It takes a look a third of the operations of casting a ray.
    """
    vp = cam["view_proj"]
    eye = cam.get("eye", (0.0, 1.0, 0.0))
    if eye[1] <= y + 1e-4:
        return None
    # From (X, Z, 1) to clip (x, y, w), for points (X, y, Z) on the floor.
    m = [[vp[r * 4 + 0], vp[r * 4 + 2], vp[r * 4 + 1] * y + vp[r * 4 + 3]] for r in (0, 1, 3)]
    a, b, c = m[0]
    d, e, f = m[1]
    g, h, i = m[2]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-12:
        return None
    inv = [[(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det],
           [(f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det],
           [(d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]]
    # Make w > 0 in front of the eye. A point on the floor a little ahead of it shows the sign.
    look = [cam["view"][8], cam["view"][9], cam["view"][10]]           # -forward
    fx, fz = -look[0], -look[2]
    n = math.hypot(fx, fz) or 1.0
    px, pz = eye[0] + fx / n * 0.5, eye[2] + fz / n * 0.5
    clip = [m[r][0] * px + m[r][1] * pz + m[r][2] for r in range(3)]
    if clip[2] > 1e-9:
        ndc = (clip[0] / clip[2], clip[1] / clip[2], 1.0)
        w = sum(inv[2][k] * ndc[k] for k in range(3))
        if w < 0:
            inv = [[-x for x in row] for row in inv]
    return tuple(tuple(row) for row in inv)


def skin_lod(look) -> str:
    """Return the mesh that a look's mesh and xray passes draw: lod0, or lod1 with `//! lod 1`.

    HOLO needs lod1 because its edges come from it, and XRAY needs no finer detail.
    """
    v = (getattr(look, "extra", None) or {}).get("lod") or ["0"]
    return "lod1" if str(v[0]) == "1" else "lod0"


def reads_src(look) -> bool:
    """Return whether a look reads the working image. If not, the shade pass is left out.

    All image looks do. For others, their code is searched for the ways to sample it.
    """
    if look is None or look.needs == "image" or getattr(look, "history", 0) > 0:
        return True
    code = getattr(look, "shared", "") + "".join(p.fragment + p.geometry + p.vertex for p in getattr(look, "passes", ()))
    return any(w in code for w in ("uSrc", "src(", "srcLod(", "past("))


# The cube's faces in GL's order: (direction, up).
FACES = (((1, 0, 0), (0, -1, 0)), ((-1, 0, 0), (0, -1, 0)), ((0, 1, 0), (0, 0, 1)),
         ((0, -1, 0), (0, 0, -1)), ((0, 0, 1), (0, -1, 0)), ((0, 0, -1), (0, -1, 0)))


# ═══════════════════════════════════════════════════════════════════════════ per screen
class MeshGL:
    """One screen's GL for a MeshSource: buffers, G-buffer, working image, sensor and draws."""

    COUNT = itertools.count()

    def __init__(self, source: MeshSource, ctx=None):
        self.serial = next(self.COUNT)      # in each frame's pose, to tell two models apart
        if ctx is None:
            import media
            ctx = media.CURRENT
        self.source = source
        self.header = ctx.header
        self.gles = bool(getattr(ctx, "gles", False))
        self.bufs: dict[str, Buf] = {}
        self.vaos: dict[str, int] = {}
        self.file_id = None
        self.progs: dict[str, Prog] = {}
        self.gb = None                      # {"size", "fbo", "g", "a", "depth", "src", "sfbo"}
        self.cube = None                    # {"tex", "fbo", "depth", "t", "at"}
        self.skin = None                    # transform-feedback outputs
        self.shards = None                  # {"buf", "vao", "n", "key"}: see _shards()
        self.empty_vao = GL.glGenVertexArrays(1)
        self.last_key = None
        self.last = None                    # the last frame, shown while the next item loads
        self.screen = (1920, 1080)          # in pixels; it limits the edges drawn
        self.look = None
        self.drawn = 0
        self.floats: dict[int, object] = {}
        self.locs: dict[str, int] = {}      # uniform locations of the program being drawn
        self.errors: set[str] = set()
        self.frame_cls = _frame_class()
        self._build()

    def _build(self) -> None:
        h = self.header
        try:
            self.progs["gbuf"] = Prog(_compile(h, GBUF_VS, GBUF_FS))
            self.progs["shade"] = Prog(_compile(h, FULL_VS, SHADE_FS))
            self.progs["cube"] = Prog(_compile(h, CUBE_VS, CUBE_FS))
            self.progs["skin"] = Prog(_compile(h, SKIN_VS, SKIN_FS, ("tPos", "tNrm")))
            self.progs["shard"] = Prog(_compile(h, SHARD_VS, SKIN_FS, ("tPos", "tNrm")))
        except Exception:
            self.close()
            raise
        p = self.progs["shade"]
        GL.glUseProgram(p.id)
        GL.glUniform1i(p.u("uGbuf"), U_GBUF)
        GL.glUniform1i(p.u("uGaux"), U_GAUX)
        GL.glUseProgram(0)

    def _say(self, msg: str) -> None:
        if msg not in self.errors:
            self.errors.add(msg)
            log(msg)

    def _f(self, vals) -> object:
        vals = tuple(vals)
        buf = self.floats.get(len(vals))
        if buf is None:
            buf = self.floats[len(vals)] = (GL.GLfloat * len(vals))()
        buf[:] = vals
        return buf

    # uploads ------------------------------------------------------------------------
    def _groups(self, look) -> set[str]:
        """Return the groups of chunks a look needs: lod0, lod1, edges, samples."""
        need = set()
        if look is None or look.needs in ("image", "gbuffer"):
            need.add("lod0")
        for p in getattr(look, "passes", ()):
            if p.draw in ("mesh", "xray"):
                need.add(skin_lod(look))
            elif p.draw == "edges":
                need |= {"lod1", "edges"}
            elif p.draw == "samples":
                need.add("samples")
            elif p.draw in ("sensor", "shards"):
                need.add("lod1")
        return need

    def _chunks(self, group: str) -> list[str]:
        f = self.source.file
        skin = bool(self.source.joints)
        if group == "lod0":
            names = ["lod0.pos", "lod0.nrm", "lod0.idx"] + (["lod0.jnt", "lod0.wgt"] if skin else [])
            if f.has("lod0.col"):
                names.append("lod0.col")
        elif group == "lod1":
            names = (["lod1.pos", "lod1.nrm", "lod1.idx"] if f.has("lod1.pos") else self._chunks("lod0"))
        elif group == "edges":
            names = ["edges"]
        else:
            names = ["samples.pos", "samples.nrm"] + (["samples.jnt", "samples.wgt"] if skin and f.has("samples.jnt") else [])
        return [n for n in names if f.has(n)]

    def _upload(self, groups: set[str]) -> float:
        """Upload up to CHUNK bytes of what `groups` need. Return the share that is in, 0 to 1."""
        f = self.source.file
        if self.file_id is not f:                       # another file: start again
            self._drop_buffers()
            self.file_id = f
        names = [n for g in sorted(groups) for n in self._chunks(g)]
        total = done = 0
        budget = CHUNK
        for n in names:
            b = self.bufs.get(n)
            size = f.chunk(n)[1]
            if b is None:
                bid = GL.glGenBuffers(1)
                GL.glBindBuffer(GL.GL_COPY_WRITE_BUFFER, bid)
                GL.glBufferData(GL.GL_COPY_WRITE_BUFFER, size, None, GL.GL_STATIC_DRAW)
                b = self.bufs[n] = Buf(bid, size)
            if b.done < b.size and budget > 0:
                k = min(b.size - b.done, budget)
                GL.glBindBuffer(GL.GL_COPY_WRITE_BUFFER, b.id)
                GL.glBufferSubData(GL.GL_COPY_WRITE_BUFFER, b.done, k, f.view(n, b.done, k))
                f.release()
                b.done += k
                budget -= k
            total += b.size
            done += b.done
        GL.glBindBuffer(GL.GL_COPY_WRITE_BUFFER, 0)
        return done / total if total else 1.0

    def _ready(self, group: str) -> bool:
        return all((b := self.bufs.get(n)) is not None and b.done >= b.size for n in self._chunks(group))

    def _drop_buffers(self) -> None:
        if self.vaos:
            GL.glDeleteVertexArrays(len(self.vaos), list(self.vaos.values()))
        self.vaos = {}
        if self.bufs:
            GL.glDeleteBuffers(len(self.bufs), [b.id for b in self.bufs.values()])
        self.bufs = {}
        self._drop_skin()
        self._drop_shards()

    # vertex arrays ------------------------------------------------------------------------
    def _vao(self, kind: str) -> int:
        """Return the vertex array for lod0, lod1, edges or samples, made at the first call.

        For a skinned model it reads the output of _skin().
        """
        v = self.vaos.get(kind)
        if v:
            return v
        lod = {"lod0": "lod0", "lod1": "lod1", "edges": "lod1", "samples": "samples"}[kind]
        f = self.source.file
        base = lod if f.has(f"{lod}.pos") else "lod0"
        v = GL.glGenVertexArrays(1)
        GL.glBindVertexArray(v)
        skinned = self.skin is not None and self._skinned(base)
        if skinned:
            out = self.skin[base]
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, out)
            GL.glEnableVertexAttribArray(A_POS)
            GL.glVertexAttribPointer(A_POS, 3, GL.GL_FLOAT, GL.GL_FALSE, 20, ctypes.c_void_p(0))
            GL.glEnableVertexAttribArray(A_NRM)
            GL.glVertexAttribPointer(A_NRM, 2, GL.GL_FLOAT, GL.GL_FALSE, 20, ctypes.c_void_p(12))
        else:
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.bufs[f"{base}.pos"].id)
            GL.glEnableVertexAttribArray(A_POS)
            GL.glVertexAttribPointer(A_POS, 3, GL.GL_FLOAT, GL.GL_FALSE, 12, ctypes.c_void_p(0))
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.bufs[f"{base}.nrm"].id)
            GL.glEnableVertexAttribArray(A_NRM)
            GL.glVertexAttribPointer(A_NRM, 2, GL.GL_SHORT, GL.GL_TRUE, 4, ctypes.c_void_p(0))
        if base == "lod0" and "lod0.col" in self.bufs:
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.bufs["lod0.col"].id)
            GL.glEnableVertexAttribArray(A_COL)
            GL.glVertexAttribPointer(A_COL, 4, GL.GL_UNSIGNED_BYTE, GL.GL_TRUE, 4, ctypes.c_void_p(0))
        if kind == "edges":
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.bufs["edges"].id)
        elif kind != "samples":
            GL.glBindBuffer(GL.GL_ELEMENT_ARRAY_BUFFER, self.bufs[f"{base}.idx"].id)
        GL.glBindVertexArray(0)
        GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
        self.vaos[kind] = v
        return v

    def _skinned(self, base: str) -> bool:
        return base == "lod0" or (base == "samples" and self.source.file.has("samples.jnt"))

    # skinning ------------------------------------------------------------------------------
    def _drop_skin(self) -> None:
        if self.skin:
            GL.glDeleteBuffers(len(self.skin["bufs"]), self.skin["bufs"])
            GL.glDeleteVertexArrays(len(self.skin["in"]), list(self.skin["in"].values()))
        self.skin = None

    def _skin(self, groups: set[str]) -> None:
        """Pose a skinned model for this frame, into the buffers that every draw reads."""
        src = self.source
        rows = src.joint_rows()
        if rows is None:
            return
        f = src.file
        # A small model has no lod1 of its own, so its lod1 and edges are drawn from lod0.
        uses0 = "lod0" in groups or (bool(groups & {"lod1", "edges"}) and not f.has("lod1.pos"))
        bases = (["lod0"] if uses0 else []) + (["samples"] if "samples" in groups and f.has("samples.jnt") else [])
        if not bases:
            return
        if self.skin is None:
            self.skin = {"bufs": [], "in": {}, "key": None}
        key = (src.anim_frame(), tuple(bases))          # the animation's frames and their blend
        if self.skin["key"] == key:
            return
        new_vaos = False
        for base in bases:
            if base not in self.skin:
                n = f.count(f"{base}.pos")
                out = GL.glGenBuffers(1)
                GL.glBindBuffer(GL.GL_ARRAY_BUFFER, out)
                GL.glBufferData(GL.GL_ARRAY_BUFFER, n * 20, None, GL.GL_DYNAMIC_COPY)
                self.skin[base] = out
                self.skin["bufs"].append(out)
                vin = GL.glGenVertexArrays(1)
                GL.glBindVertexArray(vin)
                for loc, name, comps, typ, norm, stride in ((A_POS, "pos", 3, GL.GL_FLOAT, GL.GL_FALSE, 12),
                                                            (A_NRM, "nrm", 2, GL.GL_SHORT, GL.GL_TRUE, 4),
                                                            (A_JNT, "jnt", 4, GL.GL_UNSIGNED_BYTE, GL.GL_FALSE, 4),
                                                            (A_WGT, "wgt", 4, GL.GL_UNSIGNED_BYTE, GL.GL_TRUE, 4)):
                    GL.glBindBuffer(GL.GL_ARRAY_BUFFER, self.bufs[f"{base}.{name}"].id)
                    GL.glEnableVertexAttribArray(loc)
                    GL.glVertexAttribPointer(loc, comps, typ, norm, stride, ctypes.c_void_p(0))
                GL.glBindVertexArray(0)
                self.skin["in"][base] = vin
                new_vaos = True
        if new_vaos:                                    # make them again, to read the skinned buffers
            if self.vaos:
                GL.glDeleteVertexArrays(len(self.vaos), list(self.vaos.values()))
            self.vaos = {}
        p = self.progs["skin"]
        GL.glUseProgram(p.id)
        GL.glUniform4fv(p.u("uJoints"), len(rows) // 4, self._f(rows))
        GL.glEnable(GL.GL_RASTERIZER_DISCARD)
        for base in bases:
            GL.glBindVertexArray(self.skin["in"][base])
            GL.glBindBufferBase(GL.GL_TRANSFORM_FEEDBACK_BUFFER, 0, self.skin[base])
            GL.glBeginTransformFeedback(GL.GL_POINTS)
            GL.glDrawArrays(GL.GL_POINTS, 0, f.count(f"{base}.pos"))
            GL.glEndTransformFeedback()
        GL.glBindBufferBase(GL.GL_TRANSFORM_FEEDBACK_BUFFER, 0, 0)
        GL.glDisable(GL.GL_RASTERIZER_DISCARD)
        self.skin["key"] = key

    # shards --------------------------------------------------------------------------------
    def _drop_shards(self) -> None:
        if self.shards:
            GL.glDeleteBuffers(1, [self.shards["buf"]])
            GL.glDeleteVertexArrays(1, [self.shards["vao"]])
        self.shards = None

    def _shards(self) -> tuple[int, int]:
        """Return (vertex array, count) for lod1's triangles as instances, one for each triangle.

        Its three corners (position, packed normal) are six attributes at locations 0 to 5, so a
        vertex shader has all three and picks its own by gl_VertexID. They are made once for a still
        model and once a pose for a skinned one, 60 bytes a triangle. Transform feedback does it
        because GLES 3.0 has no geometry shaders and no buffer textures.
        """
        f = self.source.file
        base = "lod1" if f.has("lod1.pos") else "lod0"
        n = f.count(f"{base}.idx")
        key = (self.skin or {}).get("key") if self.skin is not None and self._skinned(base) else "still"
        sh = self.shards
        if sh is None or sh["n"] != n:
            self._drop_shards()
            buf = GL.glGenBuffers(1)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, buf)
            GL.glBufferData(GL.GL_ARRAY_BUFFER, n * 60, None, GL.GL_DYNAMIC_COPY)
            vao = GL.glGenVertexArrays(1)
            GL.glBindVertexArray(vao)
            for corner in range(3):
                for loc, comps, off in ((2 * corner, 3, 0), (2 * corner + 1, 2, 12)):
                    GL.glEnableVertexAttribArray(loc)
                    GL.glVertexAttribPointer(loc, comps, GL.GL_FLOAT, GL.GL_FALSE, 60, ctypes.c_void_p(20 * corner + off))
                    GL.glVertexAttribDivisor(loc, 1)
            GL.glBindVertexArray(0)
            GL.glBindBuffer(GL.GL_ARRAY_BUFFER, 0)
            sh = self.shards = {"buf": buf, "vao": vao, "n": n, "key": None}
        if sh["key"] != key:
            GL.glUseProgram(self.progs["shard"].id)
            GL.glBindVertexArray(self._vao("lod1"))
            GL.glEnable(GL.GL_RASTERIZER_DISCARD)
            GL.glBindBufferBase(GL.GL_TRANSFORM_FEEDBACK_BUFFER, 0, sh["buf"])
            GL.glBeginTransformFeedback(GL.GL_TRIANGLES)
            GL.glDrawElements(GL.GL_TRIANGLES, n * 3, GL.GL_UNSIGNED_INT, None)
            GL.glEndTransformFeedback()
            GL.glBindBufferBase(GL.GL_TRANSFORM_FEEDBACK_BUFFER, 0, 0)
            GL.glDisable(GL.GL_RASTERIZER_DISCARD)
            sh["key"] = key
        return sh["vao"], n

    # targets -------------------------------------------------------------------------------
    def _gbuffer(self, size: tuple[int, int], shade: bool = True, model: bool = True) -> dict:
        """Return the G-buffer and the working image, each at full size only if the look needs it.

        The other is 4 x 4, because the runner binds both and makes uSrc's mipmaps.
        `shade`: the look reads uSrc. `model`: it reads the model's G-buffer.
        """
        gb = self.gb
        if gb and gb["size"] == size and gb["shade"] == shade and gb["model"] == model:
            return gb
        self._drop_gbuffer()
        w, h = size if model else (4, 4)
        g = _tex(w, h, GL.GL_RGBA16F, GL.GL_RGBA, GL.GL_HALF_FLOAT, GL.GL_NEAREST)
        a = _tex(w, h, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, GL.GL_NEAREST)
        rb = GL.glGenRenderbuffers(1)
        GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, rb)
        GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_DEPTH_COMPONENT24, w, h)
        fbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, g, 0)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT1, GL.GL_TEXTURE_2D, a, 0)
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_RENDERBUFFER, rb)
        GL.glDrawBuffers(2, [GL.GL_COLOR_ATTACHMENT0, GL.GL_COLOR_ATTACHMENT1])
        ok = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
        sw, sh = size if shade else (4, 4)
        src = _tex(sw, sh, GL.GL_RGBA8, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, GL.GL_LINEAR, mip=True)
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        sfbo = GL.glGenFramebuffers(1)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, sfbo)
        GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, src, 0)
        ok = ok and GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
        self.gb = {"size": size, "fbo": fbo, "g": g, "a": a, "depth": rb, "src": src, "sfbo": sfbo, "shade": shade,
                   "model": model, "gsize": (w, h), "ssize": (sw, sh)}
        if not ok:
            self._drop_gbuffer()
            raise RuntimeError("the model's G-buffer can't be drawn into here")
        return self.gb

    def _drop_gbuffer(self) -> None:
        gb = self.gb
        if gb:
            GL.glDeleteFramebuffers(2, [gb["fbo"], gb["sfbo"]])
            GL.glDeleteTextures([gb["g"], gb["a"], gb["src"]])
            GL.glDeleteRenderbuffers(1, [gb["depth"]])
        self.gb = None

    def _cube_target(self) -> dict:
        if self.cube:
            return self.cube
        tex = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_CUBE_MAP, tex)
        for i in range(6):
            GL.glTexImage2D(GL.GL_TEXTURE_CUBE_MAP_POSITIVE_X + i, 0, GL.GL_RGBA16F, CUBE, CUBE, 0, GL.GL_RGBA,
                            GL.GL_HALF_FLOAT, None)
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE),
                     (GL.GL_TEXTURE_WRAP_R, GL.GL_CLAMP_TO_EDGE)):
            GL.glTexParameteri(GL.GL_TEXTURE_CUBE_MAP, k, v)
        rb = GL.glGenRenderbuffers(1)
        GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, rb)
        GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_DEPTH_COMPONENT24, CUBE, CUBE)
        fbo = GL.glGenFramebuffers(1)
        self.cube = {"tex": tex, "fbo": fbo, "depth": rb, "key": None, "at": -1.0}
        return self.cube

    def _drop_cube(self) -> None:
        c = self.cube
        if c:
            GL.glDeleteFramebuffers(1, [c["fbo"]])
            GL.glDeleteTextures([c["tex"]])
            GL.glDeleteRenderbuffers(1, [c["depth"]])
        self.cube = None

    # one frame -----------------------------------------------------------------------------
    def fbo_of(self, _frame) -> int:
        return self.gb["sfbo"] if self.gb else 0

    def prepare(self, app, w: int, h: int, px: float, look):
        """Return the model's frame for `look` on a w x h screen, or None while buffers come in."""
        src = self.source
        if src is not None:
            src._poll_bake()
        if src is not None and src.state == "closed" and self.last is not None and look is self.look:
            still = copy.copy(self.last)
            still.new = False
            return still
        if src is None or src.state != "ready" or src.file is None:
            return None
        groups = self._groups(look)
        self.look = look
        was_fb = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        was_vao = gl_int(GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING))
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        try:
            prog = self._upload(groups)
            src.progress = min([prog] + [getattr(o, "progress", 1.0) for o in src.halves if o is not self]) \
                if len(src.halves) > 1 else prog
            self.progress = prog
            if prog < 1.0:
                return None
            if src.joints:
                self._skin(groups)
            aspect = w / max(h, 1)
            self.screen = (w, h)
            cam = dict(src.pose(aspect))
            size = _working_size(w, h, look, getattr(app, "on_battery", False))
            shade = reads_src(look)
            # The palette and the floor are in the shaded image. Without them in the key, a still
            # model would keep the old colours in what looks make from it: mipmaps and `new` passes.
            key = (tuple(cam["view"]), tuple(cam["proj"]), size, (self.skin or {}).get("key"), getattr(look, "id", ""),
                   (src.floor_on(), *(app.col.get(k) for k in SHADE_COLOURS)) if shade else None)
            new = key != self.last_key
            if look is None or look.needs in ("image", "gbuffer"):
                gb = self._gbuffer(size, shade)
                if new:
                    self._draw_gbuffer(gb, cam)
            else:                                           # a geometry look doesn't read the G-buffer
                gb = self._gbuffer(size, shade, model=False)
                if new:
                    self._clear_gbuffer(gb)
            if shade:
                self._shade(app, gb, cam)
            cube = 0
            if any(p.draw == "sensor" for p in getattr(look, "passes", ())):
                cube = self._sensor(cam)
            self.last_key = key
            self.drawn += 1
            src.ready_once = True
            Frame = self.frame_cls
            fr = Frame(gb["src"], size, src.rig_t, new, gbuf=gb["g"], gaux=gb["a"], cam=cam, cube=cube)
            fr.pose = (self.serial, (self.skin or {}).get("key"))
            fr.extra = self.uniforms(cam)
            self.last = fr
            return fr
        finally:
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was_fb)
            GL.glBindVertexArray(was_vao)
            GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
            GL.glUseProgram(0)

    def uniforms(self, cam: dict) -> dict:
        """Return the model's own uniforms, which any pass of a look may read."""
        src = self.source
        lo, hi = src.bounds()
        h = src.header
        fh = floor_homography(cam, lo[1]) if "view_proj" in cam else None
        on = src.floor_on() and fh is not None
        fh = fh or ((0.0, 0.0, 0.0),) * 3
        sensor = tuple(cam.get("sensor", (0.0, 0.0, 2.0)))
        post = (0.0, 0.0, 0.0, 0.0)
        if "view_proj" in cam:                          # the top and foot of the LiDAR's post, in uv
            top = rigs.project(cam, sensor)
            foot = rigs.project(cam, (sensor[0], lo[1], sensor[2]))
            if top[3] > 0 and foot[3] > 0:
                post = (top[0] * 0.5 + 0.5, top[1] * 0.5 + 0.5, foot[0] * 0.5 + 0.5, foot[1] * 0.5 + 0.5)
        return {"uFloor": float(lo[1]), "uTop": float(hi[1]), "uFloorOn": 1.0 if on else 0.0,
                "uFH0": fh[0], "uFH1": fh[1], "uFH2": fh[2], "uPost": post, "uPostW": 1.0 if post[0] or post[1] else 0.0,
                "uFoot": (max(abs(lo[0]), abs(hi[0])), max(abs(lo[2]), abs(hi[2]))),
                "uBoxLo": tuple(float(x) for x in lo), "uBoxHi": tuple(float(x) for x in hi),
                "uEye": tuple(cam.get("eye", (0.0, 0.0, 4.0))), "uFlat": 1.0 if h.get("lod0", {}).get("flat") else 0.0,
                "uMeshT": float(src.t), "uRigT": float(src.rig_t)}

    def _draw_gbuffer(self, gb: dict, cam: dict) -> None:
        w, h = gb["gsize"]
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, gb["fbo"])
        GL.glViewport(0, 0, w, h)
        self._clear_gbuffer(gb)
        p = self.progs["gbuf"]
        GL.glUseProgram(p.id)
        GL.glUniformMatrix4fv(p.u("uProj"), 1, GL.GL_TRUE, self._f(cam["proj"]))
        GL.glUniformMatrix4fv(p.u("uView"), 1, GL.GL_TRUE, self._f(cam["view"]))
        lo, hi = self.source.bounds()
        GL.glUniform1f(p.u("uFloor"), lo[1])
        GL.glUniform1f(p.u("uTop"), hi[1])
        GL.glUniform1f(p.u("uFlat"), 1.0 if self.source.header.get("lod0", {}).get("flat") else 0.0)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glBindVertexArray(self._vao("lod0"))
        GL.glDrawElements(GL.GL_TRIANGLES, self.source.file.count("lod0.idx") * 3, GL.GL_UNSIGNED_INT, None)
        GL.glDisable(GL.GL_DEPTH_TEST)

    def _clear_gbuffer(self, gb: dict) -> None:
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, gb["fbo"])
        GL.glClearBufferfv(GL.GL_COLOR, 0, self._f((0.0, 0.0, 0.0, 0.0)))
        GL.glClearBufferfv(GL.GL_COLOR, 1, self._f((0.0, 0.0, 0.0, 0.0)))
        GL.glClearBufferfv(GL.GL_DEPTH, 0, self._f((1.0,)))

    def _shade(self, app, gb: dict, cam: dict) -> None:
        w, h = gb["ssize"]
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, gb["sfbo"])
        GL.glViewport(0, 0, w, h)
        p = self.progs["shade"]
        GL.glUseProgram(p.id)
        GL.glActiveTexture(GL.GL_TEXTURE0 + U_GBUF)
        GL.glBindTexture(GL.GL_TEXTURE_2D, gb["g"])
        GL.glActiveTexture(GL.GL_TEXTURE0 + U_GAUX)
        GL.glBindTexture(GL.GL_TEXTURE_2D, gb["a"])
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glUniformMatrix4fv(p.u("uView"), 1, GL.GL_TRUE, self._f(cam["view"]))
        for k, v in self.uniforms(cam).items():
            loc = p.u(k)
            if loc >= 0:
                if isinstance(v, tuple):
                    (GL.glUniform2f, GL.glUniform3f)[len(v) - 2](loc, *v)
                else:
                    GL.glUniform1f(loc, v)
        col = app.col
        for k in SHADE_COLOURS:
            GL.glUniform3f(p.u(k), *col.get(k, (0.5, 0.5, 0.5)))
        GL.glBindVertexArray(self.empty_vao)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

    def _sensor(self, cam: dict) -> int:
        """Draw the cube faces from which the LiDAR sees the model, if it or the model moved.

        Return the cube map.
        """
        c = self._cube_target()
        s = tuple(cam["sensor"])
        key = (tuple(round(x, 5) for x in s), (self.skin or {}).get("key"))
        # At most CUBE_HZ times a second by the source's clock: a render isn't made in real time.
        now = self.source.t
        if key == c["key"] or (c["key"] is not None and 0.0 <= now - c["at"] < 1.0 / CUBE_HZ):
            return c["tex"]
        c["key"], c["at"] = key, now
        p = self.progs["cube"]
        GL.glUseProgram(p.id)
        GL.glUniform3f(p.u("uSensor"), *s)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, c["fbo"])
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_RENDERBUFFER, c["depth"])
        GL.glViewport(0, 0, CUBE, CUBE)
        GL.glEnable(GL.GL_DEPTH_TEST)
        GL.glDepthFunc(GL.GL_LESS)
        GL.glDepthMask(GL.GL_TRUE)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_CULL_FACE)
        vao = self._vao("lod1")
        f = self.source.file
        n = f.count("lod1.idx" if f.has("lod1.idx") else "lod0.idx") * 3
        # Draw only the faces that the cone round the model's sphere reaches.
        d = (-s[0], -s[1], -s[2])
        dist = math.sqrt(sum(x * x for x in d)) or 1.0
        axis = tuple(x / dist for x in d)
        cone = math.asin(min(1.0, 1.02 / dist)) if dist > 1.02 else math.pi
        proj = rigs.perspective(90.0, 1.0, 0.02, 8.0)
        for i, (fd, up) in enumerate(FACES):
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_CUBE_MAP_POSITIVE_X + i,
                                      c["tex"], 0)
            GL.glClearBufferfv(GL.GL_COLOR, 0, self._f((0.0, 0.0, 0.0, 0.0)))
            ang = math.acos(max(-1.0, min(1.0, sum(a * b for a, b in zip(axis, fd)))))
            if ang > cone + math.radians(54.8):
                continue
            GL.glClear(GL.GL_DEPTH_BUFFER_BIT)
            view = rigs.look_at((0.0, 0.0, 0.0), fd, up)
            GL.glUniformMatrix4fv(p.u("uFace"), 1, GL.GL_TRUE, self._f(rigs._mat_mul(proj, view)))
            GL.glBindVertexArray(vao)
            GL.glDrawElements(GL.GL_TRIANGLES, n, GL.GL_UNSIGNED_INT, None)
        GL.glDisable(GL.GL_DEPTH_TEST)
        return c["tex"]

    # a look's draws ---------------------------------------------------------------------------
    def _set_look_uniforms(self, prog: int, extra: dict) -> None:
        locs = self.locs
        for k, v in extra.items():
            loc = locs.get(k)
            if loc is None:
                loc = locs[k] = GL.glGetUniformLocation(prog, k)
            if loc < 0:
                continue
            if isinstance(v, tuple):
                (GL.glUniform2f, GL.glUniform3f, GL.glUniform4f)[len(v) - 2](loc, *v)
            else:
                GL.glUniform1f(loc, float(v))

    def draw(self, kind: str, prog: int, frame, locs: dict | None = None) -> None:
        """Draw the model for a look's pass. The runner has bound its program and target.

        Args:
            kind: mesh, xray, edges, samples, sensor or shards.
            locs: The uniform locations of `prog`, filled in here. Whoever owns the program keeps
                them: GL gives a freed program's number to the next one.
        """
        self.locs = {} if locs is None else locs
        src = self.source
        if src is None or src.file is None:
            return
        f = src.file
        extra = dict(getattr(frame, "extra", None) or self.uniforms(frame.cam or {}))
        depth_on = bool(GL.glIsEnabled(GL.GL_DEPTH_TEST))
        if kind in ("mesh", "xray"):
            lod = skin_lod(self.look)
            if not self._ready(lod):
                return
            vao = self._vao(lod)
            n = f.count(f"{lod}.idx" if f.has(f"{lod}.idx") else "lod0.idx") * 3
            GL.glBindVertexArray(vao)
            if "lod0.col" not in self.bufs or lod != "lod0":
                GL.glVertexAttrib4f(A_COL, 1.0, 1.0, 1.0, 1.0)
            self._set_look_uniforms(prog, extra)
            if kind == "xray":
                GL.glDisable(GL.GL_DEPTH_TEST)
            else:
                # Push the surface back a little, so that edges on it win the depth test.
                GL.glEnable(GL.GL_POLYGON_OFFSET_FILL)
                GL.glPolygonOffset(1.0, 1.0)
            GL.glDisable(GL.GL_CULL_FACE)
            GL.glDrawElements(GL.GL_TRIANGLES, n, GL.GL_UNSIGNED_INT, None)
            GL.glDisable(GL.GL_POLYGON_OFFSET_FILL)
            if kind == "xray" and depth_on:
                GL.glEnable(GL.GL_DEPTH_TEST)
        elif kind == "edges":
            if not (self._ready("lod1") and self._ready("edges")):
                return
            GL.glBindVertexArray(self._vao("edges"))
            total = f.count("edges")
            dens = float(src.param(str(src.item.get("look") or ""), "edges", 0.5))
            w, h = self.screen
            n = self._edge_count(dens, total, max(600, int(w * h / 120)))
            if depth_on:                                # the hidden edges first, faint
                GL.glDepthMask(GL.GL_FALSE)
                GL.glDepthFunc(GL.GL_GREATER)
                self._set_look_uniforms(prog, {**extra, "uHidden": 1.0})
                GL.glDrawElements(GL.GL_LINES, n * 2, GL.GL_UNSIGNED_INT, None)
                GL.glDepthFunc(GL.GL_LEQUAL)
            self._set_look_uniforms(prog, {**extra, "uHidden": 0.0})
            GL.glDrawElements(GL.GL_LINES, n * 2, GL.GL_UNSIGNED_INT, None)
            if depth_on:
                GL.glDepthFunc(GL.GL_LESS)
                GL.glDepthMask(GL.GL_TRUE)
        elif kind == "samples":
            if not self._ready("samples"):
                return
            GL.glBindVertexArray(self._vao("samples"))
            total = f.count("samples.pos")
            # As many as the look's `points`. A look without it gets all: VOXEL marks a cell for
            # each sample, and fewer leave holes in fine cubes.
            p = self.look.param("points") if self.look is not None and hasattr(self.look, "param") else None
            try:
                want = int(float(src.param(str(src.item.get("look") or ""), "points", p.default))) if p else total
            except (TypeError, ValueError):
                want = int(p.default)
            n = max(1000, min(total, want))
            self._set_look_uniforms(prog, {**extra, "uCount": float(n)})
            GL.glDrawArrays(GL.GL_POINTS, 0, n)
        elif kind == "shards":
            if not self._ready("lod1"):
                return
            vao, n = self._shards()
            GL.glUseProgram(prog)                       # _shards() may have used its own
            GL.glBindVertexArray(vao)
            self._set_look_uniforms(prog, {**extra, "uShards": float(n)})
            GL.glDisable(GL.GL_CULL_FACE)
            GL.glDrawArraysInstanced(GL.GL_TRIANGLES, 0, 3, n)
        elif kind == "sensor":
            GL.glBindVertexArray(self.empty_vao)
            try:
                rings = int(src.param(str(src.item.get("look") or ""), "rings", 128))
            except (TypeError, ValueError):
                rings = 128
            rings = 32 if rings <= 32 else 64 if rings <= 64 else 128
            lo, hi = src.bounds()
            self._set_look_uniforms(prog, {**extra, "uRings": float(rings), "uAzimuths": float(AZIMUTHS)})
            GL.glDrawArrays(GL.GL_POINTS, 0, rings * AZIMUTHS)

    def _edge_count(self, dens: float, total: int, budget: int | None = None) -> int:
        """Return how many edges to draw, sharpest first, for `dens` from 0 to 1.

        Up to 8,000 edges are a low-poly model's shape: from its creases over 60 degrees to all of
        them at the middle. Other models go in even ratio from those creases, or none, to all of
        lod1 or `budget`. By angle, a smooth model would show nothing until the last fifth of the
        slider. Beyond the budget, a scan's wireframe is a solid blot.
        """
        at = self.source.header.get("edges", {}).get("at", {})
        x = max(0.0, min(1.0, dens))
        if total <= 8000:
            steps = [at.get("60", 0), at.get("35", 0), total, total, total, total]
            k = x * (len(steps) - 1)
            i = min(int(k), len(steps) - 2)
            return int(steps[i] + (steps[i + 1] - steps[i]) * (k - i))
        hi = min(total, budget or total)
        lo = min(at.get("60", 0), hi)
        if lo <= 0:
            return int(round((hi + 1.0) ** x - 1.0))
        return int(round(lo * (hi / lo) ** x))

    def close(self) -> None:
        self._drop_buffers()
        self._drop_gbuffer()
        self._drop_cube()
        for p in self.progs.values():
            p.close()
        self.progs = {}
        if self.empty_vao:
            GL.glDeleteVertexArrays(1, [self.empty_vao])
            self.empty_vao = 0
        if self.source is not None:
            self.source.let_go(self)
        self.source = self.last = None
