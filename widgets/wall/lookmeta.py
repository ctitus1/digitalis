"""Read a wallpaper effect's header from its GLSL file: name, sources, parameters and passes.

Pure Python, without GL or GTK. media.py compiles what this reads. The manager and the command line
build their controls from it. In the code an effect is a "look".

A look is one file: looks/image/*.glsl or looks/mesh/*.glsl here, or the user's own in
~/.config/digitalis/wall/looks/, where one with a built-in's ID replaces it.

The header is a block of `//!` lines:

    //! look glyph                      the ID (default: the file's name)
    //! name "Glyph"
    //! about "The clip drawn in falling code"
    //! sources feed mesh               what it runs on: feed, mesh or both
    //! needs image                     image (the source's working image) | gbuffer | geometry
    //! scale 0.25                      the working image, as a fraction of the screen's sides
    //! history 0                       layers of uPast it reads (0: none); `history 32 0.5`:
    //!                                 at half the working image's size
    //! motion always                   none | clip | always (react > 0 with music makes it always)
    //! cost light                      what a frame takes the GPU, as `digitalis wall bench` measures it:
    //!                                 light (under 1 ms) | medium (under 3 ms) | heavy, at 1920x1080 on
    //!                                 an integrated GPU of 2024. For a layer, what it adds
    //! group code                      its family in a picker (GROUPS)
    //! use boxes tone                  libraries from looks/lib, all in one line: boxes (the perception
    //!                                 overlay), rain and letters (the code rain), tone (dark ramps),
    //!                                 stage (a model's ground, outline and ink)
    //! param density float 0.2 1.0 0.6 "Density"
    //! param steps   int   4 12 8      "Steps"
    //! param ink     enum  accent,fg accent "Ink"
    //! param edges   bool  on          "Edges"
    //!                                 (a unit may follow a number's label: "Angle" °)

What comes between the header and the first pass is in every pass (helpers).

`//! pass NAME TARGET [DRAW [N]] [OPTION...]` starts a pass. Its body is a fragment shader:

  TARGET  screen   the picture (GTK's framebuffer, or a transition's)
          work     a texture the size of the working image
          half, quarter, eighth   of the screen
          cells    one texel per glyph cell (22 logical px a row, 0.62 of that a column), RGBA32F
          feedback two textures at the working size, swapped every frame: uPrev is the last one
          WxH      a fixed size (DETECT's 96x60 motion mask)
          widexN   the screen's width by N rows: what is the same all the way up a column of pixels
          =NAME    the target of the earlier pass NAME, drawn on over what that pass left there
  DRAW    fullscreen (default) | points N | mesh | edges | samples | sensor | xray | shards
          (the source draws mesh and the rest: MeshGL, widgets/wall/mesh.py)
  OPTION  clear    colour 0 first, and depth 1 where a pass on that target tests it
          blend=over|add|max
          depth    test and write depth
          float    an RGBA16F texture
          float32  RGBA32F, unfiltered: a simulation's positions
          readback the CPU reads it, two frames late: DETECT
          new      drawn only when a new source image arrived; kept otherwise
          still    drawn only when the model has moved or changed, not the camera; kept otherwise
          swap     two textures, swapped every frame, uPrev the last one: `feedback` is `work swap`
          mip      mipmaps made after it is drawn: a later pass reads it blurred with textureLod

- DRAW and the options may also stand in the pass's body, on `//!` lines of their own.
- A vertex shader of its own goes between `//! vertex` and `//! fragment`, a geometry shader after
  `//! geometry` between them.
- A later pass reads an earlier one's texture as `uPass_NAME`; screen passes have none. An earlier
  pass reads a later one's as the last frame left it, so a simulation's steps can form a ring.

A layer is drawn over a base look (an item's "layers": ["rain", "scanlines"]). Built-in ones are in
looks/layer/. Its header adds:

    //! role layer
    //! sources feed mesh scene         what it is drawn over: feeds, meshes, procedural scenes
    //! slot 40                         its place in the stack: lower is drawn first (default 50)
    //! over any                        the base looks it is drawn over: any, or their IDs; image |
    //!                                 gbuffer | geometry for every look of that kind
    //! needs image                     only if it reads the picture (uSrc, uPast): on a mesh it
    //!                                 is then drawn only over an image look
    //! except detect                   base looks it is not drawn over

It may have passes, none of them to the screen, and after them one `//! layer` section that defines

    vec4 layer(vec2 frag)               what it does to the picture at this pixel: rgb is added,
                                        and a is how much of the picture under it is kept
                                        (picture * a + rgb: premultiplied "over" is a = 1 - alpha)

media.py compiles the layers into the base look's own last pass, where finish() applies them. If a
base look draws the screen in several passes, they get one more pass (see Built in media.py).
Each layer fades in and out by itself; it can read `uMix`, 0..1.

A scene is a wallpaper by itself, one of the user's own: the built-in scenes are Python modules. It
is a base look with nothing under it, so its header adds one line:

    //! role scene

It has no `sources`, `needs` or `history`, and it moves unless it says `//! motion none`. The rest is
the same: parameters, passes of which the last goes to the screen, and finish() at the end, which
also draws the layers over it. Its ID can't be a built-in scene's, a layer's or a word of
`digitalis wall`.
"""
from __future__ import annotations

