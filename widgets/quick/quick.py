#!/usr/bin/env python3
"""digitalis-quick: quick settings that drop from the bar.

A resident GTK4 layer-shell process (started with the session), so a panel opens within a frame.
The bar works like a menu bar: rest the pointer on a module and its panel drops under it (it goes
away when the pointer leaves both); click the module and it stays (keyboard, and a click elsewhere
closes it); click again, or Esc, to close. Waybar has no hover events, so a thread follows
Hyprland's cursor against the bar's layout from its accessibility tree (see Hover).
`digitalis quick <panel>` sends "toggle <panel>" over $XDG_RUNTIME_DIR/digitalis/quick.sock.

  audio      now playing (music + video), output and input volume, devices, per-app volume
  media      the music slot and the video slot: back to the player's window, play / pause, skip
  system     CPU, memory, temperatures, the dGPU (never woken to be read), network throughput
  ai         Claude's plan limits (weekly, per model), local models in Ollama; Claude Code / opencode
  lighting   keyboard effect, brightness, speed
  display    brightness (through logind, no root), mode, wallpaper scene, screen fx, gaps, perf
  network    Wi-Fi on/off, networks (connect, password, disconnect), rescan
  bluetooth  power, paired devices (connect / disconnect, battery), scan + pair
  power      battery, power profile, lock / suspend / log out / reboot / shut down
  calendar   clock, month with week numbers, do not disturb (mako's dnd mode)
  local      a panel of your own (~/.config/digitalis/quick.local.py), from the bar's custom/local

Everything slow (nmcli, bluez, wpctl) runs off the UI thread, one read per panel at a time; sliders
apply only their newest value, so a drag never queues commands behind the pointer, and a switch or
segment keeps what you chose until its command has finished. A pinned panel works from the keyboard:
Tab through its rows and controls, Left / Right for the neighbouring panel, Esc to close.
Signals: SIGUSR2 reload style (mode switch) · SIGUSR1 the cursor theme changed · SIGTERM quit
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

try:                                    # GLib 2.80 moved its Unix helpers to GLibUnix; the old names warn
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add = GLibUnix.signal_add
except (ValueError, ImportError):
    unix_signal_add = GLib.unix_signal_add

import cairo  # noqa: E402  (input regions: a peeking panel lets the pointer through around its card)

gi.require_foreign("cairo")

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import labels, mediawin, recursor  # noqa: E402  (names, formatters and motion values shared with the console)
from common import dgpu  # noqa: E402  (the discrete GPU's state and load, read without keeping it awake)
from common import modal  # noqa: E402  (a layer holding the keyboard puts Hyprland's binds aside)
from common import hw  # noqa: E402  (batteries, the backlight, the CPU's sensor: what this machine has)
from common.labels import BUILTIN_MODES, EXIT_MS, PANEL_MS, SEP, human_rate  # noqa: E402
DG = str(REPO / "bin" / "dg")             # bin/digitalis, from its bytecode cache
RUN = _env.runtime_dir()
SOCK = RUN / "quick.sock"
THEMES = CONF / "digitalis" / "themes.json"
CLAUDE_CACHE = RUN / "claude-usage.json"       # written by bin/claude-statusline, Claude Code's status line command

# Nerd Font (Material Design) glyphs
G = {
    "vol": "\U000f057e", "vol_mid": "\U000f0580", "vol_low": "\U000f057f", "vol_off": "\U000f0581",
    "mic": "\U000f036c", "mic_off": "\U000f036d", "head": "\U000f02cb", "speaker": "\U000f04c3",
    "hdmi": "\U000f0379", "sun": "\U000f00e0", "check": "\U000f012c", "lock": "\U000f033e",
    "wifi": ("\U000f092f", "\U000f091f", "\U000f0922", "\U000f0925", "\U000f0928"), "wifi_off": "\U000f092e",
    "bt": "\U000f00af", "bt_on": "\U000f00b1", "refresh": "\U000f0450", "eth": "\U000f0200",
    "sleep": "\U000f0904", "logout": "\U000f0343", "reboot": "\U000f0709", "power": "\U000f0425",
    "mouse": "\U000f037d", "keyboard": "\U000f030c", "phone": "\U000f011c", "dev": "\U000f0d4c",
    "app": "\U000f0387", "music": "\U000f075a", "video": "\U000f0ecf", "play": "\U000f040a",
    "pause": "\U000f03e4", "prev": "\U000f04ae", "next": "\U000f04ad", "claude": "\U000f0674",
    "console": "\U000f018d", "robot": "\U000f167a", "bulb": "\U000f06e9", "speed": "\U000f04c5",
}
# three widths (lists, standard, wide), so sliding along the bar rarely resizes the card; the calendar
# is as wide as its grid
WIDTH = {"audio": 400, "display": 440, "network": 380, "bluetooth": 380, "power": 440, "calendar": 352,
         "media": 400, "system": 400, "ai": 400, "lighting": 400}
BAR_ORDER = ("media", "ai", "system", "network", "bluetooth", "audio", "display", "power", "lighting", "calendar")
TITLE = {"audio": "AUDIO", "display": "DISPLAY", "network": "NETWORK", "bluetooth": "BLUETOOTH",
         "power": "POWER", "calendar": "TIME", "media": "MEDIA", "system": "SYSTEM", "ai": "AI",
         "lighting": "LIGHTING"}


# ─────────────────────────────────────────────────────────────── plumbing
# Every program started from here gets the session's environment without the variables this widget
# was started with for its own drawing (common/env.py): a terminal opened from a panel would hand the
# Intel-only Vulkan driver list to everything run in it.
# nmcli translates its messages and asks scripts to run it in the C locale: Network.explain reads
# them, so nmcli always answers us in English (and we say it in our own words). C.UTF-8, not C: an
# SSID or a password is UTF-8 all the same.
NMCLI = {"LC_ALL": "C.UTF-8"}


def out(*cmd: str, timeout: float = 8, stdin: str | None = None, env: dict | None = None) -> str:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin,
                              env=_env.child_env(env)).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def run(*cmd: str, timeout: float = 40, stdin: str | None = None, env: dict | None = None) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, input=stdin,
                           env=_env.child_env(env))
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def launch(*cmd: str) -> bool:
    """Start a program and leave it be. A thread waits for it, so it doesn't stay a zombie under
    this process once it has exited (nothing else here reaps: a mixer closed hours ago stayed
    <defunct> until some later read happened to start a process). False if it couldn't start."""
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True, env=_env.child_env())
    except OSError:
        return False
    threading.Thread(target=p.wait, daemon=True).start()
    return True


def bg(fn, done=None) -> None:
    """Run fn on a worker thread; hand its result (or exception) to done on the UI thread."""
    def work():
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001 - shown in the panel, never fatal
            res = e
        if done:
            GLib.idle_add(lambda: (done(res), False)[1])
    threading.Thread(target=work, daemon=True).start()


class Latest:
    """Apply only the newest value. A slider drag fires dozens of changes; one worker applies the
    latest and drops the ones in between, so nothing queues up behind the pointer. failed, if given,
    hears on the UI thread what went wrong (None once a value went through again)."""

    def __init__(self, apply, failed=None):
        self.apply, self.val, self.busy, self.failed = apply, None, False, failed
        self.lock = threading.Lock()

    def __call__(self, v) -> None:
        with self.lock:
            self.val = v
            if self.busy:
                return
            self.busy = True
        threading.Thread(target=self._drain, daemon=True).start()

    def _drain(self) -> None:
        while True:
            with self.lock:
                v, self.val = self.val, None
                if v is None:
                    self.busy = False
                    return
            err = None
            try:
                self.apply(v)
            except Exception as e:  # noqa: BLE001 - said under the control when someone listens
                err = e
            if self.failed:
                GLib.idle_add(lambda e=err: (self.failed(e), False)[1])


class Reader:
    """One read at a time, and never an old one over a new one (System.refresh's busy flag, for
    every panel that reads through subprocesses). A tick that lands while a read is still out asks
    for one more when it returns instead of starting a second; stale() marks whatever is out as
    out of date (a command just changed what it was reading), so its result is dropped and read
    again."""

    def __init__(self, read, show):
        self.read, self.show = read, show
        self.busy, self.again, self.gen = False, None, 0

    def __call__(self, *args) -> None:
        if self.busy:
            # one more, not one each: flags (a rescan was asked for) add up
            self.again = args if self.again is None else tuple(a or b for a, b in zip(args, self.again, strict=False))
            return
        self.busy = True
        gen = self.gen
        bg(lambda: self.read(*args), lambda res: self._done(gen, args, res))

    def stale(self) -> None:
        self.gen += 1

    def _done(self, gen: int, args: tuple, res) -> None:
        self.busy = False
        again, self.again = self.again, None
        if gen == self.gen:
            self.show(res)
        elif again is None:
            again = args
        if again is not None:
            self(*again)


ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]|[\x00-\x08\x0b-\x1f]")


def name_it(widget: Gtk.Widget, text: str) -> None:
    """What an icon-only button is called, for screen readers. Not a tooltip: GTK shows a focused
    button's tooltip half a second after Tab reaches it, and on this layer surface it came up as an
    empty box with a shadow beside the card."""
    widget.update_property([Gtk.AccessibleProperty.LABEL], [text])


def last_line(text: str, limit: int = 96) -> str:
    """What a failed command said, in one line: its last non-empty line, without colour codes or
    the "Error:" prefix."""
    lines = [ln.strip() for ln in ANSI.sub("", text or "").splitlines() if ln.strip()]
    line = re.sub(r"^(Error|error|Failed|Warning|digitalis):\s*", "", lines[-1]) if lines else ""
    line = line[:1].upper() + line[1:]
    return line.rstrip(".") if len(line) <= limit else line[:limit - 1].rstrip() + "…"


def hypr(command: str) -> str:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        s.connect(str(path))
        s.sendall(command.encode())
        data = b""
        while chunk := s.recv(65536):
            data += chunk
    return data.decode(errors="replace")


class Cached:
    """A JSON file, parsed again only when it changes: a call costs one stat, so draw functions and
    live refreshes can ask for the palette or the state without reading files."""

    def __init__(self, path: Path):
        self.path, self.key, self.val = path, None, {}

    def get(self) -> dict:
        try:
            st = self.path.stat()
        except OSError:
            return {}
        key = (st.st_mtime_ns, st.st_size, st.st_ino)
        if key != self.key:
            try:
                val = json.loads(self.path.read_text())
            except (OSError, ValueError):          # caught mid-write: keep the last good one
                return self.val
            self.key, self.val = key, val if isinstance(val, dict) else {}
        return self.val


PALETTE = Cached(CURRENT / "palette.json")
STATE_FILE = Cached(STATE)


def state() -> dict:
    return STATE_FILE.get()


def mode_markup(mode: str) -> str:
    """A mode as the bar's tab names it: its glyph and label (◢ SODIUM) in its own accent."""
    return labels.mode_markup((PALETTE.get().get("modes") or {}).get(mode), mode)


def read(p: Path, default: str = "") -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return default


# ─────────────────────────────────────────────────────────────── widgets
def lbl(text: str = "", cls: str | None = None, xalign: float = 0.0, ellipsize: bool = False) -> Gtk.Label:
    l = Gtk.Label(label=text, xalign=xalign)
    if cls:
        for c in cls.split():
            l.add_css_class(c)
    if ellipsize:
        l.set_ellipsize(Pango.EllipsizeMode.END)
        l.set_hexpand(True)
    return l


def box(vertical: bool = False, spacing: int = 0, cls: str | None = None) -> Gtk.Box:
    b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL, spacing=spacing)
    if cls:
        for c in cls.split():
            b.add_css_class(c)
    return b


def spacer() -> Gtk.Box:
    s = Gtk.Box()
    s.set_hexpand(True)
    return s


def press(child: Gtk.Widget, action, cls: str) -> Gtk.Button:
    """A row, a chip or a footer you can press: a button with none of a button's looks (the class
    styles it), so Tab reaches it and Enter or Space works like a click."""
    b = Gtk.Button()
    b.set_child(child)
    for c in ("quick-press", "clickable", *cls.split()):
        b.add_css_class(c)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    return b


def button(text: str, cls: str, action) -> Gtk.Button:
    b = Gtk.Button(label=text)
    for c in cls.split():
        b.add_css_class(c)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    return b


def clear(b: Gtk.Box) -> None:
    while (c := b.get_first_child()) is not None:
        b.remove(c)


def spoken(title: str) -> str:
    """A heading as a screen reader should say it: "WI-FI" is "Wi-fi", not four letters."""
    return title[:1] + title[1:].lower()


def section(title: str, *right: Gtk.Widget) -> Gtk.Box:
    row = box(spacing=8, cls="quick-sec-row")
    row.append(lbl(title, "quick-sec"))
    row.append(spacer())
    for w in right:
        if isinstance(w, Gtk.Switch):            # the switch beside a heading is what the heading names
            name_it(w, spoken(title))
        row.append(w)
    return row


HOLD_S = 10.0            # a control waits for its own command this long at most before live reads move it


class Held:
    """A control you just used keeps what you chose until its command has finished: a live read
    that started before the click, or ran before the command landed, would flip it back and then
    forward again. The handler holds it, the command's done callback settles it (as Slider ignores
    refreshes for a moment after a touch)."""
    waiting, touched = 0, 0.0

    def hold(self) -> None:
        self.waiting += 1
        self.touched = time.monotonic()

    def settle(self) -> None:
        self.waiting = max(0, self.waiting - 1)

    def held(self) -> bool:
        if self.waiting and time.monotonic() - self.touched >= HOLD_S:
            self.waiting = 0                     # its command never came back: the reads take over again
        return self.waiting > 0


class Seg(Gtk.Box, Held):
    """A segmented control: one of several, the chosen one lit in the accent (or, with set_many,
    a row of toggles, each lit while on). set / set_many are ours and always land; display /
    display_many are for live reads and leave a held control alone."""

    def __init__(self, options: list[tuple[str, str]], on_pick, markup: bool = False, per_row: int = 0,
                 name: str = ""):
        """per_row: more options than one row holds go on as rows of that many, each a strip of its
        own; the last option alone takes a whole row (the modes: six names, then CUSTOM). name: what
        the group is called, for screen readers (the heading above it says it on screen)."""
        super().__init__(homogeneous=not per_row, orientation=Gtk.Orientation.VERTICAL if per_row else Gtk.Orientation.HORIZONTAL,
                         accessible_role=Gtk.AccessibleRole.GROUP)
        if name:
            name_it(self, name)
        self.btns: dict[str, Gtk.Button] = {}
        if per_row:
            rows = [options[i:i + per_row] for i in range(0, len(options) - 1, per_row)] + [options[-1:]]
        else:
            rows = [options]
            self.add_css_class("seg")
        for row in rows:
            strip = self
            if per_row:
                strip = Gtk.Box(homogeneous=True)
                strip.add_css_class("seg")
                self.append(strip)
            for key, text in row:
                b = button(text, "seg-btn", lambda k=key: self._pick(k))
                b.get_child().set_use_markup(markup)     # the modes: each name in its own accent
                self.btns[key] = b
                strip.append(b)
        self.on_pick = on_pick

    def _pick(self, key: str) -> None:
        self.hold()
        self.set(key)
        self.on_pick(key)

    def set(self, key: str) -> None:
        self.set_many({key})

    def display(self, key: str) -> None:
        if not self.held():
            self.set_many({key})

    def display_many(self, keys) -> None:
        if not self.held():
            self.set_many(keys)

    def relabel(self, texts: dict[str, str]) -> None:
        for k, text in texts.items():
            b = self.btns.get(k)
            if b and b.get_child().get_label() != text:
                b.get_child().set_label(text)          # (the label keeps its use-markup)

    def set_many(self, keys) -> None:
        for k, b in self.btns.items():
            on = k in keys
            (b.add_css_class if on else b.remove_css_class)("on")
            # the lit one is only a colour on screen: a screen reader hears it as pressed
            # (an int: PyGObject can't put the enum itself in the GValue GTK expects)
            b.update_state([Gtk.AccessibleState.PRESSED],
                           [int(Gtk.AccessibleTristate.TRUE if on else Gtk.AccessibleTristate.FALSE)])


class Toggle(Gtk.Switch, Held):
    """A switch whose programmatic updates don't fire its action, and which live reads leave alone
    while its own command runs."""

    def __init__(self, on_toggle):
        super().__init__(valign=Gtk.Align.CENTER)
        self.set_cursor_from_name("pointer")
        self.on_toggle = on_toggle
        self.hid = self.connect("notify::active", self._toggled)

    def _toggled(self, *_a) -> None:
        self.hold()
        self.on_toggle(self.get_active())

    def display(self, on: bool) -> None:
        if self.held() or self.get_active() == on:
            return
        self.handler_block(self.hid)
        self.set_active(on)
        self.handler_unblock(self.hid)


class Slider(Gtk.Box):
    """Icon button (mute) + scale + value. Live refreshes leave it alone while it is being used."""

    def __init__(self, icon: str, on_change, on_icon=None, lo: float = 0, hi: float = 100, name: str = ""):
        """name: what it sets, for screen readers ("Output volume"); the mute button is "Mute" plus it."""
        super().__init__(spacing=8)
        self.add_css_class("quick-slider")
        self.icon = Gtk.Button(label=icon)
        self.icon.add_css_class("quick-icon")
        if on_icon:
            self.icon.set_cursor_from_name("pointer")
            self.icon.connect("clicked", lambda *_: on_icon())
            name_it(self.icon, f"Mute {name[:1].lower() + name[1:]}" if name else "Mute")
        else:
            self.icon.set_can_target(False)            # a picture, not a control: no hover, no Tab stop
            self.icon.set_focusable(False)
        self.scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, 1)
        if name:
            name_it(self.scale, name)
        self.scale.set_draw_value(False)
        self.scale.set_hexpand(True)
        self.scale.set_cursor_from_name("pointer")
        self.val = lbl("", "quick-val", 1.0)
        self.val.set_width_chars(5)
        self.touched, self.sync, self.on_change = 0.0, False, on_change
        self.hid = self.scale.connect("value-changed", self._changed)
        for w in (self.icon, self.scale, self.val):
            self.append(w)

    def drop(self) -> None:
        """For a slider about to be thrown away (an app's row when its stream ends). The handler
        above is bound to self and held by our own child, a cycle that runs through GTK where
        Python's collector can't follow it: without this, every such row stayed in memory for good.
        (Not a weak reference instead: PyGObject lets one die as soon as Python holds no other
        reference to the wrapper, while the widget is still on screen.)"""
        if self.hid:
            self.scale.disconnect(self.hid)
            self.hid = 0

    def _changed(self, s: Gtk.Scale) -> None:
        v = round(s.get_value())
        self.val.set_text(f"{v}%")
        if not self.sync:
            self.touched = time.monotonic()
            self.val.remove_css_class("warn")          # moved by hand: back inside the scale
            self.on_change(v)

    def display(self, v: float, text: str | None = None, icon: str | None = None, off: bool = False,
                over: bool = False) -> None:
        """over: the real value is past the slider's end (a volume an app set above 100 %): the
        figure says it, in the warning colour, while the knob stays at the end."""
        if icon:
            self.icon.set_label(icon)
        (self.icon.add_css_class if off else self.icon.remove_css_class)("off")
        if time.monotonic() - self.touched < 1.2:
            return
        self.sync = True
        self.scale.set_value(v)
        self.sync = False
        self.val.set_text(text or f"{round(v)}%")
        (self.val.add_css_class if over else self.val.remove_css_class)("warn")


def item(glyph: str, name: str, tag: str = "", current: bool = False, action=None,
         tag_cls: str = "", extra: Gtk.Widget | None = None) -> tuple[Gtk.Widget, Gtk.Label]:
    """A list row: glyph, name, (something extra,) a tag on the right, in capitals like every tag.
    With an action the row is a button, so the keyboard reaches it. Returns the row and its tag."""
    inner = box(spacing=10)
    inner.append(lbl(glyph, "glyph", 0.5))
    inner.append(lbl(name, "name", 0.0, ellipsize=True))
    if extra is not None:
        inner.append(extra)
    t = lbl(tag.upper(), "quick-tag " + tag_cls, 1.0)
    inner.append(t)
    row = press(inner, action, "quick-row") if action else inner
    if not action:
        row.add_css_class("quick-row")
    if current:
        row.add_css_class("current")
    return row, t


def note(text: str = "", bad: bool = False) -> Gtk.Label:
    """A line of plain words under a row or a control: what went wrong, or why something is off."""
    l = lbl(text, "quick-note" + (" bad" if bad else ""), 0.0)
    l.set_wrap(True)
    l.set_max_width_chars(44)
    l.set_visible(bool(text))
    return l


# ─────────────────────────────────────────────────────────────── panels
class Panel:
    interval = 0          # ms between live refreshes while open (0: none)

    def __init__(self, app: "Quick"):
        self.app = app
        self.last_sub, self.sub_markup = "", False
        self.box = box(True, 0)
        self.body = box(True, 2, "quick-body")
        self.box.append(self.body)
        self.build()

    def build(self) -> None: ...

    def opened(self) -> None:
        self.refresh()

    def refresh(self) -> None: ...

    def closed(self) -> None: ...

    def foot(self, text: str, action, needs: str = "") -> None:
        """A footer that opens something. needs: the program it opens; without it installed there is
        no footer (a click would close the panel and open nothing)."""
        if needs and shutil.which(needs) is None:
            return
        f = box()
        f.append(lbl(text))
        f.append(spacer())
        f.append(lbl("›"))
        self.box.append(press(f, action, "quick-foot"))

    def fail(self, e: Exception) -> None:
        """A read that raised: say so in the header (the last good reading stays in the body)."""
        self.sub(last_line(str(e), 60) or "Couldn't read")

    def open_app(self, *cmd: str) -> None:
        self.app.close()
        launch(*cmd)

    def sub(self, text: str, markup: bool = False) -> None:
        """The header's status. Plain text, or Pango markup (DISPLAY names the mode in its accent)."""
        self.last_sub, self.sub_markup = text, markup    # shown again at once when the panel comes back
        if self.app.current == self.name:
            self.show_sub()

    def show_sub(self) -> None:
        (self.app.sub.set_markup if self.sub_markup else self.app.sub.set_text)(self.last_sub)


def vol_glyph(v: float, muted: bool) -> str:
    if muted or v <= 0:
        return G["vol_off"]
    return G["vol"] if v > 66 else G["vol_mid"] if v > 33 else G["vol_low"]


def parse_vol(s: str) -> tuple[float, bool]:
    m = re.search(r"Volume:\s*([\d.]+)", s)
    return (float(m.group(1)) * 100 if m else 0.0), "MUTED" in s


def stream_vol(node: dict) -> tuple[float, bool] | None:
    """A stream's volume and mute from pw-dump's own Props (what wpctl get-volume prints: the
    loudest channel on the cubic scale). None when the dump doesn't carry them."""
    for pr in ((node.get("info") or {}).get("params") or {}).get("Props") or []:
        ch = pr.get("channelVolumes")
        if ch:
            try:
                return max(float(c) for c in ch) ** (1 / 3) * 100, bool(pr.get("mute"))
            except (TypeError, ValueError):
                return None
    return None


