"""Feeds (video clips) and meshes (3D models) drawn through looks: what the two have in common.

A feed or a mesh is a source. It makes a working image, and for a mesh a G-buffer and a camera too.
A look is how it is drawn: one GLSL file with a header (lookmeta.py), run here by LookRunner.

  one for the process (WallApp.media: MediaState)   one for each screen (Scenes.media: MediaGL)
  item -> Source (VideoSource, MeshSource) ------> SourceGL.prepare() -> Frame
    clock, hold, advance, motion, status            LookRunner.run(look, Frame) -> the screen

The Python work, such as decoding, rigs and reels, is done once for the process. GL objects belong
to one screen. The procedural scenes don't need this module, so it is imported at the first feed,
mesh or reel, or for the control socket.

video.py and mesh.py keep to the interfaces below (Frame, Source, SourceGL). Every look relies on
the uniform names in looks/lib/uniforms.glsl. Change both sides together.
"""
from __future__ import annotations

import copy
import ctypes
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from OpenGL import GL

import lookmeta
from gl import gl_int

HERE = Path(__file__).resolve().parent
LOOKS = HERE / "looks"
HOME = Path.home()
DATA = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "digitalis" / "wall"
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "digitalis" / "wall"
CACHE = Path(os.environ.get("XDG_CACHE_HOME") or HOME / ".cache") / "digitalis" / "wall"

MEDIA = ("feed", "mesh")                    # the kinds that are drawn through looks
DEFAULT_LOOK = {"feed": "grade", "mesh": "scan"}
FALLBACK_LOOK = "grade"                     # drawn when a look is missing or broken

# Texture units. The procedural scenes use 0 to 4 for the atlas, audio history, glyph cells, terrain
# and columns. Each binds its own in every frame, so a look's passes may use 2 to 4.
UNITS = {"uAtlas": 0, "uHist": 1, "uSrc": 5, "uPast": 7, "uGbuf": 8, "uGaux": 9, "uPrev": 10,
         "uBlue": 11, "uFrom": 12, "uTo": 13, "uCube": 14}
# Units for uPass_<name>, in the order of the passes. 12 and 13 are free outside a transition.
PASS_UNITS = (2, 3, 4, 6, 15, 12, 13)
MIX_TIME = 0.4                              # seconds a layer takes to fade in or out
STAGE_UNITS = (6, 15)                       # for a source's own passes, such as a video's planes

PROFILE = os.environ.get("DIGITALIS_WALL_PROFILE") == "1"

FULLSCREEN_VS = """
out vec2 vUV;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
}
"""


def log(msg: str) -> None:
    print(f"wall: {msg}", file=sys.stderr, flush=True)


# ═══════════════════════════════════════════════════════════════════════════ the shared interfaces
@dataclass
class Frame:
    src: int                      # RGBA8 working image with luma in alpha (unit 5)
    size: tuple[int, int]         # the runner makes its mipmaps and history
    t: float                      # the source's time in seconds, of the clip or the rig
    new: bool                     # whether the image changed since the last draw
    gbuf: int = 0                 # mesh: RGBA16F, normal in view space and depth (unit 8)
    gaux: int = 0                 # mesh: RGBA8, light, rim, cavity and height (unit 9)
    # Mesh: {"proj", "view", "inv_proj": 16 floats by rows, "near", "far", "focus", "aperture",
    # "sensor": (x, y, z), "sweep": radians}.
    cam: dict | None = None
    panel: tuple = (0.0, 0.0, 1.0, 1.0)   # the source's place on the screen, x0 y0 x1 y1 in uv
    cube: int = 0                 # mesh: the sensor's cube map (unit 14)
    pose: tuple = ()              # mesh: which model and pose, for the `still` passes
    # The source's own uniforms: name -> float, tuple or ctypes float array, as MeshGL.uniforms().
    extra: dict | None = None


class Source(Protocol):           # one for the process, without GL
    kind: str                                         # "feed" | "mesh"

    # Start the decoder or map the file, without blocking. lib: the library's entry for the clip or
    # model, {} if it has none.
    def open(self, item: dict, lib: dict) -> None: ...
    # Take a new look or parameters for the same source. True if they are applied live.
    def update(self, item: dict) -> bool: ...
    def hold(self, on: bool) -> None: ...
    def advance(self, dt: float, visible: bool, audio: dict) -> None: ...
    def motion(self, look: lookmeta.LookMeta, music: bool) -> str: ...   # "none" | "clip" | "always"
    def clip_fps(self) -> float: ...                  # 0 when not a clip
    # Whether prepare() can start. A source whose first frame needs GL work must be ready before
    # that work, not after it, because only prepare() does it. While it works, prepare() returns
    # None and Scenes keeps the last wallpaper.
    def ready(self) -> bool: ...
    def status(self) -> dict: ...                     # {"val", "error", "backend"}
    def close(self) -> None: ...
    def gl(self) -> SourceGL: ...                     # a new half for the current context


class SourceGL(Protocol):         # one for each screen; its context is current for every call
    def prepare(self, app, w: int, h: int, px: float, look: lookmeta.LookMeta) -> Frame | None: ...
    # Draw the model for a look's pass; kinds as MeshGL.draw(). locs: the program's uniform
    # locations, which the source fills in and the program keeps.
    def draw(self, kind: str, prog: int, frame: Frame, locs: dict) -> None: ...
    def close(self) -> None: ...


# ═══════════════════════════════════════════════════════════════════════════ GL helpers
def box_reach(boxes, meta, panel, screen, px: float) -> tuple:
    """Return each tracked box's reach in pixels (x0 y0 x1 y1), for looks/lib/boxes.glsl.

    That is all of its drawing: lines, tab, tick and path. The shader skips a box outside its reach,
    where it would do the work of every box for every pixel. The margins must stay a pixel wider
    than the sums in boxes.glsl.
    """
    w, h = screen
    pa = (panel[0] * w, panel[1] * h)
    pb = ((panel[2] - panel[0]) * w, (panel[3] - panel[1]) * h)
    th, tw, m = 13.0 * px, 26.0 * px, 3.0 + 2.5 * px
    out = []
    for i in range(16):
        b = boxes[4 * i:4 * i + 4]
        if len(b) < 4:
            out += [0.0, 0.0, -1.0, -1.0]
            continue
        v = meta[4 * i + 1:4 * i + 3] if len(meta) >= 4 * i + 3 else (0.0, 0.0)
        lo = (pa[0] + b[0] * pb[0] - 3.0 * px, pa[1] + b[1] * pb[1] - 3.0 * px)
        hi = (pa[0] + b[2] * pb[0] + 3.0 * px, pa[1] + b[3] * pb[1] + 3.0 * px)
        far = ((lo[0] + hi[0]) * 0.5 + v[0] * pb[0], (lo[1] + hi[1]) * 0.5 + v[1] * pb[1])
        out += [min(lo[0], far[0]) - m, min(lo[1], hi[1] - th, far[1]) - m,
                max(hi[0], lo[0] + tw + th * 0.364, far[0]) + m, max(hi[1] + th, far[1]) + m]
    return tuple(out)


class Context:
    """What a source's GL half needs from its screen: the shader header, GLES or not, a compiler.

    MediaGL sets media.CURRENT to its own before it calls a source's gl() and prepare().
    """

    def __init__(self, header: str, gles: bool):
        self.header = header
        self.gles = gles
        # GLES has no default precision for these samplers.
        self.extra = "precision highp sampler2DArray;\nprecision highp samplerCube;\n" if gles else ""
        self.lib = _lib()

    def prelude(self, stage: str) -> str:
        """Return what comes before a look's code: the stage's define and the uniforms."""
        return f"{self.extra}#define {stage} 1\n{self.lib['uniforms']}\n"

    def compile(self, vs: str, fs: str, with_lib: bool = True) -> int:
        """Return a linked program. with_lib puts the uniforms and common.glsl before each stage."""
        from gl import compile_program
        if with_lib:
            vs = self.prelude("VERTEX") + self.lib["common"] + "\n" + vs
            fs = self.prelude("FRAGMENT") + self.lib["common"] + "\n" + fs + NO_LAYERS
        return compile_program(self.header, vs, fs)


CURRENT: Context | None = None
_LIB: dict | None = None

# Layers are looks drawn over a base look (`//! role layer`, lookmeta.py). finish() in common.glsl
# calls layersOver(), so every fragment shader needs a definition: this one, or the stack's from
# Built.
NO_LAYERS = "\nvec3 layersOver(vec3 col, vec2 frag) { return col; }\n"
_TOP_NAME = re.compile(r"^(?:const\s+)?(?:float|int|bool|vec[234]|mat[234]|void)\s+([A-Za-z_]\w*)\s*(?:\(|=|;)", re.M)


def layer_tag(layer: lookmeta.LookMeta) -> str:
    return layer.id.replace("-", "_")


def layer_names(layer: lookmeta.LookMeta) -> dict[str, str]:
    """Return a layer's own names -> their names in a shader shared with a look and other layers.

    They are its parameters (uP_x -> uL_<id>_x), uMix, its passes' textures, layer(), and each
    function and constant declared at the left margin. Two layers may both have a `stream`.
    """
    tag = layer_tag(layer)
    names = {f"uP_{q.name}": f"uL_{tag}_{q.name}" for q in layer.params}
    names["uMix"] = f"uL_{tag}_mix"
    for p in layer.passes:
        if not p.onto():
            names[f"uPass_{p.name}"] = f"uPass_{tag}_{p.name}"
    for m in _TOP_NAME.finditer(layer.shared + "\n" + layer.layer):
        if m.group(1) != "main":
            names.setdefault(m.group(1), f"{m.group(1)}_{tag}")
    names["layer"] = f"layer_{tag}"
    return names


def layer_decls(layer: lookmeta.LookMeta) -> str:
    tag = layer_tag(layer)
    return ("".join(f"uniform float uL_{tag}_{q.name};\n" for q in layer.params) + f"uniform float uL_{tag}_mix;\n"
            + "".join(f"uniform sampler2D uPass_{tag}_{p.name};\n" for p in layer.passes if not p.onto()))


def placed(file: int, *parts: tuple[str, int]) -> str:
    """Return code of a look's file, with its own line numbers for the driver's log (lookmeta.driver_fault).

    Args:
        file: The file's number in this program. 0 is for what isn't a look's own code.
        parts: (code, the line that it starts on).
    """
    return "".join(f"#line {line} {file}\n{code}\n" for code, line in parts if code) + "#line 1 0\n"


def layer_scope(layer: lookmeta.LookMeta, code: str, close: bool = True) -> str:
    """Return `code` with the layer's names in force, as #defines that are undone after it."""
    names = layer_names(layer)
    return ("".join(f"#define {a} {b}\n" for a, b in names.items()) + code
            + ("".join(f"#undef {a}\n" for a in names) if close else ""))


def layers_code(layers, first: int) -> str:
    """Return every layer's code, each in its own names. The first one's file has the number `first`."""
    return "".join(layer_scope(m, placed(i, (m.shared, m.shared_line), (m.layer, m.layer_line))) for i, m in enumerate(layers, first))


def layers_chain(layers) -> str:
    """Return layersOver() for a stack: each layer in order over the picture under it."""
    body = "".join(f"    k = mix(vec4(0.0, 0.0, 0.0, 1.0), layer_{layer_tag(m)}(frag), uL_{layer_tag(m)}_mix); "
                   "col = col * k.a + k.rgb;\n" for m in layers)
    return f"\nvec3 layersOver(vec3 col, vec2 frag) {{\n    vec4 k;\n{body}    return col;\n}}\n"


def layers_pass(layers) -> str:
    """Return a pass that draws the whole stack, for a look that draws the screen in several passes.

    It outputs what the layers add and how much of the picture they keep, for blending with ONE,
    SRC_ALPHA. The vignette and dim are the same as the picture's. What they add is dithered, as in
    finish(), but only where they change the picture: it has its own dither there.
    """
    body = "".join(f"    k = mix(vec4(0.0, 0.0, 0.0, 1.0), layer_{layer_tag(m)}(frag), uL_{layer_tag(m)}_mix); "
                   "add = add * k.a + k.rgb; keep *= k.a;\n" for m in layers)
    return ("\nvoid main() {\n    vec2 frag = gl_FragCoord.xy;\n    vec3 add = vec3(0.0);\n    float keep = 1.0;\n"
            f"    vec4 k;\n{body}    vec2 ndc = frag / uScreen * 2.0 - 1.0;\n"
            "    add *= (1.0 - 0.28 * dot(ndc * 0.75, ndc * 0.75)) * uDim;\n"
            "    float much = min(1.0, 255.0 * max(1.0 - keep, max(add.r, max(add.g, add.b))));\n"
            "    outColor = vec4(add + much * (dither8(add) - add), keep);\n}\n")


# A pass to the screen leaves it opaque whatever alpha its code writes: with less than 1, what lies
# under the wallpaper's window would show through. Blending keeps the alpha itself (LookRunner._state).
OPAQUE = ("#define main look_main\n", "\n#undef main\nvoid main() { look_main(); outColor.a = 1.0; }\n")


def inline_layers(look: lookmeta.LookMeta) -> bool:
    """Return whether the layers can be compiled into the look's last pass, at no pass more.

    That takes a look that draws the screen once, full screen, and ends in finish().
    """
    screen = [p for p in look.passes if p.target == "screen"]
    last = look.passes[-1] if look.passes else None
    return (len(screen) == 1 and last is screen[0] and last.draw == "fullscreen" and last.blend == "none"
            and "finish(" in last.fragment)


def _lib() -> dict:
    """Return the files of looks/lib by name, read once."""
    global _LIB
    if _LIB is None:
        _LIB = {p.stem: p.read_text() for p in (LOOKS / "lib").glob("*.glsl")}
    return _LIB