import contextlib
import re
import shlex
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from common import labels  # noqa: E402
BUILTIN = HERE / "looks"
USER = labels.OWN_LOOKS

SOURCES = ("feed", "mesh")
NEEDS = ("image", "gbuffer", "geometry")
MOTIONS = ("none", "clip", "always")
COSTS = ("light", "medium", "heavy")
COST_MS = (1.0, 3.0)            # where medium and heavy begin, for a frame of COST_SIZE
COST_SIZE = (1920, 1080)
ROLES = ("base", "layer", "scene")
MAX_LAYERS = 4                  # each may hold a texture unit of the last pass
GROUPS = ("code", "points", "print", "colour", "glitch", "optics", "solid", "lines", "flow", "layers")
PASS_FLAGS = ("clear", "depth", "float", "float32", "readback", "new", "still", "swap", "mip")
TARGETS = ("screen", "work", "half", "quarter", "eighth", "cells", "feedback")
DRAWS = ("fullscreen", "points", "mesh", "edges", "samples", "sensor", "xray", "shards")
BLENDS = ("none", "over", "add", "max")
KINDS = ("float", "int", "enum", "bool")
ON = ("on", "true", "yes", "1")
OFF = ("off", "false", "no", "0")


@dataclass(frozen=True)
class Param:
    name: str
    kind: str                   # float | int | enum | bool
    lo: float
    hi: float
    default: object             # float, int, the enum's choice (str) or bool
    label: str
    choices: tuple = ()         # an enum's choices; the uniform is the index
    unit: str = ""              # written after a number: "°", " s"


@dataclass(frozen=True)
class Pass:
    name: str
    target: str                 # one of TARGETS, or "WxH"
    draw: str = "fullscreen"
    count: int = 0              # points N
    blend: str = "none"
    clear: bool = False
    depth: bool = False
    float: bool = False
    readback: bool = False
    new: bool = False
    still: bool = False
    swap: bool = False
    mip: bool = False
    float32: bool = False
    vertex: str = ""            # "" = the runner's full-screen triangle
    geometry: str = ""          # "" = none
    fragment: str = ""
    line: int = 0               # where the fragment shader starts, for the driver's log
    vertex_line: int = 0
    geometry_line: int = 0

    def size(self) -> tuple[int, int] | None:
        """Return a fixed target's size, None for the named ones."""
        m = re.fullmatch(r"(\d+)x(\d+)", self.target)
        return (int(m.group(1)), int(m.group(2))) if m else None

    def rows(self) -> int:
        """Return the rows of a `widexN` target, 0 for the others."""
        return int(self.target[5:]) if self.target.startswith("widex") else 0

    def onto(self) -> str:
        """Return the earlier pass whose target this one draws on (`=NAME`), "" for its own."""
        return self.target[1:] if self.target.startswith("=") else ""


