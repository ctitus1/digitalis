#!/usr/bin/python3
"""The live wallpaper: the app that draws a scene behind the windows of every screen.

The scenes: `rain` and `soundbar` are falling code, `lidar` and `highway` a car's laser scan of a
city and of a motorway. `descent` is a mountain in contour lines, `signal` a circuit board and `field`
a planet's magnetic field. `feed` is a video clip, `mesh` a 3D model, `reel` a playlist.

WallApp here holds what is shown, the frame chain, the clocks, the windows and the signals.
scenes.py is one screen's GL and area.py its GTK side. desktop.py watches Hyprland, power, lock and
players, and music.py runs cava. media.py has the clips and models, and is loaded when needed. While
nobody can see the wallpaper, and in performance mode, there are no frames and no cava.

Signals: SIGUSR1 pauses. SIGUSR2 reads palette, scene and pause again. SIGTERM ends it.

  wall.py --window              in a normal window
  wall.py --snapshot out.png --size 1920x1200 --time 42 --mode purple --scene lidar
  wall.py --render sheet.png --size 320x200 --frames 12 --fps 8 --item JSON     without a window
  wall.py --compile-looks       compile every scene, look, pass and transition
"""
from __future__ import annotations

import argparse
import collections
import json
import math
import os
import re
import signal
import sys
import threading
import time
from pathlib import Path

os.environ.setdefault("PYOPENGL_PLATFORM", "egl")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # for common
from common import env as _env  # noqa: E402  (gtk4-layer-shell must load before GTK)
from base import (ATLAS_COLS, CELL_PX, COLOURS, GLYPHS, MEDIA, PALETTE, PROCEDURAL, RUN, SCENES, STATE, build_atlas,  # noqa: E402
                  hex3, hexs, load_palette, oklab, srgb, wall_alias, wall_title)
from common import hw  # noqa: E402
from common.keep import keep  # noqa: E402
from common.runfiles import drop_pid, write_pid  # noqa: E402
from common.settings import read as read_settings  # noqa: E402


def _pinned() -> None:
    """Start again with the iGPU's pins if this is --compile-looks, before anything here loads EGL.

    tools/check runs that from any shell. Without the pins, EGL would wake the NVIDIA card.
    """
    if __name__ != "__main__" or "--compile-looks" not in sys.argv or os.environ.get("DIGITALIS_PINNED"):
        return
    env = {**hw.igpu_env(), "DIGITALIS_PINNED": "1", "PYOPENGL_PLATFORM": "egl", "GDK_BACKEND": "wayland"}
    os.execve(sys.executable, [sys.executable, *sys.argv], env)


_pinned()
EARLY: set[int] = set()             # signals that came during the start; see on_activate()


def _early_pid() -> None:
    """Write the PID file before the slow part of the start, which takes about a second.

    `digitalis wall` looks for it, so a second Super+W in that second stops this process. Signals to
    pause or reload are kept until it is up, since their default action would end it. SIGTERM does.
    """
    if __name__ != "__main__" or {"--snapshot", "--render", "--render-batch", "--compile-looks", "--compile-own"} & set(sys.argv):
        return                              # a render isn't the wallpaper, so it never writes the file
    for sig in (signal.SIGUSR1, signal.SIGUSR2):
        signal.signal(sig, lambda n, _f: EARLY.add(n))
    try:
        write_pid("wall")
    except OSError:
        pass


_early_pid()
_env.preload_layer_shell()

# WORKAROUND(gtk 4.22, docs/decisions/0011-gl-for-the-wallpaper.md): under the Vulkan renderer a
# full-screen pass takes the Intel GPU six times as long. DIGITALIS_WALL_GSK=vulkan compares.
os.environ["GSK_RENDERER"] = os.environ.get("DIGITALIS_WALL_GSK") or "gl"

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

if Gtk.get_minor_version() < 18 and not os.environ.get("DIGITALIS_WALL_GSK"):
    os.environ["GSK_RENDERER"] = "ngl"  # its name before GTK 4.18, read at the first window

LayerShell = _env.layer_shell()

import OpenGL  # noqa: E402

# PyOpenGL would ask for an error after each of the hundreds of calls in a frame, and raise. Setup
# code checks for itself with gl_check(). OpenGL.GL reads this when it is imported.
OpenGL.ERROR_CHECKING = False

from OpenGL.arrays import arraydatatype  # noqa: E402

import board  # noqa: E402
import city  # noqa: E402
import descent  # noqa: E402
import field  # noqa: E402
import highway  # noqa: E402
import scan  # noqa: E402

# Return ctypes arrays. PyOpenGL's default is numpy, with 23 threads and 77 ms at the start.
arraydatatype.GLOBAL_REGISTRY.registerReturn("ctypesarrays")

from area import NativePixels, WallArea, WallWindow  # noqa: E402
from control import Control  # noqa: E402
from common import labels, resident  # noqa: E402
from desktop import Desktop  # noqa: E402
from music import Audio  # noqa: E402
from pace import Pace, Spare  # noqa: E402
from shaders import GLYPH_SCENES  # noqa: E402

# The shaders' clocks are float32 and lose precision as they grow, so they start again from zero.
# That happens at a new scene, or while the screen is hidden once a clock is REWIND_HIDDEN of the
# way to its limit. After a short lock the picture goes on where it was. If it is never hidden for
# that long, what moves fades out and in. Loud music reaches a limit in about six hours. At
# these limits a stream still moves in steps under 1/16 of a row, and the hashes stay even.
CLOCK_LIMITS = {"time": 16384.0, "glyph_time": 65536.0, "flow": 524288.0, "seed": 32768.0}
REWIND_HIDDEN = 0.25
FADE = 0.25                             # seconds for each half of that fade
# A screen's dim takes the time and curve of Hyprland's fadeDim, so that the wallpaper dims together
# with the windows behind a scratchpad. Keep both as in config/hypr/hyprland.conf ("out").
DIM_S = 0.3
DIM_CURVE = (0.16, 1.0, 0.3, 1.0)
# Seconds to fade into Hyprland's flat background when the wallpaper is turned off. Hyprland's own
# fade (fadeLayersOut) would look like a cut: its curve keeps the layer almost whole until the last
# 40 ms.
LEAVE_S = 0.4
COME_S = 0.25                               # the same as it is turned on


def bezier(x: float, p1x: float, p1y: float, p2x: float, p2y: float) -> float:
    """Return y at x (0 to 1) on a cubic-bezier curve as CSS and Hyprland write it."""
    lo, hi = 0.0, 1.0
    for _ in range(24):                 # x(t) rises with t, so halve the range
        t = (lo + hi) / 2
        if 3 * (1 - t) ** 2 * t * p1x + 3 * (1 - t) * t * t * p2x + t ** 3 < x:
            lo = t
        else:
            hi = t
    t = (lo + hi) / 2
    return 3 * (1 - t) ** 2 * t * p1y + 3 * (1 - t) * t * t * p2y + t ** 3
# The scenes that don't fade when the clocks restart. On the highway only the sparkle changes, and the
# circuit and the field have clocks of their own.
CUTS = ("highway", "sound-highway", "signal", "field")

