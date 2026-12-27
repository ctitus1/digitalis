#!/usr/bin/python3
"""digitalis-osd: the card for volume, brightness, microphone, caps lock, keyboard layout, Do not disturb and Super+P.

It runs from login (`digitalis osd`), so that a key only has to draw. The keys
(config/hypr/scripts/hwkeys.sh) write one line each to RUN/osd.fifo, in the words of MESSAGES in
widgets/common/protocol.py. That is a FIFO because bash can write to one without starting a process.
A client in Python costs 40 ms.

- `vol`, `mic`, `light` and `dnd` only show: the sender has set it already.
- `brt` sets the panel's brightness here, through logind (brightness).
- `layout` goes to the next keyboard layout (next_layout).
- `disp` lists what a second screen can show, and applies the choice (display_key).

The style is osd.css with the colours of palette.json, which is watched. So the card follows the hue
slider too, whose preview renders the palette but few of the templates (load_style).

Signals: SIGUSR2 reads the palette and the style again, SIGTERM quits.
Set DIGITALIS_OSD_TRACE=1 to log when each line arrived and when its frame was drawn, in seconds of
CLOCK_MONOTONIC, as a test times a key.
"""
from __future__ import annotations

import fcntl
import json
import os
import queue
import signal
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402 - first: gtk4-layer-shell must load before GTK
from common import binds, dimmed, hypr  # noqa: E402
from common import hw  # noqa: E402
from common.keep import keep  # noqa: E402 - keeps a frame tick after an error in it

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
import cairo  # noqa: E402
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

from common import motion, resident, sheets  # noqa: E402
from common import pixels  # noqa: E402

LayerShell = _env.layer_shell()

HERE = Path(__file__).resolve().parent
HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
PALETTE = CONF / "digitalis" / "current" / "palette.json"
RUN = _env.runtime_dir()
FIFO = RUN / "osd.fifo"
DIGITALIS = HERE.parent.parent / "bin" / "dg"      # bin/digitalis, from its bytecode cache
NS = "digitalis-osd"

STAY = 1.4             # seconds on the screen after the last press
FADE_IN = 0.07         # it begins at IN_FROM, so that its first frame can be read
IN_FROM = 0.4
FADE_OUT = 0.15
SEGMENTS = 20          # one for 5 %, which is a press of a volume key
PITCH, GAP = 12, 3     # px from one segment to the next, and between two
METER_H = 8
CUT = METER_H * 0.36   # the 20° slant of every tab and segment
METER_W = SEGMENTS * PITCH - GAP + CUT
# The meter, 14 px on each side and the border. A multiple of 4 is whole device pixels at 1.25.
CARD_W = 272
SHADOW = 48            # room for the shadow (osd.css: 34 px of blur, 14 px down)
BOTTOM = 96            # from the card to the bottom of the screen
TRACE = bool(os.environ.get("DIGITALIS_OSD_TRACE"))
FALLBACK_FONTS = {"ui": "Inter", "display": "Barlow Semi Condensed", "mono": "JetBrainsMono Nerd Font"}
# The choices of Super+P. Keep them as DISPLAY_MODES in lib/digitalis/display.py, in its order.
DISPLAY_ROWS = (("panel", "Laptop only"), ("mirror", "Duplicate"), ("extend", "Extend"), ("external", "Second screen only"))
DISPLAY_ORDER = [m for m, _ in DISPLAY_ROWS]
# Seconds after the last Super+P before the choice is applied. A TV needs a second or more to
# change its mode, so the presses on the way to a choice must set nothing.
APPLY_AFTER = 0.8
NOTE_STAY = 6.0        # seconds for a note with a command to type
DISP_STAY = 2.2        # seconds for the list at the first press
PIC_W, PIC_H = 26, 12  # the picture of the two screens in each row
CHECK_GLYPH = "\uf00c"  # marks what is on now, as in widgets/menu/card.py


def screen_name(out: dict) -> str:
    """Return a screen's model, or its port if the model is missing or only a number (0x…)."""
    model = str(out.get("model") or "").strip()
    return model if model and not model.startswith("0x") else str(out.get("name", ""))


