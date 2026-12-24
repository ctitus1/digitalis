"""What the wallpaper's modules share: files, palette, scene names, glyph atlas and camera maths.

No GTK and no GL.
"""
from __future__ import annotations

import hashlib
import math
import os
import subprocess
import sys
from pathlib import Path

from common import env as _env, labels
from common.settings import json_object

from shaders import ATLAS_COLS, CELL_PX, GLYPHS

# Never a guessable name in /tmp: cava's configuration is written here.
RUN = _env.runtime_dir()
HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
PALETTE = CONF / "digitalis" / "current" / "palette.json"
STATE = CONF / "digitalis" / "state.json"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", HOME / ".cache")) / "digitalis"
REPO_PALETTE = Path(__file__).resolve().parents[2] / "palette" / "digitalis.toml"


# The palette token for each colour in the shaders of the scenes and the effects.
COLOURS = {"uBg": "n1", "uBg2": "n2", "uN3": "n3", "uN4": "n4", "uN5": "n5", "uN6": "n6", "uN7": "n7",
           "uN9": "n9", "uN10": "n10", "uFg": "n12", "uA5": "a5", "uA7": "a7", "uAcc": "a9", "uA10": "a10",
           "uHead": "a11", "uA12": "a12"}
PROCEDURAL = labels.SCENE_IDS
MEDIA = ("feed", "mesh")                        # drawn through looks (media.py)
SCENES = PROCEDURAL + MEDIA + ("reel",)


def wall_alias(scene: str) -> str:
    """Return state.json's id for a name that someone may have written there by hand.

    "spectrum" is "rain", for example. The command line maps the same names, from labels.py.
    """
    return labels.wall_id(scene) or scene


def wall_title(scene: str) -> str:
    """Return a scene's name in capitals, as the panels write it: "RAIN · SPECTRUM"."""
    try:
        return labels.wall_name({"wall": scene}, caps=True)
    except Exception:  # noqa: BLE001  (a name is never worth a crash)
        return scene.upper()


