"""What the manager's other modules share: paths, sizes, small widgets, functions on items."""
from __future__ import annotations

import json
import os
import re
import struct
import subprocess
import sys
import threading
from pathlib import Path

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

import library as L
import own
from common import labels
from common import env as _env
from common.resident import name_it

HERE = Path(__file__).resolve().parents[1]           # widgets/wall
APP_ID = "digitalis.wallpaper"
REPO = Path(os.environ.get("DIGITALIS_REPO", HERE.parents[1]))
CONF = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
# DIGITALIS_WALL_CSS: another stylesheet, to try a change before it is installed.
CSS = Path(os.environ.get("DIGITALIS_WALL_CSS") or CONF / "digitalis" / "current" / "wall-manager.css")
STATE = CONF / "digitalis" / "state.json"
PREFS = L.CONF / "manager.json"                 # what the manager remembers
RUN = _env.runtime_dir()
DG = str(REPO / "bin" / "dg")
SEP = labels.SEP
# Each tab and the kind of wallpaper on it. On screen they have labels.KINDS_PLURAL's names.
TABS = (("scenes", "scene"), ("feeds", "feed"), ("meshes", "mesh"), ("reels", "reel"))
TAB_KIND = dict(TABS)
KIND_TAB = {k: t for t, k in TABS}
TAB_WORD = {t: dict(labels.KINDS_PLURAL)[k].upper() for t, k in TABS}
TAB_ARGS = {"videos": "feeds", "models": "meshes", "playlists": "reels"}      # the command line's words
MEDIA = ("feeds", "meshes")
WIN_W, WIN_H = 1200, 734                         # config/hypr/rules.conf floats the window at this size
# Widths of three panes: the settings, the library's list and the list of playlists. In a window
# less than NARROW wide they take the second, which leaves room for the effects.
SIDE_W, LIST_W, REELS_W = (340, 296), (212, 172), (260, 160)
NARROW = 1100
# A scene's picture is 16:10. As many go in a row as fit, and their width fills the row.
SCENE_W, SCENE_MIN, SCENE_MAX = 256, 200, 320
SCENE_GAP = 12                                   # always the same between two pictures
TILE_W, TILE_H = 176, 110                        # a video's or a model's picture
# An effect's picture is rendered at this size (glyphs need the cells) and shown at its shape.
FX_RENDER = "480x270"
FX_ASPECT = 16 / 9
# An effect's tile is never narrower than FX_MIN. A pane wider than FX_COLS times FX_WIDE gets
# another column for each FX_WIDE.
FX_MIN = 104
FX_WIDE = 290
FX_COLS = 4
FX_GAP = 6                                       # px between two columns
FADE = 12                                        # px of a pane's edge that fade while it goes on past it
FX_HEAD = 290                                    # a pane narrower than this has only the search in its head
FX_PAD = 16                                      # .wm-fx-list's side padding, less what its grid overlaps
PREVIEW_MS = 120                                 # a selection held this long shows on the wallpaper
APPLY_MS = 700                                   # and one held this long is saved
FX_WAIT_MS = 200                                 # and its effects are drawn after this long
PARAM_HZ = 120                                   # previews a second while a setting is dragged
PEEK_MS = 120                                    # how long the window takes to fade for a peek, and back
STRIP_FPS = 8
FOOT_GAP = 16                                    # px between the foot's message and its keys
UNDO_MAX = 24
TRASH_MS = 8000                                  # how long a removed entry or playlist can be brought back
DURS = ((5, "5 s"), (30, "30 s"), (60, "1 min"), (120, "2 min"), (300, "5 min"))
MOVING_RIGS = ("orbit", "cinema")                # with a round of their own; others play for a minute
GLYPH = {"scene": "\U000f0b6e", "feed": "\U000f0567", "mesh": "\U000f01a7", "reel": "\U000f0cb8", "add": "\U000f0415",
         "search": "\uf002", "check": "\uf00c", "music": "\U000f075a", "fx": "",
         "more": "\U000f0142", "less": "\U000f0140"}
# The groups of effects, in the picker's order. An effect names its own (`//! group` in its header);
# GROUP_OF is for a file that doesn't.
GROUPS = ("code", "points", "lines", "solid", "print", "colour", "optics", "flow", "glitch")
GROUP_OF = {"glyph": "code", "scan": "points", "cloud": "points", "holo": "lines", "contour": "lines",
            "ink": "lines", "detect": "lines", "xray": "solid", "dither": "print", "halftone": "print",
            "grade": "colour", "thermal": "colour", "cells": "colour", "kaleido": "optics", "mosh": "glitch",
            "sort": "glitch", "slit": "glitch"}