@dataclass(frozen=True)
class LookMeta:
    id: str
    name: str
    about: str
    sources: tuple
    needs: str
    scale: float
    history: int
    motion: str
    cost: str
    params: tuple
    passes: tuple
    path: Path
    error: str = ""
    history_scale: float = 1.0
    shared: str = ""            # the code before the first pass, in every pass
    shared_line: int = 0
    line: int = 0               # where `error` is, 0 for the whole file
    user: bool = False
    uses: tuple = ()            # libraries from looks/lib it includes (`//! use boxes`)
    mtime: float = 0.0
    role: str = "base"          # base | layer | scene
    slot: int = 50              # a layer's place in the stack (lower first)
    over: tuple = ("any",)      # for a layer: IDs, any, image | gbuffer | geometry
    excepted: tuple = ()        # for a layer: base looks it doesn't go over
    group: str = ""             # its family in a picker (GROUPS)
    layer: str = ""             # for a layer: its `//! layer` section
    layer_line: int = 0
    # Header keys that nothing here knows.
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    def param(self, name: str) -> Param | None:
        return next((p for p in self.params if p.name == name), None)


class LookError(ValueError):
    @property
    def line(self) -> int:
        m = re.match(r"line (\d+): ", str(self))
        return int(m[1]) if m else 0

    @property
    def what(self) -> str:
        return re.sub(r"^line \d+: ", "", str(self))


class Fault(NamedTuple):
    """A mistake in a look's file."""
    path: Path
    line: int                   # 0 for the whole file
    what: str

    def __str__(self) -> str:
        return f"{self.path.name}{f', line {self.line}' if self.line else ''}: {self.what}"


# What a driver writes before an error: Mesa "1:23(5): error: ", NVIDIA "1(23) : error C1008: ". The
# first number is the #line directive's second one, by which media.Built tells the files apart.
_DRIVER = re.compile(r"^(?:ERROR: )?(\d+)[:(](\d+)(?:\(\d+\))?\)?\s*:\s*(?:error\b[^:]*:\s*)?(.+)", re.M | re.I)


def driver_fault(log: str, files) -> Fault | None:
    """Return the first error of a driver's log, or None if there's nothing to read in it.

    Args:
        files: Each look's path, in the order of the numbers that Built gave them, from 1. An error
            outside them all, such as one that only shows when the stages are linked, is of the last:
            the others were there before it.
    """
    errors = [m for m in _DRIVER.finditer(log) if "warning" not in m[0].lower()]
    for m in errors:
        if 0 < int(m[1]) <= len(files):
            return Fault(files[int(m[1]) - 1], int(m[2]), m[3].strip())
    said = next((ln.strip() for ln in log.splitlines() if ln.strip()), "")
    return Fault(files[-1], 0, errors[0][3].strip() if errors else re.sub(r"^error:\s*", "", said)) if said and files else None


def _num(s: str, what: str) -> float:
    try:
        v = float(s)
    except ValueError:
        raise LookError(f"{what}: not a number: {s!r}") from None
    if v != v or v in (float("inf"), float("-inf")):
        raise LookError(f"{what}: not a number: {s!r}")
    return v


def _param(words: list[str], n: int) -> Param:
    """Read `name kind ...` from a `//! param` line."""
    if len(words) < 3:
        raise LookError(f"line {n}: param needs a name, a kind and its values")
    name, kind = words[0], words[1]
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
        raise LookError(f"line {n}: param name {name!r} isn't a GLSL name")
    if kind not in KINDS:
        raise LookError(f"line {n}: param {name}: kind {kind!r} isn't one of {', '.join(KINDS)}")
    rest = words[2:]
    if kind in ("float", "int"):
        if len(rest) < 3:
            raise LookError(f"line {n}: param {name}: needs lo hi default")
        lo, hi, d = (_num(x, f"line {n}: param {name}") for x in rest[:3])
        if not lo <= d <= hi:
            raise LookError(f"line {n}: param {name}: default {d:g} outside {lo:g}..{hi:g}")
        label = rest[3] if len(rest) > 3 else name.capitalize()
        unit = rest[4] if len(rest) > 4 else ""
        if label.endswith(" (s)"):
            label, unit = label[:-4], "s"
        unit = f" {unit}" if unit and unit not in ("°", "%") else unit
        if kind == "int":
            return Param(name, kind, float(round(lo)), float(round(hi)), int(round(d)), label, unit=unit)
        return Param(name, kind, lo, hi, d, label, unit=unit)
    if kind == "enum":
        choices = tuple(c for c in rest[0].split(",") if c)
        if len(choices) < 2:
            raise LookError(f"line {n}: param {name}: an enum needs two choices or more")
        d = rest[1] if len(rest) > 1 else choices[0]
        if d not in choices:
            raise LookError(f"line {n}: param {name}: default {d!r} isn't one of its choices")
        label = rest[2] if len(rest) > 2 else name.capitalize()
        return Param(name, kind, 0.0, float(len(choices) - 1), d, label, choices)
    d = rest[0].lower()                                             # bool
    if d not in ON + OFF:
        raise LookError(f"line {n}: param {name}: a bool's default is on or off")
    label = rest[1] if len(rest) > 1 else name.capitalize()
    return Param(name, kind, 0.0, 1.0, d in ON, label)


