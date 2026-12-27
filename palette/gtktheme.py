#!/usr/bin/env python3
"""Write GTK themes in the mode's colours, made from Ubuntu's Yaru-dark.

Yaru's sheets are compiled from SASS, so their colours are literals that a user sheet can't
redefine. A Digitalis-<mode> theme is a copy with each literal moved onto the mode, at Yaru's own
lightness for accent and status colours, so text keeps its contrast. Sizes and other colours stay
Yaru's, and the pictures come from Yaru's gresource. Without Yaru-dark, nothing is written.

  Themes also name the mode's palette (@digitalis_<slot>). A sheet for one app, such as
  templates/rhythmbox.css, uses these names, so it changes with the theme in the same repaint.
  GTK 3 themes set GTK's named colours too. In a user sheet, which an app reads once at its start,
  they would keep the mode of that moment.
  libadwaita apps load no theme. They follow GNOME's accent-color: see adw_slot and adw_table_css.
  Digitalis-panels is for the desktop's own widgets and the bar: see PANELS.

Themes are a cache in ~/.local/share/themes, about 0.5 MB and 10 ms each. See prune.

Design: docs/decisions/0034-libadwaita-accent.md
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
VERSION = 5            # raise it for gtk3-menus.css too: see write_panels
STALE_DAYS = 14         # an unused theme is removed after this long
OURS = "Comment=Yaru-dark in the Digitalis "        # in the index.theme of each generated theme

# Yaru-dark's grey lightness (OKLCH L) -> Digitalis's: borders, view, window ground, raised
# controls, secondary text, text. Both rise together, so every contrast keeps its direction.
GREY_L = [(0.0, 0.0), (0.21, 0.155), (0.30, 0.205), (0.40, 0.29), (0.66, 0.61), (0.97, 0.945), (1.0, 1.0)]

# A colour, not an ID selector that begins like one, such as colorswatch#add-color-button.
HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![\w-])")
SLOT = re.compile(r"#[0-9a-fA-F]{6}")                  # a palette slot that is a colour
RGB = re.compile(r"rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*(?:,\s*([\d.]+)\s*)?\)")


def yaru_css(v: int) -> str | None:
    """Return Yaru-dark's GTK v sheet, or None if it can't be read.

    None means no Yaru, or no gresource program (libglib2.0-bin). The sheet is extracted once for
    each version of Yaru and cached.
    """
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
    try:
        r = subprocess.run(["gresource", "extract", str(res), f"/com/ubuntu/themes/Yaru-dark/{v}.0/gtk.css"],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0 or "{" not in r.stdout:
        return None
    CACHE.mkdir(parents=True, exist_ok=True)
    for old in CACHE.glob(f"yaru-dark-{v}-*.css"):
        old.unlink(missing_ok=True)
    # Write a whole file or none, because the bar and the session can read it at the same time.
    tmp = cached.with_name(f".{cached.name}.{os.getpid()}")
    tmp.write_text(r.stdout)
    tmp.replace(cached)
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

    @staticmethod
    def kind(L: float, C: float, H: float) -> str | None:
        """Return what a Yaru colour stands for, which decides how it moves. None: it stays."""
        if C < 0.035:
            return "grey" if L > 0.0005 else None               # black stays black
        if 25 <= H < 62 or 115 <= H < 170:                      # Yaru's orange accent, its green success
            return "accent"
        if (H < 25 or H >= 345) and C >= 0.06:                   # red: errors, destructive buttons
            return "error"
        if 62 <= H < 110 and C >= 0.06:                          # amber and yellow: warnings
            return "warn"
        return None                                             # blue, violet and others: swatches in apps

    def _map(self, h: str) -> str:
        L, C, H = self.pb.hex_to_oklch(h)
        kind = self.kind(L, C, H)
        if kind == "grey":
            for (x0, y0), (x1, y1) in zip(GREY_L, GREY_L[1:]):
                if L <= x1:
                    L2 = y0 + (y1 - y0) * (L - x0) / (x1 - x0)
                    break
            else:
                L2 = L
            return self.pb.oklch_to_hex(L2, self.neu_c, self.neu_h)
        if kind == "accent":
            # Yaru's orange has C 0.194 at L 0.64. Scale it to the mode's chroma.
            return self.pb.oklch_to_hex(L, C * self.acc_c / 0.194, self.acc_h)
        if kind == "error":
            return self.pb.oklch_to_hex(L, C, self.err_h)
        if kind == "warn":
            return self.pb.oklch_to_hex(L, C, self.warn_h)
        return h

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
        # Relative URLs point into Yaru's resource, which is linked into the theme. Name it in full.
        return text.replace('url("assets/', f'url("resource:///com/ubuntu/themes/Yaru-dark/{v}.0/assets/')


def slots(m: dict) -> str:
    """Return the mode's palette as GTK named colours, @digitalis_<slot>, for an app's own sheet."""
    return "".join(f"@define-color digitalis_{k} {v};\n" for k, v in sorted(m.items())
                   if isinstance(v, str) and SLOT.fullmatch(v))


# GTK's named colours and their palette slots, for GTK 3. Those of GTK 4 are in
# templates/gtk4-vars.css. accent_bg_color is left to the theme, because the GTK 4 table reads it.
NAMED = {"accent_color": "primary_text", "accent_fg_color": "on_primary",
         "window_bg_color": "bg", "window_fg_color": "fg", "view_bg_color": "bg_alt", "view_fg_color": "fg",
         "headerbar_bg_color": "surface", "headerbar_fg_color": "fg", "headerbar_backdrop_color": "bg_alt",
         "sidebar_bg_color": "bg_alt", "sidebar_fg_color": "fg", "card_bg_color": "surface", "card_fg_color": "fg",
         "popover_bg_color": "overlay", "popover_fg_color": "fg", "dialog_bg_color": "surface", "dialog_fg_color": "fg",
         "theme_bg_color": "bg", "theme_fg_color": "fg", "theme_base_color": "bg_alt", "theme_text_color": "fg",
         "theme_selected_bg_color": "primary_fill", "theme_selected_fg_color": "on_primary",
         "insensitive_bg_color": "bg_alt", "placeholder_text_color": "fg_dim", "borders": "border", "destructive_color": "error",
         "success_color": "primary_text", "warning_color": "warn", "error_color": "error"}


def named(m: dict) -> str:
    return "".join(f"@define-color {k} {m[v]};\n" for k, v in NAMED.items())


# GTK 3 programs get the shapes of the desktop's own controls (gtk3-apps.css, gtk3-menus.css). They
# are in the theme and not in the user sheet. So a program's own sheet comes after them, a running
# program follows a mode switch, and another GTK theme isn't affected.
HERE = Path(__file__).resolve().parent


def raised(css: str) -> str:
    """Return the rules with every selector ranked above all of Yaru's.

    Yaru's go up to seven classes and states. One ID that nothing has ranks higher. A tooltip is a
    window with no node above it, so there the ID is on its own name.
    """
    def ranked(sel: str) -> str:
        return re.sub(r"^tooltip\b", "tooltip:not(#dgt)", sel) if sel.startswith("tooltip") else "*:not(#dgt) " + sel

    out = []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)):
        out.append(", ".join(ranked(s.strip()) for s in sel.split(",")) + " {" + " ".join(body.split()) + "}\n")
    return "".join(out)


def gtk3_rules(menus_only: bool = False) -> str:
    """Return the rules that end a mode's GTK 3 theme.

    With menus_only, those for the bar: GTK draws only its tray menus from the theme.
    """
    names = ("gtk3-menus.css",) if menus_only else ("gtk3-apps.css", "gtk3-menus.css")
    return "".join(raised((HERE / n).read_text()) for n in names)


# ─── libadwaita: GNOME's accent-color names turned into Digitalis colours (templates/gtk4-vars.css)
# What libadwaita (seen on 1.9) writes into @accent_bg_color for each name, in its plain Adwaita
# sheet. With a Yaru theme, Ubuntu's build uses others. adw_table_css tells the names apart by their
# red, which differs by 5 or more.
ADW_ACCENTS = {"blue": "#3584e4", "teal": "#2190a4", "green": "#3a944a", "yellow": "#c88800",
               "orange": "#ed5b00", "red": "#e62d42", "pink": "#d56199", "purple": "#9141ac",
               "slate": "#6f8396", "brown": "#b39169"}
# The palette slots that the table turns into @digitalis_<slot> for GTK 4.
ADW_KEYS = ("primary", "primary_fill", "primary_hover", "primary_text", "primary_soft", "on_primary",
            "primary_border", "selection", "bg", "bg_alt", "surface", "overlay", "fg", "fg_dim", "muted",
            "border", "border_strong", "border_focus", "error", "error_soft", "warn")
# Where each name is on the circle of hues, unless a built-in mode has it: see adw_hues.
ADW_GAPS = {"pink": 359, "red": 26, "orange": 54, "yellow": 92, "green": 131, "teal": 177,
            "blue": 224, "slate": 257, "purple": 290, "brown": 324}
_adw_gaps: dict[str, dict] = {}


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def adw_builtin(pb) -> tuple[str, ...]:
    """Return the built-in modes whose ID is one of the names. Each of them is that name.

    A built-in mode with another ID gets the nearest name, like a saved one.
    """
    return tuple(n for n in pb.SPEC["mode"] if n in ADW_ACCENTS)


def adw_hues(pb) -> dict[str, int]:
    """Return the OKLCH hue that each name stands for: its built-in mode's, or the one in ADW_GAPS."""
    return ADW_GAPS | {n: round(pb.hex_to_oklch(pb.SPEC["mode"][n]["anchor"])[2]) for n in adw_builtin(pb)}