def new_texture(w: int, h: int, fmt=GL.GL_RGBA8, filt=GL.GL_LINEAR, mip: bool = False, tex: int = 0) -> int:
    """Return a clamped 2D texture of w x h: a new one, or `tex` with new storage."""
    base = {GL.GL_RGBA8: (GL.GL_RGBA, GL.GL_UNSIGNED_BYTE), GL.GL_RGBA16F: (GL.GL_RGBA, GL.GL_HALF_FLOAT),
            GL.GL_RGBA32F: (GL.GL_RGBA, GL.GL_FLOAT), GL.GL_R8: (GL.GL_RED, GL.GL_UNSIGNED_BYTE),
            GL.GL_RG8: (GL.GL_RG, GL.GL_UNSIGNED_BYTE)}[fmt]
    tex = tex or GL.glGenTextures(1)
    GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
    GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, fmt, w, h, 0, base[0], base[1], None)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER,
                       GL.GL_LINEAR_MIPMAP_LINEAR if mip else filt)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, filt)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
    GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
    if mip:
        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
    return tex


def new_fbo(tex: int, depth: bool = False, size: tuple[int, int] = (0, 0)) -> tuple[int, int]:
    """Return (framebuffer, depth renderbuffer or 0) for drawing into tex, cleared.

    Leaves the same framebuffer bound.
    """
    was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
    fbo = GL.glGenFramebuffers(1)
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
    GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
    rb = 0
    if depth:
        rb = GL.glGenRenderbuffers(1)
        GL.glBindRenderbuffer(GL.GL_RENDERBUFFER, rb)
        GL.glRenderbufferStorage(GL.GL_RENDERBUFFER, GL.GL_DEPTH_COMPONENT24, size[0], size[1])
        GL.glFramebufferRenderbuffer(GL.GL_FRAMEBUFFER, GL.GL_DEPTH_ATTACHMENT, GL.GL_RENDERBUFFER, rb)
    ok = GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE
    if ok:
        GL.glClearColor(0.0, 0.0, 0.0, 0.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | (GL.GL_DEPTH_BUFFER_BIT if depth else 0))
    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
    if not ok:
        GL.glDeleteFramebuffers(1, [fbo])
        if rb:
            GL.glDeleteRenderbuffers(1, [rb])
        raise RuntimeError("The GPU won't draw into this kind of framebuffer.")
    return fbo, rb