class Audio(Panel):
    name = "audio"
    interval = 900

    def build(self) -> None:
        self.setv: dict[str, Latest] = {}
        self.out = Slider(G["vol"], lambda v: self.set_vol("@DEFAULT_AUDIO_SINK@", v),
                          lambda: self.mute("@DEFAULT_AUDIO_SINK@"), name="Output volume")
        self.mic = Slider(G["mic"], lambda v: self.set_vol("@DEFAULT_AUDIO_SOURCE@", v),
                          lambda: self.mute("@DEFAULT_AUDIO_SOURCE@"), name="Input volume")
        self.sinks, self.sources, self.apps = box(True), box(True), box(True)
        self.keys: dict[str, tuple] = {}
        self.app_sliders: dict[int, Slider] = {}
        self.apps_head = section("APPLICATIONS")
        self.cards = [MediaCard(self.app, "music"), MediaCard(self.app, "video")]
        for w in (*self.cards, section("OUTPUT"), self.out, self.sinks, section("INPUT"), self.mic, self.sources,
                  self.apps_head, self.apps):
            self.body.append(w)
        self.more = note()                       # streams past the six shown
        self.body.append(self.more)
        self.app.media_listeners.append(lambda: [c.update() for c in self.cards])
        self.reader = Reader(self.read, self.show)
        self.foot("Advanced mixer", lambda: self.open_app("pavucontrol"), needs="pavucontrol")

    def set_vol(self, target: str, v: int) -> None:
        if target not in self.setv:
            self.setv[target] = Latest(lambda x, t=target: out("wpctl", "set-volume", "-l", "1.0", t, f"{x / 100:.2f}"))
        self.setv[target](v)

    def act(self, *cmd: str) -> None:
        # whatever is being read now predates the command: drop it and read again once it has run
        self.reader.stale()
        bg(lambda: out(*cmd), lambda _: (self.reader.stale(), self.refresh()))

    def mute(self, target: str) -> None:
        self.act("wpctl", "set-mute", target, "toggle")

    def set_default(self, node: int) -> None:
        self.act("wpctl", "set-default", str(node))

    @staticmethod
    def read() -> dict:
        dump = json.loads(out("pw-dump") or "[]")
        devices, nodes, defaults = {}, [], {}
        for o in dump:
            t = o.get("type", "")
            if t == "PipeWire:Interface:Device":
                devices[o["id"]] = ((o.get("info") or {}).get("props") or {}).get("device.description", "")
            elif t == "PipeWire:Interface:Node":
                nodes.append(o)
            elif t == "PipeWire:Interface:Metadata" and (o.get("props") or {}).get("metadata.name") == "default":
                for m in o.get("metadata") or []:
                    if m.get("key") in ("default.audio.sink", "default.audio.source"):
                        v = m.get("value")
                        defaults[m["key"]] = v.get("name") if isinstance(v, dict) else v

        def nice(p: dict) -> str:
            desc = p.get("node.description") or p.get("node.nick") or p.get("node.name", "?")
            dev = devices.get(int(p.get("device.id", -1) or -1), "")
            rest = desc[len(dev):].strip() if dev and desc.startswith(dev) else desc
            if dev and re.fullmatch(r"(?:Analog|Digital|Pro|Mono|Stereo|Surround|Multichannel|Input|Output"
                                    r"|\(.*?\)|[\d.]+|\s)*", rest):
                return dev
            nick = p.get("node.nick") or ""
            if nick and len(nick) < len(rest) and not dev.startswith(nick):
                return nick
            return rest

        def glyph(p: dict, sink: bool) -> str:
            text = (p.get("node.description", "") + " " + p.get("node.name", "")).lower()
            if "hdmi" in text or "displayport" in text:
                return G["hdmi"]
            if p.get("device.bus") in ("usb", "bluetooth") or re.search(r"head|cloud|buds|pods|earph", text):
                return G["head"]
            return G["speaker"] if sink else G["mic"]

        sinks, sources, apps = [], [], []
        for o in nodes:
            p = (o.get("info") or {}).get("props") or {}
            mc = p.get("media.class", "")
            if mc == "Audio/Sink":
                sinks.append((o["id"], nice(p), glyph(p, True), p.get("node.name") == defaults.get("default.audio.sink")))
            elif mc == "Audio/Source" and not p.get("node.name", "").endswith(".monitor"):
                sources.append((o["id"], nice(p), glyph(p, False), p.get("node.name") == defaults.get("default.audio.source")))
            elif mc == "Stream/Output/Audio":
                name = p.get("application.name") or p.get("node.description") or p.get("node.name") or "app"
                apps.append((o["id"], name, p.get("media.name") or "", stream_vol(o)))
        # two streams of one app (two tabs, a game and its launcher) are told apart by what they play
        twice = {n for _, n, _m, _v in apps if sum(1 for a in apps if a[1] == n) > 1}
        shown = [(i, f"{n}{SEP}{m}" if n in twice and m and m != n else n,
                  v or parse_vol(out("wpctl", "get-volume", str(i)))) for i, n, m, v in apps[:6]]
        return {"sinks": sorted(sinks, key=lambda s: (not s[3], s[1])),
                "sources": sorted(sources, key=lambda s: (not s[3], s[1])),
                # the two defaults through wpctl (a device's volume is its route's, which is what wpctl
                # resolves); the streams from the dump already in hand, not one more process each
                "out": parse_vol(out("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@")),
                "in": parse_vol(out("wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@")),
                "apps": shown, "more": max(0, len(apps) - 6)}

    def refresh(self) -> None:
        for c in self.cards:
            c.tick()
        self.reader()

    def opened(self) -> None:
        for c in self.cards:
            c.update()
        self.refresh()

    def show(self, d) -> None:
        if isinstance(d, Exception):
            self.fail(d)
            return
        # past 100 % (an app may set 150): the knob stays at the end, the figure says the real one,
        # as the bar and the indicator do
        v, muted = d["out"]
        self.out.display(min(v, 100), "muted" if muted else f"{round(v)}%", vol_glyph(v, muted), muted, over=v > 100.5)
        v, muted = d["in"]
        self.mic.display(min(v, 100), "muted" if muted else f"{round(v)}%", G["mic_off"] if muted else G["mic"], muted,
                         over=v > 100.5)
        cur = next((s[1] for s in d["sinks"] if s[3]), "no output")
        self.sub(cur)
        for key, holder, rows in (("sinks", self.sinks, d["sinks"]), ("sources", self.sources, d["sources"])):
            k = tuple(rows)
            if self.keys.get(key) == k:
                continue
            self.keys[key] = k
            clear(holder)
            for node, name, gl, is_def in rows:
                row, _ = item(gl, name, G["check"] if is_def else "", is_def,
                              None if is_def else (lambda n=node: self.set_default(n)), "on")
                holder.append(row)
            if not rows:
                holder.append(lbl("No output devices" if key == "sinks" else "No input devices", "quick-empty"))
        k = tuple((i, n) for i, n, _ in d["apps"])
        if self.keys.get("apps") != k:
            self.keys["apps"] = k
            for old in self.app_sliders.values():
                old.drop()
            clear(self.apps)
            self.app_sliders = {}
            for i, n, _ in d["apps"]:
                r = box(True, 0, "quick-app")
                r.append(lbl(n, "quick-app-name", 0.0, ellipsize=True))
                s = Slider(G["app"], lambda v, t=str(i): self.set_vol(t, v), lambda t=str(i): self.mute(t),
                           name=f"{n} volume")
                r.append(s)
                self.apps.append(r)
                self.app_sliders[i] = s
        self.apps_head.set_visible(bool(d["apps"]))
        more = d.get("more", 0)
        self.more.set_text(f"{more} more in the advanced mixer" if more else "")
        self.more.set_visible(bool(more))
        for i, _n, (v, muted) in d["apps"]:
            s = self.app_sliders.get(i)
            if s:
                s.display(min(v, 100), "muted" if muted else f"{round(v)}%", vol_glyph(v, muted), muted, over=v > 100.5)


_builder = None


def palette_builder():
    """palette/build.py: one hue -> a full mode, the same way the CLI builds custom modes."""
    global _builder
    if _builder is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("digitalis_palette", REPO / "palette" / "build.py")
        _builder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_builder)
    return _builder


def load_themes() -> dict:
    try:
        th = json.loads(THEMES.read_text())
    except (OSError, ValueError):
        th = {}
    if not isinstance(th, dict):
        th = {}

    def hue(v, default=None):
        try:
            return int(v) % 360
        except (TypeError, ValueError):
            return default
    # a hand-edited file: an entry without a usable hue is skipped, not raised on every refresh
    saved = th.get("saved") if isinstance(th.get("saved"), dict) else {}
    saved = {str(k): {"hue": hue(v.get("hue"))} for k, v in saved.items() if isinstance(v, dict)}
    return {"hue": hue(th.get("hue"), 200), "saved": {k: v for k, v in saved.items() if v["hue"] is not None}}


class Display(Panel):
    name = "display"
    interval = 1500

    def build(self) -> None:
        self.dev = hw.backlight()                 # the kind the kernel says to prefer, not the first by name
        self.bus = None
        self.bright = Slider(G["sun"], self.set_brightness, lo=1, name="Brightness")
        self.bright_err = note(bad=True)           # logind refused (another seat, a device it won't touch)
        self.mode = Seg([(m, mode_markup(m)) for m in (*BUILTIN_MODES, "custom")],
                        lambda m: self.pick_mode(m, held=True), markup=True, per_row=3, name="Mode")
        self.picked: str | None = None             # the mode just chosen, until its command has run
        self.saved = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=3,
                                 column_spacing=6, row_spacing=6, homogeneous=True)
        self.saved.add_css_class("quick-saved")
        self.saved_sig = None
        self.custom = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                   transition_duration=PANEL_MS)
        self.custom.set_child(self.build_custom())
        self.wall = Seg([*((k, n.upper()) for k, n in labels.WALLS), ("off", "OFF")],
                        lambda w: self.dg("wall", w, held=self.wall), name="Wallpaper")
        self.fx = Seg([(k, n.upper()) for k, n in labels.FX], lambda f: self.dg("fx", f, held=self.fx),
                      name="Screen effect")
        self.gaps = Toggle(lambda on: self.dg("gaps", "on" if on else "off", held=self.gaps))
        self.perf = Toggle(lambda on: self.dg("perf", "on" if on else "off", held=self.perf))
        rows = [section("BRIGHTNESS"), self.bright, self.bright_err, section("MODE"), self.mode, self.saved,
                self.custom, section("WALLPAPER"), self.wall, section("SCREEN FX"), self.fx,
                section("WINDOW GAPS", self.gaps), section("PERFORMANCE MODE", self.perf)]
        if not self.dev:
            rows = rows[3:]
        for w in rows:
            self.body.append(w)
        self.set_b = Latest(self._apply_brightness, self._brightness_said)
        self.live: subprocess.Popen | None = None      # `digitalis theme live`, while the panel is open

    # custom hue ------------------------------------------------------------------
    def build_custom(self) -> Gtk.Box:
        pb = palette_builder()
        # the trough is the hue wheel itself, at the accent's lightness and chroma
        stops = ", ".join(pb.oklch_to_hex(pb.CUSTOM_L, pb.CUSTOM_C, h) for h in range(0, 361, 20))
        css = Gtk.CssProvider()
        css.load_from_string(f"scale.hue trough {{ background-image: linear-gradient(to right, {stops}); }}")
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        b = box(True, 4, "quick-custom")
        row = box(spacing=8, cls="quick-slider")
        self.hue_dot = lbl("", "quick-hue-dot", 0.5)
        self.hue = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 359, 1)
        self.hue.add_css_class("hue")
        name_it(self.hue, "Custom colour hue")
        self.hue.set_draw_value(False)
        self.hue.set_hexpand(True)
        self.hue.set_cursor_from_name("pointer")
        self.hue_val = lbl("", "quick-val", 1.0)
        self.hue_val.set_width_chars(5)
        self.hue_sync, self.hue_touched, self.hue_scale, self.hue_settle = False, 0.0, [], 0
        self.hue_down = False                      # a button is down on the slider
        self.hue_sent: int | None = None           # the last hue given to the live process
        self.hue.connect("value-changed", self.hue_changed)
        # the slider's own gestures keep the button events, so they are watched on their way in
        buttons = Gtk.EventControllerLegacy()
        buttons.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        buttons.connect("event", self.hue_button)
        self.hue.add_controller(buttons)
        # the process the slider talks to (digitalis theme live) is started as the pointer reaches
        # the slider: on every open it was an interpreter per visit, hover peeks over the mode tab
        # included. A keyboard step that comes first starts it itself (tell_live)
        near = Gtk.EventControllerMotion()
        near.connect("enter", lambda *_: self.tell_live(""))
        self.hue.add_controller(near)
        for w in (self.hue_dot, self.hue, self.hue_val):
            row.append(w)
        # the whole accent scale for this hue, as slanted segments: what the desktop is about to become
        self.strip = Gtk.DrawingArea(content_height=12, hexpand=True)
        self.strip.add_css_class("quick-strip")
        self.strip.set_draw_func(self.draw_strip)
        srow = box(spacing=8, cls="quick-name")
        self.name_entry = Gtk.Entry(hexpand=True, placeholder_text="name this colour")
        self.name_entry.connect("activate", lambda *_: self.save())
        srow.append(self.name_entry)
        srow.append(button("SAVE", "quick-btn", self.save))
        self.save_msg = note(bad=True)
        for w in (row, self.strip, srow, self.save_msg):
            b.append(w)
        return b

    def show_hue(self, h: int) -> None:
        """Dot, value and preview follow the slider at once; the desktop catches up behind."""
        pb = palette_builder()
        tok = pb.custom_mode("custom", h)
        self.hue_scale = [tok[f"a{i}"] for i in range(1, 13)]
        # the accent as the bar's tab writes it (primary_text), on the dot and on CUSTOM above
        self.hue_dot.set_markup(f'<span foreground="{tok["primary_text"]}">{tok.get("glyph") or "◢"}</span>')
        self.mode.relabel({"custom": labels.mode_markup(tok, "custom")})
        self.hue_val.set_text(f"{h}°")
        self.strip.queue_draw()

    def draw_strip(self, _area, cr, w: int, h: int) -> None:
        if not self.hue_scale:
            return
        n, gap, cut = len(self.hue_scale), 3.0, h * 0.36        # 20° slant
        seg = (w - cut - gap * (n - 1)) / n
        for i, hexv in enumerate(self.hue_scale):
            r, g, b = (int(hexv[k:k + 2], 16) / 255 for k in (1, 3, 5))
            x = i * (seg + gap)
            cr.set_source_rgb(r, g, b)
            cr.move_to(x + cut, 0)
            cr.line_to(x + cut + seg, 0)
            cr.line_to(x + seg, h)
            cr.line_to(x, h)
            cr.close_path()
            cr.fill()

    def hue_changed(self, s: Gtk.Scale) -> None:
        h = round(s.get_value())
        self.show_hue(h)
        if self.hue_sync:
            return
        self.hue_touched = time.monotonic()
        self.mode.set("custom")
        self.mark_saved(None)
        if h != self.hue_sent:
            self.app.steady(True)
            self.tell_live(str(h))             # the desktop follows while it moves
            self.hue_sent = h
        # the full re-theme (GTK and icon themes, the whole cursor theme, Hyprland's reload) runs
        # once, when the slider is let go; keys and the scroll wheel have no letting go, so a pause
        self.settle_in(1500 if self.hue_down else 450)

    def hue_button(self, _c, event) -> bool:
        kind = event.get_event_type()
        if kind == Gdk.EventType.BUTTON_PRESS:
            self.hue_down = True
        elif kind in (Gdk.EventType.BUTTON_RELEASE, Gdk.EventType.TOUCH_END, Gdk.EventType.TOUCH_CANCEL):
            self.hue_down = False
            if self.hue_settle:                # it moved during this press: settle now, not after a pause
                self.settle_in(60)
        return False

    def settle_in(self, ms: int) -> None:
        if self.hue_settle:
            GLib.source_remove(self.hue_settle)
        self.hue_settle = GLib.timeout_add(ms, self._settle_hue)

    def tell_live(self, line: str) -> None:
        """A line for `digitalis theme live` (a hue while the slider moves, `settle HUE` when it is
        let go). One process for the whole drag: it applies the newest hue it has been sent and
        drops the ones before, and the settle runs in it after the last of them, so nothing queues
        up behind the pointer and no late preview can land on top of the final colours. Started
        when the pointer reaches the slider; started here if it isn't running."""
        for _try in (0, 1):
            if self.live is None or self.live.poll() is not None:
                try:
                    # (it restarts the bar and the residents it themes: they must not inherit our pins)
                    self.live = subprocess.Popen([DG, "theme", "live"], stdin=subprocess.PIPE,
                                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                 start_new_session=True, env=_env.child_env())
                except OSError:
                    self.live = None
                    return
            if not line:
                return
            try:
                self.live.stdin.write(line.encode() + b"\n")
                self.live.stdin.flush()
                return
            except (OSError, ValueError):
                self.live = None                # it went away under us: once more, with a new one

    def _settle_hue(self) -> bool:
        self.hue_settle = 0
        h = round(self.hue.get_value())
        self.hue_sent = None
        self.tell_live(f"settle {h}")
        self.app.steady(False)
        return False

    def opened(self) -> None:
        super().opened()

    def closed(self) -> None:
        if self.hue_settle:                     # closed before the pause was over: settle now
            GLib.source_remove(self.hue_settle)
            self._settle_hue()
        self.hue_down = False
        if self.live is not None:               # stdin closed: it finishes what it was sent, then leaves
            try:
                self.live.stdin.close()
            except OSError:
                pass
            live, self.live = self.live, None
            threading.Thread(target=live.wait, daemon=True).start()

    def save(self) -> None:
        name = self.name_entry.get_text().strip()
        if not name:
            self.say("Type a name first")
            return
        h = round(self.hue.get_value())

        def done(res) -> None:
            ok, out = res if isinstance(res, tuple) else (False, str(res))
            if ok:
                self.name_entry.set_text("")
                self.say("")
                self.app.load_css()
            else:
                self.say(last_line(out) or "Couldn't save")
            self.refresh()
        bg(lambda: run(DG, "theme", "save", name, str(h)), done)

    def say(self, text: str) -> None:
        self.save_msg.set_text(text)
        self.save_msg.set_visible(bool(text))

    # saved custom modes ------------------------------------------------------------
    def chips(self, saved: dict, current: str) -> None:
        sig = (tuple((k, v["hue"]) for k, v in saved.items()), current)
        if sig == self.saved_sig:
            return
        self.saved_sig = sig
        self.saved.remove_all()
        self.chip_rows = {}
        pb = palette_builder()
        for name, v in saved.items():
            chip = box(cls="quick-chip")
            # a saved colour is a mode: its glyph and name in its own accent, as on the bar's tab
            tok = pb.custom_mode(name, v["hue"])
            accent = f'<span foreground="{tok["primary_text"]}">%s</span>'
            dot = lbl("", "dot", 0.5)
            dot.set_markup(accent % (tok.get("glyph") or "◢"))
            pick = box(spacing=6)
            pick.append(dot)
            tag = lbl("", "name", 0.0, ellipsize=True)
            tag.set_markup(accent % GLib.markup_escape_text(str(tok.get("label") or name).upper()))
            pick.append(tag)
            use = press(pick, lambda n=name: self.pick_mode(n), "quick-chip-pick")
            use.set_hexpand(True)
            chip.append(use)
            x = button("×", "quick-chip-x", lambda n=name: self.remove(n))
            name_it(x, f"Remove {name}")
            chip.append(x)
            self.chip_rows[name] = (chip, x)
            self.saved.append(chip)
            chip.get_parent().set_focusable(False)       # Tab goes to the chip's two buttons, not its cell
        self.mark_saved(current)
        self.saved.set_visible(bool(saved))

    def mark_saved(self, current: str | None) -> None:
        for name, (chip, _x) in getattr(self, "chip_rows", {}).items():
            (chip.add_css_class if name == current else chip.remove_css_class)("on")

    def remove(self, name: str) -> None:
        chip, x = self.chip_rows[name]
        if not chip.has_css_class("armed"):          # a second click within 3 s removes it
            chip.add_css_class("armed")
            x.set_label("REMOVE")
            GLib.timeout_add(3000, lambda: (chip.remove_css_class("armed"), x.set_label("×"), False)[2])
            return
        bg(lambda: run(DG, "theme", "remove", name), lambda _: (self.app.load_css(), self.refresh()))

    def pick_mode(self, m: str, held: bool = False) -> None:
        # a settle still waiting from the slider would come after this and bring custom back
        if self.hue_settle:
            GLib.source_remove(self.hue_settle)
            self.hue_settle, self.hue_sent = 0, None
            self.app.steady(False)
        # a saved colour is a custom mode: CUSTOM is lit and its editor open, the chip says which
        self.mode.set(m if m in (*BUILTIN_MODES, "custom") else "custom")
        self.mark_saved(m)
        self.custom.set_reveal_child(m not in BUILTIN_MODES)
        self.picked = m
        if not held:                           # from a chip: the segment didn't hold itself
            self.mode.hold()
        self.dg("theme", m, css=True, held=self.mode)

    # -------------------------------------------------------------------------------
    def dg(self, *args: str, css: bool = False, held: Held | None = None) -> None:
        """Run a digitalis command; the control that asked keeps its place until it has finished."""
        def done(_res) -> None:
            if held is not None:
                held.settle()
                if held is self.mode and not self.mode.held():
                    self.picked = None
            if css:
                self.app.load_css()
            self.refresh()
        bg(lambda: run(DG, *args), done)

    def _apply_brightness(self, pct: int) -> None:
        mx = int(read(self.dev / "max_brightness", "1"))
        if self.bus is None:
            self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        # never level 0: a backlight with a handful of steps (acpi_video's 7 to 15) rounds 1-7 % down
        # to it, and on some panels 0 is off, not dim
        level = max(1, round(mx * pct / 100))
        self.bus.call_sync("org.freedesktop.login1", "/org/freedesktop/login1/session/auto",
                           "org.freedesktop.login1.Session", "SetBrightness",
                           GLib.Variant("(ssu)", ("backlight", self.dev.name, level)),
                           None, Gio.DBusCallFlags.NONE, 2000, None)

    def _brightness_said(self, err: Exception | None) -> None:
        """What logind said to the last brightness set: a refusal shows under the slider (the slider
        moved, the screen didn't), and goes once one goes through."""
        text = ""
        if err is not None:
            msg = err.message if isinstance(err, GLib.Error) else str(err)
            text = "Couldn't set the brightness: " + (last_line(msg.split(": ", 1)[-1], 80) or "no answer")
        self.bright_err.set_text(text)
        self.bright_err.set_visible(bool(text))

    def set_brightness(self, pct: int) -> None:
        if self.dev:
            self.set_b(max(1, pct))

    def refresh(self) -> None:
        st = state()
        th = load_themes()
        mode = st.get("mode", "orange")
        self.mode.relabel({m: mode_markup(m) for m in BUILTIN_MODES})     # the palette names and colours them
        dragging = time.monotonic() - self.hue_touched < 1.5
        if self.mode.held():                    # a mode was just picked and is still being applied:
            mode = self.picked or mode          # show that one, not the one state.json still names
        if not dragging:
            self.mode.set(mode if mode in BUILTIN_MODES else "custom")
            self.custom.set_reveal_child(mode not in BUILTIN_MODES)
            self.hue_sync = True
            hue = th["saved"][mode]["hue"] if mode in th["saved"] else th["hue"]
            if round(self.hue.get_value()) != hue or not self.hue_scale:
                self.hue.set_value(hue)
                self.show_hue(hue)
            self.hue_sync = False
        self.chips(th["saved"], "custom" if dragging else mode)
        self.wall.display(st.get("wall", "lidar") if st.get("wall_on", True) else "off")
        self.fx.display(st.get("fx", "off"))
        self.gaps.display(bool(st.get("gaps", True)))
        self.perf.display(bool(st.get("perf", False)))
        name = mode_markup(mode)                  # the mode as the bar's tab writes it (◢ SODIUM), not a state
        if self.dev:
            try:
                b = int(read(self.dev / "brightness", "0")) * 100 / max(1, int(read(self.dev / "max_brightness", "1")))
            except ValueError:
                b = 0.0
            self.bright.display(b)
            self.sub(f"{round(b)}%{SEP}{name}", markup=True)
        else:
            self.sub(name, markup=True)           # no backlight (a desktop): the mode alone


def nm_split(line: str) -> list[str]:
    """nmcli -t fields: ':' separates, '\\:' is a literal colon."""
    return [f.replace("\\:", ":").replace("\\\\", "\\") for f in re.split(r"(?<!\\):", line)]