# The settings of rigs.PARAMS that each camera reads. The others would do nothing.
RIG_PARAMS = {"still": ("azimuth", "elevation", "fov"), "orbit": ("speed", "react", "fov"),
              "drift": ("speed", "react", "fov"), "cinema": ("speed", "react", "fov", "dof", "between")}
# Where systems keep the plugin; wall_tools.va_plugin has the same list.
VA_PLUGINS = tuple(Path(d) / "gstreamer-1.0" / "libgstva.so" for d in
                   ("/usr/lib/x86_64-linux-gnu", "/usr/lib/aarch64-linux-gnu", "/usr/lib64", "/usr/lib"))
# What the buttons of an effect's choices say, where the word in its file is too short.
CHOICE_NAMES = {"fg": "Foreground", "bayer": "Ordered", "blue": "Blue noise", "colormap": "Colour scale",
                "x": "Columns", "y": "Rows", "radial": "Rings", "luma": "Brightness"}
DROP_ACTIONS = Gdk.DragAction.COPY | Gdk.DragAction.MOVE | Gdk.DragAction.LINK


def lbl(text: str = "", cls: str = "", xalign: float = 0.0, ellipsize: bool = False, wrap: bool = False) -> Gtk.Label:
    w = Gtk.Label(label=text, xalign=xalign)
    for c in cls.split():
        w.add_css_class(c)
    if ellipsize:
        w.set_ellipsize(Pango.EllipsizeMode.END)
        w.set_max_width_chars(1)                 # or a long name would widen the pane
        w.set_hexpand(True)
    if wrap:
        w.set_wrap(True)
        w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(40)
    return w


def box(vertical: bool = False, spacing: int = 0, cls: str = "") -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)
    for c in cls.split():
        b.add_css_class(c)
    return b


def btn(text: str, cls: str, action, name: str = "") -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in cls.split():
        b.add_css_class(c)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    if name:
        name_it(b, name)
    return b


def spacer() -> Gtk.Box:
    s = Gtk.Box()
    s.set_hexpand(True)
    return s


def clear(b: Gtk.Widget) -> None:
    while (c := b.get_first_child()) is not None:
        b.remove(c)


