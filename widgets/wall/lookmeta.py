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
    //! cost light                      light | medium | heavy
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
"""
from __future__ import annotations

import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
BUILTIN = HERE / "looks"
USER = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "digitalis" / "wall" / "looks"

SOURCES = ("feed", "mesh")
NEEDS = ("image", "gbuffer", "geometry")
MOTIONS = ("none", "clip", "always")
COSTS = ("light", "medium", "heavy")
ROLES = ("base", "layer")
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
    line: int = 0               # where its body starts, for the driver's log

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
    user: bool = False
    uses: tuple = ()            # libraries from looks/lib it includes (`//! use boxes`)
    mtime: float = 0.0
    role: str = "base"          # base | layer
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
    pass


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
    path = Path(path)
    head: dict[str, list[str]] = {}
    params: list[Param] = []
    passes: list[dict] = []
    shared: list[str] = []
    cur: dict | None = None
    section = "fragment"
    layer: list[str] | None = None
    layer_line = 0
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
                cur = {"name": args[0], "target": tgt, "vertex": [], "geometry": [], "fragment": [], "line": n + 1}
                _pass_opts(args[2:], cur, n)
                passes.append(cur)
                section = "fragment"
            elif cur is not None and key in ("vertex", "geometry", "fragment") and not args:
                section = key
            elif key == "layer" and not args:
                if layer is not None:
                    raise LookError(f"line {n}: //! layer twice")
                layer, layer_line, cur = [], n + 1, None
            elif cur is not None and key in DRAWS + ("draw", "blend") + PASS_FLAGS:
                _pass_opts(words if key != "draw" else args, cur, n)
            elif key == "param":
                p = _param(args, n)
                if any(q.name == p.name for q in params):
                    raise LookError(f"line {n}: param {p.name} twice")
                params.append(p)
            elif cur is None and layer is None:
                head[key] = args
            else:
                raise LookError(f"line {n}: //! {key} inside " + (f"pass {cur['name']}" if cur else "the layer"))
            continue
        if layer is not None:
            layer.append(raw)
        elif cur is None:
            shared.append(raw)
        else:
            cur[section].append(raw)

    def one(key: str, default: str) -> str:
        v = head.get(key)
        return " ".join(v) if v else default

    lid = one("look", path.stem if path.name else "look")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", lid):
        raise LookError(f"look id {lid!r}: lower-case letters, digits, - and _ only")
    sources = tuple(head.get("sources") or ("feed",))
    for s in sources:
        # A layer may also go over the procedural scenes: `sources feed mesh scene`.
        if s not in SOURCES and not (s == "scene" and one("role", "base") == "layer"):
            raise LookError(f"sources: {s!r} isn't one of {', '.join(SOURCES)}")
    # A layer needs nothing of the source unless it says so: `needs image` reads the picture.
    needs = one("needs", "none" if one("role", "base") == "layer" else "image")
    if needs not in NEEDS and not (needs == "none" and one("role", "base") == "layer"):
        raise LookError(f"needs: {needs!r} isn't one of {', '.join(NEEDS)}")
    motion = one("motion", "clip")
    if motion not in MOTIONS:
        raise LookError(f"motion: {motion!r} isn't one of {', '.join(MOTIONS)}")
    cost = one("cost", "light")
    if cost not in COSTS:
        raise LookError(f"cost: {cost!r} isn't one of {', '.join(COSTS)}")
    scale = _num(one("scale", "0.5"), "scale")
    if not 0.02 <= scale <= 1.0:
        raise LookError(f"scale {scale:g}: between 0.02 and 1")
    hist = head.get("history") or ["0"]
    history = int(_num(hist[0], "history"))
    hscale = _num(hist[1], "history scale") if len(hist) > 1 else 1.0
    if not 0 <= history <= 64 or not 0.05 <= hscale <= 1.0:
        raise LookError("history: 0-64 layers, at a scale of 0.05-1")
    role = one("role", "base")
    if role not in ROLES:
        raise LookError(f"role: {role!r} isn't one of {', '.join(ROLES)}")
    if role == "layer":
        if layer is None or not re.search(r"\bvec4\s+layer\s*\(", "\n".join(layer)):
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
        vert = "\n".join(p.pop("vertex")).strip("\n")
        geom = "\n".join(p.pop("geometry")).strip("\n")
        frag = "\n".join(p.pop("fragment")).strip("\n")
        if not frag.strip():
            raise LookError(f"pass {p['name']}: no fragment shader")
        if p.get("draw", "fullscreen") != "fullscreen" and p.get("draw") in ("points",) and not vert.strip():
            raise LookError(f"pass {p['name']}: points need a //! vertex shader")
        if geom.strip() and not vert.strip():
            raise LookError(f"pass {p['name']}: a geometry shader needs a //! vertex shader")
        built.append(Pass(vertex=vert, geometry=geom, fragment=frag, **p))
    uses = tuple(head.get("use") or ())
    for u in uses:
        if not (BUILTIN / "lib" / f"{u}.glsl").exists():
            raise LookError(f"use: no library {u!r} in looks/lib")
    known = {"look", "name", "about", "sources", "needs", "scale", "history", "motion", "cost", "use", "role",
             "slot", "over", "except", "group"}
    return LookMeta(role=role, slot=slot, over=over, excepted=tuple(head.get("except") or ()),
                    group=one("group", "layers" if role == "layer" else ""),
                    layer="\n".join(layer or ()).strip("\n"), layer_line=layer_line,
                    id=lid, name=one("name", lid.capitalize()), about=one("about", ""), sources=sources,
                    needs=needs, scale=scale, history=history, motion=motion, cost=cost, params=tuple(params),
                    passes=tuple(built), path=path, history_scale=hscale, shared="\n".join(shared).strip("\n"),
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
        return LookMeta(id=path.stem.lower(), name=path.stem.capitalize(), about="", sources=(), needs="image",
                        scale=0.5, history=0, motion="none", cost="light", params=(), passes=(), path=path,
                        error=str(e), user=user)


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
    found = {k: m for k, m in found.items() if m.role != "layer"}      # layers() lists the layers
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


def scene_base(scene: str) -> LookMeta:
    """Return a stand-in base look for a procedural scene, so that layers can name it.

    It has no passes, because the wall draws the scene, only an ID for `over` and `except`.
    """
    return LookMeta(id=str(scene), name=str(scene), about="", sources=("scene",), needs="none", scale=0.5, history=0,
                    motion="always", cost="light", params=(), passes=(), path=Path(f"scene/{scene}"))


def stackable(layer: LookMeta, base: LookMeta, source: str | None = None) -> bool:
    """Return whether `layer` goes over the base look `base`, by `sources`, `over` and `except`.

    For a scene, `source` is "scene" and `base` is scene_base(id). A layer that reads the picture
    (`needs image`) goes only over a look that has one: an image look.
    """
    if layer.error or base.error or layer.role != "layer" or base.role != "base":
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
        base = scene_base(base) if source == "scene" else looks(source, user_dir).get(base)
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
            if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= int(v) < len(p.choices):
                v = p.choices[int(v)]
            out[p.name] = v if v in p.choices else p.default
        elif p.kind == "bool":
            if isinstance(v, str):
                v = v.lower() in ON if v.lower() in ON + OFF else p.default
            out[p.name] = bool(v)
        else:
            try:
                x = float(v)
            except (TypeError, ValueError):
                x = float(p.default)
            if x != x:
                x = float(p.default)
            x = min(p.hi, max(p.lo, x))
            out[p.name] = int(round(x)) if p.kind == "int" else x
    return out


def uniforms(look: LookMeta, params: dict) -> dict[str, float]:
    """Return `uP_<name>` and its float value for the shaders: an enum's index, a bool's 0 or 1."""
    vals = clean(look, params)
    out = {}
    for p in look.params:
        v = vals[p.name]
        out[f"uP_{p.name}"] = float(p.choices.index(v)) if p.kind == "enum" else float(v)
    return out


def react(look: LookMeta, params: dict) -> float:
    """Return the look's music parameter (`react`), 0 if it has none."""
    p = look.param("react")
    return float(clean(look, params)["react"]) if p else 0.0