def _off(a: float, b: float) -> float:
    return min((a - b) % 360, (b - a) % 360)


def adw_slot(mode: str, m: dict, pb) -> str:
    """Return the accent-color name that selects `mode` in libadwaita apps.

    A built-in mode has its own name. Any other hue gets the nearest of all ten, at most about 23
    degrees off. A running app keeps the table it started with, so the distance to that table is
    what counts.
    """
    if mode in adw_builtin(pb) and not m.get("drift"):
        return mode
    hue, hues = pb.hex_to_oklch(m["primary_fill"])[2], adw_hues(pb)
    return min(hues, key=lambda n: _off(hue, hues[n]))


def adw_slots(modes: dict, mode: str, pb) -> dict[str, dict]:
    """Return the palette for each accent-color name, with the present mode under its own name.

    So an app that starts now has the present colours, also if a built-in mode has that name. The
    cost: if you then switch to that built-in mode, the running app stays as it is. IRIDIUM leaves
    the built-in modes their names, because its hue has moved on by then.

    A name between the built-in modes has the nearest mode of your own, if there is one for it.
    Otherwise custom_mode makes its colours.
    """
    fixed, hues = adw_builtin(pb), adw_hues(pb)
    slots = {n: modes[n] for n in fixed if n in modes}
    near: dict[str, float] = {}
    for k, m in modes.items():
        if k in fixed or k == "custom" or m.get("drift"):
            continue
        n = adw_slot(k, m, pb)
        off = _off(pb.hex_to_oklch(m["primary_fill"])[2], hues[n])
        if n not in fixed and off < near.get(n, 360):
            near[n], slots[n] = off, m
    for n, h in ADW_GAPS.items():
        if n not in slots:
            if n not in _adw_gaps:
                _adw_gaps[n] = pb.custom_mode(f"adw-{n}", h)
            slots[n] = _adw_gaps[n]
    own = adw_slot(mode, modes[mode], pb)
    if own not in fixed or not modes[mode].get("drift"):
        slots[own] = modes[mode]
    return slots