def working_size(w: float, h: float, look: lookmeta.LookMeta, battery: bool = False,
                 cap: tuple[int, int] | None = None) -> tuple[int, int]:
    """Return the working image's size: the look's `scale` of the screen, 0.75 of that on battery.

    It is even, because NV12 needs that, and no larger than `cap`, the clip's size, fitted to cover.
    """
    s = look.scale * (0.75 if battery else 1.0)
    W, H = w * s, h * s
    if cap and cap[0] > 0 and cap[1] > 0:
        k = max(W / cap[0], H / cap[1])                         # above 1, it has more pixels than the clip
        if k > 1.0:
            W, H = W / k, H / k
    return max(2, int(W) // 2 * 2), max(2, int(H) // 2 * 2)


# ═══════════════════════════════════════════════════════════════════════════ glyph density ramp
_RAMP: list[float] | None = None


def glyph_ramp(atlas: tuple[bytes, int, int], cell: int = 64, cols: int = 10, count: int = 0) -> list[float]:
    """Return 64 glyph numbers from faint to dense, for GLYPH, worked out once.

    Glyphs are ranked by their lit pixels in the atlas that the rain uses. The levels go by rank. By
    ink, most bright levels would get the same heavy glyph.
    """
    global _RAMP
    if _RAMP is not None:
        return _RAMP
    data, w, h = atlas
    rows = h // cell
    n = count or cols * rows
    ink = []
    for g in range(n):
        x0, y0 = (g % cols) * cell, (g // cols) * cell
        if y0 + cell > h:
            break
        lit = 0
        for y in range(y0, y0 + cell):
            row = data[y * w + x0:y * w + x0 + cell]
            lit += cell - row.count(0) - sum(1 for b in row if 0 < b < 96)     # pixels lit above a third
        ink.append((lit, g))
    ink = sorted(i for i in ink if i[0] > 0) or [(1, 0)]
    _RAMP = [float(ink[round(i * (len(ink) - 1) / 63)][1]) for i in range(64)]
    return _RAMP


def blue_noise() -> bytes:
    """Return the 64 x 64 blue noise of looks/lib/bluenoise64.png, made by tools/bluenoise.py."""
    try:
        from PIL import Image
        with Image.open(LOOKS / "lib" / "bluenoise64.png") as img:
            img = img.convert("L")
            if img.size == (64, 64):
                return img.tobytes()
    except (OSError, ValueError, ImportError):
        pass
    # Without the file, white noise lets the looks draw all the same.
    return bytes((i * 2654435761 >> 13) & 255 for i in range(4096))


# ═══════════════════════════════════════════════════════════════════════════ the look runner
GL_SETTERS = {}     # filled when a context exists


def _setters() -> dict:
    if not GL_SETTERS:
        GL_SETTERS.update({
            GL.GL_FLOAT: (GL.glUniform1f, GL.glUniform1fv, 1),
            GL.GL_FLOAT_VEC2: (GL.glUniform2f, GL.glUniform2fv, 2),
            GL.GL_FLOAT_VEC3: (GL.glUniform3f, GL.glUniform3fv, 3),
            GL.GL_FLOAT_VEC4: (GL.glUniform4f, GL.glUniform4fv, 4),
            GL.GL_FLOAT_MAT4: (None, None, 16),
            GL.GL_INT: (GL.glUniform1i, GL.glUniform1iv, 1),
        })
    return GL_SETTERS


SAMPLER_TYPES = None


def _sampler_types() -> set:
    global SAMPLER_TYPES
    if SAMPLER_TYPES is None:
        SAMPLER_TYPES = {GL.GL_SAMPLER_2D, GL.GL_SAMPLER_2D_ARRAY, GL.GL_SAMPLER_CUBE, GL.GL_SAMPLER_3D}
    return SAMPLER_TYPES


class Program:
    """A linked pass and the uniforms it uses: name -> (location, GL type, count)."""

    def __init__(self, pid: int, outputs: list[str]):
        self.id = pid
        self.locs: dict[str, int] = {}          # of the source's own uniforms, for SourceGL.draw()
        self.uniforms: dict[str, tuple[int, int, int]] = {}
        n = gl_int(GL.glGetProgramiv(pid, GL.GL_ACTIVE_UNIFORMS))
        GL.glUseProgram(pid)
        units = {}
        free = list(PASS_UNITS)
        for i in range(n):
            name, size, typ = GL.glGetActiveUniform(pid, i)
            # This is a ctypes byte array, because wall.py makes PyOpenGL return those.
            name = (bytes(name) if not isinstance(name, str) else name.encode()).split(b"\0")[0].decode()
            base = name.split("[", 1)[0]
            loc = GL.glGetUniformLocation(pid, base)
            if loc < 0:
                continue
            if typ in _sampler_types():
                if base in UNITS:
                    units[base] = UNITS[base]
                elif base.startswith("uPass_") and base[6:] in outputs and free:
                    units[base] = free.pop(0)
                else:
                    raise RuntimeError(f"sampler {base}: not one the runner knows")
                GL.glUniform1i(loc, units[base])
            else:
                self.uniforms[base] = (loc, typ, int(size))
        self.units = units
        GL.glUseProgram(0)

    def close(self) -> None:
        if self.id:
            GL.glDeleteProgram(self.id)
            self.id = 0


class Target:
    """A pass's texture, or two for feedback, with their framebuffers."""

    def __init__(self, size: tuple[int, int], fmt, depth: bool, two: bool, filt=GL.GL_LINEAR, mip: bool = False):
        self.size = size
        self.mip = mip
        self.texs = [new_texture(size[0], size[1], fmt, filt, mip) for _ in range(2 if two else 1)]
        self.fbos, self.rbs = [], []
        for t in self.texs:
            fbo, rb = new_fbo(t, depth, size)
            self.fbos.append(fbo)
            self.rbs.append(rb)
        self.cur = 0                    # the texture drawn into this frame
        self.fresh = True               # never drawn yet; new_fbo() has cleared it
        self.pose: tuple = ()           # the model last drawn in it (Frame.pose)

    @property
    def tex(self) -> int:
        return self.texs[self.cur]

    @property
    def fbo(self) -> int:
        return self.fbos[self.cur]

    @property
    def prev(self) -> int:
        return self.texs[1 - self.cur] if len(self.texs) > 1 else self.texs[0]

    def swap(self) -> None:
        if len(self.texs) > 1:
            self.cur = 1 - self.cur

    def close(self) -> None:
        GL.glDeleteFramebuffers(len(self.fbos), self.fbos)
        GL.glDeleteTextures(self.texs)
        rbs = [r for r in self.rbs if r]
        if rbs:
            GL.glDeleteRenderbuffers(len(rbs), rbs)
        self.texs, self.fbos, self.rbs = [], [], []


class ShaderError(RuntimeError):
    """The driver refused a look's code. `fault` says where, if the log does."""

    def __init__(self, log_: str, fault: lookmeta.Fault | None):
        super().__init__(log_)
        self.fault = fault


class Built:
    """A look compiled for one context, alone or under a stack of layers: programs and targets.

    The layers' own passes come first, named <layer>_<pass>, then the look's. The layers' code goes
    into the look's last pass, or into one pass after it: see inline_layers().
    """

    def __init__(self, ctx: Context, look: lookmeta.LookMeta, layers: tuple = ()):
        from gl import compile_program
        self.look = look
        self.layers = tuple(layers)
        self.programs: list[Program] = []
        self.steps: list[tuple[lookmeta.Pass, Program, str, str]] = []   # (pass, program, target's name, shown name)
        self.targets: dict[str, Target] = {}
        self.deep: set[str] = set()          # targets that some pass tests depth on
        self.reads: dict[str, dict] = {}     # readback passes: their PBOs and pending reads
        self.given = None                    # the parameters of the last draw, for its `new` passes
        self.runs: list[str] = []            # the uR_ and uRB_ uniforms its passes use (Runs)
        inline = bool(layers) and inline_layers(look)
        uses = list(dict.fromkeys([u for m in (look, *layers) for u in m.uses]))
        libs = "".join(ctx.lib.get(u, "") + "\n" for u in uses)
        self.files = [m.path for m in (look, *layers)]      # by the numbers of placed(), from 1
        # Name every pass's texture first: a pass may read a later one's, as the last frame left it.
        plan: list[tuple[lookmeta.LookMeta, lookmeta.Pass, str, str]] = []   # (whose, pass, its name, its target's)
        for m in (*layers, look):
            pre = "" if m is look else layer_tag(m) + "_"
            plan += [(m, p, pre + p.name, pre + (p.onto() or p.name)) for p in m.passes]
        outputs = [name for _m, p, name, _t in plan if p.target != "screen" and not p.onto()]
        try:
            for m, p, name, target in plan:
                # Both stages get the parameters, the passes' outputs, the helpers and the look's
                # shared code, which tells them apart by #ifdef FRAGMENT or VERTEX.
                if m is look:
                    decl = ("".join(f"uniform float uP_{q.name};\n" for q in look.params)
                            + "".join(f"uniform float uR_{q.name}, uRB_{q.name}[20];\n" for q in look.params if q.kind == "float")
                            + "".join(f"uniform sampler2D uPass_{q.name};\n" for q in look.passes
                                      if q.target != "screen" and not q.onto()))
                    head = decl + ctx.lib["common"] + "\n" + libs + placed(1, (look.shared, look.shared_line))
                    body_v, body_f = placed(1, (p.vertex, p.vertex_line)), placed(1, (p.fragment, p.line))
                    tail = NO_LAYERS
                    if p.target == "screen" and p.blend == "none":
                        body_f = OPAQUE[0] + body_f
                        tail = OPAQUE[1] + tail
                    if inline and p is look.passes[-1]:
                        head = "".join(layer_decls(x) for x in layers) + head
                        tail = tail.removesuffix(NO_LAYERS) + layers_code(layers, 2) + layers_chain(layers)
                else:                                   # a layer's own pass, in the layer's names
                    head = layer_decls(m) + ctx.lib["common"] + "\n" + libs
                    file = 2 + layers.index(m)
                    body_v, body_f = (layer_scope(m, placed(file, (m.shared, m.shared_line), part), close=False)
                                      for part in ((p.vertex, p.vertex_line), (p.fragment, p.line)))
                    tail = NO_LAYERS
                vs = ctx.prelude("VERTEX") + head + body_v if p.vertex else FULLSCREEN_VS
                vary = "in vec2 vUV;\n" if not p.vertex else ""
                fs = ctx.prelude("FRAGMENT") + head + vary + "out vec4 outColor;\n" + body_f + "\n" + tail
                gs = ctx.prelude("GEOMETRY") + head + placed(1, (p.geometry, p.geometry_line)) if p.geometry else ""
                self._add(compile_program(ctx.header, vs, fs, gs), outputs, p, target, name)
            if layers and not inline:
                fs = (ctx.prelude("FRAGMENT") + "".join(layer_decls(x) for x in layers) + ctx.lib["common"] + "\n"
                      + libs + "out vec4 outColor;\n" + layers_code(layers, 2) + layers_pass(layers) + NO_LAYERS)
                self._add(compile_program(ctx.header, FULLSCREEN_VS, fs), outputs,
                          lookmeta.Pass("layers", "screen", blend="layer"), "layers", "layers")
        except RuntimeError as e:               # the driver's log
            self.close()
            raise ShaderError(str(e), lookmeta.driver_fault(str(e), self.files)) from None
        except Exception:
            self.close()
            raise

    def _add(self, pid: int, outputs: list[str], p: lookmeta.Pass, target: str, shown: str) -> None:
        try:
            prog = Program(pid, outputs)
        except Exception:
            GL.glDeleteProgram(pid)
            raise
        self.programs.append(prog)
        self.runs += [n for n in prog.uniforms if n.startswith(("uR_", "uRB_")) and n not in self.runs]
        self.steps.append((p, prog, target, shown))
        if p.depth:
            self.deep.add("screen" if p.target == "screen" else target)

    def drop_targets(self) -> None:
        for t in self.targets.values():
            t.close()
        self.targets = {}

    def close(self) -> None:
        for p in self.programs:
            p.close()
        self.drop_targets()
        for r in self.reads.values():
            for _pbo, sync, _n, _t in r["pending"]:
                GL.glDeleteSync(sync)
            GL.glDeleteBuffers(len(r["pbos"]), r["pbos"])
        self.programs, self.reads = [], {}

    # The CPU's copy of a pass, for DETECT's motion mask. A PBO takes it, and read_done() reads that
    # once its fence has signalled, about two frames later. glReadPixels() into memory would wait.
    def read_start(self, name: str, size: tuple[int, int], t: float) -> None:
        r = self.reads.get(name)
        if r is None:                           # with setdefault() they would be made at every call
            r = self.reads[name] = {"pbos": list(GL.glGenBuffers(3)), "i": 0, "pending": []}
        if len(r["pending"]) >= 3:
            return                              # the GPU is that far behind, so skip one
        pbo = r["pbos"][r["i"] % 3]
        r["i"] += 1
        n = size[0] * size[1] * 4
        GL.glBindBuffer(GL.GL_PIXEL_PACK_BUFFER, pbo)
        GL.glBufferData(GL.GL_PIXEL_PACK_BUFFER, n, None, GL.GL_STREAM_READ)
        GL.glReadPixels(0, 0, size[0], size[1], GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, ctypes.c_void_p(0))
        GL.glBindBuffer(GL.GL_PIXEL_PACK_BUFFER, 0)
        r["pending"].append((pbo, GL.glFenceSync(GL.GL_SYNC_GPU_COMMANDS_COMPLETE, 0), size, t))

    def read_done(self) -> list[tuple[str, bytes, tuple, float]]:
        """Return the reads whose fence has signalled: (pass, RGBA bytes, size, source time)."""
        out = []
        for name, r in self.reads.items():
            while r["pending"]:
                pbo, sync, size, t = r["pending"][0]
                if GL.glClientWaitSync(sync, 0, 0) not in (GL.GL_ALREADY_SIGNALED, GL.GL_CONDITION_SATISFIED):
                    break
                r["pending"].pop(0)
                GL.glDeleteSync(sync)
                n = size[0] * size[1] * 4
                GL.glBindBuffer(GL.GL_PIXEL_PACK_BUFFER, pbo)
                ptr = GL.glMapBufferRange(GL.GL_PIXEL_PACK_BUFFER, 0, n, GL.GL_MAP_READ_BIT)
                if ptr:
                    addr = ptr if isinstance(ptr, int) else ctypes.cast(ptr, ctypes.c_void_p).value
                    out.append((name, ctypes.string_at(addr, n), size, t))
                    GL.glUnmapBuffer(GL.GL_PIXEL_PACK_BUFFER)
                GL.glBindBuffer(GL.GL_PIXEL_PACK_BUFFER, 0)
        return out


class Runs:
    """How far each number setting of a look has run: uR_<name>, its value added up over the clock.

    A speed can't be uTime * uP_speed. After an hour on the clock, a slider's smallest step would
    move the picture by a minute. Here a new value counts from the moment it is set. uRB_<name> is
    the same on the clocks of the twenty bands, as musicClock() has them.

    With a value that never changed, both are the plain product, so a picture of a given time is
    always the same.
    """

    PACE = 1.0 / 7.65                       # rflow's rows a second in silence (uRF)

    def __init__(self) -> None:
        self.was: dict[tuple, tuple] = {}   # (look, uniform): the value and Music, and what is added
        self.last = 0.0

    def at(self, look: lookmeta.LookMeta, vals: dict, now: float, rflow, wanted: list[str]) -> dict:
        """Return those of `wanted` that are a run, from the uP_ values in `vals` at the time `now`."""
        if now < self.last:                 # the clock started again, and with it every run
            self.was.clear()
        self.last = now
        react = min(max(vals.get("uP_react", 0.0), 0.0), 1.0)
        bands = [now + react * (r * self.PACE - now) for r in rflow] or [now] * 20
        out = {}
        for name in wanted:
            kind, _, q = name.partition("_")
            value, clocks = vals[f"uP_{q}"], bands if kind == "uRB" else [now]
            how = (value, react if kind == "uRB" else 0.0)
            old, off, seen = self.was.get((look.id, name), (how, [0.0] * len(clocks), None))
            if old != how:
                off = [s - value * c for s, c in zip(seen, clocks)]
            run = [value * c + o for c, o in zip(clocks, off)]
            self.was[look.id, name] = (how, off, run)
            out[name] = (GL.GLfloat * 20)(*run) if kind == "uRB" else run[0]
        return out


class LookRunner:
    """Runs a look's passes over a Frame, for one screen.

    The KEEP looks used last stay compiled, so that switching back is quick. Only the one being
    shown has textures, which take about 16 MB for each look.
    """

    KEEP = 6

    def __init__(self, ctx: Context):
        self.ctx = ctx
        self.built: dict[tuple, Built] = {}
        self.on: Built | None = None            # the look drawn last; only it keeps its targets
        self.broken: dict[tuple, ShaderError] = {}
        self.vals: dict[str, object] = {}
        self.arrays: dict[str, object] = {}
        self.runs = Runs()
        self.hist: dict | None = None           # {"tex", "fbo", "size", "n", "head"}
        self.prof = None
        self.offscreen: Target | None = None    # for the bench's offscreen run only

    @staticmethod
    def key(look: lookmeta.LookMeta, layers: tuple = ()) -> tuple:
        return (look.id, str(look.path), look.mtime) + tuple((m.id, str(m.path), m.mtime) for m in layers)

    def build(self, look: lookmeta.LookMeta, layers: tuple = ()) -> Built:
        """Return the look compiled under these layers. Raise RuntimeError if it won't build."""
        k = self.key(look, layers)
        b = self.built.get(k)
        if b is not None:
            self.built[k] = self.built.pop(k)    # to the end: last used
            return b
        if k in self.broken:
            raise self.broken[k]
        try:
            b = Built(self.ctx, look, layers)
        except Exception as e:
            what = " + ".join(m.name or m.id for m in (look, *layers))
            log(f"{what}: {e}")
            fault = getattr(e, "fault", None)
            where = f"{fault}" if fault is not None and any(m.user and m.path == fault.path for m in (look, *layers)) \
                else "wall.log has the details."
            self.broken[k] = ShaderError(f"{what} couldn't be drawn. {where}", fault)
            raise self.broken[k] from None
        self.built[k] = b
        while len(self.built) > self.KEEP:
            old = next(iter(self.built))
            self.built.pop(old).close()
        return b

    def _turn(self, b: Built) -> None:
        """Make b the look being drawn, and free the textures of the one before it.

        If only the layers changed, b takes over the look's own targets, or a fluid or a swarm would
        start again.
        """
        was, self.on = self.on, b
        b.given = None                          # those of the targets it takes over are unknown to it
        if was is None:
            return
        if self.key(was.look) == self.key(b.look):
            names = {target for _p, _prog, target, _shown in b.steps}
            for name in [n for n in was.targets if n in names and n not in b.targets]:
                b.targets[name] = was.targets.pop(name)
        was.drop_targets()

    def forget(self) -> None:
        """Drop all that looks keep between frames (a simulation, a glow, the history).

        The next frame is then drawn as a first one. A batch of renders calls this between jobs, so
        that a render doesn't depend on the one before it.
        """
        for b in self.built.values():
            b.drop_targets()
        self.runs = Runs()
        self._drop_history()

    def close(self) -> None:
        for b in self.built.values():
            b.close()
        self.built, self.on = {}, None
        self._drop_history()
        if self.offscreen is not None:
            self.offscreen.close()
            self.offscreen = None

    # per frame values ----------------------------------------------------------
    def _array(self, name: str, values, n: int) -> object:
        buf = self.arrays.get(name)
        if buf is None or len(buf) != n:
            buf = self.arrays[name] = (GL.GLfloat * n)()
        vals = list(values)[:n]
        buf[:len(vals)] = vals
        return buf

    def frame_values(self, app, w: float, h: float, px: float, dim: float, show: float, frame: Frame,
                     look: lookmeta.LookMeta, params: dict, extra: dict | None = None, layers: tuple = ()) -> dict:
        """Return the value of every uniform for this frame. Each pass sets those it uses."""
        f = app.audio_frame
        # The frame's length, for perFrame() in common.glsl, at most 0.1 s. When the clock went back
        # or stood still (a rewind, a second draw), the last length holds.
        now = app.clock()
        last = getattr(self, "dt_clock", None)
        if last is not None and now > last:
            self.dt = min(max(now - last, 1 / 240), 0.1)
        self.dt_clock = now
        v = {"uScreen": (w, h), "uPx": px, "uTime": now, "uDt": getattr(self, "dt", 1 / 60),
             "uFlow": float(getattr(app, "flow", 0.0)),
             "uDim": dim, "uShow": show,
             "uPanel": tuple(frame.panel), "uGlyphs": float(getattr(app, "glyph_count", 75)),
             "uSrcSize": (float(frame.size[0]), float(frame.size[1])), "uSrcT": frame.t,
             "uNewFrame": 1.0 if frame.new else 0.0,
             "uBass": f["bass"], "uHigh": f["high"], "uMusic": f["music"], "uKickAge": tuple(f["ages"]),
             "uKickAmp": tuple(f["amps"]), "uHistHead": float(f["head"]),
             "uBands": self._array("uBands", f["bins"], 40), "uEq": self._array("uEq", f.get("eq", ()), 40),
             "uLv": self._array("uLv", f.get("rlv", ()), 20), "uPulse": self._array("uPulse", f.get("rpulse", ()), 20),
             "uRF": self._array("uRF", f.get("rflow", ()), 20),
             "uCmap": self._array("uCmap", (c for rgb in app.cmap for c in rgb), 48),
             "uAtlasGrid": tuple(getattr(app, "atlas_grid", (10.0, 8.0))),
             "uRamp": self._array("uRamp", getattr(app, "glyph_ramp", ()) or (), 64)}
        for k in ("uBg", "uBg2", "uN3", "uN4", "uN5", "uN6", "uN7", "uN9", "uN10", "uFg", "uA5", "uA7", "uAcc",
                  "uA10", "uHead", "uA12"):
            v[k] = tuple(app.col.get(k, (0.5, 0.5, 0.5)))
        if self.hist:
            v["uPastHead"] = float(self.hist["head"])
            v["uPastN"] = float(self.hist["n"])
        if frame.cam:
            c = frame.cam
            for name, key in (("uProj", "proj"), ("uView", "view"), ("uInvProj", "inv_proj")):
                if key in c:
                    v[name] = self._array(name, c[key], 16)
            v["uNearFar"] = (c.get("near", 0.1), c.get("far", 10.0))
            v["uFocus"] = (c.get("focus", 0.0), c.get("aperture", 0.0))
            v["uSensor"] = tuple(c.get("sensor", (0.0, 0.0, 0.0)))
            v["uSweep"] = c.get("sweep", 0.0)
        v.update(lookmeta.uniforms(look, params))
        v.update(self.runs.at(look, v, now, f.get("rflow", ()), self.on.runs))
        for m, lp, mix in layers:                       # each layer's own, in its own names
            tag = layer_tag(m)
            v.update({f"uL_{tag}_{k[3:]}": x for k, x in lookmeta.uniforms(m, lp).items()})
            v[f"uL_{tag}_mix"] = float(mix)
        if extra:
            v.update(extra)
            if "uTrk" in v:
                v["uTrkCull"] = box_reach(v["uTrk"], v.get("uTrkMeta", ()), v["uPanel"], (w, h), px)
        return v

    @staticmethod
    def _set(prog: Program, vals: dict) -> None:
        S = _setters()
        for name, (loc, typ, n) in prog.uniforms.items():
            val = vals.get(name)
            if val is None:
                continue
            one, many, comps = S.get(typ, (None, None, 0))
            if typ == GL.GL_FLOAT_MAT4:
                GL.glUniformMatrix4fv(loc, 1, GL.GL_TRUE, val)
            elif n > 1 or not isinstance(val, (int, float, tuple)):
                if isinstance(val, (tuple, list)):
                    val = (GL.GLfloat * len(val))(*val)
                if many is not None:
                    GL.glUniform1fv(loc, n * comps, val) if comps == 1 else many(loc, n, val)
            elif one is not None:
                if comps == 1:
                    one(loc, val)
                else:
                    one(loc, *val[:comps])

    # history ---------------------------------------------------------------------
    def _drop_history(self) -> None:
        if self.hist:
            GL.glDeleteFramebuffers(1, [self.hist["fbo"]])
            GL.glDeleteTextures([self.hist["tex"]])
            self.hist = None

    def _history(self, need: tuple[int, float], frame: Frame, src_fbo: int) -> None:
        """Copy a new image into the next layer of uPast, a GL_TEXTURE_2D_ARRAY.

        Args:
            need: (layers, their scale of the working image). It can be more than the look asks for.
        """
        n, scale = need
        if n <= 0:
            if self.hist:
                self._drop_history()
            return
        size = (max(2, int(frame.size[0] * scale)), max(2, int(frame.size[1] * scale)))
        if not self.hist or self.hist["size"] != size or self.hist["n"] != n:
            self._drop_history()
            tex = GL.glGenTextures(1)
            GL.glBindTexture(GL.GL_TEXTURE_2D_ARRAY, tex)
            GL.glTexImage3D(GL.GL_TEXTURE_2D_ARRAY, 0, GL.GL_RGBA8, size[0], size[1], n, 0,
                            GL.GL_RGBA, GL.GL_UNSIGNED_BYTE, None)
            for k, val in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR),
                           (GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE), (GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)):
                GL.glTexParameteri(GL.GL_TEXTURE_2D_ARRAY, k, val)
            fbo = GL.glGenFramebuffers(1)
            self.hist = {"tex": tex, "fbo": fbo, "size": size, "n": n, "head": -1, "filled": 0}
        hs = self.hist
        if not frame.new and hs["head"] >= 0:
            return
        layers = [(hs["head"] + 1) % hs["n"]] if hs["head"] >= 0 else list(range(hs["n"]))
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, src_fbo)
        GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, hs["fbo"])
        for layer in layers:                                # at first all of them, or the past would be black
            GL.glFramebufferTextureLayer(GL.GL_DRAW_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, hs["tex"], 0, layer)
            GL.glBlitFramebuffer(0, 0, frame.size[0], frame.size[1], 0, 0, size[0], size[1],
                                 GL.GL_COLOR_BUFFER_BIT, GL.GL_LINEAR)
        hs["head"] = layers[-1]

    # running ---------------------------------------------------------------------
    def target_size(self, p: lookmeta.Pass, w: float, h: float, px: float, frame: Frame) -> tuple[int, int]:
        fixed = p.size()
        if fixed:
            return fixed
        if p.rows():
            return (int(w), p.rows())
        if p.target in ("work", "feedback"):
            return (int(frame.size[0]), int(frame.size[1]))
        if p.target == "eighth":
            return (max(1, int(w) // 8), max(1, int(h) // 8))
        if p.target == "half":
            return (max(1, int(w) // 2), max(1, int(h) // 2))
        if p.target == "quarter":
            return (max(1, int(w) // 4), max(1, int(h) // 4))
        if p.target == "cells":                          # the rain's grid; the same sums as Scenes._glyphs
            return (int(w / (22.0 * px * 0.62)) + 1, int(h / (22.0 * px)) + 1)
        return (int(w), int(h))

    def run(self, look: lookmeta.LookMeta, params: dict, frame: Frame, app, w: float, h: float, px: float,
            dim: float, show: float, sgl=None, src_fbo: int = 0, extra: dict | None = None,
            history: tuple[int, float] | None = None, prep: bool = True, layers: tuple = ()) -> list:
        """Draw one frame of the look into the framebuffer that is bound (a screen or a transition).

        Args:
            prep: Make the frame's mipmaps and history in this run.
            layers: (layer, its parameters, its level 0 to 1), in the order of the stack.

        Returns:
            The readbacks that have arrived, as Built.read_done().
        """
        b = self.build(look, tuple(m for m, _p, _x in layers))
        if b is not self.on:
            self._turn(b)
        reads = b.read_done()
        screen = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
        real = None
        if getattr(app, "bench_offscreen", False) and prep:
            # The bench asked for the look in a texture of its own, then a blit to the screen.
            size = (int(vp[2]), int(vp[3]))
            if self.offscreen is None or self.offscreen.size != size:
                if self.offscreen is not None:
                    self.offscreen.close()
                self.offscreen = Target(size, GL.GL_RGBA8, True, False)
            real, screen = screen, self.offscreen.fbo
        touched = not (self.prof and prep)
        vao = gl_int(GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING))
        if frame.new and prep:
            GL.glActiveTexture(GL.GL_TEXTURE0 + UNITS["uSrc"])
            GL.glBindTexture(GL.GL_TEXTURE_2D, frame.src)
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
        need = history or (look.history, look.history_scale)
        if src_fbo and prep and (need[0] > 0 or self.hist):
            self._history(need, frame, src_fbo)
        vals = self.frame_values(app, w, h, px, dim, show, frame, look, params, extra, layers)
        # The textures that every pass may read.
        binds = [("uSrc", GL.GL_TEXTURE_2D, frame.src), ("uAtlas", GL.GL_TEXTURE_2D, getattr(app, "atlas_tex", 0)),
                 ("uBlue", GL.GL_TEXTURE_2D, getattr(self, "blue_tex", 0)), ("uGbuf", GL.GL_TEXTURE_2D, frame.gbuf),
                 ("uGaux", GL.GL_TEXTURE_2D, frame.gaux), ("uCube", GL.GL_TEXTURE_CUBE_MAP, frame.cube)]
        if self.hist:
            binds.append(("uPast", GL.GL_TEXTURE_2D_ARRAY, self.hist["tex"]))
        for name, kind, tex in binds:
            GL.glActiveTexture(GL.GL_TEXTURE0 + UNITS[name])
            GL.glBindTexture(kind, tex or 0)
        if getattr(self, "hist_tex", 0):
            GL.glActiveTexture(GL.GL_TEXTURE0 + UNITS["uHist"])
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.hist_tex)
        outputs: dict[str, int] = {}
        # A still picture never has a new image, so its `new` passes also run for new parameters.
        given = (params, [p for _m, p, _x in layers])
        turned, b.given = given != b.given, copy.deepcopy(given)
        prof = self.prof
        try:
            for p, prog, tname, shown in b.steps:
                if p.target == "screen":
                    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, screen)
                    GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
                    if not touched:
                        touched = True
                        first_touch(prof)
                    size = (int(w), int(h))
                    tgt = None
                elif p.onto():                          # onto what an earlier pass left in its target
                    tgt = b.targets.get(tname)
                    if tgt is None:
                        continue
                    size = tgt.size
                    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, tgt.fbo)
                    GL.glViewport(0, 0, size[0], size[1])
                else:
                    size = self.target_size(p, w, h, px, frame)
                    tgt = b.targets.get(tname)
                    if tgt is None or tgt.size != size:
                        if tgt:
                            tgt.close()
                        exact = p.target == "cells" or p.float32
                        fmt = GL.GL_RGBA32F if exact else GL.GL_RGBA16F if p.float else GL.GL_RGBA8
                        filt = GL.GL_NEAREST if exact else GL.GL_LINEAR
                        tgt = b.targets[tname] = Target(size, fmt, p.depth or p.draw not in ("fullscreen", "points"),
                                                        p.target == "feedback" or p.swap, filt, p.mip)
                    elif (p.new and not frame.new or p.still and frame.pose == tgt.pose) and not tgt.fresh and not turned:
                        outputs[tname] = tgt.tex       # keep it: no new image, and the same pose
                        continue
                    if p.target == "feedback" or p.swap:
                        tgt.swap()
                        GL.glActiveTexture(GL.GL_TEXTURE0 + UNITS["uPrev"])
                        GL.glBindTexture(GL.GL_TEXTURE_2D, tgt.prev)
                    GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, tgt.fbo)
                    GL.glViewport(0, 0, size[0], size[1])
                    tgt.fresh, tgt.pose = False, frame.pose
                if p.clear:
                    GL.glClearColor(0.0, 0.0, 0.0, 1.0 if p.target == "screen" else 0.0)
                    deep = ("screen" if p.target == "screen" else tname) in b.deep
                    GL.glClear(GL.GL_COLOR_BUFFER_BIT | (GL.GL_DEPTH_BUFFER_BIT if deep else 0))
                GL.glUseProgram(prog.id)
                vals["uRes"] = (float(size[0]), float(size[1]))
                vals["uCellGrid"] = (float(size[0]), float(size[1])) if p.target == "cells" else \
                    self.target_size(lookmeta.Pass("c", "cells"), w, h, px, frame)
                for name, unit in prog.units.items():
                    if name.startswith("uPass_"):
                        # An earlier pass's texture of this frame, or a later pass's of the last
                        # frame.
                        tex = outputs.get(name[6:])
                        if tex is None:
                            late = b.targets.get(name[6:])
                            tex = late.tex if late is not None else 0
                        GL.glActiveTexture(GL.GL_TEXTURE0 + unit)
                        GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
                self._set(prog, vals)
                self._state(p)
                if p.draw == "fullscreen":
                    GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
                elif p.draw == "points":
                    GL.glDrawArrays(GL.GL_POINTS, 0, p.count)
                elif sgl is not None:
                    sgl.draw(p.draw, prog.id, frame, prog.locs)
                    GL.glBindVertexArray(vao)
                self._unstate(p)
                if tgt is not None:
                    outputs[tname] = tgt.tex
                    if tgt.mip:
                        GL.glActiveTexture(GL.GL_TEXTURE0)
                        GL.glBindTexture(GL.GL_TEXTURE_2D, tgt.tex)
                        GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
                    if p.readback:
                        b.read_start(shown, size, frame.t)
                if prof:
                    prof.mark(shown)
        finally:
            if real is not None:
                GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, screen)
                GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, real)
                if prof:
                    first_touch(prof)
                GL.glBlitFramebuffer(0, 0, int(vp[2]), int(vp[3]), int(vp[0]), int(vp[1]), int(vp[0] + vp[2]),
                                     int(vp[1] + vp[3]), GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
                if prof:
                    prof.mark("blit")
                screen = real
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, screen)
            GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
            GL.glActiveTexture(GL.GL_TEXTURE0)
            GL.glUseProgram(0)
        return reads

    @staticmethod
    def _state(p: lookmeta.Pass) -> None:
        if p.blend != "none":
            GL.glEnable(GL.GL_BLEND)
            if p.blend == "add":
                GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE)
            elif p.blend == "max":
                GL.glBlendEquation(GL.GL_MAX)
            elif p.blend == "layer":                    # what the stack adds, and how much it keeps
                # The screen's own alpha stays: `keep` is no part of it.
                GL.glBlendFuncSeparate(GL.GL_ONE, GL.GL_SRC_ALPHA, GL.GL_ZERO, GL.GL_ONE)
            else:
                GL.glBlendFunc(GL.GL_ONE, GL.GL_ONE_MINUS_SRC_ALPHA)
        if p.depth:
            GL.glEnable(GL.GL_DEPTH_TEST)
            GL.glDepthFunc(GL.GL_LESS)
            GL.glDepthMask(GL.GL_TRUE)

    @staticmethod
    def _unstate(p: lookmeta.Pass) -> None:
        if p.blend != "none":
            GL.glDisable(GL.GL_BLEND)
            GL.glBlendEquation(GL.GL_FUNC_ADD)
        if p.depth:
            GL.glDisable(GL.GL_DEPTH_TEST)


