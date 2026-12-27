#!/usr/bin/python3
"""Screenshots and recordings: the capture toolbar over a frozen picture of the screens.

It starts with the session and stays, so that the overlay opens within a few frames. The screens are
frozen before it shows, so a capture is what was on them when the key was pressed.

This file is the overlay. frames.py freezes the screens, marks.py draws on them, record.py records,
files.py saves captures.

`digitalis shot` sends the words in common/protocol.py to snap.sock.
SIGUSR2 reads the colours again. SIGTERM finishes a recording, then exits.
If snap dies, its recorder finishes the file. The next snap takes over a recorder that still runs.

For the user: docs/guides/capture.md
"""
from __future__ import annotations

import ctypes
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

LAYER_LIB = _env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, Gio, GLib, Gsk, Gtk  # noqa: E402

from common import pixels  # noqa: E402
from common.hypr import get as hj  # noqa: E402
from common import modal, motion, procs  # noqa: E402
from common.keep import keep  # noqa: E402
from common.paint import rect, rgba  # noqa: E402
from common.apps import app_name  # noqa: E402
from common import resident, sheets, words  # noqa: E402
from common.current import CURRENT, colours  # noqa: E402
from common.protocol import BAR_REC  # noqa: E402
from files import Line, clear_cards, crop, notify, save_shot  # noqa: E402
from frames import Frame, Settle, cards_gone, gdk_monitor, grab, no_effect, rec_geom, screen_sizes, unlocked, visible_windows  # noqa: E402
from record import (SETTINGS, Adopted, Recorder, backends, find_tools, look_for, no_recorder, options, save_setting, settings)  # noqa: E402

LayerShell = _env.layer_shell()

RUN = _env.runtime_dir()                # never a guessable name in /tmp
SOCK = RUN / "snap.sock"
NS = "digitalis-snap"
REC_MARK = RUN / "recording"            # read by config/hypr/scripts/rec.sh; see rec_mark()
BAR_SIGNAL = signal.SIGRTMIN + BAR_REC
BAR_RESCAN = 2.0                          # s between searches of /proc for a bar that isn't there

# Nerd Font (Material Design) glyphs
G = {"area": "\U000f0489", "screen": "\U000f0379", "window": "\U000f0614", "shot": "\U000f0100",
     "rec": "\U000f0567", "pointer": "\U000f01bf",
     "arrow": "\U000f09c6", "box": "\U000f0763", "text": "\U000f0284", "hide": "\U000f0209", "undo": "\U000f054c"}
AREAS = (("area", "SELECTION", "S"), ("screen", "SCREEN", "C"), ("window", "WINDOW", "W"))
KINDS = (("shot", "Screenshot"), ("rec", "Recording"))
TOOLS = (("arrow", "Draw an arrow", "A"), ("box", "Draw a box", "B"), ("text", "Write", "T"), ("hide", "Black something out", "H"))
SOUND = {"off": ("SILENT", "Record without sound"), "computer": ("SOUND", "Record what the computer plays"),
         "microphone": ("MIC", "Record the microphone")}
NO_SCREEN = "No screen was found. digitalis display lists the ones Hyprland knows."
NO_GRIM = "grim isn't installed, and it takes the picture.\nsudo apt install grim adds it."
NOTHING = {"shot": "No screenshot", "rec": "No recording"}       # titles of the notifications for a failure
DIM = 0.58            # opacity of the background colour outside the capture
FADE_IN, FADE_OUT = 0.15, 0.10
BAR_RISE = 10         # px the toolbar rises while it fades in
BAR_MARGIN = 40
BAR_SIDE = 12         # px that stay free beside the toolbar on a narrow screen
NARROW = 830          # logical px: narrower screens get a small toolbar
GRAB = 9              # logical px on each side of an edge that grab it
LENS, LENS_ZOOM = 21, 6                   # the magnifier: screen px across, and logical px for each
SLIP = 4              # px that a selection has at least; less is a click
M_MMAP_THRESHOLD = -3                     # mallopt's parameter (glibc's malloc.h)


# ─────────────────────────────────────────────────────────────── plumbing
def red(col: dict) -> tuple:
    c = rgba(col.get("record") or "#ea3d38")
    return c.red, c.green, c.blue


def go_hint(kind: str, area: str, target, can_record: bool) -> tuple[str, bool]:
    """Return the toolbar's word for Enter, and whether Enter does anything now."""
    if kind == "rec" and not can_record:
        return "NO RECORDER", False
    if target is None:
        return ("SELECT", True) if area == "area" else ("NO WINDOW HERE", False)
    return ("CAPTURE" if kind == "shot" else "RECORD"), True


# ─────────────────────────────────────────────────────────────── widgets
class Canvas(Gtk.Widget):
    """The frozen picture, the dim around the capture, its outline and its handles.

    It draws render nodes only, so that a drag repaints at the screen's refresh rate.
    """

    def __init__(self, view: "MonView"):
        super().__init__()
        self.view = view
        self.set_hexpand(True)
        self.set_vexpand(True)

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        self.view.app.draw(self.view, s, self.get_width(), self.get_height())


class MonView:
    """The full-screen layer surface of one screen. Make one only if Snap.layer is true."""

    def __init__(self, app: "Snap", name: str):
        self.app, self.name, self.frame = app, name, None
        win = Gtk.Window(application=app)
        win.add_css_class("snap")
        win.set_decorated(False)
        LayerShell.init_for_window(win)
        LayerShell.set_namespace(win, NS)
        LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
        for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
            LayerShell.set_anchor(win, edge, True)
        LayerShell.set_exclusive_zone(win, -1)          # covers the bar too
        # close: a menu or the console over it, or Super+Ctrl+Escape, cancels the capture as Esc
        # does. front=False: the frozen picture stays valid whatever changes under it.
        modal.keyboard(win, LayerShell.KeyboardMode.NONE, close=app.close, front=False)
        self.canvas = Canvas(self)
        self.ov = Gtk.Overlay()
        self.ov.set_child(self.canvas)
        self.fixed = Gtk.Fixed()
        self.fixed.set_can_target(False)
        self.size = Gtk.Label(css_classes=["snap-size"])
        self.fixed.put(self.size, 0, 0)
        self.ov.add_overlay(self.fixed)
        win.set_child(self.ov)
        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", lambda g, x, y: app.drag_begin(self, x, y))
        drag.connect("drag-update", lambda g, dx, dy: app.drag_update(self, dx, dy))
        drag.connect("drag-end", lambda g, dx, dy: app.drag_end(self))
        self.canvas.add_controller(drag)
        click = Gtk.GestureClick(button=1)
        click.connect("pressed", lambda g, n, x, y: app.click(self, n, x, y))
        self.canvas.add_controller(click)
        cancel = Gtk.GestureClick(button=3)
        cancel.connect("pressed", lambda *_: app.back())
        self.canvas.add_controller(cancel)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda c, x, y: app.motion(self, x, y))
        self.canvas.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)    # before a toolbar button sees Enter / Space
        keys.connect("key-pressed", app.key)
        win.add_controller(keys)
        self.keys = keys
        win.connect("notify::is-active", lambda w, _p: None if w.is_active() else app.unfocused())
        self.win = win
        self.cursor = None

    def set_cursor(self, name: str) -> None:
        if name != self.cursor:
            self.cursor = name
            self.canvas.set_cursor_from_name(name)

    def show(self, f: Frame) -> None:
        """Show the surface on f's screen.

        Bind it to that monitor each time. A screen that is unplugged and plugged in again is a new
        GdkMonitor, and a surface bound to the first one can appear on any screen. It costs little
        while the surface is unmapped.
        """
        self.frame = f
        if self.win.get_opacity() < 1.0:           # drawn at the start and not hidden yet: see Snap.warm()
            self.win.set_visible(False)
            self.win.set_opacity(1.0)
            self.win.set_can_target(True)
        LayerShell.set_monitor(self.win, f.gm)
        # The surface of every screen holds the keyboard. While one does, Hyprland gives the pointer
        # only to surfaces that hold it, so nothing could be dragged or picked on another screen.
        # covers=True keeps the border of the window behind lit. Otherwise it would light up again
        # over 300 ms as the overlay goes, also in the first frames of a recording.
        modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE, covers=True)
        self.canvas.queue_draw()
        self.win.set_visible(True)

    def hide(self) -> None:
        self.win.set_visible(False)
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)


def label(text: str, cls: str) -> Gtk.Label:
    return Gtk.Label(label=text, css_classes=[cls])


def hbox(cls: str | None = None, spacing: int = 0) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)
    if cls:
        for c in cls.split():
            b.add_css_class(c)
    return b


