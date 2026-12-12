#!/usr/bin/env python3
"""digitalis-osd: the volume, brightness, microphone and caps-lock indicator.

A resident GTK4 layer-shell process (`digitalis osd` starts it at login), so a key press only has
to draw: no process to start, no D-Bus name to wait for, no renderer to bring up. It replaced
swayosd, whose server had to be restarted on every mode switch (it reads its style once). Its
first popup after each restart came 0.5 s to several seconds after the key, or not at all (GTK
bringing up its renderer, NVIDIA's driver with it, which then kept the discrete GPU awake), and
every later one took 0.1 s to appear and 0.35 s to finish Hyprland's pop-in.

The keys (config/hypr/scripts/hwkeys.sh) write one line each to $XDG_RUNTIME_DIR/digitalis/osd.fifo:
  vol PCT MUTED       show the output volume (the script has already set it); MUTED is 0 or 1
  mic MUTED           show the microphone's mute state (already set)
  brt up|down         step the panel brightness (through logind) and show it: the new level at
                      once, while logind sets it (a slow firmware backlight never holds up a key)
  brt show            show the brightness as it is (`digitalis brightness up|down` set it)
  caps                show caps lock, read from Hyprland a moment later
A FIFO, because bash can write to one without starting a process (a Python client costs 40 ms).

Colours come from ~/.config/digitalis/current/palette.json, which is watched: every mode switch
and every step of the custom hue slider rewrites it, and the card follows at once, shown or not.
That is why the style (osd.css, beside this file) is not a rendered template: the slider's preview
renders only a few templates, but always the palette.

Signals: SIGUSR2 re-read the palette and style · SIGTERM quit
DIGITALIS_OSD_TRACE=1 logs, for every line, when it arrived and when its frame was handed to the
compositor (CLOCK_MONOTONIC seconds, the clock a test harness times a key press with).
"""
from __future__ import annotations

import fcntl
import json
import os
import signal
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)
from common import hw  # noqa: E402  (the panel's backlight, as every part of digitalis picks it)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
import cairo  # noqa: E402  (the empty input region: clicks go through the card)
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

try:                                    # GLib 2.80 moved its Unix helpers to GLibUnix; the old names warn
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add, unix_fd_add_full = GLibUnix.signal_add, GLibUnix.fd_add_full
except (ValueError, ImportError):
    unix_signal_add, unix_fd_add_full = GLib.unix_signal_add, GLib.unix_fd_add_full

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

HERE = Path(__file__).resolve().parent
HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
PALETTE = CONF / "digitalis" / "current" / "palette.json"
RUN = _env.runtime_dir()
FIFO = RUN / "osd.fifo"
PIDFILE = RUN / "osd.pid"
DIGITALIS = HERE.parent.parent / "bin" / "dg"      # bin/digitalis, from its bytecode cache
NS = "digitalis-osd"

STAY = 1.4             # seconds on screen after the last press
FADE_IN = 0.07         # the card arrives from IN_FROM, so even its first frame can be read
IN_FROM = 0.4
FADE_OUT = 0.15
SEGMENTS = 20          # the meter: one segment per 5 %, one per press of a volume key
PITCH, GAP = 12, 3     # logical px from one segment to the next, and between two
METER_H = 8
CUT = METER_H * 0.36   # the 20° slant every tab and segment has (docs/style: segmented progress)
METER_W = SEGMENTS * PITCH - GAP + CUT
CARD_W = 272           # the meter, 14 px either side and the border; a multiple of 4, so its edges are whole device pixels at 1.25
SHADOW = 32            # room around the card for its shadow
BOTTOM = 96            # the card's bottom edge above the screen's
TRACE = bool(os.environ.get("DIGITALIS_OSD_TRACE"))
FALLBACK_FONTS = {"ui": "Inter", "display": "Barlow Semi Condensed", "mono": "JetBrainsMono Nerd Font"}


