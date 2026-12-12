#!/usr/bin/env python3
"""The Digitalis GTK theme: Ubuntu's Yaru-dark with its hard-coded colours moved onto the mode.

Yaru's GTK3 and GTK4 style sheets are compiled from SASS, so their colours are literals, not named
colours a user style sheet could redefine: Ubuntu orange on checks, switches, selection and progress,
green on suggested buttons and level bars, all regardless of mode. This writes a copy of Yaru-dark
(its CSS from Yaru's own gresource, which stays linked in for the image assets) with every literal
moved onto the mode:

  orange and green  the accent hue, at Yaru's own lightness, so white-on-accent text keeps its contrast
  red, yellow       the mode's error and warn hues, also at Yaru's lightness
  greys             the mode's graphite: darker to match Digitalis's grounds, tinted with its neutral hue

Layout, sizes and every other colour stay Yaru's. One theme per mode (~/.local/share/themes/
Digitalis-<mode>), so switching modes changes the theme name and running GTK apps restyle live.
Without Yaru-dark nothing is written and the theme setting is left alone.

They are a cache (~0.5 MB each, ~10 ms to write) that GTK theme pickers list: every write marks its
theme used and removes the ones no write has used for STALE_DAYS (old custom hues, removed modes,
an IRIDIUM step that no longer exists); prune(keep) removes all but the slots named, at once.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from collections.abc import Iterable
from pathlib import Path

YARU = Path("/usr/share/themes/Yaru-dark")
THEMES = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "themes"
CACHE = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "digitalis"
PREFIX = "Digitalis-"
VERSION = 1
STALE_DAYS = 14         # a theme unused this long is removed; the next switch to its mode writes it again
OURS = "Comment=Yaru-dark in the Digitalis "        # in every index.theme written here

# Yaru-dark grey lightness (OKLCH L) -> Digitalis lightness: borders, view, window ground, raised
# controls, secondary text, text. Monotone, so every contrast Yaru designed keeps its direction.
GREY_L = [(0.0, 0.0), (0.21, 0.155), (0.30, 0.205), (0.40, 0.29), (0.66, 0.61), (0.97, 0.945), (1.0, 1.0)]

HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)")


def yaru_css(v: int) -> str | None:
    """Yaru-dark's GTK v style sheet, extracted from its gresource once per Yaru update."""
    res = YARU / f"gtk-{v}.0" / "gtk.gresource"
    try:
        stamp = int(res.stat().st_mtime)
    except OSError:
        return None
    cached = CACHE / f"yaru-dark-{v}-{stamp}.css"
    try:
        return cached.read_text()
    except OSError:
        pass
    r = subprocess.run(["gresource", "extract", str(res), f"/com/ubuntu/themes/Yaru-dark/{v}.0/gtk.css"],
                       capture_output=True, text=True, timeout=10)
    if r.returncode != 0 or "{" not in r.stdout:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob(f"yaru-dark-{v}-*.css"):
        old.unlink(missing_ok=True)
    cached.write_text(r.stdout)
    return r.stdout


class Mapper:
    def __init__(self, m: dict, pb):
        self.pb = pb
        _, self.acc_c, self.acc_h = pb.hex_to_oklch(m["primary"])
        self.err_h = pb.hex_to_oklch(m["error"])[2]
        self.warn_h = pb.hex_to_oklch(m["warn"])[2]
        _, self.neu_c, self.neu_h = pb.hex_to_oklch(m["n3"])
        self.memo: dict[str, str] = {}

    def hex(self, h: str) -> str:
        h = h.lower()
        if len(h) == 4:
            h = "#" + "".join(c * 2 for c in h[1:])
        if h not in self.memo:
            self.memo[h] = self._map(h)
        return self.memo[h]

    def _map(self, h: str) -> str:
        L, C, H = self.pb.hex_to_oklch(h)
        if C < 0.035:                                           # grey
            if L <= 0.0005:
                return h
            for (x0, y0), (x1, y1) in zip(GREY_L, GREY_L[1:]):
                if L <= x1:
                    L2 = y0 + (y1 - y0) * (L - x0) / (x1 - x0)
                    break
            else:
                L2 = L
            return self.pb.oklch_to_hex(L2, self.neu_c, self.neu_h)
        if 25 <= H < 62 or 115 <= H < 170:                      # Yaru's orange accent, its green success
            # Yaru's orange is C 0.194 at L 0.64: scale to the mode's accent chroma
            return self.pb.oklch_to_hex(L, C * self.acc_c / 0.194, self.acc_h)
        if (H < 25 or H >= 345) and C >= 0.06:                   # red: errors, destructive buttons
            return self.pb.oklch_to_hex(L, C, self.err_h)
        if 62 <= H < 110 and C >= 0.06:                          # amber/yellow: warnings
            return self.pb.oklch_to_hex(L, C, self.warn_h)
        return h                                                # blue, violet...: app swatches, kept

    def css(self, text: str, v: int) -> str:
        def hx(mo):
            return self.hex(mo.group(0))

        def rgb(mo):
            r, g, b, a = mo.groups()
            n = self.hex("#%02x%02x%02x" % (min(255, int(r)), min(255, int(g)), min(255, int(b))))
            rr, gg, bb = (int(n[i:i + 2], 16) for i in (1, 3, 5))
            return f"rgba({rr}, {gg}, {bb}, {a})" if a is not None else f"rgb({rr}, {gg}, {bb})"
        text = HEX.sub(hx, text)
        text = RGB.sub(rgb, text)
        # relative asset URLs pointed into Yaru's resource; keep them there (the gresource is linked in)
        return text.replace('url("assets/', f'url("resource:///com/ubuntu/themes/Yaru-dark/{v}.0/assets/')