def _pass_opts(words: list[str], opts: dict, n: int) -> None:
    """Read a pass's options, from its `//! pass` line or a `//! KEY ...` line in its body."""
    i = 0
    while i < len(words):
        w = words[i]
        key, _, val = w.partition("=")
        if w in DRAWS:
            opts["draw"] = w
            if w == "points":
                if i + 1 >= len(words):
                    raise LookError(f"line {n}: points needs a count")
                opts["count"] = int(_num(words[i + 1], f"line {n}: points"))
                i += 1
        elif key == "draw" and val in DRAWS:
            opts["draw"] = val
        elif key == "blend":
            if not val and i + 1 < len(words):
                val = words[i + 1]
                i += 1
            if val not in BLENDS:
                raise LookError(f"line {n}: blend {val!r} isn't one of {', '.join(BLENDS)}")
            opts["blend"] = val
        elif w in PASS_FLAGS:
            opts[w] = True
        else:
            raise LookError(f"line {n}: unknown pass option {w!r}")
        i += 1


def parse(text: str, path: Path | str = "", user: bool = False) -> LookMeta:
    """Read a look from its file's text. Raise LookError with the line at fault."""
    at: dict[str, int] = {}
    try:
        return _parse(text, Path(path), user, at)
    except LookError as e:
        # What is found when all is read begins with the header's word that it's about.
        words = re.match(r"(pass \w+|\w+)", str(e))
        if e.line or words is None or words[1] not in at:
            raise
        raise LookError(f"line {at[words[1]]}: {e}") from None