# ═══════════════════════════════════════════════════════════════════════════ the profiler
def first_touch(prof) -> None:
    """Clear one pixel of the screen's framebuffer, timed on its own as "wait". For profiling only.

    The GPU waits there for GTK's or the compositor's last use of that buffer. The first pass would
    be charged with it.
    """
    GL.glEnable(GL.GL_SCISSOR_TEST)
    GL.glScissor(0, 0, 1, 1)
    GL.glClear(GL.GL_COLOR_BUFFER_BIT)
    GL.glDisable(GL.GL_SCISSOR_TEST)
    prof.mark("wait")


class Profiler:
    """GPU time of each pass, and the CPU time of the draw.

    Each pass ends with a GL_TIMESTAMP query, read some frames later once the GPU has it, without
    waiting. DIGITALIS_WALL_PROFILE=1 logs a line every WINDOW seconds, and the control socket's
    bench reads report().
    """

    WINDOW = 5.0

    def __init__(self, log_every: bool):
        self.log_every = log_every
        self.free: list[int] = []
        self.pending: list[tuple[list[int], list[str]]] = []
        self.cur: tuple[list[int], list[str]] | None = None
        self.acc: dict[str, list[float]] = {}
        self.cpu = [0.0, 0]
        self.frames = 0
        self.t0 = time.monotonic()
        self.label = ""

    def _query(self) -> int:
        if not self.free:
            self.free = list(GL.glGenQueries(16))
        return self.free.pop()

    def begin(self, label: str) -> None:
        self.label = label
        q = self._query()
        GL.glQueryCounter(q, GL.GL_TIMESTAMP)
        self.cur = ([q], [""])
        self.cpu_t = time.perf_counter()

    def mark(self, name: str) -> None:
        if self.cur is None:
            return
        q = self._query()
        GL.glQueryCounter(q, GL.GL_TIMESTAMP)
        self.cur[0].append(q)
        self.cur[1].append(name)

    def end(self) -> None:
        if self.cur is None:
            return
        self.cpu[0] += time.perf_counter() - self.cpu_t
        self.cpu[1] += 1
        self.pending.append(self.cur)
        self.cur = None
        self._collect()

    def _collect(self) -> None:
        av, v = GL.GLint(0), GL.GLuint64(0)
        while self.pending:
            qs, names = self.pending[0]
            GL.glGetQueryObjectiv(qs[-1], GL.GL_QUERY_RESULT_AVAILABLE, ctypes.byref(av))
            if not av.value:
                if len(self.pending) > 8:           # lost; drop it, or the list would grow
                    self.free += self.pending.pop(0)[0]
                    continue
                break
            self.pending.pop(0)
            stamps = []
            for q in qs:
                GL.glGetQueryObjectui64v(q, GL.GL_QUERY_RESULT, ctypes.byref(v))
                stamps.append(v.value)
            for name, a, b in zip(names[1:], stamps, stamps[1:]):
                s = self.acc.setdefault(name, [])
                if len(s) < 4000:
                    s.append((b - a) / 1e6)
            self.frames += 1
            self.free += qs
        if self.log_every and time.monotonic() - self.t0 >= self.WINDOW and self.frames:
            log(self.line())
            self.reset()

    def report(self) -> dict:
        """Return medians, minimums and means in milliseconds.

        The total is of medians: other programs use this GPU too, and their work between two queries
        spoils a mean.
        """
        def med(v):
            v = sorted(v)
            return v[len(v) // 2] if v else 0.0
        passes = {k: round(med(v), 3) for k, v in self.acc.items()}
        return {"label": self.label, "frames": self.frames, "passes_ms": passes,
                "passes_min_ms": {k: round(min(v), 3) for k, v in self.acc.items() if v},
                "passes_mean_ms": {k: round(sum(v) / len(v), 3) for k, v in self.acc.items() if v},
                "gpu_ms": round(sum(passes.values()), 3),
                "draw_cpu_ms": round(1000 * self.cpu[0] / max(self.cpu[1], 1), 3)}

    def line(self) -> str:
        r = self.report()
        parts = " ".join(f"{k} {v:.2f}" for k, v in r["passes_ms"].items())
        return f"{r['label']}: {parts} | total {r['gpu_ms']:.2f} ms | draw {r['draw_cpu_ms']:.2f} ms CPU"

    def reset(self) -> None:
        self.acc, self.cpu, self.frames, self.t0 = {}, [0.0, 0], 0, time.monotonic()

    def close(self) -> None:
        qs = self.free + [q for p in self.pending for q in p[0]]
        if qs:
            GL.glDeleteQueries(len(qs), qs)
        self.free, self.pending = [], []


# ═══════════════════════════════════════════════════════════════════════════ a test pattern source
PATTERN_FS = """
uniform vec2 uSize;
uniform float uT;
out vec4 outColor;
in vec2 vUV;
// a test card: colour bars, a grey ramp, a disc orbiting, a slanted bar sweeping (all moving with
// the source's own clock, 30 frames a second)
void main() {
    vec2 uv = vUV;
    vec3 c;
    if (uv.y > 0.34) {
        float i = floor(uv.x * 7.0);
        c = vec3(mod(i, 2.0) < 1.0 ? 0.75 : 0.0, i < 4.0 ? 0.75 : 0.0, mod(floor(i / 2.0), 2.0) < 1.0 ? 0.75 : 0.0);
        c = (i == 0.0) ? vec3(0.75) : c;
        c = vec3(i == 0.0 || i == 1.0 || i == 4.0 || i == 5.0 ? 0.75 : 0.0, i < 4.0 ? 0.75 : 0.0,
                 i == 0.0 || i == 2.0 || i == 4.0 || i == 6.0 ? 0.75 : 0.0);
    } else if (uv.y > 0.22) {
        c = vec3(uv.x);
    } else {
        c = vec3(0.08);
    }
    vec2 p = (uv - 0.5) * vec2(uSize.x / uSize.y, 1.0);
    vec2 o = 0.28 * vec2(cos(uT * 0.9), sin(uT * 0.9));
    float d = length(p - o);
    c = mix(c, vec3(1.0), smoothstep(0.11, 0.1, d));
    float s = fract((p.x * 0.94 + p.y * 0.34) * 0.5 - uT * 0.12);
    c = mix(c, vec3(1.0, 0.5, 0.1), smoothstep(0.02, 0.0, abs(s - 0.5)) * 0.8);
    outColor = vec4(c, dot(c, vec3(0.2126, 0.7152, 0.0722)));
}
"""


class PatternSource:
    """A moving test card in place of a clip ({"kind": "feed", "clip": "test-pattern"}).

    It runs the whole media path with nothing to decode.
    """

    kind = "feed"
    FPS = 30.0

    def __init__(self):
        self.t = 0.0
        self.item: dict = {}
        self.held = False

    def open(self, item: dict, lib: dict) -> None:
        self.item = dict(item)

    def update(self, item: dict) -> bool:
        self.item = dict(item)
        return True

    def hold(self, on: bool) -> None:
        self.held = on

    def advance(self, dt: float, visible: bool, audio: dict) -> None:
        if visible and not self.held:
            self.t += dt

    def motion(self, look, music: bool) -> str:
        return "clip"

    def clip_fps(self) -> float:
        return self.FPS

    def ready(self) -> bool:
        return True

    def status(self) -> dict:
        return {"val": "test-pattern · 30 fps", "error": "", "backend": "pattern"}

    def close(self) -> None:
        pass

    def gl(self) -> PatternGL:
        return PatternGL(self)


class PatternGL:
    def __init__(self, source: PatternSource):
        self.source = source
        self.prog = CURRENT.compile(FULLSCREEN_VS, PATTERN_FS, with_lib=False)
        self.loc = {n: GL.glGetUniformLocation(self.prog, n) for n in ("uSize", "uT")}
        self.tex = self.fbo = 0
        self.size = (0, 0)
        self.shown = -1

    def prepare(self, app, w: int, h: int, px: float, look) -> Frame | None:
        size = working_size(w, h, look, getattr(app, "on_battery", False))
        if size != self.size:
            if self.fbo:
                GL.glDeleteFramebuffers(1, [self.fbo])
            self.tex = new_texture(size[0], size[1], mip=True, tex=self.tex)
            self.fbo, _ = new_fbo(self.tex)
            self.size, self.shown = size, -1
        k = int(self.source.t * self.source.FPS)
        new = k != self.shown
        if new:
            self.shown = k
            was = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
            vp = GL.glGetIntegerv(GL.GL_VIEWPORT)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
            GL.glViewport(0, 0, size[0], size[1])
            GL.glUseProgram(self.prog)
            GL.glUniform2f(self.loc["uSize"], float(size[0]), float(size[1]))
            GL.glUniform1f(self.loc["uT"], k / self.source.FPS)
            GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, was)
            GL.glViewport(int(vp[0]), int(vp[1]), int(vp[2]), int(vp[3]))
        return Frame(self.tex, size, k / self.source.FPS, new)

    def fbo_of(self, _frame) -> int:
        return self.fbo

    def draw(self, kind: str, prog: int, frame: Frame, locs: dict) -> None:
        pass

    def close(self) -> None:
        if self.prog:
            GL.glDeleteProgram(self.prog)
        if self.fbo:
            GL.glDeleteFramebuffers(1, [self.fbo])
        if self.tex:
            GL.glDeleteTextures([self.tex])
        self.prog = self.fbo = self.tex = 0