class Network(Panel):
    name = "network"
    interval = 5000
    SSIDS: dict[str, str] = {}                 # saved profile uuid -> its SSID: asked once, not on every read

    def build(self) -> None:
        self.scanned = -1e9                        # when a fresh Wi-Fi scan was last asked for
        self.wifi = Toggle(self.set_wifi)
        self.rescan = button(G["refresh"], "quick-icon", lambda: self.refresh(rescan=True))
        name_it(self.rescan, "Scan again")
        self.status = lbl("", "quick-status", 0.0, ellipsize=True)
        self.list = box(True)
        self.pending: dict[str, str] = {}          # ssid -> message shown in its row
        self.errors: dict[str, str] = {}           # ssid -> what its last action said, until the next one
        self.problem = ""                          # the same for the Wi-Fi switch
        self.asking: str | None = None             # ssid whose password box is open
        self.rows: dict[str, tuple] = {}           # ssid -> (wrap, row, glyph, tag, note)
        self.order = None
        self.seen: list[str] = []                  # networks in the order first seen since the panel opened
        self.d: dict | None = None
        self.reader = Reader(self.read, self.show)
        # The password box is built once and moved under the row that asks. A live read updates the
        # rows in place and never rebuilds the list while the box is open, so what has been typed
        # (and the focus) survives every refresh.
        self.pass_entry = Gtk.PasswordEntry(show_peek_icon=True, hexpand=True)
        self.pass_entry.set_property("placeholder-text", "Password")
        self.pass_entry.connect("activate", lambda *_: self.connect_to())
        self.pass_box = box(spacing=8, cls="quick-pass")
        self.pass_box.append(self.pass_entry)
        self.pass_box.append(button("CONNECT", "quick-btn", self.connect_to))
        self.wifi_head = section("WI-FI", self.rescan, self.wifi)
        for w in (self.wifi_head, self.status, self.list):
            self.body.append(w)
        self.foot("Connection editor", lambda: self.open_app("nm-connection-editor"), needs="nm-connection-editor")

    def set_wifi(self, on: bool) -> None:
        self.reader.stale()

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.problem = "" if ok else (last_line(said) or "Couldn't switch Wi-Fi")
            self.wifi.settle()
            self.reader.stale()                    # a read that ran beside the command saw the old state
            self.refresh()
        bg(lambda: run("nmcli", "radio", "wifi", "on" if on else "off", env=NMCLI), done)

    @classmethod
    def read(cls, rescan: bool = False) -> dict:
        on = out("nmcli", "-t", "-f", "WIFI", "g", env=NMCLI).strip() == "enabled"
        dev, eth = "", ""
        for line in out("nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "dev", env=NMCLI).splitlines():
            f = nm_split(line)
            if len(f) < 3:
                continue
            if f[1] == "wifi" and not dev:
                dev = f[0]
            elif f[1] == "ethernet" and f[2] == "connected":
                eth = f[0]
        ip = ""
        for d in (eth, dev):
            if d and not ip:
                ip = out("nmcli", "-g", "IP4.ADDRESS", "dev", "show", d, env=NMCLI).split("/")[0].split("|")[0].strip()
        nets: dict[str, dict] = {}
        # the radio can be "enabled" with no Wi-Fi adapter at all (a desktop on a cable): nothing to scan
        if on and dev:
            if rescan:      # ask for a fresh scan and wait for it; the list below is NM's cache
                run("nmcli", "dev", "wifi", "rescan", timeout=4, env=NMCLI)
                time.sleep(2.5)
            for line in out("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY", "dev", "wifi", "list",
                            "--rescan", "no", env=NMCLI).splitlines():
                f = nm_split(line)
                if len(f) < 4 or not f[1]:
                    continue
                n = nets.setdefault(f[1], {"ssid": f[1], "signal": 0, "secure": False, "used": False,
                                           "enterprise": False})
                try:
                    n["signal"] = max(n["signal"], int(f[2] or 0))
                except ValueError:
                    pass
                n["secure"] = n["secure"] or f[3] not in ("", "--")
                n["enterprise"] = n["enterprise"] or "802.1X" in f[3]
                n["used"] = n["used"] or f[0] == "*"
        saved: dict[str, str] = {}
        seen = set()
        for line in out("nmcli", "-t", "-f", "UUID,TYPE", "con", "show", env=NMCLI).splitlines():
            f = nm_split(line)
            if len(f) >= 2 and f[1] == "802-11-wireless":
                seen.add(f[0])
                if f[0] not in cls.SSIDS:          # one nmcli per profile not met before, not per read
                    cls.SSIDS[f[0]] = out("nmcli", "-g", "802-11-wireless.ssid", "con", "show", f[0], env=NMCLI).strip()
                if cls.SSIDS[f[0]]:
                    saved[cls.SSIDS[f[0]]] = f[0]
        for uuid in set(cls.SSIDS) - seen:         # a profile that was deleted
            del cls.SSIDS[uuid]
        return {"on": on, "dev": dev, "eth": eth, "ip": ip, "saved": saved, "rescan": rescan,
                "nets": sorted(nets.values(), key=lambda n: (not n["used"], -n["signal"]))[:12]}

    def opened(self) -> None:
        self.refresh()                     # the cached list, at once
        # then a fresh scan fills in behind it (one read at a time): the first time, and when the
        # last is 45 s old. A scan takes the radio off its channel, and this panel also opens when
        # the pointer only rests on the bar; the refresh button always scans. Not on a machine the
        # last read found without a Wi-Fi adapter
        if time.monotonic() - self.scanned > 45 and not (self.d and not self.d["dev"]):
            self.refresh(rescan=True)

    def refresh(self, rescan: bool = False) -> None:
        if rescan:
            self.scanned = time.monotonic()
            self.rescan.add_css_class("spin")
        self.reader(rescan)

    def stable(self, nets: list[dict]) -> list[dict]:
        """The networks in the order they were first seen while the panel is open: signal strength
        changes all the time, and re-sorting by it moved a row away just as it was clicked (and the
        keyboard's place with it). The first read sorts (connected, then strongest); a network
        found later goes at the end, one gone leaves its place."""
        by = {n["ssid"]: n for n in nets}
        self.seen = [s for s in self.seen if s in by] + [n["ssid"] for n in nets if n["ssid"] not in self.seen]
        return [by[s] for s in self.seen]

    def show(self, d) -> None:
        if isinstance(d, Exception) or d.get("rescan"):
            self.rescan.remove_css_class("spin")
        if isinstance(d, Exception):
            self.fail(d)
            return
        d = {**d, "nets": self.stable(d["nets"])}
        self.d = d
        # no Wi-Fi adapter: no switch, no scan button, no list, only the wired state, said plainly
        wifi = bool(d["dev"])
        for w in (self.wifi_head, self.list):
            w.set_visible(wifi)
        self.wifi.display(d["on"])
        self.rescan.set_sensitive(d["on"])
        used = next((n for n in d["nets"] if n["used"]), None)
        parts = []
        if d["eth"]:
            parts.append(f"Wired{SEP}{d['eth']}")
        if used:
            parts.append(f"{used['ssid']}{SEP}{used['signal']}%")
        if d["ip"]:
            parts.append(d["ip"])
        idle = "Not connected" if d["on"] else "Wi-Fi is off"
        if not wifi:
            idle = f"Not connected{SEP}no Wi-Fi adapter"
            if parts:
                parts.append("no Wi-Fi adapter")
        self.status.set_text(self.problem or (SEP.join(parts) if parts else idle))
        (self.status.add_css_class if self.problem else self.status.remove_css_class)("bad")
        self.sub(used["ssid"] if used else ("wired" if d["eth"] else "offline"))
        self.render()

    def render(self) -> None:
        d = self.d
        if not d:
            return
        nets = d["nets"]
        if not d["on"]:
            self.asking = None                     # Wi-Fi went off under an open password box
        order = (tuple(n["ssid"] for n in nets), d["on"])
        # the list is rebuilt only when the set or order of networks changes, and never under an open
        # password box: until it closes, rows that are still there update in place and new ones wait
        typing = self.asking is not None and self.asking in self.rows
        if order != self.order and not typing:
            self.rebuild(nets, order)
        by_ssid = {n["ssid"]: n for n in nets}
        for ssid, (_wrap, row, glyph, tag, nt) in self.rows.items():
            n = by_ssid.get(ssid)
            if n is None:
                continue
            err = self.errors.get(ssid, "")
            if ssid in self.pending:
                text, cls = self.pending[ssid], ""
            elif err:
                text, cls = "failed", "bad"
            elif n["used"]:
                text, cls = "connected", "on"
            elif ssid in d["saved"]:
                text, cls = "saved", ""
            else:
                text, cls = (G["lock"] if n["secure"] else "open"), ""
            glyph.set_text(G["wifi"][min(4, 1 + n["signal"] // 25)])
            tag.set_text(text.upper())
            for c in ("on", "bad"):
                (tag.add_css_class if c == cls else tag.remove_css_class)(c)
            (row.add_css_class if n["used"] else row.remove_css_class)("current")
            nt.set_text(err)
            nt.set_visible(bool(err))
        self.place_pass()

    def rebuild(self, nets: list[dict], order) -> None:
        self.unparent_pass()
        clear(self.list)
        self.rows = {}
        for n in nets:
            ssid = n["ssid"]
            wrap = box(True)
            row, tag = item("", ssid, "", False, lambda s=ssid: self.pick(s))
            nt = note(bad=True)
            nt.add_css_class("under-row")
            wrap.append(row)
            wrap.append(nt)
            self.list.append(wrap)
            self.rows[ssid] = (wrap, row, row.get_child().get_first_child(), tag, nt)
        if not nets and self.d["on"]:
            self.list.append(lbl("No networks found", "quick-empty"))
        self.order = order
        if self.asking not in self.rows:
            self.asking = None

    def unparent_pass(self) -> None:
        parent = self.pass_box.get_parent()
        if parent is not None:
            parent.remove(self.pass_box)

    def place_pass(self) -> None:
        """The password box under the row that asks for it; put away (and emptied) when none does."""
        want = self.rows.get(self.asking) if self.asking else None
        if want is None:
            self.unparent_pass()
            self.pass_entry.set_text("")           # a password never waits in a hidden field
            return
        if self.pass_box.get_parent() is not want[0]:
            self.unparent_pass()
            want[0].insert_child_after(self.pass_box, want[1])
            GLib.idle_add(lambda: (self.pass_entry.grab_focus(), False)[1])

    def pick(self, ssid: str) -> None:
        d = self.d
        n = next((n for n in d["nets"] if n["ssid"] == ssid), None) if d else None
        if not n or ssid in self.pending:
            return
        failed = ssid in self.errors
        self.errors.clear()                        # an error stays until the next thing you do
        if self.asking == ssid:
            self.asking = None
            self.render()
        elif n["used"]:
            self.do(ssid, "disconnecting…", "nmcli", "dev", "disconnect", d["dev"])
        elif n["enterprise"] and ssid not in d["saved"]:
            # 802.1X wants an identity and often a certificate: a job for the editor, not one field
            if shutil.which("nm-connection-editor"):
                self.open_app("nm-connection-editor")
            else:
                self.errors[ssid] = "Needs a username and certificate: nm-connection-editor isn't installed"
                self.render()
        elif ssid in d["saved"] and not (failed and n["secure"] and not n["enterprise"]):
            self.do(ssid, "connecting…", "nmcli", "con", "up", "uuid", d["saved"][ssid])
        elif not n["secure"]:
            self.do(ssid, "connecting…", "nmcli", "dev", "wifi", "connect", ssid)
        else:
            self.asking = ssid
            self.render()

    def connect_to(self) -> None:
        ssid, pw = self.asking, self.pass_entry.get_text()
        if not ssid or not pw:
            return
        self.asking = None
        # the password goes in on stdin (--ask), never on a command line other processes can read;
        # for a saved network nmcli finds its profile and stores the new password in it
        self.do(ssid, "connecting…", "nmcli", "--ask", "dev", "wifi", "connect", ssid, stdin=pw + "\n")

    @staticmethod
    def explain(said: str) -> str:
        low = said.lower()
        if "secrets were required" in low or "no secrets" in low:
            return "Wrong password"
        if "psk" in low and "invalid" in low:
            return "A Wi-Fi password has 8 to 63 characters"
        if "no network with ssid" in low:
            return "Out of range"
        return last_line(said) or "Couldn't connect"

    def do(self, ssid: str, msg: str, *cmd: str, stdin: str | None = None) -> None:
        self.pending[ssid] = msg
        self.errors.pop(ssid, None)
        self.reader.stale()
        self.render()

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.pending.pop(ssid, None)
            if not ok:
                self.errors[ssid] = self.explain(said)
                n = next((n for n in (self.d or {}).get("nets", []) if n["ssid"] == ssid), None)
                # a password that no longer works (changed on the router): ask for it again, here
                if self.errors[ssid] == "Wrong password" and n and not n["enterprise"] and self.asking is None \
                        and self.app.shown and self.app.current == self.name:
                    self.asking = ssid
            self.reader.stale()
            self.render()
            self.refresh()
        bg(lambda: run(*cmd, stdin=stdin, timeout=45, env=NMCLI), done)

    def closed(self) -> None:
        self.asking = None
        self.errors.clear()
        self.place_pass()
        self.order = None
        self.seen = []                             # opened again, the list is sorted afresh


AGENT_PATH = "/org/digitalis/quick/agent"
AGENT_XML = """<node><interface name="org.bluez.Agent1">
  <method name="Release"/>
  <method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
  <method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
  <method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
  <method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
  <method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
  <method name="RequestAuthorization"><arg type="o" direction="in"/></method>
  <method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
  <method name="Cancel"/>
</interface></node>"""


class Bluetooth(Panel):
    name = "bluetooth"
    interval = 2500
    BLUEZ_MS = 2000                            # one D-Bus call, on a worker thread, with this timeout
    ABSENT_S = 15.0                            # no adapter: look again this often, not every tick
    system_bus: Gio.DBusConnection | None = None

    def build(self) -> None:
        self.power = Toggle(self.set_power)
        self.scan = button(G["refresh"], "quick-icon", self.start_scan)       # NETWORK's rescan, the same icon
        name_it(self.scan, "Scan for devices")
        self.list, self.near = box(True), box(True)
        self.near_head = section("NEARBY")
        self.pending: dict[str, str] = {}
        self.errors: dict[str, str] = {}           # mac -> what its last action said, until the next one
        self.problem = note(bad=True)              # the same for the power switch
        self.scan_until = 0.0
        self.scanning = False
        self.key = None
        self.d: dict | None = None
        self.read_at = -1e9
        self.near_seen: list[str] = []             # NEARBY in the order first seen while open (see stable)
        self.reader = Reader(self.read, self.show)
        # pairing asks us (as bluez's agent) to show or confirm a code: said here, with the answer
        self.agent_id = 0
        self.pairing: str | None = None            # the device being paired: the agent answers for it alone
        self.refused = False                       # and its code was turned down here (CANCEL)
        self.asked = None                          # (method, invocation) waiting for CONFIRM / CANCEL
        self.ask_text = note()
        self.ask_text.add_css_class("lead")
        self.ask_entry = Gtk.Entry(hexpand=True, placeholder_text="the code the device shows",
                                   input_purpose=Gtk.InputPurpose.DIGITS)
        self.ask_entry.connect("activate", lambda *_: self.answer(True))
        self.ask_ok = button("CONFIRM", "quick-btn", lambda: self.answer(True))
        self.ask_no = button("CANCEL", "quick-btn", lambda: self.answer(False))
        ask_row = box(spacing=8, cls="quick-pass")
        for w in (self.ask_entry, spacer(), self.ask_ok, self.ask_no):
            ask_row.append(w)
        self.ask_row = ask_row
        self.ask = box(True)
        self.ask.append(self.ask_text)
        self.ask.append(ask_row)
        self.ask.set_visible(False)
        # the tab above already says BLUETOOTH: the switch sits with the list it governs
        self.head = section("DEVICES", self.scan, self.power)
        name_it(self.power, "Bluetooth")          # the switch sits under DEVICES, but it is Bluetooth's
        for w in (self.head, self.problem, self.ask, self.list, self.near_head, self.near):
            self.body.append(w)
        self.foot("Bluetooth manager", lambda: self.open_app("blueman-manager"), needs="blueman-manager")

    def set_power(self, on: bool) -> None:
        self.reader.stale()

        def go():
            if on:
                run("rfkill", "unblock", "bluetooth")
            return run("bluetoothctl", "power", "on" if on else "off")

        def done(res) -> None:
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.problem.set_text("" if ok else (last_line(said) or "Couldn't switch Bluetooth"))
            self.problem.set_visible(not ok)
            self.power.settle()
            self.reader.stale()
            self.refresh()
        bg(go, done)

    def start_scan(self) -> None:
        self.scan_until = time.monotonic() + 15
        self.scan.add_css_class("spin")
        launch("bluetoothctl", "--timeout", "15", "scan", "on")
        if not self.scanning:                  # a second click extends the scan, not the refreshes
            self.scanning = True
            GLib.timeout_add(1200, self._scan_tick)

    def _scan_tick(self) -> bool:
        if self.app.current != self.name or not self.app.shown or time.monotonic() > self.scan_until:
            self.scanning = False
            self.scan.remove_css_class("spin")
            return False
        self.refresh()
        return True

    @staticmethod
    def devices(*filt: str) -> dict[str, str]:
        res = {}
        for line in out("bluetoothctl", "devices", *filt).splitlines():
            m = re.match(r"Device ([0-9A-F:]{17}) (.+)", line.strip())
            if m:
                res[m.group(1)] = m.group(2)
        return res

    @classmethod
    def read(cls) -> dict:
        """bluez's object tree in one D-Bus call; through bluetoothctl (one process per paired
        device) where that isn't there or doesn't answer."""
        try:
            return cls.read_bluez()
        except Exception:  # noqa: BLE001 - no bluez on the bus, a timeout, an odd reply: the old way
            cls.system_bus = None
            return cls.read_ctl()

    @classmethod
    def read_bluez(cls) -> dict:
        if cls.system_bus is None or cls.system_bus.is_closed():
            cls.system_bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        objs = cls.system_bus.call_sync("org.bluez", "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects",
                                        None, GLib.VariantType("(a{oa{sa{sv}}})"), Gio.DBusCallFlags.NO_AUTO_START,
                                        cls.BLUEZ_MS, None).unpack()[0]
        adapters = sorted(p for p, ifs in objs.items() if "org.bluez.Adapter1" in ifs)
        if not adapters:
            return {"adapter": False, "powered": False, "devs": [], "near": [], "hci": None}
        hci = adapters[0]
        devs, near = [], []
        for path, ifs in objs.items():
            dev = ifs.get("org.bluez.Device1")
            if dev is None or not path.startswith(hci + "/"):
                continue
            mac = str(dev.get("Address", ""))
            if dev.get("Paired"):
                bat = (ifs.get("org.bluez.Battery1") or {}).get("Percentage")
                devs.append({"mac": mac, "name": str(dev.get("Alias") or dev.get("Name") or mac),
                             "connected": bool(dev.get("Connected")),
                             "battery": int(bat) if bat is not None else None, "icon": str(dev.get("Icon", ""))})
            elif dev.get("Name"):                  # unnamed ones are every phone and beacon walking past
                near.append((-int(dev.get("RSSI", -999)), {"mac": mac, "name": str(dev["Name"])}))
        # every named one, strongest first: show() keeps the order they came in while the panel is open
        return {"adapter": True, "powered": bool(objs[hci]["org.bluez.Adapter1"].get("Powered")), "hci": hci,
                "devs": sorted(devs, key=lambda d: (not d["connected"], d["name"])),
                "near": [d for _rssi, d in sorted(near, key=lambda x: (x[0], x[1]["name"]))][:30]}

    @classmethod
    def read_ctl(cls) -> dict:
        show = out("bluetoothctl", "show", timeout=4)
        if "Controller" not in show:
            return {"adapter": False, "powered": False, "devs": [], "near": [], "hci": None}
        allv, paired = cls.devices(), cls.devices("Paired")
        devs = []
        for mac, name in paired.items():
            info = out("bluetoothctl", "info", mac, timeout=4)
            bat = re.search(r"Battery Percentage: \S+ \((\d+)\)", info)
            icon = re.search(r"Icon: (\S+)", info)
            devs.append({"mac": mac, "name": name, "connected": "Connected: yes" in info,
                         "battery": int(bat.group(1)) if bat else None, "icon": icon.group(1) if icon else ""})
        near = [{"mac": m, "name": n} for m, n in allv.items()
                if m not in paired and n.replace("-", ":") != m]
        return {"adapter": True, "powered": "Powered: yes" in show, "hci": None,
                "devs": sorted(devs, key=lambda d: (not d["connected"], d["name"])), "near": near[:30]}

    def refresh(self) -> None:
        # a machine without Bluetooth: the panel says so, and asks again now and then, not every tick
        if self.d and not self.d.get("adapter", True) and time.monotonic() - self.read_at < self.ABSENT_S:
            return
        self.read_at = time.monotonic()
        self.reader()

    def stable(self, near: list[dict]) -> list[dict]:
        """NEARBY in the order first seen while the panel is open, ten at most: sorted by live signal
        strength, two headsets side by side swapped places as one was clicked, and the other one
        was paired. New ones go at the end; one gone leaves its place."""
        by = {x["mac"]: x for x in near}
        self.near_seen = [m for m in self.near_seen if m in by] + [x["mac"] for x in near if x["mac"] not in self.near_seen]
        return [by[m] for m in self.near_seen[:10]]

    @staticmethod
    def glyph(icon: str) -> str:
        return {"audio-headset": G["head"], "audio-headphones": G["head"], "audio-card": G["speaker"],
                "input-mouse": G["mouse"], "input-keyboard": G["keyboard"], "phone": G["phone"]}.get(icon, G["dev"])

    def show(self, d) -> None:
        if isinstance(d, Exception):
            self.fail(d)
            return
        d = {**d, "near": self.stable(d["near"])}
        self.d = d
        adapter = d.get("adapter", True)
        self.power.display(d["powered"])
        for w in (self.power, self.scan):          # no adapter: nothing to switch or scan with
            w.set_visible(adapter)
        self.scan.set_sensitive(d["powered"])
        n = sum(1 for x in d["devs"] if x["connected"])
        self.sub(f"{n} connected" if n else ("on" if d["powered"] else "off" if adapter else "no adapter"))
        key = (tuple(tuple(x.values()) for x in d["devs"]), tuple(tuple(x.values()) for x in d["near"]),
               tuple(sorted(self.pending.items())), tuple(sorted(self.errors.items())), d["powered"], adapter)
        if key == self.key:
            return
        self.key = key
        clear(self.list)
        clear(self.near)

        def add(holder: Gtk.Box, row: Gtk.Widget, mac: str) -> None:
            holder.append(row)
            if mac in self.errors:
                nt = note(self.errors[mac], bad=True)
                nt.add_css_class("under-row")
                holder.append(nt)
        for x in d["devs"]:
            mac = x["mac"]
            state = self.pending.get(mac) or ("failed" if mac in self.errors else "connected" if x["connected"]
                                               else "paired")
            tag = SEP.join(p for p in (f"{x['battery']}%" if x["battery"] is not None else "", state) if p)
            cls = "bad" if mac in self.errors and mac not in self.pending else "on" if x["connected"] else ""
            row, _ = item(self.glyph(x["icon"]), x["name"], tag, x["connected"],
                          lambda m=mac, c=x["connected"]: self.toggle(m, c), cls)
            add(self.list, row, mac)
        if not d["devs"]:
            self.list.append(lbl("No paired devices" if d["powered"] else "Bluetooth is off" if adapter
                                 else "No Bluetooth adapter", "quick-empty"))
        for x in d["near"]:
            mac = x["mac"]
            failed = mac in self.errors and mac not in self.pending
            row, _ = item(G["bt"], x["name"], self.pending.get(mac) or ("failed" if failed else "pair"), False,
                          lambda m=mac: self.pair(m), "bad" if failed else "")
            add(self.near, row, mac)
        self.near_head.set_visible(bool(d["near"]))

    @staticmethod
    def explain(said: str) -> str:
        low = said.lower()
        if "page-timeout" in low or "page timeout" in low or "host-down" in low or "host is down" in low:
            return "Not in range, or switched off"
        if "authenticationcanceled" in low or "rejected by you" in low:
            return "Cancelled"
        if "authenticationtimeout" in low:
            return "No answer in time: try again, and confirm on both sides"
        if "authentication" in low:
            return "The device refused to pair"
        if "not available" in low:
            return "Not found: scan again"
        return last_line(said) or "It didn't answer"

    def act(self, mac: str, msg: str, fn, after=None) -> None:
        """after: given fn's result on the UI thread first, and returns the one to show."""
        self.errors.clear()                        # an error stays until the next thing you do
        self.pending[mac] = msg
        self.reader.stale()
        self.key = None
        self.show(self.d)

        def done(res) -> None:
            if after is not None:
                res = after(res)
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.pending.pop(mac, None)
            if not ok:
                self.errors[mac] = self.explain(said)
            self.reader.stale()
            self.show(self.d)
            self.refresh()
        bg(fn, done)

    def toggle(self, mac: str, connected: bool) -> None:
        if mac in self.pending:
            return
        verb = "disconnect" if connected else "connect"
        self.act(mac, verb + "ing…", lambda: run("bluetoothctl", "--timeout", "20", verb, mac))

    def pair(self, mac: str) -> None:
        if mac in self.pending or self.pairing:
            return
        hci, bus = (self.d or {}).get("hci"), self.system_bus
        if not hci or bus is None or not self.agent_on(bus):
            def old():                            # bluez not on the bus as expected: as before, no agent
                ok, msg = run("bluetoothctl", "--timeout", "25", "pair", mac)
                if not ok and "AlreadyExists" not in msg:
                    return ok, msg
                run("bluetoothctl", "trust", mac)
                return run("bluetoothctl", "--timeout", "20", "connect", mac)
            self.act(mac, "pairing…", old)
            return
        self.pairing = mac
        dev = f"{hci}/dev_{mac.replace(':', '_')}"

        def call(path: str, iface: str, method: str, args=None, ms: int = 3000):
            return bus.call_sync("org.bluez", path, iface, method, args, None, Gio.DBusCallFlags.NONE, ms, None)

        def go():
            """Paired over D-Bus from this connection, so bluez asks our agent (agent_call) for a
            code: bluetoothctl run without a terminal registers none, and a keyboard's passkey or a
            phone's confirmation had nowhere to go."""
            try:
                call("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent",
                     GLib.Variant("(os)", (AGENT_PATH, "KeyboardDisplay")))
                try:
                    call(dev, "org.bluez.Device1", "Pair", ms=60000)
                except GLib.Error as e:
                    if "AlreadyExists" not in e.message:
                        return False, e.message
                finally:
                    try:
                        call("/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent", GLib.Variant("(o)", (AGENT_PATH,)))
                    except GLib.Error:
                        pass
                call(dev, "org.freedesktop.DBus.Properties", "Set",
                     GLib.Variant("(ssv)", ("org.bluez.Device1", "Trusted", GLib.Variant("b", True))))
                call(dev, "org.bluez.Device1", "Connect", ms=20000)
                return True, ""
            except GLib.Error as e:
                return False, e.message

        def done_pairing(res):
            refused, self.pairing, self.refused = self.refused, None, False
            self.show_ask(None)
            # bluez reports a code turned down here as the device's refusal: it was yours
            return (False, "AuthenticationCanceled") if refused and not (isinstance(res, tuple) and res[0]) else res
        self.refused = False
        self.act(mac, "pairing…", go, after=done_pairing)

    # bluez's agent: the codes pairing shows or asks for --------------------------
    def agent_on(self, bus: Gio.DBusConnection) -> bool:
        """Our org.bluez.Agent1 object on the system bus (registered with bluez only while pairing)."""
        if self.agent_id:
            return True
        try:
            info = Gio.DBusNodeInfo.new_for_xml(AGENT_XML).interfaces[0]
            reg = getattr(bus, "register_object_with_closures2", None) or bus.register_object
            self.agent_id = reg(AGENT_PATH, info, self.agent_call, None, None)
        except (GLib.Error, TypeError):
            self.agent_id = 0
        return bool(self.agent_id)

    def agent_call(self, _conn, _sender, _path, _iface, method: str, params, inv) -> None:
        """bluez asking, on the UI thread. Only about the device being paired from here: anything
        else is refused (a stranger's pairing request is not ours to accept)."""
        args = params.unpack() if params is not None else ()
        if method in ("Release", "Cancel"):
            self.show_ask(None)
            inv.return_value(None)
            return
        mac = str(args[0]).rsplit("/dev_", 1)[-1].replace("_", ":") if args else ""
        if mac != self.pairing:
            inv.return_dbus_error("org.bluez.Error.Rejected", "Not pairing that device")
            return
        name = next((x["name"] for x in (self.d or {}).get("near", []) + (self.d or {}).get("devs", [])
                     if x["mac"] == mac), "the device")
        if method in ("RequestAuthorization", "AuthorizeService"):
            inv.return_value(None)                    # PAIR on this very device was the asking
        elif method == "RequestConfirmation":
            self.show_ask(("confirm", inv), f"Does {name} show {args[1]:06d}? Confirm on both.")
        elif method == "DisplayPasskey":
            self.show_ask(None, f"Type {args[1]:06d} on {name}, then Enter")
            inv.return_value(None)
        elif method == "DisplayPinCode":
            self.show_ask(None, f"Type {args[1]} on {name}, then Enter")
            inv.return_value(None)
        elif method == "RequestPinCode":
            # an older keyboard: we choose the PIN, and it is typed on the keyboard being paired
            pin = f"{int.from_bytes(os.urandom(3), 'big') % 1000000:06d}"
            self.show_ask(None, f"Type {pin} on {name}, then Enter")
            inv.return_value(GLib.Variant("(s)", (pin,)))
        elif method == "RequestPasskey":
            self.show_ask(("passkey", inv), f"Type the code {name} shows")
        else:
            inv.return_dbus_error("org.bluez.Error.Rejected", "Not supported")

    def show_ask(self, asked, text: str = "") -> None:
        """What pairing needs from you, above the lists (with CONFIRM / CANCEL when it waits for an
        answer); asked None and no text puts it away. A question still open is refused first."""
        if self.asked is not None and asked is not self.asked:
            old, self.asked = self.asked, None
            try:
                old[1].return_dbus_error("org.bluez.Error.Canceled", "Superseded")
            except GLib.Error:
                pass
        self.asked = asked
        self.ask_text.set_text(text)
        self.ask_text.set_visible(bool(text))
        self.ask_row.set_visible(asked is not None)
        self.ask_entry.set_visible(asked is not None and asked[0] == "passkey")
        self.ask_entry.set_text("")
        self.ask.set_visible(bool(text) or asked is not None)

    def answer(self, yes: bool) -> None:
        if self.asked is None:
            return
        kind, inv = self.asked
        self.asked = None
        digits = re.sub(r"\D", "", self.ask_entry.get_text())
        if not yes:
            self.refused = True
            inv.return_dbus_error("org.bluez.Error.Rejected", "Rejected by you")
        elif kind == "passkey":
            if not digits:
                self.asked = (kind, inv)               # nothing typed yet: still asking
                return
            inv.return_value(GLib.Variant("(u)", (int(digits) % 1000000,)))
        else:
            inv.return_value(None)
        self.show_ask(None, "Pairing…" if yes else "")

    def closed(self) -> None:
        self.errors.clear()
        self.near_seen = []                         # opened again, NEARBY is sorted afresh


class Power(Panel):
    name = "power"
    interval = 2000

    def build(self) -> None:
        # every battery of the machine's own, whatever the firmware calls it (BAT0, CMB0, …), and
        # both of a two-battery laptop: their charge and draw add up (a mouse's or headset's don't)
        self.bats = hw.batteries()
        self.bat = self.bats[0] if self.bats else None
        self.reading = False
        # under a BATTERY heading like every other block: the charge, how long it lasts, the draw. What
        # the battery is doing (plugged in, charging) is the header's, said once
        self.pct = lbl("", "quick-big")
        self.state = lbl("", "quick-status quick-num", 0.0)
        self.draw = lbl("", "quick-status quick-num", 0.0)
        info = box(True, 2)
        info.append(self.state)
        info.append(self.draw)
        info.set_valign(Gtk.Align.CENTER)
        top = box(spacing=16)
        top.append(self.pct)
        top.append(info)
        self.level = meter()
        self.profile = Seg([("power-saver", "SAVER"), ("balanced", "BALANCED"), ("performance", "PERFORMANCE")],
                           self.set_profile, name="Power profile")
        self.has_profiles = shutil.which("powerprofilesctl") is not None
        self.profile_reader = Reader(self.read_profile, self.show_profile)
        # idle timing (digitalis idle): plugged in, nothing dims, locks or sleeps by itself by default
        span = lambda k: k.upper() if k == "never" else f"{k[:-1]} {'MIN' if k[-1] == 'm' else 'H'}"   # noqa: E731
        self.ac_seg = Seg([("awake", "STAY AWAKE"), ("same", "LIKE ON BATTERY")],
                          lambda v: self.set_idle("ac", v, self.ac_seg), name="Plugged in")
        self.lock_seg = Seg([(k, span(k)) for k in ("2m", "5m", "10m", "30m", "never")],
                            lambda v: self.set_idle("lock", v, self.lock_seg), name="Lock after")
        self.sleep_seg = Seg([(k, span(k)) for k in ("15m", "30m", "1h", "2h", "never")],
                             lambda v: self.set_idle("sleep", v, self.sleep_seg), name="Sleep after")
        self.batt_hint = (lbl("ON BATTERY", "quick-tag"), lbl("ON BATTERY", "quick-tag"))
        self.arm: dict[str, float] = {}            # risky action -> when its first click armed it
        self.clicked: dict[str, float] = {}        # and when it was last clicked at all
        self.pressed: dict[str, float] = {}        # and when the pointer last pressed it (a click, not a key)
        acts = box(spacing=6, cls="quick-session")
        acts.set_homogeneous(True)
        self.act_btns = {}
        for key, gl, text in (("lock", G["lock"], "LOCK"), ("suspend", G["sleep"], "SLEEP"),
                              ("logout", G["logout"], "LOG OUT"), ("reboot", G["reboot"], "REBOOT"),
                              ("poweroff", G["power"], "SHUT DOWN")):
            b = Gtk.Button()
            b.add_css_class("quick-act")
            inner = box(True, 2)
            inner.append(lbl(gl, "glyph", 0.5))
            t = lbl(text, "word", 0.5)
            inner.append(t)
            b.set_child(inner)
            b.set_cursor_from_name("pointer")
            b.connect("clicked", lambda _b, k=key: self.session(k))
            # the pointer's presses, so a double-click confirms (see session); watched, not claimed
            ptr = Gtk.GestureClick(button=0)
            ptr.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            ptr.connect("pressed", lambda *_a, k=key: self.pressed.__setitem__(k, time.monotonic()))
            b.add_controller(ptr)
            self.act_btns[key] = (b, t, text)
            acts.append(b)
        if self.bat:
            for w in (section("BATTERY"), top, self.level):
                self.body.append(w)
        # without power-profiles-daemon the profile row would be three buttons that do nothing
        for w in (*((section("POWER PROFILE"), self.profile) if self.has_profiles else ()),
                  section("PLUGGED IN"), self.ac_seg,
                  section("LOCK AFTER", self.batt_hint[0]), self.lock_seg,
                  section("SLEEP AFTER", self.batt_hint[1]), self.sleep_seg, section("SESSION"), acts):
            self.body.append(w)
        self.show_idle()

    def show_idle(self) -> None:
        idle = {"lock": "5m", "sleep": "30m", "ac": "awake", **(state().get("idle") or {})}
        self.ac_seg.display(idle["ac"])
        self.lock_seg.display(idle["lock"])
        self.sleep_seg.display(idle["sleep"])
        for h in self.batt_hint:                     # the timings are the battery's while AC stays awake
            h.set_visible(idle["ac"] == "awake" and self.bat is not None)

    def set_idle(self, key: str, value: str, seg: Seg) -> None:
        # writes the setting, rewrites hypridle's config and restarts it (and the charger watcher)
        bg(lambda: run(DG, "idle", key, value), lambda _: (seg.settle(), self.show_idle()))

    @staticmethod
    def read_profile() -> str:
        """The active power profile, asked of the daemon itself: `powerprofilesctl get` is a Python
        program (65 ms of CPU a call, every 2 s while this panel is open); this is a quarter of a
        millisecond. The command is still the fallback."""
        try:
            bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
            for name, path in (("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
                               ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles")):
                try:
                    p = bus.call_sync(name, path, "org.freedesktop.DBus.Properties", "Get",
                                      GLib.Variant("(ss)", (name, "ActiveProfile")), GLib.VariantType("(v)"),
                                      Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
                    if isinstance(p, str) and p:
                        return p
                except GLib.Error:
                    continue
        except GLib.Error:
            pass
        return out("powerprofilesctl", "get").strip()

    def set_profile(self, p: str) -> None:
        self.profile_reader.stale()
        bg(lambda: run("powerprofilesctl", "set", p),
           lambda _: (self.profile.settle(), self.profile_reader.stale(), self.profile_reader()))

    def show_profile(self, p) -> None:
        if isinstance(p, str) and p:
            self.profile.display(p)

    ARM_S = 3.0               # a risky action waits this long for its second click
    ARM_GAP_S = 0.4           # from the keyboard, after a pause this long: Enter held down repeats, and must not confirm

    def session(self, key: str) -> None:
        b, t, text = self.act_btns[key]
        now = time.monotonic()
        if key in ("logout", "reboot", "poweroff"):
            since = now - self.arm.get(key, -1e9)
            quiet = now - self.clicked.get(key, -1e9)
            self.clicked[key] = now
            # a click confirms at once, a double-click included; the keyboard still needs a pause, or
            # Enter held down would arm and confirm in one press (its repeats come 30 a second)
            by_pointer = now - self.pressed.get(key, -1e9) < 1.0
            if since <= self.ARM_S and quiet < self.ARM_GAP_S and not by_pointer:
                return                               # still the key press that armed it (its repeats)
            if since > self.ARM_S:
                self.arm[key] = now
                b.add_css_class("armed")
                t.set_text("SURE?")

                def disarm(at=now):
                    if self.arm.get(key) == at:      # not armed again since
                        b.remove_css_class("armed")
                        t.set_text(text)
                    return False
                GLib.timeout_add(int(self.ARM_S * 1000), disarm)
                return
            self.arm.pop(key, None)
            b.remove_css_class("armed")
            t.set_text(text)
        self.app.close()
        if key == "suspend":
            GLib.timeout_add(220, lambda: (bg(self.lock_then_sleep), False)[1])
            return
        # LOCK runs the lock screen itself (it is one at a time): through `loginctl lock-session`
        # it rested on hypridle passing logind's signal on, and with hypridle gone (it can be killed,
        # or fail to start) the button did nothing at all. What ends the session goes through
        # `digitalis session end`: it closes the windows first (Hyprland 0.53 crashes on exit with
        # one open; bin/digitalis session_end has the story)
        cmd = {"lock": [DG, "lock"], "logout": [DG, "session", "end", "logout"],
               "reboot": [DG, "session", "end", "reboot"], "poweroff": [DG, "session", "end", "poweroff"]}[key]
        GLib.timeout_add(220, lambda: (launch(*cmd), False)[1])

    LOCK_WAIT_S = 4.0         # SLEEP waits this long at most for the lock screen to be up

    @classmethod
    def lock_then_sleep(cls) -> None:
        """SLEEP: lock, wait until the compositor says the session is locked, then suspend, so the
        machine never wakes up unlocked. hypridle's before-sleep lock did this alone, and without
        hypridle the desktop came back open. (A worker thread: it waits.)"""
        if not Hover.locked():
            launch(DG, "lock")
            end = time.monotonic() + cls.LOCK_WAIT_S
            while time.monotonic() < end and not Hover.locked():
                time.sleep(0.1)
        launch("systemctl", "suspend")

    def refresh(self) -> None:
        if self.has_profiles:
            self.profile_reader()
        self.show_idle()
        if not self.bat:
            self.sub("no battery")
        if self.bat and not self.reading:
            self.reading = True                      # the first battery read asks the EC: ~100 ms, never on the UI thread
            bg(self.read_battery, self.show_battery)

    def read_battery(self) -> dict:
        """µW and µWh, added up over every battery. One that reports current and charge (this one:
        no power_now, no energy_*) is converted with its voltage, so the draw and the time left
        still show. The charge and what it is doing are hw.battery()'s, weighted by capacity."""
        d = {"pw": 0, "en": 0, "full": 0}
        for b in self.bats:
            def num(name: str, b=b) -> int:
                try:
                    return abs(int(read(b / name, "0") or 0))
                except ValueError:
                    return 0
            pw, en, full = num("power_now"), num("energy_now"), num("energy_full")
            if not (pw and en and full):
                v = num("voltage_now")
                pw = pw or num("current_now") * v // 10**6
                en = en or num("charge_now") * v // 10**6
                full = full or num("charge_full") * v // 10**6
            d["pw"] += pw
            d["en"] += en
            d["full"] += full
        cap, status = hw.battery() or (0, "Unknown")
        d.update(cap=cap, status=status or "Unknown")
        return d

    def show_battery(self, d) -> None:
        self.reading = False
        if not isinstance(d, dict):
            return
        cap, status, pw, en, full = d["cap"], d["status"], d["pw"], d["en"], d["full"]
        watts = pw / 1e6
        left = ""
        # a reading near zero would promise days: past 99 h the estimate says nothing, so it is left out
        if pw > 0 and status == "Discharging" and en and en / pw < 99:
            left = f"{labels.span(en / pw * 3600)} left"
        elif pw > 0 and status == "Charging" and full > en and (full - en) / pw < 99:
            left = f"Full in {labels.span((full - en) / pw * 3600)}"
        words = labels.battery_word(status)
        self.pct.set_text(f"{cap}%")
        self.state.set_text(left)
        self.state.set_visible(bool(left))
        self.draw.set_text(f"{watts:.1f} W " + ("draw" if status == "Discharging" else "in" if status == "Charging" else "")
                           if watts > 0.05 else "No draw reported")
        self.level.set_value(cap)
        (self.level.add_css_class if cap <= 15 and status == "Discharging" else self.level.remove_css_class)("low")
        self.sub(words)


class Calendar(Panel):
    name = "calendar"
    interval = 1000

    def build(self) -> None:
        self.time = lbl("", "quick-big")
        self.date = lbl("", "quick-status")
        self.cal = Gtk.Calendar()
        self.cal.set_show_week_numbers(True)
        self.cal.add_css_class("quick-cal")
        # do not disturb: mako's "dnd" mode (templates/mako hides everything while it is on)
        self.dnd = Toggle(self.set_dnd)
        self.dnd_reader = Reader(self.read_dnd, self.show_dnd)
        self.dnd_note = note()
        for w in (self.time, self.date, self.cal, section("DO NOT DISTURB", self.dnd), self.dnd_note):
            self.body.append(w)
        self.foot("World clocks, alarms and timers", lambda: self.open_app("gnome-clocks"), needs="gnome-clocks")

    @staticmethod
    def read_dnd() -> bool | None:
        ok, said = run("makoctl", "mode", timeout=3)
        return ("dnd" in said.split()) if ok else None

    def set_dnd(self, on: bool) -> None:
        self.dnd_reader.stale()
        bg(lambda: run("makoctl", "mode", "-a" if on else "-r", "dnd", timeout=3),
           lambda _: (self.dnd.settle(), self.dnd_reader.stale(), self.dnd_reader()))

    def show_dnd(self, on) -> None:
        known = isinstance(on, bool)
        self.dnd.set_sensitive(known)                # no mako running: nothing to switch
        if known:
            self.dnd.display(on)
        self.dnd_note.set_text("Notifications stay hidden while this is on" if known and on
                               else "" if known else "The notification daemon isn't running")
        self.dnd_note.set_visible(not known or on)

    def opened(self) -> None:
        now = GLib.DateTime.new_now_local()
        # GTK 4.20 renamed select_day (the old name warns into quick.log every time the panel opens)
        (self.cal.set_date if hasattr(self.cal, "set_date") else self.cal.select_day)(now)
        self.at = 0.0
        self.refresh()

    def refresh(self) -> None:
        now = time.localtime()
        self.time.set_text(time.strftime("%H:%M:%S", now))
        self.date.set_text(time.strftime(f"%A %d %B %Y{SEP}week %V{SEP}day %j", now))
        self.sub(time.strftime("%Z", now))
        if time.monotonic() - getattr(self, "at", 0.0) > 5:      # the switch follows makoctl, not every second
            self.at = time.monotonic()
            self.dnd_reader()


# ─────────────────────────────────────────────────────────────── shared look-ups
def palette_mode() -> dict:
    pal = PALETTE.get()
    modes = pal.get("modes") or {}
    return modes.get(state().get("mode") or pal.get("mode") or "orange") or modes.get("orange") or {}


def hex_rgb(h: str, fallback=(0.6, 0.6, 0.6)) -> tuple[float, float, float]:
    try:
        h = h.lstrip("#")
        return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    except (ValueError, AttributeError):
        return fallback


def until(iso: str | None) -> str:
    """'resets Thu 14:59 · in 2d 3h' for an ISO time."""
    if not iso:
        return ""
    try:
        from datetime import datetime
        t = datetime.fromisoformat(iso).astimezone()
    except ValueError:
        return ""
    left = t.timestamp() - time.time()
    if left <= 0:
        return "resetting"
    return f"resets {t.strftime('%a %H:%M')}{SEP}in {labels.span(left)}"


class Spark(Gtk.DrawingArea):
    """A small history graph in the accent: area + line, newest on the right."""

    def __init__(self, n: int = 60, height: int = 34):
        super().__init__()
        self.add_css_class("quick-spark")
        self.set_content_height(height)
        self.set_hexpand(True)
        self.vals: list[float] = [0.0] * n
        self.seeded = False
        self.fixed = None
        self.set_draw_func(self._draw)

    def push(self, v: float, top: float | None = None) -> None:
        if not self.seeded:                      # the first reading fills the history: no empty graph
            self.vals = [max(0.0, v)] * len(self.vals)
            self.seeded = True
        vals = self.vals[1:] + [max(0.0, v)]
        if vals == self.vals and top == self.fixed:      # a flat line moved one step: the same picture
            return
        self.vals, self.fixed = vals, top
        self.queue_draw()

    def _draw(self, _a, cr, w: int, h: int) -> None:
        m = palette_mode()
        r, g, b = hex_rgb(m.get("primary", "#888888"))
        top = self.fixed or max(max(self.vals) * 1.15, 1e-6)
        n = len(self.vals)
        step = w / max(1, n - 1)
        cr.set_source_rgba(*hex_rgb(m.get("border", "#333333")), 1.0)
        cr.set_line_width(1)
        cr.move_to(0, h - 0.5)
        cr.line_to(w, h - 0.5)
        cr.stroke()
        if not any(self.vals):                   # nothing moved (offline, idle): the baseline alone
            return
        pts = [(i * step, h - 1 - min(1.0, v / top) * (h - 4)) for i, v in enumerate(self.vals)]
        cr.move_to(0, h)
        for x, y in pts:
            cr.line_to(x, y)
        cr.line_to(w, h)
        cr.close_path()
        cr.set_source_rgba(r, g, b, 0.16)
        cr.fill()
        cr.move_to(*pts[0])
        for x, y in pts[1:]:
            cr.line_to(x, y)
        cr.set_source_rgba(r, g, b, 0.95)
        cr.set_line_width(1.4)
        cr.stroke()


def meter(cls: str = "") -> Gtk.LevelBar:
    lv = Gtk.LevelBar(min_value=0, max_value=100)
    for name in ("low", "high", "full"):          # GTK's own traffic-light offsets: the CSS colours it instead
        lv.remove_offset_value(name)
    lv.add_css_class("quick-level")
    for c in cls.split():
        lv.add_css_class(c)
    lv.set_hexpand(True)
    return lv


def kv(key: str) -> tuple[Gtk.Box, Gtk.Label]:
    """A quiet 'key   value' line."""
    row = box(spacing=10, cls="quick-kv")
    row.append(lbl(key, "k"))
    v = lbl("", "v", 1.0, ellipsize=True)
    row.append(v)
    return row, v


def act(glyph: str, word: str, action) -> Gtk.Button:
    b = Gtk.Button()
    b.add_css_class("quick-act")
    inner = box(True, 2)
    inner.append(lbl(glyph, "glyph", 0.5))
    inner.append(lbl(word, "word", 0.5))
    b.set_child(inner)
    b.set_cursor_from_name("pointer")
    b.connect("clicked", lambda *_: action())
    return b


# ─────────────────────────────────────────────────────────────── media (MPRIS)
MPRIS = "org.mpris.MediaPlayer2"
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IF = "org.mpris.MediaPlayer2.Player"
MUSIC_SITES = ("music.youtube.com", "open.spotify.com", "soundcloud.com", "bandcamp.com", "music.apple.com",
               "tidal.com", "deezer.com", "music.amazon", "pandora.com", "listen.tidal")
BROWSERS = ("firefox", "chromium", "chrome", "brave", "vivaldi", "edge", "opera", "zen", "librewolf", "floorp")
VENDORS = ("mozilla", "google", "microsoft", "the", "gnu")     # a maker's name before the product's
VIDEO_APPS = ("mpv", "vlc", "celluloid", "totem", "haruna", "smplayer", "kodi", "jellyfin", "showtime")
# a local file with one of these endings is music, whichever app plays it (mpv playing an MP3)
AUDIO_FILES = (".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wma", ".aiff", ".alac", ".ape")


class Player:
    def __init__(self, name: str):
        self.name = name                      # org.mpris.MediaPlayer2.<app>[.instance…]
        self.owner = ""
        self.pid = 0
        self.identity = ""
        self.status = "Stopped"
        self.meta: dict = {}
        self.pos, self.pos_at, self.rate = 0.0, time.monotonic(), 1.0
        self.active = 0.0                     # when it last started playing / changed track while playing
        self.can_raise = False
        self.can_next = self.can_prev = True  # until the player says otherwise

    @property
    def app(self) -> str:
        return self.name[len(MPRIS) + 1:].split(".")[0].lower()

    @property
    def title(self) -> str:
        return str(self.meta.get("xesam:title") or "")

    @property
    def artist(self) -> str:
        a = self.meta.get("xesam:artist") or ""
        return ", ".join(a) if isinstance(a, (list, tuple)) else str(a)

    @property
    def length(self) -> float:
        try:
            return float(self.meta.get("mpris:length") or 0) / 1e6
        except (TypeError, ValueError):
            return 0.0

    def position(self) -> float:
        p = self.pos + ((time.monotonic() - self.pos_at) * self.rate if self.status == "Playing" else 0)
        return min(p, self.length) if self.length else p

    def kind(self) -> str:
        url = str(self.meta.get("xesam:url") or "").lower()
        if self.app == "spotify" or any(s in url for s in MUSIC_SITES):
            return "music"
        if url.startswith("file://") and url.endswith(AUDIO_FILES):
            return "music"
        if any(self.app.startswith(b) for b in BROWSERS):
            return "music" if self.meta.get("xesam:album") else "video"
        if any(self.app.startswith(v) for v in VIDEO_APPS):
            return "video"
        return "music"

    def source(self) -> str:
        """The player's name in one word: "Mozilla Firefox" is FIREFOX, not MOZILLA."""
        words = [w for w in (self.identity or self.app).split() if w.lower() not in VENDORS]
        return (words[0] if words else self.app).upper()


class Mpris:
    """Every MPRIS player on the session bus, kept current from its PropertiesChanged signals
    (no polling). pick(kind) gives the most recently active music or video player."""

    def __init__(self):
        self.players: dict[str, Player] = {}
        self.listeners: list = []
        self._learning: dict[str, int] = {}      # player -> its pending learn_soon timeout
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            self.bus = None
            return
        self.bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                  "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self._owner_changed)
        self.bus.signal_subscribe(None, "org.freedesktop.DBus.Properties", "PropertiesChanged", MPRIS_PATH,
                                  None, Gio.DBusSignalFlags.NONE, self._props)
        self.bus.signal_subscribe(None, PLAYER_IF, "Seeked", MPRIS_PATH, None, Gio.DBusSignalFlags.NONE, self._seeked)
        self.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                      None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, 2000, None, self._names)

    def _call(self, name: str, iface: str, method: str, args=None, rtype: str | None = None, done=None,
              path: str = MPRIS_PATH) -> None:
        def fin(bus, res):
            try:
                v = bus.call_finish(res)
            except GLib.Error:
                return
            if done:
                done(v.unpack())
        self.bus.call(name, path, iface, method, args, GLib.VariantType(rtype) if rtype else None,
                      Gio.DBusCallFlags.NONE, 2000, None, fin)

    def _names(self, bus, res) -> None:
        try:
            names = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        for n in names:
            self._add(n)

    @staticmethod
    def wanted(name: str) -> bool:
        return name.startswith(MPRIS + ".") and "playerctld" not in name

    def _add(self, name: str) -> None:
        if not self.wanted(name) or name in self.players:
            return
        p = self.players[name] = Player(name)
        dbus = ("org.freedesktop.DBus", "org.freedesktop.DBus")

        def owner(v):
            p.owner = v[0]
            self._call(dbus[0], dbus[1], "GetConnectionUnixProcessID", GLib.Variant("(s)", (p.owner,)), "(u)",
                       lambda r: setattr(p, "pid", r[0]), path="/org/freedesktop/DBus")
        self._call(dbus[0], dbus[1], "GetNameOwner", GLib.Variant("(s)", (name,)), "(s)", owner,
                   path="/org/freedesktop/DBus")
        self._call(name, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (PLAYER_IF,)),
                   "(a{sv})", lambda r: self._update(p, r[0], initial=True))
        self._call(name, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (MPRIS,)), "(a{sv})",
                   lambda r: (setattr(p, "identity", r[0].get("Identity", "")),
                              setattr(p, "can_raise", bool(r[0].get("CanRaise"))), self._emit()))

    def _owner_changed(self, _bus, _sender, _path, _iface, _sig, params, *_a) -> None:
        name, _old, new = params.unpack()
        if not self.wanted(name):
            return
        if name in self.players:
            del self.players[name]
            self._emit()
        if new:
            self._add(name)

    def _by_owner(self, sender: str) -> Player | None:
        return next((p for p in self.players.values() if p.owner == sender), None)

    def _props(self, _bus, sender, _path, _iface, _sig, params, *_a) -> None:
        iface, changed, _inv = params.unpack()
        p = self._by_owner(sender)
        if p is None:
            return
        if iface == PLAYER_IF:
            self._update(p, changed)
        elif iface == MPRIS and "Identity" in changed:
            p.identity = changed["Identity"]
            self._emit()

    def _seeked(self, _bus, sender, _path, _iface, _sig, params, *_a) -> None:
        p = self._by_owner(sender)
        if p:
            p.pos, p.pos_at = params.unpack()[0] / 1e6, time.monotonic()
            self._emit()

    def _update(self, p: Player, d: dict, initial: bool = False) -> None:
        was_playing, old_title = p.status == "Playing", p.title
        if "PlaybackStatus" in d:
            p.pos, p.pos_at = p.position(), time.monotonic()
            p.status = d["PlaybackStatus"]
        if "Metadata" in d:
            p.meta = d["Metadata"] or {}
        if "Rate" in d:
            p.rate = float(d["Rate"] or 1.0)
        if "CanGoNext" in d:
            p.can_next = bool(d["CanGoNext"])
        if "CanGoPrevious" in d:
            p.can_prev = bool(d["CanGoPrevious"])
        if "Position" in d:
            p.pos, p.pos_at = d["Position"] / 1e6, time.monotonic()
        elif "Metadata" in d and p.title != old_title:
            p.pos, p.pos_at = 0.0, time.monotonic()
        playing = p.status == "Playing"
        if playing and (initial or not was_playing or p.title != old_title):
            p.active = time.monotonic() - (1e6 if initial else 0)   # already playing at start: older than new news
            self.learn_soon(p)
        if "PlaybackStatus" in d and not initial and not ("Position" in d):
            self.sync_position(p)
        self._emit()

    def sync_position(self, p: Player) -> None:
        def got(v):
            p.pos, p.pos_at = v[0] / 1e6, time.monotonic()
            self._emit()
        self._call(p.name, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (PLAYER_IF, "Position")),
                   "(v)", got)

    def _emit(self) -> None:
        for fn in list(self.listeners):
            fn()

    def pick(self, kind: str) -> Player | None:
        live = [p for p in self.players.values() if p.status in ("Playing", "Paused") and p.title and p.kind() == kind]
        return max(live, key=lambda p: (p.active, p.status == "Playing"), default=None)

    def control(self, p: Player, method: str) -> None:
        self._call(p.name, PLAYER_IF, method)

    def focus(self, p: Player) -> None:
        """Back to the window that is playing: ask the player to raise itself if it can, then focus
        its window in Hyprland: the one whose title shows the track, else the one remembered while
        it did (learn_soon), else its most recently used window (common/mediawin.py). A window on a
        hidden special workspace (the drop-down's) is shown with it: focuswindow opens that workspace."""
        if p.can_raise:
            self._call(p.name, MPRIS, "Raise")

        def go():
            time.sleep(0.25 if p.can_raise else 0)
            best = mediawin.pick(self.windows(p), p.title, p.artist, p.name)
            if best:
                hypr(f"dispatch focuswindow address:{best['address']}")
        threading.Thread(target=go, daemon=True).start()

    @staticmethod
    def windows(p: Player) -> list[dict]:
        """The player's windows: those of its process or a parent (a player in a terminal is that
        terminal), else those whose class names the app. Blocking (one IPC call): off the UI thread."""
        pids, pid = set(), p.pid
        for _ in range(4):                           # the window may belong to a parent process
            if pid <= 1:
                break
            pids.add(pid)
            try:
                pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
            except (OSError, ValueError, IndexError):
                break
        try:
            clients = [c for c in json.loads(hypr("j/clients")) if c.get("mapped", True)]
        except (OSError, ValueError):
            return []
        return [c for c in clients if c.get("pid") in pids] or \
               [c for c in clients if p.app and p.app in (c.get("class", "") + c.get("initialClass", "")).lower()]

    def learn_soon(self, p: Player) -> None:
        """A track started or changed while playing: in a moment (a browser retitles its window
        after the player says so), remember the window that shows it (common/mediawin.py), so a
        click finds it later, when the title no longer does (paused, or another tab in front)."""
        if self._learning.get(p.name):
            GLib.source_remove(self._learning[p.name])

        def fire():
            self._learning.pop(p.name, None)
            if p.status == "Playing" and p.title:
                threading.Thread(target=lambda: mediawin.learn(self.windows(p), p.title, p.artist, p.name),
                                 daemon=True).start()
            return False
        self._learning[p.name] = GLib.timeout_add(1200, fire)


ART: dict[str, Gdk.Texture] = {}
ART_ASKED: dict[str, list] = {}         # a cover on its way: who is waiting for it
ART_JOBS: list = []                     # (url, work), for the one thread that decodes covers
ART_WAKE = threading.Condition()
ART_THREAD: list[threading.Thread] = []


def _art_worker() -> None:
    """The one thread covers are fetched and decoded on. A thread per cover left the megabytes of
    each decode behind in that thread's own allocator arena (glibc keeps what a thread freed for
    that thread): 20 to 60 MB after a few dozen tracks, under 4 MB this way."""
    while True:
        with ART_WAKE:
            while not ART_JOBS:
                ART_WAKE.wait()
            url, work, fin = ART_JOBS.pop(0)
        try:
            res = work()
        except Exception as e:  # noqa: BLE001 - no cover, never fatal
            res = e
        GLib.idle_add(lambda fin=fin, res=res: (fin(res), False)[1])


def load_art(url: str, done) -> None:
    """Cover art as a square texture (a video thumbnail is cropped to its centre): a local file as
    is, a web one fetched into memory (the player has already shown it). Nothing is written: the
    runtime dir is RAM, and a file per cover there only ever grew."""
    if not url or not url.startswith(("file://", "https://", "http://")):
        done(None)
        return
    if url in ART:
        done(ART[url])
        return
    if url in ART_ASKED:                # the audio and the media card ask for the same cover
        ART_ASKED[url].append(done)
        return
    ART_ASKED[url] = [done]

    def work():
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        if url.startswith("file://"):
            pb = GdkPixbuf.Pixbuf.new_from_file(GLib.filename_from_uri(url)[0])
        else:
            import urllib.request
            with urllib.request.urlopen(url, timeout=5) as r:
                data = GLib.Bytes.new(r.read(4 << 20))
            pb = GdkPixbuf.Pixbuf.new_from_stream(Gio.MemoryInputStream.new_from_bytes(data), None)
        w, h = pb.get_width(), pb.get_height()
        side = min(w, h)
        sq = pb.new_subpixbuf((w - side) // 2, (h - side) // 2, side, side)
        ok, png = sq.scale_simple(132, 132, GdkPixbuf.InterpType.BILINEAR).save_to_bufferv("png", [], [])
        if not ok:
            raise ValueError("cover not encoded")
        return GLib.Bytes.new(png)

    def fin(res):
        tex = None
        if not isinstance(res, Exception):
            try:
                tex = Gdk.Texture.new_from_bytes(res)
            except GLib.Error:
                tex = None
        if tex is not None:
            if len(ART) > 24:
                ART.clear()
            ART[url] = tex
        for waiting in ART_ASKED.pop(url, []):
            waiting(tex)
    with ART_WAKE:
        ART_JOBS.append((url, work, fin))
        ART_WAKE.notify()
    if not ART_THREAD:
        ART_THREAD.append(threading.Thread(target=_art_worker, daemon=True, name="covers"))
        ART_THREAD[0].start()


class MediaCard(Gtk.Box):
    """One slot (music or video): art, title, artist, time and source; the left part takes you to
    the player's window, the buttons on the right play / pause and skip. A slot shows only while a
    player of its kind is there; with keep an empty slot stays, dimmed, and says what would fill it."""

    def __init__(self, app: "Quick", kind: str, keep: bool = False):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.app, self.kind, self.keep = app, kind, keep
        self.player: Player | None = None
        self.art_url = None
        self.add_css_class("quick-media")
        self.head = section("MUSIC" if kind == "music" else "VIDEO")
        self.src = lbl("", "quick-tag", 1.0)
        self.head.append(self.src)
        row = box(spacing=10, cls="quick-media-row")
        info = box(spacing=10)
        self.art = Gtk.Image()
        self.art.set_pixel_size(44)
        self.art.set_overflow(Gtk.Overflow.HIDDEN)
        self.art.add_css_class("quick-art")
        self.art_glyph = lbl(G["music"] if kind == "music" else G["video"], "quick-art-glyph", 0.5)
        self.art_stack = Gtk.Stack()
        self.art_stack.add_named(self.art_glyph, "glyph")
        self.art_stack.add_named(self.art, "art")
        self.art_stack.set_size_request(44, 44)
        self.art_stack.set_valign(Gtk.Align.CENTER)
        text = box(True, 1)
        text.set_valign(Gtk.Align.CENTER)
        text.set_hexpand(True)
        self.title = lbl("", "quick-media-title", 0.0, ellipsize=True)
        under = box(spacing=8)
        self.sub = lbl("", "quick-media-sub", 0.0, ellipsize=True)
        self.time = lbl("", "quick-media-time", 1.0)
        under.append(self.sub)
        under.append(self.time)
        text.append(self.title)
        text.append(under)
        info.append(self.art_stack)
        info.append(text)
        self.info = press(info, self.go, "quick-media-info")
        self.info.set_hexpand(True)
        ctl = box(spacing=0, cls="quick-media-ctl")
        ctl.set_valign(Gtk.Align.CENTER)
        self.prev = button(G["prev"], "quick-icon", lambda: self.do("Previous"))
        self.play = button(G["play"], "quick-icon play", lambda: self.do("PlayPause"))
        self.next = button(G["next"], "quick-icon", lambda: self.do("Next"))
        for b, tip in ((self.prev, "Previous"), (self.play, "Play / pause"), (self.next, "Next")):
            name_it(b, tip)
            ctl.append(b)
        row.append(self.info)
        row.append(ctl)
        self.bar = Gtk.ProgressBar()
        self.bar.add_css_class("quick-media-bar")
        self.append(self.head)
        self.append(row)
        self.append(self.bar)
        self.update()

    def go(self) -> None:
        if self.player and self.app.mpris:
            self.app.mpris.focus(self.player)
            self.app.close()

    def do(self, method: str) -> None:
        if self.player and self.app.mpris:
            self.app.mpris.control(self.player, method)

    def update(self) -> None:
        mp = self.app.mpris
        p = mp.pick(self.kind) if mp else None
        self.player = p
        self.set_visible(bool(p) or self.keep)
        (self.remove_css_class if p else self.add_css_class)("empty")
        self.info.set_sensitive(bool(p))
        if not p:
            self.title.set_text("Nothing playing")
            self.sub.set_text("Spotify or a music site" if self.kind == "music" else "YouTube or any video in a browser")
            self.src.set_text("")
            self.art_stack.set_visible_child_name("glyph")
            self.art_url = None
            for b in (self.prev, self.play, self.next):
                b.set_sensitive(False)
            self.tick()
            return
        self.title.set_text(p.title)
        self.src.set_text(p.source() + ("" if p.status == "Playing" else SEP + "PAUSED"))
        self.play.set_label(G["pause"] if p.status == "Playing" else G["play"])
        self.play.set_sensitive(True)
        self.prev.set_sensitive(p.can_prev)
        self.next.set_sensitive(p.can_next)
        self.tick()
        url = str(p.meta.get("mpris:artUrl") or "")
        if url != self.art_url:
            self.art_url = url

            def put(tex, u=url):
                if self.art_url != u:
                    return
                if tex:
                    self.art.set_from_paintable(tex)
                    self.art_stack.set_visible_child_name("art")
                else:
                    self.art_stack.set_visible_child_name("glyph")
            load_art(url, put)

    def tick(self) -> None:
        """Once a second while open: the progress bar and the time. With an artist the time sits at
        the end of that line; without one (most videos) it is the line, where the source's name
        would only repeat the tag above."""
        p = self.player
        if not p:
            self.bar.set_visible(False)
            self.time.set_visible(False)
            return
        pos = labels.mmss(p.position())
        clock = f"{pos} / {labels.mmss(p.length)}" if p.length else pos
        if p.artist:
            self.sub.set_text(p.artist)
            self.time.set_text(clock)
        else:
            self.sub.set_text(clock)
        self.time.set_visible(bool(p.artist))
        self.bar.set_visible(bool(p.length))
        if p.length:
            self.bar.set_fraction(max(0.0, min(1.0, p.position() / p.length)))


class Media(Panel):
    name = "media"
    interval = 1000

    def build(self) -> None:
        # only what is there: a slot shows while a player of its kind has something (playing or
        # paused), and with neither the panel says so in one line
        self.cards = [MediaCard(self.app, "music"), MediaCard(self.app, "video")]
        for c in self.cards:
            self.body.append(c)
        self.none = lbl("Nothing playing. Spotify, a music site or a video in a browser shows here",
                        "quick-empty", 0.0)
        self.none.set_wrap(True)
        self.body.append(self.none)
        self.app.media_listeners.append(self.show)

    def refresh(self) -> None:
        for c in self.cards:
            c.tick()

    def opened(self) -> None:
        self.show()

    def show(self) -> None:
        for c in self.cards:
            c.update()
        self.none.set_visible(not any(c.player for c in self.cards))
        n = sum(1 for c in self.cards if c.player and c.player.status == "Playing")
        self.sub(f"{n} playing" if n else "paused" if any(c.player for c in self.cards) else "nothing playing")


# ─────────────────────────────────────────────────────────────── system
DGPU = hw.pci_node(hw.discrete_gpu())    # None on a machine without one: the panel then leaves it out
IGPU = labels.IgpuMeter()                # not found off Intel: the panel then leaves the iGPU out
_DRM: dict = {"t": 0.0, "ns": {}}
# what a process is called in "busiest": the script, not "python3"
DRM_NAMES = {"wall.py": "wallpaper", "quick.py": "panels", "zones.py": "drag zones", "hud.py": "console",
             "osd.py": "indicator", "keys.py": "cheat sheet"}


def drm_engine(info: dict) -> tuple[int, int | None] | None:
    """A DRM client's render-engine use from its fdinfo: (busy, total), total None where busy is in
    nanoseconds of wall time (i915's drm-engine-render, amdgpu's drm-engine-gfx); xe counts GPU
    cycles instead, busy against the GPU's own clock (drm-cycles-rcs over drm-total-cycles-rcs)."""
    try:
        for key in ("drm-engine-render", "drm-engine-gfx"):
            if key in info:
                return int(info[key].split()[0]), None
        if "drm-cycles-rcs" in info and "drm-total-cycles-rcs" in info:
            return int(info["drm-cycles-rcs"].split()[0]), int(info["drm-total-cycles-rcs"].split()[0])
    except (ValueError, IndexError):
        pass
    return None


def drm_busiest(top: int = 3) -> list[tuple[str, float]]:
    """Who keeps the integrated GPU busy: each process's render-engine share since the last call, from
    the kernel's per-client DRM counters (/proc/PID/fdinfo; ours to read, no root, nothing woken)."""
    now, ns = time.monotonic(), {}
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            fds = list((p / "fd").iterdir())
        except OSError:
            continue
        name = None
        for fd in fds:
            try:
                if not os.readlink(fd).startswith("/dev/dri/"):
                    continue
                info = dict(ln.split(":", 1) for ln in (p / "fdinfo" / fd.name).read_text().splitlines() if ":" in ln)
            except OSError:
                continue
            cid, eng = info.get("drm-client-id", "").strip(), drm_engine(info)
            if not cid or eng is None or (p.name, cid) in ns:
                continue
            if name is None:
                comm = read(p / "comm")
                if comm.startswith("python"):
                    argv = read(p / "cmdline").split("\0")
                    script = os.path.basename(argv[1]) if len(argv) > 1 else comm
                    name = DRM_NAMES.get(script, script.removesuffix(".py"))
                else:
                    name = comm[:1].upper() + comm[1:]
            ns[(p.name, cid)] = (name, *eng)
    last, dt = _DRM["ns"], now - _DRM["t"]
    _DRM.update(t=now, ns=ns)
    by: dict[str, float] = {}
    for k, (name, v, total) in ns.items():
        if k not in last or dt <= 0:
            continue
        span = (total - last[k][2]) if total is not None and last[k][2] is not None else dt * 1e9
        if span > 0:
            by[name] = by.get(name, 0.0) + max(0, v - last[k][1]) * 100 / span
    return sorted(((n, u) for n, u in by.items() if u >= 1), key=lambda x: -x[1])[:top]


def busy_pct(a, b) -> float:
    """How busy a CPU was between two psutil.cpu_times() readings, in %, the way psutil.cpu_percent
    counts (guest time is inside user time already; idle and iowait are idle). Kept here and not
    psutil's: cpu_percent keeps its last reading per thread, so a read from another thread than
    the one that primed it starts from nothing and says 0 %."""
    d = {f: max(0.0, getattr(b, f) - getattr(a, f)) for f in b._fields}
    total = sum(d.values()) - d.get("guest", 0.0) - d.get("guest_nice", 0.0)
    idle = d.get("idle", 0.0) + d.get("iowait", 0.0)
    return round(100 * (total - idle) / total, 1) if total > 0 else 0.0


def default_iface() -> str | None:
    try:
        for line in Path("/proc/net/route").read_text().splitlines()[1:]:
            f = line.split()
            if len(f) > 2 and f[1] == "00000000":
                return f[0]
    except OSError:
        pass
    return None


class System(Panel):
    """What the status modules summarise: CPU, memory, temperatures, both GPUs (the integrated one
    draws the desktop, so its load is what lag looks like; the discrete one is never woken to be
    read), network throughput. Click any of those modules for btop.

    The graphs record all the time, from when this process starts (it builds every panel within
    seconds), on a timer of their own, not only while the panel is open: it used to sample only
    while open, so a first open showed one flat reading and the history began then. Opened, it
    shows the last minute. While closed, what only the open panel shows and that costs a scan (the
    busiest processes on the iGPU, the address, the network's name) isn't fetched."""
    name = "system"
    interval = 0                                  # its own timer (SAMPLE_MS), open or not
    SAMPLE_MS = 1000

    def build(self) -> None:
        self.cpu_v = lbl("", "quick-tag", 1.0)        # coloured by load, like the bar: colour is state
        self.cpu_spark = Spark()
        self.cpu_line, self.cpu_info = kv("load")
        self.mem_v = lbl("", "quick-tag", 1.0)
        self.mem_lv = meter()
        self.mem_line, self.mem_info = kv("swap")
        self.temp_line, self.temp_info = kv("temp")
        self.nvme_line, self.nvme_info = kv("disk temp")
        self.ig_v = lbl("", "quick-tag", 1.0)         # load, coloured like the bar's IGPU
        self.ig_spark = Spark()
        self.ig_line, self.ig_info = kv("clock")
        self.ig_top_line, self.ig_top = kv("busiest")
        self.gpu_v = lbl("", "quick-tag", 1.0)
        self.gpu_spark = Spark()                     # its load; flat at zero while it sleeps
        self.gpu_line, self.gpu_info = kv("state")
        self.gpu_cl_line, self.gpu_cl = kv("clients")
        # the network's own name, as it is written (a value, like the header's, not a tag in capitals).
        # Shortened here, not by Pango: an ellipsized label is given its natural width, and with
        # letter-spacing the text came out a hair wider than that, so a short name like "home" showed as "HO…"
        self.net_v = lbl("", "quick-val", 1.0)
        self.net_spark = Spark()
        self.net_line, self.net_info = kv("rate")
        self.peak_line, self.peak_info = kv("peak")
        self.ip_line, self.ip_info = kv("address")
        self.disk_line, self.disk_info = kv("disk /")
        igpu = (section("GPU · INTEGRATED", self.ig_v), self.ig_spark, self.ig_line, self.ig_top_line) if IGPU.found else ()
        gpu = (section("GPU · DISCRETE", self.gpu_v), self.gpu_spark, self.gpu_line, self.gpu_cl_line) if DGPU else ()
        for w in (section("CPU", self.cpu_v), self.cpu_spark, self.cpu_line, self.temp_line,
                  section("MEMORY · DISK", self.mem_v), self.mem_lv, self.mem_line, self.disk_line, self.nvme_line,
                  *igpu, *gpu,
                  section("NETWORK", self.net_v), self.net_spark, self.net_line, self.peak_line, self.ip_line):
            self.body.append(w)
        self.nvme_line.set_visible(False)
        self.temp_line.set_visible(hw.cpu_temp_input() is not None)       # no sensor (a VM): no line
        self.nvme = next((h / "temp1_input" for h in Path("/sys/class/hwmon").glob("hwmon*")
                          if read(h / "name") == "nvme" and (h / "temp1_input").exists()), None)
        self.foot("Processes · btop", lambda: (self.app.close(), launch(DG, "btop")), needs="btop")
        self.prev_net = None
        self.gpu_at = 0.0
        self.dgpu = dgpu.Reader(DGPU)
        self.gpu = ("", [], "", 0.0)
        self.drm_at = 0.0
        self.busiest: list[tuple[str, float]] = []
        self.slow_at = 0.0
        self.slow = {"ip": "", "ssid": ""}
        self.busy = False
        self.shown = False
        self.sampled = 0.0                           # when the graphs last took a reading
        self.timer = 0
        self.retime()

    def retime(self) -> None:
        """The graphs sample while the panel is open, or closed with someone there to open it: not
        under the lock or with every screen off (Quick.on_asleep), when nothing can be looked at.
        Taken up again, the first reading is primed afresh, not an average over the night."""
        want = self.shown or not self.app.asleep
        if want and not self.timer:
            self.prev_net = None
            bg(self.prime)
            self.timer = GLib.timeout_add(self.SAMPLE_MS, lambda: (self.refresh(), True)[1])
        elif not want and self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def opened(self) -> None:
        """The graphs already hold the last minute: no extra reading for them (two a moment apart
        would bend their time axis), only what the closed panel left out, fetched now."""
        self.shown = True
        self.retime()
        self.slow_at = self.drm_at = 0.0
        self.refresh(push=time.monotonic() - self.sampled > 1.5 * self.SAMPLE_MS / 1000)

    def closed(self) -> None:
        self.shown = False
        self.retime()

    def prime(self) -> None:
        """The CPU figure is a difference from the reading before, and the first reading fills the
        graph: take one now, so the first open shows a real one."""
        import psutil
        self.cpu_last = psutil.cpu_times()
        IGPU.read()
        drm_busiest()

    def read(self) -> dict:
        import psutil
        now = time.monotonic()
        t, last = psutil.cpu_times(), getattr(self, "cpu_last", None)
        self.cpu_last = t
        d = {"cpu": busy_pct(last, t) if last else 0.0, "load": os.getloadavg(), "mem": psutil.virtual_memory(),
             "swap": psutil.swap_memory(), "disk": psutil.disk_usage("/")}
        f = psutil.cpu_freq()
        d["freq"] = f.current / 1000 if f else 0.0
        # straight from sysfs, one file each (~0.1 ms; psutil reads every sensor on the machine,
        # ~60 ms here): the CPU package's sensor whatever its maker (common/hw.py), and the disk's
        d["tcpu"] = hw.cpu_temp()
        try:
            d["tnvme"] = int(self.nvme.read_text()) / 1000 if self.nvme else None
        except (OSError, ValueError):
            d["tnvme"] = None
        iface = default_iface()
        d["iface"] = iface
        if iface:
            base = Path("/sys/class/net") / iface / "statistics"
            rx, tx = int(read(base / "rx_bytes", "0")), int(read(base / "tx_bytes", "0"))
            if self.prev_net and self.prev_net[0] == iface and now > self.prev_net[3]:
                dt = now - self.prev_net[3]
                d["rx"], d["tx"] = (rx - self.prev_net[1]) / dt, (tx - self.prev_net[2]) / dt
            self.prev_net = (iface, rx, tx, now)
        d["igpu"] = IGPU.read()
        if IGPU.found and self.shown and now - self.drm_at > 3:     # a scan of every process's open files: every 3 s, while open
            self.drm_at = now
            self.busiest = drm_busiest()
        d["busiest"] = self.busiest
        if DGPU and now - self.gpu_at > 3:            # the /proc scan (and nvidia-smi, when it may ask): every 3 s, not 1
            self.gpu_at = now
            st, names, r = self.dgpu()                # nvidia-smi only while awake, and never often enough to keep it so
            detail, util = "", 0.0
            if r and r["util"] is not None:
                util = r["util"]
                if None not in (r["temp"], r["power"], r["mem"]):
                    detail = f"{r['temp']:.0f}°C · {r['power']:.0f} W · {util:.0f}% · {r['mem'] / 1024:.1f} GiB"
            self.gpu = (st, names, detail, util)
        if self.shown and now - self.slow_at > 10:   # address and network name: only shown while open
            self.slow_at = now
            ip = ""
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                    s.connect(("10.255.255.255", 1))
                    ip = s.getsockname()[0]
            except OSError:
                pass
            con = out("nmcli", "-t", "-g", "GENERAL.CONNECTION", "dev", "show", iface, timeout=2,
                      env=NMCLI).strip() if iface else ""
            self.slow = {"ip": ip, "ssid": con}
        d["gpu"] = self.gpu
        d.update(self.slow)
        return d

    def refresh(self, push: bool = True) -> None:
        if self.busy:
            return
        self.busy = True

        def done(d):
            self.busy = False
            self.show(d, push)
        bg(self.read, done)

    def show(self, d, push: bool = True) -> None:
        if isinstance(d, Exception):
            self.fail(d)
            return
        if push:
            self.sampled = time.monotonic()
        else:                                         # labels only: the graphs keep their own cadence
            self._show_labels(d)
            return
        self._show_labels(d)
        self.cpu_spark.push(d["cpu"], 100)
        ig = d.get("igpu")
        if ig is not None:
            self.ig_spark.push(ig[0], 100)
        st, _names, _detail, util = d["gpu"]
        self.gpu_spark.push(util if st not in ("suspended", "unknown", "") else 0.0, 100)
        self.net_spark.push(d.get("rx", 0.0))
        peak = max(self.net_spark.vals)
        self.peak_line.set_visible(bool(d["iface"]) and peak > 0)
        self.peak_info.set_text(f"↓ {human_rate(peak)}{SEP}last minute")

    def _show_labels(self, d) -> None:
        self.cpu_v.set_text(f"{d['cpu']:.0f}%")
        for c, on in (("bad", d["cpu"] >= 90), ("warn", 70 <= d["cpu"] < 90)):
            (self.cpu_v.add_css_class if on else self.cpu_v.remove_css_class)(c)
        l1, l5, _ = d["load"]
        self.cpu_info.set_text(f"{l1:.2f}{SEP}{l5:.2f}   {d['freq']:.1f} GHz   {os.cpu_count()} threads")
        self.temp_info.set_text(f"{d['tcpu']:.0f}°C" if d["tcpu"] is not None else "—")
        m, sw = d["mem"], d["swap"]
        self.mem_v.set_text(labels.gib(m.used, m.total))
        self.mem_lv.set_value(m.percent)
        self.mem_info.set_text(labels.gib(sw.used, sw.total) if sw.total else "none")
        g = 1 << 30
        self.disk_info.set_text(f"{d['disk'].used / g:.0f} / {d['disk'].total / g:.0f} GiB{SEP}{d['disk'].percent:.0f}%")
        if d["tnvme"] is not None:
            self.nvme_line.set_visible(True)
            self.nvme_info.set_text(f"{d['tnvme']:.0f}°C")
        ig = d.get("igpu")
        if ig is not None:
            busy, mhz, top = ig
            self.ig_v.set_text(f"{busy}%")
            for c, on in (("bad", busy >= 95), ("warn", 80 <= busy < 95)):
                (self.ig_v.add_css_class if on else self.ig_v.remove_css_class)(c)
            self.ig_info.set_text(f"{mhz} / {top} MHz" if mhz and top else f"{mhz} MHz" if mhz else "—")
            self.ig_top.set_text(SEP.join(f"{n} {u:.0f}%" for n, u in d["busiest"]) or "nothing")
        st, names, detail, util = d["gpu"]
        asleep, awake = st == "suspended", st not in ("suspended", "unknown", "")
        self.gpu_v.set_text("ASLEEP" if asleep else "AWAKE" if awake else "UNKNOWN")
        (self.gpu_v.add_css_class if awake else self.gpu_v.remove_css_class)("on")
        self.gpu_info.set_text(f"D3cold{SEP}0 W" if asleep else (detail or st) if awake else "—")
        self.gpu_cl.set_text((", ".join(names[:4]) or "none, will sleep") if awake else "none")
        rx, tx = d.get("rx", 0.0), d.get("tx", 0.0)
        name = d["ssid"] or d["iface"] or "offline"
        self.net_v.set_text(name if len(name) <= 24 else name[:23].rstrip() + "…")
        self.net_info.set_text(labels.rates(rx, tx) if d["iface"] else "no route")
        # the network graph scales itself to its own tallest point: show() says what that is, or 1 K/s
        # and 100 M/s look alike
        self.ip_info.set_text(f"{d['ip']}{SEP}{d['iface']}" if d["ip"] and d["iface"] else d["ip"] or "—")
        self.sub(f"{d['cpu']:.0f}% cpu{SEP}{m.percent:.0f}% mem")


# ─────────────────────────────────────────────────────────────── AI
def ollama_url() -> str:
    """Where Ollama listens: $OLLAMA_HOST read the way Ollama reads it ("host", "host:port",
    "http://host:port", ":port", "[::1]:port"; 11434 by default, 80 or 443 after an explicit
    scheme). A server bound to every address (0.0.0.0) is asked on this machine's own."""
    raw, scheme, port = os.environ.get("OLLAMA_HOST", "").strip(), "http", "11434"
    if "://" in raw:
        scheme, raw = raw.split("://", 1)
        port = {"http": "80", "https": "443"}.get(scheme, port)
    host = raw.split("/", 1)[0]
    if host.startswith("[") and "]" in host:              # [::1]:11434
        host, _, rest = host.partition("]")
        host, port = host + "]", rest.lstrip(":") or port
    elif host.count(":") == 1:
        host, _, p = host.partition(":")
        port = p if p.isdigit() else port
    if host in ("", "0.0.0.0", "[::]", "[]"):
        host = "127.0.0.1"
    return f"{scheme}://{host}:{port}"


# a local request never goes through the session's http_proxy (no_proxy rarely lists 127.0.0.1)
_OLLAMA_OPENER = None


def ollama_get(path: str, body: dict | None = None):
    global _OLLAMA_OPENER
    import urllib.request
    if _OLLAMA_OPENER is None:
        _OLLAMA_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(f"{ollama_url()}/api/{path}",
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"} if body is not None else {})
    with _OLLAMA_OPENER.open(req, timeout=2 if body is None else 20) as r:
        return json.load(r)


def opencode_path() -> str | None:
    """opencode where its installer puts it (~/.opencode/bin, where `digitalis agent` looks), or on
    the PATH."""
    p = HOME / ".opencode" / "bin" / "opencode"
    return str(p) if os.access(p, os.X_OK) else shutil.which("opencode")


class AI(Panel):
    """Claude's plan limits (weekly, and the 5-hour window while it applies), as Claude Code's status
    line reports them (bin/claude-statusline keeps them; `digitalis claude-usage on`), and the local
    models in Ollama."""
    name = "ai"
    interval = 5000

    def build(self) -> None:
        self.plan = lbl("", "quick-tag", 1.0)
        self.limits = box(True)
        self.lrows: dict[str, tuple] = {}
        self.c_err = note()                       # the usage error, or that nobody is signed in
        self.c_err.set_max_width_chars(48)

        self.o_state = lbl("", "quick-tag", 1.0)
        self.models = box(True)
        # only what is installed: a button for a tool that isn't flashed a terminal that said "not
        # found", and a section for a service that isn't there said "isn't running" for ever
        claude_bin = shutil.which("claude")
        self.has_claude = bool(claude_bin) or (HOME / ".claude").is_dir()      # its login is in ~/.claude
        # Ollama here, or one elsewhere named by OLLAMA_HOST
        self.has_ollama = bool(shutil.which("ollama")) or bool(os.environ.get("OLLAMA_HOST"))
        tools = [(G["claude"], "CLAUDE CODE", ("agent", "claude"), claude_bin),
                 (G["console"], "OPENCODE", ("agent", "opencode"), opencode_path()),
                 (G["robot"], "MODELS", ("llm",), self.has_ollama)]
        acts = box(spacing=6, cls="quick-session")
        acts.set_homogeneous(True)
        for glyph, word, cmd, there in tools:
            if there:
                acts.append(act(glyph, word, lambda c=cmd: (self.app.close(), launch(DG, *c))))
        rows = []
        if self.has_claude:
            rows += [section("CLAUDE", self.plan), self.limits, self.c_err]
        if self.has_ollama:
            rows += [section("LOCAL · OLLAMA", self.o_state), self.models]
        if acts.get_first_child() is not None:
            rows += [section("OPEN"), acts]
        if not (self.has_claude or self.has_ollama):
            rows.insert(0, lbl("Neither Claude Code nor Ollama is installed", "quick-empty"))
        for w in rows:
            self.body.append(w)
        self.mkey = None
        self.unloading: set[str] = set()
        self.usage = Reader(self.read_usage, self.show_claude)
        self.ollama = Reader(self.read_ollama, self.show_ollama)

    @staticmethod
    def read_usage() -> dict:
        """What Claude Code's status line last reported (bin/claude-statusline writes it), read as a
        file: no Python process every 5 s. Without one, `digitalis claude-usage` says why (off, or
        no session yet). Older than 3 hours, it says how old."""
        try:
            u = json.loads(CLAUDE_CACHE.read_text())
            if isinstance(u, dict) and u.get("limits"):
                age = time.time() - float(u.get("at", 0))
                if age > 3 * 3600:
                    u["stale"], u["error"] = True, f"from Claude Code's status line {age / 3600:.0f} h ago"
                return u
        except (OSError, ValueError, TypeError):
            pass
        return json.loads(out(DG, "claude-usage", timeout=12) or "{}")

    def refresh(self) -> None:
        if self.has_claude:
            self.usage()
        if self.has_ollama:
            self.ollama()
        if not (self.has_claude or self.has_ollama):
            self.sub("nothing installed")

    @staticmethod
    def read_ollama() -> dict:
        try:
            ps = ollama_get("ps").get("models", [])
            tags = ollama_get("tags").get("models", [])
            return {"up": True, "loaded": ps, "count": len(tags)}
        except Exception:  # noqa: BLE001
            return {"up": False}

    def show_claude(self, u) -> None:
        if isinstance(u, Exception) or not isinstance(u, dict):
            u = {}
        lims = u.get("limits") or ([{"name": "WEEK", "pct": u["week"], "reset": u.get("week_reset")}]
                                   if u.get("week") is not None else [])
        # a limit without a name or a number (a shape the endpoint may grow) is left out, not raised on
        lims = [{**x, "name": str(x.get("name") or "LIMIT"), "pct": float(x.get("pct") or 0)}
                for x in lims if isinstance(x, dict)]
        self.plan.set_text(str(u.get("plan") or "").upper())
        names = tuple(x["name"] for x in lims)
        if names != tuple(self.lrows):          # rebuild only when the set of limits changes
            clear(self.limits)
            self.lrows = {}
            for n in names:
                r = box(spacing=10, cls="quick-limit")
                v, lv, when = lbl("", "quick-val", 1.0), meter(), lbl("", "quick-status", 0.0)
                lv.set_valign(Gtk.Align.CENTER)       # 6 px like every meter, not the row's height
                r.append(lbl(n, "quick-limit-name"))
                r.append(lv)
                r.append(v)
                self.limits.append(r)
                self.limits.append(when)
                self.lrows[n] = (v, lv, when)
        for x in lims:
            v, lv, when = self.lrows[x["name"]]
            val = x["pct"]
            v.set_text(f"{val:.0f}%" if val.is_integer() else f"{val:.1f}%")
            lv.set_value(min(100.0, val))
            for c in ("warn", "crit"):
                lv.remove_css_class(c)
            if val >= 70:
                lv.add_css_class("crit" if val >= 90 else "warn")
            when.set_text(until(x.get("reset")) + (f"{SEP}the limit in effect" if x.get("active") and len(lims) > 1 else ""))
        err = last_line(str(u.get("error") or ""), 120)
        if err:
            text = (f"Showing the last reading{SEP}" if u.get("stale") else "") + err
        else:
            text = "" if lims else "No reading yet"
        self.c_err.set_text(text)
        self.c_err.set_visible(bool(text))
        # off, stale or not yet read is a note, not a fault
        self.c_err.remove_css_class("bad")
        # the header follows the reading both ways: limits that went away don't leave their numbers up
        self.sub(SEP.join(f"{x['name'].lower()} {x['pct']:.0f}%" for x in lims) if lims else
                 "off" if u.get("off") else "no usage data")

    def show_ollama(self, d) -> None:
        if isinstance(d, Exception):
            d = {"up": False}
        self.d = d
        self.o_state.set_text("RUNNING" if d.get("up") else "OFF")
        if not self.has_claude:                    # the header is Claude's when there is a Claude
            self.sub(f"{len(d.get('loaded') or [])} loaded" if d.get("up") else "ollama off")
        (self.o_state.add_css_class if d.get("up") else self.o_state.remove_css_class)("on")
        loaded = [m for m in d.get("loaded", []) if isinstance(m, dict)]
        self.unloading &= {m.get("name") for m in loaded}         # gone from memory: no longer pending
        # the VRAM figure is part of the key (to 0.1 GiB), so it follows a model that is still loading
        key = (d.get("up"), tuple((m.get("name"), round((m.get("size_vram") or 0) / 2**30, 1)) for m in loaded),
               d.get("count"), tuple(sorted(self.unloading)))
        if key == self.mkey:
            return
        self.mkey = key
        clear(self.models)
        if not d.get("up"):
            self.models.append(lbl("Ollama isn't running", "quick-empty"))
            return
        for m in loaded:
            name = m.get("name", "?")
            going = name in self.unloading
            row, _tag = item(G["robot"], name, "unloading…" if going else "unload", True,
                             lambda n=name: self.unload(n), "" if going else "on",
                             extra=lbl(labels.gib(m.get("size_vram") or 0), "quick-val", 1.0))
            row.set_sensitive(not going)
            self.models.append(row)
        if not loaded:
            self.models.append(lbl(f"No model loaded{SEP}{d.get('count', 0)} installed", "quick-empty"))

    def unload(self, name: str) -> None:
        if name in self.unloading:
            return
        self.unloading.add(name)
        self.ollama.stale()
        if getattr(self, "d", None):
            self.show_ollama(self.d)                # the row says UNLOADING… at once and stops taking clicks

        def done(res) -> None:
            if isinstance(res, Exception):
                self.unloading.discard(name)
            self.ollama.stale()
            self.ollama()
        bg(lambda: ollama_get("generate", {"model": name, "keep_alive": 0}), done)


# ─────────────────────────────────────────────────────────────── lighting
KBD_BEDS = (("flow", "FLOW"), ("solid", "SOLID"), ("breathe", "BREATHE"),
            ("rainbow", "RAINBOW"), ("heat", "CPU"), ("none", "NONE"))
KBD_TOPS = (("wave", "WAVE"), ("music", "MUSIC"), ("keys", "KEYS"))
KBD_ORDER = ("flow", "solid", "breathe", "rainbow", "heat", "wave", "music", "keys")
KBD_ABOUT = {
    "flow": "swells of the accent rolling across the board, dark between passes",
    "solid": "the accent, steady",
    "breathe": "the accent, breathing",
    "rainbow": "the colour wheel drifting across the keys",
    "heat": "CPU load per core across the keyboard",
    "wave": "an accent band sweeping left to right",
    "music": "the spectrum rising from the bottom row",
    "keys": "a ripple from every key you press",
}
KBD_ANIMATED = ("flow", "breathe", "rainbow", "wave", "music", "keys")


def kbd_about(layers: list[str]) -> str:
    beds = [n for n in layers if n in dict(KBD_BEDS)]
    tops = [n for n in layers if n in dict(KBD_TOPS)]
    if not layers:
        return "All dark. Turn on a background, something on top, or both."
    say = lambda ns: " and ".join(KBD_ABOUT[n] for n in ns)        # noqa: E731
    text = (say(beds)[0].upper() + say(beds)[1:] + "." if beds else "")
    if len(beds) > 1:
        text += " The backgrounds mix evenly."
    if tops:
        text += (" On top: " if beds else "") + (say(tops) if beds else say(tops)[0].upper() + say(tops)[1:])
        text += ", dark in silence." if tops == ["music"] and not beds else "."
        if beds:
            text += f" The background dims while {'it is' if len(tops) == 1 else 'they are'} busy."
    return text.strip()


class Lighting(Panel):
    name = "lighting"

    def build(self) -> None:
        self.rows = []
        groups = []
        for title, opts in (("BACKGROUND", KBD_BEDS), ("ON TOP", KBD_TOPS)):
            g = box(True, 4)
            for i in range(0, len(opts), 3):
                n = len(self.rows)
                s = Seg(list(opts[i:i + 3]), lambda k, n=n: self.toggle(k, self.rows[n]), name=spoken(title))
                self.rows.append(s)
                g.append(s)
            groups += [section(title), g]
        self.setup = note()                        # why nothing here works, when it doesn't
        self.setup.add_css_class("lead")
        self.about = lbl("", "quick-status", 0.0)
        self.about.set_wrap(True)
        self.about.set_max_width_chars(46)
        self.bright = Slider(G["bulb"], lambda v: self.setting("brightness", v), name="Keyboard brightness")
        self.speed = Slider(G["speed"], lambda v: self.setting("speed", v), name="Effect speed")
        self.setv = {k: Latest(lambda v, k=k: run(DG, "kbd", k, str(v))) for k in ("brightness", "speed")}
        # the F8 key dims the board in the embedded controller, out of Linux's sight: this scales on top
        # (a share of F8's level; in words, as a × read as a close mark)
        self.controls = box(True, 2)
        for w in (*groups, self.about, section("BRIGHTNESS", lbl("OF THE KEYBOARD LEVEL", "quick-tag")), self.bright,
                  section("SPEED"), self.speed):
            self.controls.append(w)
        self.body.append(self.setup)
        self.body.append(self.controls)
        self.layers: list[str] = []
        self.running = False
        self.usable = True
        self.reader = Reader(lambda: json.loads(out(DG, "kbd", "status", timeout=6) or "{}"), self.show)

    def mark(self, layers: list[str], running: bool = True, live: bool = False) -> None:
        """live: from a status read, which leaves a row you just pressed alone until its command is in."""
        self.layers, self.running = list(layers), running
        beds = [n for n in layers if n in dict(KBD_BEDS)]
        for s in self.rows:
            (s.display_many if live else s.set_many)(set(layers) | ({"none"} if running and not beds else set()))
        self.about.set_text(kbd_about(layers) if running else "Stopped: the keyboard keeps its last frame.")
        self.speed.set_sensitive(any(n in KBD_ANIMATED for n in layers))
        self.bright.set_sensitive(bool(layers))
        if self.usable:                            # else the header says why not, and keeps saying it
            self.sub(("+".join(layers) or "off") if running else "stopped")

    def toggle(self, key: str, seg: Seg) -> None:
        cur = self.layers if self.running else []
        if key == "none":                                  # no background: keep what's on top
            new = [n for n in cur if n in dict(KBD_TOPS)]
        else:
            new = [n for n in cur if n != key] if key in cur else cur + [key]
        new = [n for n in KBD_ORDER if n in new]
        self.mark(new)
        self.reader.stale()
        bg(lambda: run(DG, "kbd", "+".join(new) or "off"),
           lambda _: (seg.settle(), self.reader.stale(), self.refresh()))

    def setting(self, key: str, v: int) -> None:
        self.setv[key](v)

    def refresh(self) -> None:
        self.reader()

    def show(self, d) -> None:
        if isinstance(d, Exception) or not isinstance(d, dict):
            self.fail(d if isinstance(d, Exception) else ValueError("Couldn't read the keyboard's status"))
            return
        why = ("" if d.get("device") and d.get("writable") else
               "The keyboard's lighting needs one-time setup: run install/keyboard.sh" if d.get("device") else
               "No keyboard with per-key lighting found")
        self.usable = not why
        self.setup.set_text(why)
        self.setup.set_visible(bool(why))
        self.controls.set_sensitive(self.usable)
        # no such keyboard: the sentence alone, not a panel of greyed controls for a board that isn't there
        self.controls.set_visible(bool(d.get("device")))
        running = d.get("effect") != "stopped"
        self.mark(d.get("layers", []), running, live=True)
        self.bright.display(d.get("brightness", 100))
        self.speed.display(d.get("speed", 50))
        if why:
            self.sub("not set up" if d.get("device") else "no keyboard found")


# ─────────────────────────────────────────────────────────────── hover (the bar as a menu bar)
# the first word of a bar module's label -> its panel (PERF: the performance-mode switch is in DISPLAY)
HOVER_WORDS = {"CLAUDE": "ai", "LLM": "ai", "GPU": "system", "CPU": "system", "MEM": "system", "TEMP": "system",
               "NET": "network", "BT": "bluetooth", "VOL": "audio", "BRT": "display", "BAT": "power",
               "PERF": "display", "KBD": "lighting", "PLAYING": "media", "PAUSED": "media", "⏻": "power"}
DWELL_MS = 650            # rest this long on a module and its panel drops (a click drops it at once)
GRACE_MS = 90             # leave both module and panel this long and a hover panel goes away
# motion comes from three shared values (widgets/common/labels.py): the drop, the cross-fade and the
# glide to the next panel take PANEL_MS, the card going back up EXIT_MS
DRAG_MARK = RUN / "dragging"   # fresh while a window is being dragged (widgets/zones): no hover panels
OVERVIEW_MARK = RUN / "overview"   # fresh while the window overview covers the screen: the same


def logical(m: dict) -> dict:
    """A Hyprland monitor with its size in logical pixels (lw, lh), as layer surfaces see it."""
    sc = m.get("scale") or 1.0
    w, h = m["width"] / sc, m["height"] / sc
    m["lw"], m["lh"] = (h, w) if m.get("transform", 0) % 2 else (w, h)
    return m


def shown_window() -> str | None:
    """The window to focus when the focus is on a workspace that is no longer the one shown on the
    focused monitor (the dropdown came up, or the workspace changed, while a panel held the
    keyboard): the window under the pointer on the workspace shown, else that workspace's last one.
    None when the focus is where it should be, or the workspace shown has no window."""
    mon = next((m for m in json.loads(hypr("j/monitors")) if m.get("focused")), None)
    if not mon:
        return None
    name = mon.get("specialWorkspace", {}).get("name") or mon["activeWorkspace"]["name"]
    if json.loads(hypr("j/activewindow")).get("workspace", {}).get("name") == name:
        return None
    c = json.loads(hypr("j/cursorpos"))
    there = [k for k in json.loads(hypr("j/clients")) if k["workspace"]["name"] == name and k.get("mapped", True)]
    there.sort(key=lambda k: (not k.get("floating"), k.get("focusHistoryID", 0)))
    for k in there:
        (x, y), (w, h) = k["at"], k["size"]
        if x <= c["x"] < x + w and y <= c["y"] < y + h:
            return k["address"]
    last = next((w["lastwindow"] for w in json.loads(hypr("j/workspaces")) if w["name"] == name), None)
    return last if last and last != "0x0" else None


class Hover:
    """Which bar module the pointer rests on. Waybar has no hover events, so: Hyprland's cursor
    position (cheap, over its socket) against the bar's own layout, read from its accessibility
    tree (AT-SPI): every module's label with its extent. On its own thread; the UI thread hears
    only when the module under the pointer changes.

    The tree is read over plain GDBus, not libatspi: libatspi is not thread-safe, and its D-Bus
    connection is serviced by the main loop it was set up on (GTK's, here), so reading it from this
    thread while the main loop handled a registry signal (the bar restarting) deadlocked both, and
    the panels stopped for good. GDBus is thread-safe, every call has a timeout, and only waybar is
    asked anything (found by process id), so a stuck app, this one included, can't stall a scan."""

    ROOT = "/org/a11y/atspi/accessible/root"
    ACC, COMP = "org.a11y.atspi.Accessible", "org.a11y.atspi.Component"
    LABEL, WINDOW = 29, 1                   # ATSPI_ROLE_LABEL, ATSPI_COORD_TYPE_WINDOW
    TIMEOUT = 400                           # ms, per call

    def __init__(self, app: "Quick"):
        self.app = app
        self.frames: list[tuple[int, int, list]] = []       # (width, height, [(x0, x1, key, panel)])
        self.scanned = 0.0
        self.a11y: Gio.DBusConnection | None = None
        self.bar: str | None = None                         # waybar's unique name on the a11y bus
        self.roles: dict[str, int] = {}                     # its nodes' roles, by path
        self.last = None
        self.mons: list[dict] = []                          # Hyprland's monitors, refreshed every 3 s
        self.mons_at = 0.0
        self.away = False                                   # no screen shows the bar (off, or fullscreen)
        self.wake = threading.Event()                       # Hyprland said that may have changed
        self.pos: tuple[float, float] | None = None         # the pointer as last read, and when
        self.pos_at = 0.0
        self.dropped_at = -1e9                              # when the last window drag ended
        self.asleep = False                                 # locked, or every screen off: nobody to show a panel to
        self.fails = 0                                      # bar scans that failed in a row (see scan)
        self.retry_at = 0.0                                 # and when the next may be tried
        # for driving the panels from a script: the pointer is read as "x y" from this file
        self.fake = os.environ.get("DIGITALIS_FAKE_CURSOR")

    def start(self) -> None:
        threading.Thread(target=self.loop, daemon=True).start()
        threading.Thread(target=self.events, daemon=True).start()

    # the bar's layout ----------------------------------------------------------
    def classify(self, text: str, glyphs: set) -> tuple[str, str] | None:
        t = text.strip()
        if not t:
            return None
        first = t.split()[0]
        if first in HOVER_WORDS:
            return first, HOVER_WORDS[first]
        # "Wed 09 Dec 05:46": a time after words. Not the recording indicator's "●  0:42" (a dot and
        # a running time, no letters): resting on it to stop a recording dropped the TIME panel
        if re.search(r"\b\d{1,2}:\d{2}$", t) and re.search(r"[^\W\d_]", t):
            return "clock", "calendar"
        if re.fullmatch(r"\d{1,3}°", t):                 # the CPU temperature next to CPU
            return "TEMP", "system"
        if first in glyphs:
            return "mode", "display"
        return None

    def call(self, dest: str, path: str, iface: str, method: str, args, rtype: str):
        if self.a11y is None or self.a11y.is_closed():
            session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            addr = session.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None,
                                     GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, self.TIMEOUT, None).unpack()[0]
            self.a11y = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        return self.a11y.call_sync(dest, path, iface, method, args, GLib.VariantType(rtype),
                                   Gio.DBusCallFlags.NO_AUTO_START, self.TIMEOUT, None).unpack()

    def find_bar(self) -> str | None:
        """waybar's name on the a11y bus: the registry's apps matched by process id."""
        want = set()
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    if Path(f"/proc/{p}/comm").read_text().strip() == "waybar":
                        want.add(int(p))
                except OSError:
                    pass
        if not want:
            return None
        for name, _path in self.call("org.a11y.atspi.Registry", self.ROOT, self.ACC, "GetChildren", None, "(a(so))")[0]:
            try:
                pid = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)")[0]
            except GLib.Error:
                continue
            if pid in want:
                return name
        return None

    SCAN_BACKOFF_S = 30.0     # the longest wait between tries while the a11y bus keeps failing

    def scan(self) -> None:
        """Read the bar's layout again. When that fails (at-spi's registry gone, the a11y bus
        restarting), the next try waits 2 s, then 4, 8 … 30: it used to fail before the time of the
        try was noted, and was tried again on every pass of the loop, 80 times a second."""
        try:
            self._scan()
            self.fails = 0
        except Exception as e:  # noqa: BLE001 - whatever the bus says, the loop goes on
            self.bar = None
            self.fails += 1
            if self.fails == 1:
                print(f"quick: can't read the bar's layout ({e}); trying again, less and less often",
                      file=sys.stderr, flush=True)
        finally:
            self.scanned = time.monotonic()
            self.retry_at = self.scanned + (min(self.SCAN_BACKOFF_S, 2.0 ** self.fails) if self.fails else 0)

    def _scan(self) -> None:
        glyphs = {m.get("glyph", "") for m in (PALETTE.get().get("modes") or {}).values()} - {""}
        if self.bar is None:
            self.roles = {}
            self.bar = self.find_bar()
            if self.bar is None:
                return                                     # no bar (yet): look again in a moment
        n, acc, comp = self.bar, self.ACC, self.COMP
        win = GLib.Variant("(u)", (self.WINDOW,))
        frames = []
        try:
            for _, fpath in self.call(n, self.ROOT, acc, "GetChildren", None, "(a(so))")[0]:
                _fx, _fy, fw, fh = self.call(n, fpath, comp, "GetExtents", win, "((iiii))")[0]
                spots = []

                def walk(path: str, depth: int = 0, spots: list = spots) -> None:
                    if depth > 14:
                        return
                    role = self.roles.get(path)         # what a node is doesn't change while the bar
                    if role is None:                    # lives: asked once, not on every scan
                        role = self.roles[path] = self.call(n, path, acc, "GetRole", None, "(u)")[0]
                    if role == self.LABEL:
                        x, _y, w, _h = self.call(n, path, comp, "GetExtents", win, "((iiii))")[0]
                        if x >= 0 and w > 0:
                            name = self.call(n, path, "org.freedesktop.DBus.Properties", "Get",
                                             GLib.Variant("(ss)", (acc, "Name")), "(v)")[0]
                            c = self.classify(name or "", glyphs)
                            if c:
                                spots.append((x, x + w, c[0], c[1]))
                        return
                    for _, child in self.call(n, path, acc, "GetChildren", None, "(a(so))")[0]:
                        walk(child, depth + 1, spots)
                walk(fpath)
                frames.append((fw, fh, spots))
        except GLib.Error:
            self.bar = None                 # the bar restarted or went away: find it again next time
            return
        self.frames = frames

    def frame(self, lw: float):
        """The bar on a monitor this wide (one bar per monitor, each its own window)."""
        return min(self.frames, key=lambda f: abs(f[0] - lw)) if self.frames else None

    def lookup(self, lw: float, lx: float):
        fr = self.frame(lw)
        if not fr:
            return None
        for x0, x1, key, panel in fr[2]:
            if x0 <= lx < x1:
                return key, panel, (x0 + x1) / 2
        return None

    # the pointer ----------------------------------------------------------------
    def cursor(self) -> dict:
        if self.fake:
            x, y = Path(self.fake).read_text().split()[:2]
            return {"x": float(x), "y": float(y)}
        return json.loads(hypr("j/cursorpos"))

    @staticmethod
    def dragging() -> bool:
        """A window is being dragged (the drag zones keep DRAG_MARK fresh while one is): a pointer
        crossing the bar then is carrying a window to the top, not asking for a panel. The same
        while the overview covers the bar."""
        for mark in (DRAG_MARK, OVERVIEW_MARK):
            try:
                if time.time() - mark.stat().st_mtime < 1.5:
                    return True
            except OSError:
                pass
        return False

    DROP_S = 1.5              # the bar entered this soon after a window drag ended: no panel until it leaves

    STILL_S = (2.0, 30.0)     # a pointer resting on the bar this long is read every 35 ms, then every 150

    @staticmethod
    def locked() -> bool:
        """The session is locked (the lock screen is up, or the session lock outlived it). False
        when Hyprland can't say (an older one without `locked`)."""
        try:
            return bool(json.loads(hypr("j/locked")).get("locked"))
        except (OSError, ValueError, AttributeError):
            return False

    def look_around(self, now: float) -> None:
        """Hyprland's monitors (refreshed every 3 s, every second while away), and from them whether
        there is a bar anyone can see. away: every screen is off, locked, or under a fullscreen
        window. asleep (the panels close, the System graphs stop): locked, or every screen off."""
        raw = json.loads(hypr("j/monitors"))
        self.mons = [logical(m) for m in raw]
        self.mons_at = now
        dark = bool(raw) and all(not m.get("dpmsStatus", True) for m in raw)
        asleep = dark or self.locked()
        self.away = asleep or (bool(raw) and all(not m.get("dpmsStatus", True) or self.fullscreen(m) for m in raw))
        if asleep != self.asleep:
            self.asleep = asleep
            GLib.idle_add(lambda a=asleep: (self.app.on_asleep(a), False)[1])

    def loop(self) -> None:
        was_in, blocked, was_dragging = False, False, False
        last_xy, still_since = None, 0.0
        while True:
            near = False
            hit = None
            still = 0.0
            try:
                now = time.monotonic()
                if now - self.mons_at > (1 if self.away else 3):
                    self.look_around(now)
                if self.away:
                    # every screen is off, locked or under a fullscreen window: there is no bar to
                    # hover over, so one look a second (or when Hyprland says something changed)
                    # instead of asking it for the pointer 7 to 80 times a second through a game or
                    # the night. Also with a panel open: one held open over the lock (the pointer
                    # resting on its module) kept the fast reads, and its own refreshes, all night
                    was_in = was_dragging = False
                    if self.last is not None:
                        self.last = None
                        GLib.idle_add(lambda: (self.app.on_hover(None), False)[1])
                    self.wake.wait(1.0)
                    self.wake.clear()
                    continue
                drag = self.dragging()
                if drag and not was_dragging:
                    GLib.idle_add(lambda: (self.app.on_drag(), False)[1])
                ended = was_dragging and not drag
                was_dragging = drag
                if ended:
                    self.dropped_at = now
                mons = self.mons
                c = self.cursor()
                self.pos, self.pos_at = (c["x"], c["y"]), now
                if self.pos != last_xy:
                    last_xy, still_since = self.pos, now
                still = now - still_since
                m = next((m for m in mons if m["x"] <= c["x"] < m["x"] + m["lw"]
                          and m["y"] <= c["y"] < m["y"] + m["lh"]), None)
                if m:
                    lx, ly = c["x"] - m["x"], c["y"] - m["y"]
                    fr = self.frame(m["lw"])
                    bar_h = fr[1] if fr else 30
                    inside = 0 <= ly < bar_h
                    near = ly < bar_h + 90
                    # the layout is read again every 2 s while the pointer moves along the bar, every
                    # 15 s while it rests there (a walk of waybar's tree, a call per node); after a
                    # failure, not before the back-off says (scan)
                    due = now >= self.retry_at and now - self.scanned > (2.0 if still < 0.5 else 15.0)
                    if inside and not was_in:
                        # the pointer came into the bar just after a drop (a flick into the bar ends the
                        # drag there): the drop is what happened, not a hover, so no panel yet
                        blocked = now - self.dropped_at < self.DROP_S or self.fullscreen(m)
                    elif inside and ended:
                        blocked = True      # a window was dropped up here: no panel until the pointer leaves
                        if now - self.scanned > 1.0 and now >= self.retry_at:
                            self.scan()
                    elif inside and due:
                        self.scan()
                    elif not self.frames and now >= self.retry_at and now - self.scanned > 5.0:
                        # no layout yet (the pointer hasn't been up there since we started): read it
                        # anyway, so a panel opened with a key can drop under its module (readout)
                        self.scan()
                    was_in = inside
                    if inside and not blocked and not drag:
                        f = self.lookup(m["lw"], lx)
                        if f:
                            hit = (f[0], f[1], f[2], m["name"])
            except Exception:  # noqa: BLE001 - a hiccup (Hyprland or the bar restarting) is not fatal
                hit = None
            if (hit and hit[:2] + hit[3:]) != (self.last and self.last[:2] + self.last[3:]):
                self.last = hit
                GLib.idle_add(lambda h=hit: (self.app.on_hover(h), False)[1])
            # on the bar: every 12 ms (3 frames at 240 Hz), so a panel follows the pointer at once;
            # a pointer left resting there is read less and less often (it is a hand gone elsewhere)
            if was_in:
                pause = 0.012 if still < self.STILL_S[0] else 0.035 if still < self.STILL_S[1] else 0.15
            else:
                pause = 0.035 if (near or self.app.shown) and still < self.STILL_S[1] else 0.15
            time.sleep(pause)

    @staticmethod
    def fullscreen(m: dict) -> bool:
        """A fullscreen window covers the bar there: then the top edge is the app's, not ours. Not a
        maximised one (fullscreen mode 1, which `hasfullscreen` counts too): the bar is still there."""
        try:
            # the monitor's workspace, and the scratchpad or drop-down open over it
            shown = {m.get("activeWorkspace", {}).get("id"), (m.get("specialWorkspace") or {}).get("id") or None} - {None}
            if not any(w.get("id") in shown and w.get("hasfullscreen") for w in json.loads(hypr("j/workspaces"))):
                return False
            return any((c.get("workspace") or {}).get("id") in shown and int(c.get("fullscreen") or 0) >= 2
                       for c in json.loads(hypr("j/clients")))
        except (OSError, ValueError, TypeError):
            return False

    # games pass on the pointer nudge below (the same match as their window rules)
    GAMES = re.compile(r"^(steam_app_[0-9]+|gamescope|.*\.exe)$")

    @classmethod
    def nudge_pointer(cls) -> None:
        """Hyprland moves a window that goes fullscreen under a still pointer without telling the
        app where the pointer now is. The app learns all at once, later, when something else makes
        Hyprland resend it (in Brave, ~4.7 s on, as its "press Esc" bubble goes), and YouTube takes
        that for a mouse move: its controls come back just after hiding. Resending the position
        once the window has settled gets that over with while the controls are still up. movecursor
        to where the pointer already is doesn't move it, and leaves a cursor hidden by a key press
        hidden."""
        try:
            w = json.loads(hypr("j/activewindow"))
            if not w.get("fullscreen") or cls.GAMES.match(w.get("class", "")):
                return
            c = json.loads(hypr("j/cursorpos"))
            (wx, wy), (ww, wh) = w["at"], w["size"]
            if wx <= c["x"] < wx + ww and wy <= c["y"] < wy + wh:
                hypr(f"dispatch movecursor {c['x']} {c['y']}")
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def events(self) -> None:
        """Hyprland's event socket: a workspace switch closes a pinned panel; a window going
        fullscreen gets the pointer position resent once it has settled (see nudge_pointer)."""
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
        if not sig or self.fake:
            return
        path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket2.sock"
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.connect(str(path))
                    buf = b""
                    while chunk := s.recv(8192):
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        if any(ln.startswith(b"workspace>>") for ln in lines):
                            GLib.idle_add(lambda: (self.app.on_workspace(), False)[1])
                        if any(ln.startswith((b"fullscreen>>", b"workspace>>", b"focusedmon>>", b"activespecial>>"))
                               for ln in lines):
                            self.mons_at = 0.0          # the bar may be back in view (Hover.loop)
                            self.wake.set()
                        if b"fullscreen>>1" in lines:
                            # after the fullscreen animation (windowsMove, ~320 ms)
                            threading.Timer(0.45, self.nudge_pointer).start()
            except OSError:
                pass
            time.sleep(2)


PANELS = {p.name: p for p in (Audio, Display, Network, Bluetooth, Power, Calendar, Media, System, AI, Lighting)}

# ─────────────────────────────────────────────────────────────── a panel of your own
LOCAL_PANEL = CONF / "digitalis" / "quick.local.py"


def load_local_panel() -> None:
    """quick.local.py (not in the repo), if there is one: Python run with this file's names (Panel
    and every piece the panels here are built from) that defines `Local`, a Panel with a `title`
    for the header, the `word` its readout on the bar starts with (custom/local, which a program of
    yours writes) and, if it isn't 400, a `width`. It is the panel named "local": it drops from that
    readout and comes after MEDIA when Left / Right step along the bar. One that fails to load is
    left out and says why in quick.log; the rest of the panels are as they were."""
    global BAR_ORDER
    if not LOCAL_PANEL.is_file():
        return
    try:
        names = dict(globals())
        exec(compile(LOCAL_PANEL.read_text(), str(LOCAL_PANEL), "exec"), names)  # noqa: S102 - the user's own file
        cls = names.get("Local")
        if not (isinstance(cls, type) and issubclass(cls, Panel)):
            raise TypeError("it defines no Local(Panel)")
        cls.name = "local"
        TITLE["local"] = str(getattr(cls, "title", "") or "LOCAL").upper()
        WIDTH["local"] = int(getattr(cls, "width", 400))
        if word := str(getattr(cls, "word", "") or "").strip():
            HOVER_WORDS[word] = "local"
        PANELS["local"] = cls
        at = BAR_ORDER.index("media") + 1
        BAR_ORDER = (*BAR_ORDER[:at], "local", *BAR_ORDER[at:])
    except Exception as e:  # noqa: BLE001 - a broken file of one's own never takes the panels down
        print(f"quick: {LOCAL_PANEL}: {e!r}", file=sys.stderr, flush=True)


load_local_panel()


# ─────────────────────────────────────────────────────────────── the drop-down
class Quick(Gtk.Application):
    """One resident layer surface for every panel. A panel is either peeking (the pointer rests on
    its bar module: no keyboard, and only the card takes the pointer, so the rest of the screen
    still works; using it, a slider or a button, leaves it peeking) or pinned (its module clicked,
    opened with a key, or a text field in it focused: it has the keyboard, and a click anywhere
    else closes it). Either way it closes as soon as the pointer is on neither the card
    nor a bar module; only a panel the pointer hasn't reached yet (opened with a key), a text field
    being typed in and a held button keep it open (see stays)."""

    def __init__(self, first: str | None):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.first = first
        self.panels: dict[str, Panel] = {}
        self.current: str | None = None
        self.shown = False
        self.pinned = False
        self.timer = 0
        self.hover = None           # (module key, panel, centre x, monitor) under the pointer, or None
        self.followed = None        # the panel the pointer switched to while one was open (see on_press)
        self.chosen = None          # the panel last opened pinned by a click, key or command
        self.on_card = False
        self.suppress = None        # a module just clicked shut, or told to close: no hover panel until the pointer leaves it
        self.suppress_off = 0.0     # when the pointer went off it (a gap between labels doesn't count)
        self.dwell = self.grace = self.region_timer = 0
        self.left = 0
        self.region_key = None
        self.mpris: Mpris | None = None
        self.tracker: Hover | None = None
        self.met = False            # the pointer has been on this panel or its module since it opened
        self.giving = 0             # closes still giving the keyboard back (give_back_keyboard)
        self.steady_css: Gtk.CssProvider | None = None       # transitions off while the slider moves
        self.steady_off = 0
        self.giving_turn = 0
        self.button_down = False    # a button is held on the panel
        self.kicking = False        # the cursor is being asked for again (recursor)
        self.media_listeners: list = []
        self.asleep = False         # locked, or every screen off (the hover thread says): nothing to show
        self.css = Gtk.CssProvider()
        self.css_dirty = False      # the stylesheet changed while no panel was showing (see restyle)
        self.release = 0            # the hidden window's buffers are let go after a while (see release_later)
        self.connect("activate", self.build)

    def load_css(self) -> None:
        self.css_dirty = False
        try:
            self.css.load_from_path(str(CURRENT / "hud.css"))
        except GLib.Error:
            pass

    def restyle(self) -> None:
        """SIGUSR2, the stylesheet changed (a mode switch; IRIDIUM's drift sends it three times a
        second). With no panel showing it is only noted and read as the next one opens: parsing
        500 lines of CSS for nobody, all session long, was the cost of a hidden panel."""
        if self.shown:
            self.load_css()
        else:
            self.css_dirty = True

    def steady(self, on: bool) -> None:
        """While the custom slider moves the stylesheet is loaded again for every hue, and each
        load starts the 120 ms colour transitions over: the panel trailed the slider. Off until
        the colours have settled."""
        if self.steady_off:
            GLib.source_remove(self.steady_off)
            self.steady_off = 0
        display = Gdk.Display.get_default()
        if on and self.steady_css is None:
            self.steady_css = Gtk.CssProvider()
            self.steady_css.load_from_string("* { transition: none; }")
            Gtk.StyleContext.add_provider_for_display(display, self.steady_css, Gtk.STYLE_PROVIDER_PRIORITY_USER + 1)
        elif not on and self.steady_css is not None:
            def off() -> bool:
                self.steady_off = 0
                if self.steady_css is not None:
                    Gtk.StyleContext.remove_provider_for_display(display, self.steady_css)
                    self.steady_css = None
                return False
            self.steady_off = GLib.timeout_add(1200, off)      # the settle's own reload has landed by then

    def build(self, _app) -> None:
        self.hold()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.load_css()
        win = Gtk.Window(application=self)
        win.add_css_class("quick")
        win.set_decorated(False)
        if LayerShell and LayerShell.is_supported():
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, "digitalis-quick")
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            # zone 0: the surface keeps clear of the bar, so the bar stays clickable and the panel
            # hangs right under it; the rest of the screen catches the click that closes it
            LayerShell.set_exclusive_zone(win, 0)
            modal.keyboard(win, LayerShell.KeyboardMode.NONE)
        root = box()
        root.set_hexpand(True)
        root.set_vexpand(True)
        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN,
                                transition_duration=PANEL_MS)
        self.rev.set_halign(Gtk.Align.START)
        self.rev.set_valign(Gtk.Align.START)
        self.rev.connect("notify::child-revealed", self.on_revealed)
        card = box(True, 0, "quick-card")
        head = box(spacing=10, cls="quick-head")
        self.title = lbl("", "quick-tab")
        self.sub = lbl("", "quick-sub", 1.0, ellipsize=True)
        head.append(self.title)
        head.append(self.sub)
        # switching panels: the contents cross-fade while the card glides to its new size and place
        self.stack = Gtk.Stack(vhomogeneous=False, hhomogeneous=False, interpolate_size=True,
                               transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=PANEL_MS)
        self.glide = None            # (t0, from (left, width), to (left, width)) while the card moves
        card.append(head)
        card.append(self.stack)
        self.card = card
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: self.card_hover(True))
        motion.connect("leave", lambda *_: self.card_hover(False))
        card.add_controller(motion)
        self.rev.set_child(card)
        root.append(self.rev)
        click = Gtk.GestureClick(button=0)
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", self.on_press)
        # on the window, not the root: while pinned the panel holds the keyboard, and Hyprland then
        # sends it every click, the bar's too, at coordinates above the surface; GTK gives those to
        # the window itself (no widget is there), so a controller on the root would never see them
        win.add_controller(click)
        # a button held on the panel (a slider dragged past its edge) keeps it open until let go
        held = Gtk.EventControllerLegacy()
        held.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        held.connect("event", self.on_button)
        win.add_controller(held)
        keys = Gtk.EventControllerKey()
        # before the focused widget sees the key: Left / Right belong to the panels unless a slider
        # or a text field has the focus (see on_key)
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_key)
        win.add_controller(keys)
        win.connect("map", lambda *_: GLib.idle_add(self._drop))
        win.connect("notify::focus-widget", self.on_focus)
        win.set_child(root)
        self.win = win
        self.root = root

        RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            SOCK.unlink()
        except OSError:
            pass
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(str(SOCK))
        self.srv.listen(8)
        self.srv.setblocking(False)
        GLib.io_add_watch(self.srv.fileno(), GLib.PRIORITY_HIGH, GLib.IOCondition.IN, self.on_conn)
        (RUN / "quick.pid").write_text(str(os.getpid()))
        # covers an earlier version saved here, one file each, and never removed
        bg(lambda: [f.unlink(missing_ok=True) for f in RUN.glob("art-*")])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (self.restyle(), True)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (self.recursor(), True)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.quit(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (self.quit(), False)[1])
        self.mpris = Mpris()
        self.mpris.listeners.append(self.on_media)
        if os.environ.get("DIGITALIS_NO_HOVER") != "1":
            self.tracker = Hover(self)
            self.tracker.start()
        if self.first:
            GLib.idle_add(lambda: (self.command(["toggle", self.first]), False)[1])
        GLib.timeout_add(1500, lambda: (GLib.idle_add(self.build_ahead, priority=GLib.PRIORITY_LOW), False)[1])

    # ipc ----------------------------------------------------------------------
    def on_conn(self, *_a) -> bool:
        """A client connected. Its message is read when it arrives (a watch on the socket), never
        waited for: a client that connects and says nothing can't hold the UI thread, and is
        dropped after a second."""
        try:
            c, _ = self.srv.accept()
            c.setblocking(False)
        except OSError:
            return True
        ids: dict[str, int] = {}

        def finish(msg: bytes = b"") -> bool:
            for src in ids.values():
                GLib.source_remove(src)
            ids.clear()
            c.close()
            words = msg.decode(errors="ignore").split()
            if words:
                self.command(words)
            return False

        def ready(*_b) -> bool:
            try:
                data = c.recv(256)
            except BlockingIOError:
                return True
            except OSError:
                data = b""
            ids.pop("io", None)                      # this source ends by returning False
            return finish(data)

        def late() -> bool:
            ids.pop("late", None)
            return finish()
        ids["io"] = GLib.io_add_watch(c.fileno(), GLib.PRIORITY_HIGH, GLib.IOCondition.IN | GLib.IOCondition.HUP, ready)
        ids["late"] = GLib.timeout_add(1000, late)
        return True

    def command(self, msg: list[str]) -> None:
        """A bar module was clicked (toggle X), or something asked us to get out of the way (close).
        Clicking the module of a peeking panel keeps it open; clicking it again closes it."""
        verb, name = msg[0], (msg[1] if len(msg) > 1 else "")
        self._stop("dwell")
        if verb == "close":
            self.close()
            self.suppress = self.hover[0] if self.hover else None
        elif verb == "hush" and name:
            # a module whose click does something else (the mode tab steps through the modes): a
            # click never drops its panel, and one that is down stays (the mode changes in it). With
            # none down the rest starts over, so the panel comes down once the pointer has rested
            # there DWELL_MS after the last click: clicking through the modes keeps it shut,
            # stopping on one shows the menu
            # (the name is the module's key, or its panel where one module shows several words: the
            # system readout is CPU, MEM, TEMP and GPU)
            h = self.hover
            if h and h[1] and name in (h[0], h[1]) and not self.hushed(h) and not self.shown:
                self.dwell = GLib.timeout_add(DWELL_MS, self._dwell_done)
        elif verb == "peek" and name in PANELS:          # a script's way to open one as hover would
            self.open(name, pinned=False)
        elif verb == "toggle" and name in PANELS:
            if self.shown and self.current == name:
                if self.pinned:
                    self.close()
                    self.suppress = self.hover[0] if self.hover else None
                else:
                    self.set_pinned(True)
            else:
                at = self.hover if self.hover and self.hover[1] == name else self.readout(name)
                self.open(name, pinned=True, at=at)

    def readout(self, name: str):
        """Where the bar shows this panel's readout, on the monitor the pointer is on, as a hover
        hit (key, panel, centre x, monitor): a panel opened with a key drops under its own module,
        as a click or a rest would drop it, not under wherever the pointer was left. None when the
        bar's layout isn't known or the module isn't on the bar (the pointer decides then)."""
        t, where = self.tracker, self.pointer()
        if not t or not where:
            return None
        mon = where[1]
        fr = t.frame(mon["lw"])
        spots = sorted((x0, x1, key) for x0, x1, key, panel in (fr[2] if fr else ()) if panel == name)
        if not spots:
            return None
        x0, x1, key = spots[0]
        return key, name, (x0 + x1) / 2, mon["name"]

    # hover --------------------------------------------------------------------
    def hushed(self, hit) -> bool:
        """The module under the pointer is the one told to keep quiet (by its key, or by its panel)."""
        return bool(hit and self.suppress and self.suppress in (hit[0], hit[1]))

    def typing(self) -> bool:
        """A text field in a pinned panel has the focus (a Wi-Fi password, a colour's name)."""
        return self.shown and self.pinned and isinstance(self.win.get_focus(), (Gtk.Text, Gtk.Editable))

    def on_hover(self, hit) -> None:
        self.hover = hit
        if self.suppress:
            # it ends on another module, or once the pointer has been off it for 0.4 s: the gaps
            # around a label (padding, a label reflowing as the mode's name changes) don't end it
            now = time.monotonic()
            if (hit is not None and not self.hushed(hit)) or (self.suppress_off and now - self.suppress_off > 0.4):
                self.suppress = None
            self.suppress_off = (self.suppress_off or now) if self.suppress and hit is None else 0.0
        self._stop("dwell")
        panel = hit[1] if hit else None
        if panel and not self.hushed(hit):
            self._stop("grace")
            if self.shown and panel == self.current:
                self.meet()
            if not self.shown:
                self.dwell = GLib.timeout_add(DWELL_MS, self._dwell_done)
            elif self.current != panel and not self.typing() and not self.button_down:
                # menu-bar style: the open one follows. Not while you are typing in it: the pointer
                # brushing the next module would swap the panel and take the half-typed password along.
                # Nor with a button held (a slider dragged up past the card's top edge: this thread
                # reads the pointer through the drag's grab); on_button looks again when it is let go
                self.open(panel, pinned=self.pinned, at=hit, follow=True)
            return
        self._maybe_close()

    def on_drag(self) -> None:
        """A window drag began: a panel that only peeked goes (a pinned one stays, it was asked for)."""
        self._stop("dwell")
        if self.shown and not self.pinned:
            self.close()

    def _dwell_done(self) -> bool:
        self.dwell = 0
        h = self.hover
        if h and h[1] and not self.hushed(h) and not self.shown:
            self.open(h[1], pinned=False, at=h)
        return False

    def card_hover(self, inside: bool) -> None:
        self.on_card = inside
        if inside:
            self._stop("grace")
            self.meet()
        else:
            self._maybe_close()

    def on_button(self, _c, event) -> bool:
        if event is None:                 # PyGObject hands over None for an event it can't wrap
            return False
        kind = event.get_event_type()
        if kind == Gdk.EventType.BUTTON_PRESS:
            self.button_down = True
        elif kind == Gdk.EventType.BUTTON_RELEASE:
            self.button_down = False
            # let go over another module: its panel now (on_hover held it back during the drag);
            # outside the card and the bar: it goes now
            self.on_hover(self.hover)
        return False

    def over(self) -> bool:
        """The pointer is on the card or on a bar module that has a panel (not one told to keep
        quiet: the mode tab's click cycles the modes, and a panel must not hang under it)."""
        h = self.hover
        return self.on_card or bool(h and h[1] and not self.hushed(h))

    def meet(self) -> None:
        """The pointer has reached the panel: from here on it closes when the pointer leaves."""
        if not self.met:
            self.met = True
            self.card.remove_css_class("held")

    def stays(self) -> bool:
        """Open without the pointer: opened from the keyboard and not yet touched by the pointer
        (you are looking at it and reaching for the arrow keys), a text field being typed in, or a
        button still held on it (a slider dragged past the card's edge)."""
        return self.button_down or (self.pinned and (not self.met or self.typing()))

    def _maybe_close(self) -> None:
        if self.shown and not self.over() and not self.stays() and not self.grace:
            # a moment, not at once: the pointer crosses a seam between the module and its card
            self.grace = GLib.timeout_add(GRACE_MS, self._grace_done)

    def _grace_done(self) -> bool:
        self.grace = 0
        if self.shown and not self.over() and not self.stays():
            self.close()
        return False

    def _stop(self, which: str) -> None:
        src = getattr(self, which)
        if src:
            GLib.source_remove(src)
            setattr(self, which, 0)

    def recursor(self) -> None:
        """The cursor theme changed (digitalis sends SIGUSR1 once Hyprland has loaded it). Hyprland
        draws the new theme's image only when an app asks for a shape other than the one on
        screen, so the cursor is asked for again: here when the pointer is on this surface (it is,
        on the custom slider, and stays ours for as long as the slider is held), and from a
        one-frame surface under the pointer anywhere else (common/recursor.py)."""
        surf = self.win.get_surface() if self.shown and self.win.get_mapped() else None
        seat = Gdk.Display.get_default().get_default_seat()
        ptr = seat.get_pointer() if seat else None
        # asked of GDK now, not kept from enter and leave: a panel opened a second time under a
        # pointer that hadn't moved got no enter, and the cursor then sat out a whole drag
        if surf is not None and ptr is not None and surf.get_device_position(ptr)[0]:
            # straight to GDK: another shape and back, two requests in one flush, so Hyprland
            # never draws the first. (Through the widgets it didn't happen while a slider was held.)
            now = surf.get_device_cursor(ptr) or surf.get_cursor() or Gdk.Cursor.new_from_name("default", None)
            other = "crosshair" if now.get_name() != "crosshair" else "default"
            surf.set_device_cursor(ptr, Gdk.Cursor.new_from_name(other, None))
            surf.set_device_cursor(ptr, now)
            Gdk.Display.get_default().flush()
            return
        if not self.kicking:
            self.kicking = True

            def kick() -> None:
                try:
                    recursor.kick()
                except Exception:  # noqa: BLE001 - a cursor left as it was is no reason to fall over
                    pass
                self.kicking = False
            threading.Thread(target=kick, daemon=True).start()

    def on_workspace(self) -> None:
        if self.shown and self.pinned:
            self.close()

    def on_asleep(self, asleep: bool) -> None:
        """The session was locked or every screen went off (or the other way). A panel left open
        goes: nobody can see it, and open it kept refreshing all night. The System graphs stop
        sampling until there is someone to look at them again."""
        self.asleep = asleep
        if asleep:
            self.close()
        sysp = self.panels.get("system")
        if sysp is not None:
            sysp.retime()

    def on_media(self) -> None:
        for fn in list(self.media_listeners):
            fn()

    # open / close -------------------------------------------------------------
    def monitors(self) -> list[dict]:
        """The hover thread's copy (at most a few seconds old) when there is one, so opening or
        switching a panel doesn't wait on Hyprland's socket; else asked now."""
        t = self.tracker
        if t and t.mons and time.monotonic() - t.mons_at < 6:
            return t.mons
        try:
            return [logical(m) for m in json.loads(hypr("j/monitors"))]
        except (OSError, ValueError, KeyError):
            return []

    def pointer(self) -> tuple[float, dict] | None:
        """Where the pointer is: the hover thread's last reading (it asks Hyprland every 12-150 ms),
        so Super+A doesn't wait on the socket from the UI thread; asked now only without that thread."""
        t = self.tracker
        if t and t.pos and time.monotonic() - t.pos_at < 1.0:
            c = {"x": t.pos[0], "y": t.pos[1]}
        else:
            try:
                c = json.loads(hypr("j/cursorpos"))
            except (OSError, ValueError):
                return None
        mons = self.monitors()
        for m in mons:
            if m["x"] <= c["x"] < m["x"] + m["lw"] and m["y"] <= c["y"] < m["y"] + m["lh"]:
                return c["x"] - m["x"], m
        m = next((m for m in mons if m.get("focused")), mons[0] if mons else None)
        return (m["lw"] / 2, m) if m else None

    def place(self, width: int, at) -> int | None:
        """Where the card hangs: under the module (its centre), or under the pointer, on that monitor.
        Returns its left margin (None: nowhere to put it)."""
        where = None
        if at:
            mon = next((m for m in self.monitors() if m["name"] == at[3]), None)
            if mon:
                where = (at[2], mon)
        where = where or self.pointer()
        if not where:
            return None
        x, mon = where
        if LayerShell:
            gm = next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == mon["name"]), None)
            if gm and gm != getattr(self, "monitor", None):
                LayerShell.set_monitor(self.win, gm)
                self.monitor = gm
        margin = 12                                    # the card's own CSS side margin (room for its shadow)
        left = max(4, min(round(x - width / 2), round(mon["lw"]) - width - 4))
        return max(0, left - margin)

    def set_geometry(self, left: int, width: int) -> None:
        self.left, self.width = left, width
        self.rev.set_margin_start(round(left))
        self.card.set_size_request(round(width), -1)

    def glide_to(self, left: int, width: int) -> None:
        """Ease the card from where it is to (left, width) over PANEL_MS (cubic out)."""
        start = (self.left, getattr(self, "width", width))
        if start == (left, width):
            return
        first = self.glide is None
        self.glide = (time.monotonic(), start, (left, width))
        if first:
            self.card.add_tick_callback(self._glide_frame)

    def _glide_frame(self, _w, _clock) -> bool:
        if self.glide is None:
            return False
        t0, (l0, w0), (l1, w1) = self.glide
        k = min(1.0, (time.monotonic() - t0) * 1000 / PANEL_MS)
        e = 1 - (1 - k) ** 3
        self.set_geometry(l0 + (l1 - l0) * e, w0 + (w1 - w0) * e)
        if k >= 1.0:
            self.glide = None
            self.update_region()
            return False
        return True

    def build_panel(self, name: str) -> Panel:
        if name not in self.panels:
            p = PANELS[name](self)
            self.panels[name] = p
            self.stack.add_named(p.box, name)
        return self.panels[name]

    def build_ahead(self) -> bool:
        """Build one not-yet-built panel per idle moment, so no first open pays for it."""
        for name in PANELS:
            if name not in self.panels:
                self.build_panel(name)
                return True
        return False

    def open(self, name: str, pinned: bool = True, at=None, follow: bool = False) -> None:
        """follow: the pointer brought the open panel here (on_hover). A click on that module then
        keeps it, where a click on the module of the one you chose closes it (on_press)."""
        self._stop("release")
        if self.css_dirty:                  # restyled while hidden: read the stylesheet now, once
            self.load_css()
        self.note_open(name, pinned, follow)
        self.build_panel(name)
        if self.current and self.current != name and self.current in self.panels:
            self.panels[self.current].closed()
        switching = self.shown and self.current != name
        self.current = name
        self.title.set_text(TITLE[name])
        self.panels[name].show_sub()
        # never narrower than what the panel needs (or the card overflows its place, off-centre)
        p = self.panels[name]
        width = max(WIDTH[name], p.box.measure(Gtk.Orientation.HORIZONTAL, -1)[0] + 2,
                    self.title.get_parent().measure(Gtk.Orientation.HORIZONTAL, -1)[0] + 2)
        left = self.place(width, at)
        if switching:
            self.stack.set_visible_child_name(name)         # cross-fades; the card glides with it
            self.glide_to(self.left if left is None else left, width)
        else:
            self.glide = None
            self.stack.set_transition_type(Gtk.StackTransitionType.NONE)   # a fresh drop shows it at once
            self.stack.set_visible_child_name(name)
            self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
            self.set_geometry(self.left if left is None else left, width)
        self.panels[name].opened()
        self._stop("timer")
        iv = self.panels[name].interval
        if iv:
            self.timer = GLib.timeout_add(iv, self.tick)
        self._stop("grace")
        if self.shown:
            # already down: the new panel takes its place (no second drop)
            self.rev.set_transition_duration(0)
            self.rev.set_reveal_child(True)
            self.set_pinned(pinned)
        else:
            self.shown = True
            self.on_card = False
            # opened under the pointer (a click or a rest on its module) or away from it (a key)
            self.met = bool(self.hover and self.hover[1] == name)
            self.rev.set_transition_duration(0)
            self.rev.set_reveal_child(False)
            self.set_pinned(pinned)
            mapped = self.win.get_mapped()                   # still up from a close in progress
            self.win.set_visible(True)
            self.win.present()
            if mapped:
                GLib.idle_add(self._drop)                    # no new map signal will come to drop it
            GLib.idle_add(lambda: (self.update_region(), False)[1])

    def note_open(self, name: str, pinned: bool, follow: bool) -> None:
        if follow:
            self.followed = name if name != self.chosen else None
        else:
            self.followed = None
            self.chosen = name if pinned else None

    def on_focus(self, win: Gtk.Window, _pspec) -> None:
        """A text field in a peeking panel took the focus (clicked, or the Wi-Fi password asking):
        the panel takes the keyboard, so what is typed reaches it."""
        if self.shown and not self.pinned and isinstance(win.get_focus(), (Gtk.Text, Gtk.Editable)):
            self.set_pinned(True)

    def set_pinned(self, pinned: bool) -> None:
        if pinned and not self.pinned:
            # nothing is focused until you press Tab: GTK would pick the first control (in AUDIO a
            # transport or mute button), and Space right after Super+A would press it. A text field
            # that has just taken the focus keeps it: it is why the panel is being pinned
            if not isinstance(self.win.get_focus(), (Gtk.Text, Gtk.Editable)):
                self.win.set_focus(None)
            self.chosen = self.current
        self.pinned = pinned
        # the accent edge says "this one stays": opened from the keyboard with the pointer somewhere
        # else. Once the pointer has been on it, it closes when the pointer leaves, like any other
        (self.card.add_css_class if pinned and not self.met else self.card.remove_css_class)("held")
        if LayerShell and LayerShell.is_supported():
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE if pinned
                                         else LayerShell.KeyboardMode.NONE)
        self.update_region()
        if not pinned and not self.region_timer:
            self.region_timer = GLib.timeout_add(120, self._region_tick)

    def update_region(self) -> None:
        """Peeking, only the card takes the pointer (clicks elsewhere reach the windows below);
        pinned, the whole surface does (a click outside the card closes it)."""
        surf = self.win.get_surface()
        if surf is None:
            return
        if self.pinned:
            rect = (0, 0, 1 << 15, 1 << 15)
        else:
            ok, b = self.card.compute_bounds(self.win)
            if not ok:
                rect = (0, 0, 0, 0)
            else:
                rect = (int(b.origin.x) - 2, int(b.origin.y) - 2, int(b.size.width) + 4, int(b.size.height) + 4)
        if rect == self.region_key:
            return
        self.region_key = rect
        surf.set_input_region(cairo.Region(cairo.RectangleInt(*rect)))
        self.win.queue_draw()            # the region goes out with the next frame: make sure there is one

    def _region_tick(self) -> bool:
        if self.shown and not self.pinned:
            self.update_region()
            return True
        self.region_timer = 0
        return False

    def _drop(self) -> bool:
        if self.shown:
            self.rev.set_transition_duration(PANEL_MS)
            self.rev.set_reveal_child(True)
        return False

    def tick(self) -> bool:
        if not self.shown or not self.current:
            self.timer = 0
            return False
        self.panels[self.current].refresh()
        return True

    def close(self) -> None:
        self._stop("dwell")
        self._stop("grace")
        if not self.shown:
            return
        self.shown = False
        # no input on the way out: pinned, the region was the whole screen, and the surface stays
        # up through the exit animation and the keyboard's hand-back, so a click on a window right
        # after Esc landed on the invisible surface and was lost
        surf = self.win.get_surface()
        if surf is not None:
            self.region_key = (0, 0, 0, 0)
            surf.set_input_region(cairo.Region(cairo.RectangleInt(0, 0, 0, 0)))
        had, self.pinned = self.pinned, False
        self.met = self.button_down = False
        self.card.remove_css_class("held")
        self._stop("timer")
        if self.current in self.panels:
            self.panels[self.current].closed()
        self.give_back_keyboard(had)
        self.rev.set_transition_duration(EXIT_MS)
        self.rev.set_reveal_child(False)
        self.hide_when_done()

    def on_revealed(self, *_a) -> None:
        self.hide_when_done()

    def hide_when_done(self) -> None:
        """Unmap once the card is back up and the keyboard has been given back (see below)."""
        if not self.shown and not self.giving and not self.rev.get_child_revealed() and self.win.get_visible():
            self.win.set_visible(False)
            self.region_key = None
            self.release_later()

    RELEASE_S = 120           # hidden this long, the window lets go of its buffers

    def release_later(self) -> None:
        """The surface covers the screen (so a click anywhere can close a pinned panel), and GTK
        keeps its screen-sized buffers while it is hidden: ~65 MB of graphics memory (shared RAM on
        an iGPU) for a panel nobody is looking at. After a while hidden the window is unrealized,
        which frees them; the next open builds them again (~20 ms once, then a panel is a frame
        away as before). Browsing along the bar never waits that long, so it never pays."""
        self._stop("release")

        def go() -> bool:
            self.release = 0
            if not self.shown and not self.win.get_visible() and self.win.get_realized():
                self.win.unrealize()
                self.region_key = None
            return False
        self.release = GLib.timeout_add_seconds(self.RELEASE_S, go)

    def give_back_keyboard(self, had: bool) -> None:
        """A pinned panel holds the keyboard exclusively, and Hyprland then refuses every change
        of window focus: Super+` brings the dropdown workspace up, or Super+3 another workspace,
        with the focus still on a window of the workspace before. Letting go of the keyboard
        outright makes Hyprland focus that last window again, and focusing a window that is not on
        the open special workspace closes the workspace: the panel closed and took the dropdown
        with it. So the keyboard is given back in steps: no longer exclusive, the focus put on a
        window of the workspace that is shown when it is elsewhere (shown_window), and only then
        let go. The surface stays mapped until that is done, for the same reason."""
        if not (LayerShell and LayerShell.is_supported()):
            return
        if not had:
            modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
            return
        self.giving += 1
        turn = self.giving_turn = self.giving_turn + 1
        modal.keyboard(self.win, LayerShell.KeyboardMode.ON_DEMAND)

        def done() -> bool:
            self.giving -= 1
            if turn == self.giving_turn and not self.shown:      # not opened again meanwhile
                modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
            self.hide_when_done()
            return False

        def work() -> None:
            try:
                want = shown_window()
                for _try in range(10 if want else 0):
                    time.sleep(0.02)               # Hyprland has to have seen "not exclusive" first
                    hypr(f"dispatch focuswindow address:{want}")
                    if json.loads(hypr("j/activewindow")).get("address") == want:
                        break
            except (OSError, ValueError, KeyError, TypeError):
                pass
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def on_press(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        if y < 0:
            # a click on the bar while pinned (it reaches us, not the bar: see build). Do what the
            # bar would: the open panel's own module closes it, another module's opens that panel
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            h = self.hover
            left = gesture.get_current_button() == 1
            if self.shown and left and h and h[1] and h[1] != self.current:
                self.open(h[1], pinned=True, at=h)
            elif self.shown and left and h and h[1] == self.current and self.followed == self.current:
                self.followed = None        # the pointer brought it here: the click asks for it, keep it
                self.chosen = self.current
            else:
                self.close()
            return
        hit = self.root.pick(x, y, Gtk.PickFlags.DEFAULT)
        if hit is None or not (hit is self.card or hit.is_ancestor(self.card)):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.close()
        # A click inside a peeking panel leaves it peeking. Pinning it here (the keyboard, the whole
        # surface taking the pointer) changed the surface in the middle of the press, and GTK dropped
        # the drag the press had begun: a slider had to be clicked once, then dragged. A text field
        # still gets the keyboard, the moment it has the focus (on_focus).

    def neighbour(self, step: int):
        """The panel one module to the left or right of the open one, in the bar's own order (from
        its layout when the hover thread has it, with the module's place so the card moves under
        it); BAR_ORDER otherwise."""
        t = self.tracker
        mon = getattr(self, "monitor", None)
        m = next((m for m in self.monitors() if mon is not None and m["name"] == mon.get_connector()), None)
        fr = t.frame(m["lw"]) if t and m else None
        spots: list[tuple] = []                     # (panel, at) once per panel, left to right
        for x0, x1, key, panel in sorted(fr[2]) if fr else ():
            if panel in PANELS and panel not in [s[0] for s in spots]:
                spots.append((panel, (key, panel, (x0 + x1) / 2, m["name"])))
        if self.current not in [s[0] for s in spots]:
            spots = [(n, None) for n in BAR_ORDER]
        names = [s[0] for s in spots]
        return spots[(names.index(self.current) + step) % len(spots)] if self.current in names else None

    def on_key(self, _c, keyval: int, _code: int, mods) -> bool:
        if keyval == Gdk.KEY_Escape:
            self.close()
            return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and self.shown and not (mods & Gtk.accelerator_get_default_mod_mask()):
            # a slider moves with the arrows and a text field moves its cursor: theirs while focused
            f = self.win.get_focus()
            if isinstance(f, (Gtk.Scale, Gtk.Text, Gtk.Editable)):
                return False
            nxt = self.neighbour(-1 if keyval == Gdk.KEY_Left else 1)
            if nxt:
                # nothing focused there, as when a panel is first pinned: GTK would move the focus to
                # a control of the new panel, and in AUDIO or DISPLAY the next arrow would then move a
                # slider (volume, brightness) instead of the panel
                self.win.set_focus(None)
                self.open(nxt[0], pinned=True, at=nxt[1])
                GLib.idle_add(lambda: (self.win.set_focus(None), False)[1])
            return True
        return False

    def quit(self) -> None:  # noqa: D401
        for p in (RUN / "quick.pid", SOCK):
            try:
                p.unlink()
            except OSError:
                pass
        super().quit()


if __name__ == "__main__":
    # worker threads (hover, refreshes) hand the interpreter back within 1 ms, not 5: per-frame
    # animation callbacks on the UI thread would otherwise wait through whole frames at 240 Hz
    sys.setswitchinterval(0.001)
    first = sys.argv[sys.argv.index("--open") + 1] if "--open" in sys.argv[:-1] else None
    Quick(first).run([])
