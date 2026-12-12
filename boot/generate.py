#!/usr/bin/env python3
"""Build boot-time assets (runs as the user, no root): boot/build/{plymouth,grub,gdm,preview}.

  plymouth/  code rain (the wallpaper's rain scene, without music: a slow synthetic beat
             brightens patches of it), a graphite boot card with a slanted tab, slanted
             progress segments, passphrase field, script + theme file
  grub/      background (the splash's first frame), menu panel, title tab, fonts, theme.txt
  gdm/       login screen: the greeter's GNOME Shell extension (boot/gdm/rain: the rain, the panel's
             shadow, its stylesheet and pictures) and the greeter's dconf settings
  preview/   PNGs of all three, for looking at without rebooting
  verify     rebuild the splash's first frame from what was written for plymouth (the state in
             the script, its images) and compare it with the GRUB and login backgrounds
  simcheck   the greeter extension's rain (sim.js, under gjs) against the Python twin

  generate.py [STEP...] [--mode orange|green|purple|blue|pink|rainbow|current] [--size WxH]

The boot screens default to orange (SODIUM); --mode current follows the desktop's mode (IRIDIUM's at
the hue it shows as they are built: a boot screen can't change colour). --size is the screen's
mode in pixels (install/boot.sh reads the panel's): GRUB shows its picture 1:1 and places its menu
in pixels, so the GRUB art is drawn for exactly that size; the rest scales itself. Without it,
2560x1600, the panel everything was designed on.
"""
from __future__ import annotations

import copy
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "boot" / "build"
PAL = tomllib.loads((REPO / "palette" / "digitalis.toml").read_text())
STATE = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "digitalis" / "state.json"
try:    # custom modes (built from a hue at run time) are in the rendered palette, not the repo's
    PAL["mode"].update({k: v for k, v in json.loads((STATE.parent / "current" / "palette.json").read_text())["modes"].items()
                        if k not in PAL["mode"]})
except (OSError, ValueError, KeyError):
    pass


def _pick_mode(want: str) -> str | None:
    """The mode a name means, or None when there is no such mode."""
    if want == "current":
        try:
            want = json.loads(STATE.read_text()).get("mode", PAL["meta"]["default_mode"])
        except (OSError, ValueError):
            want = PAL["meta"]["default_mode"]
    want = {"sodium": "orange", "radium": "green", "argon": "purple",       # as bin/digitalis: MODE_ALIASES
            "neon": "blue", "lithium": "pink", "iridium": "rainbow",
            "nvidia": "green", "foxglove": "purple", "violet": "purple", "flipper": "orange"}.get(want, want)
    return want if want in PAL["mode"] else None


ASKED = sys.argv[sys.argv.index("--mode") + 1] if "--mode" in sys.argv[:-1] else os.environ.get("DIGITALIS_BOOT_MODE", "orange")
MODE = _pick_mode(ASKED)
if MODE is None:
    # a typo must not bake the default's colours into /boot without a word; boot/lock.py, which
    # imports this and then sets its own colours, only gets told
    msg = f"generate.py: no mode '{ASKED}'; the modes: {', '.join(PAL['mode'])}, current (and their element names)"
    if __name__ == "__main__":
        print(msg, file=sys.stderr)
        sys.exit(2)
    print(msg + f"; drawing {PAL['meta']['default_mode']}", file=sys.stderr)
    MODE = PAL["meta"]["default_mode"]
C = PAL["mode"][MODE]
NAME = {"orange": "SODIUM", "green": "RADIUM", "purple": "ARGON", "blue": "NEON", "pink": "LITHIUM"}.get(MODE, C["label"])
DISPLAY = PAL["fonts"]["display"]
SLANT = 0.36          # tan(20°): every slanted edge in the system uses this angle


def rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a, b, t: float) -> tuple[int, int, int]:
    a, b = (rgb(a) if isinstance(a, str) else a), (rgb(b) if isinstance(b, str) else b)
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=True))


# fc-match always answers, with the nearest font it has: without Barlow, Inter or Noto CJK the art
# came out in DejaVu or whatever was near and went into /boot without a word. Run as a script (what
# install/boot.sh does) a missing family stops the build; imported (boot/lock.py) it is reported once.
STRICT_FONTS = False
GENERIC = {"monospace", "sans-serif", "sans", "serif"}
FONT_HINT = {"Barlow Semi Condensed": "install/fonts.sh", "JetBrainsMono Nerd Font": "install/fonts.sh",
             "Inter": "sudo apt install fonts-inter", "Noto Sans CJK JP": "sudo apt install fonts-noto-cjk"}
_font_warned: set = set()


def _match(pattern: str) -> tuple[str, int]:
    """fc-match's file and face index for a pattern, after checking it found the family asked for."""
    spec = subprocess.run(["fc-match", "-f", "%{file}|%{index}|%{family}", pattern], capture_output=True, text=True).stdout
    path, idx, fams = (spec.split("|", 2) + ["", ""])[:3]
    want = pattern.split(":")[0]
    if want.lower() not in GENERIC and want.lower() not in (f.strip().lower() for f in fams.split(",")):
        got = fams.split(",")[0] or "nothing"
        msg = f"generate.py: the font '{want}' isn't installed (fontconfig would use {got}): {FONT_HINT.get(want, 'install it')}"
        if STRICT_FONTS:
            sys.exit(msg)
        if want not in _font_warned:
            _font_warned.add(want)
            print(msg, file=sys.stderr)
    return path, int(idx or 0)


def font_file(pattern: str) -> str:
    return _match(pattern)[0]


def font(pattern: str, size: int) -> ImageFont.FreeTypeFont:
    path, idx = _match(pattern)
    return ImageFont.truetype(path, size, index=idx)


def parallelogram(w: int, h: int, fill, ss: int = 4) -> Image.Image:
    """A 20°-slanted block, supersampled for clean edges."""
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    k = h * ss * SLANT
    ImageDraw.Draw(big).polygon([(k, 0), (w * ss, 0), (w * ss - k, h * ss), (0, h * ss)], fill=fill)
    return big.resize((w, h), Image.LANCZOS)


def tracked(draw: ImageDraw.ImageDraw, xy, text: str, fnt, fill, track: float) -> float:
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + track
    return x - track


def tracked_width(text: str, fnt, track: float) -> float:
    d = ImageDraw.Draw(Image.new("L", (1, 1)))
    return sum(d.textlength(ch, font=fnt) for ch in text) + track * (len(text) - 1)