# ═══════════════════════════════════════════════════════════════════════════ per screen
class MediaGL:
    """One screen's media: the source's GL half, the look runner and the textures all looks read.

    Made at the first feed or mesh on this screen. Its context must be current for every call.
    """

    def __init__(self, header: str, gles: bool, atlas_tex: int, hist_tex: int):
        global CURRENT
        self.ctx = Context(header, gles)
        CURRENT = self.ctx
        self.atlas_tex, self.hist_tex = atlas_tex, hist_tex
        self.runner = LookRunner(self.ctx)
        self.runner.hist_tex = hist_tex
        self.blue = GL.glGenTextures(1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.blue)
        GL.glPixelStorei(GL.GL_UNPACK_ALIGNMENT, 1)
        GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, GL.GL_R8, 64, 64, 0, GL.GL_RED, GL.GL_UNSIGNED_BYTE, blue_noise())
        for k, v in ((GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST), (GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST),
                     (GL.GL_TEXTURE_WRAP_S, GL.GL_REPEAT), (GL.GL_TEXTURE_WRAP_T, GL.GL_REPEAT)):
            GL.glTexParameteri(GL.GL_TEXTURE_2D, k, v)
        self.runner.blue_tex = self.blue
        # An empty vertex array: the passes draw from gl_VertexID, and a core profile draws nothing
        # without one bound.
        self.vao = GL.glGenVertexArrays(1)
        self.source = None                  # the Source that sgl belongs to
        self.sgl = None
        self.look, self.params = None, {}   # what the last draw used
        self.prof: Profiler | None = None
        # The last source as (source, sgl, look, params), shown until the new one has a frame.
        self.old = None
        self.error = ""
        self.said: set[str] = set()
        self.drawn = False

    def _say(self, msg: str) -> None:
        if msg not in self.said:
            self.said.add(msg)
            log(msg)

    def ready(self, app) -> bool:
        st = app.media
        return bool(st and st.source and st.source.ready() and st.look)

    def draw(self, app, w: float, h: float, px: float, dim: float, show: float) -> bool:
        """Draw one frame into the framebuffer that is bound. False if there is nothing to show yet.

        The caller then draws the last wallpaper (Scenes.draw). Between two sources, the last
        picture stays, in its own look, until the new source has a frame.
        """
        global CURRENT
        CURRENT = self.ctx
        was_vao = gl_int(GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING))
        GL.glBindVertexArray(self.vao)
        try:
            return self._draw(app, w, h, px, dim, show)
        finally:
            GL.glBindVertexArray(was_vao)

    def _draw(self, app, w: float, h: float, px: float, dim: float, show: float) -> bool:
        st = app.media
        app.atlas_tex = self.atlas_tex
        want = PROFILE or time.monotonic() < getattr(app, "prof_until", 0.0)
        if want and self.prof is None and not self.ctx.gles:
            self.prof = Profiler(PROFILE)
        elif not want and self.prof is not None and not getattr(app, "bench_replies", None):
            self.prof.close()
            self.prof = None
        self.runner.prof = self.prof
        if self.prof is not None:
            backend = (st.source.status().get("backend", "") if st and st.source else "")
            self.prof.begin(f"{st.kind if st else ''}/{st.look.id if st and st.look else ''} ({backend})")
        try:
            return self._draw_media(app, w, h, px, dim, show)
        finally:
            if self.prof is not None:
                self.prof.end()

    def _draw_media(self, app, w: float, h: float, px: float, dim: float, show: float) -> bool:
        st = app.media
        if st is not None:
            st.screen = (float(w), float(h))
        src = st.source if st else None
        if src is not self.source:
            if self.sgl is not None:
                if self.old is not None:
                    self.old[1].close()
                self.old = (self.source, self.sgl, self.look, self.params)
            self.sgl, self.source = None, src
            if src is not None:
                self.sgl = src.gl()
        look = st.look if st else None
        frame = self.sgl.prepare(app, int(w), int(h), px, look) if self.sgl and look else None
        if self.prof is not None:
            self.prof.mark("prep")
        sgl, params = self.sgl, (st.params if st else {})
        if frame is None and self.old is not None:
            _src, sgl, look, params = self.old
            frame = sgl.prepare(app, int(w), int(h), px, look) if look else None
        elif frame is not None and self.old is not None:
            self.old[1].close()
            self.old = None
        if frame is None:
            return False
        if sgl is self.sgl:
            self.look, self.params = look, params
        fbo = sgl.fbo_of(frame) if hasattr(sgl, "fbo_of") else 0
        # The old source's picture gets no layers: they belong to the new look.
        stack = st.stack() if st and sgl is self.sgl else ()
        # DETECT and the boxes layer share the tracker.
        tracking = look.id == "detect" or any(m.id == "boxes" for m, _p, _x in stack)
        extra = dict(frame.extra or {})
        if tracking and st:
            extra.update(st.tracker.uniforms(frame.t, int(st.params.get("boxes", 8)) if look.id == "detect" else 8))
        hist = None
        deep = max((m for m, _p, _x in stack), key=lambda m: m.history, default=None)
        if deep is not None and deep.history > look.history:
            hist = (deep.history, look.history_scale if look.history else deep.history_scale)
        try:
            try:
                reads = self.runner.run(look, params, frame, app, w, h, px, dim, show, sgl, fbo, extra=extra,
                                        history=hist, layers=stack)
            except RuntimeError as e:
                if not stack:
                    raise
                # Something here can't be drawn. Try the look without its layers. If it draws, the
                # layers are at fault, else the handler below says why.
                reads = self.runner.run(look, params, frame, app, w, h, px, dim, show, sgl, fbo, extra=extra)
                self._say(str(e))
                st.layers_failed([m for m, _p, _x in stack], str(e))
        except RuntimeError as e:
            # Log the reason once and draw the fallback look.
            self._say(str(e))
            st.look_failed(look, str(e))
            fb = st.look
            if fb is None or fb is look:
                return False
            reads = self.runner.run(fb, {}, frame, app, w, h, px, dim, show, sgl, fbo, extra=frame.extra)
        for _name, data, size, t in reads:
            if st:
                sens = float(st.params.get("sensitivity", 0.5)) if look.id == "detect" else 0.5
                st.tracker.feed(data, size, t, sens)
        self.drawn = True
        return True

    def layers_over(self, app, scene: str, w: float, h: float, px: float, dim: float, show: float) -> None:
        """Draw a procedural scene's layers over the picture that has just been drawn."""
        global CURRENT
        st = app.media
        stack = st.scene_over.now() if st is not None else ()
        if not stack:
            return
        CURRENT = self.ctx
        app.atlas_tex = self.atlas_tex
        was_vao = gl_int(GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING))
        GL.glBindVertexArray(self.vao)
        frame = Frame(0, (4, 4), app.clock(), False)
        try:
            self.runner.run(lookmeta.scene_base(scene), {}, frame, app, w, h, px, dim, show, prep=False, layers=stack)
        except Exception as e:  # noqa: BLE001  (without its layers, the scene goes on)
            self._say(str(e))
            st.scene_over.failed([m for m, _p, _x in stack], str(e))
        finally:
            GL.glDisable(GL.GL_BLEND)
            GL.glBindVertexArray(was_vao)

    def scene(self, app, w: float, h: float, px: float, dim: float, show: float) -> bool:
        """Draw the user's own scene with its layers. False if the driver refuses it (MediaState.scene_failed)."""
        global CURRENT
        st = app.media
        look, params = st.scene, st.scene_params
        CURRENT = self.ctx
        app.atlas_tex = self.atlas_tex
        was_vao = gl_int(GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING))
        GL.glBindVertexArray(self.vao)
        self.runner.prof = None
        frame = Frame(0, working_size(w, h, look), app.clock(), False)
        try:
            stack = st.scene_over.now()
            try:
                self.runner.run(look, params, frame, app, w, h, px, dim, show, prep=False, layers=stack)
            except RuntimeError as e:
                if not stack:
                    raise
                self.runner.run(look, params, frame, app, w, h, px, dim, show, prep=False)
                self._say(str(e))
                st.scene_over.failed([m for m, _p, _x in stack], str(e))
        except RuntimeError as e:
            self._say(str(e))
            st.scene_failed(str(e))
            return False
        finally:
            GL.glDisable(GL.GL_BLEND)
            GL.glBindVertexArray(was_vao)
        return True

    def rest(self) -> None:
        """Free the model, frames and textures when a scene is shown. The compiled looks stay."""
        if self.old is None and self.sgl is None:
            return
        for sgl in (self.old[1] if self.old is not None else None, self.sgl):
            if sgl is not None:
                sgl.close()
        self.old = self.sgl = self.source = None
        self.runner.forget()

    def close(self) -> None:
        if self.prof is not None:
            self.prof.close()
            self.prof = None
        self.rest()
        self.runner.close()
        if self.blue:
            GL.glDeleteTextures([self.blue])
            self.blue = 0
        if self.vao:
            GL.glDeleteVertexArrays(1, [self.vao])
            self.vao = 0