def adw_table_css(current: dict, slots: dict[str, dict], keys=ADW_KEYS) -> str:
    """Return @define-color digitalis_<slot> for GTK 4, computed from the live @accent_bg_color.

    libadwaita changes @accent_bg_color with accent-color, and GTK then computes these again, so a
    running app follows a mode switch without reading a file. For another accent, the colours are
    `current`'s. Each channel is current + sum(match_k * (slot_k - current)), where match_k is 1
    only if the accent's red is that of name k.
    """
    # WORKAROUND(gtk 4.22, docs/decisions/0034-libadwaita-accent.md): in calc(), a colour
    # channel (r, g, b) on the right of a product reads as 0. `*` and `/` chain from right to left,
    # and sign(), round(), mod() and pow() end the app. So use only + - * min() max(), with the
    # channel on the left.
    lines = []
    for k in keys:
        cur = _rgb(current[k])
        tg = {n: _rgb(m[k]) for n, m in slots.items() if n in ADW_ACCENTS}
        if all(t == cur for t in tg.values()):
            lines.append(f"@define-color digitalis_{k} {current[k]};")
            continue
        chans = []
        for i in range(3):
            terms = [str(cur[i])]
            for n, t in tg.items():
                d = t[i] - cur[i]
                if d:
                    red = _rgb(ADW_ACCENTS[n])[0]
                    terms.append(f"{'+' if d > 0 else '-'} (max(0, 1 - max(r - {red}, {red} - r)) * {abs(d)})")
            chans.append(terms[0] if len(terms) == 1 else "calc(" + " ".join(terms) + ")")
        lines.append(f"@define-color digitalis_{k} rgb(from @accent_bg_color {' '.join(chans)});")
    return "\n".join(lines) + "\n"