def write(mode: str, m: dict, pb, icons: str = "Papirus-Dark") -> str | None:
    """Write Digitalis-<mode>; returns the theme name, or None if Yaru-dark isn't there. `icons`: the
    icon theme its index names (the mode's: palette/icons.py)."""
    name = PREFIX + mode
    mp = Mapper(m, pb)
    out = []
    for v in (3, 4):
        src = yaru_css(v)
        if src is None:
            return None
        css = (f"/* DIGITALIS generated (palette/gtktheme.py v{VERSION}), mode {mode}: Yaru-dark recoloured.\n"
               f"   Regenerated on every render; edit palette/gtktheme.py, not this file. */\n") + mp.css(src, v)
        out.append((v, css))
    for v, css in out:
        d = THEMES / name / f"gtk-{v}.0"
        d.mkdir(parents=True, exist_ok=True)
        for fn, body in (("gtk.css", css), ("gtk-dark.css", '@import url("gtk.css");\n')):
            f = d / fn
            try:
                if f.read_text() == body:
                    continue
            except OSError:
                pass
            tmp = f.with_name(f".{fn}.{os.getpid()}.dgtmp")     # this process's own: two switches can't share it
            tmp.write_text(body)
            tmp.replace(f)
        res = d / "gtk.gresource"
        target = YARU / f"gtk-{v}.0" / "gtk.gresource"
        if not (res.is_symlink() and os.readlink(res) == str(target)):
            res.unlink(missing_ok=True)
            res.symlink_to(target)
    idx = THEMES / name / "index.theme"
    body = (f"[Desktop Entry]\nType=X-GNOME-Metatheme\nName={name}\n{OURS}{mode} colours\n\n"
            f"[X-GNOME-Metatheme]\nGtkTheme={name}\nIconTheme={icons}\nCursorTheme=Digitalis-Cursor\n")
    if not idx.exists() or idx.read_text() != body:
        tmp = idx.with_name(f".index.theme.{os.getpid()}.dgtmp")
        tmp.write_text(body)
        tmp.replace(idx)
    else:
        os.utime(idx)                                   # its mtime says when a mode last used it
    prune(keep=None, spare=mode)
    return name


def prune(keep: Iterable[str] | None = None, spare: str = "") -> list[str]:
    """Remove generated themes: with `keep`, every one whose slot isn't in it (bin/digitalis knows
    which modes exist); without, those no write has used for STALE_DAYS. `spare` is never removed
    (the one being written), nor a theme of your own whose name happens to start with Digitalis-:
    only one with our index.theme goes. Returns the slots removed."""
    keep = None if keep is None else set(keep) | {spare}
    old = time.time() - STALE_DAYS * 86400
    gone = []
    for d in THEMES.glob(PREFIX + "*"):
        slot = d.name[len(PREFIX):]
        if slot == spare or d.is_symlink():
            continue
        idx = d / "index.theme"
        try:
            stale = slot not in keep if keep is not None else idx.stat().st_mtime < old
            if stale and OURS in idx.read_text():
                shutil.rmtree(d, ignore_errors=True)    # its gtk.gresource links into Yaru: the link goes, not Yaru
                gone.append(slot)
        except OSError:
            pass
    return gone