def hypr(command: str, timeout: float = 0.5) -> str:
    """One request to Hyprland, answered within `timeout` (the whole answer: this is the UI thread)."""
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket.sock"
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(path))
        s.sendall(command.encode())
        chunks = []
        while True:
            s.settimeout(max(0.01, end - time.monotonic()))
            b = s.recv(1 << 16)
            if not b:
                break
            chunks.append(b)
    return b"".join(chunks).decode(errors="replace")


def brightness_step(cur: float, want: str) -> float:
    """The level a brightness key goes to from `cur` %: cmd_brightness's steps (bin/digitalis), 1 %
    below 10 %, 5 % above, never under 1 %."""
    step = 1.0 if cur < 10 or (want == "down" and cur <= 10.5) else 5.0
    return max(1.0, min(100.0, round(cur + step if want == "up" else cur - step)))


def caps_lock() -> bool | None:
    """Is caps lock on, on any keyboard (each has its own lock, and the key just pressed may be on
    an external one)? The keyboards' own LEDs say, and Hyprland for a keyboard without one; None
    if neither can be read."""
    known = False
    for led in Path("/sys/class/leds").glob("*::capslock"):
        try:
            if int((led / "brightness").read_text()) > 0:
                return True
            known = True
        except (OSError, ValueError):
            pass
    try:
        return any(k.get("capsLock") for k in json.loads(hypr("j/devices"))["keyboards"])
    except (OSError, ValueError, KeyError):
        return False if known else None