# ─────────────────────────────────────────────────────────────── the app
class Snap(Gtk.Application):
    def __init__(self, first: str | None):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.first = first
        self.views: dict[str, MonView] = {}
        self.frames: list[Frame] = []
        self.shown = False
        self.kind, self.area = "shot", "area"
        self.pointer = {"shot": False, "rec": True}
        self.sel: list | None = None          # [screen, x, y, w, h] in its pixels; kept when closed
        self.screen_pick, self.screen_locked = None, False
        self.windows: list[dict] = []
        self.win_pick, self.win_locked = None, False
        self.drag: dict | None = None
        self.tool: str | None = None          # one of TOOLS: a press draws instead of selecting
        self.marks: list = []                 # marks.Mark, oldest first
        self.typing = None                    # the text mark that takes the keys
        self.im: Gtk.IMContext | None = None  # while typing: dead keys and input methods work
        self.lens: tuple | None = None        # (screen, x, y) in its pixels, while an edge is dragged
        self.fade, self.anim = 0.0, None
        self.tick_w, self.tick_id = None, 0
        self.can_hide = False
        self.can_record = True                # a recorder is installed; set by sync()
        self.bar_view: MonView | None = None
        self.lit: set[str] = set()            # the screens that show the outline
        self.col: dict = {}
        self.cfg: dict = {}                   # snap.json, read at each opening
        self.tools: dict = {}                 # from find_tools()
        self.tools_t = 0.0
        self.layer = False
        self.css = Gtk.CssProvider()
        self.css_mtime = 0.0
        self.rec = Recorder(self)
        self.rec_t0 = 0.0
        self.chip_timer = 0
        self.steady = resident.Steady()       # holds the fades off in restyle()
        self.bar_pids: list[int] = []
        self.bar_scan_t = 0.0
        self.bar_top = False                  # the toolbar is at the top; see place_bar()
        self.settle: Settle | None = None
        self.waiting = 0                      # the timer of a capture that has to wait; see soon()
        self.asked: str | None = None         # the overlay's "shot" or "rec"; None without overlay
        self.freezing: dict | None = None     # the opening whose screens are being frozen
        self.shots = 0                        # captures without overlay so far; see instant_io()
        self.locks = 0                        # locks so far; see wanted()
        # Two lines, so that a picture isn't late because another is being saved.
        self.take, self.save = Line("snap-take"), Line("snap-save")
        self.connect("activate", self.build)

    # setup --------------------------------------------------------------------
    def load_css(self, force: bool = False) -> None:
        p = CURRENT / "snap.css"
        try:
            m = p.stat().st_mtime
            if (force or m != self.css_mtime) and sheets.load(self.css, p):
                self.css_mtime = m
        except OSError:
            pass

    def restyle(self) -> None:
        """Take the mode's new colours, on SIGUSR2. While closed, do nothing: opening reads them.

        The toolbar (snap.css) and the drawing (palette.json) change at once, without fades.
        """
        if not self.frames:
            return
        with self.steady:
            self.col = colours()
            for v in self.views.values():
                v.canvas.queue_draw()
            self.load_css()

    def build(self, _app) -> None:
        self.hold()
        _env.steady_icons()
        _env.panel_theme()                   # its colours are in snap.css
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.load_css(True)
        self.col = colours()
        self.cfg = settings()
        self.tools, self.tools_t = find_tools(), time.monotonic()
        # Without layer surfaces the overlay would be tiled windows that hold the keyboard. open()
        # then refuses and says why. Captures without the overlay still work.
        self.layer = bool(LAYER_LIB and LayerShell is not None and LayerShell.is_supported())
        if not self.layer:
            print("snap: no layer surfaces here (gtk4-layer-shell missing, or the compositor lacks "
                  "wlr-layer-shell): the overlay is off; `digitalis shot screen|window` still work",
                  file=sys.stderr, flush=True)
        self.bar = self.build_bar()
        self.screens = Gdk.Display.get_default().get_monitors()       # keep it: its signals end with the object
        self.screens.connect("items-changed", self.screens_changed)
        self.settle = Settle(lambda: GLib.idle_add(self.early_escape))
        self.settle.start()
        RUN.mkdir(parents=True, exist_ok=True)
        was_recording = self.adopt()
        self.watch_lock()
        resident.on_signal(signal.SIGUSR2, self.restyle, stay=True)
        resident.on_signal(signal.SIGTERM, self.shutdown_soon)
        resident.on_signal(signal.SIGINT, self.shutdown_soon)
        resident.write_pid("snap")
        words.serve(SOCK, self.command)
        if was_recording and self.first and self.first.startswith("toggle"):
            self.rec.stop()                      # the key was pressed to end that recording
        elif self.first:
            GLib.idle_add(lambda: (self.command(self.first.split()), False)[1])
        elif self.layer:
            GLib.idle_add(lambda: (self.warm(), False)[1])

    def warm(self) -> None:
        """Draw the toolbar once at the start, so that the first opening is as fast as the next.

        GTK's first frame costs about 0.2 s, for the surface, the renderer, the styles and the
        fonts. The surface is unseen (resident.UNSEEN), doesn't hold the keyboard and goes after two
        frames.
        """
        if self.shown or self.views:
            return
        mons = [m for m in (hj("monitors") or []) if not m.get("disabled")]
        m = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
        gm = gdk_monitor(m["name"]) if m else None
        if gm is None:
            return
        v = self.views[m["name"]] = MonView(self, m["name"])
        v.ov.add_overlay(self.bar)
        self.bar_view = v
        LayerShell.set_monitor(v.win, gm)
        v.win.set_opacity(resident.UNSEEN)
        v.win.set_can_target(False)
        v.win.present()
        clock, state = v.win.get_frame_clock(), {"frames": 0, "id": 0}

        def done() -> bool:
            if state["id"]:
                clock.disconnect(state["id"])
                state["id"] = 0
            if v.win.get_opacity() < 1.0:       # not taken over by an opening: see MonView.show()
                v.win.set_visible(False)
                v.win.set_opacity(1.0)
                v.win.set_can_target(True)
            return False

        def painted(_clock) -> None:
            state["frames"] += 1
            if state["frames"] >= 2:
                done()
        if clock is not None:
            state["id"] = clock.connect("after-paint", painted)
        GLib.timeout_add(600, done)             # in case no frame is drawn

    def adopt(self) -> bool:
        """Take over the recorder in REC_MARK, left by a snap that died. Return whether there was one.

        That recorder got the signal to finish. It can still be writing, or its reaper was killed: the
        bar then shows it, and it can be stopped as usual. Or it has finished, and nobody has said so.
        """
        try:
            first, second = (REC_MARK.read_text().splitlines() + ["", ""])[:2]
            state, t0 = first.split()[:2]
            info = json.loads(second)
            pid, start = int(info["pid"]), str(info["start"])
            t0 = float(t0)
        except (OSError, ValueError, KeyError, TypeError):
            self.rec_mark(None)
            return False
        out = Path(info["out"]) if info.get("out") else None
        there = bool(start) and procs.born(pid) == start
        self.rec.adopt(Adopted(pid, start) if there else None, out, str(info.get("label") or "recorder"), t0, state == "stopping")
        return True

    def watch_lock(self) -> None:
        """End a recording and close the overlay when the screen locks.

        Otherwise the lock screen would be in the recording, and the overlay would still be there
        after the unlock. logind sends Lock for `loginctl lock-session`, and widgets/lock sets
        LockedHint. hyprlock tells logind nothing: for the overlay, see unfocused().
        """
        def on_signal(_conn, _sender, _path, iface, member, params) -> None:
            if member == "PropertiesChanged":
                changed = params.unpack()[1]
                if not changed.get("LockedHint"):
                    return
            self.locking()

        def got_session(bus, res) -> None:
            try:
                (path,) = bus.call_finish(res).unpack()
            except GLib.Error as e:
                print(f"snap: no logind session to watch ({e.message})", file=sys.stderr, flush=True)
                return
            for iface, member in (("org.freedesktop.login1.Session", "Lock"),
                                  ("org.freedesktop.DBus.Properties", "PropertiesChanged")):
                bus.signal_subscribe("org.freedesktop.login1", iface, member, path, None,
                                     Gio.DBusSignalFlags.NONE, on_signal)
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as e:
            print(f"snap: no system bus ({e.message})", file=sys.stderr, flush=True)
            return
        self.system_bus = bus                    # the subscriptions last as long as it does
        bus.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager", "GetSession",
                 GLib.Variant("(s)", (os.environ.get("XDG_SESSION_ID") or "auto",)), GLib.VariantType("(o)"),
                 Gio.DBusCallFlags.NONE, 5000, None, got_session)

    def locking(self) -> None:
        self.locks += 1
        self.freezing = None
        if self.waiting:                         # see soon()
            GLib.source_remove(self.waiting)
            self.waiting = 0
        if self.rec.active():
            print("snap: the screen locks: the recording ends", file=sys.stderr, flush=True)
            self.rec.stop("It ended as the screen locked.")
        if any(v.win.get_visible() for v in self.views.values()):
            self.unmap()

    def unfocused(self) -> None:
        """Look for a lock, because the overlay lost the keyboard. hyprlock doesn't tell logind."""
        def look() -> None:
            if (hj("locked") or {}).get("locked"):
                GLib.idle_add(self.locking)
        if self.shown:
            self.take.put(look)

    def screens_changed(self, *_a) -> None:
        """Close the overlay, or end the recording, if its screen was unplugged.

        gtk4-layer-shell would move the frozen picture to another screen.
        """
        if any(gdk_monitor(f.name) is None for f in self.frames):
            self.unmap()
        if self.rec.output and gdk_monitor(self.rec.output) is None:
            self.rec.screen_gone()

    def refresh_tools(self) -> None:
        """Look for the capture programs again, at most once a minute, after saving pictures."""
        if time.monotonic() - self.tools_t < 60:
            return
        self.tools_t = time.monotonic()

        def look() -> None:
            tools = find_tools()
            GLib.idle_add(lambda: (setattr(self, "tools", tools), False)[1])
        self.save.put(look)

    def build_bar(self) -> Gtk.Box:
        bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["snap-bar"])
        # A height in whole device pixels keeps the top edge sharp: see common/pixels.py.
        bar.set_layout_manager(pixels.Whole(orientation=Gtk.Orientation.VERTICAL))
        bar.set_halign(Gtk.Align.START)          # place_bar() centres it
        bar.set_valign(Gtk.Align.END)
        bar.set_margin_bottom(BAR_MARGIN)
        bar.set_margin_end(BAR_SIDE)
        head = hbox("snap-head")
        self.tab = label("SCREENSHOT", "snap-tab")
        head.append(self.tab)
        hints = hbox("snap-hints", 5)
        hints.set_hexpand(True)
        hints.set_halign(Gtk.Align.END)
        for w in (label("ENTER", "snap-key"), label("CAPTURE", "snap-hint")):
            w.set_valign(Gtk.Align.CENTER)
            hints.append(w)
        self.hint_key, self.hint_go = hints.get_first_child(), hints.get_last_child()
        head.append(hints)
        # The hint for Esc is also the cancel button.
        x = Gtk.Button(css_classes=["snap-x"], tooltip_text="Cancel (Esc or right click)")
        esc = hbox(None, 5)
        self.hint_esc = label("CANCEL", "snap-hint")
        for w in (label("ESC", "snap-key"), self.hint_esc):
            w.set_valign(Gtk.Align.CENTER)
            esc.append(w)
        x.set_child(esc)
        x.set_valign(Gtk.Align.CENTER)
        x.connect("clicked", lambda *_: self.back())
        head.append(x)
        bar.append(head)

        body = Gtk.CenterBox(css_classes=["snap-body"])
        areas = hbox("snap-seg")
        self.area_btn, self.area_word = {}, []
        for key, word, k in AREAS:
            b = Gtk.Button(css_classes=["snap-area"], tooltip_text=f"{word.title()} ({k})")
            inner = hbox(None, 6)                # the glyph overhangs: see .snap-glyph in snap.css
            inner.append(label(G[key], "snap-glyph"))
            self.area_word.append(label(word, "snap-word"))
            inner.append(self.area_word[-1])
            b.set_child(inner)
            resident.name_it(b, word.title())
            b.connect("clicked", lambda _b, a=key: self.set_area(a))
            areas.append(b)
            self.area_btn[key] = b
        areas.set_valign(Gtk.Align.CENTER)
        body.set_start_widget(areas)
        self.shoot = Gtk.Button(css_classes=["snap-shoot"], tooltip_text="Capture (Enter)")
        dot = Gtk.Box(css_classes=["snap-shoot-dot"])
        dot.set_halign(Gtk.Align.CENTER)
        dot.set_valign(Gtk.Align.CENTER)
        self.shoot.set_child(dot)
        self.shoot.set_valign(Gtk.Align.CENTER)
        self.shoot.connect("clicked", lambda *_: self.capture())
        body.set_center_widget(self.shoot)
        right = hbox(None, 10)
        self.tools_box = hbox("snap-seg")
        self.tool_btn = {}
        for key, name, k in (*TOOLS, ("undo", "Undo", "Ctrl+Z")):
            b = Gtk.Button(label=G[key], css_classes=["snap-kind"], tooltip_text=f"{name} ({k})")
            resident.name_it(b, name)
            b.connect("clicked", lambda _b, t=key: self.undo() if t == "undo" else self.set_tool(t))
            self.tools_box.append(b)
            self.tool_btn[key] = b
        right.append(self.tools_box)
        self.snd = Gtk.Button(css_classes=["snap-tog", "word", "sound"])
        self.snd.set_child(label("", ""))
        self.snd.connect("clicked", lambda *_: self.next_sound())
        right.append(self.snd)
        self.ptr = Gtk.Button(label=G["pointer"], css_classes=["snap-tog"], tooltip_text="Show pointer (P)")
        resident.name_it(self.ptr, "Show pointer")
        self.ptr.connect("clicked", lambda *_: self.toggle_pointer())
        right.append(self.ptr)
        self.gpu = Gtk.Button(label="GPU", css_classes=["snap-tog", "word"])      # no glyph says GPU
        resident.name_it(self.gpu, "Record on the GPU")
        self.gpu.connect("clicked", lambda *_: self.toggle_gpu())
        right.append(self.gpu)
        kinds = hbox("snap-seg")
        self.kind_btn = {}
        for key, name in KINDS:
            b = Gtk.Button(label=G[key], css_classes=["snap-kind"])
            resident.name_it(b, name)
            b.connect("clicked", lambda _b, k=key: self.set_kind(k))
            kinds.append(b)
            self.kind_btn[key] = b
        right.append(kinds)
        right.set_valign(Gtk.Align.CENTER)
        body.set_end_widget(right)
        bar.append(body)
        return bar

    # ipc ------------------------------------------------------------------------
    def command(self, words: list[str], settled: bool = False) -> None:
        cmd = words[0] if words else "toggle"
        overlay, capture = cmd in ("toggle", "open"), cmd in ("toggle", "open", "screen", "window")
        kind = next((w for w in words[1:] if w in ("shot", "rec")), None)
        if self.waiting and capture:             # this key replaces the capture that waits
            GLib.source_remove(self.waiting)
            self.waiting = 0
            if cmd == "toggle" and self.asked is not None and kind in (None, self.asked):
                return                           # as on an open overlay, the same key closes it
        if self.freezing is not None and capture:     # the same while the screens are being frozen
            if overlay and kind not in (None, self.freezing["kind"]):
                self.freezing["kind"] = kind     # the picture being taken serves both kinds
                return
            if cmd == "open":
                return
            self.freezing = None
            if cmd == "toggle":
                return
        if capture:
            self.asked = (kind or "shot") if overlay else None
            self.shots += not overlay            # count it before any wait
        wait = self.settle.wait() if self.settle and capture and not settled else 0
        if wait > 0 and not self.shown and not self.rec.active():
            # Something still moves, and Hyprland already gives the place where it will stop.
            # Freeze it there: see Settle.
            self.soon(max(1, round(wait * 1000)), self.command, words, True)
            return
        if overlay:
            if self.rec.active():
                self.rec.stop()                  # the key that started a recording stops it
                return
            area = next((w for w in words[1:] if w in ("area", "screen", "window")), "area")
            if self.shown:
                if cmd == "toggle" and (kind in (None, self.kind)):
                    self.close()
                else:
                    self.set_kind(kind or self.kind)
                return
            if any(v.win.get_visible() for v in self.views.values()):     # still fading out
                self.unmap()
                self.soon(80, self.open, kind or "shot", area)
                return
            self.open(kind or "shot", area)
        elif cmd == "stop":
            self.rec.stop()
        elif cmd in ("screen", "window"):
            if not self.shown and any(v.win.get_visible() for v in self.views.values()):
                self.unmap()                     # still fading out: off the screen before grim looks
                self.soon(80, self.instant, cmd)
                return
            self.instant(cmd)
        elif cmd == "quit":
            self.shutdown_soon()

    def early_escape(self) -> bool:
        """Call off an opening that hasn't the keyboard yet: the window in front got this Esc."""
        self.freezing = None
        if self.shown and not any(v.win.is_active() for v in self.views.values()):
            self.close()
        if self.waiting and self.asked is not None:
            GLib.source_remove(self.waiting)
            self.waiting = 0
        return False

    def soon(self, ms: int, fn, *args) -> None:
        """Run a capture after a pause. Only one waits, as self.waiting. locking() cancels it."""
        def now() -> bool:
            self.waiting = 0
            fn(*args)
            return False
        self.waiting = GLib.timeout_add(ms, now)

    def shutdown_soon(self) -> None:
        self.rec.pending = False                 # don't start one that waits
        if self.rec.proc is not None:
            self.rec.on_exit = self.quit
            self.rec.stop()
            GLib.timeout_add(13000, lambda: (self.quit(), False)[1])
        else:
            self.quit()

    # open / close ---------------------------------------------------------------
    def open(self, kind: str, area: str) -> None:
        t0 = time.perf_counter()
        if not self.layer:
            notify("The capture toolbar can't open here", "The keys for the whole screen and for the window still work.", urgency="critical")
            return
        if modal.refused():                      # the password prompt has the keyboard
            return
        look_for(self.tools)
        if not self.tools.get("grim"):
            notify(NOTHING[kind], NO_GRIM, urgency="critical")
            return
        # Wait for grim and Hyprland on another thread. An output that doesn't answer takes up to
        # 4 s, and this thread has to hear of a lock and of the key that stops a recording.
        self.freezing = {"kind": kind, "area": area}
        self.take.put(self.freeze, self.freezing, screen_sizes(), t0)

    def freeze(self, asked: dict, sizes: dict, t0: float) -> None:
        """Freeze the screens and find their windows, for frozen(). Runs on self.take."""
        q: dict = {}                     # Hyprland's answers, fetched while grim captures
        frames, ok = [], False
        try:
            # Return at once. A key pressed right after the unlock must not find this one under way.
            if not unlocked():
                q["unlocked"] = False
                return
            q["monitors"] = [m for m in (hj("monitors") or []) if not m.get("disabled")]
            # GDK may not know an output yet that was plugged in just now. The overlay can't show on
            # it, so don't freeze it.
            frames = [Frame(m, sizes[m["name"]]) for m in q["monitors"] if m["name"] in sizes]

            def ask():
                for what in ("cursorpos", "clients", "activewindow"):
                    q[what] = hj(what)
            asker = threading.Thread(target=ask, daemon=True)
            asker.start()
            clear_cards()
            cards_gone(self.settle.escaped if self.settle else 0.0)
            with no_effect(frames):
                ok = bool(frames) and grab(frames)
            asker.join(2)
            # Ask after the picture too, so that none from a lock, or from before one, is kept.
            q["unlocked"] = unlocked()
        except Exception as e:  # noqa: BLE001  (frozen() tells the user)
            print("snap: freeze:", repr(e), file=sys.stderr, flush=True)
        finally:
            GLib.idle_add(self.frozen, asked, frames, ok, q, t0, priority=GLib.PRIORITY_DEFAULT)

    def frozen(self, asked: dict, frames: list, ok: bool, q: dict, t0: float) -> bool:
        """Show the frozen screens, unless the screen locked or the key was pressed again."""
        if asked is not self.freezing:
            return False
        self.freezing = None
        if q.get("unlocked") is False or modal.refused():     # a password prompt can have come up meanwhile
            return False
        if frames and not ok:
            notify(NOTHING[asked["kind"]], "The screen couldn't be read.", urgency="critical")
            return False
        for f in frames:
            f.gm = gdk_monitor(f.name)
        frames = [f for f in frames if f.gm is not None]      # unplugged meanwhile
        if not frames:
            notify(NOTHING[asked["kind"]], NO_SCREEN, urgency="critical")
            return False
        self.present(asked["kind"], asked["area"], frames, q, t0)
        return False

    def present(self, kind: str, area: str, frames: list, q: dict, t0: float) -> None:
        """Show the overlay on the frozen screens. `q` has Hyprland's answers from freeze()."""
        t1 = time.perf_counter()
        mons = q["monitors"]
        for f in frames:
            f.textures()
        self.load_css()
        self.col = colours()
        self.cfg = settings()
        cur = q.get("cursorpos") or {}
        cx, cy = cur.get("x", 0), cur.get("y", 0)
        self.frames = frames
        focused = next((m["name"] for m in mons if m.get("focused")), None)
        home = next((f for f in frames if f.contains(cx, cy)), next((f for f in frames if f.name == focused), frames[0]))
        self.windows = visible_windows(q.get("clients") or [], mons)
        act = (q.get("activewindow") or {}).get("address")
        self.win_pick = next((i for i, w in enumerate(self.windows) if w["addr"] == act), self.window_at(cx, cy))
        self.win_locked = False
        self.screen_pick, self.screen_locked = home.name, False
        if self.sel:
            f = self.frame(self.sel[0])
            if not f or self.sel[1] + self.sel[3] > f.pw or self.sel[2] + self.sel[4] > f.ph:
                self.sel = None
        self.kind, self.area = kind, area
        self.can_hide = self.hides_pointer()
        self.drag = self.lens = self.tool = None
        self.marks = []
        self.fade = 0.0
        names = {f.name for f in frames}
        for name, v in list(self.views.items()):
            if name not in names:                # unplugged
                if self.bar_view is v:
                    v.ov.remove_overlay(self.bar)
                    self.bar_view = None
                v.hide()
                v.win.destroy()
                del self.views[name]
        for f in frames:
            v = self.views.get(f.name)
            if v is None:
                v = self.views[f.name] = MonView(self, f.name)
            v.frame = f
        view = self.views[home.name]
        if self.bar_view is not view:
            if self.bar_view is not None:
                self.bar_view.ov.remove_overlay(self.bar)
            view.ov.add_overlay(self.bar)
            self.bar_view = view
        self.bar.set_opacity(0.0)
        self.bar.remove_css_class("faded")
        narrow = home.lw < NARROW                # an upright screen: the glyphs alone, or it wouldn't fit
        (self.bar.add_css_class if narrow else self.bar.remove_css_class)("narrow")
        for w in self.area_word:
            w.set_visible(not narrow)
        self.shown = True
        self.sync()
        # Show the toolbar's screen last: the last one gets the keyboard, and Tab walks the toolbar.
        for f in sorted(frames, key=lambda f: f is home):
            # Fade the size chips in too. A capture unmaps at once and leaves them opaque.
            self.views[f.name].fixed.set_opacity(0.0)
            self.views[f.name].show(f)
            self.views[f.name].set_cursor(self.cursor_for(None))
        self.animate(1.0, FADE_IN)
        print(f"snap: frozen in {(t1 - t0) * 1000:.0f} ms, shown in {(time.perf_counter() - t0) * 1000:.0f} ms",
              file=sys.stderr, flush=True)

    def close(self) -> None:
        if not self.shown:
            return
        self.shown = False
        self.drag = self.lens = None
        self.end_typing()
        # Release the keyboard now, not after the fade. Keys typed meanwhile would be lost, and the
        # shortcuts of Hyprland would do nothing.
        for v in self.views.values():
            modal.keyboard(v.win, LayerShell.KeyboardMode.NONE)
        self.animate(0.0, FADE_OUT, self.unmap)

    def unmap(self) -> None:
        """Hide the overlay and free the frozen pictures. See big_blocks_back() for their memory."""
        self.shown = False
        self.anim = None
        self.end_typing()
        self.marks, self.lens = [], None
        self.stop_tick()
        for v in self.views.values():
            v.hide()
            v.frame = None
        for f in self.frames:
            f.drop()
        self.frames = []
        self.refresh_tools()

    def animate(self, to: float, dur: float, done=None) -> None:
        self.anim = (time.monotonic(), self.fade, to, motion.length(dur), done)
        w = self.bar_view.canvas if self.bar_view else None
        if w is not None and self.tick_w is not w:
            self.stop_tick()
            self.tick_w, self.tick_id = w, w.add_tick_callback(keep(self.tick))

    def stop_tick(self) -> None:
        if self.tick_w is not None:
            self.tick_w.remove_tick_callback(self.tick_id)
        self.tick_w, self.tick_id = None, 0

    def tick(self, _w, _clock) -> bool:
        if self.anim is None:
            self.tick_w, self.tick_id = None, 0
            return GLib.SOURCE_REMOVE
        t0, a, b, dur, done = self.anim
        p = min(1.0, (time.monotonic() - t0) / dur) if dur else 1.0
        e = 1 - (1 - p) ** 3
        self.fade = a + (b - a) * e
        self.bar.set_opacity(self.fade)
        margin = round(BAR_MARGIN - BAR_RISE * (1 - self.fade))
        (self.bar.set_margin_top if self.bar_top else self.bar.set_margin_bottom)(margin)
        for v in self.views.values():
            v.fixed.set_opacity(self.fade)
            v.canvas.queue_draw()
        if p >= 1.0:
            self.anim = None
            self.tick_w, self.tick_id = None, 0
            if done:
                done()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    # model ------------------------------------------------------------------------
    def frame(self, name: str | None) -> Frame | None:
        return next((f for f in self.frames if f.name == name), None)

    def window_at(self, gx: float, gy: float) -> int | None:
        for i, w in enumerate(self.windows):
            x, y, ww, hh = w["rect"]
            if x <= gx < x + ww and y <= gy < y + hh:
                return i
        return None

    def window_px(self, i: int | None):
        """Return a window's (frame, x, y, w, h) on the screen with most of it, in px, or None."""
        if i is None or i >= len(self.windows):
            return None
        x, y, w, h = self.windows[i]["rect"]
        best, area = None, 0
        for f in self.frames:
            ix = min(x + w, f.x + f.lw) - max(x, f.x)
            iy = min(y + h, f.y + f.lh) - max(y, f.y)
            if ix > 0 and iy > 0 and ix * iy > area:
                best, area = f, ix * iy
        if best is None:
            return None
        k = best.k
        x0, y0 = max(0, round((x - best.x) * k)), max(0, round((y - best.y) * k))
        x1, y1 = min(best.pw, round((x + w - best.x) * k)), min(best.ph, round((y + h - best.y) * k))
        return best, x0, y0, x1 - x0, y1 - y0

    def target(self):
        """Return what a capture takes now: (frame, x, y, w, h) in that frame's pixels, or None."""
        if self.area == "area":
            if self.sel and self.sel[3] >= 2 and self.sel[4] >= 2:
                f = self.frame(self.sel[0])
                return (f, *self.sel[1:]) if f else None
            return None
        if self.area == "screen":
            f = self.frame(self.screen_pick)
            return (f, 0, 0, f.pw, f.ph) if f else None
        t = self.window_px(self.win_pick)
        return t if t and t[3] >= 2 and t[4] >= 2 else None

    def hole(self, f: Frame):
        """Return the undimmed part of this screen as (x, y, w, h, inside) in logical px, or None.

        `inside` puts the outline inside the rectangle, for a whole screen.
        """
        t = self.target()
        if not t or t[0] is not f:
            return None
        _, x, y, w, h = t
        k = f.k
        return x / k, y / k, w / k, h / k, self.area == "screen"

    # drawing ----------------------------------------------------------------------
    def draw(self, view: MonView, s: Gtk.Snapshot, W: int, H: int) -> None:
        f = view.frame
        if f is None or f.tex is None and f.tex_c is None or W <= 0:
            return
        full = rect(0, 0, W, H)
        tex = f.tex_c if (self.kind == "shot" and self.pointer["shot"] and f.tex_c) else (f.tex or f.tex_c)
        # A plain texture node of this size copies one image pixel to one device pixel. Not
        # append_scaled_texture(NEAREST): GTK filters it at the logical size and stretches the
        # result. At a scale of 1.25 that drops a fifth of the rows and columns and blurs the rest.
        s.append_texture(tex, full)
        a = self.fade
        if a <= 0.002:
            return
        c = self.col
        dim = rgba(c.get("bg"), DIM * a)
        hole = self.hole(f)
        if hole is None:
            s.append_color(dim, full)
            self.draw_marks(f, s, a)
            return
        x, y, w, h, inside = hole
        s.append_color(dim, rect(0, 0, W, y))
        s.append_color(dim, rect(0, y + h, W, H - y - h))
        s.append_color(dim, rect(0, y, x, h))
        s.append_color(dim, rect(x + w, y, W - x - w, h))
        self.draw_marks(f, s, a)
        px = 1 / f.k                                    # one device pixel
        t = 2 * px
        acc = rgba(c.get("primary"), a)
        if inside:
            for r in ((x, y, w, t), (x, y + h - t, w, t), (x, y + t, t, h - 2 * t), (x + w - t, y + t, t, h - 2 * t)):
                s.append_color(acc, rect(*r))
            return
        for r in ((x - t, y - t, w + 2 * t, t), (x - t, y + h, w + 2 * t, t), (x - t, y, t, h), (x + w, y, t, h)):
            s.append_color(acc, rect(*r))
        if self.area == "area":
            hs = 10 * px
            edge = rgba(c.get("bg"), a)
            for cx, cy in ((x - px, y - px), (x + w + px, y - px), (x - px, y + h + px), (x + w + px, y + h + px)):
                s.append_color(edge, rect(cx - hs / 2 - px, cy - hs / 2 - px, hs + 2 * px, hs + 2 * px))
                s.append_color(acc, rect(cx - hs / 2, cy - hs / 2, hs, hs))
            if self.lens and self.lens[0] == f.name:
                self.draw_lens(f, s, tex is f.tex_c, a)

    def draw_marks(self, f: Frame, s: Gtk.Snapshot, a: float) -> None:
        if self.kind != "shot":
            return                               # a film would not have them
        colour, font = red(self.col), self.font()
        for m in self.marks:
            if m.screen != f.name:
                continue
            if a < 1:
                s.push_opacity(a)
            for part in m.parts(font):
                cr = s.append_cairo(rect(*(v / f.k for v in part)))
                cr.scale(1 / f.k, 1 / f.k)
                m.draw(cr, colour, font, caret=m is self.typing)
            if a < 1:
                s.pop()

    def draw_lens(self, f: Frame, s: Gtk.Snapshot, pointer: bool, a: float) -> None:
        """Draw the pixels around the dragged corner, magnified, on its outer side."""
        _, px, py = self.lens
        n, k = LENS, f.k
        x0, y0 = max(0, min(f.pw - n, px - n // 2)), max(0, min(f.ph - n, py - n // 2))
        pix = f.pix_c if pointer else (f.pix or f.pix_c)
        tex = Gdk.MemoryTexture.new(n, n, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(crop(pix, f.pw * 3, x0, y0, n, n)), n * 3)
        z = round(LENS_ZOOM * k) / k             # whole device pixels for each
        side, gap, one = n * z, 20, 1 / k
        _, sx, sy, sw, sh = self.sel
        lx = px / k + gap if px * 2 >= 2 * sx + sw else px / k - gap - side
        ly = py / k + gap if py * 2 >= 2 * sy + sh else py / k - gap - side
        if not 4 <= lx <= f.lw - side - 4:
            lx = 2 * px / k - lx - side
        if not 4 <= ly <= f.lh - side - 4:
            ly = 2 * py / k - ly - side
        lx, ly = round(lx * k) / k, round(ly * k) / k
        s.append_color(rgba(self.col.get("border_strong"), a), rect(lx - one, ly - one, side + 2 * one, side + 2 * one))
        s.append_scaled_texture(tex, Gsk.ScalingFilter.NEAREST, rect(lx, ly, side, side))
        # The lines run along the pixel edges that the selection ends on.
        acc = rgba(self.col.get("primary"), a)
        s.append_color(acc, rect(lx + (px - x0) * z - one / 2, ly, one, side))
        s.append_color(acc, rect(lx, ly + (py - y0) * z - one / 2, side, one))

    def font(self) -> str:
        return self.col.get("ui")

    def redraw(self, light: bool = False) -> None:
        """Draw everything again and update the toolbar.

        light: For a drag, draw only the screens that the outline is on or has just left.
        """
        if not light:
            for v in self.views.values():
                v.canvas.queue_draw()
            self.sync()
            return
        t = self.target()
        on = {t[0].name} if t else set()
        for v in self.views.values():
            if v.name in on or v.name in self.lit:
                v.canvas.queue_draw()
                self.place_size(v, t)
        self.lit = on
        self.hint(t)
        self.shoot.set_sensitive(t is not None and (self.kind == "shot" or self.can_record))

    def plan(self, o: dict | None = None) -> list:
        """Return the recorders that a recording would try now."""
        return backends(self.tools, o or options(self.cfg), "", None, True, Path())

    def hides_pointer(self) -> bool:
        """Return whether the first recorder can leave the pointer out. wf-recorder can't."""
        first = self.plan()[:1]
        return bool(first) and "-cursor" in first[0][1]

    def sync(self) -> None:
        """Update the toolbar and the size chips from the state."""
        for key, b in self.area_btn.items():
            (b.add_css_class if key == self.area else b.remove_css_class)("on")
        for key, name in KINDS:
            b = self.kind_btn[key]
            (b.add_css_class if key == self.kind else b.remove_css_class)("on")
            b.set_tooltip_text(name if key == self.kind else f"{name} (V)")
        self.shoot.update_property([Gtk.AccessibleProperty.LABEL], ["Take screenshot" if self.kind == "shot" else "Start recording"])
        self.tab.set_label("SCREENSHOT" if self.kind == "shot" else "RECORD")
        (self.shoot.add_css_class if self.kind == "rec" else self.shoot.remove_css_class)("rec")
        t = self.target()
        o = options(self.cfg)
        plan = self.plan(o) if self.kind == "rec" else []
        self.can_record = bool(plan)
        self.hint(t)
        if self.kind == "rec" and not plan:
            # Say so here, before Enter, and not in a notification after it.
            self.shoot.set_sensitive(False)
            self.shoot.set_tooltip_text(no_recorder(o))
        else:
            self.shoot.set_sensitive(t is not None)
            self.shoot.set_tooltip_text("Capture (Enter)" if self.kind == "shot" else "Start recording (Enter)")
        if self.kind == "rec" and not self.can_hide:
            on, ok = True, False
        else:
            on, ok = self.pointer[self.kind], True
        (self.ptr.add_css_class if on else self.ptr.remove_css_class)("on")
        self.ptr.set_sensitive(ok)
        self.ptr.set_tooltip_text(("Hide pointer (P)" if on else "Show pointer (P)") if ok else
                                  ("This recorder always draws the pointer" if plan else "Nothing to record with"))
        self.tools_box.set_visible(self.kind == "shot")
        for key, name, k in TOOLS:
            b = self.tool_btn[key]
            (b.add_css_class if key == self.tool else b.remove_css_class)("on")
            b.set_sensitive(t is not None or key == self.tool)
            b.set_tooltip_text(f"{name} ({k})" if t else f"{name}: select something first")
        self.tool_btn["undo"].set_sensitive(bool(self.marks))
        self.snd.set_visible(self.kind == "rec")
        word, tip = SOUND[o["audio"]]
        self.snd.get_child().set_label(word)
        self.snd.set_tooltip_text(f"{tip}. Click to change (M)")
        resident.name_it(self.snd, tip)
        (self.snd.add_css_class if o["audio"] != "off" else self.snd.remove_css_class)("on")
        self.gpu.set_visible(self.kind == "rec")
        (self.gpu.add_css_class if o["gpu"] else self.gpu.remove_css_class)("on")
        if self.kind == "rec":
            self.gpu.set_tooltip_text(self.gpu_tip(o, plan))
        self.lit = {t[0].name} if t else set()
        for v in self.views.values():
            self.place_size(v, t)
        self.place_bar()

    def hint(self, t) -> None:
        """Show what Enter would do now. See go_hint()."""
        word, works = go_hint(self.kind, self.area, t, self.can_record)
        if self.typing:
            word, works = "DONE", True
        self.hint_esc.set_label("DISCARD" if self.typing else "BACK" if self.tool else "CANCEL")
        self.hint_go.set_label(word)
        self.hint_key.set_visible(works)

    def place_bar(self) -> None:
        """Put the toolbar at the bottom of its screen, or at the top if it would cover an edge.

        An edge or a handle of the selection under it couldn't be seen or clicked. Not called while
        a drag runs.
        """
        v, top = self.bar_view, False
        f = v.frame if v else None
        if f is not None:
            # Start on a whole device pixel. Plain centring can start between two, at a scale of
            # 1.25 for example, and then both side edges are blurred.
            n = pixels.step_for(f.k)
            bw = self.bar.measure(Gtk.Orientation.HORIZONTAL, -1)[1] - self.bar.get_margin_start() - BAR_SIDE
            bw = min(bw, f.lw - 2 * BAR_SIDE)
            self.bar.set_margin_start(int(f.lw - bw) // 2 // n * n)
        if self.area == "area" and f is not None and self.sel and self.sel[0] == f.name:
            bh = self.bar.measure(Gtk.Orientation.VERTICAL, bw + self.bar.get_margin_start() + BAR_SIDE)[1]
            x, y, w, h = (q / f.k for q in self.sel[1:])
            g = GRAB
            edges = ((x - g, y - g, w + 2 * g, 2 * g), (x - g, y + h - g, w + 2 * g, 2 * g),
                     (x - g, y - g, 2 * g, h + 2 * g), (x + w - g, y - g, 2 * g, h + 2 * g))
            bx = self.bar.get_margin_start()

            def over(by: float) -> bool:
                return any(ex < bx + bw and bx < ex + ew and ey < by + bh and by < ey + eh for ex, ey, ew, eh in edges)
            top = over(f.lh - BAR_MARGIN - bh) and not over(BAR_MARGIN)
        if top != self.bar_top:
            self.bar_top = top
            self.bar.set_valign(Gtk.Align.START if top else Gtk.Align.END)
            margin = self.bar.get_margin_bottom() if top else self.bar.get_margin_top()
            self.bar.set_margin_top(margin if top else 0)
            self.bar.set_margin_bottom(0 if top else margin)

    def gpu_tip(self, o: dict, plan: list) -> str:
        """Return the GPU button's tooltip: what a click does, or why the recorder is fixed."""
        if o["backend"]:
            return f'{SETTINGS.name} sets the recorder to "{o["backend"]}".'
        if o["gpu"]:
            return "Record on the CPU instead (G)"
        return "Record on the GPU (G)"

    def place_size(self, v: MonView, t) -> None:
        f = v.frame
        if f is None or not t or t[0] is not f:
            v.size.set_visible(False)
            return
        _, x, y, w, h = t
        if self.area == "screen":
            text = f"{f.name} · {w} × {h}"
        elif self.area == "window":
            name = app_name(self.windows[self.win_pick]["cls"])       # as the drag zones name it
            text = f"{name or 'window'} · {w} × {h}"
        else:
            text = f"{w} × {h}"
        v.size.set_label(text)
        v.size.set_visible(True)
        k = f.k
        n = pixels.step_for(k)                   # edges on whole device pixels, like the toolbar's
        v.size.set_size_request(-1, -1)
        cw = pixels.up(v.size.measure(Gtk.Orientation.HORIZONTAL, -1)[1], n)
        ch = pixels.up(v.size.measure(Gtk.Orientation.VERTICAL, -1)[1], n)
        v.size.set_size_request(cw, ch)
        lx, ly = x / k, y / k
        if self.area == "screen":
            px, py = 14, 14
        elif ly - ch - 8 >= 4:
            px, py = lx - 2 / k, ly - ch - 8
        else:
            px, py = lx + 8, ly + 8
        px = max(4, min(px, f.lw - cw - 4))
        v.fixed.move(v.size, px // n * n, py // n * n)

    # input ---------------------------------------------------------------------------
    def hit(self, f: Frame, x: float, y: float):
        """Return what a press here grabs of the selection.

        None starts a new one, "move" moves it, and (l, t, r, b) says which edges follow the
        pointer.
        """
        if not self.sel or self.sel[0] != f.name:
            return None
        k = f.k
        sx, sy, sw, sh = (v / k for v in self.sel[1:])
        if not (sx - GRAB <= x <= sx + sw + GRAB and sy - GRAB <= y <= sy + sh + GRAB):
            return None
        g = min(GRAB, sw / 3, sh / 3) if sw > 0 and sh > 0 else GRAB
        g = max(g, 4)
        l, r = abs(x - sx) <= g, abs(x - (sx + sw)) <= g
        t, b = abs(y - sy) <= g, abs(y - (sy + sh)) <= g
        if not (sx - g <= x <= sx + sw + g):
            t = b = False
        if not (sy - g <= y <= sy + sh + g):
            l = r = False
        if l or r or t or b:
            return (l, t, r, b)
        return "move" if sx <= x <= sx + sw and sy <= y <= sy + sh else None

    @staticmethod
    def cursor_for(h) -> str:
        if h is None:
            return "crosshair"
        if h == "move":
            return "move"
        l, t, r, b = h
        return {(1, 1, 0, 0): "nw-resize", (0, 1, 1, 0): "ne-resize", (1, 0, 0, 1): "sw-resize",
                (0, 0, 1, 1): "se-resize", (1, 0, 0, 0): "w-resize", (0, 0, 1, 0): "e-resize",
                (0, 1, 0, 0): "n-resize", (0, 0, 0, 1): "s-resize"}.get((int(l), int(t), int(r), int(b)), "crosshair")

    def motion(self, v: MonView, x: float, y: float) -> None:
        if not self.shown or v.frame is None:
            return
        f = v.frame
        if self.tool:
            v.set_cursor("text" if self.tool == "text" else "crosshair")
        elif self.area == "area":
            if not self.drag:
                v.set_cursor(self.cursor_for(self.hit(f, x, y)))
        elif self.area == "window":
            v.set_cursor("default")
            if not self.win_locked:
                i = self.window_at(f.x + x, f.y + y)
                if i is not None and i != self.win_pick:
                    self.win_pick = i
                    self.redraw()
        else:
            v.set_cursor("default")
            if not self.screen_locked and self.screen_pick != f.name:
                self.screen_pick = f.name
                self.redraw()

    def click(self, v: MonView, n: int, x: float, y: float) -> None:
        if not self.shown or v.frame is None or self.tool:
            return
        f = v.frame
        if self.area == "window":
            i = self.window_at(f.x + x, f.y + y)
            if i is not None:
                self.win_pick, self.win_locked = i, True
                self.redraw()
                if n == 2:
                    self.capture()
        elif self.area == "screen":
            self.screen_pick, self.screen_locked = f.name, True
            self.redraw()
            if n == 2:
                self.capture()
        elif n == 2 and self.hit(f, x, y) == "move":
            self.capture()

    def drag_begin(self, v: MonView, x: float, y: float) -> None:
        if self.shown and self.tool and v.frame is not None:
            self.start_mark(v.frame, x * v.frame.k, y * v.frame.k)
            return
        if not self.shown or self.area != "area" or v.frame is None:
            self.drag = None
            return
        f = v.frame
        h = self.hit(f, x, y)
        self.drag = {"f": f, "op": h, "x0": x * f.k, "y0": y * f.k, "moved": False, "was": self.sel,
                     "orig": list(self.sel[1:]) if self.sel and self.sel[0] == f.name else None}

    def drag_update(self, v: MonView, dx: float, dy: float) -> None:
        d = self.drag
        if not d or not self.shown:
            return
        if not d["moved"]:
            if abs(dx) + abs(dy) < 3:
                return
            d["moved"] = True
            if self.bar_view is v:
                self.bar.add_css_class("faded")
        f, k = d["f"], d["f"].k
        W, H = f.pw, f.ph
        ddx, ddy = dx * k, dy * k
        cl = lambda val, hi: max(0, min(hi, round(val)))  # noqa: E731
        op = d["op"]
        if op == "mark":
            self.marks[-1].x1, self.marks[-1].y1 = cl(d["x0"] + ddx, W), cl(d["y0"] + ddy, H)
            v.canvas.queue_draw()
            return
        if op is None:
            x0, y0 = cl(d["x0"], W), cl(d["y0"], H)
            x1, y1 = cl(d["x0"] + ddx, W), cl(d["y0"] + ddy, H)
            self.sel = [f.name, min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)]
        elif op == "move":
            ox, oy, ow, oh = d["orig"]
            self.sel = [f.name, cl(ox + ddx, W - ow), cl(oy + ddy, H - oh), ow, oh]
        else:
            l, t, r, b = op
            ox, oy, ow, oh = d["orig"]
            x0, y0, x1, y1 = ox, oy, ox + ow, oy + oh
            if l:
                x0 = cl(ox + ddx, W)
            if r:
                x1 = cl(ox + ow + ddx, W)
            if t:
                y0 = cl(oy + ddy, H)
            if b:
                y1 = cl(oy + oh + ddy, H)
            self.sel = [f.name, min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)]
        if op != "move":
            _, x, y, w, h = self.sel
            px, py = cl(d["x0"] + ddx, W), cl(d["y0"] + ddy, H)
            if op is not None:                   # an edge: the line it lies on, not where it was gripped
                px = (x if abs(px - x) < abs(px - x - w) else x + w) if op[0] or op[2] else px
                py = (y if abs(py - y) < abs(py - y - h) else y + h) if op[1] or op[3] else py
            self.lens = (f.name, px, py)
        self.redraw(light=True)

    def start_mark(self, f: Frame, x: float, y: float) -> None:
        """Begin what the tool draws at this place, in the screen's pixels."""
        from marks import Mark                   # cairo and Pango: not needed until somebody draws
        self.end_typing()
        self.marks.append(Mark(f.name, self.tool, x, y, x, y, f.k))
        if self.tool == "text":
            self.marks[-1].y0 -= 12 * f.k         # the line's middle is where the pointer is
            self.begin_typing()
        else:
            self.drag = {"f": f, "op": "mark", "x0": x, "y0": y, "moved": False, "was": self.sel, "orig": None}
        self.redraw()

    def begin_typing(self) -> None:
        m = self.typing = self.marks[-1]
        self.im = Gtk.IMMulticontext()

        def commit(_im, text: str) -> None:
            if self.typing is m:
                m.text += text
                self.redraw()
        self.im.connect("commit", commit)
        for v in self.views.values():
            v.keys.set_im_context(self.im)       # a click can move the keyboard to its screen
            if v.win.is_active():
                self.im.set_client_widget(v.canvas)
        self.im.focus_in()

    def end_typing(self, drop: bool = False) -> None:
        """Take the keys back from the text being typed. drop: throw it away, as if it is empty."""
        m, self.typing = self.typing, None
        if m is None:
            return
        for v in self.views.values():
            v.keys.set_im_context(None)
        self.im.set_client_widget(None)
        self.im = None
        if (drop or not m.text.strip()) and m in self.marks:
            self.marks.remove(m)

    def undo(self) -> None:
        if self.typing:
            self.end_typing(drop=True)
        elif self.marks and not self.drag:
            self.marks.pop()
        self.redraw()

    def set_tool(self, tool: str) -> None:
        """Take up a tool, or put it away if it is the one in use."""
        if not self.shown or self.kind != "shot" or (self.target() is None and tool != self.tool):
            return
        self.end_typing()
        self.tool = None if tool == self.tool else tool
        for v in self.views.values():
            v.set_cursor("text" if self.tool == "text" else "crosshair" if self.tool or self.area == "area" else "default")
        self.redraw()

    def back(self) -> None:
        """Do what Esc does: drop the text being typed, put the tool away, or close."""
        if self.typing:
            self.end_typing(drop=True)
            self.redraw()
        elif self.tool:
            self.set_tool(self.tool)
        else:
            self.close()

    def drag_end(self, v: MonView) -> None:
        d, self.drag = self.drag, None
        self.lens = None
        self.bar.remove_css_class("faded")
        if d and d["op"] == "mark":
            m = self.marks[-1] if self.marks else None
            if m and max(abs(m.x1 - m.x0), abs(m.y1 - m.y0)) < SLIP * m.k:
                self.marks.pop()                 # a click draws nothing
            if self.shown:
                self.redraw()
            return
        if d and d["moved"] and self.sel and min(self.sel[3:]) < SLIP:
            # A press that hardly moved is a click: restore the selection from before it. If one
            # this small were kept, the next press would drag its edge. Dragging an edge onto the
            # opposite one removes the selection.
            self.sel = d["was"] if d["op"] is None else None
            self.redraw()
        elif self.shown:
            self.redraw()
        if self.shown and v.frame is not None and self.area == "area" and not self.tool:
            ptr = v.canvas.get_native().get_surface()
            seat = Gdk.Display.get_default().get_default_seat()
            ok, px, py, _m = ptr.get_device_position(seat.get_pointer()) if ptr and seat else (False, 0, 0, 0)
            if ok:
                v.set_cursor(self.cursor_for(self.hit(v.frame, px, py)))

    @staticmethod
    def latin(keyval: int, code: int) -> int:
        """Return the key that the letter shortcuts use, as GTK's accelerators do.

        On a layout without Latin letters, such as Cyrillic, that is the letter that the first
        layout has on the same key. Hebrew has an apostrophe on W, so any sign is looked up, not only
        a letter. Keys such as Escape stay as they are.
        """
        kv = Gdk.keyval_to_lower(keyval)
        if kv > 0xff00 or Gdk.KEY_a <= kv <= Gdk.KEY_z:
            return kv
        ok, latin, *_ = Gdk.Display.get_default().translate_key(code, 0, 0)
        return Gdk.keyval_to_lower(latin) if ok and 0x20 < latin < 0x100 else kv

    def key(self, _c, keyval: int, code: int, state: Gdk.ModifierType) -> bool:
        if not self.shown:
            return False
        kv = self.latin(keyval, code)
        ctrl, m = state & Gdk.ModifierType.CONTROL_MASK, self.typing
        if kv == Gdk.KEY_Escape:
            self.back()
        elif ctrl and kv == Gdk.KEY_z:
            self.undo()
        elif ctrl and kv in (Gdk.KEY_c, Gdk.KEY_s):
            if self.kind == "shot":              # they never start a recording
                self.capture(keep=kv == Gdk.KEY_s)
        elif m:
            if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
                self.end_typing()
            elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
                m.text += "\n"
            elif kv == Gdk.KEY_BackSpace:
                m.text = m.text[:-1]
            self.redraw()
        elif ctrl and kv == Gdk.KEY_a:
            self.set_area("screen")
        elif ctrl and kv < 0xff00:
            return False                         # not the letter alone
        elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            word, works = go_hint(self.kind, self.area, self.target(), self.can_record)
            if works and word == "SELECT":
                self.start_sel()             # nothing selected yet
            else:
                self.capture()
        elif kv in (Gdk.KEY_s, Gdk.KEY_c, Gdk.KEY_w):
            self.set_area({Gdk.KEY_s: "area", Gdk.KEY_c: "screen", Gdk.KEY_w: "window"}[kv])
        elif kv == Gdk.KEY_v:
            self.set_kind("rec" if self.kind == "shot" else "shot")
        elif kv == Gdk.KEY_p:
            self.toggle_pointer()
        elif kv == Gdk.KEY_g and self.kind == "rec":
            self.toggle_gpu()
        elif kv == Gdk.KEY_m and self.kind == "rec":
            self.next_sound()
        elif self.kind == "shot" and (tool := next((t for t, _n, k in TOOLS if kv == ord(k.lower())), None)):
            self.set_tool(tool)
        elif kv in (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down) and self.area == "area":
            f = self.frame(self.sel[0]) if self.sel else None
            if f is None:
                self.start_sel()
                return True
            step = max(1, round(f.k)) * (10 if state & Gdk.ModifierType.SHIFT_MASK else 1)
            dx = {Gdk.KEY_Left: -step, Gdk.KEY_Right: step}.get(kv, 0)
            dy = {Gdk.KEY_Up: -step, Gdk.KEY_Down: step}.get(kv, 0)
            _, x, y, w, h = self.sel
            if state & Gdk.ModifierType.CONTROL_MASK:
                w, h = max(SLIP, min(f.pw - x, w + dx)), max(SLIP, min(f.ph - y, h + dy))
            else:
                x, y = max(0, min(f.pw - w, x + dx)), max(0, min(f.ph - h, y + dy))
            self.sel = [f.name, x, y, w, h]
            self.redraw()
        else:
            return False
        return True

    def start_sel(self) -> None:
        """Select the middle half of the screen under the pointer, to start from by keyboard."""
        f = self.frame(self.screen_pick) or (self.frames[0] if self.frames else None)
        if f is None or f.pw < 4 or f.ph < 4:
            return
        w, h = f.pw // 4 * 2, f.ph // 4 * 2
        self.sel = [f.name, (f.pw - w) // 2, (f.ph - h) // 2, w, h]
        self.redraw()

    def set_area(self, area: str) -> None:
        if not self.shown:
            return
        self.area = area
        self.end_typing()
        self.tool = None
        for v in self.views.values():
            v.set_cursor(self.cursor_for(None) if area == "area" else "default")
        self.redraw()

    def set_kind(self, kind: str) -> None:
        if kind != self.kind and self.tool:
            self.set_tool(self.tool)
        self.kind = kind
        self.redraw()

    def toggle_gpu(self) -> None:
        o = options(self.cfg)
        if o["backend"]:
            return                               # snap.json sets the recorder, as the tooltip says
        if not save_setting("encoder", "cpu" if o["gpu"] else "gpu"):
            notify("The CPU or GPU choice wasn't saved", f"{SETTINGS.name} couldn't be written.")
        self.cfg = settings()
        self.can_hide = self.hides_pointer()
        self.redraw()

    def next_sound(self) -> None:
        now = list(SOUND).index(options(self.cfg)["audio"])
        if not save_setting("audio", list(SOUND)[(now + 1) % len(SOUND)]):
            notify("The sound choice wasn't saved", f"{SETTINGS.name} couldn't be written.")
        self.cfg = settings()
        self.redraw()

    def toggle_pointer(self) -> None:
        if self.kind == "rec" and not self.can_hide:
            return
        self.pointer[self.kind] = not self.pointer[self.kind]
        self.redraw()

    # capture -------------------------------------------------------------------------
    def capture(self, keep: bool = True) -> None:
        """Take what is marked out. keep=False only copies a screenshot."""
        if not self.shown:
            return
        self.end_typing()
        t = self.target()
        if not t or (self.kind == "rec" and not self.can_record):
            return                               # the toolbar says why
        f, x, y, w, h = t
        if self.kind == "shot":
            pix = f.pix_c if (self.pointer["shot"] and f.pix_c) else (f.pix or f.pix_c)
            self.save.put(save_shot, self.wanted(), pix, f.pw, x, y, w, h, self.painter(f), keep)
        self.unmap()
        if self.kind == "rec":
            geom = None if self.area == "screen" else rec_geom(f, x, y, w, h)
            # If the first recorder can't leave the pointer out, show it with the later ones too, as
            # the toolbar said.
            cursor = self.pointer["rec"] or not self.can_hide
            name = f.name
            self.rec.pending = True
            # The overlay has to be off the screen before the recorder's first frame.
            GLib.timeout_add(150, lambda: (self.rec.start(name, geom, cursor), False)[1])

    def painter(self, f: Frame):
        """Return what puts this screen's marks on a picture of a part of it, or None without marks."""
        marks = [m for m in self.marks if m.screen == f.name]
        if not marks:
            return None
        from marks import paint
        colour, font = red(self.col), self.font()
        return lambda data, w, h, x, y: paint(data, w, h, x, y, marks, colour, font)

    def wanted(self):
        """Return a function that says later whether a picture asked for now may be taken or kept.

        It may not once the screen has locked. save_shot() calls it right before writing the file.
        """
        locks = self.locks
        return lambda: locks == self.locks and unlocked()

    def instant(self, what: str) -> None:
        """Capture the screen under the pointer, or the focused window, without the toolbar.

        An open overlay is on the screen just then, so take its frozen frames and close it. Asked
        again before the picture is taken, only the last request counts.
        """
        shown = self.frames if self.shown else []
        look_for(self.tools)
        if not shown and not self.tools.get("grim"):
            notify(NOTHING["shot"], NO_GRIM, urgency="critical")
            return
        self.end_typing()
        paints = {f.name: self.painter(f) for f in shown}
        self.take.put(self.instant_io, self.shots, self.wanted(), what, shown, self.pointer["shot"], screen_sizes(), paints)

    def instant_io(self, shot: int, wanted, what: str, shown: list, ptr: bool, sizes: dict,
                   paints: dict | None = None) -> None:
        """Take the picture for instant(). Runs on self.take, where it waits for grim and Hyprland.

        shown: The frozen frames of an open overlay, or an empty list. paints: painter() for each.
        """
        if shot != self.shots or not wanted():
            return
        mons = [m for m in (hj("monitors") or []) if not m.get("disabled")]
        if not mons:
            notify(NOTHING["shot"], NO_SCREEN, urgency="critical")
            return
        frames = shown or [Frame(m, sizes.get(m["name"])) for m in mons]
        aw: dict = {}
        if what == "window":
            aw = hj("activewindow") or {}
            # Focus can be on a hidden window: behind an empty scratchpad, or after a workspace
            # switch with the pointer on the bar. Its place shows another window, so don't capture
            # that.
            if not aw.get("address") or (not shown and aw["address"] not in
                                         {w["addr"] for w in visible_windows(hj("clients") or [], mons)}):
                notify("No window to capture", f"{'Press Esc, click one' if shown else 'Click one'}, then try again.")
                return
            name = next((m["name"] for m in mons if m.get("id") == aw.get("monitor")), None)
            f = next((f for f in frames if f.name == name), frames[0])
        else:
            cur = hj("cursorpos") or {}
            focused = next((m["name"] for m in mons if m.get("focused")), None)
            f = next((f for f in frames if f.contains(cur.get("x", 0), cur.get("y", 0))),
                     next((f for f in frames if f.name == focused), frames[0]))
        if not shown:
            clear_cards()
            cards_gone(self.settle.escaped if self.settle else 0.0)
            with no_effect([f]):
                ok = grab([f], plain=not ptr, pointer=ptr)
            if not ok:
                notify(NOTHING["shot"], "The screen couldn't be read.", urgency="critical")
                return
        pix = f.pix_c if (ptr and f.pix_c) else (f.pix or f.pix_c)
        x, y, w, h = 0, 0, f.pw, f.ph
        if what == "window":
            (ax, ay), (aw_, ah) = aw.get("at", (0, 0)), aw.get("size", (0, 0))
            k = f.k
            x, y = max(0, round((ax - f.x) * k)), max(0, round((ay - f.y) * k))
            w, h = min(f.pw, round((ax + aw_ - f.x) * k)) - x, min(f.ph, round((ay + ah - f.y) * k)) - y
            if w < 2 or h < 2:
                notify("That window is off the screen", "Bring it into view, then try again.")
                return
        if shot != self.shots:
            return                               # a later request replaces this one
        if shown:
            GLib.idle_add(lambda: (self.unmap() if self.frames is shown else None, False)[1])
        self.save.put(save_shot, wanted, pix, f.pw, x, y, w, h, (paints or {}).get(f.name))

    # recording indicator: in the bar ----------------------------------------------------
    # The bar shows it with config/hypr/scripts/rec.sh. A chip over the windows would cover their
    # buttons, and a recording of the whole screen would have it in the picture.
    def rec_mark(self, state: str | None) -> None:
        """Write REC_MARK, or remove it for None, and signal the bar.

        Line 1 is for the bar: "rec" or "stopping", then the start in epoch seconds, to the
        millisecond. Line 2 names the recorder's process, for adopt() in a later snap.
        """
        try:
            if state is None:
                REC_MARK.unlink(missing_ok=True)
            else:
                tmp = REC_MARK.with_suffix(".tmp")
                tmp.write_text(f"{state} {self.rec_t0:.3f}\n{self.rec.mark()}\n")
                tmp.replace(REC_MARK)
        except OSError:
            pass
        self.bar_tell()

    def bar_tell(self) -> None:
        """Signal the bar to read REC_MARK again.

        A search of /proc takes a few ms, so keep the PIDs and check each one every time. If no
        waybar was found, wait BAR_RESCAN before the next search.
        """
        self.bar_pids = [p for p in self.bar_pids if procs.name(p) == "waybar"]
        if not self.bar_pids and time.monotonic() >= self.bar_scan_t:
            self.bar_pids = [p for p in procs.mine() if procs.name(p) == "waybar"]
            if not self.bar_pids:
                self.bar_scan_t = time.monotonic() + BAR_RESCAN
        for pid in self.bar_pids:
            try:
                os.kill(pid, BAR_SIGNAL)
            except OSError:
                pass

    def chip_show(self, t0: float | None = None) -> None:
        """Show on the bar that a recording began. t0: its start in epoch seconds, None for now."""
        self.rec_t0 = t0 or time.time()
        self.rec_mark("rec")
        self.chip_next()

    def chip_next(self) -> None:
        """Signal the bar just after the recording's next whole second, so that it counts evenly."""
        if self.chip_timer:
            GLib.source_remove(self.chip_timer)
        el = max(0.0, time.time() - self.rec_t0)
        self.chip_timer = GLib.timeout_add(int((1 - el % 1) * 1000) + 3, self.chip_tick)

    def chip_tick(self) -> bool:
        self.chip_timer = 0
        if self.rec.proc is None:
            return False
        self.bar_tell()
        self.rec.watch_disk()
        self.chip_next()
        return False

    def chip_stopping(self) -> None:
        self.rec_mark("stopping")

    def chip_hide(self) -> None:
        if self.chip_timer:
            GLib.source_remove(self.chip_timer)
            self.chip_timer = 0
        self.rec_mark(None)

    def quit(self) -> None:  # noqa: D401
        resident.drop_pid("snap", SOCK)
        super().quit()


def big_blocks_back() -> None:
    """Take every block of 1 MiB or more from the system, and give it back as soon as it is freed.

    A capture takes a dozen buffers of about 12 MB. When glibc frees such a block, it raises its
    mmap threshold and takes the next ones from its heap, which shrinks only from the top. This
    process then keeps over 100 MB more after one screenshot. A fixed threshold turns that off.
    malloc_trim() after a capture gives back only what is free by then.
    """
    try:
        ctypes.CDLL(None).mallopt(M_MMAP_THRESHOLD, 1 << 20)
    except (OSError, AttributeError):          # not glibc
        pass


if __name__ == "__main__":
    big_blocks_back()
    # Worker threads give the interpreter back sooner. Drags then keep up with a 240 Hz screen.
    sys.setswitchinterval(0.001)
    first = sys.argv[sys.argv.index("--do") + 1] if "--do" in sys.argv[:-1] else None
    Snap(first).run([])