def hex3(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def hexs(c: tuple[float, float, float]) -> str:
    return "#" + "".join(f"{max(0, min(255, round(x * 255))):02x}" for x in c)


def oklab(c: tuple[float, float, float]) -> tuple[float, float, float]:
    """Convert sRGB (0-1) to OKLab, the space the palette is built in (palette/build.py)."""
    r, g, b = ((x / 12.92) if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c)
    lc = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    mc = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    sc = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (0.2104542553 * lc + 0.7936177850 * mc - 0.0040720468 * sc,
            1.9779984951 * lc - 2.4285922050 * mc + 0.4505937099 * sc,
            0.0259040371 * lc + 0.7827717662 * mc - 0.8086757660 * sc)


def srgb(lab: tuple[float, float, float]) -> tuple[float, float, float]:
    """Convert OKLab to sRGB (0-1), clipped."""
    L, a, b = lab
    lc = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    mc = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    sc = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    lin = (4.0767416621 * lc - 3.3077115913 * mc + 0.2309699292 * sc,
           -1.2684380046 * lc + 2.6097574011 * mc - 0.3413193965 * sc,
           -0.0041960863 * lc - 0.7034186147 * mc + 1.7076147010 * sc)
    return tuple(12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
                 for x in (min(1.0, max(0.0, y)) for y in lin))


def load_palette(path: Path) -> dict:
    """Return a palette.json without the modes that have no colours, or the default palette."""
    pal = json_object(path)
    pal["modes"] = {k: m for k, m in (pal.get("modes") or {}).items() if m.get("cmap")}
    if not pal["modes"]:
        import tomllib
        raw = tomllib.loads(REPO_PALETTE.read_text())
        pal = {"mode": raw["meta"]["default_mode"], "modes": raw["mode"], "fonts": raw["fonts"]}
    return pal


def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a):
    n = math.sqrt(dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def camera(eye, target, aspect, fov_deg, far=400.0):
    """Return (right, up, forward, tangent of half the view angle, view-projection).

    The vectors are for the ray-cast pass, the row-major matrix for the points.
    """
    f = norm(sub(target, eye))
    r = norm(cross(f, (0.0, 1.0, 0.0)))
    u = cross(r, f)
    near = 0.3
    th = math.tan(math.radians(fov_deg) / 2)
    pf = 1 / th
    view = [r[0], r[1], r[2], -dot(r, eye),
            u[0], u[1], u[2], -dot(u, eye),
            -f[0], -f[1], -f[2], dot(f, eye),
            0, 0, 0, 1]
    proj = [pf / aspect, 0, 0, 0,
            0, pf, 0, 0,
            0, 0, (far + near) / (near - far), 2 * far * near / (near - far),
            0, 0, -1, 0]
    mvp = [sum(proj[i * 4 + k] * view[k * 4 + j] for k in range(4)) for i in range(4) for j in range(4)]
    return r, u, f, th, mvp


def build_atlas() -> tuple[bytes, int, int]:
    """Return (pixels, width, height) of the glyph atlas, each glyph mirrored in a CELL_PX cell.

    The cache is keyed by the font file that fontconfig picks and its date. A font installed or
    updated later is so drawn anew, instead of keeping its stand-in. A damaged cache is drawn again.
    """
    from PIL import Image, ImageDraw, ImageFont, ImageOps
    rows = math.ceil(len(GLYPHS) / ATLAS_COLS)
    w, h = ATLAS_COLS * CELL_PX, rows * CELL_PX
    try:
        face = load_palette(PALETTE).get("fonts", {}).get("glyph") or "Noto Sans CJK JP"
    except Exception:  # noqa: BLE001
        face = "Noto Sans CJK JP"
    try:
        spec = subprocess.run(["fc-match", "-f", "%{file}|%{index}", f"{face}:style=Medium"],
                              capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        spec = ""
    path, _, idx = spec.partition("|")
    try:
        stamp = os.stat(path).st_mtime_ns if path else 0
    except OSError:
        stamp = 0
    key = hashlib.sha1(f"{face}|{path}|{idx}|{stamp}|{len(GLYPHS)}|{CELL_PX}".encode()).hexdigest()[:12]
    cached = CACHE / f"atlas3-{key}.png"
    try:
        with Image.open(cached) as img:
            img = img.convert("L")                # reads all of it: a cut-off file fails here
        if img.size == (w, h):
            return img.tobytes(), w, h
    except (OSError, ValueError):                 # none yet, or cut off (a full disk, a crash)
        pass
    try:
        font = ImageFont.truetype(path, int(CELL_PX * 0.78), index=int(idx or 0))
    except (OSError, ValueError):
        font = ImageFont.load_default()
    img = Image.new("L", (w, h), 0)
    for i, ch in enumerate(GLYPHS):
        cell = Image.new("L", (CELL_PX, CELL_PX), 0)
        d = ImageDraw.Draw(cell)
        bb = d.textbbox((0, 0), ch, font=font)
        d.text(((CELL_PX - (bb[2] - bb[0])) / 2 - bb[0], (CELL_PX - (bb[3] - bb[1])) / 2 - bb[1]), ch, font=font, fill=255)
        img.paste(ImageOps.mirror(cell), ((i % ATLAS_COLS) * CELL_PX, (i // ATLAS_COLS) * CELL_PX))
    # Write the file whole or not at all, and keep only the current one.
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_name(f".{cached.name}.{os.getpid()}")
        img.save(tmp, format="PNG")
        os.replace(tmp, cached)
        for old in CACHE.glob("atlas[0-9]-*.png"):
            if old != cached:
                old.unlink(missing_ok=True)
    except OSError as e:
        print(f"wall: glyph atlas not cached ({e})", file=sys.stderr)
    return img.tobytes(), w, h