def _parse(text: str, path: Path, user: bool, at: dict[str, int]) -> LookMeta:
    """Do parse()'s work, and note in `at` which line each word of the header and each pass is on."""
    head: dict[str, list[str]] = {}
    params: list[Param] = []
    passes: list[dict] = []
    shared: list[tuple[int, str]] = []          # each line with its number, as in every section
    cur: dict | None = None
    section = "fragment"
    layer: list[tuple[int, str]] | None = None
    for n, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith("//!"):
            body = s[3:].split("//", 1)[0].strip()   # without a trailing // comment
            if not body:
                continue
            try:
                words = shlex.split(body)
            except ValueError as e:
                raise LookError(f"line {n}: {e}") from None
            key, args = words[0], words[1:]
            if key == "pass":
                if not args or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", args[0]):
                    raise LookError(f"line {n}: a pass needs a name (a GLSL name)")
                if len(args) < 2:
                    raise LookError(f"line {n}: pass {args[0]} needs a target")
                tgt = args[1]
                if tgt.startswith("="):
                    if tgt[1:] not in [p["name"] for p in passes if p["target"] != "screen"]:
                        raise LookError(f"line {n}: pass {args[0]}: {tgt}: no earlier pass {tgt[1:]!r} to draw on")
                elif tgt not in TARGETS and not re.fullmatch(r"([1-9]\d*|wide)x[1-9]\d*", tgt):
                    raise LookError(f"line {n}: pass {args[0]}: target {tgt!r} isn't one of "
                                    f"{', '.join(TARGETS)}, WxH, widexN or =NAME")
                if layer is not None:
                    raise LookError(f"line {n}: a pass after //! layer (the layer's section comes last)")
                cur = {"name": args[0], "target": tgt, "vertex": [], "geometry": [], "fragment": []}
                _pass_opts(args[2:], cur, n)
                passes.append(cur)
                at[f"pass {args[0]}"] = n
                section = "fragment"
            elif cur is not None and key in ("vertex", "geometry", "fragment") and not args:
                section = key
            elif key == "layer" and not args:
                if layer is not None:
                    raise LookError(f"line {n}: //! layer twice")
                layer, cur = [], None
            elif cur is not None and key in DRAWS + ("draw", "blend") + PASS_FLAGS:
                _pass_opts(words if key != "draw" else args, cur, n)
            elif key == "param":
                p = _param(args, n)
                if any(q.name == p.name for q in params):
                    raise LookError(f"line {n}: param {p.name} twice")
                params.append(p)
            elif cur is None and layer is None:
                head[key], at[key] = args, n
            else:
                raise LookError(f"line {n}: //! {key} inside " + (f"pass {cur['name']}" if cur else "the layer"))
            continue
        if layer is not None:
            layer.append((n, raw))
        elif cur is None:
            shared.append((n, raw))
        else:
            cur[section].append((n, raw))

    def code(rows: list[tuple[int, str]]) -> tuple[str, int]:
        """Return a section's code and the line of the file that it starts on.

        `//!` lines inside it are left blank, so that the driver counts its lines as the file does.
        """
        while rows and not rows[0][1].strip():
            rows = rows[1:]
        if not rows:
            return "", 0
        out = [""] * (rows[-1][0] - rows[0][0] + 1)
        for at, raw in rows:
            out[at - rows[0][0]] = raw
        return "\n".join(out).rstrip("\n"), rows[0][0]

    def one(key: str, default: str) -> str:
        v = head.get(key)
        return " ".join(v) if v else default

    lid = one("look", path.stem if path.name else "look")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", lid):
        raise LookError(f"look {lid!r}: lower-case letters, digits, - and _ only")
    role = one("role", "base")
    if role not in ROLES:
        raise LookError(f"role: {role!r} isn't one of {', '.join(ROLES)}")
    if role == "scene":
        for key, but in (("sources", ["scene"]), ("needs", ["none"]), ("history", ["0"])):
            if head.get(key, but) != but:
                raise LookError(f"{key}: a scene has no picture under it to read")
        if any(p.get("draw", "fullscreen") not in ("fullscreen", "points") for p in passes):
            raise LookError("a scene has no model to draw: its passes are fullscreen or points")
    sources = ("scene",) if role == "scene" else tuple(head.get("sources") or ("feed",))
    for s in sources:
        # A layer may also go over the procedural scenes: `sources feed mesh scene`.
        if s not in SOURCES and not (s == "scene" and role != "base"):
            raise LookError(f"sources: {s!r} isn't one of {', '.join(SOURCES)}{', scene' * (role != 'base')}")
    # A layer needs nothing of the source unless it says so: `needs image` reads the picture.
    needs = one("needs", "image" if role == "base" else "none")
    if needs not in NEEDS and not (needs == "none" and role != "base"):
        raise LookError(f"needs: {needs!r} isn't one of {', '.join(NEEDS)}")
    motion = one("motion", "always" if role == "scene" else "clip")
    if motion not in MOTIONS:
        raise LookError(f"motion: {motion!r} isn't one of {', '.join(MOTIONS)}")
    cost = one("cost", "light")
    if cost not in COSTS:
        raise LookError(f"cost: {cost!r} isn't one of {', '.join(COSTS)}")
    scale = _num(one("scale", "0.5"), "scale")
    if not 0.02 <= scale <= 1.0:
        raise LookError(f"scale: {scale:g} isn't between 0.02 and 1")
    hist = head.get("history") or ["0"]
    history = int(_num(hist[0], "history"))
    hscale = _num(hist[1], "history scale") if len(hist) > 1 else 1.0
    if not 0 <= history <= 64 or not 0.05 <= hscale <= 1.0:
        raise LookError("history: 0-64 layers, at a scale of 0.05-1")
    if role == "layer":
        if layer is None or not re.search(r"\bvec4\s+layer\s*\(", code(layer)[0]):
            raise LookError("a layer needs a //! layer section that defines vec4 layer(vec2 frag)")
        if any(p["target"] == "screen" for p in passes):
            raise LookError("a layer's passes can't draw to the screen (its //! layer section does)")
    else:
        if layer is not None:
            raise LookError("//! layer in a look that isn't `//! role layer`")
        if not passes:
            raise LookError("no //! pass")
        if not any(p["target"] == "screen" for p in passes):
            raise LookError("no pass draws to the screen")
    slot = int(_num(one("slot", "50"), "slot"))
    over = tuple(head.get("over") or ("any",))
    names = [p["name"] for p in passes if p["target"] != "screen" and not p["target"].startswith("=")]
    if len(names) != len(set(names)):
        raise LookError("two passes with one name")
    built = []
    for p in passes:
        (vert, vertex_line), (geom, geometry_line), (frag, line) = (code(p.pop(k)) for k in ("vertex", "geometry", "fragment"))
        if not frag.strip():
            raise LookError(f"pass {p['name']}: no fragment shader")
        if p.get("draw", "fullscreen") != "fullscreen" and p.get("draw") in ("points",) and not vert.strip():
            raise LookError(f"pass {p['name']}: points need a //! vertex shader")
        if geom.strip() and not vert.strip():
            raise LookError(f"pass {p['name']}: a geometry shader needs a //! vertex shader")
        built.append(Pass(vertex=vert, geometry=geom, fragment=frag, line=line, vertex_line=vertex_line, geometry_line=geometry_line, **p))
    uses = tuple(head.get("use") or ())
    for u in uses:
        if not (BUILTIN / "lib" / f"{u}.glsl").exists():
            raise LookError(f"use: no library {u!r} in looks/lib")
    known = {"look", "name", "about", "sources", "needs", "scale", "history", "motion", "cost", "use", "role",
             "slot", "over", "except", "group"}
    over_code, layer_line = code(layer or [])
    shared_code, shared_line = code(shared)
    return LookMeta(role=role, slot=slot, over=over, excepted=tuple(head.get("except") or ()),
                    group=one("group", "layers" if role == "layer" else ""),
                    layer=over_code, layer_line=layer_line,
                    id=lid, name=one("name", lid.capitalize()), about=one("about", ""), sources=sources,
                    needs=needs, scale=scale, history=history, motion=motion, cost=cost, params=tuple(params),
                    passes=tuple(built), path=path, history_scale=hscale, shared=shared_code, shared_line=shared_line,
                    user=user, uses=uses, extra={k: v for k, v in head.items() if k not in known})