# ════════════════════════════════════════════════════════════════════ app
class WallApp(Gtk.Application, Desktop, Control):
    COLOR_KEYS = ("uBg", "uBg2", "uGrid", "uGrid2", "uBody", "uBody2", "uAcc", "uGlyph", "uHead",
                  *(k for k in COLOURS if k not in ("uBg", "uBg2", "uAcc", "uHead")))
    NOTHING = {"full": False, "glass": False, "special": False, "off": False}

    def __init__(self, args):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.args = args
        self.atlas = build_atlas()
        self.areas: list[WallArea] = []
        self.windows: list[Gtk.Window] = []
        self.monitors = None
        self.rebuild_src = 0
        self.t = args.time if args.time is not None else 0.0
        self.t0 = 0.0                       # self.t at the last restart of the shaders' clock
        self.ego_z = self.t * 9.0
        self.speed = 9.0
        self.sweep = (self.t * 2.2) % math.tau
        self.flow = self.t * 9.0
        # In performance mode it starts as a still: it must not play behind a game that is running.
        self.perf = not (args.snapshot or args.render) and read_settings(STATE)["perf"]
        self.calm = False                   # GTK's animations are off, so nothing moves here either
        self.paused = self.perf             # one of the two
        self.lock_file = False              # the lock screen is up, by its PID file (_watch_lock)
        self.lock_hint = False              # the same by logind, for another lock screen
        self.locked = False
        self.broken = False                 # no screen can draw anything (area_ready)
        self.on_battery = False
        self.mons: dict[str, dict] = {}     # what covers each screen, by its name (_windows_now)
        self.whole = dict(self.NOTHING)     # the same for all, for a window without a screen
        self.all_full = False
        self.fps_seen = 0.0
        self.frame_times: collections.deque[float] = collections.deque()     # of the last second
        self.label_s = 0                                # the second in which the tag was last written
        self.due = 0.0                      # when the next frame is due (_tick)
        self.begun = 0.0                    # when the current frame began
        self.pace = Pace()                  # keeps frames in step with the screen's refreshes
        self.spare: Spare | None = None     # set where the processor draws (area.py)
        self.gen = 0                        # the frame chain's number; _schedule() ends the older
        self.ticking = False                # whether a frame chain runs
        self.chain_fps = 0.0                # its rate
        self.next_scene: str | None = None  # set while the picture fades out
        self.fade = 1.0
        self.leaving: float | None = None   # when it was turned off (LEAVE_S)
        self.gone = 0.0                     # how far that fade is, 0 to 1
        self.left = False
        self.redrawn = 0.0                  # when a still was last drawn again, and how often
        self.redraws = self.redraw_src = 0
        self.kick = threading.Event()       # wakes the environment thread
        self.audio = Audio(enabled=not args.no_audio and not args.snapshot and not args.render)
        self.audio_frame = self.audio.frame(time.monotonic())
        # The scenes that remember more than the time and the way driven.
        self.worlds = {"descent": descent.Descent(self.t), "field": field.Field(self.t)}
        # The MediaState, made when a clip or model is first shown, and the item asked for.
        self.media = None
        self.item: dict | None = None
        self.reel = None                    # the media.Reel being played, if any
        self.reel_stamp = 0.0
        self.reel_said = ""
        self.preview: dict | None = None    # an item from the control socket, never saved
        self.preview_conn = None
        self.preview_seen = 0.0
        self.ctl = None
        self.ctl_conns: dict = {}
        self.prof_until = 0.0               # profile until then, for the socket's bench
        self.bench_offscreen = False
        self.bench_replies: list = []
        self.css = Gtk.CssProvider()
        self.tag_col: tuple | None = None   # the corner tag's fill, text, quiet text, ground
        self.tag_text = ""
        self.tagged = ("", "")              # the tag's words as last written
        self._enter(self.reload())
        self._want_media()
        self.col = dict(self.col_target)
        self.cmap = list(self.cmap_target)
        self.easing = False
        self.last = time.monotonic()
        self.connect("activate", self.on_activate)

    # palette / state ---------------------------------------------------------
    def reload(self) -> str:
        """Read palette and state again: set the colours to ease to. Return the scene asked for."""
        pal = load_palette(PALETTE)
        st = read_settings(STATE, mode=pal.get("mode"))
        mode = self.args.mode or st["mode"]
        m = pal["modes"].get(mode) or pal["modes"].get("orange") or next(iter(pal["modes"].values()))
        self.col_target = {
            "uBg": hex3(m["n1"]), "uBg2": hex3(m["n2"]), "uGrid": hex3(m["n4"]), "uGrid2": hex3(m["n6"]),
            "uBody": hex3(m["n2"]), "uBody2": hex3(m["n7"]), "uAcc": hex3(m["a9"]),
            "uGlyph": hex3(m["a9"]), "uHead": hex3(m["a11"]),
            **{k: hex3(m[v]) for k, v in COLOURS.items()},
        }
        self.cmap_target = [hex3(c) for c in m["cmap"]]
        self.easing = True
        # The tag eases with the picture, or two accents would stand in one corner for a second.
        self.tag_target = (hex3(m["primary_fill"]), hex3(m["on_primary"]), hex3(m["fg_dim"]), hex3(m["bg"]))
        self.flat = m.get("bg", m["n1"])        # what Hyprland shows without this window
        self.tag_font = pal.get("fonts", {}).get("display", "sans")
        if self.tag_col is None:
            self.tag_col = self.tag_target
            self._tag_css()
        scene = self.args.scene or st["wall"]
        self.state_scenes = {k: st.get(k) for k in ("wall_layers", "wall_scenes")}      # the scenes' layers and settings
        self.item = None
        if self.args.item:                  # instead of what state.json says
            try:
                self.item = json.loads(self.args.item)
            except ValueError:
                print("wall.py: --item isn't a JSON object.", file=sys.stderr, flush=True)
                self.item = {}
            kind = self.item.get("kind")
            scene = wall_alias(self.item.get("scene", "rain")) if kind == "scene" else kind
        elif scene in ("feed", "mesh", "reel"):
            self.item = {**st.get(f"wall_{scene}", {}), "kind": scene}
        # A preview from the control socket goes over what is saved.
        p = getattr(self, "preview", None)
        if p:
            kind = p.get("kind")
            scene = wall_alias(p.get("scene", "rain")) if kind == "scene" else kind
            self.item = p if kind in ("feed", "mesh", "reel") else None
        if scene not in SCENES and not labels.wall_id(scene):
            print(f"wall.py: There's no wallpaper called {scene!r}. Showing Rain · Spectrum.", file=sys.stderr, flush=True)
            return "rain"
        return scene

    def _want_media(self) -> None:
        """Pass the clip, model or playlist item asked for to the media side.

        That is made when first needed. The same item again changes nothing, so signals cost little.
        """
        if self.scene == "reel":
            self._want_reel()
            item = self.reel.item() if self.reel is not None and self.reel.kind() in MEDIA else None
        else:
            self.reel = None
            if self.media is not None:
                self.media.prefetch(None)       # close the next item, if one was opened
            item = self.item if self.scene in MEDIA else None
        self._want_scene_layers()
        if item is None and self.media is None:
            return
        was = self._media_state().serial
        self.media.want(item)
        if self.media.serial != was:
            for a in self.areas:                # each has a first picture to draw
                if a.gl:
                    a.gl.media_drew = False
                    a.gl.media_fails.clear()    # those were another item's

    def _want_scene_layers(self) -> None:
        """Pass on a scene of the user's own, and the layers for any scene, with their settings.

        They come from the playlist's item, the preview, --item, or state.json (labels.state_item).
        For a built-in scene without layers the media side isn't made.
        """
        shown = self.reel_view() if self.scene == "reel" else self.scene
        src, scene = None, shown not in MEDIA
        if scene:
            p = getattr(self, "preview", None)
            if self.scene == "reel":
                src = self.reel.raw() if self.reel is not None else None
            elif isinstance(p, dict) and p.get("kind") == "scene":
                src = p
            elif isinstance(self.item, dict) and self.item.get("kind") == "scene":
                src = self.item
            else:
                src = labels.state_item({"wall": shown, **self.state_scenes})
        given, params = (src.get("layers"), src.get("params")) if isinstance(src, dict) else (None, None)
        if not given and self.media is None and shown in PROCEDURAL:
            return
        self._media_state().scene_want(shown if scene else None, given, params if isinstance(params, dict) else None)

    def _media_state(self):
        if self.media is None:
            import media
            self.media = media.MediaState(self)
            self.glyph_ramp = media.glyph_ramp(self.atlas, CELL_PX, ATLAS_COLS, len(GLYPHS))
            self.atlas_grid = (float(ATLAS_COLS), float(math.ceil(len(GLYPHS) / ATLAS_COLS)))
            self.glyph_count = len(GLYPHS)
            self.media.hold(self.paused or self.hidden() or self.broken)
        return self.media

    def _want_reel(self) -> bool:
        """Play the playlist asked for, from its file if that has changed.

        Returns:
            True if the item being shown is no part of the changed file, so the next one starts.
        """
        import media
        rid = str((self.item or {}).get("name") or "")
        path = media.CONF / "reels" / f"{rid}.json"
        try:
            stamp = path.stat().st_mtime
        except (OSError, ValueError):
            stamp = 0.0
        if self.reel is not None and self.reel.id == rid and self.reel_stamp == stamp:
            return False
        data = media.reel_file(rid) if rid else None
        if data is None:
            if self.reel_said != rid:
                self.reel_said = rid
                print(f"wall.py: The playlist {rid!r} couldn't be read, or isn't there.", file=sys.stderr, flush=True)
            self.reel = None
            return False
        keep = self.reel if self.reel is not None and self.reel.id == rid else None
        self.reel = media.Reel(rid, data, RUN)
        self.reel.leaving = self._keep
        gone = keep is not None and self.reel.go_on(keep)       # its file was edited
        self.reel_stamp = stamp
        return gone

    def _keep(self) -> None:
        """Keep each screen's picture for the transition that is about to start."""
        if not self.paused:
            for a in self.areas:
                a.keep()

    def _reel_moved(self, what: str) -> None:
        """Show the reel's current item or look, after it moved on."""
        if self.reel is None:
            return
        self._want_media()
        self._update_labels()
        if what == "switch":
            print(f"wall: reel {self.reel.id}: item {self.reel.index + 1}/{len(self.reel.items)} "
                  f"({self.reel.trans[0]})", file=sys.stderr, flush=True)

    def view(self) -> str:
        """Return the scene to draw now: Rain in place of a clip, a model or an own scene that can't be shown.

        While a clip loads this must stay "feed", because its first draw starts the decoder.
        Scenes.draw shows the last scene meanwhile.
        """
        s = self.scene
        if s == "reel":
            s = self.reel_view()
        if s in MEDIA:
            m = self.media
            if m is None or m.error:
                return "rain"
        elif s not in PROCEDURAL and (self.media is None or self.media.scene is None):
            return "rain"
        return s

    def media_ready(self) -> bool:
        return self.media is not None and self.media.ready()

    def reel_view(self) -> str:
        """Return what the reel's item is drawn as (Reel.scene), or "rain" without a reel."""
        return self.reel.scene() if self.reel is not None else "rain"

    def _enter(self, scene: str) -> None:
        if getattr(self, "scene", None) in PROCEDURAL:      # not one of the user's own, which can fail
            self.behind = self.scene        # drawn while a clip or model loads
        elif not hasattr(self, "behind"):
            self.behind = None
        self.scene = scene
        self._update_labels()

    def _switch(self, scene: str) -> None:
        """Cut to another scene, with its clocks at zero.

        The same scene again must leave a running fade alone: IRIDIUM signals three times a second,
        and starting over each time the fade would never end. A clip or model is opened here. The
        scene before it is drawn, with its clocks, until the first frame is in.
        """
        if scene != self.scene:
            self.next_scene = None
            self.fade = 1.0
            self._enter(scene)
            if scene not in MEDIA:
                self._rewind()
        self._want_media()

    def _snap_colours(self) -> None:
        self.col = dict(self.col_target)
        self.cmap = list(self.cmap_target)
        self.tag_col = self.tag_target
        self._tag_css()
        self.easing = False

    def _tag_css(self) -> None:
        """Load the corner tag's style in its current colours, if they have moved by an 8-bit step.

        "tnum" gives all digits one width, or the words after them would jitter. The slant is cut in
        pixels, so that a long word stays clear of it like a short one. The line lies on a ground of
        its own, because over a white clip it couldn't be read.
        """
        fill, text, dim, _bg = (hexs(c) for c in self.tag_col)
        ground = "rgba({}, {}, {}, 0.80)".format(*(round(c * 255) for c in self.tag_col[3]))
        css = f"""
        .wall-tag-strip {{ background: transparent; }}
        .wall-cover {{ background: {self.flat}; }}
        .wall-tag {{ margin: 0 34px 34px 34px; background: {ground}; border-radius: 0 2px 2px 0; }}
        .wall-tag label {{ font-family: "{self.tag_font}"; font-size: 12.5px; letter-spacing: 1.5px;
                          color: {dim}; font-feature-settings: "tnum"; }}
        .wall-tag .key {{ color: {text}; font-weight: 600; padding: 1px 16px 1px 9px;
                         background-image: linear-gradient(110deg, {fill} calc(100% - 8px), transparent calc(100% - 8px)); }}
        .wall-tag .val {{ padding: 1px 10px 1px 6px; }}
        """
        if css == self.tag_text:
            return
        self.tag_text = css
        try:
            self.css.load_from_string(css)
        except AttributeError:
            self.css.load_from_data(css, -1)

    # windows ---------------------------------------------------------------
    def on_activate(self, _app) -> None:
        _env.steady_icons()                  # a new icon theme would stall the frames
        _env.steady_theme()                  # and so would a new GTK theme
        if not self.args.snapshot:
            # Ask what covers each screen before the first frame, or that would be drawn at full
            # brightness and rate behind a drop-down or a game. Blocks for a round trip to Hyprland.
            self._take_env(self._environment())
        display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(display, self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        if self.args.window or self.args.snapshot or LayerShell is None or not LayerShell.is_supported():
            if not (self.args.window or self.args.snapshot):
                print("wall: layer-shell unavailable, opening a normal window", file=sys.stderr)
            self._make_window(None)
        else:
            self.monitors = display.get_monitors()
            self.monitors.connect("items-changed", self._monitors_changed)
            for m in list(self.monitors):
                self._make_window(m)
        self.hold()
        if not self.args.snapshot:
            settings = Gtk.Settings.get_default()
            settings.connect("notify::gtk-enable-animations", lambda *_: self._still(self.perf))
            self._still(self.perf)
            resident.write_pid("wall")
            resident.on_signal(signal.SIGUSR1, lambda: self._still(True), stay=True)
            resident.on_signal(signal.SIGUSR2, self._sig_reload, stay=True)
            resident.on_signal(signal.SIGTERM, self._sig_quit)
            resident.on_signal(signal.SIGINT, self._sig_quit)
            if EARLY:                                   # state.json says what they asked for
                GLib.idle_add(lambda: self._sig_reload() and False)
            self._watch_lock()
            self._watch_players()
            self._control()
            threading.Thread(target=self._watch_environment, daemon=True).start()
        self._audio_state()
        self._schedule()

    def _make_window(self, monitor, gles: bool = False) -> None:
        win = WallWindow(application=self)
        win.set_title("digitalis-wall")
        win.set_decorated(False)
        if monitor is not None:
            self._behind(win, monitor, "top", "bottom", "left", "right")
        else:
            w, h = (int(x) for x in self.args.size.split("x"))
            win.set_default_size(w, h)
        area = win.area = WallArea(self, monitor, gles)
        try:
            # GLES only where desktop GL can't be had (retry_gles). If both are allowed GTK takes
            # GLES, and PyOpenGL's desktop calls then fail there with GL_INVALID_ENUM.
            area.set_allowed_apis(Gdk.GLAPI.GLES if gles else Gdk.GLAPI.GL)
        except AttributeError:
            pass
        overlay = Gtk.Overlay()
        overlay.set_child(NativePixels(area))
        if not self.args.snapshot and not self.args.no_tag:
            tag = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
            tag.add_css_class("wall-tag")
            tag.set_halign(Gtk.Align.START)
            tag.set_valign(Gtk.Align.END)
            tag.set_can_target(False)
            key, val = Gtk.Label(), Gtk.Label()
            key.add_css_class("key")
            val.add_css_class("val")
            tag.append(key)
            tag.append(val)
            if monitor is not None:
                self._tag_window(area, tag)
            else:
                overlay.add_overlay(tag)
            area.labels = (key, val)
            area.tag = tag
            tag.set_opacity(area.dim)
        win.set_child(overlay)
        if monitor is not None:
            # Hyprland's own fade of a layer this large held up the whole desktop on a busy GPU.
            area.covered = 1.0
            win.add_tick_callback(self._come_tick, area, overlay, self._cover(overlay, 1.0), [])
            self._dim_tag(area)
            # Ask this last, after all that takes long: a window names its screen when it is
            # presented. If the screen isn't there, _monitors_changed() hears of it too and
            # _rebuild() follows.
            area.realize()
            if area.tag_win is not None:
                area.tag_win.realize()
            if not _env.still_there(monitor):
                win.destroy()
                if area.tag_win is not None:
                    area.tag_win.destroy()
                return
        win.present()
        if area.tag_win is not None:
            area.tag_win.present()                      # last, so that it lies on top
        self.areas.append(area)
        self.windows.append(win)
        self._update_labels()

    def _behind(self, win: Gtk.Window, monitor, *edges: str) -> None:
        """Put `win` behind all windows of a screen, held to these edges."""
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, "digitalis-wall")
        LayerShell.set_layer(win, LayerShell.Layer.BACKGROUND)
        LayerShell.set_monitor(win, monitor)
        for edge in edges:
            LayerShell.set_anchor(win, getattr(LayerShell.Edge, edge.upper()), True)
        LayerShell.set_exclusive_zone(win, -1)
        LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        # Take no pointer input. When a scratchpad opens empty, or one closes over an empty desktop,
        # Hyprland takes the keyboard from the old window only if no surface is under the pointer.
        win.connect("realize", self._no_input)

    def _tag_window(self, area: WallArea, tag: Gtk.Widget) -> None:
        """Put the corner tag in a window of its own along the bottom of the screen.

        So GTK has nothing to draw over the wallpaper itself (WallArea._paint). The window is as
        wide as the screen, because one that fits its words would be stretched whenever they change.
        Its height is a multiple of 60, which is whole pixels at the usual scales (1.25, 1.33, 1.5,
        1.6).
        """
        win = area.tag_win = Gtk.Window()
        win.add_css_class("wall-tag-strip")
        win.set_decorated(False)
        self._behind(win, area.monitor, "bottom", "left", "right")
        win.set_child(tag)
        tall = -(-tag.measure(Gtk.Orientation.VERTICAL, -1)[1] // 60) * 60
        win.set_default_size(1, tall)
        win.set_size_request(-1, tall)

    def _drop_window(self, i: int) -> None:
        """Close the window of the i-th screen and that of its tag."""
        area = self.areas.pop(i)
        self.windows.pop(i).destroy()                   # the area's unrealize frees its GL
        if area.tag_win is not None:
            area.tag_win.destroy()

    @staticmethod
    def _fit_tag(area) -> None:
        """End the tag's line in "…" if the screen is too narrow for it, and only then.

        GTK measures a label that may be cut without its letter spacing, and would always cut it.
        """
        val, room = area.labels[1], area.get_width() - 2 * 34
        val.set_ellipsize(Pango.EllipsizeMode.NONE)
        if room > 0 and sum(w.measure(Gtk.Orientation.HORIZONTAL, -1)[1] for w in area.labels) > room:
            val.set_ellipsize(Pango.EllipsizeMode.END)

    @staticmethod
    def _no_input(win) -> None:
        import cairo
        gi.require_foreign("cairo")
        win.get_surface().set_input_region(cairo.Region())

    def _monitors_changed(self, *_) -> None:
        """Call _rebuild() once the screens have settled: a dock removes one and then adds one."""
        if self.rebuild_src:
            GLib.source_remove(self.rebuild_src)
        self.rebuild_src = GLib.timeout_add(800, self._rebuild)

    def _rebuild(self) -> bool:
        """Close the windows of screens that went and open some for new ones. The others play on."""
        self.rebuild_src = 0
        hidden = self.hidden()
        monitors = [self.monitors.get_item(i) for i in range(self.monitors.get_n_items())]
        for area in list(self.areas):
            if not any(area.monitor is m for m in monitors) or not area.monitor.is_valid():
                self._drop_window(self.areas.index(area))
        for m in monitors:
            if not any(a.monitor is m for a in self.areas):
                self._make_window(m)
        self.area_ready()
        if self.hidden() != hidden:                     # the last screen went, or the first came back
            self._audio_state()
            self._rate_changed()
        self._quicken()
        self.kick.set()                                 # look what covers each one
        return False

    def retry_gles(self, area: WallArea) -> bool:
        """Make this screen's window again with GLES, because desktop GL couldn't be had."""
        if area in self.areas:
            self._drop_window(self.areas.index(area))
            self._make_window(area.monitor, gles=True)
        return False

    def area_ready(self) -> None:
        """Check, when a window is ready or has lost its last scene, that anything can be drawn.

        If not, there are no frames and no cava, only the palette's background.
        """
        broken = bool(self.areas) and all(a.state == "failed" for a in self.areas)
        if broken != self.broken:
            self.broken = broken
            if broken:
                print("wall: nothing can be drawn here: resting on the background", file=sys.stderr, flush=True)
            for a in self.areas:
                a.queue_render()
            self._audio_state()
            self._rate_changed()

    def draw_failed(self, area: WallArea, scene: str, e: Exception) -> None:
        """Handle a frame that raised.

        A scene isn't drawn on that screen again, but another is. A clip or model is set up once
        more. If that fails too, the item can't play and Rain takes its place, but the next item is
        tried.
        """
        why = " ".join(str(e).split())[:160] or type(e).__name__
        if scene in MEDIA:
            print(f"wall: drawing the {scene} failed: {type(e).__name__}: {why}", file=sys.stderr, flush=True)
            if area.gl.media_raised() and self.media is not None and not self.media.error:
                self.media.failed(f"{self.media.title or 'It'} couldn't be drawn. wall.log has the details.")
            self._quicken()                             # this screen is owed a picture: see settling()
            return
        area._say(f"drawing {scene} failed, drawing another: {why}")
        area.gl.drop(scene, why)
        if not area.gl.ready():
            area.state = "failed"
            self.area_ready()
        self._quicken()

    def _update_labels(self) -> None:
        self.tagged = key, val = self._label()
        for a in self.areas:
            if a.labels:
                a.labels[0].set_text(key)
                a.labels[1].set_text(val)
                self._fit_tag(a)

    def _label(self) -> tuple[str, str]:
        """Return the corner tag's key and line."""
        key, val = self._tag()
        if self.scene == "reel":
            if self.reel is not None:
                key, val = f"PLAYLIST {self.reel.index + 1}/{len(self.reel.items)}", f"{key} · {val}"
            else:
                key, val = "PLAYLIST", f"{wall_title('rain')} · No playlist {(self.item or {}).get('name', '')!r} to play."
        return key, val

    def _named(self, text: str, bare: bool = False) -> str:
        """Return `text` with the clip's or model's name in place of its id. bare: with neither."""
        st = self.media
        ident = str(st.clean.get("clip") or st.clean.get("model") or "") if st else ""
        if not ident and st is not None and st.clean.get("path"):
            ident = re.sub(r"[^a-z0-9]+", "-", Path(str(st.clean["path"])).stem.lower()).strip("-")
        for cut in (ident, st.title if st else ""):
            if cut and (text == cut or text.startswith(cut + " · ")):
                rest = text[len(cut):].lstrip(" ·")
                return rest if bare else " · ".join(p for p in (st.title, rest) if p)
        return text

    def _tag(self) -> tuple[str, str]:
        """Return the key and line for what is drawn, without a playlist's part."""
        rate = "paused" if self.paused else f"{self.fps_seen:.0f} fps"
        shown = self.view()
        media_kind = self.reel.kind() if self.scene == "reel" and self.reel is not None else self.scene
        if media_kind in MEDIA and self.media is not None:
            st = self.media.status()
            key = "VIDEO" if media_kind == "feed" else "MODEL"
            if self.media.error:
                # VIDEO  Rain · Spectrum · Bad Apple couldn't be drawn. ...
                return key, f"{wall_title(shown)} · {self.media.error}"
            if shown not in MEDIA or st.get("loading"):
                # MODEL  Stanford Bunny · loading 42%
                return key, self._named(st.get("loading") or "loading…")
            # VIDEO  Bad Apple · Glyph + Scanlines · 1920 × 1080 · GPU · 60 fps
            # The size is the clip's own, the rate that of the wallpaper.
            look = " + ".join([(self.media.look.name or self.media.look.id) if self.media.look else "",
                               *(m.name or m.id for m in self.media.layers)])
            parts = [p for p in (self.media.title, look, self._named(st.get("val", ""), bare=True),
                                 {"gst-va": "GPU", "ffmpeg-vaapi": "GPU", "ffmpeg-sw": "CPU"}.get(st.get("backend"))) if p]
            return key, " · ".join([*parts, rate])
        if self.media is not None and self.media.scene_error:
            return "SCENE", f"{wall_title(shown)} · {self.media.scene_error}"
        if shown not in PROCEDURAL:
            return "SCENE", f"{self.media.scene.name} · {rate}"
        if shown == "descent":
            val = f"PointCloud2 · {descent.RETURNS:,} returns · {self.worlds[shown].speed * 3.6:.0f} km/h · {rate} · frame map"
            if self.audio_frame["music"] > 0.5:
                val += f" · /audio/spectrum {descent.BANDS} bands"
            return "SURVEY", val
        if shown == "field":
            fl = self.worlds[shown]
            val = f"solar wind {fl.wind:.0f} km/s · nose {fl.nose:.1f} R · {rate}"
            if self.audio_frame["music"] > 0.5:
                val += f" · /audio/spectrum {Audio.BINS} bands"
            return "MAG_FIELD", val
        if shown in GLYPH_SCENES:
            val = f"/dev/tty0 · {rate}"
            if self.audio_frame["music"] > 0.5:
                val += f" · /audio/spectrum {Audio.BINS // 2 if shown == 'rain' else Audio.BINS} bands"
            return "STREAM", val
        if shown == "signal":
            val = f"/sys/bus · {len(board.LANES)} lines · {rate}"
            if self.audio_frame["music"] > 0.5:
                val += f" · /audio/spectrum {Audio.BINS} bands"
            return "BUS", val
        if shown.startswith("sound-"):
            what = f"{highway.ROWS} contours" if shown == "sound-highway" else f"{city.POINTS:,} points"
            val = f"{what} · {self.speed:.1f} m/s · {rate}"
            return "SOUND", f"/audio/spectrum {Audio.BINS} bands · {val}" if self.audio_frame["music"] > 0.5 else val
        points = scan.POINTS
        val = f"PointCloud2 · {points:,} points · {self.speed:.1f} m/s · {rate} · frame map"
        if self.audio_frame["music"] > 0.5:
            val += f" · /audio/spectrum {Audio.BINS} bands"
        return "LIDAR_TOP", val

    # the shaders' clocks ---------------------------------------------------
    def clock(self) -> float:
        return self.t - self.t0

    def _rewind(self) -> None:
        """Start the shaders' clocks from zero. Do it only where nobody sees it (CLOCK_LIMITS)."""
        self.t0 = self.t
        self.flow = 0.0
        self.audio.rewind()

    def _clock_use(self) -> float:
        """Return how far the furthest of the shaders' clocks is, 1 at its limit (CLOCK_LIMITS)."""
        lim = CLOCK_LIMITS
        t = lim["glyph_time"] if self.view() in GLYPH_SCENES else lim["time"]
        return max(self.clock() / t, self.flow / lim["flow"], max(self.audio.rflow) / lim["flow"],
                   self.audio.rseed / lim["seed"])

    def _clocks_due(self) -> None:
        """Restart the clocks at their limit, if the screen was never hidden for long enough.

        Those in CUTS restart at once. The others fade.
        """
        if self._clock_use() < 1.0:
            return
        if self.view() in CUTS:
            self._rewind()
        elif self.next_scene is None:
            self.next_scene = self.scene                # to itself: fade out, restart, fade in

    # timing ----------------------------------------------------------------
    def hidden(self) -> bool:
        """Return whether nobody can see the wallpaper: locked, or every screen off or removed."""
        return (self.locked or (bool(self.mons) and all(m["off"] for m in self.mons.values()))
                or (self.monitors is not None and not self.areas))

    def mon_state(self, area: WallArea) -> dict:
        return self.mons.get(area.connector) or self.whole if area.connector else self.whole

    def dim_goal(self, area: WallArea) -> float:
        # Hyprland dims the windows behind a scratchpad. This does the same (DIM_S).
        return (0.4 if self.perf else 1.0) * (0.5 if self.mon_state(area)["special"] else 1.0)

    def settling(self) -> bool:
        """Return whether a picture that doesn't move needs frames yet.

        That is a still in performance mode, or a still model. It needs frames while its colours, a
        fade, a dim or the tag are on their way, or a screen is owed a picture. Whatever has to be
        drawn belongs here, and frames run until it is.
        """
        return (self.easing or self.next_scene is not None or self.fade < 1.0
                or any(a.dim != self.dim_goal(a) for a in self.areas) or any(map(self.restless, self.areas))
                or (self.paused and self.tagged != self._label()))

    def restless(self, area: WallArea) -> bool:
        """Return whether this screen is owed a picture.

        So it is during a playlist's transition, while a clip or model loads, and when it last drew
        something else. A screen that nobody can see waits until it is seen again.
        """
        st = self.mon_state(area)
        if area.gl is None or area.state != "ok" or st["off"] or (self.paused and st["full"]):
            return False
        return area.gl.turning() or area.drew != self.picture(area) or (self.view() in MEDIA and area.gl.loading())

    def picture(self, area: WallArea) -> tuple:
        """Return what the picture of a screen depends on, except what moves in it."""
        return self.view(), self.media_motion(), self.redraws, self.fade, area.dim

    def base_fps(self) -> float:
        """Return the rate wherever the wallpaper shows, 60 on AC and 30 on battery, with or without music.

        At 15 the rain visibly steps. A frame takes 1 to 4 ms of the iGPU. Where the processor draws,
        it is what that can spare.
        """
        fps = 30.0 if self.on_battery else 60.0
        return min(fps, self.spare.fps) if self.spare else fps

    def area_fps(self, area: WallArea) -> float:
        """Return the rate this screen wants, for what covers it."""
        st = self.mon_state(area)
        if st["off"]:
            return 0.0
        if st["full"]:
            return 2.0
        fps = self.base_fps()                   # under windows too: a change of rate shows
        # a clip under a still look needs no more than its own rate
        return self.media.rate_cap(fps) if self.view() in MEDIA else fps

    def area_rate(self, area: WallArea) -> float:
        """Return the rate this screen is drawn at now, 0 for none."""
        if self.args.snapshot:
            return 30.0
        if self.mon_state(area)["off"]:
            return 0.0
        if self.paused:
            return self.fps()
        if self.media_motion() == "none" and not self.settling():
            return 0.0                          # nothing moves
        return self.area_fps(area)

    def media_motion(self) -> str | None:
        """Return how a clip, a model or an own scene moves ("none", "clip", "always"), None for the built-in scenes."""
        shown = self.view()
        if self.media is None or shown in PROCEDURAL:
            return None
        return self.media.motion() if shown in MEDIA else self.media.scene_motion()

    def fps(self) -> float:
        """Return the frame chain's rate: the fastest that a screen wants, 0 for no frames."""
        if self.args.snapshot:
            return 30
        if self.broken or self.hidden():
            return 0
        if self.paused:
            return min(self.args.fps, 30) if self.settling() else 0
        if self.media_motion() == "none" and not self.settling():
            # Nothing is drawn at this rate. The ticks notice music, which can make a look move.
            return 2.0
        return max((self.area_fps(a) for a in self.areas), default=self.base_fps())

    def _schedule(self, first: float | None = None) -> None:
        """Start a frame chain at the current rate. Its first frame is one interval from now.

        Args:
            first: The time of the first frame instead, on time.monotonic().
        """
        self.gen += 1                       # so an older chain ends at its next tick
        fps = self.chain_fps = self.fps()
        self.ticking = fps > 0
        if fps > 0:
            now = time.monotonic()
            self.due = now + 1.0 / fps if first is None else max(now, first)
            self._arm(fps)
        elif self.hidden() and (self.next_scene is not None or
                                (not self.paused and self._clock_use() >= REWIND_HIDDEN)):
            # Restart the clocks while nobody sees it, if a fade was running or they are far on
            # (CLOCK_LIMITS). What moves then fades in when the screen is seen again.
            self.next_scene = None
            self._rewind()
            self.fade = 1.0 if self.view() in CUTS else 0.0

    def _arm(self, fps: float) -> None:
        # If a tick raises, keep() calls it again after an interval. Without it the chain would end
        # with `ticking` still set, and nothing would start another.
        src = GLib.timeout_source_new(max(1, round(1000 / fps)))     # the interval after a tick that raised
        src.set_callback(keep(self._tick), (fps, self.gen))
        src.set_ready_time(int(self.due * 1e6))         # in microseconds; a timeout's own is whole ms
        src.attach()

    def _advance(self, dt: float, now: float) -> None:
        """Move everything on by dt seconds."""
        e = self.audio.step(dt)
        self.audio_frame = self.audio.frame(now, dt)
        self.t += dt
        shown = self.view()
        # The music sets the car's speed in m/s. On the highway it is faster than the traffic.
        self.speed = {"highway": 30.0 + 18.0 * e, "signal": board.SPEED * (1.0 + 1.4 * e)}.get(shown.removeprefix("sound-"), 8.0 + 7.0 * e)
        self.ego_z += dt * self.speed
        self.sweep = (self.sweep + dt * (2.2 + 2.0 * e)) % math.tau
        self.flow += dt * 9.0 * (1.0 + 0.8 * e)
        if shown in self.worlds:
            self.worlds[shown].step(dt, self.audio_frame, e)
        visible = any(self.area_rate(a) >= 10 for a in self.areas)
        if self.media is not None:
            # A clip behind a fullscreen game, drawn at 2 fps, waits.
            self.media.advance(dt, visible)
        if self.scene == "reel" and self.reel is not None:
            f = self.audio_frame
            # A kick in this frame, for a cut to land on. The newest may be any of the four.
            kick = any(a > 0 and age <= dt + 1e-3 for a, age in zip(f["amps"], f["ages"]))
            src = self.media.source if self.media else None
            moved = self.reel.advance(dt, visible, src, f.get("music", 0.0) > 0.5, kick)
            if moved:
                self._reel_moved(moved)
            elif visible and (left := self.reel.left(src)) < 2.0:
                if left + dt >= 2.0:            # once: read the reel's file again
                    self._reel_moved("edited")
                nxt = self.reel.peek() if self.reel else {}     # its decoder needs a start
                if nxt.get("kind") in MEDIA:
                    self._media_state().prefetch(nxt)
        self._clocks_due()

    def _fade_step(self, dt: float) -> None:
        if self.next_scene is not None:
            self.fade = max(0.0, self.fade - dt / FADE)
            if self.fade <= 0.0:
                scene, self.next_scene = self.next_scene, None
                self._enter(scene)
                self._rewind()                          # faded out, so nobody sees it
        elif self.fade < 1.0:
            self.fade = min(1.0, self.fade + dt / FADE)

    def _ease(self, dt: float) -> None:
        """Move the colours toward the mode's, in about a second, and each screen's dim too."""
        if self.easing:
            k = 1 - math.exp(-dt * 2.5)

            # Ease in OKLab, the palette's own space. In sRGB, orange turns to violet by way of a
            # muddy salmon, and the greys between are too dark.
            def toward(c, g):
                return srgb(tuple(a + (b - a) * k for a, b in zip(oklab(c), oklab(g), strict=True)))
            pairs = [(self.col[n], self.col_target[n]) for n in self.COLOR_KEYS]
            pairs += list(zip(self.cmap, self.cmap_target, strict=True))
            pairs += list(zip(self.tag_col, self.tag_target, strict=True))
            self.col = {n: toward(self.col[n], self.col_target[n]) for n in self.COLOR_KEYS}
            self.cmap = [toward(c, g) for c, g in zip(self.cmap, self.cmap_target, strict=True)]
            self.tag_col = tuple(toward(c, g) for c, g in zip(self.tag_col, self.tag_target, strict=True))
            if max(abs(b - a) for c, g in pairs for a, b in zip(c, g, strict=True)) * (1 - k) < 1 / 512:
                self._snap_colours()
            else:
                self._tag_css()
        now = time.monotonic()
        for a in self.areas:
            goal = self.dim_goal(a)
            if goal != a.dim_to:                        # start from where it is
                a.dim_from, a.dim_to, a.dim_t0 = a.dim, goal, now
            x = (now - a.dim_t0) / DIM_S
            a.dim = goal if x >= 1.0 else a.dim_from + (goal - a.dim_from) * bezier(x, *DIM_CURVE)
            # The tag dims with the picture.
            self._dim_tag(a)

    def _dim_tag(self, a: WallArea) -> None:
        # The cover of _sig_quit() doesn't lie over a tag's own window, so the tag fades with it.
        if a.tag:
            seen = a.dim * (1.0 - max(self.gone, a.covered) if a.tag_win is not None else 1.0)
            if abs(a.tag.get_opacity() - seen) > 0.002:
                a.tag.set_opacity(seen)

    def _frames_seen(self, now: float) -> float:
        """Return the rate drawn, from the frames of the last second.

        Averaging the gaps would be wrong: two frames 2 ms apart would count as 500 fps. In the
        first quarter of a second the last value stays.
        """
        seen = self.frame_times
        seen.append(now)
        while now - seen[0] > 1.0:
            seen.popleft()
        span = now - seen[0]
        return (len(seen) - 1) / span if span >= 0.25 else self.fps_seen

    def _tick(self, sched) -> bool:
        """Draw one frame and arm the next.

        Frames are due at even intervals by the clock and in step with the screen's refreshes
        (pace.py). A timer in whole milliseconds would drift against them, which shows as a hitch.
        Each screen is drawn at its own rate, on ticks of the fastest.
        """
        fps_at_schedule, gen = sched
        if gen != self.gen:
            return False
        now = time.monotonic()
        if 0.0 <= now - self.due < 0.5 / fps_at_schedule and self.last < self.due:
            now = self.due                  # by the beat, not by when the timer came
        self.begun = now
        dt = min(0.25, now - self.last)
        self.last = now
        if dt > 0:
            self.fps_seen = self._frames_seen(now)
        if not self.args.snapshot:
            self.audio.paced(self.all_full and not self.paused, now)
            if not self.paused:
                self._advance(dt, now)
        if (self.paused or self.args.snapshot) and self.media is not None:
            self.media.advance(0.0, True)           # a still can be on its way, or fail
        self._fade_step(dt)
        self._ease(dt)
        if (self.paused or int(now) != self.label_s) and not self.args.snapshot:
            # Write the tag once a second, together with a frame. A change of its own would be one
            # more commit, and one more blur for Hyprland.
            if self.paused and int(now) != self.label_s:
                self.kick.set()                     # notices screens that went off
            self.label_s = int(now)
            if self.spare and not self.paused and not self.all_full:
                look = self.media.look.id if self.media is not None and self.media.look else ""
                self.spare.look(time.monotonic(), time.process_time(), (self.view(), look, tuple(a.connector for a in self.areas)))
            self._update_labels()
        beat, led = self.pace.beat(fps_at_schedule) * fps_at_schedule, False
        for a in self.areas:
            rate = self.area_rate(a)
            if not led and rate == fps_at_schedule and not self.args.snapshot:
                led = True                              # the frames keep step with this screen's refreshes
                self.pace.screen(a.refresh_rate())
                for begun, shown in a.shown():
                    self.pace.saw(begun, shown)
            if rate > 0 and now + 0.5 / fps_at_schedule >= a.next_due:
                a.next_due = max(a.next_due + beat / rate, now)
                a.queue_render()
        if self.fps() != fps_at_schedule:
            self._schedule()
            return False
        self.due = self.pace.after(self.due, fps_at_schedule)
        if self.due < now:                  # after a stall, start from here
            self.due = now + 1.0 / fps_at_schedule
        self._arm(fps_at_schedule)
        return False

    def _rate_changed(self) -> bool:
        """Draw the next frame at the new rate, without waiting for the old chain's.

        If frames were coming, the next one is due one new interval after the last, and time goes on
        by what really passed. Else a hitch would show whenever a window opens. After a rest or at
        an idle rate the clock starts here, so that nothing jumps by the gap.
        """
        if self.args.snapshot:
            return False
        now, fps = time.monotonic(), self.fps()
        if self.ticking and fps > 0 and now - self.last < 2.0 / fps:
            self._schedule(first=self.last + 1.0 / fps)
        else:
            self.last = now
            self._schedule()
        return False

    def _quicken(self) -> None:
        """Start a faster frame chain if one is wanted now. A still ticks slowly or not at all."""
        if self.fps() > (self.chain_fps if self.ticking else 0.0):
            self._rate_changed()

    def _audio_state(self) -> None:
        """Run cava and the decoder only while the wallpaper plays where it can be seen."""
        self.audio.hold(self.paused or self.hidden() or self.broken)
        if self.media is not None:
            self.media.hold(self.paused or self.hidden() or self.broken, perf=self.paused)

    # signals ---------------------------------------------------------------
    def _still(self, perf: bool) -> None:
        """Take over performance mode, on or off, and whether the person wants things to move at all."""
        turned, self.perf = perf != self.perf, perf
        self.calm = not Gtk.Settings.get_default().get_property("gtk-enable-animations")
        self.set_paused(perf or self.calm)
        if turned:
            self._quicken()                             # for the dim, if it was a still already

    def set_paused(self, on: bool) -> None:
        """Hold a still, or play again. Performance mode dims it, and frames run on for that."""
        if on == self.paused:
            return
        self.paused = on
        self._update_labels()
        self._audio_state()
        if not on:
            self.kick.set()                             # the environment thread doesn't look while paused
        self._rate_changed()

    def _sig_reload(self) -> None:
        scene = self.reload()
        if self.paused or not self.ticking:     # there are no frames to ease over
            self._snap_colours()
        was = self.scene
        self._switch(scene)
        self._still(read_settings(STATE)["perf"])
        self._update_labels()
        self._redraw(at_once=self.scene != was)
        self._quicken()

    def _redraw(self, at_once: bool = False) -> None:
        """Show a new palette or scene.

        While the picture moves, its next frame does that. A still is drawn again at once for a new
        scene, else once a second at most. The signals can come 40 times a second, and each frame
        costs Hyprland a blur of the whole screen.
        """
        wait = self.redrawn + 1.0 - time.monotonic()
        if at_once or wait <= 0:
            if self.redraw_src:
                GLib.source_remove(self.redraw_src)
            self._draw_still()
        elif not self.redraw_src:
            self.redraw_src = GLib.timeout_add(max(1, round(wait * 1000)), self._draw_still)

    def _draw_still(self) -> bool:
        self.redraw_src = 0
        self.redrawn = time.monotonic()
        self.redraws += 1
        if not self.ticking:                    # while frames come, the next one shows it
            for a in self.areas:
                a.queue_render()
        self._quicken()
        return False

    def _sig_quit(self) -> bool:
        """Fade into the flat background, then end. A second signal ends it at once.

        A window that gets no frames, on a screen that is off, ends it 0.4 s after LEAVE_S.
        """
        if self.leaving is not None or not self.windows:
            self.quit()
            return False
        self.leaving = time.monotonic()
        for a in self.areas:
            a.queue_render()                            # GTK must draw a frame itself for the cover to lie on
        for win in self.windows:
            overlay = win.get_child()
            if not isinstance(overlay, Gtk.Overlay):
                continue
            win.add_tick_callback(self._leave_tick, self._cover(overlay, 0.0))
        GLib.timeout_add(int(LEAVE_S * 1000) + 400, self._left)
        return False

    def _cover(self, overlay: Gtk.Overlay, opacity: float) -> Gtk.Widget:
        """Lay the flat background over the picture, not over the tag, which fades in _dim_tag()."""
        cover = Gtk.Box()
        cover.add_css_class("wall-cover")
        cover.set_can_target(False)
        cover.set_opacity(opacity)
        overlay.add_overlay(cover)
        return cover

    def _come_tick(self, _win, _clock, area: WallArea, overlay, cover, begun: list[float]) -> bool:
        """Fade a new window in from the flat background, from its first picture on."""
        if area.drew is None and area.state != "failed":
            return GLib.SOURCE_CONTINUE
        if not begun:
            begun.append(time.monotonic())
        x = min(1.0, (time.monotonic() - begun[0]) / COME_S)
        area.covered = 1.0 - x * x * (3.0 - 2.0 * x)
        cover.set_opacity(area.covered)
        self._dim_tag(area)
        if x < 1.0:
            return GLib.SOURCE_CONTINUE
        overlay.remove_overlay(cover)
        return GLib.SOURCE_REMOVE

    def _leave_tick(self, _win, _clock, cover) -> bool:
        x = min(1.0, (time.monotonic() - self.leaving) / LEAVE_S)
        self.gone = x * x * (3.0 - 2.0 * x)         # eased at both ends
        cover.set_opacity(self.gone)
        for a in self.areas:
            self._dim_tag(a)
        if x >= 1.0:
            GLib.idle_add(self._left)
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _left(self) -> bool:
        if not self.left:
            self.left = True
            self.quit()
        return False

    def quit(self) -> None:  # noqa: D401
        self.audio.close()
        if self.reel is not None:
            self.reel.save()
        if self.media is not None:
            self.media.close()                          # ends its decoder
        drop_pid("wall", *([RUN / "wall.sock"] if self.ctl is not None else []))
        super().quit()


def main() -> None:
    ap = argparse.ArgumentParser(description="digitalis live wallpaper")
    ap.add_argument("--window", action="store_true", help="normal window instead of a wallpaper layer")
    ap.add_argument("--snapshot", help="render one frame to this PNG and exit")
    ap.add_argument("--size", default="1280x800")
    ap.add_argument("--time", type=float, default=None, help="start time (s) for deterministic frames")
    ap.add_argument("--mode", help="palette mode (default: current)")
    ap.add_argument("--scene", help="default: state.json 'wall'")
    ap.add_argument("--item", help="a feed, mesh, reel or scene item as JSON (tests, snapshots): state.json aside")
    ap.add_argument("--fps", type=float, default=30)
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--no-tag", action="store_true", help="hide the corner telemetry tag")
    ap.add_argument("--render", help="render --frames frames of --item (or --scene) side by side into this PNG, "
                    "with no window, and exit (thumbnails, tests)")
    ap.add_argument("--render-batch", help="a JSON list of render jobs ({item, out, size, frames, fps, mode, time}): "
                    "one GL start for all")
    ap.add_argument("--frames", type=int, default=1, help="--render: frames in the sheet")
    ap.add_argument("--px", type=float, default=None, help="--render: screen px per logical px (default: as "
                    "the screen, scaled to --size)")
    ap.add_argument("--fake-audio", help="--render: music for the frames: kicks (a kick every 0.5 s), song or levels")
    ap.add_argument("--compile-looks", action="store_true",
                    help="compile and link every look, pass and transition, then exit (1 if any failed)")
    ap.add_argument("--compile-own", action="store_true",
                    help="compile the user's own effects, layers and scenes, and print a line of JSON for each")
    args = ap.parse_args()
    if args.scene and args.scene not in SCENES and not labels.wall_id(args.scene):
        ap.error(f"There's no scene called {args.scene!r}.")
    if args.compile_own:
        import headless
        sys.exit(headless.compile_own())
    if args.compile_looks:
        import headless
        sys.exit(headless.compile_looks())
    if args.render or args.render_batch:
        import headless
        sys.exit(headless.render(args, WallApp))
    WallApp(args).run([])


if __name__ == "__main__":
    main()