def caps_lock() -> bool | None:
    """Return whether caps lock is on, on any keyboard, or None if that can't be read.

    Each keyboard has a lock of its own. Their LEDs tell, and Hyprland for one without an LED.
    """
    known = False
    for led in Path("/sys/class/leds").glob("*::capslock"):
        try:
            if int((led / "brightness").read_text()) > 0:
                return True
            known = True
        except (OSError, ValueError):
            pass
    try:
        return any(k.get("capsLock") for k in json.loads(hypr.request("j/devices", 0.5))["keyboards"])
    except (OSError, ValueError, KeyError):
        return False if known else None


def next_layout() -> tuple[str, bool] | None:
    """Set every keyboard to the layout after the present one. Blocks until Hyprland has done it.

    A press mustn't get lost because Hyprland is busy, so each request waits for up to 10 s. Returns
    the layout's name and whether there is more than one, or None if Hyprland didn't answer.
    """
    def main() -> dict:
        boards = json.loads(hypr.request("j/devices", 10.0))["keyboards"]
        return next((k for k in boards if k.get("main")), boards[0])
    try:
        was = main()
        hypr.request(f"switchxkblayout {was['name']} next", 10.0)
        now = main()
        if more := now["active_layout_index"] != was["active_layout_index"]:
            hypr.request(f"switchxkblayout all {now['active_layout_index']}", 10.0)    # those that differ go along
        return now["active_keymap"], more
    except (OSError, ValueError, KeyError, IndexError):
        return None