# ═══════════════════════════════════════════════════════════════════════════ reels
TRANSITIONS = {"cut": 0.0, "fade": 0.6, "slant": 0.7, "glitch": 0.4}      # seconds
TRANSITION_KINDS = {"fade": 0, "slant": 1, "glitch": 2}


def reel_file(rid: str) -> dict | None:
    """Return a reel by id: from the library, which checks it, else its file in CONF/reels."""
    lib = library()
    if lib is not None and hasattr(lib, "reels"):
        try:
            return lib.reels().get(rid)
        except Exception:  # noqa: BLE001
            pass
    try:
        r = json.loads((CONF / "reels" / f"{rid}.json").read_text())
        return r if isinstance(r, dict) else None
    except (OSError, ValueError):
        return None


class Reel:
    """A reel being played: which item, how long it has been shown, what comes next and how.

    Time counts only while the wallpaper is visible, as for a clip. The place is kept in
    RUN/wall-reel.json, so that a restart goes on with the same item. TransitionGL draws the
    transitions. No GL and no GTK here.
    """

    def __init__(self, rid: str, reel: dict, run_dir: Path):
        self.id = rid
        self.name = reel.get("name") or rid
        self.items = [i for i in reel.get("items", []) if isinstance(i, dict)] or [{"kind": "scene", "scene": "rain"}]
        self.order = reel.get("order", "loop")
        self.transition = reel.get("transition", "cut") if reel.get("transition") in TRANSITIONS else "cut"
        self.on_kick = bool(reel.get("on_kick", True))
        self.pos_file = run_dir / "wall-reel.json"
        self.index, self.t, self.seed = 0, 0.0, int(time.time()) & 0xFFFF
        self.queue: list[int] = []
        self.serial = 0                     # counts switches; at each, a screen starts its transition
        self.trans = ("cut", 0.0)           # the last switch's kind and seconds
        self.look_i = 0
        self.leaving = None                 # called before a switch that is no cut
        try:
            pos = json.loads(self.pos_file.read_text())
            if pos.get("reel") == rid and 0 <= int(pos.get("index", 0)) < len(self.items):
                self.index, self.t, self.seed = int(pos["index"]), float(pos.get("t", 0.0)), int(pos.get("seed", 0))
                self.queue = [i for i in pos.get("queue", []) if isinstance(i, int) and 0 <= i < len(self.items)]
        except (OSError, ValueError, TypeError):
            pass
        self.saved = time.monotonic()

    def go_on(self, was: Reel) -> bool:
        """Go on from `was`, this reel before its file was edited. True if its item isn't in it.

        The same item goes on at its new index, the nearest of several alike, also if its settings
        changed. Without it, the item now at its index starts, or the first if there is none.
        """
        def what(it: dict) -> tuple:
            return it.get("kind", "scene"), *(it.get(k) for k in ("scene", "clip", "model", "path"))
        old, n = was.raw(), len(self.items)
        same = [i for i in range(n) if self.items[i] == old] or [i for i in range(n) if what(self.items[i]) == what(old)]
        self.index = min(same, key=lambda i: abs(i - was.index), default=was.index if was.index < n else 0)
        self.t, self.look_i = (was.t, was.look_i) if same else (0.0, 0)
        self.serial, self.trans = was.serial, was.trans
        self.queue = list(was.queue) if self.items == was.items else []     # a shuffle's queue holds indices
        return not same

    # the item -----------------------------------------------------------------------
    def raw(self) -> dict:
        return self.items[self.index % len(self.items)]

    def item(self) -> dict:
        """Return the current item, with the look of the moment in place of "cycle" or "shuffle"."""
        it = dict(self.raw())
        looks = [x for x in it.get("looks", []) if isinstance(x, str)]
        if it.get("look") in ("cycle", "shuffle") and looks:
            if it["look"] == "cycle":
                it["look"] = looks[self.look_i % len(looks)]
            else:
                it["look"] = looks[int(h_rand(self.seed * 31 + self.index * 7 + self.look_i) * len(looks))]
        elif it.get("look") in ("cycle", "shuffle"):
            it.pop("look")
        it.pop("dur", None)
        it.pop("transition", None)
        return it

    def peek(self) -> dict:
        """Return the next item, as item() will when it starts, but without a shuffled look."""
        it = dict(self.items[self._next_index(peek=True) % len(self.items)])
        looks = [x for x in it.get("looks", []) if isinstance(x, str)]
        if it.get("look") in ("cycle", "shuffle"):
            if looks and it["look"] == "cycle":
                it["look"] = looks[0]
            else:
                it.pop("look")
        it.pop("dur", None)
        it.pop("transition", None)
        return it

    def kind(self) -> str:
        k = self.raw().get("kind", "scene")
        return k if k in ("scene", "feed", "mesh") else "scene"

    def scene(self) -> str:
        """Return what the wallpaper draws for it: a scene's id, "feed" or "mesh"."""
        return self.raw().get("scene", "rain") if self.kind() == "scene" else self.kind()

    def length(self, source=None) -> float:
        """Return the item's length in seconds, 60 by default.

        `dur` is a number, "clip" (one play), "3x" (3 plays) or "rig" (one cycle of the rig).
        """
        d = self.raw().get("dur", 60)
        if isinstance(d, (int, float)) and not isinstance(d, bool):
            return max(1.0, float(d))
        d = str(d).strip().lower()
        clip = float(getattr(source, "info", {}).get("duration") or 0.0) if source is not None else 0.0
        if d == "clip":
            return clip or 10.0
        if d.endswith("x") and d[:-1].isdigit():
            return int(d[:-1]) * (clip or 10.0)
        if d == "rig":
            return float(getattr(source, "period", 0.0) or 60.0)
        try:
            return max(1.0, float(d.rstrip("s")))
        except ValueError:
            return 60.0

    def left(self, source=None) -> float:
        return self.length(source) - self.t

    # time ---------------------------------------------------------------------------
    def advance(self, dt: float, visible: bool, source=None, music: bool = False, kick: bool = False) -> str:
        """Move the time on by dt if visible. Return "switch" (the next item), "look" or ""."""
        if not visible or dt <= 0:
            return ""
        self.t += dt
        it = self.raw()
        if it.get("look") in ("cycle", "shuffle") and it.get("looks"):
            every = float(it.get("every") or 10.0)
            li = int(self.t // max(2.0, every))
            if li != self.look_i:
                self.look_i = li
                return "look"
        over = self.t - self.length(source)
        if over >= 0:
            # With music on, wait up to 2 s for a kick to cut on.
            if self.on_kick and music and not kick and over < 2.0:
                return ""
            self.step(1)
            return "switch"
        if time.monotonic() - self.saved > 10.0:
            self.save()
        return ""

    def _next_index(self, peek: bool = False) -> int:
        n = len(self.items)
        if self.order != "shuffle" or n < 3:
            return (self.index + 1) % n
        if not self.queue:
            # A new round: every item once, and not the last one shown at the start.
            q = sorted(range(n), key=lambda i: h_rand(self.seed * 131 + i))
            if q[0] == self.index:
                q.append(q.pop(0))
            if peek:
                return q[0]
            self.queue = q
            self.seed = (self.seed * 1103515245 + 12345) & 0xFFFF
        return self.queue[0] if peek else self.queue.pop(0)

    def step(self, k: int) -> None:
        """Go to the next (k = 1) or the previous (k = -1) item now."""
        index = self._next_index() if k >= 0 else (self.index - 1) % len(self.items)
        t = self.items[index].get("transition") or self.transition
        t = t if t in TRANSITIONS else "cut"
        if t != "cut" and self.leaving is not None:
            self.leaving()
        self.index, self.t, self.look_i = index, 0.0, 0
        self.trans = (t, TRANSITIONS[t])
        self.serial += 1
        self.save()

    def turns(self) -> bool:
        """Return whether any switch in this reel is more than a cut."""
        return any((i.get("transition") or self.transition) in TRANSITION_KINDS for i in self.items)

    def save(self) -> None:
        self.saved = time.monotonic()
        try:
            self.pos_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.pos_file.with_name(f".{self.pos_file.name}.{os.getpid()}")
            tmp.write_text(json.dumps({"reel": self.id, "index": self.index, "t": round(self.t, 2),
                                       "seed": self.seed, "queue": self.queue}))
            os.replace(tmp, self.pos_file)
        except OSError:
            pass


def h_rand(n: int) -> float:
    """Return a repeatable 0 to 1 from an integer, so that a restart shuffles alike."""
    x = (n * 2654435761) & 0xFFFFFFFF
    x ^= x >> 15
    x = (x * 2246822519) & 0xFFFFFFFF
    x ^= x >> 13
    return x / 0xFFFFFFFF


class TransitionGL:
    """One screen's transitions, composited by looks/transitions.glsl.

    keep() takes the outgoing picture just before the switch. Then in each frame the incoming item is
    drawn into a texture, begin(), and composite() mixes the two.
    """

    def __init__(self, header: str, gles: bool):
        ctx = Context(header, gles)
        src = (LOOKS / "transitions.glsl").read_text()
        self.prog = ctx.compile(FULLSCREEN_VS, src, with_lib=True)
        self.loc = {n: GL.glGetUniformLocation(self.prog, n) for n in
                    ("uFrom", "uTo", "uP", "uKind", "uScreen", "uPx", "uHead")}
        GL.glUseProgram(self.prog)
        GL.glUniform1i(self.loc["uFrom"], UNITS["uFrom"])
        GL.glUniform1i(self.loc["uTo"], UNITS["uTo"])
        GL.glUseProgram(0)
        self.size = (0, 0)
        self.src = self.dst = None          # Targets: the outgoing still, the incoming item
        self.kept: tuple[int, int] | None = None        # the size of the picture in src, if keep() took one
        self.vao = GL.glGenVertexArrays(1)

    def _alloc(self, w: int, h: int) -> None:
        if (w, h) == self.size:
            return
        for t in (self.src, self.dst):
            if t:
                t.close()
        self.src = Target((w, h), GL.GL_RGBA8, False, False)
        self.dst = Target((w, h), GL.GL_RGBA8, True, False)
        self.size, self.kept = (w, h), None

    def keep(self, w: int, h: int, turning: bool, draw) -> None:
        """Take the picture that a transition starts from: what draw() draws into the framebuffer bound.

        turning: that picture is itself a transition's, which reads both textures here.
        """
        self._alloc(w, h)
        self.kept = None
        into = Target((w, h), GL.GL_RGBA8, True, False) if turning else self.dst
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, into.fbo)
        GL.glViewport(0, 0, w, h)
        draw()
        if turning:
            self.src.close()
            self.src = into
        else:                               # dst has the depth that some scenes need, src doesn't
            GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, into.fbo)
            GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, self.src.fbo)
            GL.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
        self.kept = (w, h)

    def begin(self, w: int, h: int) -> int:
        """Bind the texture for the incoming item. Return the framebuffer for composite()."""
        self._alloc(w, h)
        screen = gl_int(GL.glGetIntegerv(GL.GL_DRAW_FRAMEBUFFER_BINDING))
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.dst.fbo)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT | GL.GL_DEPTH_BUFFER_BIT)
        return screen

    def composite(self, screen: int, kind: str, p: float, app, px: float) -> None:
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, screen)
        was = gl_int(GL.glGetIntegerv(GL.GL_VERTEX_ARRAY_BINDING))
        GL.glBindVertexArray(self.vao)
        GL.glUseProgram(self.prog)
        GL.glUniform1f(self.loc["uP"], max(0.0, min(1.0, p)))
        GL.glUniform1i(self.loc["uKind"], TRANSITION_KINDS.get(kind, 0))
        GL.glUniform2f(self.loc["uScreen"], float(self.size[0]), float(self.size[1]))
        GL.glUniform1f(self.loc["uPx"], px)
        GL.glUniform3f(self.loc["uHead"], *app.col["uHead"])
        GL.glActiveTexture(GL.GL_TEXTURE0 + UNITS["uFrom"])
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.src.tex)
        GL.glActiveTexture(GL.GL_TEXTURE0 + UNITS["uTo"])
        GL.glBindTexture(GL.GL_TEXTURE_2D, self.dst.tex)
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glUseProgram(0)
        GL.glBindVertexArray(was)

    def close(self) -> None:
        for t in (self.src, self.dst):
            if t:
                t.close()
        if self.prog:
            GL.glDeleteProgram(self.prog)
        GL.glDeleteVertexArrays(1, [self.vao])
        self.prog, self.src, self.dst = 0, None, None