class Osd(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.css = Gtk.CssProvider()
        self.css_text = ""
        self.buf = b""
        self.hide_id = 0
        self.tick_id = 0
        self.anim: tuple | None = None       # (start time, from, to, seconds)
        self.shown = False                   # on screen and not on its way out
        self.warming = False
        self.kind = ""
        self.frac = 0.0
        self.off = False
        self.col: dict = {}
        self.bus: Gio.DBusConnection | None = None
        self.brt_goal: float | None = None   # a level logind is still setting: the next step goes from there
        self.brt_lock = None                 # RUN/brightness.lock, held while it does (the CLI steps under it too)
        self.connect("activate", self.build)

    # setup --------------------------------------------------------------------
    def build(self, _app) -> None:
        self.hold()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.load_style()
        win = self.win = Gtk.Window(application=self)
        win.add_css_class("osd-win")
        win.set_decorated(False)
        win.set_resizable(False)
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, NS)
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            LayerShell.set_anchor(win, LayerShell.Edge.BOTTOM, True)
            LayerShell.set_margin(win, LayerShell.Edge.BOTTOM, BOTTOM - SHADOW)
            LayerShell.set_exclusive_zone(win, -1)           # where it is, whatever else holds an edge
            LayerShell.set_keyboard_mode(win, LayerShell.KeyboardMode.NONE)
        win.connect("map", lambda w: w.get_surface().set_input_region(cairo.Region()))
        if TRACE:
            self.pending: list = []
            win.connect("realize", lambda w: w.get_frame_clock().connect("after-paint", self.trace_frame))

        card = self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["osd"])
        card.set_size_request(CARD_W, -1)    # one width for every kind: the card doesn't jump between them
        for side in ("top", "bottom", "start", "end"):
            getattr(card, f"set_margin_{side}")(SHADOW)
        head = Gtk.CenterBox(css_classes=["osd-head"])
        self.tab = Gtk.Label(label="VOLUME", css_classes=["osd-tab"])
        self.value = Gtk.Label(label="", css_classes=["osd-value"], xalign=1.0)
        head.set_start_widget(self.tab)
        head.set_end_widget(self.value)
        card.append(head)
        self.body = Gtk.Box(css_classes=["osd-body"])
        self.meter = Gtk.DrawingArea()
        self.meter.set_content_width(round(METER_W))
        self.meter.set_content_height(METER_H)
        self.meter.set_draw_func(self.draw_meter)
        self.body.append(self.meter)
        card.append(self.body)
        win.set_child(card)

        try:                                 # logind, for the brightness keys: connected ahead of the first press
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error:
            self.bus = None

        # the palette: watched, so the card follows a mode switch and the hue slider with no signal
        self.mon = Gio.File.new_for_path(str(PALETTE.parent)).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.mon.connect("changed", self.on_palette)

        RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            if not stat.S_ISFIFO(FIFO.lstat().st_mode):
                FIFO.unlink()
        except OSError:
            pass
        if not FIFO.exists():
            os.mkfifo(FIFO, 0o600)
        # read-write: with a writer of our own the FIFO never reports end-of-file between presses
        self.fd = os.open(FIFO, os.O_RDWR | os.O_NONBLOCK)
        GLib.io_add_watch(self.fd, GLib.PRIORITY_HIGH, GLib.IOCondition.IN, self.on_line)
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (self.load_style(), True)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.quit(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (self.quit(), False)[1])
        self.warm_up()
        # the PID file last: the keys write to the FIFO only once it says we are here to read it
        PIDFILE.write_text(str(os.getpid()))

    def warm_up(self, rounds: int = 2) -> bool:
        """Draw the card, all but transparent, and take it away again; twice. GTK brings its
        renderer up, loads the fonts and compiles its shaders on the first frame of its first
        window, and the first time a window comes back it builds its buffers again (~15 ms more
        than every time after): the first key press after login would otherwise wait for both."""
        if self.shown:
            return False                     # a key got here first: it is warm now
        self.warming = True
        self.render("vol", "100%", 1.0)
        self.card.set_opacity(0.02)          # not 0: GTK doesn't draw a widget at 0 at all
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
        """osd.css with the mode's colours in front of it as named colours (@dg_bg_alt ...). Loaded
        again only when the result differs: the hue slider rewrites the palette many times a second."""
        try:
            p = json.loads(PALETTE.read_text())
            col, fonts = p["modes"][p["mode"]], {**FALLBACK_FONTS, **p.get("fonts", {})}
            sheet = (HERE / "osd.css").read_text()
        except (OSError, ValueError, KeyError):
            return                           # mid-write or missing: keep what we have
        defs = "".join(f"@define-color dg_{k} {v};\n" for k, v in col.items()
                       if isinstance(v, str) and v.startswith("#"))
        for k in ("ui", "display", "mono"):
            sheet = sheet.replace("{{fonts.%s}}" % k, str(fonts[k]))
        text = defs + sheet
        if text != self.css_text:
            self.css_text = text
            self.col = col
            self.css.load_from_string(text)
            if hasattr(self, "meter"):
                self.meter.queue_draw()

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
        for raw in lines:
            if TRACE:
                self.pending.append((raw.decode(errors="replace"), time.monotonic()))
            try:
                self.command(raw.decode(errors="replace").split())
            except Exception as e:           # a bad line must not end the indicator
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
        if a[0] == "vol" and len(a) >= 3:
            pct, muted = int(a[1]), a[2] == "1"
            self.show("vol", "MUTED" if muted else f"{pct}%", pct / 100, off=muted, warn=pct > 100)
        elif a[0] == "mic" and len(a) >= 2:
            self.show("mic", "MUTED" if a[1] == "1" else "LIVE", off=a[1] == "1")
        elif a[0] == "brt":
            pct = self.brightness(a[1] if len(a) > 1 else "show")
            if pct is not None:
                self.show("brt", f"{pct}%", pct / 100)
        elif a[0] == "caps":
            # the key's own press reaches us before Hyprland has flipped the lock
            GLib.timeout_add(60, self.show_caps)
        elif a[0] == "quit":
            self.quit()

    def show_caps(self) -> bool:
        on = caps_lock()
        if on is not None:
            self.show("caps", "ON" if on else "OFF", off=not on, warn=on)
        return False

    def brightness(self, want: str) -> int | None:
        """Step the panel and return the new level in per cent (None: no backlight, or the step is
        the CLI's to show). The level is set through logind, which lets a session drive its own
        backlight without root, asynchronously: the card shows the new level at once. Steps are
        taken one at a time with the CLI's (RUN/brightness.lock), and a key repeated before logind
        has answered steps on from the level asked for, not from the one sysfs still reads."""
        dev = hw.backlight()
        if not dev:
            return None
        try:
            mx = int((dev / "max_brightness").read_text())
            cur = int((dev / "brightness").read_text()) * 100.0 / mx
        except (OSError, ValueError, ZeroDivisionError):
            return None
        if want not in ("up", "down"):
            return round(cur)
        if not self.bus:
            self.cli_brightness(want)            # no system bus: the CLI sets it its own way and asks us to show it
            return None
        if self.brt_goal is None and not self.take_brt_lock():
            # the CLI is stepping this moment (the bar's scroll wheel): it shows its own level
            return None
        new = brightness_step(self.brt_goal if self.brt_goal is not None else cur, want)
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
                self.cli_brightness(want)        # no logind session to ask: the CLI's way
            else:
                pct = self.brightness("show")    # refused or timed out: show what the panel is at
                if pct is not None:
                    self.show("brt", f"{pct}%", pct / 100)
            return
        if self.brt_goal == new:                 # the last one asked for: done
            self.brt_goal = None
            self.drop_brt_lock()

    def take_brt_lock(self) -> bool:
        try:
            f = open(RUN / "brightness.lock", "a")
        except OSError:
            return True                          # no lock to be had: step all the same
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            f.close()
            return False
        self.brt_lock = f
        return True

    def drop_brt_lock(self) -> None:
        if self.brt_lock is not None:
            self.brt_lock.close()                # (closing it lets go of the lock)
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
        """off: dimmed (muted, caps lock off). warn: the figure in the warning colour (louder than
        100 %, caps lock on: the two things here worth a second look)."""
        names = {"vol": "VOLUME", "brt": "BRIGHTNESS", "mic": "MICROPHONE", "caps": "CAPS LOCK"}
        self.tab.set_label(names[kind])
        self.value.set_label(value)
        # a figure is set in mono, a word (MUTED, ON) in the tab's caps
        word = not value[:1].isdigit()
        for cls, on in (("word", word), ("off", off), ("warn", warn)):
            (self.card.add_css_class if on else self.card.remove_css_class)(cls)
        self.body.set_visible(frac is not None)
        if frac is not None:
            self.frac, self.off = max(0.0, min(1.0, frac)), off
            self.meter.queue_draw()
        if kind != self.kind:
            self.kind = kind
            self.win.set_default_size(-1, -1)        # the card without a meter is lower: let the window follow

    def draw_meter(self, _area, cr, _w: int, h: int) -> None:
        """Twenty slanted segments, lit up to the level. A level inside a segment (brightness steps
        1 % at the dark end) lights that part of it. Muted, the level stays readable, without the accent."""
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

        colour("overlay", "#2b2827")
        segments()
        cr.fill()
        lit = self.frac * SEGMENTS * PITCH
        if lit > 0:
            # the lit part ends on the same slant as the segments
            cr.move_to(0, 0)
            cr.line_to(lit + CUT, 0)
            cr.line_to(lit, h)
            cr.line_to(0, h)
            cr.close_path()
            cr.clip()
            colour("muted" if self.off else "primary", "#868280")
            segments()
            cr.fill()

    def show(self, kind: str, value: str, frac: float | None = None, off: bool = False, warn: bool = False) -> None:
        self.warming = False
        self.render(kind, value, frac, off, warn)
        if self.hide_id:
            GLib.source_remove(self.hide_id)
        self.hide_id = GLib.timeout_add(int(STAY * 1000), self.leave)
        if self.shown:
            return                           # already up: the new value is the whole change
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
        self.anim = (None, a, b, seconds)
        if not self.tick_id:
            self.tick_id = self.card.add_tick_callback(self.on_tick)

    def on_tick(self, _w, clock) -> bool:
        if not self.anim:
            self.tick_id = 0
            return False
        t0, a, b, seconds = self.anim
        now = clock.get_frame_time() / 1e6
        if t0 is None:
            t0 = now
            self.anim = (t0, a, b, seconds)
        p = min(1.0, (now - t0) / seconds)
        e = 1 - (1 - p) ** 3 if b > a else p * p         # ease out arriving, ease in leaving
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
        try:
            if PIDFILE.read_text().strip() == str(os.getpid()):
                PIDFILE.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    main()