_loaded: dict[tuple[Path, bool], tuple[tuple[int, int], LookMeta]] = {}


def load(path: Path, user: bool = False) -> LookMeta:
    """Read one look file. One that can't be read comes back with `error` set, so lists show it.

    A file is parsed again only when it has changed. Every list and every check of an item goes
    through all looks (7 ms to parse), four times for each step of a dragged setting. The shader
    libraries it uses are looked for each time, because one can be gone.
    """
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        had = _loaded.get((path, user))
        if had is not None and had[0] == stamp and all((BUILTIN / "lib" / f"{u}.glsl").exists() for u in had[1].uses):
            return had[1]
        meta = parse(path.read_text(encoding="utf-8", errors="replace"), path, user)
        meta = LookMeta(**{**meta.__dict__, "mtime": st.st_mtime})
        _loaded[path, user] = (stamp, meta)
        return meta
    except (OSError, LookError) as e:
        lid, role = labels.look_head(path)
        return LookMeta(id=lid, name=path.stem.capitalize(), about="", sources=(), needs="image",
                        scale=0.5, history=0, motion="none", cost="light", params=(), passes=(), path=path,
                        error=getattr(e, "what", str(e)), line=getattr(e, "line", 0), user=user, role=role if role in ROLES else "base")


def fault(meta: LookMeta) -> Fault | None:
    """Return the mistake in a look's header, if there is one."""
    return Fault(meta.path, meta.line, meta.error) if meta.error else None