# ═══════════════════════════════════════════════════════════════════════════ per process
def notify(title: str, body: str) -> None:
    """Send a notification without waiting. common.notify.ask() waits for an answer."""
    try:
        from common.cards import reading_time
        from gi.repository import Gio, GLib

        def sent(bus, res):
            try:
                bus.call_finish(res)
            except GLib.Error:
                pass

        def got(_src, res):
            try:
                bus = Gio.bus_get_finish(res)
            except GLib.Error:
                return
            bus.call("org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                     "org.freedesktop.Notifications", "Notify",
                     GLib.Variant("(susssasa{sv}i)", ("Wallpaper", 0, "", title, body, [],
                                                          {"desktop-entry": GLib.Variant("s", "digitalis")},
                                                          reading_time(title + body))),
                     None, Gio.DBusCallFlags.NONE, 5000, None, sent)
        Gio.bus_get(Gio.BusType.SESSION, None, got)
    except Exception as e:  # noqa: BLE001  (never worth a crash)
        log(f"can't notify: {e}")


def library():
    """Return library.py's module, or None if it is missing."""
    try:
        import library as lib  # noqa: PLC0415
        return lib
    except ImportError:
        return None


def item_title(item: dict) -> str:
    """Return the name of a feed's clip or a mesh's model, as the library has it ("Bad Apple").

    For a file played by path it is the file's name, and without any name the id.
    """
    ident = str(item.get("clip") or item.get("model") or "")
    if not ident and item.get("path"):
        return Path(str(item["path"])).stem
    try:
        from common import labels  # noqa: PLC0415
        lib = library()
        index = lib.load(with_reels=False) if lib is not None else {}
        full = labels.item_name({k: v for k, v in item.items() if k != "look"}, index, look=False)
        kind = dict(labels.KINDS).get(item.get("kind", ""), "")
        return full[len(kind) + len(labels.SEP):] if kind and full.startswith(kind + labels.SEP) else full
    except Exception:  # noqa: BLE001  (never worth a failed wallpaper)
        return ident


def resolve(item: dict) -> tuple[dict, str, dict]:
    """Return (the cleaned item, "" or why it can't play, the library's entry for it)."""
    if item.get("path") or item.get("clip") == "test-pattern":
        return dict(item), "", {}
    try:
        lib = library()
        index = lib.load(with_reels=False)
        clean, reason = lib.resolve(item, index)
        reason = reason.partition("\n")[0]          # the lines below it are for a terminal
        table, ident = ("clips", "clip") if item.get("kind") == "feed" else ("models", "model")
        return dict(clean), reason, dict(index[table].get(clean.get(ident)) or {})
    except Exception as e:  # noqa: BLE001  (a fault there must not stop the wallpaper)
        return dict(item), f"library: {e}", {}


def asked_look(item: dict, entry: dict) -> str:
    """Return the look's id: the item's own, else the library's last one, else the kind's."""
    return str(item.get("look") or entry.get("look") or DEFAULT_LOOK[item["kind"]]).lower()


def asked_layers(item: dict) -> list[str]:
    """Return the item's layers. A feed's `overlay` is an older way to ask for the boxes layer."""
    return lookmeta.stack_ids(item.get("layers")) + (["boxes"] if item["kind"] == "feed" and item.get("overlay") else [])


def file_stamp(path) -> tuple | None:
    """Return a file's dates and size, or None if it isn't there."""
    try:
        st = Path(str(path)).expanduser().stat()
        return st.st_mtime_ns, st.st_ctime_ns, st.st_size
    except (OSError, RuntimeError, ValueError):     # an unknown ~user, a NUL in the name
        return None


def stands_on(item: dict, clean: dict, reason: str, entry: dict) -> dict:
    """Return the state of all that an item depends on, with None or "" for what is missing.

    That is the library's reason, the file it plays, the files that one was made from, and the files
    of its look and layers. A change in it is a reason to try again.
    """
    paths = [clean.get("path"), *(entry.get(k) for k in ("play_path", "proxy", "baked", "path", "src"))]
    looks, layers = lookmeta.looks(item["kind"]), lookmeta.layers(item["kind"])
    effects = [("look", asked_look(item, entry), looks), *(("layer", i, layers) for i in asked_layers(item))]
    return {"library": reason, **{str(p): file_stamp(p) for p in paths if p},
            **{(role, i): look_file(table[i]) if i in table else None for role, i, table in effects}}


def slug(name: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower()).strip("-")
    s = re.sub(r"-(h264|h265|hevc|avc|vp9|av1|x264|x265)$", "", s)
    return s or "clip"


class Tracker:
    """DETECT's tracker, on the CPU: boxes that follow the blobs of the motion mask.

    The mask is 96 x 60, read back from the GPU two frames late. Blobs are matched to boxes by
    overlap, best first. A box is shown from its third blob on. It glides on at its velocity, is drawn
    gently to its blob, whose sides jump by whole cells, and fades out in the KEEP seconds after its
    last one. A feed takes tens of microseconds, because `re` finds the runs.
    """

    KEEP = 0.5                              # seconds a box lasts without a blob
    AHEAD = 0.15                            # seconds it glides on without one
    MIN_CELLS = 4
    SURE = 3                                # blobs before a box is shown: one alone is mostly noise

    def __init__(self):
        self.tracks: list[dict] = []
        self.next_id = 1
        self.t = None

    @staticmethod
    def blobs(mask: bytes, size: tuple[int, int], stride: int = 4) -> list[list[float]]:
        """Return the blobs of cells with R > 127, joined also by corners: [x0, y0, x1, y1, cells].

        The corners are in uv.
        """
        w, h = size
        on = mask[::stride].translate(bytes(0 if i < 128 else 1 for i in range(256)))
        parent: list[int] = []
        runs: list[list[int]] = []             # [x0, x1, y, root]

        def find(i: int) -> int:
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        prev: list[int] = []
        for y in range(h):
            row = on[y * w:(y + 1) * w]
            cur = []
            k = 0                               # both rows' runs are in order, so one pass does
            for m in re.finditer(b"\x01+", row):
                x0, x1 = m.span()
                i = len(runs)
                runs.append([x0, x1, y])
                parent.append(i)
                while k < len(prev) and runs[prev[k]][1] < x0:
                    k += 1
                j = k
                while j < len(prev) and runs[prev[j]][0] <= x1:   # touches a run below
                    a, b = find(i), find(prev[j])                 # also by a corner
                    if a != b:
                        parent[a] = b
                    j += 1
                cur.append(i)
            prev = cur
        boxes: dict[int, list[float]] = {}
        for i, (x0, x1, y) in enumerate(runs):
            r = find(i)
            b = boxes.get(r)
            if b is None:
                boxes[r] = [x0, y, x1, y + 1, x1 - x0]
            else:
                b[0], b[1], b[2], b[3], b[4] = min(b[0], x0), min(b[1], y), max(b[2], x1), max(b[3], y + 1), b[4] + x1 - x0
        return [[b[0] / w, b[1] / h, b[2] / w, b[3] / h, b[4]] for b in boxes.values()]

    @staticmethod
    def iou(a, b) -> float:
        ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
        iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
        inter = ix * iy
        union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
        return inter / union if union > 0 else 0.0

    def feed(self, mask: bytes, size: tuple[int, int], t: float, sensitivity: float = 0.5) -> None:
        if self.t is not None and t <= self.t:
            if t < self.t - 1.0:                # back in time: a new clip or a seek
                self.tracks = []
            else:
                return                          # another screen's copy of the same frame
        dt = 0.0 if self.t is None else min(0.5, t - self.t)
        self.t = t
        # Only the largest: the matching is quadratic, and a frame of noise has hundreds.
        blobs = sorted((b for b in self.blobs(mask, size) if b[4] >= self.MIN_CELLS), key=lambda b: -b[4])[:24]
        pairs = sorted(((self.iou(tr["box"], b), i, j) for i, tr in enumerate(self.tracks) for j, b in enumerate(blobs)
                        if tr["box"][0] < b[2] and b[0] < tr["box"][2] and tr["box"][1] < b[3] and b[1] < tr["box"][3]),
                       reverse=True)
        used_t, used_b = set(), set()
        for score, i, j in pairs:
            if score < 0.05 or i in used_t or j in used_b:
                continue
            used_t.add(i)
            used_b.add(j)
            tr, b = self.tracks[i], blobs[j]
            was = self.ahead(tr, t)
            off = [c - a for a, c in zip(was, b[:4])]
            tr["box"] = [a + o * 0.15 for a, o in zip(was, off)]
            if dt > 0:                          # (an alpha-beta filter)
                tr["v"] = [v + (off[k] + off[k + 2]) / 2 * 0.03 / dt for k, v in enumerate(tr["v"])]
            tr["cells"] += (b[4] - tr["cells"]) * 0.2           # evenly, as the largest ones are shown
            tr["seen"], tr["n"] = t, tr["n"] + 1
            if tr["n"] == self.SURE:
                tr["born"] = t
        for j, b in enumerate(blobs):
            if j not in used_b:
                self.tracks.append({"id": self.next_id, "box": b[:4], "v": [0.0, 0.0], "born": t, "seen": t, "cells": b[4], "n": 1})
                self.next_id = self.next_id % 99 + 1
        # Follow at most 32: the largest, then those seen last.
        self.tracks = sorted((tr for tr in self.tracks if t - tr["seen"] <= self.KEEP),
                             key=lambda tr: (-tr["cells"], -tr["seen"]))[:32]

    def ahead(self, tr: dict, t: float) -> list[float]:
        """Return where a box is at t, by its velocity. The mask is a few frames behind the picture."""
        s = min(max(t - tr["seen"], 0.0), self.AHEAD)
        return [a + tr["v"][k % 2] * s for k, a in enumerate(tr["box"])]

    def uniforms(self, t: float, n: int = 8) -> dict:
        """Return the n largest boxes: uTrk (uv), uTrkMeta (id, velocity in uv/s, age), uTrkN.

        The shader fades a box in by its age. For one about to go, this is the time it has left.
        """
        live = sorted((tr for tr in self.tracks if tr["n"] >= self.SURE and t - tr["seen"] <= self.KEEP), key=lambda tr: -tr["cells"])
        live = live[:max(0, min(16, n))]
        boxes, meta = [], []
        for tr in live:
            boxes += self.ahead(tr, t)
            meta += [float(tr["id"]), tr["v"][0], tr["v"][1], max(0.0, min(t - tr["born"], tr["seen"] + self.KEEP - t))]
        pad = 16 - len(live)
        return {"uTrk": tuple(boxes + [0.0] * 4 * pad), "uTrkMeta": tuple(meta + [0.0] * 4 * pad),
                "uTrkN": float(len(live))}


def look_file(look: lookmeta.LookMeta) -> tuple:
    """Return a look's file and date: a broken look is tried again once this has changed."""
    return str(look.path), look.mtime


def _but_settings(item: dict | None) -> dict:
    return {k: v for k, v in (item or {}).items() if k != "params"}


class Stack:
    """The layers over a look or a scene, one stack for the process: with parameters and levels.

    A layer fades in or out over MIX_TIME while the picture under it stays. A new picture starts
    with its layers at full level.
    """

    def __init__(self):
        self.layers: list[lookmeta.LookMeta] = []     # as asked for, in drawing order
        self.params: dict[str, dict] = {}
        self.mix: dict[str, float] = {}               # each layer's level, 0 to 1
        self.fading: dict[str, lookmeta.LookMeta] = {}    # removed, and drawn until the level is 0
        self.base: tuple = ()                         # the look or scene under them (look_file)
        self.broken: set[tuple] = set()               # stacks that failed to build (_files)

    def _files(self, layers) -> tuple:
        """Return what a broken stack is remembered by: its files and its base's.

        So its layers are still tried elsewhere, and the stack again once one of its files changes.
        """
        return self.base, *(look_file(m) for m in layers)

    def want(self, source: str, base: lookmeta.LookMeta | None, given, params, cut: bool) -> None:
        """Ask for the stack `given` (ids, or "a+b") over `base`. cut: without fades."""
        ids, clean = ([], {}) if base is None or not given else lookmeta.clean_stack(source, base, given, params)
        known = lookmeta.layers(source) if ids else {}
        was = {m.id: m for m in self.layers}
        self.base = look_file(base) if base is not None else ()
        self.layers = [known[i] for i in ids if i in known]
        if self._files(self.layers) in self.broken:
            self.layers = []
        self.params = clean
        now = {m.id for m in self.layers}
        if cut:
            self.mix, self.fading = dict.fromkeys(now, 1.0), {}
            return
        for lid, m in was.items():
            if lid not in now and self.mix.get(lid, 0.0) > 0.0 and base is not None and lookmeta.stackable(m, base, source):
                self.fading[lid] = m
        for lid in now:
            self.fading.pop(lid, None)
            self.mix.setdefault(lid, 0.0)
        self.mix = {k: v for k, v in self.mix.items() if k in now or k in self.fading}

    def step(self, dt: float) -> None:
        if not self.mix or dt <= 0.0:
            return
        step = dt / MIX_TIME
        on = {m.id for m in self.layers}
        for lid in list(self.mix):
            self.mix[lid] = min(1.0, max(0.0, self.mix[lid] + (step if lid in on else -step)))
            if lid not in on and self.mix[lid] <= 0.0:
                del self.mix[lid]
                self.fading.pop(lid, None)

    def now(self) -> tuple:
        """Return what to draw, in order: (layer, its parameters, its level). Fading ones too."""
        if not self.layers and not self.fading:
            return ()
        every = sorted([*self.layers, *self.fading.values()], key=lambda m: (m.slot, m.id))
        return tuple((m, self.params.get(m.id) or lookmeta.clean(m, None), self.mix.get(m.id, 1.0)) for m in every)

    def failed(self, layers: list, why: str) -> None:
        self.broken.add(self._files(layers))
        self.layers, self.fading, self.mix = [], {}, {}

    def moving(self, music: bool) -> bool:
        """Return whether the stack needs every frame: a layer moves, reacts to music or fades."""
        if self.fading or any(v < 1.0 for v in self.mix.values()):
            return True
        return any(m.motion == "always" or (music and lookmeta.react(m, lp) > 0) for m, lp, _x in self.now())