class Osd(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.css = Gtk.CssProvider()
        sheets.when_changed(self.load_style)
        self.css_text = ""
        self.buf = b""
        self.hide_id = 0
        self.tick_id = 0
        self.anim: tuple | None = None       # (start time, from, to, seconds)
        self.shown = False                   # visible, and not fading out
        self.warming = False
        self.kind = ""
        self.frac = 0.0
        self.off = False
        self.col: dict = {}
        self.mono = FALLBACK_FONTS["mono"]
        self.bus: Gio.DBusConnection | None = None
        # The level that logind still sets. The next step goes from there.
        self.brt_goal: float | None = None
        # RUN/brightness.lock, held meanwhile. The CLI takes it for its steps too.
        self.brt_lock = None
        # A press that waits for the lock, and how often it was tried.
        self.brt_want = ""
        self.brt_tries = 0
        self.brt_retry_id = 0
        self.disp_sel: str | None = None    # the selected choice (None: no second screen)
        self.disp_cur: str | None = None    # what the screens show, or were last set to
        self.disp_apply_id = 0
        # The presses since Hyprland was asked for the screens, or None if it wasn't.
        self.disp_asked: list[str] | None = None
        self.disp_outs: list | None = None          # its last answer
        self.layouts: queue.SimpleQueue | None = None    # the presses of the layout's key, for its thread
        self.connect("activate", self.build)

    # setup --------------------------------------------------------------------
    def build(self, _app) -> None:
        self.hold()
        _env.steady_icons()
        _env.steady_theme()                  # osd.css has all the colours
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.load_style()
        win = self.win = Gtk.Window(application=self)
        win.add_css_class("osd-win")
        win.set_decorated(False)
        win.set_resizable(False)
        # Switching its screen off (Super+P) closes the surface. Keep the window for another screen.
        win.set_hide_on_close(True)
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, NS)
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            LayerShell.set_anchor(win, LayerShell.Edge.BOTTOM, True)
            LayerShell.set_margin(win, LayerShell.Edge.BOTTOM, BOTTOM - SHADOW)
            LayerShell.set_exclusive_zone(win, -1)           # ignores the space that the bar reserves
            LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        win.connect("map", lambda w: w.get_surface().set_input_region(cairo.Region()))
        if TRACE:
            self.pending: list = []
            win.connect("realize", lambda w: w.get_frame_clock().connect("after-paint", self.trace_frame))

        card = self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["osd"])
        card.set_size_request(CARD_W, -1)    # one width for every kind, so that the card doesn't jump
        # The height is whole device pixels (common/pixels.py). The surface is that and the room for
        # the shadow, measured from the bottom, so the card's bottom edge is sharp too.
        card.set_layout_manager(pixels.Whole(orientation=Gtk.Orientation.VERTICAL))
        for side in ("top", "bottom", "start", "end"):
            getattr(card, f"set_margin_{side}")(SHADOW)
        # Not a CenterBox: that asks for twice its wider side, and MICROPHONE would widen the card.
        head = Gtk.Box(css_classes=["osd-head"])
        self.tab = Gtk.Label(label="VOLUME", css_classes=["osd-tab"])
        self.value = Gtk.Label(label="", css_classes=["osd-value"], xalign=1.0)
        # For Super+P: the screen that the figure is of, cut short so that the card keeps its width.
        self.model = Gtk.Label(css_classes=["osd-model"], ellipsize=Pango.EllipsizeMode.END, max_width_chars=10, visible=False)
        end = Gtk.Box(spacing=8, hexpand=True, halign=Gtk.Align.END)
        end.append(self.model)
        end.append(self.value)
        head.append(self.tab)
        head.append(end)
        card.append(head)
        self.body = Gtk.Box(css_classes=["osd-body"])
        self.meter = Gtk.DrawingArea()
        self.meter.set_content_width(round(METER_W))
        self.meter.set_content_height(METER_H)
        self.meter.set_draw_func(self.draw_meter)
        self.body.append(self.meter)
        card.append(self.body)
        # The list of Super+P, in place of the meter.
        self.list = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["osd-list"])
        self.rows: dict[str, tuple] = {}
        for mode, name in DISPLAY_ROWS:
            row = Gtk.Box(css_classes=["osd-row"])
            pic = Gtk.DrawingArea(css_classes=["osd-pic"], valign=Gtk.Align.CENTER)
            pic.set_content_width(PIC_W)
            pic.set_content_height(PIC_H)
            pic.set_draw_func(self.draw_pic, mode)
            check = Gtk.Label(label=CHECK_GLYPH, css_classes=["osd-check"])
            row.append(pic)
            row.append(Gtk.Label(label=name, css_classes=["osd-row-label"], xalign=0.0, hexpand=True))
            row.append(check)
            self.rows[mode] = (row, pic, check)
            self.list.append(row)
        self.note = Gtk.Label(css_classes=["osd-note"], xalign=0.0, wrap=True, max_width_chars=33)      # 34 would widen the card
        self.list.append(self.note)
        self.list.set_visible(False)
        card.append(self.list)
        self.hint = Gtk.Label(label=f"{binds.Live(None).text('Super', 'Alt', 'S')} sends a window here", css_classes=["osd-note", "osd-hint"], xalign=0.0, visible=False)
        card.append(self.hint)
        self.lone = Gtk.Label(label="No other keyboard layout is set up", css_classes=["osd-note", "osd-hint"], xalign=0.0, visible=False)
        card.append(self.lone)
        win.set_child(card)

        # logind, for the brightness keys. Connect before the first press.
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.bus = None

        self.mon = None
        self.watch_palette()

        RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            if not stat.S_ISFIFO(FIFO.lstat().st_mode):
                FIFO.unlink()
        except OSError:
            pass
        if not FIFO.exists():
            os.mkfifo(FIFO, 0o600)
        # Open it for writing too, so that there is no end-of-file between two presses.
        self.fd = os.open(FIFO, os.O_RDWR | os.O_NONBLOCK)
        GLib.io_add_watch(self.fd, GLib.PRIORITY_HIGH, GLib.IOCondition.IN, self.on_line)
        resident.on_signal(signal.SIGUSR2, self.load_style, stay=True)
        resident.on_signal(signal.SIGTERM, self.quit)
        resident.on_signal(signal.SIGINT, self.quit)
        self.warm_up()
        # The PID file last: the keys write to the FIFO once it is there.
        resident.write_pid("osd")

    def warm_up(self, rounds: int = 2) -> bool:
        """Draw the card, almost transparent, and hide it again. Do that twice.

        Otherwise the first key after login waits for this. The first frame of the first window
        starts the renderer, loads the fonts and compiles the shaders. A window that maps for the
        second time builds its buffers again, which takes about 15 ms.
        """
        if self.shown or self.anim is not None:
            return False                     # a key was first, so all of this is done
        self.warming = True
        self.render("vol", "100%", 1.0)
        self.card.set_opacity(0.02)          # GTK draws nothing at 0
        self.win.present()
        GLib.timeout_add(160, self.warm_done, rounds - 1)
        return False

    def warm_done(self, more: int) -> bool:
        if self.warming:
            self.warming = False
            self.win.set_visible(False)
            if more > 0:
                GLib.timeout_add(80, self.warm_up, more)
        return False

    def load_style(self) -> None:
        """Load osd.css with the mode's colours before it as @dg_ names, such as @dg_bg_alt.

        It loads only what differs, because the hue slider writes the palette many times a second.
        """
        try:
            p = json.loads(PALETTE.read_text())
            col, fonts = p["modes"][p["mode"]], {**FALLBACK_FONTS, **p.get("fonts", {})}
            sheet = (HERE / "osd.css").read_text()
        except (OSError, ValueError, KeyError, TypeError):
            return                           # half written, missing or damaged: keep the last one
        defs = "".join(f"@define-color dg_{k} {v};\n" for k, v in col.items()
                       if isinstance(v, str) and v.startswith("#"))
        for k in ("ui", "display", "mono"):
            sheet = sheet.replace("{{fonts.%s}}" % k, str(fonts[k]))
        text = defs + sheets.scaled(sheet)
        if text != self.css_text:
            self.col, self.mono = col, str(fonts["mono"])
            self.css.load_from_string(text)
            self.css_text = text             # only now, so that a failed one is tried again
            if hasattr(self, "meter"):
                self.meter.queue_draw()

    def watch_palette(self) -> None:
        """Watch the palette's folder. Without inotify, on_line() looks at the palette instead.

        There is no second try, because GIO asks for inotify only once in a process.
        """
        try:
            self.mon = Gio.File.new_for_path(str(PALETTE.parent)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            self.mon.connect("changed", self.on_palette)
        except GLib.Error as e:
            print(f"osd: can't watch the palette: {e.message}", file=sys.stderr, flush=True)

    def on_palette(self, _mon, f, other, _event) -> None:
        if PALETTE.name in (f.get_basename(), other.get_basename() if other else ""):
            self.load_style()

    # input ----------------------------------------------------------------------
    def on_line(self, fd, _cond) -> bool:
        try:
            self.buf += os.read(fd, 4096)
        except BlockingIOError:
            return True
        *lines, self.buf = self.buf.split(b"\n")
        if self.mon is None:
            self.load_style()
        for raw in lines:
            if TRACE:
                self.pending.append((raw.decode(errors="replace"), time.monotonic()))
            try:
                self.command(raw.decode(errors="replace").split())
            except Exception as e:           # a bad line must not end the process
                print(f"osd: {raw!r}: {e}", file=sys.stderr, flush=True)
        return True

    def trace_frame(self, _clock) -> None:
        now = time.monotonic()
        for line, t in self.pending:
            print(f"trace {line!r} read {t:.4f} drawn {now:.4f} (+{(now - t) * 1000:.1f} ms)", file=sys.stderr, flush=True)
        self.pending.clear()

    def command(self, a: list[str]) -> None:
        if not a:
            return
        if a[0] in ("vol", "mic") and a[1:] == ["none"]:
            self.show(a[0], "NO DEVICE", off=True)
        elif a[0] == "vol" and len(a) >= 3:
            pct, muted = int(a[1]), a[2] == "1"
            self.show("vol", "MUTED" if muted else f"{pct}%", pct / 100, off=muted, warn=pct > 100)
        elif a[0] == "mic" and len(a) >= 2:
            self.show("mic", "MUTED" if a[1] == "1" else "LIVE", off=a[1] == "1")
        elif a[0] == "light" and len(a) >= 2:
            self.show("light", f"{a[1]}%", int(a[1]) / 100)
        elif a[0] == "brt":
            pct = self.brightness(a[1] if len(a) > 1 else "show")
            if pct is not None:
                self.show("brt", f"{pct}%", pct / 100)
            elif not hw.backlight():                 # a desktop's screens have buttons of their own
                self.show("brt", "NO BACKLIGHT", off=True)
        elif a[0] == "dnd" and len(a) >= 2:
            self.show("dnd", "ON" if a[1] == "1" else "OFF", off=a[1] != "1")
        elif a[0] == "disp":
            self.display_key(a[1] if len(a) > 1 else "step")
        elif a[0] == "layout":
            if self.layouts is None:
                self.layouts = queue.SimpleQueue()
                threading.Thread(target=self.switch_layouts, daemon=True).start()
            self.layouts.put(a)
        elif a[0] == "scratch":
            if a[1:] != ["away"]:
                self.show("scratch", "EMPTY", off=True, stay=DISP_STAY)
            elif self.shown and self.kind == "scratch":
                if self.hide_id:
                    GLib.source_remove(self.hide_id)
                self.leave()
        elif a[0] == "caps":
            # The press arrives here before Hyprland has switched the lock.
            GLib.timeout_add(60, self.show_caps)
        elif a[0] == "quit":
            self.quit()

    def switch_layouts(self) -> None:
        """Go one layout on for each press, in turn. On a thread of its own: Hyprland can be busy."""
        while self.layouts.get():
            if got := next_layout():
                GLib.idle_add(self.show_layout, *got)

    def show_layout(self, name: str, more: bool) -> bool:
        self.show("layout", name, off=not more, stay=STAY if more else DISP_STAY)
        return False

    def show_caps(self) -> bool:
        on = caps_lock()
        if on is not None:
            self.show("caps", "ON" if on else "OFF", off=not on, warn=on)
        return False

    # Super+P ------------------------------------------------------------------
    def display_key(self, how: str) -> None:
        """Handle a press of Super+P.

        The first shows the card with what is on now. Each one while it is visible selects the next
        choice, and APPLY_AFTER seconds after the last, that is applied. A thread asks Hyprland for
        the screens: it doesn't answer while it sets a TV's mode, for a second or more, and the
        volume keys need this thread.
        """
        # Look at the card now: when the answer comes, it may be hidden or show the volume.
        on = how == "step" and self.shown and self.kind == "disp"
        if on:
            self.cancel_apply()                      # apply nothing while this press waits
        if self.disp_asked is not None:              # this press comes after those that wait
            self.disp_asked.append((how, on))
            return
        self.disp_asked = [(how, on)]

        def ask() -> None:
            try:
                outs = json.loads(hypr.request("j/monitors all", 3.0))
            except (OSError, ValueError):
                outs = None
            GLib.idle_add(self.displays_read, outs)
        threading.Thread(target=ask, daemon=True).start()

    def name_key(self) -> None:
        """Write which key sends a window to the scratchpad, if there is one. On a thread of its own."""
        key = binds.now().text("Super", "Alt", "S")

        def write() -> bool:
            self.hint.set_label(f"{key} sends a window here" if key else "")
            self.hint.set_visible(bool(key) and self.kind == "scratch")
            return False
        GLib.idle_add(write)

    def displays_read(self, outs: list | None) -> bool:
        presses, self.disp_asked = self.disp_asked or [], None
        if outs is None and self.disp_outs and any(on for _how, on in presses):
            outs = self.disp_outs                    # the screens that the card showed will do
        if outs is None:
            # Say that there was no answer, and not that there is no second screen.
            self.cancel_apply()
            self.disp_sel = self.disp_cur = None
            self.note.set_label("Hyprland didn't answer.\nPress the key again.")
            self.mark_rows()
            self.show("disp", "")
            return False
        self.disp_outs = outs
        for how, on in presses:
            self.display_press(how, outs, on)
        return False

    def display_press(self, how: str, outs: list, on: bool) -> None:
        panels = [o for o in outs if o["name"].startswith(hw.PANEL_CONNECTORS)]
        others = [o for o in outs if not o["name"].startswith(hw.PANEL_CONNECTORS)]
        if not panels or not others:
            self.cancel_apply()
            self.disp_sel = self.disp_cur = None
            text, command = self.no_second_screen(outs)
            self.note.set_label(text)
            if command:                              # on its own line, as it is typed
                before, after = (GLib.markup_escape_text(t) for t in text.split(command))
                self.note.set_markup(f"{before.strip()}\n<span face='{self.mono}' foreground='{self.col.get('fg', '#f0ece9')}'>{command}</span>"
                                     f"\n{after.strip(' ,')}")
            self.mark_rows()
            self.show("disp", "", stay=NOTE_STAY if command else STAY)
            return
        on = on or how == "step" and self.shown and self.kind == "disp"
        stepping = on and self.disp_sel is not None
        if stepping:
            self.disp_sel = DISPLAY_ORDER[(DISPLAY_ORDER.index(self.disp_sel) + 1) % len(DISPLAY_ORDER)]
            self.cancel_apply()
            self.disp_apply_id = GLib.timeout_add(int(APPLY_AFTER * 1000), self.apply_display)
        elif not self.disp_apply_id:
            if all(o.get("disabled") for o in panels):
                cur = "external"
            elif all(o.get("disabled") for o in others):
                cur = "panel"
            elif any(o.get("mirrorOf") not in (None, "", "none") for o in others):
                cur = "mirror"
            else:
                cur = "extend"
            self.disp_sel = self.disp_cur = cur
        lit = [o for o in others if not o.get("disabled")]
        self.note.set_label("")
        self.mark_rows()
        self.model.set_label(screen_name(lit[0]) if lit else "")
        # The figure is the resolution of the other screen. While that is off, there is none.
        self.show("disp", f"{lit[0]['width']} \u00d7 {lit[0]['height']}" if lit else "",
                  stay=APPLY_AFTER + STAY if stepping else DISP_STAY)

    @staticmethod
    def no_second_screen(outs: list) -> tuple[str, str]:
        """Return what to say, and the command in it, if there is one to type."""
        live = {o["name"] for o in outs}
        ports = [(st, *st.parent.name.split("-", 1)) for st in Path("/sys/class/drm").glob("card*-*/status")]
        opened = {card for _st, card, port in ports if port in live}
        for st, card, port in ports:
            try:
                plugged = st.read_text().strip() == "connected"
            except OSError:
                plugged = False
            if plugged and not port.startswith(hw.PANEL_CONNECTORS) and port not in live:
                if card in opened:               # its GPU is in use, so another one is no help
                    return f"{port} has something plugged in, but Hyprland doesn't see it. Unplug it and plug it back in.", ""
                return (f"{port} needs the other graphics card. Run digitalis gpus both, then log out and back in.",
                        "digitalis gpus both")
        return "No second screen plugged in", ""

    def mark_rows(self) -> None:
        for mode, (row, pic, check) in self.rows.items():
            row.set_visible(self.disp_sel is not None)
            for cls, on in (("selected", mode == self.disp_sel), ("current", mode == self.disp_cur)):
                (row.add_css_class if on else row.remove_css_class)(cls)
            check.set_opacity(1.0 if mode == self.disp_cur else 0.0)   # not hidden, so that the labels don't move
            pic.queue_draw()
        self.note.set_visible(bool(self.note.get_label()))

    def cancel_apply(self) -> None:
        if self.disp_apply_id:
            GLib.source_remove(self.disp_apply_id)
            self.disp_apply_id = 0

    def apply_display(self) -> bool:
        self.disp_apply_id = 0
        if self.disp_sel and self.disp_sel != self.disp_cur:
            try:
                subprocess.Popen([str(DIGITALIS), "display", self.disp_sel], stdin=subprocess.DEVNULL, cwd=HOME,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                                 env=_env.child_env())
            except OSError:
                return False
            self.disp_cur = self.disp_sel
            self.mark_rows()
        return False

    def draw_pic(self, _area, cr, w: int, h: int, mode: str) -> None:
        """Draw the laptop and the other screen as a choice leaves them, each lit or dark.

        For EXTEND a line joins them, and for DUPLICATE both have the same mark.
        """
        def colour(key: str, fallback: str) -> None:
            c = Gdk.RGBA()
            c.parse(self.col.get(key, fallback)) or c.parse(fallback)
            cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)

        lit = "primary" if mode == self.disp_sel else "fg_dim"
        laptop, other = (0.5, 2.5, 9.0, 6.0), (w - 12.5, 0.5, 12.0, 9.0)
        on = {"panel": (True, False), "mirror": (True, True), "extend": (True, True), "external": (False, True)}[mode]
        cr.set_line_width(1.0)
        for (x, y, rw, rh), shown in zip((laptop, other), on):
            cr.rectangle(x, y, rw, rh)
            if shown:
                colour(lit, "#868280")
                cr.fill()
            else:
                colour("border_strong", "#4a4644")
                cr.stroke()
        colour(lit if on[0] else "border_strong", "#868280")      # the laptop's base
        cr.rectangle(0, h - 2, 10, 1.5)
        cr.fill()
        if mode == "extend":                                       # one desktop across both
            colour(lit, "#868280")
            cr.rectangle(laptop[0] + laptop[2], 4.5, other[0] - laptop[0] - laptop[2], 2)
            cr.fill()
        elif mode == "mirror":                                     # the same picture on both
            colour("bg_alt", "#1c1a19")
            for x, y, rw, rh in (laptop, other):
                cr.rectangle(x + rw / 2 - 1.5, y + rh / 2 - 1.5, 3, 3)
            cr.fill()

    def brightness(self, want: str) -> int | None:
        """Step the brightness, and return the new level in % for the card.

        None means that there is no backlight, or that the CLI or a later try shows the level.
        logind lets a session set its own backlight without root. The call doesn't wait, because the
        firmware can be slow. So the next key steps from the level asked for (brt_goal), which sysfs
        doesn't have yet. The lock keeps the CLI's steps apart from these.
        """
        dev = hw.backlight()
        if not dev:
            return None
        def level() -> float:
            return int((dev / "brightness").read_text()) * 100.0 / mx
        try:
            mx = int((dev / "max_brightness").read_text())
            cur = level()
        except (OSError, ValueError, ZeroDivisionError):
            return None
        if want not in ("up", "down"):
            return round(cur)
        if not self.bus:
            self.cli_brightness(want)            # without the system bus. It shows the level itself.
            return None
        if self.brt_goal is None:
            if not self.brt_tries:
                dimmed.woken_now()                      # stops an idle dim
            if not self.take_brt_lock():
                # The CLI has the lock, for a step of the bar's wheel or for an idle dim, which can
                # take a second. Try the press again until it is free.
                self.brt_want = want
                self.brt_tries += 1
                if self.brt_tries > 60:          # stuck, as when busctl hangs: give the press up
                    self.brt_tries = 0
                elif not self.brt_retry_id:
                    self.brt_retry_id = GLib.timeout_add(30, self.brt_retry)
                return None
            self.brt_tries = 0
            # Both under the lock. During an idle dim, start from the level before it. Claimed
            # earlier, that would be missing for a step that has the lock, which would start dimmed.
            woke = dimmed.claim_saved()
            try:
                cur = level() if woke is None else woke
            except (OSError, ValueError):
                pass
        new = dimmed.step(self.brt_goal if self.brt_goal is not None else cur, want)
        self.brt_goal = new
        self.bus.call("org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                      "org.freedesktop.login1.Session", "SetBrightness",
                      GLib.Variant("(ssu)", ("backlight", dev.name, round(mx * new / 100))),
                      None, Gio.DBusCallFlags.NONE, 2000, None, self.brightness_set, (want, new))
        return round(new)

    def brightness_set(self, bus, result, asked) -> None:
        want, new = asked
        try:
            bus.call_finish(result)
        except GLib.Error as e:
            unknown = e.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_OBJECT) or \
                e.matches(Gio.dbus_error_quark(), Gio.DBusError.UNKNOWN_METHOD) or \
                e.matches(Gio.dbus_error_quark(), Gio.DBusError.SERVICE_UNKNOWN)
            print(f"osd: SetBrightness: {e.message}", file=sys.stderr, flush=True)
            if self.brt_goal == new:
                self.brt_goal = None
                self.drop_brt_lock()
            if unknown:
                self.cli_brightness(want)        # there is no logind session
            else:
                pct = self.brightness("show")    # refused or timed out: show the real level
                if pct is not None:
                    self.show("brt", f"{pct}%", pct / 100)
            return
        if self.brt_goal == new:                 # the last one asked for
            self.brt_goal = None
            self.drop_brt_lock()

    def brt_retry(self) -> bool:
        self.brt_retry_id = 0
        pct = self.brightness(self.brt_want)
        if pct is not None:
            self.show("brt", f"{pct}%", pct / 100)
        return False

    def take_brt_lock(self) -> bool:
        try:
            f = open(dimmed.LOCK, "a")
        except OSError:
            return True                          # no lock to have: step without it
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.brt_lock = f
        return True

    def drop_brt_lock(self) -> None:
        if self.brt_lock is not None:
            self.brt_lock.close()                # closing releases the lock
            self.brt_lock = None

    @staticmethod
    def cli_brightness(want: str) -> None:
        try:
            subprocess.Popen([str(DIGITALIS), "brightness", want], stdin=subprocess.DEVNULL, cwd=HOME,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                             env=_env.child_env())
        except OSError:
            pass

    # drawing --------------------------------------------------------------------
    def render(self, kind: str, value: str, frac: float | None = None, off: bool = False, warn: bool = False) -> None:
        """Fill the card. `off` dims it, for muted or caps lock off.

        `warn` sets the figure in the warning colour, for over 100 % and for caps lock on.
        """
        names = {"vol": "VOLUME", "brt": "BRIGHTNESS", "mic": "MICROPHONE", "light": "KEYBOARD LIGHT", "caps": "CAPS LOCK", "layout": "KEYBOARD",
                 "dnd": "DO NOT DISTURB", "disp": "SCREENS", "scratch": "SCRATCHPAD"}
        self.tab.set_label(names[kind])
        self.value.set_label(value)
        self.model.set_visible(kind == "disp" and value[:1].isdigit() and bool(self.model.get_label()))
        # A figure is in the mono font, and a word (MUTED, ON) in the capitals of the tab.
        # A layout's name can be long. Only that is cut, as letters set apart are measured too narrow for it.
        name = kind == "layout"
        self.value.set_ellipsize(Pango.EllipsizeMode.END if name else Pango.EllipsizeMode.NONE)
        word = not value[:1].isdigit() and not name
        for cls, on in (("name", name), ("word", word), ("off", off), ("warn", warn)):
            (self.card.add_css_class if on else self.card.remove_css_class)(cls)
        self.body.set_visible(frac is not None)
        self.list.set_visible(kind == "disp")
        self.hint.set_visible(kind == "scratch" and bool(self.hint.get_label()))
        self.lone.set_visible(kind == "layout" and off)
        if kind == "scratch":
            threading.Thread(target=self.name_key, daemon=True).start()     # Hyprland may be busy
        if frac is not None:
            self.frac, self.off = max(0.0, min(1.0, frac)), off
            self.meter.queue_draw()
        if kind != self.kind:
            self.kind = kind
            self.win.set_default_size(-1, -1)        # lower without the meter

    def draw_meter(self, _area, cr, _w: int, h: int) -> None:
        """Draw the slanted segments, lit up to the level, also a part of one.

        Muted, the level can still be read, without the accent.
        """
        def colour(key: str, fallback: str) -> None:
            c = Gdk.RGBA()
            c.parse(self.col.get(key, fallback)) or c.parse(fallback)
            cr.set_source_rgba(c.red, c.green, c.blue, c.alpha)

        def segments() -> None:
            for i in range(SEGMENTS):
                x = i * PITCH
                cr.move_to(x + CUT, 0)
                cr.line_to(x + PITCH - GAP + CUT, 0)
                cr.line_to(x + PITCH - GAP, h)
                cr.line_to(x, h)
                cr.close_path()

        colour("border", "#3a3634")
        segments()
        cr.fill()
        lit = self.frac * SEGMENTS * PITCH
        if lit > 0:
            # The lit part ends at the same slant as the segments.
            cr.move_to(0, 0)
            cr.line_to(lit + CUT, 0)
            cr.line_to(lit, h)
            cr.line_to(0, h)
            cr.close_path()
            cr.clip()
            colour("muted" if self.off else "primary", "#868280")
            segments()
            cr.fill()

    def show(self, kind: str, value: str, frac: float | None = None, off: bool = False, warn: bool = False,
             stay: float = STAY) -> None:
        self.warming = False
        self.render(kind, value, frac, off, warn)
        if self.hide_id:
            GLib.source_remove(self.hide_id)
        self.hide_id = GLib.timeout_add(int(stay * 1000), self.leave)
        if self.shown:
            return                           # visible already
        self.shown = True
        start = self.card.get_opacity() if self.win.get_visible() and self.anim else IN_FROM
        self.card.set_opacity(start)
        self.win.present()
        self.animate(start, 1.0, FADE_IN)

    def leave(self) -> bool:
        self.hide_id = 0
        self.shown = False
        self.animate(self.card.get_opacity(), 0.0, FADE_OUT)
        return False

    def animate(self, a: float, b: float, seconds: float) -> None:
        self.anim = (None, a, b, motion.length(seconds))
        if not self.tick_id:
            self.tick_id = self.card.add_tick_callback(keep(self.on_tick))

    def on_tick(self, _w, clock) -> bool:
        if not self.anim:
            self.tick_id = 0
            return False
        t0, a, b, seconds = self.anim
        now = clock.get_frame_time() / 1e6
        if t0 is None:
            t0 = now
            self.anim = (t0, a, b, seconds)
        p = min(1.0, (now - t0) / seconds) if seconds else 1.0
        e = 1 - (1 - p) ** 3 if b > a else p * p         # eases out as it comes, in as it leaves
        self.card.set_opacity(a + (b - a) * e)
        if p < 1.0:
            return True
        self.anim = None
        self.tick_id = 0
        if not self.shown:
            self.win.set_visible(False)
        return False


def main() -> None:
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    app = Osd()
    try:
        app.run(None)
    finally:
        resident.drop_pid("osd")


if __name__ == "__main__":
    main()