def looks(source: str | None = None, user_dir: Path | None = None) -> dict[str, LookMeta]:
    """Return every look by ID, the user's in place of a built-in with the same ID.

    A look in looks/mesh/ with the ID of one in looks/image/ is that look's variant for meshes: it
    draws from the G-buffer, not from the shaded image. Both have one name everywhere.

    `source` ("feed" or "mesh") picks the variants and keeps the looks that run on it. With None,
    the image variant stands for both. Broken looks are kept, with `error`, so a list can say why.
    """
    def read(d: Path, user: bool) -> dict[str, LookMeta]:
        try:
            files = sorted(d.glob("*.glsl"))
        except OSError:
            return {}
        out = {}
        for f in files:
            m = load(f, user)
            out[m.id] = m
        return out
    found = read(BUILTIN / "image", False)
    for lid, m in read(BUILTIN / "mesh", False).items():
        if lid not in found or source == "mesh":
            found[lid] = m
    found.update(read(user_dir or USER, True))
    found = {k: m for k, m in found.items() if m.role == "base"}      # layers() and scenes() list the others
    if source is not None:
        found = {k: m for k, m in found.items() if m.error or source in m.sources}
    return found


def layers(source: str | None = None, user_dir: Path | None = None) -> dict[str, LookMeta]:
    """Return every layer by ID, in stack order: slot, then ID.

    A user's look with `//! role layer` replaces a built-in layer with the same ID. `source`
    ("feed", "mesh" or "scene") keeps those that go over it. Broken ones are kept, with `error`.
    """
    found: dict[str, LookMeta] = {}
    for d, user in ((BUILTIN / "layer", False), (user_dir or USER, True)):
        try:
            files = sorted(d.glob("*.glsl"))
        except OSError:
            continue
        for f in files:
            m = load(f, user)
            if m.role == "layer" or (not user and m.error):
                found[m.id] = m
    if source is not None:
        found = {k: m for k, m in found.items() if m.error or source in m.sources}
    return dict(sorted(found.items(), key=lambda kv: (kv[1].slot, kv[0])))


def scenes(user_dir: Path | None = None) -> dict[str, LookMeta]:
    """Return the user's own scenes by ID. Broken ones are kept, with `error`, but not one whose ID is taken."""
    found: dict[str, LookMeta] = {}
    over = layers(user_dir=user_dir)
    for m in own(user_dir):
        if m.role != "scene" or labels.taken(m.id):
            continue
        if m.id in over and not m.error:            # the two would share their settings in an item
            m = replace(m, error=f"there's a layer called {m.id!r}, so this scene needs another ID after //! look")
        found[m.id] = m
    return found


def own(user_dir: Path | None = None) -> list[LookMeta]:
    """Return every effect, layer and scene of the user's own, one for each file."""
    try:
        files = sorted((user_dir or USER).glob("*.glsl"))
    except OSError:
        return []
    return [replace(m, error=f"{m.id!r} is a name that Digitalis uses itself, so this scene needs another ID after //! look")
            if m.role == "scene" and not m.error and labels.taken(m.id) else m for m in (load(f, True) for f in files)]


def scene_base(scene: str, user_dir: Path | None = None) -> LookMeta:
    """Return the base look that layers over a scene name: the user's own scene, or a stand-in.

    A built-in scene has no passes, because the wall draws it, only an ID for `over` and `except`.
    """
    if mine := scenes(user_dir).get(str(scene)):
        return mine
    return LookMeta(id=str(scene), name=str(scene), about="", sources=("scene",), needs="none", scale=0.5, history=0,
                    motion="always", cost="light", params=(), passes=(), path=Path(f"scene/{scene}"))


def stackable(layer: LookMeta, base: LookMeta, source: str | None = None) -> bool:
    """Return whether `layer` goes over the base look `base`, by `sources`, `over` and `except`.

    For a scene, `source` is "scene" and `base` is scene_base(id). A layer that reads the picture
    (`needs image`) goes only over a look that has one: an image look.
    """
    if layer.error or base.error or layer.role != "layer" or base.role == "layer":
        return False
    if source is not None and source not in layer.sources:
        return False
    if base.id in layer.excepted:
        return False
    if layer.needs == "image" and base.needs != "image":
        return False
    return any(w in ("any", base.id, base.needs) for w in layer.over)