class MediaState:
    """The feed or mesh being shown, for the whole process: its source, look and parameters.

    want() is called again and again with the same item, up to 40 times a second while a slider
    moves, so it must change nothing then. New parameters apply live. Only a new clip or model opens
    a new source.
    """

    def __init__(self, app):
        self.app = app
        self.item: dict | None = None       # as asked for, by want()
        self.clean: dict = {}               # the same after the library's check
        self.kind = ""
        self.source = None
        self.src_key: tuple | None = None
        self.look: lookmeta.LookMeta | None = None
        self.params: dict = {}
        self.error = ""                     # why it can't play; the fallback scene is drawn
        self.broken: set[tuple] = set()     # looks that failed to build (look_file)
        self.serial = 0                     # counts changes; at each, the screens draw again
        self.asked: tuple = ("", ())        # the ids of the look and layers asked for
        self.on: dict = {}                  # what it depended on at the last try (stands_on)
        self.no_next: dict | None = None    # a reel's next item that prefetch() leaves alone
        self.held = False
        self.next = None                      # (key, source, look, item) opened by prefetch()
        self.screen = (2560.0, 1600.0)        # the last screen drawn, for a prefetch's size
        self.title = ""                       # the item's name without its look (item_title)
        self.tracker = Tracker()
        self.told: set = set()                # the (item, reason) pairs already notified
        self.over = Stack()                   # the layers over the feed's or mesh's look
        self.scene_over = Stack()             # the layers over a procedural scene
        self.scene_id: str | None = None
        self.scene: lookmeta.LookMeta | None = None     # the user's own, if it can be drawn
        self.scene_params: dict = {}
        self.scene_file: tuple | None = None  # its file, drawn or not (look_file)
        self.scene_broken: dict[tuple, str] = {}        # those that can't, and why
        # Renders and snapshots wait for each frame, so that the same --time gives the same picture.
        self.sync = bool(getattr(app.args, "render", None) or getattr(app.args, "snapshot", None))

    # looks ---------------------------------------------------------------------
    def _look_for(self, kind: str, want: str | None) -> lookmeta.LookMeta | None:
        looks = lookmeta.looks(kind)
        for lid in (want, DEFAULT_LOOK.get(kind), FALLBACK_LOOK):
            m = looks.get(lid or "")
            if m and not m.error and kind in m.sources and look_file(m) not in self.broken:
                if kind == "feed" and m.needs != "image":
                    continue
                return m
        return None

    def _dress(self, look: str | None, cut: bool) -> None:
        """Set the look, its parameters and the layers over it. Without `look`, take a fallback."""
        self.look = m = self._look_for(self.kind, look)
        self.params = lookmeta.clean(m, (self.clean.get("params") or {}).get(m.id)) if m else {}
        self.over.want(self.kind, m, self.asked[1], self.item.get("params"), cut)

    @property
    def layers(self) -> list:
        return self.over.layers

    def stack(self) -> tuple:
        return self.over.now()

    def layers_failed(self, layers: list, why: str) -> None:
        self.over.failed(layers, why)

    def scene_want(self, scene: str | None, given=None, params: dict | None = None) -> None:
        """Ask for a scene of the user's own and for the layers over any. None if no scene is shown.

        The layers fade if the scene stays.
        """
        base = lookmeta.scene_base(scene) if scene else None
        mine = base if base is not None and base.role == "scene" else None
        self.scene, self.scene_file = mine, look_file(mine) if mine is not None else None
        self.scene_params = lookmeta.clean(mine, (params or {}).get(mine.id)) if mine is not None else {}
        if self.scene_file in self.scene_broken:
            self.scene = None
        elif mine is not None and mine.error:
            self.scene_failed(f"{mine.name} couldn't be drawn. {lookmeta.fault(mine)}")
        cut = base is None or self.scene_id is None or self.held
        self.scene_id = scene
        self.scene_over.want("scene", base, given if base is not None else [], params, cut)

    def scene_failed(self, why: str) -> None:
        """Give up on the user's own scene until its file changes. Rain is drawn, and it's said once."""
        self.scene, self.scene_broken[self.scene_file] = None, why
        if ("scene", why) not in self.told and not self.sync:
            self.told.add(("scene", why))
            notify("Your scene couldn't be drawn", f"{why}\nShowing Rain · Spectrum for now.")

    @property
    def scene_error(self) -> str:
        return self.scene_broken.get(self.scene_file, "")

    def scene_motion(self) -> str:
        """Return how the user's own scene moves: "none" or "always"."""
        moves = self.scene is not None and (self.scene.motion != "none" or self.music() and lookmeta.react(self.scene, self.scene_params) > 0)
        return "always" if moves or self.scene_over.moving(self.music()) else "none"

    def look_failed(self, look: lookmeta.LookMeta, why: str) -> None:
        self.broken.add(look_file(look))
        if self.look is look:
            self._dress(None, cut=True)
            if self.look is None:
                self.failed(why)

    # the item ------------------------------------------------------------------
    def want(self, item: dict | None) -> None:
        if item == self.item and not self._short():
            return
        if not item or item.get("kind") not in MEDIA:
            self._close_source()
            self.serial += 1
            self.item, self.kind, self.clean, self.entry, self.look, self.error, self.title = None, "", {}, {}, None, "", ""
            return
        found = clean, reason, entry = resolve(item)
        on = stands_on(item, *found)
        same = _but_settings(item) == _but_settings(self.item) and on == self.on
        if same and (item == self.item or self.error):
            # What it depends on hasn't changed, and new parameters don't mend an item that can't
            # play. Trying again would start its decoder at each step of a slider.
            self.item = copy.deepcopy(item)
            return
        self.serial += 1
        self.no_next = None
        self.item, self.kind = copy.deepcopy(item), item["kind"]
        self.clean, self.entry, self.on = clean, entry, on
        self.asked = asked_look(item, entry), asked_layers(item)
        self.title = item_title(clean)
        key = self._key(clean)
        self._dress(self.asked[0], cut=key != self.src_key or self.held)
        self.error = self._by_name(reason) or ("" if self.look else "There's no effect here that can draw it.")
        if key == self.src_key and not self.error:
            self.source.update(clean)
            return
        self._close_source()
        if self.error:
            log(f"{self.kind}: {self.error}")
            return
        try:
            if self.next is not None and self.next[0] == key:
                # prefetch() has opened it, and its decoder runs already.
                self.source, self.next = self.next[1], None
                self.source.update(clean)
                self.source.hold(self.held)
            else:
                self.source = self._open(clean, entry)
            self.src_key = key
        except Exception as e:  # noqa: BLE001
            # A RuntimeError's text is meant for the user. Others go to the log.
            self.error = self._by_name(str(e)) if isinstance(e, RuntimeError) and str(e) else \
                f"{self.title or 'It'} couldn't be opened. wall.log has the details."
            log(f"{self.kind}: can't open: {type(e).__name__}: {e}")

    def _by_name(self, why: str) -> str:
        """Return the reason with the clip's or model's name in place of its id."""
        for ident in (str(self.clean.get(k) or "") for k in ("clip", "model")):
            if ident and self.title and ident != self.title:
                why = re.sub(rf"(?<![\w-]){re.escape(ident)}(?![\w-])", lambda _m: self.title, why)
        return why

    def _short(self) -> bool:
        """Return whether something asked for isn't shown: the item, its look or a layer.

        want() then tries again if anything the item depends on has changed.
        """
        return bool(self.error) or self.look is not None and (
            self.look.id != self.asked[0] or not {m.id for m in self.over.layers}.issuperset(self.asked[1]))

    def _open(self, clean: dict, entry: dict):
        """Return an open source for the item. If open() raises, close the source first."""
        src = self._make(clean["kind"], clean, self.sync)
        try:
            src.hold(self.held)
            src.open(clean, entry)
        except Exception:
            src.close()
            raise
        return src

    @staticmethod
    def _key(item: dict) -> tuple:
        if item.get("kind") == "mesh":
            # Not the rig, floor and parameters: MeshSource.update() applies those live, and a new
            # source would upload the whole model again.
            return ("mesh", item.get("model"), item.get("path"))
        return ("feed", item.get("clip"), item.get("path"))

    @staticmethod
    def _make(kind: str, item: dict, sync: bool = False):
        if kind == "feed":
            if item.get("clip") == "test-pattern" and not item.get("path"):
                return PatternSource()
            import video
            return video.VideoSource(sync=sync)
        try:
            import mesh
        except ImportError:
            raise RuntimeError("The part of Digitalis that draws models, mesh.py, isn't there.") from None
        return mesh.MeshSource()

    def prefetch(self, item: dict | None) -> None:
        """Open a reel's next item, about two seconds before its cut, so that a frame is ready then.

        None closes one that was opened.
        """
        if item is None or item.get("kind") not in MEDIA:
            self._drop_next()
            return
        if item == self.no_next:
            return
        if self.next is None or self.next[3] != item:
            clean, reason, entry = resolve(item)
            key = self._key(clean)
            self._drop_next()
            self.no_next = item                 # don't resolve it every frame; want() says why
            if reason or key == self.src_key:
                return
            try:
                self.next = (key, self._open(clean, entry), self._look_for(clean["kind"], asked_look(item, entry)), item)
            except Exception as e:  # noqa: BLE001  (want() tries again and reports it)
                log(f"{clean['kind']}: can't open the next item ahead: {e}")
                return
            self.no_next = None
        _key, src, look, _item = self.next      # already resolved, and this runs every frame
        if look is not None and hasattr(src, "prefetch"):
            src.prefetch(self.screen[0], self.screen[1], look, bool(getattr(self.app, "on_battery", False)))

    @staticmethod
    def _end(src) -> None:
        try:
            src.close()
        except Exception as e:  # noqa: BLE001
            log(f"closing a source: {e}")

    def _drop_next(self) -> None:
        if self.next is not None:
            self._end(self.next[1])
            self.next = None

    def _close_source(self) -> None:
        if self.source is not None:
            self._end(self.source)
        self.source = self.src_key = None

    # the wall's rules ------------------------------------------------------------
    def hold(self, on: bool, perf: bool = False) -> None:
        """Stop or resume the source. The last frame stays up.

        Held while nothing is drawn: locked, screens off or performance mode. A decoder ends after
        HELD_END seconds of it. With perf it ends at once, because a game needs the memory.
        """
        self.held = on
        if on:                                  # no frames to fade over, so finish the fades
            self.over.step(MIX_TIME)
            self.scene_over.step(MIX_TIME)
        if self.next is not None:
            self.next[1].hold(on)
        if self.source is not None:
            self.source.hold(on)
            if on and perf and hasattr(self.source, "end_now"):
                self.source.end_now()

    def advance(self, dt: float, visible: bool) -> None:
        seen = dt if visible and not self.held else 0.0
        self.over.step(seen)
        self.scene_over.step(seen)
        src = self.source
        if src is None:
            return
        src.advance(dt, visible and not self.held, self.app.audio_frame)
        st = src.status()
        if st.get("error"):
            self.failed(st["error"])

    def failed(self, why: str) -> None:
        """Give up on the item: close its source, say why in the tag, and notify once.

        The fallback scene is drawn instead. Each screen frees its GL half when it draws that.
        """
        self._close_source()
        self.error = why = self._by_name(why)
        # Keep what the files were when the item was opened: one changed since is a reason to try
        # again. A file missing now is noted as missing, so that its return is a reason too.
        now = stands_on(self.item, *resolve(self.item))
        self.on = {**now, **{k: v for k, v in self.on.items() if v and now.get(k)}}
        log(f"{self.kind}: {why}")
        key = (json.dumps(self.item, sort_keys=True), why)
        if key not in self.told and not self.sync:
            self.told.add(key)
            notify("That video won't play" if self.kind == "feed" else "That model won't draw",
                   f"{why}\nShowing Rain · Spectrum for now.")

    def music(self) -> bool:
        return self.app.audio_frame.get("music", 0.0) > 0.5

    def motion(self) -> str:
        if self.source is None or self.look is None:
            return "clip"
        m = self.source.motion(self.look, self.music())
        if self.music() and lookmeta.react(self.look, self.params) > 0:
            return "always"
        return "always" if self.over.moving(self.music()) else m

    def rate_cap(self, policy: float) -> float:
        """Return the highest rate a screen needs for this: a still look on a clip, the clip's."""
        m = self.motion()
        if m == "clip" and self.source is not None:
            f = self.source.clip_fps()
            return min(policy, f) if f > 0 else policy
        return policy

    def ready(self) -> bool:
        return bool(self.source and self.look and self.source.ready()) or bool(self.error)

    def status(self) -> dict:
        st = self.source.status() if self.source else {"val": "", "error": ""}
        if self.error:
            st = {**st, "error": self.error}
        return st

    def close(self) -> None:
        self._drop_next()
        self._close_source()