def read_json(p: Path) -> dict:
    try:
        v = json.loads(p.read_text())
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def run_dg(*args: str, timeout: float | None = 600) -> tuple[bool, str]:
    """Run a digitalis command. Blocks: only on a worker thread. Return (ok, its last line).

    Indented lines are details and don't count. timeout=None is for commands that limit themselves.
    """
    try:
        r = subprocess.run([DG, *args], capture_output=True, text=True, timeout=timeout, env=_env.child_env(),
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return False, f"It took more than {timeout / 60:g} min, so it was stopped."
    except OSError as e:
        print(f"manager: {DG}: {e}", file=sys.stderr)
        return False, f"The digitalis command didn't start: {e.strerror or e}"
    text = (r.stderr or r.stdout or "").strip().splitlines()
    text = [ln for ln in text if not ln[:1].isspace()] or text
    return r.returncode == 0, (text[-1].strip().removeprefix("digitalis: ") if text else "")


def reason(e: Exception) -> str:
    """Return why something failed, for the foot's line: an OSError without its number and path."""
    return (e.strerror if isinstance(e, OSError) else "") or str(e) or type(e).__name__


def bg(fn, done=None) -> None:
    """Run fn() on a thread, then done(result) on the main loop. An exception is the result too."""
    def work():
        try:
            res = fn()
        except Exception as e:                 # shown by done(), never raised into GTK
            res = e
        if done is not None:
            GLib.idle_add(lambda: (done(res), False)[1])
    threading.Thread(target=work, daemon=True).start()


def drop_popover(pop: Gtk.Popover) -> None:
    """Take a used popover apart: it and its rows' actions hold each other, so it would stay."""
    if pop.get_parent() is not None:
        pop.set_child(None)
        pop.unparent()


def wheel_scrolls(w: Gtk.Widget, scroller: Gtk.ScrolledWindow) -> None:
    """Let the wheel over a slider scroll the pane instead of moving the slider.

    GtkScale takes the wheel, so scrolling through the settings would change the ones it passes.
    """
    c = Gtk.EventControllerScroll.new(Gtk.EventControllerScrollFlags.VERTICAL)
    c.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

    def scroll(ctrl, _dx: float, dy: float) -> bool:
        adj = scroller.get_vadjustment()
        step = dy if ctrl.get_unit() == Gdk.ScrollUnit.SURFACE else dy * 48
        adj.set_value(max(adj.get_lower(), min(adj.get_upper() - adj.get_page_size(), adj.get_value() + step)))
        return True
    c.connect("scroll", scroll)
    w.add_controller(c)


def same(a: dict | None, b: dict | None) -> bool:
    return a is not None and b is not None and json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def ident(item: dict | None) -> str:
    """Return what an item is, without its settings.

    Two items with the same answer are one wallpaper being tuned: no undo step between them.
    """
    return json.dumps({k: v for k, v in (item or {}).items() if k not in ("params", "dur", "transition")}, sort_keys=True)


def mode_key() -> str:
    """Return the mode and its accent's hue in steps of 15 degrees, as a key for drawn pictures.

    In steps, because IRIDIUM's hue moves all the time and each step draws every effect again.
    """
    pal = read_json(CONF / "digitalis" / "current" / "palette.json")
    mode = pal.get("mode") or ""
    acc = ((pal.get("modes") or {}).get(mode) or {}).get("primary", "")
    bucket = ""
    if isinstance(acc, str) and len(acc) == 7:
        import colorsys
        try:
            r, g, b = (int(acc[i:i + 2], 16) / 255 for i in (1, 3, 5))
            bucket = str(int(colorsys.rgb_to_hsv(r, g, b)[0] * 360) // 15)
        except ValueError:
            pass
    return f"{mode}|{bucket}"


def inks() -> tuple[str, str]:
    """Return the mode's accent and ground as hex colours, for pictures drawn in them (treated)."""
    pal = read_json(CONF / "digitalis" / "current" / "palette.json")
    m = (pal.get("modes") or {}).get(pal.get("mode")) or {}

    def one(name: str, other: str) -> str:
        c = m.get(name)
        return c if isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) else other
    return one("primary", "#f17b00"), one("bg", "#171514")


def trough() -> Gdk.RGBA:
    """Return the theme's `border`, the colour of a meter's empty part (views.draw_progress)."""
    pal = read_json(CONF / "digitalis" / "current" / "palette.json")
    c = Gdk.RGBA()
    if not c.parse(str(((pal.get("modes") or {}).get(pal.get("mode")) or {}).get("border") or "")):
        c.parse("#3d3937")
    return c


def scene_still(sid: str) -> Path:
    """Return a scene's picture: from tools/scene-stills.py, or own.py for the user's own. Grey: Pictures.get tints it."""
    if (mine := labels.own_scene(sid)) is not None:
        return own.picture(mine)
    return HERE / "stills" / f"{sid}.webp"


def mesh_anims(mid: str) -> list[str]:
    """Return the names of a baked model's animations, from its .dgmesh header, or []."""
    try:
        with open(L.MESH / f"{mid}.dgmesh", "rb") as f:
            if f.read(8) != b"DGMESH1\0":
                return []
            n = struct.unpack("<I", f.read(4))[0]
            if n > 4 << 20:
                return []
            head = json.loads(f.read(n))
        return [str(a.get("name") or i + 1) for i, a in enumerate((head.get("skin") or {}).get("anims") or [])]
    except (OSError, ValueError, struct.error, AttributeError):
        return []


def media_kind(path: str) -> str:
    """Return 'clip', 'model' or '', by the file's name.

    Any video type that the system knows is a clip (.mts, .vob, .f4v): the file chooser offers them,
    and ffmpeg reads them.
    """
    return L.kind_of(Path(path)) or ("clip" if (Gio.content_type_guess(path)[0] or "").startswith("video/") else "")


def drop_action(offered) -> Gdk.DragAction:
    """Return the action to answer a drag with, 0 if it offers none of these.

    A copy if the source offers one. Files offers only a move.
    """
    for a in (Gdk.DragAction.COPY, Gdk.DragAction.MOVE, Gdk.DragAction.LINK):
        if offered & a:
            return a
    return Gdk.DragAction(0)


def fx_columns(room: int) -> int:
    """Return the number of columns of effects for a pane this wide inside its padding.

    FX_COLS while each is no wider than FX_WIDE, then one more for each FX_WIDE. Fewer if they would
    be within 20 px of FX_MIN.
    """
    fit = (room + FX_GAP) // (FX_MIN + 20 + FX_GAP)
    return max(1, min(fit, max(FX_COLS, round(room / FX_WIDE))))


def item_args(item: dict) -> list[str]:
    """Return an item as `digitalis wall` arguments: feed CLIP look L layers A+B fit F k=v A.k=v."""
    kind = item["kind"]

    def word(v) -> str:
        return "on" if v is True else "off" if v is False else str(v)
    if kind == "scene":
        params = item.get("params") or {}
        out = [item["scene"], *(f"{k}={word(v)}" for k, v in (params.get(item["scene"]) or {}).items())]
        if "layers" in item:                        # the wallpaper draws layers over its scenes
            ids = [x for x in item["layers"] if isinstance(x, str)]
            out += ["layers", "+".join(ids) or "none"]
            for lid in ids:
                out += [f"{lid}.{k}={word(v)}" for k, v in (params.get(lid) or {}).items()]
        return out
    if kind == "reel":
        return ["reel", item["name"]]
    key = "clip" if kind == "feed" else "model"
    out = [kind, item[key], "look", item.get("look", "")]
    layers = [x for x in item.get("layers") or [] if isinstance(x, str)]
    if "layers" in item:
        out += ["layers", "+".join(layers) or "none"]
    if kind == "feed":
        out += ["fit", item.get("fit", "fill")]
        if "layers" not in item:                    # without layers, the tracking boxes are a switch
            out += ["overlay", "on" if item.get("overlay") else "off"]
    else:
        out += ["rig", item.get("rig", L.DEFAULT_RIG), "floor", item.get("floor", "grid")]
    params = item.get("params") or {}
    for k, v in (params.get(item.get("look")) or {}).items():
        out.append(f"{k}={word(v)}")
    for lid in layers:
        for k, v in (params.get(lid) or {}).items():
            out.append(f"{lid}.{k}={word(v)}")
    for k, v in (params.get("rig") or {}).items():
        out.append(f"rig.{k}={word(v)}")
    return out


def dur_word(d, it: dict | None = None) -> str:
    """Return how long an item plays: '30 s', '2 min', '1 play', '1 round'.

    `it` is the item: a camera that stands still has no round, so "rig" is a minute there.
    """
    if isinstance(d, (int, float)) and not isinstance(d, bool):
        return dict(DURS).get(int(d)) or (f"{int(d)} s" if d < 60 else f"{round(d / 60, 1):g} min")
    s = str(d)
    if s.endswith("x") and s[:-1].isdigit():
        return "1 play" if s == "1x" else f"{s[:-1]} plays"
    if s == "rig" and it is not None and it.get("rig", L.DEFAULT_RIG) not in MOVING_RIGS:
        return dict(DURS)[60]
    return {"clip": "1 play", "rig": "1 round"}.get(s, s)


def dur_choices(it: dict) -> list[tuple]:
    """Return the lengths to choose from for an item, as (value, word, whether it has this one).

    The one it has is always among them.
    """
    kind, now = it.get("kind"), it.get("dur", 60)
    opts = [d for d, _w in DURS]
    if kind == "feed":
        opts += ["clip", "2x"]
    elif kind == "mesh" and it.get("rig", L.DEFAULT_RIG) in MOVING_RIGS:
        opts.append("rig")
    said = dur_word(now, it)
    out = [(d, dur_word(d, it), dur_word(d, it) == said) for d in opts]
    if not any(on for _d, _w, on in out):
        i = sum(1 for d in opts if isinstance(d, int) and isinstance(now, (int, float)) and d < now) if isinstance(now, (int, float)) else len(out)
        out.insert(i, (now, said, True))
    return out


def scene_tiles(room: int) -> tuple[int, int]:
    """Return (tiles in a row, each picture's width) for the scenes' pane inside its gutters.

    The widths fill the row, from SCENE_MIN to SCENE_MAX.
    """
    n = max(1, -(-(room + SCENE_GAP) // (SCENE_MAX + SCENE_GAP)))
    while n > 1 and (room - (n - 1) * SCENE_GAP) // n < SCENE_MIN:
        n -= 1
    return n, max(SCENE_MIN // 2, min(SCENE_MAX, (room - (n - 1) * SCENE_GAP) // n))