def wordmark(height: int = 64, label: bool = True) -> Image.Image:
    """Slanted accent mark + DIGITALIS in tracked semi-condensed caps (+ the mode's name).

    The mark stands exactly as tall as the capitals and on the same lines (their top and the
    baseline), so the two share one centre; that line is the middle of the picture, and the
    picture ends where the ink does on both sides, so whatever centres the picture centres the
    wordmark (the login screen's and the lock screen's plate)."""
    fnt = font(f"{DISPLAY}:style=SemiBold", height)
    sub = font(f"{DISPLAY}:style=Medium", int(height * 0.28))
    track = height * 0.22
    cap = fnt.getbbox("H")                        # a flat letter: the cap line and the baseline
    cap_h = cap[3] - cap[1]
    top = (height - cap_h) // 2                   # where the capitals' top lands in the picture
    mark_w = int(height * 0.62)
    x0 = mark_w + round(height * 0.45)
    # the letters on their own first, to find where their ink starts and ends
    tw = int(tracked_width("DIGITALIS", fnt, track)) + height
    txt = Image.new("RGBA", (tw, height * 2), (0, 0, 0, 0))
    tracked(ImageDraw.Draw(txt), (height // 2, top - cap[1]), "DIGITALIS", fnt, (*rgb(C["fg"]), 255), track)
    ink = txt.getchannel("A").getbbox()
    txt = txt.crop((ink[0], 0, ink[2], height))
    W, H = x0 + txt.width, int(height * (1.9 if label else 1.0))
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.alpha_composite(parallelogram(mark_w, cap_h, (*rgb(C["primary"]), 255)), (0, top))
    img.alpha_composite(txt, (x0, 0))
    if label:
        tracked(ImageDraw.Draw(img), (x0 + 2, height * 1.22), NAME, sub, (*rgb(C["muted"]), 255), height * 0.12)
    return img


def tab(text: str, h: int, size: float, pad: int = 16, corner: int = 0) -> Image.Image:
    """The house title tab (templates/hud.css .tab): accent fill, dark tracked caps, the right
    edge cut at 20°. corner rounds the top-left to sit inside a panel's border."""
    fnt = font(f"{DISPLAY}:style=SemiBold", int(size))
    track = size * 0.2
    tw = tracked_width(text, fnt, track)
    w = int(pad + tw + pad * 0.9 + h * SLANT)
    ss = 4
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    k = h * ss * SLANT
    ImageDraw.Draw(big).polygon([(0, 0), (w * ss, 0), (w * ss - k, h * ss), (0, h * ss)], fill=(*rgb(C["primary_fill"]), 255))
    if corner:
        m = Image.new("L", big.size, 255)
        md = ImageDraw.Draw(m)
        md.rectangle((0, 0, corner * ss, corner * ss), fill=0)
        md.pieslice((0, 0, corner * 2 * ss, corner * 2 * ss), 180, 270, fill=255)
        big.putalpha(ImageChops.multiply(big.getchannel("A"), m))
    img = big.resize((w, h), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    cap = fnt.getbbox("H")
    tracked(d, (pad, (h - (cap[3] - cap[1])) / 2 - cap[1]), text, fnt, (*rgb(C["on_primary"]), 255), track)
    return img


def panel(w: int, h: int, fill, border, radius: int, shadow: int = 0) -> Image.Image:
    """Graphite panel: fill, 1 px border, small radius, optional soft drop shadow (margin = shadow)."""
    m = shadow
    img = Image.new("RGBA", (w + 2 * m, h + 2 * m), (0, 0, 0, 0))
    if shadow:
        sh = Image.new("L", img.size, 0)
        ImageDraw.Draw(sh).rounded_rectangle((m, m + shadow // 4, m + w - 1, m + h - 1 + shadow // 4), radius, fill=150)
        sh = sh.filter(ImageFilter.GaussianBlur(shadow / 2.6))
        img.putalpha(sh)
    ss = 4
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    bd = ImageDraw.Draw(big)
    bd.rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius * ss, fill=border)
    bd.rounded_rectangle((ss, ss, w * ss - 1 - ss, h * ss - 1 - ss), max(radius - 1, 0) * ss, fill=fill)
    img.alpha_composite(big.resize((w, h), Image.LANCZOS), (m, m))
    return img


# ───────────────────────────────────────────────────────────────── the one panel
# Every boot screen's panel is a focused desktop window, measured off a screenshot of a Ghostty
# on the desktop: the terminals' glass (their graphite at the terminals' opacity over a light blur
# of what is behind), the active window's border (the accent, lighter at the top left), its corner
# and shadow (config/hypr/hyprland.conf, templates/hyprland-colors.conf), and the title bar every
# window has: an opaque strip of `surface`, 28 logical px. Where a window has its title and
# buttons, the strip carries the house tab (what this panel is) and the mode. Physical pixels at
# the desktop's 1.25 scale.
GLASS = PAL["term"]["opacity"]       # 0.60: the fill's opacity where the backdrop is still and can be blurred
SOLID = 0.72          # the plymouth card: the rain moves behind it, so no baked blur; a little denser instead
P_BORDER, P_RADIUS = 2, 4            # border_size 2, rounding 3 (logical) -> 2.5, 3.75 px
SH_RANGE, SH_POWER, SH_DY, SH_ALPHA = 22, 3, 8, 0.627     # shadow: range 18, render_power 3, offset 0 6, #000 a0
SH_LOGICAL = {"range": 18, "power": 3, "dy": 6, "alpha": SH_ALPHA}    # the same in logical px (the login screen's)
SH_M = SH_RANGE + SH_DY              # the margin a shadow needs round its panel
BLUR_PX = 2.0         # blur size 1, passes 1: one kawase down/up step, about this gaussian radius
TITLE_L = 28          # the title bar, logical px (35 physical)
TITLE_H = 35
# The loading bar is the desktop's meter (widgets/osd: PITCH 12, GAP 3, 8 high, logical px): slanted
# segments with a clear gap between them, the lit part ending on the same slant.
SEG_H, SEG_PITCH = 10, 15
SEG_UNLIT = "n5"      # on glass; the OSD's card is opaque and uses `overlay`


def rr_mask(w: int, h: int, r: int, ss: int = 4) -> Image.Image:
    big = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(big).rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), r * ss, fill=255)
    return big.resize((w, h), Image.LANCZOS)


def shadow(w: int, h: int) -> Image.Image:
    """A window's drop shadow as Hyprland draws it (black, fading as (1 - d/range)^power, pushed
    down by the offset, nothing under the window itself). The panel sits at (SH_M, SH_M)."""
    m = SH_M
    yy, xx = np.mgrid[0:h + 2 * m, 0:w + 2 * m].astype(np.float32) + 0.5
    qx = np.abs(xx - (m + w / 2)) - (w / 2 - P_RADIUS)
    qy = np.abs(yy - (m + SH_DY + h / 2)) - (h / 2 - P_RADIUS)
    d = np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - P_RADIUS
    a = SH_ALPHA * np.clip(1 - np.maximum(d, 0) / SH_RANGE, 0, 1) ** SH_POWER
    alpha = Image.fromarray((a * 255).astype(np.uint8), "L")
    cut = Image.new("L", alpha.size, 255)
    cut.paste(ImageChops.invert(rr_mask(w, h, P_RADIUS)), (m, m))
    out = Image.new("RGBA", alpha.size, (0, 0, 0, 0))
    out.putalpha(ImageChops.multiply(alpha, cut))
    return out


def frosted(crop: Image.Image, seed: int = 5) -> Image.Image:
    """What Hyprland's blur leaves of the backdrop behind a window: softened a little, a touch
    more colour (vibrancy 0.1), fine noise (0.012)."""
    im = ImageEnhance.Color(crop.convert("RGB").filter(ImageFilter.GaussianBlur(BLUR_PX))).enhance(1.1)
    a = np.asarray(im, dtype=np.float32)
    n = (np.random.default_rng(seed).random(a.shape[:2], dtype=np.float32) - 0.5) * 2 * 0.012 * 255
    return Image.fromarray(np.clip(np.rint(a + n[..., None]), 0, 255).astype(np.uint8), "RGB")


def border_fill(w: int, h: int, active: bool = True, colours: tuple | None = None) -> Image.Image:
    """A window border's colour: the active one runs from primary_fill to primary
    (col.active_border; on screen the top edge is the light end and the bottom the dark one, the
    sides half way at mid height); an unfocused one is `border`."""
    if not active:
        return Image.new("RGBA", (w, h), (*rgb(C["border"]), 255))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    t = (yy / max(h - 1, 1) + 0 * xx)[..., None]
    c0, c1 = colours or (rgb(C["primary_fill"]), rgb(C["primary"]))
    g = np.array(c0, np.float32) * (1 - t) + np.array(c1, np.float32) * t
    return Image.fromarray(np.rint(g).astype(np.uint8), "RGB").convert("RGBA")


def panel_face(w: int, h: int, alpha: float, under: Image.Image | None = None, active: bool = True) -> Image.Image:
    """The panel without its shadow: graphite at alpha (over `under`, the frosted backdrop, when it
    is baked), the window border, rounded corners. title_row() goes on top of it."""
    face = Image.new("RGBA", (w, h), (*rgb(C["bg"]), round(alpha * 255)))
    if under is not None:
        base = under.convert("RGBA")
        base.alpha_composite(face)
        face = base
    inner = Image.new("L", (w, h), 0)
    inner.paste(rr_mask(w - 2 * P_BORDER, h - 2 * P_BORDER, P_RADIUS - P_BORDER), (P_BORDER, P_BORDER))
    ring = ImageChops.subtract(rr_mask(w, h, P_RADIUS), inner)
    face.paste(border_fill(w, h, active), (0, 0), ring)
    face.putalpha(ImageChops.multiply(face.getchannel("A"), rr_mask(w, h, P_RADIUS)))
    return face


def title_row(scale: float = TITLE_H / TITLE_L, text: str | None = "SIGN IN", width: int | None = None) -> Image.Image:
    """A panel's title bar, to lay over its top edge (the border's ring is left clear): the opaque
    strip a window's title bar is, the slanted tab at its left (text=None: no tab, for the splash,
    whose tab changes), the mode as the bar shows it at its right. scale is px per logical px: the
    login screen asks for 2 and lets the greeter scale it down, everything else is drawn 1:1."""
    r = lambda v: int(round(v * scale))
    b = r(GDM_BORDER)
    W = width or r(GDM_PROMPT_W + 2 * GDM_PAD_X + 2 * GDM_BORDER)
    H = r(TITLE_L)
    rad = max(r(GDM_RADIUS) - b, 0)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    strip = Image.new("L", (W, H), 0)
    strip.paste(rr_mask(W - 2 * b, H + rad, rad).crop((0, 0, W - 2 * b, H - b)), (b, b))
    img.paste(Image.new("RGBA", (W, H), (*rgb(C["surface"]), 255)), (0, 0), strip)
    if text:
        img.alpha_composite(tab(text, H - b, 12.5 * scale, pad=r(14), corner=rad), (b, b))
    tag = mode_tag(12 * scale, 2.4 * scale)
    img.alpha_composite(tag, (W - r(14) - tag.width, b + (H - b - tag.height) // 2))
    return img


gdm_header = title_row      # boot/lock.py's name for it


def glass(frame: Image.Image, x: int, y: int, w: int, h: int, face: bool = True, active: bool = True) -> None:
    """Bake a glass panel into a still frame (RGB, in place): shadow, frosted backdrop, fill, border.
    face=False leaves the fill and border out, for a screen that draws those itself (the lock)."""
    under = frosted(frame.crop((x, y, x + w, y + h)))
    sh = shadow(w, h)
    frame.paste((0, 0, 0), (x - SH_M, y - SH_M), sh.getchannel("A"))
    if not face:
        frame.paste(under, (x, y), rr_mask(w, h, P_RADIUS))
        return
    front = panel_face(w, h, GLASS, under, active)
    frame.paste(front.convert("RGB"), (x, y), front.getchannel("A"))


def card(w: int, h: int, alpha: float = SOLID, with_shadow: bool = True, active: bool = True) -> Image.Image:
    """The same panel as a sprite over whatever is behind (no baked blur); margin SH_M with a shadow."""
    if not with_shadow:
        return panel_face(w, h, alpha, active=active)
    out = shadow(w, h)
    out.alpha_composite(panel_face(w, h, alpha, active=active), (SH_M, SH_M))
    return out


def seg(fill) -> Image.Image:
    """One segment of the loading bar: a 20° parallelogram, its slant's width short of the pitch."""
    return parallelogram(SEG_PITCH, SEG_H, fill)


def seg_row(n: int, fill) -> Image.Image:
    img = Image.new("RGBA", (n * SEG_PITCH, SEG_H), (0, 0, 0, 0))
    one = seg(fill)
    for i in range(n):
        img.alpha_composite(one, (i * SEG_PITCH, 0))
    return img


def seg_cap(fill, right: bool, h: int = SEG_H, w: int = 4) -> Image.Image:
    """The slanted end of a bar h tall, w px wide: what a segment's edge is. For GRUB, whose bar
    is one stretched strip between two end pieces."""
    ss = 4
    k = h * SLANT
    big = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    pts = [(0, 0), (w * ss, 0), ((w - k) * ss, h * ss), (0, h * ss)] if right else \
          [(k * ss, 0), (w * ss, 0), (w * ss, h * ss), (0, h * ss)]
    ImageDraw.Draw(big).polygon(pts, fill=fill)
    return big.resize((w, h), Image.LANCZOS)


# ───────────────────────────────────────────────────────────────── code rain
# The wallpaper's rain scene (widgets/wall/wall.py, RAIN_FS) rebuilt from sprites: every glyph
# column carries one to three streams; a stream is a strip of glyphs whose trail fades as
# (1 - d/len)^2 behind a bright head, stepping down one cell at a time. No music at boot, so
# a slow synthetic beat (two bars of soft kicks) brightens drifting patches of columns and nudges
# the fall. GRUB and the login screen show the splash's first frame (frame0 below).
REF_W, REF_H = 2560, 1600          # the panel; plymouth scales everything to other screens


def _pick_size(argv: list[str]) -> tuple[int, int]:
    """--size WxH: the screen the art is for (GRUB's mode). Without it, the reference panel."""
    if "--size" not in argv[:-1]:
        return REF_W, REF_H
    w, _, h = argv[argv.index("--size") + 1].partition("x")
    if not (w.isdigit() and h.isdigit()) or int(w) < 1024 or int(h) < 640:
        print(f"generate.py: --size wants WxH of 1024x640 or more (plymouth scales no smaller), not '{argv[argv.index('--size') + 1]}'", file=sys.stderr)
        sys.exit(2)
    return int(w), int(h)


# Every size above is in design px: pixels of the 2560x1600 panel. Another screen sees the design
# scaled by U, fitted to the screen as plymouth fits it (its S is this U), and its picture is the
# CANVAS: the screen in design px, as wide or as tall as the reference and longer the other way, so
# the rain has as many rows as plymouth gives it there and a column for every one it draws. The art
# is drawn on the canvas and brought to the screen's size at the end; at 2560x1600 both are the same.
SCR_W, SCR_H = _pick_size(sys.argv)
U = min(SCR_W / REF_W, SCR_H / REF_H)
CANVAS_W, CANVAS_H = round(SCR_W / U), round(SCR_H / U)


def sp(v: float, least: int = 1) -> int:
    """design px -> screen px, never below least"""
    return max(least, round(v * U))


def to_screen(img: Image.Image) -> Image.Image:
    """A canvas-sized picture at the screen's size."""
    return img if img.size == (SCR_W, SCR_H) else img.resize((SCR_W, SCR_H), Image.LANCZOS)
CELL = 27                          # glyph cell: the wallpaper's 22 px at 1.25
COLW = 17                          # 0.62 of the cell, as in the wallpaper
LENS = (10, 13, 17, 21, 26, 32)    # trail lengths in cells
NVAR = 3                           # glyph variants per length (a step sometimes swaps: glyphs change)
GLYPHS = [chr(c) for c in range(0xFF66, 0xFF9E)] + list("0123456789:.=*+-<>|")
RAIN = dict(
    FPS=25,             # refresh rate: streams step at most 13 cells/s, so 25 is plenty (and cheap)
    SPD_MIN=4.5, SPD_MAX=13.0,     # cells per second
    P2=0.72, P3=0.30,   # share of columns with a 2nd / 3rd stream: dense, never a wall
    GAP=20.0,           # a finished stream waits up to this many cells above the screen
    OP_MIN=0.55, OP_RNG=0.35,      # base opacity: near and far streams
    BEAT=16,            # ticks per beat (~94 bpm)
    SWAP=0.05,          # chance a step swaps the glyphs
)


def rain_colors() -> dict:
    return {"bg_top": mix(C["n1"], C["n2"], 0.35), "bg_bot": mix(C["n1"], (0, 0, 0), 0.45),
            # the mode's accent and nothing else: a10 at the head, a9 behind it, a7 where the trail
            # dies (a11 and a12 are text tints, near white: heads in them read as white glyphs)
            "head": rgb(C["a10"]), "near": mix(C["a10"], C["a9"], 0.5), "body": rgb(C["a9"]),
            "tail": rgb(C["a7"])}


def glyph_masks(cw: int = COLW, ch: int = CELL) -> list[Image.Image]:
    """The wallpaper's atlas: mirrored half-width katakana and digits, squeezed into 0.62-wide cells
    (bold here: at boot there is no music to carry thin strokes)."""
    ss = ch * 4
    fnt = font(f"{PAL['fonts']['glyph']}:style=Bold", int(ss * 0.8))
    out = []
    for g in GLYPHS:
        big = Image.new("L", (ss, ss), 0)
        d = ImageDraw.Draw(big)
        bb = d.textbbox((0, 0), g, font=fnt)
        d.text(((ss - (bb[2] - bb[0])) / 2 - bb[0], (ss - (bb[3] - bb[1])) / 2 - bb[1]), g, font=fnt, fill=255)
        out.append(ImageOps.mirror(big).resize((cw, ch), Image.LANCZOS))
    return out


def strips(seed: int = 7) -> list[Image.Image]:
    """One image per (length, variant): tail at the top, the head cell at the bottom."""
    rnd = random.Random(seed)
    masks = glyph_masks()
    col = rain_colors()
    out = []
    for L in LENS:
        for _ in range(NVAR):
            img = Image.new("RGBA", (COLW, L * CELL), (0, 0, 0, 0))
            for i in range(L):
                d = L - 1 - i                      # cells behind the head
                t = d / L
                if d == 0:
                    c, a = col["head"], 1.0
                elif d == 1:
                    c, a = col["near"], 0.95
                else:
                    u = (t - 1 / L) / (1 - 1 / L)
                    c = mix(col["body"], col["tail"], min(1.0, u * 1.3)) if u > 0.08 else mix(col["near"], col["body"], u / 0.08)
                    a = 0.95 * (1 - t) ** 1.6 + 0.06
                layer = Image.new("RGBA", (COLW, CELL), (*c, 0))
                layer.putalpha(masks[rnd.randrange(len(masks))].point(lambda v, a=a: int(v * a)))
                img.alpha_composite(layer, (0, i * CELL))
            out.append(img)
    return out


class Rain:
    """Python twin of the plymouth script's rain (boot/plymouth/digitalis.script): same rules,
    same constants, the same per-stream state (pos, nxt), so a state written by one can be
    carried on by the other."""

    def __init__(self, w: int, h: int, seed: int = 3):
        self.r = random.Random(seed)
        self.s = min(w / REF_W, h / REF_H)
        self.cw, self.ch = COLW * self.s, CELL * self.s
        self.rows = h / self.ch
        self.ncol = int(w / self.cw) + 1
        self.tick_n, self.surge, self.beat_n = 0, 0.0, 0
        self.st = []
        for c in range(self.ncol):
            q = self.r.random()
            for _ in range(1 + (q < RAIN["P2"]) + (q < RAIN["P3"])):
                self.st.append(self._spawn({"c": c}, first=True))

    def _spawn(self, s: dict, first: bool = False) -> dict:
        r = self.r
        s["li"] = int(r.random() * len(LENS))
        s["v"] = s["li"] * NVAR + int(r.random() * NVAR)
        s["L"] = LENS[s["li"]]
        s["spd"] = (RAIN["SPD_MIN"] + r.random() * (RAIN["SPD_MAX"] - RAIN["SPD_MIN"])) / RAIN["FPS"]
        # nxt: the row whose top the head crosses next; the strip's top sits at row nxt - L
        if first:
            s["pos"] = r.random() * (self.rows + s["L"])
            s["nxt"] = int(s["pos"]) + 1
        else:
            s["nxt"] = -int(r.random() * RAIN["GAP"])
            s["pos"] = s["nxt"] - 0.5
        s["op"] = RAIN["OP_MIN"] + r.random() * RAIN["OP_RNG"]
        s["glow"] = 0.0
        return s

    def _beat(self) -> None:
        amp = 1.0 if self.beat_n % 2 == 0 else 0.55          # strong on 1 and 3, soft on 2 and 4
        self.beat_n += 1
        self.surge = amp
        for _ in range(2 + int(self.r.random() * 2)):
            pc = self.r.random() * self.ncol
            rad = 5 + self.r.random() * 8
            for s in self.st:
                d = abs(s["c"] - pc) / rad
                if d < 1:
                    g = amp * (1 - d * d) ** 2
                    s["glow"] = max(s["glow"], g)

    def tick(self) -> None:
        self.tick_n += 1
        if self.tick_n % RAIN["BEAT"] == 0:
            self._beat()
        self.surge *= 0.88
        k = 1 + 0.4 * self.surge
        for s in self.st:
            s["pos"] += s["spd"] * k
            if s["pos"] >= s["nxt"]:
                rr = s["nxt"]
                s["nxt"] = rr + 1
                if rr - s["L"] + 1 > self.rows:
                    self._spawn(s)
                elif self.r.random() < RAIN["SWAP"]:
                    s["v"] = s["li"] * NVAR + int(self.r.random() * NVAR)
            if s["glow"] > 0.004:
                s["glow"] *= 0.9

    def render(self, imgs: list[Image.Image], bg: Image.Image) -> Image.Image:
        return compose(bg, imgs, self.st, self.cw, self.ch)


def compose(bg: Image.Image, imgs: list[Image.Image], streams: list[dict], cw: float = COLW, ch: float = CELL) -> Image.Image:
    """A frame the way plymouth builds it: the backdrop image, then every stream's strip blended
    over it at the stream's opacity (8 bits, in the script's sprite order)."""
    out = bg.convert("RGBA")
    for s in streams:
        o = (s["op"] + (1 - s["op"]) * s.get("glow", 0.0)) * DIM
        im = imgs[s["v"]].copy()
        im.putalpha(im.getchannel("A").point(lambda v, o=o: int(v * o + 0.5)))
        x, y = int(s["c"] * cw), int((s["nxt"] - s["L"]) * ch)
        if -im.height < y < out.height and x < out.width:
            out.alpha_composite(im, (x, y))
    return out


def dithered(rgb: np.ndarray, seed: int = 3) -> Image.Image:
    """Floating-point RGB to an 8-bit image with one step of triangular noise per pixel. The rain's
    backdrop fades between two dark greys a few levels apart: rounded straight to 8 bits it fell
    into visible bands. The live wallpaper does the same in its shaders (widgets/wall, dither8)."""
    rng = np.random.default_rng(seed)
    n = rng.random(rgb.shape[:2], dtype=np.float32) + rng.random(rgb.shape[:2], dtype=np.float32) - 1.0
    return Image.fromarray(np.clip(np.rint(rgb + n[..., None]), 0, 255).astype(np.uint8), "RGB")


def backdrop(w: int | None = None, h: int | None = None) -> Image.Image:
    """What the rain falls over, on all three screens: a dark vertical fade, dithered. Plymouth
    shows it as an image too (its own gradient fill has another curve and its own noise).
    The canvas's size unless told otherwise."""
    w, h = w or CANVAS_W, h or CANVAS_H
    col = rain_colors()
    y = np.clip((np.arange(h, dtype=np.float32) + 0.5) * 2 / h - 0.5, 0, 1)[:, None, None]
    grad = np.array(col["bg_top"], np.float32) * (1 - y) + np.array(col["bg_bot"], np.float32) * y
    return dithered(np.broadcast_to(grad, (h, w, 3)))


# One frame for everything: the splash starts from it, GRUB and the login screen show it.
# The simulation runs FRAME0_TICKS ticks from FRAME0_SEED so the picture is rain in full fall
# (some streams half out of the bottom, some still waiting above the top), then the beat is reset:
# no glow, tick 0. plymouth() writes this state into the script; frame0() draws it.
FRAME0_SEED, FRAME0_TICKS = 11, 150
DIM = 0.72            # the rain's brightness behind every screen (1 = the strips as drawn)
_frame0: dict = {}


def frame0_state() -> Rain:
    if "sim" not in _frame0:
        sim = Rain(CANVAS_W, CANVAS_H, FRAME0_SEED)       # the canvas: design px, so its scale is 1
        for _ in range(FRAME0_TICKS):
            sim.tick()
        sim.tick_n, sim.surge, sim.beat_n = 0, 0.0, 0
        for s in sim.st:
            s["glow"] = 0.0
            s["spd"], s["pos"], s["op"] = round(s["spd"], 5), round(s["pos"], 4), round(s["op"], 4)   # as the script reads them
        _frame0["sim"] = sim
    return _frame0["sim"]


def frame0() -> Image.Image:
    """The splash's first frame = the GRUB background = the login background (RGB, the canvas)."""
    if "img" not in _frame0:
        _frame0["img"] = frame0_state().render(strips(), backdrop()).convert("RGB")
    return _frame0["img"].copy()


def mode_tag(size: float, track: float, color: str | None = None) -> Image.Image:
    """The mode's name as the bar's mode tab shows it (templates/waybar-style.css #custom-mode):
    the triangle, then the label, both in the accent text colour, display face at weight 600.
    The triangle is drawn (the display face has no U+25E2; the bar takes it from a fallback font):
    cap height square, standing on the baseline. Trimmed to the ink, so callers place it by its box."""
    fnt = font(f"{DISPLAY}:style=SemiBold", int(size))
    fill = (*rgb(color or C["primary_text"]), 255)
    cap = fnt.getbbox("H")
    ch = cap[3] - cap[1]
    gap = round(size * 0.42)
    tw = tracked_width(NAME, fnt, track)
    img = Image.new("RGBA", (int(ch + gap + tw + 2), ch), (0, 0, 0, 0))
    ss = 4
    tri = Image.new("L", (ch * ss, ch * ss), 0)
    ImageDraw.Draw(tri).polygon([(ch * ss, 0), (ch * ss, ch * ss), (0, ch * ss)], fill=255)
    img.paste(Image.new("RGBA", (ch, ch), fill), (0, 0), tri.resize((ch, ch), Image.LANCZOS))
    tracked(ImageDraw.Draw(img), (ch + gap, -cap[1]), NAME, fnt, fill, track)
    return img


# ───────────────────────────────────────────────────────────────── plymouth
CARD_W, CARD_PAD, HEAD_H = 720, 34, TITLE_H      # boot card at the reference size
NSEG = (CARD_W - 2 * CARD_PAD) // SEG_PITCH
MODES_TAB = {"boot": "SYSTEM START", "shutdown": "SHUTTING DOWN", "reboot": "RESTARTING", "updates": "UPDATING"}


# The boot log under the card (the script's status lines): a small unfocused terminal, its title bar
# naming it, LOGN lines of the units systemd has just started in JetBrains Mono (the system's copy:
# plymouth runs as root and sees no one's own fonts; the theme names it, so the initramfs carries it).
LOGN, LOG_LH, LOG_PAD_X, LOG_PAD_Y, LOG_TEXT_X, LOG_GAP = 6, 22, 18, 12, 34, 18
LOG_FONT, LOG_PT = "JetBrains Mono", 12           # Pango points at 96 dpi: 16 px
LOG_FONT_FILE = "/usr/share/fonts/truetype/jetbrains-mono/JetBrainsMono-Regular.ttf"
LOG_FADE = 0.12                                   # each older line this much fainter
LOG_H = TITLE_H + 2 * LOG_PAD_Y + LOGN * LOG_LH
# shutting down, the bar's charge falls by this each frame: e^(-t / 1.2 s), quick then slower
DRAIN_TAU = 1.2


def log_panel() -> Image.Image:
    """The boot log's panel: an unfocused window (grey border) with its title bar, margin SH_M."""
    img = card(CARD_W, LOG_H, active=False)
    W, b = CARD_W, P_BORDER
    rad = P_RADIUS - b
    strip = Image.new("L", (W, TITLE_H), 0)
    strip.paste(rr_mask(W - 2 * b, TITLE_H + rad, rad).crop((0, 0, W - 2 * b, TITLE_H - b)), (b, b))
    bar = Image.new("RGBA", (W, TITLE_H), (0, 0, 0, 0))
    bar.paste(Image.new("RGBA", (W, TITLE_H), (*rgb(C["surface"]), 255)), (0, 0), strip)
    fnt = font(f"{DISPLAY}:style=SemiBold", int(12.5 * TITLE_H / TITLE_L))
    cap = fnt.getbbox("H")
    tracked(ImageDraw.Draw(bar), (LOG_PAD_X, b + (TITLE_H - b - (cap[3] - cap[1])) / 2 - cap[1]), "JOURNAL", fnt,
            (*rgb(C["muted"]), 255), 12.5 * TITLE_H / TITLE_L * 0.2)
    img.alpha_composite(bar, (SH_M, SH_M))
    return img


def boot_card() -> tuple[Image.Image, dict]:
    """The boot card: the panel every boot screen uses (title row with tab and mode, the wordmark,
    room for the loading bar). The rain moves behind it, so it is the SOLID panel, not baked glass."""
    mark = wordmark(60, label=False)
    seg_y = HEAD_H + CARD_PAD + mark.height + 30
    H = seg_y + SEG_H + CARD_PAD
    sh = SH_M
    img = card(CARD_W, H)
    img.alpha_composite(title_row(text=None, width=CARD_W), (sh, sh))
    img.alpha_composite(mark, (sh + CARD_PAD, sh + HEAD_H + CARD_PAD))
    return img, {"shadow": sh, "w": CARD_W, "h": H, "seg_y": seg_y}


def plymouth() -> None:
    d = OUT / "plymouth"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    imgs = strips()
    load = []
    for i, im in enumerate(imgs):
        im.save(d / f"rain{i:02d}.png", optimize=True)
        load.append(f'strip_src[{i}] = Image("rain{i:02d}.png");')
    load.append(" ".join(f"slen[{i}] = {L};" for i, L in enumerate(LENS)))
    backdrop().save(d / "bg.png", optimize=True)
    # the first frame: every stream's state, in the order the script creates its sprites
    sim = frame0_state()
    neg = lambda x: f"0 - {-x:g}" if x < 0 else f"{x:g}"      # the script's parser: no unary minus needed
    init = [f"i_col[{n}] = {s['c']}; i_li[{n}] = {s['li']}; i_v[{n}] = {s['v']}; i_spd[{n}] = {s['spd']:.5f}; "
            f"i_pos[{n}] = {neg(s['pos'])}; i_nxt[{n}] = {neg(s['nxt'])}; i_op[{n}] = {s['op']:.4f};"
            for n, s in enumerate(sim.st)]
    init.append(f"NINIT = {len(sim.st)};")
    init.append(f"INIT_NCOL = {sim.ncol};")
    card, geo = boot_card()
    card.save(d / "card.png", optimize=True)
    for k, text in MODES_TAB.items():
        tab(text, HEAD_H - P_BORDER, 12.5 * TITLE_H / TITLE_L, pad=18, corner=P_RADIUS - P_BORDER).save(d / f"tab_{k}.png")
    segw = SEG_PITCH
    seg((*rgb(C[SEG_UNLIT]), 255)).save(d / "seg_off.png")
    seg((*rgb(C["primary"]), 255)).save(d / "seg_on.png")
    panel(CARD_W - 2 * CARD_PAD, 50, (*rgb(C["bg"]), 255), (*rgb(C["border_strong"]), 255), 3).save(d / "field.png")
    log_panel().save(d / "log.png", optimize=True)
    col = rain_colors()
    f3 = lambda c: ", ".join(f"{v / 255:.3f}" for v in (rgb(c) if isinstance(c, str) else c))
    script = (REPO / "boot" / "plymouth" / "digitalis.script").read_text()
    subs = {"@BG_TOP@": f3(col["bg_top"]), "@BG_BOT@": f3(col["bg_bot"]), "@FG@": f3(C["fg"]),
            "@MUTED@": f3(C["muted"]), "@WARN@": f3(C["warn"]), "@STRIPS@": "\n".join(load), "@INIT@": "\n".join(init), "@DIM@": f"{DIM:g}",
            "@NLEN@": str(len(LENS)), "@NVAR@": str(NVAR), "@REF_W@": str(REF_W), "@REF_H@": str(REF_H),
            "@CELL@": str(CELL), "@COLW@": str(COLW), "@CARD_SHADOW@": str(geo["shadow"]),
            "@CARD_W@": str(geo["w"]), "@CARD_H@": str(geo["h"]), "@SEG_Y@": str(geo["seg_y"]),
            "@CARD_PAD@": str(CARD_PAD), "@NSEG@": str(NSEG), "@TAB_IN@": str(P_BORDER), "@SEGW@": str(segw),
            "@PRIMARY@": f3(C["primary"]), "@FG_DIM@": f3(C["fg_dim"]),
            "@DRAIN_K@": f"{math.exp(-1 / (DRAIN_TAU * RAIN['FPS'])):.5f}",
            "@LOGN@": str(LOGN), "@LOG_LH@": str(LOG_LH), "@LOG_PAD_X@": str(LOG_PAD_X), "@LOG_PAD_Y@": str(TITLE_H + LOG_PAD_Y),
            "@LOG_TEXT_X@": str(LOG_TEXT_X), "@LOG_GAP@": str(LOG_GAP), "@LOG_FONT@": LOG_FONT, "@LOG_PT@": str(LOG_PT),
            "@LOG_FADE@": f"{LOG_FADE:g}", "@LOG_H@": str(LOG_H)}
    subs.update({f"@{k}@": str(v) for k, v in RAIN.items()})
    for k, v in subs.items():
        script = script.replace(k, v)
    assert "@" not in script.replace("@ ", ""), [l for l in script.splitlines() if "@" in l]
    (d / "digitalis.script").write_text(script)
    (d / "digitalis.plymouth").write_text((REPO / "boot" / "plymouth" / "digitalis.plymouth").read_text()
                                          .replace("@LOG_FONT@", LOG_FONT))     # no size: the initramfs builder fc-matches it
    print("plymouth assets ->", d)


# ───────────────────────────────────────────────────────────────── grub
# GRUB draws text from 1-bit .pf2 fonts, blends PNGs but cannot blur, and paints a theme's
# components in REVERSE order of the file (gui_canvas.c adds each new one at the head of its
# list): whatever theme.txt lists later lies underneath. So everything that never changes is
# baked into the background at the screen's size (GRUB_GFXMODE is exactly that mode, so it shows
# 1:1): the glass panel with its shadow, the title row, the wordmark, the unlit loading bar, the
# key hints. GRUB itself draws only the entries, the countdown text and the countdown's bar, at
# the pixel positions grub_layout() works out for the same screen.
G_LEFT, G_TOP = 0.07, 0.19      # the panel's left and top (of the screen)
G_W = 820                       # its width, design px
G_HEAD, G_PAD = TITLE_H, 30     # title bar; inset of the wordmark, bar and hints
G_MARK_Y = G_HEAD + 30                    # wordmark (64 px tall)
G_SEG_Y = G_MARK_Y + 64 + 30              # loading bar
G_ITEMS_Y = G_SEG_Y + SEG_H + 30          # a divider, then the entries
G_ITEMS_H = 300
G_FOOT = 60                               # foot row: key hints, countdown
G_H = G_ITEMS_Y + G_ITEMS_H + G_FOOT
G_NSEG = (G_W - 2 * G_PAD) // SEG_PITCH
G_BAR_BOX = 28                  # GRUB never draws a progress bar less than this tall
G_FOOT_TEXT = 20                # the foot row's text, px below the row's top
G_HINTS = (("UP DOWN", "SELECT"), ("ENTER", "BOOT"), ("E", "EDIT"), ("C", "CONSOLE"))


TERM_CLEAR = 0.06                # of the screen kept clear round GRUB's terminal on every side


def term_rect() -> tuple[int, int, int, int]:
    """GRUB's terminal window, screen px: theme.txt places it here and terminal.png is the first
    frame cut to it, so the two meet the screen round them exactly (154, 96, 2252, 1408 at 2560x1600)."""
    x, y = round(SCR_W * TERM_CLEAR), round(SCR_H * TERM_CLEAR)
    return x, y, SCR_W - 2 * x, SCR_H - 2 * y


def grub_geo() -> dict:
    """The panel on the canvas (design px), where the art is drawn."""
    x0, y0 = int(CANVAS_W * G_LEFT), int(CANVAS_H * G_TOP)
    return {"x": x0, "y": y0, "bar_x": x0 + G_PAD, "bar_y": y0 + G_SEG_Y, "bar_w": G_NSEG * SEG_PITCH}


def grub_layout() -> dict:
    """What GRUB draws, in screen px: theme.txt's positions and sizes, the pieces of its bar.
    The bar's box stays G_BAR_BOX tall at any scale (GRUB's least), centred on the segments."""
    g = grub_geo()
    at = lambda v: round(v * U)
    seg_top = g["bar_y"] * U
    box_y = round(seg_top + SEG_H * U / 2 - G_BAR_BOX / 2)
    return {"bar_x": at(g["bar_x"]), "bar_w": at(g["bar_w"]), "box_y": box_y,
            "pad": round(seg_top) - box_y, "seg_h": sp(SEG_H, 2), "cap_w": sp(4, 3),
            "menu_x": at(g["x"] + 10), "menu_y": at(g["y"] + G_ITEMS_Y + 12),
            "menu_w": at(G_W - 20), "menu_h": at(G_ITEMS_H - 24),
            "item_h": sp(50), "item_space": sp(4), "sel_w": sp(20, 8), "sel_edge": sp(4, 2), "scroll_w": sp(4, 3),
            "count_x": at(g["x"] + G_W - G_PAD - 260), "count_y": at(g["y"] + G_H - G_FOOT + G_FOOT_TEXT - 2),
            "count_w": at(260), "item_pt": sp(26, 12), "small_pt": sp(20, 12), "mono_pt": sp(20, 12)}


def grub_art() -> tuple[Image.Image, Image.Image]:
    """The background (frame 0 with the panel baked in) and the loading bar's mask, screen-sized."""
    g = grub_geo()
    x0, y0 = g["x"], g["y"]
    fr = frame0()
    glass(fr, x0, y0, G_W, G_H)
    d = ImageDraw.Draw(fr)
    for y in (G_ITEMS_Y - 1, G_H - G_FOOT):
        d.line((x0 + P_BORDER, y0 + y, x0 + G_W - 1 - P_BORDER, y0 + y), fill=rgb(C["border"]))
    over = lambda im, xy: fr.paste(im.convert("RGB"), xy, im.getchannel("A"))
    over(title_row(text="BOOT MENU", width=G_W), (x0, y0))
    over(wordmark(64, label=False), (x0 + G_PAD, y0 + G_MARK_Y))
    # key hints: the key bright, what it does dimmer, tracked caps like every small label
    fnt = font(f"{DISPLAY}:style=SemiBold", 18)
    x, ty = x0 + G_PAD, y0 + G_H - G_FOOT + G_FOOT_TEXT
    for key, what in G_HINTS:
        x = tracked(d, (x, ty), key, fnt, rgb(C["fg"]), 1.5) + 9
        x = tracked(d, (x, ty), what, fnt, rgb(C["fg_dim"]), 1.5) + 28
    # the loading bar. GRUB can only stretch a bar's pixmaps, so the slanted segments are a mask:
    # the panel's own pixels over the bar's 28 px box, with the segments cut out as holes. GRUB's
    # bar (unlit colour, the lit part growing from the left) shows through the holes; when the
    # countdown is stopped the bar is gone and the holes show the unlit segments baked in here.
    # Both are brought to the screen's size whole, so the mask's pixels are the background's exactly.
    row = seg_row(G_NSEG, (*rgb(C[SEG_UNLIT]), 255))
    plain = to_screen(fr.copy())                      # the panel before the segments: the mask's pixels
    holes = Image.new("L", fr.size, 0)
    holes.paste(row.getchannel("A"), (g["bar_x"], g["bar_y"]))
    over(row, (g["bar_x"], g["bar_y"]))
    L = grub_layout()
    box = (L["bar_x"], L["box_y"], L["bar_x"] + L["bar_w"], L["box_y"] + G_BAR_BOX)
    mask = plain.crop(box).convert("RGBA")
    mask.putalpha(ImageChops.invert(to_screen(holes).crop(box)))
    return to_screen(fr), mask


def grub() -> None:
    d = OUT / "grub"
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    L = grub_layout()
    bg, mask = grub_art()
    # PNG, not JPEG: JPEG's compression smooths the dither away and the bands come back
    bg.save(d / "background.png", optimize=True)
    mask.save(d / "bar_mask.png")
    # GRUB's own bar, under the mask: a strip as tall as the segments in the middle of the 28 px box
    # (clear pieces above and below), with slanted ends, so the lit part ends on the segments' slant
    # and the bar is a slanted bar even where the mask is not over it.
    pad, sh = L["pad"], L["seg_h"]
    for name, colour in (("bar", SEG_UNLIT), ("hl", "primary")):
        fill = (*rgb(C[colour]), 255)
        Image.new("RGBA", (8, pad), (0, 0, 0, 0)).save(d / f"{name}_n.png")
        Image.new("RGBA", (8, G_BAR_BOX - sh - pad), (0, 0, 0, 0)).save(d / f"{name}_s.png")
        Image.new("RGBA", (8, sh), fill).save(d / f"{name}_c.png")
        seg_cap(fill, right=False, h=sh, w=L["cap_w"]).save(d / f"{name}_w.png")
        seg_cap(fill, right=True, h=sh, w=L["cap_w"]).save(d / f"{name}_e.png")
    # selection: accent edge on the left, soft accent fill (as the console's clickable rows). The
    # left piece is as wide as the text's inset: GRUB starts an entry's text where it ends.
    sel = Image.new("RGBA", (L["sel_w"], 8), (*rgb(C["primary_soft"]), 255))
    sel.paste((*rgb(C["primary"]), 255), (0, 0, L["sel_edge"], 8))
    sel.save(d / "select_w.png")
    Image.new("RGBA", (8, 8), (*rgb(C["primary_soft"]), 255)).save(d / "select_c.png")
    Image.new("RGBA", (8, 8), (*rgb(C["primary_soft"]), 255)).save(d / "select_e.png")
    # The terminal: what GRUB shows once an entry is picked (and its e / c screens). Its box was
    # 94% graphite on black, a dark box where the menu had been for the seconds the kernel takes
    # to load. Now the box is clear and the terminal draws terminal.png behind its text: the clean
    # first frame, so the screen after the menu is exactly the splash's opening frame (the
    # background_image line comes from /etc/grub.d/05_digitalis, install/boot.sh).
    Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(d / "term_c.png")
    x, y, w, h = term_rect()
    to_screen(frame0()).crop((x, y, x + w, y + h)).save(d / "terminal.png", optimize=True)
    # More entries than the list shows (a second system, firmware updates, memory tests): a thin
    # accent thumb at the list's right edge on a faint track, drawn by GRUB only when it scrolls.
    Image.new("RGBA", (4, 8), (*rgb(C["border"]), 255)).save(d / "scroll_frame_c.png")
    Image.new("RGBA", (4, 8), (*rgb(C["primary"]), 255)).save(d / "scroll_thumb_c.png")

    mk = shutil.which("grub-mkfont")
    names = {}
    # 1-bit glyphs: a medium weight keeps the strokes two pixels wide
    for key, pattern, size in (("item", f"{PAL['fonts']['ui']}:style=Medium", L["item_pt"]),
                               ("small", f"{DISPLAY}:style=SemiBold", L["small_pt"]),
                               ("mono", f"{PAL['fonts']['mono']}:style=Regular", L["mono_pt"])):
        out = d / f"{key}.pf2"
        if mk:
            subprocess.run([mk, "-s", str(size), "-o", str(out), font_file(pattern)], check=True, capture_output=True)
            raw = out.read_bytes()
            i = raw.find(b"NAME")
            ln = int.from_bytes(raw[i + 4:i + 8], "big")
            names[key] = raw[i + 8:i + 8 + ln].rstrip(b"\0").decode()
    t = (REPO / "boot" / "grub" / "theme.txt").read_text()
    for k, v in {"@ITEM_FONT@": names.get("item", "Unifont Regular 16"),
                 "@SMALL_FONT@": names.get("small", "Unifont Regular 16"),
                 "@MONO_FONT@": names.get("mono", "Unifont Regular 16"),
                 "@FG@": C["fg"], "@ITEM@": "#%02x%02x%02x" % mix(C["fg_dim"], C["fg"], 0.5), "@BG@": C["bg"],
                 "@BAR_X@": L["bar_x"], "@BOX_Y@": L["box_y"], "@BAR_W@": L["bar_w"], "@BOX_H@": G_BAR_BOX,
                 "@MENU_X@": L["menu_x"], "@MENU_Y@": L["menu_y"], "@MENU_W@": L["menu_w"], "@MENU_H@": L["menu_h"],
                 "@ITEM_H@": L["item_h"], "@ITEM_SPACE@": L["item_space"], "@SCROLL_W@": L["scroll_w"],
                 "@COUNT_X@": L["count_x"], "@COUNT_Y@": L["count_y"], "@COUNT_W@": L["count_w"],
                 "@SCREEN@": f"{SCR_W}x{SCR_H}", **dict(zip(("@TERM_X@", "@TERM_Y@", "@TERM_W@", "@TERM_H@"), term_rect(), strict=True))}.items():
        t = t.replace(k, str(v))
    assert "@" not in t, [l for l in t.splitlines() if "@" in l]
    (d / "theme.txt").write_text(t)
    print(f"grub assets ({SCR_W}x{SCR_H}) ->", d, names)


# ───────────────────────────────────────────────────────────────── gdm (login screen)
# where install/boot.sh puts the greeter extension, whose folder holds every picture the login
# screen uses (DIGITALIS_GDM_DIR: another place, for a test render)
GDM_DIR = os.environ.get("DIGITALIS_GDM_DIR", "/usr/share/gnome-shell/extensions/digitalis-rain@digitalis")
GDM_PROMPT_W, GDM_PAD_X, GDM_HEAD = 360, 28, TITLE_L    # logical px (St scales them)
GDM_BORDER, GDM_RADIUS = 2, 3                           # the desktop's windows, logical px
GDM_SCALE = 1.25      # what the greeter picks for this panel (mutter's default for 2560x1600 at 18"): for the preview
GDM_PROMPT_H = 306    # the prompt's height with the password field showing, logical px (an estimate: Shell lays it out)
ACCENT = {"orange": "orange", "green": "green", "purple": "purple", "blue": "blue", "pink": "pink"}


def gdm_rect() -> tuple[int, int, int, int]:
    """Where the sign-in panel stands on the canvas (centred) at the greeter's scale here, design
    px: x, y, w, h. For the preview."""
    w = round((GDM_PROMPT_W + 2 * GDM_PAD_X + 2 * GDM_BORDER) * GDM_SCALE)
    h = round(GDM_PROMPT_H * GDM_SCALE)
    return (CANVAS_W - w) // 2, (CANVAS_H - h) // 2, w, h


def gdm_background() -> Image.Image:
    """The login screen's still: frame 0 at the screen's size, nothing baked in. It shows only
    where the extension doesn't run (its rain covers it), and then the sign-in panel is the stock
    one, which a baked blur would only smudge."""
    return to_screen(frame0())


def gdm_logo(height: int = 40, px: int = 26, py: int = 18) -> Image.Image:
    """The wordmark at the foot of the login screen, on a small panel of the same glass (the
    defaults are logical px, which the greeter scales; the lock screen asks for physical ones)."""
    mark = wordmark(height, label=False)
    mark = mark.crop(mark.getbbox())              # the ink alone: px and py are the margins round it, both sides alike
    img = card(mark.width + 2 * px, mark.height + 2 * py, GLASS, with_shadow=False, active=False)
    img.alpha_composite(mark, (px, py))
    return img


def gdm() -> None:
    """The greeter extension (gdm/rain: the rain, the panel's shadow, the stylesheet and every
    picture the login screen shows) and the greeter's dconf (95-digitalis, 96-digitalis-rain).
    The stylesheet comes with the extension, so GNOME Shell loads it only on the Shell versions
    metadata.json lists and drops it with the extension: a Shell update that moves the prompt's
    classes about gives the stock login screen, not a broken one."""
    d = OUT / "gdm"
    if d.exists():
        shutil.rmtree(d)
    ext = d / "rain"
    ext.mkdir(parents=True)
    gdm_background().save(ext / "background.png", optimize=True)     # PNG: see grub()
    title_row(scale=2).save(ext / "header.png")
    gdm_logo().save(ext / "logo.png")
    hexa = lambda k, a: "rgba({}, {}, {}, {:g})".format(*rgb(C[k]), a)
    css = (REPO / "boot" / "gdm" / "gdm.css").read_text()
    subs = {f"@{k.upper()}@": v for k, v in C.items() if isinstance(v, str) and v.startswith("#")}
    subs.update({"@DIR@": GDM_DIR, "@NAME@": NAME, "@MODE@": MODE, "@UI@": PAL["fonts"]["ui"], "@DISPLAY@": DISPLAY,
                 "@GLASS@": hexa("bg", GLASS), "@SOLID@": hexa("bg", SOLID),
                 "@P_BORDER@": str(GDM_BORDER), "@P_RADIUS@": str(GDM_RADIUS),
                 "@WIN_BORDER@": "#%02x%02x%02x" % mix(C["primary_fill"], C["primary"], 0.5),
                 "@PROMPT_W@": str(GDM_PROMPT_W), "@PAD_X@": str(GDM_PAD_X), "@HEAD@": str(GDM_HEAD),
                 "@HEAD_W@": str(GDM_PROMPT_W + 2 * GDM_PAD_X + 2 * GDM_BORDER)})
    for k in sorted(subs, key=len, reverse=True):
        css = css.replace(k, subs[k])
    left = lambda text: [l for l in text.splitlines() if re.search(r"@[A-Z][A-Z0-9_]*@", l)]   # a token not filled in
    assert not left(css), left(css)
    (ext / "stylesheet.css").write_text(css)
    conf = (REPO / "boot" / "gdm" / "greeter.dconf").read_text()
    for k, v in {"@DIR@": GDM_DIR, "@ACCENT@": ACCENT.get(MODE, "orange"), "@UI@": PAL["fonts"]["ui"], "@N1@": C["n1"]}.items():
        conf = conf.replace(k, v)
    assert not left(conf), left(conf)
    (d / "95-digitalis").write_text(conf)
    # the animated backdrop: the extension lays the splash's sprites over the still and steps
    # them. It gets what plymouth gets.
    for f in ("metadata.json", "extension.js", "sim.js", "shadow.js"):
        shutil.copy(REPO / "boot" / "gdm" / "rain" / f, ext / f)
    for i, im in enumerate(strips()):
        im.save(ext / f"rain{i:02d}.png", optimize=True)
    backdrop().save(ext / "bg.png", optimize=True)
    (ext / "rain.json").write_text(json.dumps(rain_data()))
    (d / "96-digitalis-rain").write_text("# DIGITALIS · the login screen's animated rain (install/boot.sh; --undo login removes it)\n"
                                         "[org/gnome/shell]\nenabled-extensions=['digitalis-rain@digitalis']\n")
    print("login screen assets ->", d)


def rain_data() -> dict:
    """Frame 0 and the rain's constants for the greeter extension (boot/gdm/rain/sim.js), and the
    sign-in panel's shadow (shadow.js)."""
    sim = frame0_state()
    return {"rain": RAIN, "lens": list(LENS), "nvar": NVAR, "ncol": sim.ncol, "colw": COLW, "cell": CELL, "dim": DIM,
            "bg": "#%02x%02x%02x" % tuple(rain_colors()["bg_bot"]),
            "streams": [{k: s[k] for k in ("c", "li", "v", "spd", "pos", "nxt", "op")} for s in sim.st],
            "panel": {**SH_LOGICAL, "radius": GDM_RADIUS}}       # the sign-in panel's shadow (shadow.js)


def simcheck() -> None:
    """The greeter extension's simulation (sim.js, under gjs) against the Python twin: both run 600
    ticks from frame 0 on the same random numbers and must end in the same state."""
    gjs = shutil.which("gjs")
    if not gjs:
        print("simcheck: no gjs here, skipped")
        return
    class Lehmer:
        def __init__(self): self.x = 20261210
        def random(self):
            self.x = self.x * 48271 % 2147483647
            return self.x / 2147483647
    sim = copy.deepcopy(frame0_state())
    sim.r = Lehmer()
    for _ in range(600):
        sim.tick()
    want = [[s["c"], s["v"], s["nxt"], round(s["pos"], 6), round(s["op"], 6), round(s["glow"], 6)] for s in sim.st]
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        shutil.copy(REPO / "boot" / "gdm" / "rain" / "sim.js", t / "sim.js")
        (t / "rain.json").write_text(json.dumps(rain_data()))
        (t / "run.js").write_text("""
import GLib from 'gi://GLib';
import {Sim} from './sim.js';
const dir = GLib.path_get_dirname(import.meta.url.slice(7));
const data = JSON.parse(new TextDecoder().decode(GLib.file_get_contents(dir + '/rain.json')[1]));
let x = 20261210;
const sim = new Sim(data, %r, data.ncol, () => { x = x * 48271 %% 2147483647; return x / 2147483647; });
let moved = 0;
for (let i = 0; i < 600; i++) moved += sim.step().length;
const r6 = v => Math.round(v * 1e6) / 1e6;
print(JSON.stringify({moved, st: sim.st.map(s => [s.c, s.v, s.nxt, r6(s.pos), r6(s.op), r6(s.glow)])}));
""" % (CANVAS_H / CELL))
        out = subprocess.run([gjs, "-m", str(t / "run.js")], capture_output=True, text=True, timeout=60)
    if out.returncode:
        sys.exit("simcheck: gjs failed:\n" + out.stderr)
    got = json.loads(out.stdout)
    bad = [i for i, (a, b) in enumerate(zip(want, got["st"], strict=False)) if a[:3] != b[:3] or any(abs(x - y) > 2e-6 for x, y in zip(a[3:], b[3:], strict=True))]
    print(f"simcheck: {len(want)} streams after 600 ticks, {len(bad)} differ from the Python twin; "
          f"{got['moved'] / 600:.0f} of them change per tick")
    if bad or len(want) != len(got["st"]):
        sys.exit(f"simcheck: sim.js does not follow generate.py: stream {bad[:5]}")


# ───────────────────────────────────────────────────────────────── previews
def preview() -> None:
    """Approximate pictures of each screen (PIL mock-ups of the themes; the real ones are drawn by
    GRUB, plymouth and GNOME Shell)."""
    p = OUT / "preview"
    p.mkdir(parents=True, exist_ok=True)
    W, H = CANVAS_W, CANVAS_H          # plymouth's and the login's: the canvas; GRUB's: the screen
    ui = lambda size, style="Regular": font(f"{PAL['fonts']['ui']}:style={style}", size)
    disp = lambda size, style="Medium": font(f"{DISPLAY}:style={style}", size)

    # plymouth: a few frames of the script's twin, with the card and segments as the script places them
    pl = OUT / "plymouth"
    card_, geo = boot_card()
    sh = geo["shadow"]
    on, off = (Image.open(pl / f"seg_{k}.png") for k in ("on", "off"))
    imgs = strips()
    bg = backdrop()
    sim = copy.deepcopy(frame0_state())          # frame 0 is the GRUB / login picture
    cx, cy = (W - geo["w"]) // 2, int((H - geo["h"]) / 2)
    segw = SEG_PITCH
    for old in p.glob("plymouth-*.png"):
        old.unlink()
    # boot: progress as given, the log's lines; shutting down: the charge after that many frames of it
    shots = {0: (0.0, "boot", 0), 40: (0.2, "boot", 9), 75: (0.45, "boot", 30), 110: (25, "shutdown", 0),
             140: (55, "shutdown", 0)}
    units = ["systemd-journald.service", "systemd-udevd.service", "dev-hugepages.mount", "systemd-fsck-root.service",
             "boot-efi.mount", "systemd-tmpfiles-setup.service", "systemd-resolved.service", "systemd-timesyncd.service",
             "dbus.service", "NetworkManager.service", "systemd-logind.service", "accounts-daemon.service",
             "bluetooth.service", "polkit.service", "power-profiles-daemon.service", "upower.service",
             "wpa_supplicant.service", "systemd-backlight@backlight:intel_backlight.service", "thermald.service",
             "udisks2.service", "ModemManager.service", "avahi-daemon.service", "cups.service", "snapd.service",
             "colord.service", "switcheroo-control.service", "systemd-user-sessions.service", "plymouth-read-write.service",
             "rtkit-daemon.service", "gdm.service"]
    logp = log_panel()
    lf = ImageFont.truetype(LOG_FONT_FILE, round(LOG_PT * 4 / 3)) if Path(LOG_FONT_FILE).exists() else font("monospace", 16)
    k = math.exp(-1 / (DRAIN_TAU * RAIN["FPS"]))
    for n in range(max(shots) + 1):
        if n in shots:
            v, mode, nlog = shots[n]
            down = mode == "shutdown"
            fr = sim.render(imgs, bg)
            fr.alpha_composite(card_, (cx - sh, cy - sh))
            fr.alpha_composite(Image.open(pl / f"tab_{mode}.png"), (cx + P_BORDER, cy + P_BORDER))
            fill = k ** v if down else v
            for i in range(NSEG):
                im = on if i < fill * NSEG else off
                fr.alpha_composite(im, (int(cx + CARD_PAD + i * segw), cy + geo["seg_y"]))
            if nlog:
                ly = cy + geo["h"] + LOG_GAP
                fr.alpha_composite(logp, (cx - sh, ly - sh))
                lines = units[:nlog][-LOGN:]
                lines = [""] * (LOGN - len(lines)) + lines
                lay = Image.new("RGBA", fr.size, (0, 0, 0, 0))
                dl = ImageDraw.Draw(lay)
                for i, u in enumerate(lines):
                    if not u:
                        continue
                    a = round(255 * (1 - (LOGN - 1 - i) * LOG_FADE))
                    y = ly + TITLE_H + LOG_PAD_Y + i * LOG_LH
                    dl.text((cx + LOG_PAD_X, y), "OK", font=lf, fill=(*rgb(C["primary"]), a))
                    t = Image.new("RGBA", (CARD_W - 2 * LOG_PAD_X - LOG_TEXT_X, LOG_LH + 8), (0, 0, 0, 0))
                    ImageDraw.Draw(t).text((0, 0), u, font=lf, fill=(*rgb(C["fg_dim"]), a))   # cut at the edge, as the script crops it
                    lay.alpha_composite(t, (cx + LOG_PAD_X + LOG_TEXT_X, y))
                fr.alpha_composite(lay)
            fr.convert("RGB").save(p / f"plymouth-{n:03d}.png")
        sim.tick()

    # grub: the background as built, then what GRUB draws, composited as GRUB does it
    # (gui_progress_bar.c draw_pixmap_bar, widget-box.c): the bar's box (clear top and bottom
    # pieces, end caps at their own width, the centre stretched), the highlight box over it from
    # the left edge at the countdown's share of the width (highlight_overlay), then, painted after
    # it because theme.txt lists it first, the mask. grub-order.png is the same with the mask
    # under the bar: what shows if GRUB painted in file order instead.
    gd_ = OUT / "grub"
    g, L = grub_geo(), grub_layout()
    at = lambda v: round(v * U)
    mask = Image.open(gd_ / "bar_mask.png")

    def grub_box(name: str, width: int) -> Image.Image:
        pc = {k: Image.open(gd_ / f"{name}_{k}.png").convert("RGBA") for k in "nswec"}
        out = Image.new("RGBA", (width, G_BAR_BOX), (0, 0, 0, 0))
        cw, ch = width - pc["w"].width - pc["e"].width, G_BAR_BOX - pc["n"].height - pc["s"].height
        out.alpha_composite(pc["w"].resize((pc["w"].width, ch)), (0, pc["n"].height))
        out.alpha_composite(pc["e"].resize((pc["e"].width, ch)), (pc["w"].width + cw, pc["n"].height))
        if cw > 0:
            out.alpha_composite(pc["c"].resize((cw, ch)), (pc["w"].width, pc["n"].height))
        return out

    def grub_bar(frac: float, mask_on_top: bool) -> Image.Image:
        out = Image.new("RGBA", mask.size, (0, 0, 0, 0))
        layers = [grub_box("bar", mask.width)]
        lit = int(mask.width * frac)
        if lit >= 8:
            layers.append(grub_box("hl", lit))
        layers = layers + [mask] if mask_on_top else [mask] + layers
        for im in layers:
            out.alpha_composite(im)
        return out

    for name, top in (("grub", True), ("grub-order", False)):
        fr = Image.open(gd_ / "background.png").convert("RGBA")
        fr.alpha_composite(grub_bar(0.6, top), (L["bar_x"], L["box_y"]))
        if name == "grub":
            base = fr
        else:
            fr.convert("RGB").crop((at(g["x"] - 40), at(g["y"] - 40), at(g["x"] + G_W + 40), at(g["y"] + G_ITEMS_Y + 20))).save(p / "grub-order.png")
    fr = base
    dr = ImageDraw.Draw(fr)
    dr.fontmode = "1"
    mx, my, mw, ih = L["menu_x"], L["menu_y"], L["menu_w"], L["item_h"]
    item = "#%02x%02x%02x" % mix(C["fg_dim"], C["fg"], 0.5)
    for i, it in enumerate(["Ubuntu", "Advanced options for Ubuntu", "Memory test", "UEFI Firmware Settings"]):
        iy = my + i * (ih + L["item_space"])
        if i == 0:
            dr.rectangle((mx, iy, mx + mw - 1, iy + ih - 1), fill=(*rgb(C["primary_soft"]), 255))
            dr.rectangle((mx, iy, mx + L["sel_edge"] - 1, iy + ih - 1), fill=(*rgb(C["primary"]), 255))
        dr.text((mx + L["sel_w"], iy + at(10)), it, font=ui(L["item_pt"], "Medium"), fill=(*rgb(C["fg"] if i == 0 else item), 255))
    cd, sm = "STARTING IN 3 S", disp(L["small_pt"], "SemiBold")
    dr.text((L["count_x"] + L["count_w"] - dr.textlength(cd, font=sm), L["count_y"]), cd, font=sm, fill=(*rgb(C["fg"]), 255))
    fr.convert("RGB").save(p / "grub.png")

    # login screen at the greeter's scale: the stylesheet's panel (fill, border, shadow) over the
    # rain's first frame
    s = GDM_SCALE
    px_ = lambda v: round(v * s)
    gdir = OUT / "gdm" / "rain"
    fr = frame0().convert("RGBA")
    fr.alpha_composite(Image.new("RGBA", (W, px_(32)), (*rgb(C["bg"]), round(SOLID * 255))))
    dr = ImageDraw.Draw(fr)
    clock = "Wed 9 Dec  08:35"
    f = disp(px_(15), "SemiBold")
    dr.text(((W - dr.textlength(clock, font=f)) / 2, px_(7)), clock, font=f, fill=(*rgb(C["fg_dim"]), 255))
    x, y, pw_, ph_ = gdm_rect()
    fr.alpha_composite(card(pw_, ph_, SOLID), (x - SH_M, y - SH_M))
    head = Image.open(gdir / "header.png")
    fr.alpha_composite(head.resize((pw_, px_(GDM_HEAD)), Image.LANCZOS), (x, y))
    av = px_(96)
    ax, ay = x + (pw_ - av) // 2, y + px_(GDM_HEAD + 24)
    fr.alpha_composite(panel(av, av, (*rgb(C["surface"]), 255), (*rgb(C["border_strong"]), 255), 4), (ax, ay))
    dr.ellipse((ax + av * 0.36, ay + av * 0.22, ax + av * 0.64, ay + av * 0.50), fill=(*rgb(C["fg_dim"]), 255))
    dr.pieslice((ax + av * 0.24, ay + av * 0.56, ax + av * 0.76, ay + av * 1.02), 180, 360, fill=(*rgb(C["fg_dim"]), 255))
    user = os.environ.get("USER", "user")
    f = disp(px_(21), "Medium")
    dr.text(((W - dr.textlength(user, font=f)) / 2, ay + av + px_(16)), user, font=f, fill=(*rgb(C["fg"]), 255))
    ey = ay + av + px_(62)
    ex, ew, eh = x + px_(GDM_PAD_X + GDM_BORDER), px_(GDM_PROMPT_W), px_(42)
    fr.alpha_composite(panel(ew, eh, (*rgb(C["bg"]), 255), (*rgb(C["primary"]), 255), 4), (ex, ey))
    dr.text((ex + px_(14), ey + px_(11)), "Password", font=ui(px_(14)), fill=(*rgb(C["muted"]), 255))
    for i in range(2):          # session and accessibility buttons
        bx, by = W - px_(32 + 44) - i * px_(52), H - px_(32 + 44)
        fr.alpha_composite(panel(px_(44), px_(44), (*rgb(C["overlay"]), 255), (*rgb(C["border"]), 255), 4), (bx, by))
        c, r = (bx + px_(22), by + px_(22)), px_(7)
        dr.ellipse((c[0] - r, c[1] - r, c[0] + r, c[1] + r), outline=(*rgb(C["fg_dim"]), 255), width=px_(2))
    logo = Image.open(gdir / "logo.png")
    logo = logo.resize((px_(logo.width), px_(logo.height)), Image.LANCZOS)
    fr.alpha_composite(logo, ((W - logo.width) // 2, int((H - logo.height) * 0.96)))
    fr.convert("RGB").save(p / "login.png")
    print("previews ->", p)


# ───────────────────────────────────────────────────────────────── verify
def verify() -> None:
    """Draw the splash's first frame from the files plymouth gets (the stream state in the built
    script, bg.png, the strips), bring it to the screen's size, and compare it with the GRUB and
    login backgrounds: outside GRUB's panel (and its shadow) and everywhere on the login's still,
    every pixel must be the same."""
    pl = OUT / "plymouth"
    script = (pl / "digitalis.script").read_text()
    num = lambda t: -float(t[3:]) if t.startswith("0 -") else float(t)
    arr = {}
    for name, idx, val in re.findall(r"\b(i_\w+)\[(\d+)\] = ([^;]+);", script):
        arr.setdefault(name, {})[int(idx)] = num(val.strip())
    n = int(re.search(r"NINIT = (\d+);", script).group(1))
    dim = float(re.search(r"^DIM = ([\d.]+);", script, re.M).group(1))
    slen = {int(i): int(v) for i, v in re.findall(r"slen\[(\d+)\] = (\d+);", script)}
    assert all(len(a) == n for a in arr.values()) and dim == DIM, "the script's first frame is incomplete"
    streams = [{"c": int(arr["i_col"][i]), "v": int(arr["i_v"][i]), "L": slen[int(arr["i_li"][i])],
                "nxt": int(arr["i_nxt"][i]), "op": arr["i_op"][i]} for i in range(n)]
    imgs = [Image.open(pl / f"rain{i:02d}.png").convert("RGBA") for i in range(len(LENS) * NVAR)]
    frame = compose(Image.open(pl / "bg.png"), imgs, streams).convert("RGB")
    first = np.asarray(to_screen(frame), dtype=np.int16)
    print(f"splash frame 0: {n} streams, {frame.width}x{frame.height}, at the screen's {first.shape[1]}x{first.shape[0]}")
    g = grub_geo()
    m = 0 if U == 1 else 4          # a resize carries the panel's edge a few pixels out
    at = lambda v, d: round(v * U) + d
    panels = {"grub": (OUT / "grub" / "background.png", (at(g["x"] - SH_M, -m), at(g["y"] - SH_M, -m),
                                                         at(g["x"] + G_W + SH_M, m), at(g["y"] + G_H + SH_M, m))),
              "login": (OUT / "gdm" / "rain" / "background.png", (0, 0, 0, 0))}
    ok = True
    for name, (path, (x0, y0, x1, y1)) in panels.items():
        other = np.asarray(Image.open(path).convert("RGB"), dtype=np.int16)
        if other.shape != first.shape:
            print(f"  {name}: size {other.shape[1]}x{other.shape[0]} differs"); ok = False; continue
        diff = np.abs(first - other)
        inside = diff[y0:y1, x0:x1].copy()
        diff[y0:y1, x0:x1] = 0
        share = (y1 - y0) * (x1 - x0) / (first.shape[0] * first.shape[1]) * 100
        under = f"; under the panel max {inside.max()}, mean {inside.mean():.2f}" if inside.size else ""
        print(f"  {name}: outside its panel ({100 - share:.1f}% of the screen) max difference {diff.max()}, mean {diff.mean():.5f}, "
              f"{int((diff.max(axis=2) > 0).sum())} pixels differ{under}")
        ok &= diff.max() == 0
    if not ok:
        sys.exit("verify: the frames do not match")


if __name__ == "__main__":
    STRICT_FONTS = True
    STEPS = ("plymouth", "grub", "gdm", "preview", "verify", "simcheck")
    args = sys.argv[1:]
    for opt in ("--mode", "--size"):
        if opt in args:
            del args[args.index(opt):args.index(opt) + 2]
    if unknown := [a for a in args if a not in STEPS]:
        print(f"generate.py: no step {', '.join(unknown)}; the steps: {' '.join(STEPS)}", file=sys.stderr)
        sys.exit(2)
    which = args or list(STEPS)
    for step in STEPS:
        if step in which:
            globals()[step]()