def write(mode: str, m: dict, pb, icons: str = "Papirus-Dark", accent: str = "") -> str | None:
    """Write Digitalis-<mode> and return its name, or None without Yaru-dark.

    Args:
        icons: The icon theme that the index names (palette/icons.py).
        accent: The libadwaita name that selects the mode (adw_slot). The GTK 4 theme sets it as
            @accent_bg_color, so plain GTK 4 apps use the same table as libadwaita's.
    """
    name = PREFIX + mode
    mp = Mapper(m, pb)
    out = []
    for v in (3, 4):
        src = yaru_css(v)
        if src is None:
            return None
        css = (f"/* DIGITALIS generated (palette/gtktheme.py v{VERSION}), mode {mode}: Yaru-dark recoloured.\n"
               f"   Regenerated on every render; edit palette/gtktheme.py, not this file. */\n") + mp.css(src, v)
        css += f"\n/* the mode's own colours, by name, for the sheets written for one app */\n{slots(m)}"
        if v == 3:
            css += f"\n/* GTK's named colours, the mode's */\n{named(m)}\n/* the desktop's shapes (palette/gtk3-apps.css) */\n{gtk3_rules()}"
        elif accent in ADW_ACCENTS:
            css += ("\n/* what the GTK 4 user sheet's table reads (templates/gtk4-vars.css): its colours, and so"
                    f" its @digitalis_* names, are then this mode's */\n@define-color accent_bg_color {ADW_ACCENTS[accent]};\n")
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
            tmp = f.with_name(f".{fn}.{os.getpid()}.dgtmp")     # a name of its own for each process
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
        os.utime(idx)                                   # the mtime says when a mode last used it
    prune(keep=None, spare=mode)
    return name


# ─── Digitalis-panels: the GTK theme our own widgets and the bar keep
# A change of theme makes every GTK process parse 170 KB and restyle: about 30 ms of its main loop,
# even if it is hidden. IRIDIUM changes it every 15 degrees. So the desktop's panels and the bar
# keep this one: Yaru-dark with each colour that a mode moves written as a name, @dgt_<Yaru's hex>.
# Their own sheets, which load again anyway, define the names (panel_names). It has no gtk-2.0
# folder and no index.theme, so theme pickers don't list it and prune leaves it.
PANELS = "panels"
PANEL_NAME = "dgt_"


def _panel_hex(h: str) -> str:
    h = h.lower()
    return "#" + "".join(c * 2 for c in h[1:]) if len(h) == 4 else h


_panel_src: dict[int, tuple[str, list[str]]] = {}