def stack_ids(given) -> list[str]:
    """Return an item's "layers" as IDs, from a list or from the form "rain+scanlines"."""
    if isinstance(given, str):
        given = [w for w in re.split(r"[+,\s]+", given) if w.lower() not in ("", "off", "none")]
    return [x.lower() for x in given if isinstance(x, str)] if isinstance(given, (list, tuple)) else []


def clean_stack(source: str, base: LookMeta | str | None, given, params: dict | None = None,
                user_dir: Path | None = None) -> tuple[list[str], dict]:
    """Return an item's usable layers and their parameters: (IDs, {ID: clean values}).

    The IDs exist, go over `base` on this source, and come once each in stack order. Unknown and
    unfit ones are dropped. `given` is a list of IDs or the form "rain+scanlines", `params` the
    item's params.
    """
    known = layers(source, user_dir)
    if isinstance(base, str):
        base = scene_base(base, user_dir) if source == "scene" else looks(source, user_dir).get(base)
    params = params if isinstance(params, dict) else {}
    want = stack_ids(given)
    ids = [k for k, m in known.items() if k in want and not m.error and (base is None or stackable(m, base, source))]
    ids = ids[:MAX_LAYERS]
    return ids, {k: clean(known[k], params.get(k)) for k in ids}


def clean(look: LookMeta, given: dict | None) -> dict:
    """Return the look's parameters from an item's params for it.

    Numbers are clamped into their range, missing values get their default, unknown ones are
    dropped. An enum's value may also be given as its index.
    """
    given = given if isinstance(given, dict) else {}
    out: dict = {}
    for p in look.params:
        v = given.get(p.name, p.default)
        if p.kind == "enum":
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v < len(p.choices):      # (JSON may hold NaN and Infinity)
                v = p.choices[int(v)]
            out[p.name] = v if v in p.choices else p.default
        elif p.kind == "bool":
            if isinstance(v, str):
                v = v.lower() in ON if v.lower() in ON + OFF else p.default
            out[p.name] = bool(v)
        else:
            try:
                x = float(v)
            except (TypeError, ValueError, OverflowError):
                x = float(p.default)
            if x != x:
                x = float(p.default)
            x = min(p.hi, max(p.lo, x))
            out[p.name] = int(round(x)) if p.kind == "int" else x
    return out


def takes(p: Param) -> str:
    """Return what a parameter takes, in words: "0 to 1", "on or off", or its choices."""
    if p.kind == "enum":
        return f"{', '.join(p.choices[:-1])} or {p.choices[-1]}"
    return "on or off" if p.kind == "bool" else f"{p.lo:g} to {p.hi:g}{p.unit}"


def read(p: Param, text: str):
    """Return the value that somebody typed for a parameter. ValueError says what it takes.

    clean() is for a file, and mends what it can't read. A typed value has somebody to tell.
    """
    word = str(text).strip().lower()
    if p.kind == "enum":
        if word in p.choices:
            return word
        if word.isdecimal() and int(word) < len(p.choices):
            return p.choices[int(word)]
    elif p.kind == "bool":
        if word in ON + OFF:
            return word in ON
    else:
        with contextlib.suppress(ValueError):
            v = float(word)
            if p.lo <= v <= p.hi:                   # never true for nan
                return int(round(v)) if p.kind == "int" else v
    raise ValueError(f"{p.name} takes {takes(p)}, not {str(text)!r}.")


def uniforms(look: LookMeta, params: dict) -> dict[str, float]:
    """Return `uP_<name>` and its float value for the shaders: an enum's index, a bool's 0 or 1."""
    vals = clean(look, params)
    out = {}
    for p in look.params:
        v = vals[p.name]
        out[f"uP_{p.name}"] = float(p.choices.index(v)) if p.kind == "enum" else float(v)
    return out


def cost_of(ms: float, size) -> tuple[str, float]:
    """Return the class of COSTS and the milliseconds at COST_SIZE, from those measured at `size`."""
    w, h = size
    at = ms * COST_SIZE[0] * COST_SIZE[1] / max(1.0, w * h)
    return COSTS[sum(at >= limit for limit in COST_MS)], at


def react(look: LookMeta, params: dict) -> float:
    """Return the look's music parameter (`react`), 0 if it has none."""
    p = look.param("react")
    return float(clean(look, params)["react"]) if p else 0.0