def panel_source(pb, v: int = 4) -> tuple[str, list[str]] | None:
    """Return Digitalis-panels' GTK v sheet and the Yaru colours it names, sorted.

    None: no Yaru.

    A colour with an alpha becomes GTK 4's relative colour or GTK 3's alpha(). Both give the rgba
    that Digitalis-<mode> has as a literal there.
    """
    src = yaru_css(v)
    if src is None:
        return None
    key = hash((v, src))
    if v in _panel_src and _panel_src[v][0] == key:
        return _panel_src[v][1]
    named: set[str] = set()
    moves: dict[str, bool] = {}

    def name(h: str) -> str | None:
        h = _panel_hex(h)
        if h not in moves:
            moves[h] = Mapper.kind(*pb.hex_to_oklch(h)) is not None
        if not moves[h]:
            return None
        named.add(h)
        return "@" + PANEL_NAME + h[1:]

    def hx(mo):
        return name(mo.group(0)) or mo.group(0)

    def rgb(mo):
        r, g, b, a = mo.groups()
        n = name("#%02x%02x%02x" % (min(255, int(r)), min(255, int(g)), min(255, int(b))))
        if n is None or a is None:
            return n or mo.group(0)
        return f"rgb(from {n} r g b / {a})" if v == 4 else f"alpha({n}, {a})"
    text = RGB.sub(rgb, HEX.sub(hx, src))
    text = text.replace('url("assets/', f'url("resource:///com/ubuntu/themes/Yaru-dark/{v}.0/assets/')
    if v == 3:
        text += "\n" + gtk3_rules(menus_only=True)
    _panel_src[v] = (key, (text, sorted(named)))
    return _panel_src[v][1]


def write_panels(pb) -> str | None:
    """Write Digitalis-panels if it is missing, or if Yaru or VERSION changed.

    Return its name.

    None without Yaru-dark. If it is up to date, this reads only one line of each part.
    """
    for v in (4, 3):
        res = YARU / f"gtk-{v}.0" / "gtk.gresource"
        try:
            stamp = int(res.stat().st_mtime)
        except OSError:
            return None
        head = f"/* DIGITALIS generated (palette/gtktheme.py v{VERSION}, Yaru {stamp}): Digitalis-panels, every colour a name */\n"
        d = THEMES / (PREFIX + PANELS) / f"gtk-{v}.0"
        f = d / "gtk.css"
        try:
            with f.open() as fh:
                if fh.readline() == head:
                    continue
        except OSError:
            pass
        got = panel_source(pb, v)
        if got is None:
            return None
        d.mkdir(parents=True, exist_ok=True)
        for fn, body in (("gtk.css", head + got[0]), ("gtk-dark.css", '@import url("gtk.css");\n')):
            tmp = d / f".{fn}.{os.getpid()}.dgtmp"
            tmp.write_text(body)
            tmp.replace(d / fn)
        link = d / "gtk.gresource"
        if not (link.is_symlink() and os.readlink(link) == str(res)):
            link.unlink(missing_ok=True)
            link.symlink_to(res)
    return PREFIX + PANELS


_panel_defs: dict[tuple, str] = {}


def panel_names(m: dict, pb, accent: str = "", v: int = 4) -> str:
    """Return the colours of `m` for the names in Digitalis-panels' GTK v part, or "" without Yaru.

    They match what Digitalis-<mode> has in these places. The GTK 4 part is for the widgets' own
    sheets ({{gtk_panels}}) and adds the accent that the GTK 4 table reads. The GTK 3 part is for
    the bar's colours ({{gtk3_panels}}) and adds the palette and GTK's named colours.
    """
    key = (v, m.get("primary"), m.get("error"), m.get("warn"), m.get("n3"), accent)
    if key not in _panel_defs:
        got = panel_source(pb, v)
        if got is None:
            return ""
        mp = Mapper(m, pb)
        if len(_panel_defs) > 32:
            _panel_defs.clear()
        _panel_defs[key] = "".join(f"@define-color {PANEL_NAME}{h[1:]} {mp.hex(h)};\n" for h in got[1])
        if v == 4 and accent in ADW_ACCENTS:
            _panel_defs[key] += f"@define-color accent_bg_color {ADW_ACCENTS[accent]};\n"
    return _panel_defs[key] + (slots(m) + named(m) if v == 3 else "")


def prune(keep: Iterable[str] | None = None, spare: str = "") -> list[str]:
    """Remove generated themes and return the slots removed.

    With `keep`, all others go. Without it, those that nothing has written for STALE_DAYS. `spare`,
    the one being written, always stays. So does any theme without the index.theme of this module.
    """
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
                shutil.rmtree(d, ignore_errors=True)    # removes the link to Yaru, not Yaru
                gone.append(slot)
        except OSError:
            pass
    return gone
