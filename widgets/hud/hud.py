#!/usr/bin/env python3
"""Show the system console, a full-screen layer with one card (Super+D).

The session starts it hidden, and it stays resident, so it opens within a frame. While it is hidden,
it reads nothing and draws nothing. Poller reads all slow sources on a thread. What the machine
doesn't have, such as a battery, a second GPU or Ollama, is left out.

    --hidden           start without showing it
    --window           an ordinary window, not a layer
    --snapshot PATH    save a picture of the card and exit

Signals: SIGUSR1 shows or hides it, SIGUSR2 reads the stylesheets again, SIGTERM quits.
"""
from __future__ import annotations

import html
import json
import math
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import env as _env  # noqa: E402  (before GTK: gtk4-layer-shell)

_env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
import cairo  # noqa: E402  (for input regions)
from gi.repository import Gdk, Gio, GLib, Gtk, Pango  # noqa: E402

LayerShell = _env.layer_shell()

import psutil  # noqa: E402

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
THEMES = CONF / "digitalis" / "themes.json"
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))
DG = str(REPO / "bin" / "dg")             # bin/digitalis, from its bytecode cache
RUN = _env.runtime_dir()
SOCK = RUN / "hud.sock"
from common import charge  # noqa: E402
from common import dgpu  # noqa: E402
from common import pixels  # noqa: E402
from common import hw  # noqa: E402
from common.keep import keep  # noqa: E402
from common.apps import app_name  # noqa: E402
from common import labels  # noqa: E402
from common import resident, words  # noqa: E402
from common.settings import clean, saved_modes  # noqa: E402
from common import hypr  # noqa: E402
from common import modal  # noqa: E402
from common.ollama import url as ollama_url  # noqa: E402

DISPLAY_GPU = hw.display_gpu()            # the one that draws the desktop
DGPU_INFO = hw.discrete_gpu()             # a hybrid laptop's second one, or None
DGPU = hw.pci_node(DGPU_INFO)             # its PCI node in sysfs
NVIDIA = bool(DGPU_INFO and DGPU_INFO["vendor"] == "nvidia")
MODES_A_ROW = 7                           # the built-in ones and CUSTOM. Saved ones start another row
WIDTH = 1060                              # at most. See fit
MARGIN = 40                               # around the card, for its shadow
NAMESPACE = "digitalis-hud"
# The footer's hints: a key and its word.
HINTS = (("TAB", "MOVE"), ("ENTER", "OPEN"), ("ESC", "CLOSE"), ("SUPER+SHIFT+T", "DIGITALIS MENU"))
# As in lib/digitalis/proc.py, with kitty as the fallback.
TERMINAL = os.environ.get("DIGITALIS_TERMINAL", "ghostty")
# The colours before any palette has been rendered: those of the mode "orange".
FALLBACK = {"primary": "#f17b00", "primary_soft": "#3e200b", "muted": "#868280", "overlay": "#2b2827",
            "border": "#3a3736", "bg": "#171514", "fg": "#f0ece9", "warn": "#d6b73d", "error": "#ff969c",
            "label": "SODIUM", "cmap": ["#4a4745", "#555250", "#5f5c5a", "#6a6765", "#74716f", "#7f7b79",
                                        "#8e857f", "#a38c7e", "#bb9278", "#d4976f", "#ed9b64", "#ffa363",
                                        "#ffb382", "#ffc39d", "#ffd2b6", "#ffe1cf"]}


def rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def read(p: Path, default: str = "") -> str:
    try:
        return p.read_text().strip()
    except OSError:
        return default


class Cached:
    """A JSON file, parsed only after a change. get() costs one stat, so each frame can call it."""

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
            except (OSError, ValueError):          # in the middle of a write: keep the last good one
                return self.val
            self.key, self.val = key, val if isinstance(val, dict) else {}
        return self.val


PALETTE = Cached(CURRENT / "palette.json")
STATE_FILE = Cached(STATE)


def state() -> dict:
    return clean(STATE_FILE.get())


def palette() -> dict:
    pal = PALETTE.get()
    modes = pal.get("modes") or {}
    m = modes.get(clean(STATE_FILE.get(), mode=pal.get("mode"))["mode"]) or modes.get("orange")
    return m if m and "cmap" in m else FALLBACK


def mode_markup(mode: str, now: str | None = None) -> str:
    """Return a mode's glyph and name as the bar's tab has them (◢ SODIUM), in its own accent.

    IRIDIUM gets its accent only if it is the mode that is on, `now`.
    """
    return labels.mode_markup((PALETTE.get().get("modes") or {}).get(mode), mode, on=mode == now)


def battery() -> tuple[float, str] | None:
    """Return the charge (%) of all batteries and a word for their state, or None without one.

    From sysfs. psutil can't tell "Not charging", which is plugged in at the charge limit, from
    discharging.
    """
    b = hw.battery()
    return (float(b[0]), labels.battery_word(b[1])) if b else None


def bat_watts() -> float | None:
    """Return the batteries' draw in W, or None. Some report current and voltage, not power_now."""
    total, seen = 0.0, False
    for b in hw.batteries():
        try:
            p = read(b / "power_now")
            total += abs(int(p)) / 1e6 if p else abs(int(read(b / "current_now", "0"))) * int(read(b / "voltage_now", "0")) / 1e12
            seen = True
        except ValueError:
            continue
    return total if seen else None


def _igpu_freq_file() -> Path | None:
    """Return the sysfs file with the clock of the GPU that draws the desktop, or None.

    Each driver has a file of its own. NVIDIA's has none.
    """
    g = DISPLAY_GPU
    if not g:
        return None
    card = Path("/sys/class/drm") / g["card"]
    for p in (card / "device" / "tile0" / "gt0" / "freq0" / "act_freq",      # xe
              card / "gt" / "gt0" / "rps_act_freq_mhz", card / "gt_act_freq_mhz",   # i915
              card / "device" / "pp_dpm_sclk"):                              # amdgpu: * marks the present level
        if p.exists():
            return p
    return None


IGPU_FREQ = _igpu_freq_file()


def igpu_freq() -> str:
    p = IGPU_FREQ
    v = read(p) if p else ""
    if p and p.name == "pp_dpm_sclk":                   # "1: 1800Mhz *"
        v = next((ln.split(":", 1)[1].split("Mhz")[0].strip() for ln in v.splitlines() if "*" in ln), "")
    return f"{v} MHz" if v else "—"


# Ollama on this machine, or elsewhere through OLLAMA_HOST. Without it, there is no OLLAMA panel.
HAS_OLLAMA = bool(shutil.which("ollama")) or bool(os.environ.get("OLLAMA_HOST"))
# Not through the session's http_proxy, because the request is local.
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ollama() -> list[dict] | None:
    """Return the models in memory, or None if Ollama doesn't answer. Blocks for up to 0.4 s."""
    try:
        with _DIRECT.open(f"{ollama_url()}/api/ps", timeout=0.4) as r:
            return json.load(r).get("models", [])
    except Exception:  # noqa: BLE001
        return None


def ollama_installed() -> int | None:
    """Return how many models are installed, or None if Ollama doesn't answer."""
    try:
        with _DIRECT.open(f"{ollama_url()}/api/tags", timeout=0.4) as r:
            return len(json.load(r).get("models", []))
    except Exception:  # noqa: BLE001
        return None


def launch(*cmd: str) -> bool:
    """Start a program and return whether it started. A thread waits for its exit.

    Without the thread, it would stay a zombie. child_env keeps this widget's graphics variables out
    of it, or a terminal would pass the Intel-only Vulkan driver on.
    """
    try:
        p = subprocess.Popen(list(cmd), start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env.child_env())
    except OSError:
        return False
    threading.Thread(target=p.wait, daemon=True).start()
    return True


def run(*args: str) -> bool:
    """Start a digitalis command."""
    return launch(DG, *args)


def terminal(*cmd: str, title: str = "") -> bool:
    """Run a command in a terminal window. Return False if there is no terminal.

    Uses $DIGITALIS_TERMINAL, Ghostty by default, or else kitty. Both take these options.
    """
    term = TERMINAL if shutil.which(TERMINAL) else "kitty" if shutil.which("kitty") else None
    return bool(term) and launch(term, *([f"--title={title}"] if title else []), "-e", *cmd)


def out(*cmd: str, timeout: float = 1.5, strip: str | None = None) -> str:
    try:
        return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout,
                              env=_env.child_env()).stdout.strip(strip)
    except (OSError, subprocess.SubprocessError):
        return ""


# What is playing, from playerctl. The separator is US (\x1f), because a title can hold a tab or a
# line break. Each field is escaped as markup, so a US in a title is escaped too. Only the final
# newline is removed, because the last fields can be empty, as for a live stream without a length.
MEDIA_FIELDS = ("status", "playerName", "title", "artist", "album", "mpris:artUrl", "position", "mpris:length")
MEDIA_FORMAT = "\x1f".join("{{markup_escape(%s)}}" % f for f in MEDIA_FIELDS)


def read_media() -> str:
    return out("playerctl", "metadata", "--format", MEDIA_FORMAT, strip="\n")


def media_fields(line: str | None) -> list[str]:
    """Return the values of MEDIA_FIELDS, each on one line, or [] without a player."""
    parts = (line or "").split("\x1f")
    return [" ".join(html.unescape(p).split()) for p in parts] if len(parts) == len(MEDIA_FIELDS) else []


def player_name(player: str) -> str:
    """Return a player's name for the user: "firefox.instance_1_9" is Firefox."""
    name = app_name(player.split(".")[0])
    return name if name != name.lower() else name[:1].upper() + name[1:]


PLAY = "\U000f040a"


def cpu_name(cpuinfo: str) -> str:
    """Return the processor's short name from /proc/cpuinfo, or "" if it has none.

    "Intel(R) Core(TM) Ultra 9 275HX" becomes "Intel Core Ultra 9 275HX", and "AMD Ryzen 9 7950X
    16-Core Processor" becomes "AMD Ryzen 9 7950X".
    """
    m = re.search(r"^model name\s*:\s*(.+)$", cpuinfo, re.M)
    name = re.sub(r"\((?:R|TM|C)\)|®|™|@.*|\b(?:with|w/) .*|\b\S+-Core\b|\b(?:CPU|Processor)\b", " ", m[1], flags=re.I) if m else ""
    return " ".join(name.split())


def model_name(name: str) -> str:
    """Return a model's name without its source and tag: "Qwen3-GGUF"."""
    return name.rsplit("/", 1)[-1].split(":")[0] or name


def count_word(n: int) -> str:
    return f"{n} model{'' if n == 1 else 's'}"


# The row's own label is "battery". The mark shows that it is plugged in.
BATTERY_ROW = {labels.BATTERY["Discharging"]: "in use", labels.BATTERY["Not charging"]: "not charging"}


class Latest:
    """Applies the newest value on a thread and drops the ones in between. See widgets/quick.

    With a thread for each value, a slider's changes could finish in the wrong order.
    """

    def __init__(self, apply):
        self.apply, self.val, self.busy = apply, None, False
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
            try:
                self.apply(v)
            except Exception:  # noqa: BLE001
                pass


class Poller:
    """Reads every slow source on one thread, each at its own interval.

    The UI thread takes only the newest values, and never waits for a source.
    """

    def __init__(self):
        self.vals: dict = {}
        self.at: dict = {}                             # key -> when the reading of its value began
        self.asked: dict = {}                          # key -> when resume or kick last asked for it
        self.jobs: list = []
        self.told: dict = {}                           # key -> called on this thread after a new value
        self.awake = threading.Event()
        self.awake.set()
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, key: str, fn, every: float, first: float = 0.0) -> None:
        self.jobs.append([key, fn, every, time.monotonic() + first])

    def pause(self) -> None:
        self.awake.clear()

    def resume(self, later: dict | None = None) -> None:
        """Read every source at once, but those in `later` only after that many seconds.

        One that measures a difference needs some time to measure over.
        """
        now, later = time.monotonic(), later or {}
        for j in self.jobs:
            j[3] = now + later[j[0]] if j[0] in later else 0.0
            self.asked[j[0]] = now
        self.awake.set()

    def get(self, key: str, default=None):
        return self.vals.get(key, default)

    def fresh(self, key: str, since: float) -> bool:
        """Return whether the reading of this value began after `since`, time.monotonic()."""
        return self.at.get(key, -1.0) >= since

    def kick(self, key: str) -> None:
        for j in self.jobs:
            if j[0] == key:
                j[3] = 0.0
                self.asked[key] = time.monotonic()

    def _loop(self) -> None:
        while True:
            self.awake.wait()                          # hidden: read nothing
            for j in list(self.jobs):
                if not self.awake.is_set():            # hidden in the middle of a round
                    break
                if time.monotonic() >= j[3]:
                    began = time.monotonic()
                    try:
                        self.vals[j[0]] = j[1]()
                        self.at[j[0]] = began
                        if j[0] in self.told:
                            self.told[j[0]]()
                    except Exception:  # noqa: BLE001
                        pass
                    # If it was asked for again during the reading, read it again at once. That
                    # reading may have begun before the console was closed and opened.
                    if self.asked.get(j[0], -1.0) < began:
                        j[3] = time.monotonic() + j[2]
            time.sleep(0.05)


GPU_READER = dgpu.Reader(DGPU)


def gpu_state() -> tuple[str, list[str], str]:
    """Return the discrete GPU's power state, the programs that use it, and nvidia-smi's reading.

    The reading is "" while the GPU sleeps or nobody uses it. This never wakes the GPU, and doesn't
    ask so often that it would stay awake (common/dgpu.py).
    """
    if DGPU is None:
        return "none", [], ""
    st, names, r = GPU_READER()
    detail = ""
    if r and None not in (r["temp"], r["power"], r["util"]):
        detail = f"{r['temp']:.0f}°C · {r['power']:.0f} W · {r['util']:.0f}%"
    return st, names, detail


def busy_pct(a, b) -> float:
    """Return how busy a CPU was between two psutil.cpu_times() readings, in %.

    Counts as psutil.cpu_percent does: user time includes guest time, and iowait is idle. But that
    keeps its last reading for each thread, so the first call on another thread says 0 %.
    """
    d = {f: max(0.0, getattr(b, f) - getattr(a, f)) for f in b._fields}
    total = sum(d.values()) - d.get("guest", 0.0) - d.get("guest_nice", 0.0)
    idle = d.get("idle", 0.0) + d.get("iowait", 0.0)
    return round(100 * (total - idle) / total, 1) if total > 0 else 0.0


class SysReader:
    """CPU, memory, temperature and network rates, read each second on the poller's thread."""

    def __init__(self):
        self.prime()

    def prime(self) -> None:
        """Measure CPU use and network rates from now. Call it only while the poller is paused.

        Each figure is a difference from the reading before. Without this, the first one would be
        the average over the whole time while hidden.
        """
        self.cpus = psutil.cpu_times(percpu=True)
        self.net, self.t = self.counted(), time.monotonic()

    @staticmethod
    def counted() -> tuple | None:
        """Return (name, bytes received, bytes sent) of the default route's interface, or None.

        The sum over all interfaces has local traffic too, and a VPN's traffic twice.
        """
        iface = hw.default_iface()
        n = psutil.net_io_counters(pernic=True).get(iface) if iface else None
        return (iface, n.bytes_recv, n.bytes_sent) if n else None

    @staticmethod
    def instant() -> dict:
        """Return what one read of /proc and sysfs gives, in about 2 ms.

        show() calls it on the UI thread, so the first frame has present figures. Not the battery:
        its first reading can wake the embedded controller, about 100 ms.
        """
        f = psutil.cpu_freq()
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        return {"freq": f.current if f else None, "temp": hw.cpu_temp(),
                "load": os.getloadavg()[:2], "vm": (vm.percent, vm.used, vm.total),
                # All from the same read of /proc/meminfo.
                "avail": vm.available, "cache": getattr(vm, "cached", 0) + getattr(vm, "buffers", 0),
                "swap": (sw.used, sw.total),
                "dgpu": (hw.runtime_status(DGPU_INFO) or "unknown") if DGPU_INFO else "none", "igpu": igpu_freq(),
                "up": time.time() - psutil.boot_time()}

    def __call__(self) -> dict:
        cpus = psutil.cpu_times(percpu=True)
        per = [busy_pct(a, b) for a, b in zip(self.cpus, cpus, strict=False)]
        self.cpus = cpus
        n, now = self.counted(), time.monotonic()
        dt, rx, tx = max(0.1, now - self.t), 0.0, 0.0
        if n and self.net and n[0] == self.net[0]:       # another interface: measure from here
            rx, tx = (max(0.0, (a - b) / dt) for a, b in zip(n[1:], self.net[1:], strict=True))
        self.net, self.t = n, now
        return {**self.instant(), "at": now, "per": per, "net": (rx, tx)}


def power() -> tuple | None:
    """Return the batteries' charge, state and draw, or None without a battery."""
    b = battery()
    return (*b, bat_watts()) if b else None


def read_profile() -> str:
    """Return the active power profile, or "" if it is unknown.

    Asks the daemon over D-Bus. `powerprofilesctl get` is a Python program that takes 70 ms, and
    every reading after it would wait. It is the fallback.
    """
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
    return out("powerprofilesctl", "get", timeout=3)


def asleep() -> bool:
    """Return whether the session is locked or every screen is off. False if Hyprland can't say."""
    try:
        lock, mons = hypr.answers("locked", "monitors", timeout=0.5)
        return bool(lock.get("locked")) or bool(mons) and all(not m.get("dpmsStatus", True) for m in mons)
    except (OSError, ValueError, AttributeError):
        return False


def audio_state() -> tuple[str, str, str]:
    return (out("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"), out("wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"),
            out("wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"))


def volume(answer: str) -> tuple[int, bool] | None:
    """Return (%, muted) from `wpctl get-volume`, or None if it had no answer. 0 is a volume."""
    try:
        return round(float(answer.split()[1]) * 100), "MUTED" in answer
    except (IndexError, ValueError):
        return None


def sink_name(inspect: str) -> str:
    """Return the output's short name from `wpctl inspect`.

    That is its nick if the description ends with it, after the sound card's long name: "800 Series
    Chipset Family Audio Context Engine (ACE) Speaker".
    """
    p = {}
    for line in inspect.splitlines():
        k, eq, v = line.partition("=")
        if eq:
            p[k.strip(" *\t")] = v.strip().strip('"')
    desc, nick = p.get("node.description", ""), p.get("node.nick", "")
    return nick if nick and desc.endswith(" " + nick) else desc or nick


def mmss(us: float) -> str:
    s = max(0, int(us / 1e6))
    return labels.mmss(s)


class Opens(Gtk.Box):
    """A box that Tab stops at while it is focusable. A Gtk.Box passes Tab on to its children."""

    def do_focus(self, way: Gtk.DirectionType) -> bool:
        if not self.get_focusable():
            return Gtk.Box.do_focus(self, way)
        if self.is_focus() or self.get_focus_child() is not None:
            return Gtk.Box.do_focus(self, way) if way == Gtk.DirectionType.TAB_FORWARD else False
        root = self.get_root()
        if root is None or not self.get_mapped() or not self.is_sensitive():
            return False
        root.set_focus(self)
        return True


class Tight(Gtk.BoxLayout):
    """A box layout that asks only for its minimum width.

    With its natural width, that of every ellipsized label in full, the card would change its size
    with a model's name or a track's title.
    """

    def do_measure(self, widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        minimum, natural, min_base, nat_base = Gtk.BoxLayout.do_measure(self, widget, orientation, for_size)
        if orientation == Gtk.Orientation.HORIZONTAL:
            natural = minimum
        return minimum, natural, min_base, nat_base


class Rows(Gtk.Stack):
    """A card's rows, or one line instead of them, always as high as `most` rows."""

    def __init__(self, most: int, row):
        super().__init__(vhomogeneous=True, hhomogeneous=False)
        self.rows, self.alone, room = pages = [Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4) for _ in range(3)]
        for w in pages:
            self.add_child(w)
        for _ in range(most):
            row(room, "")                              # never visible: only measured
        self.line = row(self.alone, "")
        self.line.set_xalign(0)
        self.line.set_css_classes(["k"])
        self.line.get_parent().set_spacing(0)          # its key is empty

    def say(self, text: str = "") -> None:
        """Show this line instead of the rows, or the rows without a text."""
        self.line.set_text(text)
        self.set_visible_child(self.alone if text else self.rows)


class Spectrum(Gtk.DrawingArea):
    """The sound's spectrum from cava (raw ASCII, mono), bass on the left.

    on_data() takes cava's frames. on_frame() moves the bars towards the newest one, on the
    display's frame clock and only until they arrive.

    A new cava needs about 0.9 s to connect, and its levels are too high for about 1 s more, so its
    first frames fade in. While the console is hidden, cava isn't read: it waits on its full pipe
    and costs nothing. It is kept for KEEP seconds, so the next open has a spectrum at once.
    """

    BARS = 48
    KEEP = 300
    INSTALLED = shutil.which("cava") is not None

    def __init__(self):
        super().__init__()
        self.vals = [0.0] * self.BARS                  # as drawn, moving towards target
        self.target = [0.0] * self.BARS                # cava's newest frame
        self.cmap, self.cmap_src = [], None
        self.proc = None
        self.born = 0.0                                # when cava's first sound arrived
        self.drawn = [0.0] * self.BARS                 # the bars of the last picture
        self.on = False                                # the console is open
        self.frame_cb = None                           # the frame clock's callback, while the bars move
        self.last = None
        self.reaper = None
        self.watch = None                              # the source of cava's stdout
        self.buf = ""                                  # the start of an incomplete frame
        self.line, self.moved = "", 0.0                # cava's newest frame, and when it last changed
        self.live = True                               # something is playing. See set_live
        self.spawned_at = 0.0                          # when cava was started
        self.backoff = 0.0                             # the wait after cava exits. See gone
        self.next_try = 0.0
        self.set_content_height(34)
        self.set_visible(self.INSTALLED)               # without cava, no strip
        self.set_hexpand(True)
        self.set_draw_func(self.draw)

    def start(self) -> None:
        if self.reaper:
            GLib.source_remove(self.reaper)
            self.reaper = None
        # Begin at zero. The bars from the last time would stand still in the first frames.
        self.vals = [0.0] * self.BARS
        self.target = [0.0] * self.BARS
        self.drawn = [0.0] * self.BARS
        self.line = ""
        self.queue_draw()
        if self.proc is None or self.proc.poll() is not None:
            self.stop()                                # waits for one that has exited
            self._spawn()
        else:                                          # kept while hidden: read it again
            self._listen(drain=True)
        self.on = True

    def _aim(self, target: list[float]) -> None:
        """Set where the bars go, and start the frame clock if they aren't there."""
        self.target = target
        if self.on and self.frame_cb is None and self.vals != target:
            self.last = None
            self.frame_cb = self.add_tick_callback(keep(self.on_frame))

    def _spawn(self) -> None:
        if not self.INSTALLED:
            return
        RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
        cfg = RUN / "hud-cava.conf"
        cfg.write_text(f"[general]\nframerate=60\nbars={self.BARS}\nsleep_timer=2\n[input]\nmethod=pulse\n"
                       "[output]\nmethod=raw\nraw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n"
                       "channels=mono\nmono_option=average\n[smoothing]\nnoise_reduction=10\n")
        try:
            # setpriv: cava has to end with this process, and one that hangs in its audio thread
            # ignores SIGTERM.
            # node.passive: its capture alone doesn't keep the speakers' sink running. The sound
            # card can sleep when nothing plays, also while cava waits here unread. See on_data.
            self.proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         env=_env.child_env({"PULSE_PROP": "node.passive=true"}))
        except OSError:
            self.proc = None
            return
        self.spawned_at = time.monotonic()
        self.born = 0.0
        self._aim([0.0] * self.BARS)
        os.set_blocking(self.proc.stdout.fileno(), False)
        self._listen()

    def _listen(self, drain: bool = False) -> None:
        if self.watch:                                 # suspend()'s watch
            GLib.source_remove(self.watch)
            self.watch = None
        fd = self.proc.stdout.fileno()
        if drain:                                      # old sound, from before its pipe was full
            try:
                while os.read(fd, 65536):
                    pass
            except OSError:
                pass
        self.buf = ""
        self.watch = resident.fd_add_full(GLib.PRIORITY_HIGH, fd, GLib.IOCondition.IN | GLib.IOCondition.HUP,
                                      self.on_data)

    def on_data(self, fd, cond) -> bool:
        try:
            chunk = os.read(fd, 65536).decode(errors="ignore")
        except BlockingIOError:
            return True
        except OSError:
            chunk = ""
        if not chunk:                                  # cava has exited
            self.watch = None
            self.gone()
            return False
        # A read can end in the middle of a frame. Keep that part for the next one.
        *lines, self.buf = (self.buf + chunk).split("\n")
        lines = [l for l in lines if l.count(";") >= self.BARS]
        if lines:
            # A passive capture gets nothing more once the last player stops, and cava then repeats
            # its last frame. Music never repeats one, so 0.25 s without a change is silence.
            now = time.monotonic()
            if lines[-1] != self.line:
                self.line, self.moved = lines[-1], now
            try:
                self._aim([min(1.0, int(x) / 100) for x in lines[-1].strip(";").split(";")[:self.BARS]]
                          if now - self.moved < 0.25 else [0.0] * self.BARS)
                if not self.born and any(self.target):
                    self.born = time.monotonic()
            except ValueError:
                pass
        return True

    def on_frame(self, _w, clock) -> bool:
        t = clock.get_frame_time() / 1e6
        dt = 1 / 60 if self.last is None else min(0.1, max(0.0, t - self.last))
        self.last = t
        rise, fall = 1 - math.exp(-dt / 0.025), 1 - math.exp(-dt / 0.12)
        moved, there = False, True
        for i, (v, g, d) in enumerate(zip(self.vals, self.target, self.drawn, strict=False)):
            nv = v + (g - v) * (rise if g > v else fall)
            # Or 0.007 (a quarter of a pixel) from the last picture. At 240 Hz, the end of a fall is
            # slower than 0.002 a frame, and its last 2 px would stop and then jump.
            if abs(nv - v) > 0.002 or abs(nv - d) > 0.007:
                moved = True
            if abs(g - nv) > 0.002:
                there = False
            self.vals[i] = nv
        young = self.born and time.monotonic() - self.born < 1.0
        if there and not young:                        # at rest: draw the last picture and stop the clock
            self.vals = list(self.target)
            self.drawn = list(self.vals)
            self.queue_draw()
            self.frame_cb = None
            return False
        if moved or young:
            self.drawn = list(self.vals)
            self.queue_draw()
        return True

    def gone(self) -> None:
        """Start cava again after it exited, if the console is open.

        set_live() does it when something plays. Otherwise after 2 s, and twice as long each time
        that cava ran for less than 10 s, up to a minute.
        """
        self.stop()
        if not self.on:
            return
        now = time.monotonic()
        self.backoff = 2.0 if now - self.spawned_at > 10 else min(60.0, max(2.0, self.backoff * 2))
        self.next_try = now + self.backoff
        GLib.timeout_add(int(self.backoff * 1000), self._retry)

    def _retry(self) -> bool:
        if self.on and self.proc is None and time.monotonic() >= self.next_try - 0.05:
            self._spawn()
        return False

    def set_live(self, live: bool) -> None:
        """Take whether something plays. Without it, the bars lose their floor of 2 px.

        They would look like a broken line. The strip keeps its place, so the card's height stays.
        """
        if live and self.on and self.proc is None and time.monotonic() >= self.next_try:
            self._spawn()                              # cava exited in the silence
        if live != self.live:
            self.live = live
            self.queue_draw()

    def suspend(self) -> None:
        """Stop drawing and reading, and stop cava after KEEP seconds.

        Only its end is watched meanwhile, so that it doesn't stay a zombie.
        """
        self.on = False
        if self.frame_cb is not None:
            self.remove_tick_callback(self.frame_cb)
            self.frame_cb = None
        if self.watch:                                 # don't wake up 60 times a second
            GLib.source_remove(self.watch)
            self.watch = None
        if self.proc is not None:
            self.watch = resident.fd_add_full(GLib.PRIORITY_DEFAULT, self.proc.stdout.fileno(),
                                          GLib.IOCondition.HUP | GLib.IOCondition.ERR, self._hup)
        if self.reaper is None:
            self.reaper = GLib.timeout_add_seconds(self.KEEP, self._reap)

    def _hup(self, _fd, _cond) -> bool:
        self.watch = None
        self.stop()
        return False

    def _reap(self) -> bool:
        self.reaper = None
        self.stop()
        return False

    def stop(self) -> None:
        if self.watch:                                 # before its fd closes: a new pipe can get the number
            GLib.source_remove(self.watch)
            self.watch = None
        if self.proc:
            self.proc.kill()                           # SIGKILL: a cava that hangs ignores SIGTERM
            try:
                self.proc.wait(timeout=1)              # or it stays a zombie
            except subprocess.TimeoutExpired:
                pass
            self.proc.stdout.close()
            self.proc = None

    def draw(self, _area, cr, w: int, h: int) -> None:
        src = palette()["cmap"]                        # costs a stat
        if src is not self.cmap_src:
            self.cmap, self.cmap_src = [rgb(c) for c in src], src
        cmap = self.cmap
        age = time.monotonic() - self.born if self.born else 0.0
        gain = min(1.0, age / 0.8)                     # a new cava reads too high at first
        gain = gain * gain * (3 - 2 * gain)
        n = len(self.vals)
        bw = w / n
        floor = 2.0 if self.live else 0.0
        for i, v in enumerate(self.vals):
            v *= gain
            c = cmap[min(len(cmap) - 1, int(v * (len(cmap) - 1)))]
            bh = max(floor, v * h)
            if bh < 0.5:
                continue
            cr.set_source_rgba(*c, 1.0)
            cr.rectangle(i * bw + 1, h - bh, bw - 2, bh)
            cr.fill()


class Spark(Gtk.DrawingArea):
    """The CPU's history as a line, and a strip with a small meter for each core."""

    def __init__(self, n_cores: int):
        super().__init__()
        self.hist: deque[float] = deque(maxlen=90)      # readings since the console opened
        self.cores = [0.0] * n_cores
        self.ready = False                     # there is a reading since the console opened
        self.pal, self.cols = None, None
        self.set_content_height(84)
        self.set_hexpand(True)
        self.set_draw_func(self.draw)

    def draw(self, _area, cr, w: int, h: int) -> None:
        pal = palette()
        if pal is not self.pal:
            self.pal, self.cols = pal, (rgb(pal["primary"]), rgb(pal["border"]), [rgb(c) for c in pal["cmap"]])
        p, m, cmap = self.cols
        strip = 12
        n = len(self.cores)
        cw = w / max(n, 1)
        for i, v in enumerate(self.cores if self.ready else [0.0] * n):
            # A track for each core, filled from the bottom as far as it is busy, in the palette's
            # heat colours. An idle core is an empty track.
            cr.set_source_rgba(*m, 1.0)
            cr.rectangle(i * cw + 1, 0, cw - 2, strip)
            cr.fill()
            f = min(1.0, max(0.0, v / 100))
            if f * strip < 0.5:
                continue
            x = f * (len(cmap) - 1)
            lo, hi = cmap[int(x)], cmap[min(int(x) + 1, len(cmap) - 1)]
            c = tuple(lo[j] + (hi[j] - lo[j]) * (x - int(x)) for j in range(3))
            fh = max(1.0, f * strip)
            cr.set_source_rgba(*c, 1.0)
            cr.rectangle(i * cw + 1, strip - fh, cw - 2, fh)
            cr.fill()
        top, gh = strip + 6, h - strip - 8
        cr.set_source_rgba(*m, 0.8)
        cr.set_line_width(1)
        for frac in (0.25, 0.5, 0.75):
            cr.move_to(0, top + gh * frac)
            cr.line_to(w, top + gh * frac)
        cr.stroke()
        if not self.ready or len(self.hist) < 2:         # no reading since the console opened
            return
        step = w / (self.hist.maxlen - 1)
        left = w - (len(self.hist) - 1) * step
        cr.move_to(left, top + gh)
        for i, v in enumerate(self.hist):
            cr.line_to(left + i * step, top + gh * (1 - v / 100))
        cr.line_to(w, top + gh)
        cr.close_path()
        cr.set_source_rgba(*p, 0.12)
        cr.fill_preserve()
        cr.new_path()
        for i, v in enumerate(self.hist):
            (cr.move_to if i == 0 else cr.line_to)(left + i * step, top + gh * (1 - v / 100))
        cr.set_source_rgba(*p, 0.95)
        cr.set_line_width(1.6)
        cr.stroke()


class OneLine(Gtk.LayoutManager):
    """A line of text with a fixed height and baseline.

    A title in Japanese or Arabic uses a font with higher lines, which would move everything below.
    """

    def __init__(self, height: int = 20, baseline: int = 16):
        super().__init__()
        self.height, self.baseline = height, baseline

    @classmethod
    def of(cls, label: Gtk.Label, height: int, baseline: int) -> Gtk.Box:
        box = Gtk.Box()
        box.set_layout_manager(cls(height, baseline))
        box.append(label)
        return box

    def do_measure(self, widget, orientation, for_size):
        if orientation == Gtk.Orientation.VERTICAL:
            return self.height, self.height, -1, -1
        low, natural, _a, _b = widget.get_first_child().measure(orientation, -1)
        return low, natural, -1, -1

    def do_allocate(self, widget, width, height, _baseline):
        child = widget.get_first_child()
        _low, natural, _a, base = child.measure(Gtk.Orientation.VERTICAL, width)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = 0, self.baseline - base if base >= 0 else 0, width, natural
        child.size_allocate(rect, -1)


class Hud(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.css = Gtk.CssProvider()
        self.hint_css = Gtk.CssProvider()            # snap.css, for the footer's keys
        # label -> when its message ends. Not `hold`: Gio.Application has that.
        self.held: dict = {}
        self.hints: dict = {}         # panel -> the label of its hint, "BTOP ›"
        self.said: dict = {}          # hint -> (its own text, the timer that restores it)
        self.since = 0.0              # when the console was last shown. See got
        self.last_at = 0.0            # the system reading that tick() last drew
        # The reading of Ollama's models after which "installed" was last asked for again.
        self.llm_asked = 0.0
        self.css_dirty = False        # restyled while hidden
        self.steady = resident.Steady()              # no transitions while new colours are loaded
        self.css_stamp = None         # (mtime, inode, size) of the loaded stylesheets
        self.art_url = ""
        self.art: tuple = ("", None)  # URL and texture of the last cover
        self.waiting: set = set()     # the readings that the card still waits for
        self.hold_id = 0
        self.vol_touched = 0.0
        self.sysread = SysReader()
        self.timers: list[int] = []
        self.shown = False
        self._vol_sync = False
        self.css_added = False
        self.connect("activate", self.build)

    # ui helpers ---------------------------------------------------------------
    @staticmethod
    def lbl(text: str = "", cls: str | None = None, xalign: float = 0.0) -> Gtk.Label:
        l = Gtk.Label(label=text, xalign=xalign)
        if cls:
            for c in cls.split():
                l.add_css_class(c)
        return l

    ACTIVATE = (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter, Gdk.KEY_space)

    @classmethod
    def clickable(cls, widget: Gtk.Widget, action, name: str = "") -> None:
        """Make a panel or a row open something, on a click and with Enter or Space."""
        widget.add_css_class("clickable")
        widget.set_cursor_from_name("pointer")
        g = Gtk.GestureClick()
        g.connect("released", lambda *_: action())
        widget.add_controller(g)
        widget.set_focusable(True)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, kv, _k, _m: (action(), True)[1] if kv in cls.ACTIVATE else False)
        widget.add_controller(keys)
        if name:
            widget.update_property([Gtk.AccessibleProperty.LABEL], [name])

    def panel(self, title: str, cls: str = "", action=None, hint: str = "", head: bool = True) -> tuple[Gtk.Box, Gtk.Box]:
        # A button for a screen reader. The role can only be set when the widget is made.
        box = (Opens if action else Gtk.Box)(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                                          accessible_role=Gtk.AccessibleRole.BUTTON if action else Gtk.AccessibleRole.GROUP)
        box.add_css_class("panel")
        if cls:
            box.add_css_class(cls)
        if not head:                                   # only a screen reader gets the name
            box.update_property([Gtk.AccessibleProperty.LABEL], [title])
            return box, box
        head = Gtk.Box(spacing=8)
        head.add_css_class("panel-top")
        head.append(self.lbl(title, "panel-head"))
        if hint:
            sp = Gtk.Box()
            sp.set_hexpand(True)
            head.append(sp)
            self.hints[box] = self.lbl(hint + "  ›", "panel-hint")
            head.append(self.hints[box])
        for w in (head.get_first_child(), head.get_last_child()):
            w.set_valign(Gtk.Align.BASELINE_FILL)          # one line for the title and the hint, in any font
        box.append(head)
        if action:
            self.clickable(box, action, f"{title}: open {hint.lower()}" if hint else title)
        return box, box

    def kv(self, parent: Gtk.Box, key: str, action=None, above: int = 0, below: int = 0) -> Gtk.Label:
        """Add a row with a key and return its value's label. `above` and `below` pad the row."""
        # 16 px: with 8, a long value reads as one string with its key.
        row = (Opens if action else Gtk.Box)(spacing=16, accessible_role=Gtk.AccessibleRole.BUTTON if action else Gtk.AccessibleRole.GENERIC)
        row.add_css_class("row")
        row.append(self.lbl(key, "k"))
        v = self.lbl("", "v", 1.0)
        v.set_hexpand(True)
        v.set_ellipsize(Pango.EllipsizeMode.END)       # a long name mustn't widen the console
        row.get_first_child().set_valign(Gtk.Align.START)       # beside the first of two lines
        row.append(v)
        for w in (row.get_first_child(), v):
            w.set_margin_top(above)
            w.set_margin_bottom(below)
        if action:
            self.clickable(row, action, key)
        parent.append(row)
        return v

    def opened(self, started: bool, panel: Gtk.Box | None = None, why: str = "") -> None:
        """Close the console if a tool has started. Otherwise say `why` on the panel's hint."""
        if started:
            self.hide()
        elif panel is not None and panel in self.hints:
            self.say(self.hints[panel], why)

    def say(self, label: Gtk.Label, text: str) -> None:
        """Show a message on a label for 1.6 s, then its own text again.

        Only for a label that tick() doesn't write. A second message replaces the first and starts
        the time again.
        """
        own, timer = self.said.pop(label, (label.get_text(), 0))
        if timer:
            GLib.source_remove(timer)
        label.set_text(text)

        def back() -> bool:
            self.said.pop(label, None)
            label.set_text(own)
            return False
        self.said[label] = (own, GLib.timeout_add(1600, back))

    def flash(self, label: Gtk.Label, text: str) -> None:
        label.set_text(text)
        self.held[label] = time.monotonic() + 1.6

    # build --------------------------------------------------------------------
    def build(self, _app) -> None:
        _env.steady_icons()
        _env.panel_theme()                   # its colours are in hud.css
        self.load_css()
        win = Gtk.Window(application=self)
        win.add_css_class("hud")
        win.set_decorated(False)
        self.layer = bool(LayerShell and LayerShell.is_supported() and "--window" not in sys.argv)
        if self.layer:
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, NAMESPACE)
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            # The console holds the keyboard, so it covers the whole screen: a click beside the card
            # closes it. With a smaller surface, a click would reach a window that gets no keys.
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)          # over the bar too
            # close: another layer that takes the keyboard, a change of workspace and
            # Super+Ctrl+Escape close the console, as Esc does.
            modal.keyboard(win, LayerShell.KeyboardMode.EXCLUSIVE, close=self.hide)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, kv, _k, _m: (self.hide(), True)[1] if kv == Gdk.KEY_Escape else False)
        win.add_controller(keys)

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        frame.set_layout_manager(Tight(orientation=Gtk.Orientation.VERTICAL))
        frame.add_css_class("hud-frame")
        # A fixed width, less on a small screen (fit). Every value is cut to it, so the size stays.
        frame.set_size_request(WIDTH, -1)
        for side in ("top", "bottom", "start", "end"):      # room for the card's shadow
            getattr(frame, f"set_margin_{side}")(MARGIN)
        title = Gtk.Box(spacing=12)
        title.add_css_class("hud-title")
        title.append(self.lbl("SYSTEM CONSOLE", "tab"))
        sp = Gtk.Box()
        sp.set_hexpand(True)
        title.append(sp)
        self.title_r = self.lbl("", "right")
        title.append(self.title_r)
        frame.append(title)
        self.title_box = title

        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        grid.add_css_class("hud-body")

        # CPU, two columns wide. `digitalis btop` shows a btop that is open before it starts one.
        has_btop = shutil.which("btop") is not None
        btop = (lambda: self.opened(run("btop"))) if has_btop else None
        model = cpu_name(read(Path("/proc/cpuinfo")))
        cpu, c = self.panel(" · ".join(x for x in ("CPU", model.upper()) if x), action=btop, hint="BTOP" if has_btop else "")
        name = c.get_first_child().get_first_child()
        name.set_hexpand(True)                       # a long one is cut, not the hint beside it
        name.set_ellipsize(Pango.EllipsizeMode.END)
        head = Gtk.Box(spacing=14)
        # As wide as "100%", so that the lines beside it don't move between 9% and 10%.
        self.cpu_big = self.lbl("", "big")
        room = Gtk.Overlay(valign=Gtk.Align.START)
        room.set_child(self.lbl("100%", "big"))
        room.get_child().set_opacity(0)
        room.add_overlay(self.cpu_big)
        head.append(room)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START)
        self.cpu_freq = self.lbl("", "v")                # in the mono font, as every value
        self.cpu_temp = self.lbl("", "v")
        self.cpu_temp.set_visible(hw.cpu_temp_input() is not None)      # no sensor, as in a VM: no line
        self.load = self.lbl("", "v")
        self.load.set_tooltip_text("Averages over 1 and 5 minutes")
        for w in (self.cpu_freq, self.cpu_temp, self.load):
            info.append(w)
        head.append(info)
        c.append(head)
        self.spark = Spark(psutil.cpu_count())
        c.append(self.spark)
        grid.attach(cpu, 0, 0, 2, 1)

        # Memory.
        mem, m = self.panel("MEMORY", action=btop, hint="BTOP" if has_btop else "")
        self.mem_big = self.lbl("", "big")
        m.append(self.mem_big)
        self.mem_bar = Gtk.LevelBar(min_value=0, max_value=1)
        m.append(self.mem_bar)
        self.mem_used = self.kv(m, "used")
        self.mem_avail = self.kv(m, "available")
        self.mem_cache = self.kv(m, "cache")
        self.swap = self.kv(m, "swap")
        grid.attach(mem, 2, 0, 1, 1)

        # A hybrid laptop's discrete GPU with a row for the one that draws the desktop, or the only
        # GPU by its name. nvidia-smi is only for NVIDIA's.
        smi = NVIDIA or bool(not DGPU_INFO and DISPLAY_GPU and DISPLAY_GPU["vendor"] == "nvidia")
        gpu, g = self.panel("GPU · DISCRETE" if DGPU_INFO else "GPU", action=self.on_gpu if smi else None,
                            hint="NVIDIA-SMI" if smi else "")
        self.gpu_panel = gpu
        self.dgpu_big = self.lbl("", "big")
        self.dgpu_big.set_ellipsize(Pango.EllipsizeMode.END)       # a GPU's name can be long
        g.append(self.dgpu_big)
        if DGPU_INFO:
            self.gpu_rows = Rows(3, self.kv)
            g.append(self.gpu_rows)
            self.dgpu_detail = self.kv(self.gpu_rows.rows, "now")
            self.clients = self.kv(self.gpu_rows.rows, "used by")
            self.igpu = self.kv(self.gpu_rows.rows, "integrated GPU")
            self.igpu.get_parent().set_visible(IGPU_FREQ is not None)
        else:
            name = hw.gpu_name(DISPLAY_GPU["pci"]) if DISPLAY_GPU else ""
            self.dgpu_big.set_text(name or (DISPLAY_GPU["vendor"].upper() if DISPLAY_GPU else "—"))
            self.dgpu_big.set_css_classes(["big"] if DISPLAY_GPU else ["big", "dim"])
            self.igpu = self.kv(g, "clock")
            self.igpu.get_parent().set_visible(IGPU_FREQ is not None)      # NVIDIA's isn't in sysfs
            self.kv(g, "driver").set_text(DISPLAY_GPU["driver"] if DISPLAY_GPU else "—")
        # Without Ollama, the GPU's panel takes its place too.
        grid.attach(gpu, 0, 1, 1 if HAS_OLLAMA else 2, 1)
        self.llm_big = self.lbl("", "big")
        self.llm_big.set_ellipsize(Pango.EllipsizeMode.END)        # a model's name can be long
        if HAS_OLLAMA:
            llm, o = self.panel("OLLAMA", action=lambda: self.opened(run("llm")), hint="MODELS")
            self.llm_tag = self.lbl("", "quick-tag on")            # see loaded()
            self.llm_tag.set_valign(Gtk.Align.BASELINE_FILL)
            o.get_first_child().insert_child_after(self.llm_tag, o.get_first_child().get_first_child())
            o.append(self.llm_big)
            self.llm_rows = Rows(3, self.kv)
            o.append(self.llm_rows)
            self.llm_detail = self.kv(self.llm_rows.rows, "loaded")
            self.llm_vram = self.kv(self.llm_rows.rows, "GPU memory")
            self.llm_count = self.kv(self.llm_rows.rows, "on disk")
            grid.attach(llm, 1, 1, 1, 1)

        # Power and network. Without a battery, it says PLUGGED IN and has no battery row.
        pw, p = self.panel("POWER · NETWORK")
        self.bat_big = self.lbl("", "big")
        figure = Gtk.Box(spacing=6)
        figure.append(self.bat_big)
        self.bat_mark = charge.Mark(24)
        figure.append(self.bat_mark)
        p.append(figure)
        self.bat_detail = self.kv(p, "battery")
        self.has_bat = bool(hw.batteries())
        if not self.has_bat:
            self.bat_big.set_text("PLUGGED IN")
            self.bat_big.set_css_classes(["big", "dim"])
            self.bat_detail.get_parent().set_visible(False)
        has_profiles = shutil.which("powerprofilesctl") is not None
        editor = shutil.which("nm-connection-editor") is not None
        # These rows can be clicked, so they touch: the panel's 4 px between rows are inside them.
        run_ = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        p.append(run_)
        self.profile = self.kv(run_, "profile", action=self.cycle_profile if has_profiles else None, below=2)
        self.net = self.kv(run_, "rate", action=(lambda: self.opened(launch("nm-connection-editor"))) if editor else None,
                           above=2 if has_profiles else 0, below=2)
        self.ip = self.kv(run_, "address", action=self.copy_ip, above=2)
        grid.attach(pw, 2, 1, 1, 1)

        # Now playing, two columns wide.
        med, md = self.panel("NOW PLAYING", "media")
        row = Gtk.Box(spacing=14)
        self.cover = Gtk.Image()          # not a Picture, which asks for the cover's full size
        self.cover.add_css_class("cover")
        self.cover.set_pixel_size(104)
        # Without a cover, a glyph in a tile.
        self.cover_stack = Gtk.Stack()
        self.cover_stack.add_named(self.lbl("\U000f075a", "hud-cover-glyph", 0.5), "glyph")
        self.cover_stack.add_named(self.cover, "art")
        self.cover_stack.set_size_request(104, 104)
        self.cover_stack.set_valign(Gtk.Align.START)
        row.append(self.cover_stack)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        info.set_hexpand(True)
        self.m_title = self.lbl("", "media-title")
        self.m_title.set_ellipsize(3)
        self.m_sub = self.lbl("", "media-sub")
        self.m_sub.set_ellipsize(3)
        info.append(OneLine.of(self.m_title, 20, 16))
        info.append(OneLine.of(self.m_sub, 18, 14))
        prog = Gtk.Box(spacing=10)
        self.m_bar = Gtk.LevelBar(min_value=0, max_value=1)
        self.m_bar.set_hexpand(True)
        self.m_bar.set_valign(Gtk.Align.CENTER)
        self.m_time = self.lbl("", "time")
        prog.append(self.m_bar)
        prog.append(self.m_time)
        info.append(prog)
        btns = Gtk.Box(spacing=6)
        self.m_btns = []
        for icon, cmd, tip in (("\U000f04ae", "previous", "Previous track"), (PLAY, "play-pause", "Play or pause"),
                               ("\U000f04ad", "next", "Next track")):
            b = Gtk.Button(label=icon, tooltip_text=tip)
            resident.name_it(b, tip)
            b.add_css_class("ctl")
            b.add_css_class("icon")
            b.set_cursor_from_name("pointer")
            b.connect("clicked", lambda _b, c=cmd: (launch("playerctl", c), self.soon("media", self.tick_media)))
            btns.append(b)
            self.m_btns.append(b)
        self.m_play = self.m_btns[1]
        self.m_player = self.lbl("", "k")
        self.m_player.set_margin_start(8)
        btns.append(self.m_player)
        info.append(btns)
        # With nothing playing, one line replaces the track and its buttons.
        self.m_none = self.lbl("Nothing playing", "media-title dim")
        self.m_stack = Gtk.Stack()
        self.m_stack.add_named(info, "track")
        self.m_stack.add_named(self.m_none, "none")
        row.append(self.m_stack)
        md.append(row)
        self.spectrum = Spectrum()
        md.append(self.spectrum)
        grid.attach(med, 0, 2, 2, 1)

        # Sound.
        aud, a = self.panel("SOUND", action=None)
        self.vol_big = self.lbl("", "big")
        a.append(self.vol_big)
        self.vol = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.vol.set_draw_value(False)
        self.vol.update_property([Gtk.AccessibleProperty.LABEL], ["Output volume"])
        self.vol.connect("value-changed", self.on_volume)
        a.append(self.vol)
        arow = Gtk.Box(spacing=6)
        self.mute_btn = Gtk.Button(label="MUTE")
        self.mute_btn.add_css_class("ctl")
        self.mute_btn.connect("clicked", lambda _b: (launch("wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"),
                                                    self.soon("audio", self.tick_audio)))
        self.mic_btn = Gtk.Button(label="MIC")
        self.mic_btn.add_css_class("ctl")
        self.mic_btn.connect("clicked", lambda _b: (launch("wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"),
                                                   self.soon("audio", self.tick_audio)))
        for b in (self.mute_btn, self.mic_btn):
            b.set_cursor_from_name("pointer")
            arow.append(b)
        arow.set_margin_bottom(6)                    # with the panel's 4, between the buttons and the row
        a.append(arow)
        mixer = shutil.which("pavucontrol") is not None
        self.sink = self.kv(a, "output", action=(lambda: self.opened(launch("pavucontrol"))) if mixer else None)
        self.sink.set_ellipsize(Pango.EllipsizeMode.MIDDLE)        # a device's name says most at its ends
        grid.attach(aud, 2, 2, 1, 1)

        # Controls, three columns wide. No heading: each row has its own.
        ctl, k = self.panel("CONTROL", head=False)
        rows = Gtk.Grid(column_spacing=14, row_spacing=8, column_homogeneous=True)
        # MODE takes the whole width, for every mode there is (refresh_modes).
        self.mode_btns: dict[str, Gtk.Button] = {}
        self.mode_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.mode_rows.append(self.lbl("MODE", "hud-ctl-label"))
        rows.attach(self.mode_rows, 0, 0, 2, 1)
        self.refresh_modes()
        self.wall_btns = self.wall_seg(rows, 0, 1)
        self.fx_btns = self.seg(rows, 1, 1, "SCREEN EFFECT", [(key, name.upper()) for key, name in labels.FX],
                                lambda n: (run("fx", n), self.soon_ctl()))
        self.perf_switch(rows, 1, 2)                 # beside the wallpaper's name
        k.append(rows)
        grid.attach(ctl, 0, 3, 3, 1)

        # The body scrolls if the screen is lower than the console. See fit.
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                         vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                         propagate_natural_height=True, propagate_natural_width=True)
        self.scroll.set_child(grid)
        self.scroll.add_css_class("menu-scroll")     # the menus' scrollbar: 3 px, over the text
        over = Gtk.Overlay()
        over.set_child(self.scroll)
        # The body fades out at an edge that hides more.
        self.fades = {}
        for edge, align in (("top", Gtk.Align.START), ("bottom", Gtk.Align.END)):
            f = Gtk.Box(valign=align, can_target=False, visible=False)
            f.add_css_class("hud-fade")
            f.add_css_class(edge)
            over.add_overlay(f)
            self.fades[edge] = f
        for sig in ("value-changed", "changed"):
            self.scroll.get_vadjustment().connect(sig, lambda *_: self.edges())
        frame.append(over)
        foot = Gtk.Box(spacing=5, halign=Gtk.Align.FILL)
        foot.add_css_class("footer")
        foot.append(Gtk.Box(hexpand=True))
        for key, word in HINTS:
            for text, cls in ((key, "snap-key"), (word, "snap-hint")):
                w = self.lbl(text, cls)
                w.set_valign(Gtk.Align.CENTER)
                foot.append(w)
        frame.append(foot)
        self.foot = foot
        self.frame = frame
        self.fitted = None
        win.connect("realize", lambda w: w.get_surface().connect("layout", lambda _s, sw, sh: self.fit(sw, sh)))
        # The only fade: the layer has no animation in Hyprland (rules.conf, hud-no-anim).
        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                transition_duration=labels.PANEL_MS)
        self.rev.set_child(frame)
        self.rev.connect("notify::child-revealed", self.on_revealed)
        away = Gtk.GestureClick()
        away.connect("pressed", self.on_press)
        win.add_controller(away)
        # On whole device pixels. Centred by GTK at a scale of 1.25, the card's edges can fall
        # between two, and its border is blurred (common/pixels.py).
        holder = Gtk.Box()
        holder.set_layout_manager(pixels.Centre())
        holder.append(self.rev)
        win.set_child(holder)
        self.win = win
        self.set_vol = Latest(lambda v: out("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{v / 100:.2f}"))

        resident.on_signal(signal.SIGTERM, self.quit)
        resident.on_signal(signal.SIGUSR1, self.toggle, stay=True)
        resident.on_signal(signal.SIGUSR2, self.restyle, stay=True)
        resident.write_pid("hud")
        words.serve(SOCK, lambda _words: None)          # only for `ping`: the key sends SIGUSR1
        self.poll = Poller()
        # In this order at each open: first what the card waits for (see show), then the quick ones.
        # Ollama is last, because it can take its whole timeout.
        self.poll.add("audio", audio_state, 1.0)
        self.poll.add("media", read_media, 1.0)
        self.awaited = ("audio", "media")
        if self.has_bat:
            self.poll.add("power", power, 1.0)
            self.awaited += ("power",)
        for key in self.awaited:                     # drawn on arrival. See landed
            self.poll.told[key] = lambda k=key: GLib.idle_add(self.landed, k)
        self.poll.add("ip", self.local_ip, 10.0)
        # Ask only for what this machine has.
        if DGPU_INFO:
            self.poll.add("gpu", gpu_state, 3.0)             # slow: scans /proc and runs nvidia-smi
        if has_profiles:
            self.poll.add("profile", read_profile, 15.0)
        else:
            self.profile.get_parent().set_visible(False)
        if HAS_OLLAMA:
            self.poll.add("models", ollama, 3.0)
            self.poll.add("installed", ollama_installed, 30.0)      # changes only with a pull or a removal
        # Close when the screen locks or goes off. An open console would read all sources meanwhile.
        self.poll.add("asleep", asleep, 2.0)
        self.poll.told["asleep"] = lambda: self.poll.get("asleep") and GLib.idle_add(lambda: (self.hide(), False)[1])
        self.poll.vals["sys"] = self.sysread()
        self.poll.add("sys", self.sysread, 1.0, first=1.0)
        # Draw the first reading after an open on arrival, not at the next second.
        self.poll.told["sys"] = lambda: GLib.idle_add(
            lambda: (self.shown and self.last_at < self.since and self.tick(), False)[1])
        self.warming = None
        if "--hidden" in sys.argv:
            self.poll.pause()
            GLib.idle_add(self.warm)
        else:
            self.show()
        if "--snapshot" in sys.argv:
            GLib.timeout_add(2500, self.snapshot, sys.argv[sys.argv.index("--snapshot") + 1])

    def edges(self) -> None:
        adj = self.scroll.get_vadjustment()
        at, end = adj.get_value(), adj.get_upper() - adj.get_page_size()
        self.fades["top"].set_visible(at > adj.get_lower() + 0.5)
        self.fades["bottom"].set_visible(end - at > 0.5)

    def seg(self, grid: Gtk.Grid, col: int, row: int, title: str, options: list[tuple[str, str]], on_pick,
            span: int = 1) -> dict:
        """Add a labelled row of buttons to CONTROL. Return the buttons by key."""
        cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        cell.append(self.lbl(title, "hud-ctl-label"))
        box, btns = self.buttons(options, on_pick)
        cell.append(box)
        grid.attach(cell, col, row, span, 1)
        return btns

    @staticmethod
    def buttons(options: list[tuple[str, str]], on_pick) -> tuple[Gtk.Box, dict]:
        """Return one row of buttons, and the buttons by key."""
        box = Gtk.Box(homogeneous=True)
        box.add_css_class("seg")
        btns = {}
        for key, text in options:
            b = Gtk.Button(label=text)
            b.get_child().set_use_markup(True)       # a mode's text is markup, with its accent
            b.set_cursor_from_name("pointer")
            b.connect("clicked", lambda _b, n=key: on_pick(n))
            btns[key] = b
            box.append(b)
        return box, btns

    def wall_seg(self, grid: Gtk.Grid, col: int, row: int) -> dict:
        """Add WALLPAPER: the kinds, and below them the wallpaper's name with ‹ › to change it.

        A kind without any wallpaper opens the manager.
        """
        btns = self.seg(grid, col, row, "WALLPAPER", [*((k, n.upper()) for k, n in labels.KINDS), ("off", "OFF")],
                        self.pick_wall_kind)
        line = Gtk.Box(spacing=6, valign=Gtk.Align.CENTER)
        for text, step, what in (("‹", -1, "Previous"), (None, 0, ""), ("›", 1, "Next")):
            if text is None:
                self.wall_name = self.lbl("", "v", 0.5)
                self.wall_name.set_hexpand(True)
                self.wall_name.set_ellipsize(Pango.EllipsizeMode.END)
                line.append(self.wall_name)
                continue
            b = Gtk.Button(label=text)
            b.add_css_class("ctl")
            b.add_css_class("icon")
            b.set_cursor_from_name("pointer")
            resident.name_it(b, f"{what} wallpaper")
            b.connect("clicked", lambda _b, d=step: self.step_wall(d))
            line.append(b)
        grid.attach(line, col, row + 1, 1, 1)
        self.wall_lib, self.wall_lib_key = {"clips": {}, "models": {}, "reels": {}}, None
        self.wall_want, self.wall_until = None, 0.0  # the last step, until state.json has it
        self.set_wall = Latest(lambda words: out(DG, "wall", *words, timeout=10))
        return btns

    def wall_library(self):
        """Return library.py and its data, which is read again only after a change."""
        d = str(REPO / "widgets" / "wall")
        if d not in sys.path:
            sys.path.insert(0, d)
        import library as L
        key = []
        for f in (L.INDEX, L.REELS):
            try:
                key.append(f.stat().st_mtime_ns)
            except OSError:
                key.append(None)
        if key != self.wall_lib_key:
            try:
                self.wall_lib, self.wall_lib_key = L.load(), key
            except Exception as e:                   # the scenes work without the library
                print(f"hud: wallpaper library: {e}", file=sys.stderr)
        return L, self.wall_lib

    def wall_variants(self, kind: str) -> list[str]:
        """Return the IDs that ‹ › step through for a kind, ordered by name."""
        if kind == "scene":
            return list(labels.scene_ids(broken=False))
        L, lib = self.wall_library()
        if kind == "reel":
            return [k for k, r in sorted(lib.get("reels", {}).items(), key=lambda kv: kv[1].get("name", "").lower()) if r["items"]]
        table = "clips" if kind == "feed" else "models"
        return [k for k, e in sorted(lib.get(table, {}).items(), key=lambda kv: (kv[1].get("collection") == "built-in",
                                                                                  str(kv[1].get("name", "")).lower()))
                if e.get("state") == "ready"]

    def pick_wall_kind(self, kind: str) -> None:
        self.wall_want = None
        if kind in ("feed", "mesh", "reel") and not self.wall_variants(kind):
            self.opened(run("wall", "manage", {"feed": "feeds", "mesh": "meshes", "reel": "reels"}[kind]))
            return
        run("wall", "off" if kind == "off" else kind)
        self.soon_ctl()

    def step_wall(self, d: int) -> None:
        # wall_item, not state.json: a second quick click has to start from the first one's step.
        cur = self.wall_item(state())
        kind = cur["kind"]
        ids = self.wall_variants(kind)
        if not ids:
            return
        field = self.WALL_ID[kind]
        key = cur.get(field)
        nxt = ids[(ids.index(key) + d) % len(ids)] if key in ids else ids[0]
        self.wall_want, self.wall_until = {"kind": kind, field: nxt}, time.monotonic() + 4.0
        self.set_wall((nxt,) if kind == "scene" else (kind, nxt))
        self.refresh_ctl()
        self.soon_ctl()

    WALL_ID = {"scene": "scene", "feed": "clip", "mesh": "model", "reel": "name"}

    def wall_item(self, st: dict) -> dict:
        """Return the last step of ‹ › until state.json has it (4 s at most), or state.json's."""
        now, want = labels.state_item(st), self.wall_want
        if want:
            field = self.WALL_ID[want["kind"]]
            if time.monotonic() < self.wall_until and (now["kind"], now.get(field)) != (want["kind"], want[field]):
                return want
            self.wall_want = None
        return now

    def perf_switch(self, grid: Gtk.Grid, col: int, row: int) -> None:
        """Add PERFORMANCE MODE: its name, what it does, and a switch."""
        # The text, the switch and the arrows beside them share one centre line.
        words = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, valign=Gtk.Align.CENTER, hexpand=True)
        words.append(self.lbl("PERFORMANCE MODE", "hud-ctl-label"))
        line = Gtk.Box(spacing=12)
        self.perf = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.perf.add_css_class("warn")
        self.perf.update_property([Gtk.AccessibleProperty.LABEL], ["Performance mode"])
        self.perf.set_cursor_from_name("pointer")
        self.perf_touched = 0.0
        self.perf_hid = self.perf.connect("notify::active", self.on_perf)
        self.perf_note = self.lbl("No blur, shadows or motion", "hud-ctl-note")
        words.append(self.perf_note)
        line.append(words)
        line.append(self.perf)
        grid.attach(line, col, row, 1, 1)

    def on_perf(self, sw: Gtk.Switch, _p) -> None:
        on = sw.get_active()
        self.perf_touched = time.monotonic()          # until state.json has it. See refresh_ctl
        self.show_perf(on)
        run("perf", "on" if on else "off")
        self.soon_ctl()

    def show_perf(self, on: bool) -> None:
        self.perf_note.set_css_classes(["hud-ctl-note", "warn"] if on else ["hud-ctl-note"])

    def soon_ctl(self) -> None:
        """Update CONTROL soon after a click here. tick() does it only each second."""
        for ms in (250, 600, 1100):
            GLib.timeout_add(ms, self.refresh_ctl)

    def on_press(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        hit = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
        if hit is None or not (hit is self.frame or hit.is_ancestor(self.frame)):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.hide()

    def on_revealed(self, *_a) -> None:
        if not self.shown and not self.rev.get_child_revealed():
            # Unmap only once a pointer that moved over the window has rested. Before that, the
            # window under the pointer would get the focus, not the one that had it.
            wait = modal.rest_s(self.win) if self.layer else 0.0
            if wait > 0:
                GLib.timeout_add(int(wait * 1000) + 1, self.on_revealed)
                return
            self.win.set_visible(False)

    FRESH_S = 0.15            # the first system reading after an open measures this long
    HOLD_MS = 100             # the longest that the card waits for its readings

    def warm(self) -> bool:
        """Draw the card once at the start, invisible to the user, so that the first open is fast.

        GTK's first frame takes over 100 ms, for the renderer, fonts, shaders and buffers. The card
        is at an opacity of 2 %, because GTK draws nothing at 0, without input or keyboard. Two
        frames later, warmed() hides it.
        """
        if not self.layer or self.shown or self.win.get_visible() or "--snapshot" in sys.argv:
            return False
        modal.keyboard(self.win, LayerShell.KeyboardMode.NONE)
        self.rev.set_transition_duration(0)
        self.rev.set_reveal_child(True)
        self.frame.set_opacity(0.02)
        LayerShell.set_namespace(self.win, resident.WARMING)
        self.win.present()
        self.set_input(False)
        clock, frames = self.win.get_frame_clock(), [0]

        def painted(_clock) -> None:
            frames[0] += 1
            if frames[0] >= 2:
                self.warmed()
        self.warming = (clock, clock.connect("after-paint", painted) if clock is not None else 0)
        GLib.timeout_add(600, lambda: (self.warmed(), False)[1])     # also without any frame
        return False

    def warmed(self) -> None:
        if not self.warming:
            return
        clock, hid = self.warming
        self.warming = None
        if hid:
            clock.disconnect(hid)
        self.win.set_visible(False)
        LayerShell.set_namespace(self.win, NAMESPACE)
        self.rev.set_reveal_child(False)
        self.frame.set_opacity(1.0)

    def show(self) -> None:
        """Open the console with present figures from the first frame.

        What /proc and sysfs have is read here. The poller reads the sound, the track and the
        battery first, in about 40 ms, and the card waits for them, HOLD_MS at most, while the
        screen dims. The rest shows "…" until it arrives.
        """
        if self.shown or modal.refused():            # a password prompt is open
            return
        self.shown = True
        time.tzset()                                 # the time zone can change after login
        self.warmed()                                # in case warm() isn't done
        if self.css_dirty:                           # restyled while hidden
            self.load_css()
        # Measure from now. The first reading comes after FRESH_S.
        self.sysread.prime()
        self.since = time.monotonic()
        self.poll.vals["sys"] = {**self.poll.get("sys", {}), **SysReader.instant()}
        self.spark.ready = False
        self.waiting = set(self.awaited)
        self.poll.resume(later={"sys": self.FRESH_S})
        self.scroll.get_vadjustment().set_value(0)   # not where it was scrolled to the last time
        self.tick()
        self.tick_media()
        self.tick_audio()
        self.refresh_ctl()
        self.timers = [GLib.timeout_add(self.to_next_second(), self.tick_aligned),
                       GLib.timeout_add(1000, keep(self.tick_media)), GLib.timeout_add(1000, keep(self.tick_audio))]
        if "--snapshot" not in sys.argv:
            self.spectrum.start()
        up = self.win.get_visible()                  # still fading out: the card is partly visible
        # hide() released the keyboard and the input. In the middle of its fade, the surface is the
        # same one, still mapped, so take both again.
        if self.layer:
            modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE)
        self.win.present()
        self.set_input(True)
        # Focus nothing until Tab. GTK would choose the first panel, and Enter would open it.
        self.win.set_focus(None)
        GLib.idle_add(lambda: (self.shown and self.win.set_focus(None), False)[1])
        self.win.add_css_class("shown")
        if up or "--snapshot" in sys.argv:
            self.reveal()
        else:
            self.hold_id = GLib.timeout_add(self.HOLD_MS, self.waited)

    def landed(self, key: str) -> bool:
        """Draw a reading that the card waits for. Reveal the card after the last one."""
        if self.shown and key in self.waiting and self.got(key):   # not one from before the open
            self.waiting.discard(key)
            {"audio": self.tick_audio, "media": self.tick_media}.get(key, self.tick)()
            if not self.waiting:
                self.reveal()
        return False

    def waited(self) -> bool:
        self.hold_id = 0
        self.reveal()                                # what is missing shows "…"
        return False

    def reveal(self) -> None:
        if self.hold_id:
            GLib.source_remove(self.hold_id)
            self.hold_id = 0
        if self.shown and not self.rev.get_reveal_child():
            self.rev.set_transition_duration(labels.PANEL_MS)
            self.rev.set_reveal_child(True)

    def fit(self, w: int, h: int) -> None:
        """Fit the card to the screen, whose logical size is the surface's.

        It is WIDTH wide at most, and its body scrolls on a low screen.
        """
        if (w, h) == self.fitted or w <= 0 or h <= 0:
            return
        self.fitted = (w, h)
        width = min(WIDTH, w - 2 * MARGIN)
        self.frame.set_size_request(max(480, width), -1)
        chrome = sum(x.measure(Gtk.Orientation.VERTICAL, width)[1] for x in (self.title_box, self.foot))
        self.scroll.set_max_content_height(max(240, h - 2 * MARGIN - chrome - 2))

    def set_input(self, on: bool) -> None:
        """Let the whole surface take the pointer, or none of it."""
        surf = self.win.get_surface()
        if surf is not None:
            rect = cairo.RectangleInt(0, 0, 1 << 15, 1 << 15) if on else cairo.RectangleInt(0, 0, 0, 0)
            surf.set_input_region(cairo.Region(rect))

    def hide(self) -> None:
        """Fade the console out in EXIT_MS. Release the keyboard and the pointer at once.

        The surface stays mapped during the fade. It would swallow keys typed after Esc, and a click
        for a window behind it could press a button.
        """
        if not self.shown:
            return
        self.shown = False
        if self.hold_id:
            GLib.source_remove(self.hold_id)
            self.hold_id = 0
        self.set_input(False)
        if self.layer:
            # In two steps, ON_DEMAND and then NONE. Straight to NONE, Hyprland can find this layer
            # under the pointer and focus the window that had it last. If that is the hidden
            # drop-down terminal, it opens. docs/decisions/0004-modal-submap.md
            modal.let_go(self.win)
        self.win.remove_css_class("shown")           # the dim fades with the card (hud.css: --exit)
        self.rev.set_transition_duration(labels.EXIT_MS)
        self.rev.set_reveal_child(False)             # on_revealed unmaps the window afterwards
        if not self.rev.get_child_revealed():
            self.win.set_visible(False)
        for t in self.timers:
            GLib.source_remove(t)
        self.timers = []
        self.poll.pause()
        self.spectrum.suspend()

    def toggle(self) -> None:
        self.hide() if self.shown else self.show()

    def snapshot(self, path: str) -> bool:
        frame = self.frame
        w, h = frame.get_width(), frame.get_height()
        snap = Gtk.Snapshot()
        Gtk.WidgetPaintable.new(frame).snapshot(snap, w, h)
        tex = self.win.get_renderer().render_texture(snap.to_node(), None)
        tex.save_to_png(path)
        print("snapshot", path, w, h)
        self.quit()
        return False

    def restyle(self) -> None:
        """Read the changed stylesheets, or note it while hidden (SIGUSR2).

        IRIDIUM's drift sends the signal three times a second, all session long. Steady turns the
        transitions off, so all colours change in the same frame.
        """
        if not self.shown:
            self.css_dirty = True
            return
        with self.steady:
            self.load_css()

    def load_css(self) -> None:
        """Load hud.css, and snap.css for the footer's key chips, if one of them has changed."""
        stamp = []
        for name in ("hud.css", "snap.css"):
            try:
                st = (CURRENT / name).stat()
                stamp.append((st.st_mtime_ns, st.st_ino, st.st_size))
            except OSError:
                stamp.append(None)
        if stamp == self.css_stamp and self.css_added:
            self.css_dirty = False
            return
        self.css_stamp = None                        # after an error, the next call loads them again
        for css, name in ((self.css, "hud.css"), (self.hint_css, "snap.css")):
            try:
                css.load_from_path(str(CURRENT / name))
            except GLib.Error:
                pass
        if not self.css_added:
            for css, prio in ((self.hint_css, Gtk.STYLE_PROVIDER_PRIORITY_USER - 1),
                              (self.css, Gtk.STYLE_PROVIDER_PRIORITY_USER)):
                Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css, prio)
            self.css_added = True
        if hasattr(self, "mode_btns"):               # for the lit mode button
            self.refresh_ctl()
        # These take their colours from palette.json, not from CSS. Draw them now and not only at
        # their next reading.
        for w in (getattr(self, "spark", None), getattr(self, "spectrum", None)):
            if w is not None:
                w.queue_draw()
        self.css_stamp, self.css_dirty = stamp, False

    # live data ------------------------------------------------------------------
    def tick(self) -> bool:
        d = self.poll.get("sys")
        if not d:
            return True
        # The CPU figure and the rates are differences between two readings. The first ones after an
        # open show "…" until a reading since then arrives, after FRESH_S.
        fresh = d.get("at", 0.0) >= self.since
        per = d["per"]
        tot = sum(per) / len(per)
        if fresh and d["at"] != self.last_at:
            # The first reading after an open. The time before it is unknown, so clear the graph.
            if d["at"] - self.last_at > 5:
                self.spark.hist.clear()
            self.spark.hist.append(tot)
            self.last_at = d["at"]
            self.spark.cores = per
            self.spark.ready = True
            self.spark.queue_draw()
        self.cpu_big.set_text(f"{tot:.0f}%" if fresh else "…")
        self.cpu_freq.set_text(f"{d['freq'] / 1000:.2f} GHz · {len(per)} threads" if d["freq"] else f"{len(per)} threads")
        t = d["temp"]
        if t is not None:
            t = round(t)
            self.cpu_temp.set_text(f"temperature {t}°C")
            self.cpu_temp.set_css_classes(f"v {labels.level('temp', t)}".split())
        else:
            self.cpu_temp.set_text("temperature —")
            self.cpu_temp.set_css_classes(["v"])
        l1, l5 = d["load"]
        self.load.set_text(f"load {l1:.2f} · {l5:.2f}")

        vp, vu, vt = d["vm"]
        self.mem_big.set_text(f"{vp:.0f}%")
        self.mem_bar.set_value(vp / 100)
        self.mem_used.set_text(labels.gib(vu, vt))
        self.mem_avail.set_text(labels.gib(d["avail"]))
        self.mem_cache.set_text(labels.gib(d["cache"]))
        su, st_ = d["swap"]
        self.swap.set_text(labels.gib(su, st_) if st_ else "none")      # as SYSTEM has it

        if DGPU_INFO:
            self.tick_dgpu(d["dgpu"])
        f_ = d["igpu"]
        self.igpu.set_text("idle" if f_.startswith("0 ") else f_)
        if HAS_OLLAMA:
            self.tick_ollama()

        if self.profile.get_parent().get_visible():
            profile = self.poll.get("profile") or "—"
            self.profile.set_text(("power saver" if profile == "power-saver" else profile) if self.got("profile") else "…")
        if self.has_bat:
            pw = self.poll.get("power") if self.got("power") else None
            if pw:
                pct, doing, watts = pw
                self.bat_mark.show_state(next((k for k, word in labels.BATTERY.items() if word == doing), ""))
                self.bat_big.set_text(f"{pct:.0f}%")
                low = labels.level("battery", pct) if doing == labels.BATTERY["Discharging"] else ""
                self.bat_big.set_css_classes(f"big {low}".split())
                wt = f" · {watts:.1f} W" if watts and watts > 0.05 else ""
                self.bat_detail.set_text(BATTERY_ROW.get(doing, doing) + wt)
            else:                                    # not read yet, or not readable
                word = "—" if self.got("power") else "…"
                self.bat_big.set_text(word)
                self.bat_big.set_css_classes(["big"])
                self.bat_mark.show_state("")
                self.bat_detail.set_text(word)
        rx, tx = d["net"]
        self.net.set_text(labels.rates(rx, tx) if fresh else "…")
        if self.held.get(self.ip, 0) < time.monotonic():
            self.show_ip(self.poll.get("ip", "…") if self.got("ip") else "…")
        up = d["up"]
        self.title_r.set_text(f"{socket.gethostname()}{labels.SEP}up {labels.span(up)}{labels.SEP}"
                              f"{time.strftime('%H:%M:%S')}")
        self.refresh_ctl()                           # state.json can change elsewhere. Costs a stat
        return True

    def got(self, key: str) -> bool:
        """Return whether a reading is from after the console opened. Older ones aren't shown."""
        return self.poll.fresh(key, self.since)

    def tick_dgpu(self, st: str) -> None:
        """Show the discrete GPU: asleep, awake with the programs that use it, or unreadable."""
        read_, names, detail = self.poll.get("gpu", (st, [], "")) if self.got("gpu") else (st, None, "…")
        awake = st in ("active", "resuming", "suspending", "unsupported")      # unsupported: it can't sleep
        known = st not in ("suspended", "none", "unknown", "")
        if awake and read_ == "suspended":           # the reading is from before it woke
            names, detail = None, "…"
        if self.gpu_panel in self.hints:             # on_gpu refuses while it sleeps
            self.hints[self.gpu_panel].set_visible(st != "suspended")
        # Known, but neither awake nor asleep, is "error": the GPU failed to wake or to sleep.
        self.dgpu_big.set_text("AWAKE" if awake else "ASLEEP" if st == "suspended" else st.upper() if known else "UNKNOWN")
        self.dgpu_big.set_css_classes(["big"] if awake else ["big", "warn"] if known else ["big", "dim"])
        # Rows only for what can be read. Asleep, the word above is enough.
        self.dgpu_detail.set_text(detail)
        self.dgpu_detail.get_parent().set_visible(awake and bool(detail))
        self.clients.set_text("…" if names is None else ", ".join(names[:4]) or "none of your apps")   # another user's shows only with CUDA
        self.clients.get_parent().set_visible(NVIDIA and known)      # from /dev/nvidia*
        if self.held.get(self.gpu_rows, 0) < time.monotonic():
            self.gpu_rows.say()

    def tick_ollama(self) -> None:
        # A state is a word in capitals and dimmed, such as IDLE. A model keeps its name.
        if not self.got("models"):
            self.llm_big.set_text("…")
            self.llm_big.set_css_classes(["big", "dim"])
            self.loaded(0)
            self.llm_rows.say("…")
            return
        models = self.poll.get("models", [])
        installed = self.poll.get("installed") if self.got("installed") else None
        # Ollama answers again after "installed" failed, which is read only every 30 s: ask now.
        if models is not None and installed is None and self.got("installed") and self.llm_asked != self.poll.at["models"]:
            self.llm_asked = self.poll.at["models"]
            self.poll.kick("installed")
        self.loaded(len(models or ()))
        if models:
            self.llm_big.set_text(model_name(models[0].get("name", "?")))
            self.llm_big.set_css_classes(["big"])
            self.llm_detail.set_text(", ".join(model_name(x.get("name", "?")) for x in models))
            self.llm_vram.set_text(labels.gib(sum(x.get("size_vram", 0) for x in models)))
            self.llm_count.set_text(count_word(installed or 0))
            self.llm_count.get_parent().set_visible(installed is not None)
            self.llm_rows.say()
            return
        # Nothing in memory: one line instead of the rows.
        self.llm_big.set_text("NO ANSWER" if models is None else "IDLE")
        self.llm_big.set_css_classes(["big", "dim"])
        self.llm_rows.say("Still trying…" if models is None else "Nothing in memory" if installed is None else
                          f"Nothing in memory, {count_word(installed)} on disk" if installed else "No models on disk")

    def loaded(self, n: int) -> None:
        """Show LOADED beside the heading for one model, or a row with the names of several."""
        self.llm_tag.set_text("LOADED" if n == 1 else "")
        self.llm_detail.get_parent().set_visible(n > 1)

    @staticmethod
    def to_next_second() -> int:
        return 1000 - int(time.time() % 1 * 1000) + 4

    def tick_aligned(self) -> bool:
        """Run tick() just after each second begins. A plain 1000 ms timer drifts and skips one."""
        try:
            self.tick()
        finally:                                     # also after an error, or the clock stops
            if self.shown:
                self.timers[0] = GLib.timeout_add(self.to_next_second(), self.tick_aligned)
        return False

    def soon(self, key: str, fn) -> None:
        """Read one source again after a click, and draw it once."""
        def later() -> bool:
            self.poll.kick(key)
            GLib.timeout_add(150, lambda: (fn(), False)[1])
            return False
        GLib.timeout_add(120, later)

    # actions ------------------------------------------------------------------
    def on_gpu(self) -> None:
        """Show nvidia-smi in a terminal, unless the GPU sleeps: nvidia-smi would wake it."""
        if DGPU_INFO and hw.runtime_status(DGPU_INFO) == "suspended":
            self.gpu_rows.say("nvidia-smi would wake it.")
            self.held[self.gpu_rows] = time.monotonic() + 1.6
            return
        if not shutil.which("nvidia-smi"):
            self.opened(False, self.gpu_panel, "NVIDIA-SMI NOT FOUND")
            return
        self.opened(terminal("watch", "-n", "1", "nvidia-smi", title="nvidia-smi"), self.gpu_panel, "NO TERMINAL FOUND")

    def cycle_profile(self) -> None:
        order = ["power-saver", "balanced", "performance"]
        cur = self.poll.get("profile", "")
        nxt = order[(order.index(cur) + 1) % 3] if cur in order else "balanced"
        launch("powerprofilesctl", "set", nxt)
        self.profile.set_text("power saver" if nxt == "power-saver" else nxt)
        self.poll.vals["profile"] = nxt

    def show_ip(self, text: str) -> None:
        """Show the address. Without one, the row is dimmed and can't be clicked."""
        self.ip.set_text(text)
        row, there = self.ip.get_parent(), text not in ("offline", "…")
        self.ip.set_css_classes(["v"] if there else ["v", "dim"])
        if there != row.has_css_class("clickable"):
            (row.add_css_class if there else row.remove_css_class)("clickable")
            row.set_cursor_from_name("pointer" if there else None)
            row.set_focusable(there)

    def copy_ip(self) -> None:
        if (addr := self.local_ip()) == "offline":
            return
        self.flash(self.ip, "copied" if launch("wl-copy", addr) else "not copied")

    def on_volume(self, scale) -> None:
        if getattr(self, "_vol_sync", False):
            return
        self.vol_touched = time.monotonic()
        self.set_vol(scale.get_value())              # Latest: one wpctl at a time, in order
        self.vol_big.set_text(f"{scale.get_value():.0f}%")

    def tick_audio(self) -> bool:
        if not self.got("audio"):                    # visible only if PipeWire is slow
            self._vol_sync = True
            self.vol.set_value(0)
            self._vol_sync = False
            for w in (self.vol, self.mute_btn, self.mic_btn):
                w.set_sensitive(False)               # it isn't known yet what there is
            self.vol_big.set_text("…")
            self.vol_big.set_css_classes(["big", "dim"])
            self.mute_btn.set_css_classes(["ctl"])
            self.mute_btn.set_label("MUTE")
            self.mic_btn.set_css_classes(["ctl"])
            self.mic_btn.set_label("MIC")
            self.sink.set_text("…")
            return True
        out_, src, inspect = self.poll.get("audio", ("", "", ""))
        got, mic = volume(out_), volume(src)
        pct, muted = got or (0, False)
        self.vol.set_sensitive(got is not None)      # without a device, there is nothing to set
        self.mute_btn.set_sensitive(got is not None)
        self.mic_btn.set_sensitive(mic is not None)
        if got is None or time.monotonic() - self.vol_touched > 1.5:
            self._vol_sync = True
            self.vol.set_value(min(100, pct))
            self._vol_sync = False
            self.vol_big.set_text("—" if got is None else "MUTED" if muted else f"{pct}%")
            # Over 100 %, the warning colour, as on the bar.
            self.vol_big.set_css_classes(["big", "dim"] if muted or got is None else ["big", "warn"] if pct > 100 else ["big"])
        (self.vol.add_css_class if muted else self.vol.remove_css_class)("off")
        self.mute_btn.set_css_classes(["ctl", "off"] if muted else ["ctl"])
        self.mute_btn.set_label("UNMUTE" if muted else "MUTE")      # what a press does. The state is above the slider
        off = bool(mic and mic[1])
        self.mic_btn.set_css_classes(["ctl", "off"] if off else ["ctl"])
        self.mic_btn.set_label("MIC" if mic is None else "UNMUTE MIC" if off else "MUTE MIC")
        self.sink.set_text(sink_name(inspect) or "—")
        return True

    def tick_media(self) -> bool:
        line = self.poll.get("media", "") if self.got("media") else None
        parts = media_fields(line)
        self.m_stack.set_visible_child_name("track" if parts else "none")
        if not parts:
            self.spectrum.set_live(False)
            # "…" if it isn't read yet, which is visible only if playerctl is slow.
            self.m_none.set_text("Nothing playing" if line is not None else "…")
            self.show_art(None)
            self.art_url = ""
            return True
        status, player, title, artist, album, art, pos, length = parts
        self.spectrum.set_live(status == "Playing")
        self.m_title.set_text(title or "Unknown title")
        self.m_sub.set_text(" · ".join(x for x in (artist, album) if x))
        self.m_player.set_text(f"{player_name(player)}{labels.SEP}{status.lower()}")
        self.m_play.set_label("\U000f03e4" if status == "Playing" else PLAY)
        try:
            p, l = float(pos or 0), labels.track_length(float(length or 0) / 1e6) * 1e6
            self.m_bar.set_value(min(1.0, p / l) if l > 0 else 0)
            self.m_time.set_text(f"{mmss(p)} / {mmss(l)}" if l > 0 else mmss(p))
        except ValueError:
            pass
        if art != self.art_url:
            self.art_url = art
            self.load_art(art)
        return True

    def load_art(self, url: str) -> None:
        """Fetch, decode and scale a cover on a thread, and show it if it is still the newest.

        On the UI thread, a full-size cover would cost a frame or two. The last cover is kept, so an
        open with the same track has it in the first frame.
        """
        if not url.startswith(("file://", "http://", "https://")):
            self.show_art(None)
            return
        if self.art[0] == url and self.art[1] is not None:
            self.show_art(self.art[1])
            return

        def work():
            try:
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf
                side = 104 * 2                             # the cover's size, for a scale of up to 2
                if url.startswith("file://"):
                    pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(GLib.filename_from_uri(url)[0], side, side, True)
                else:
                    with urllib.request.urlopen(url, timeout=4) as r:
                        data = GLib.Bytes.new(r.read(4 << 20))
                    pb = GdkPixbuf.Pixbuf.new_from_stream_at_scale(Gio.MemoryInputStream.new_from_bytes(data),
                                                                   side, side, True, None)
                ok, png = pb.save_to_bufferv("png", [], [])
            except Exception:  # noqa: BLE001 - no cover is fine (not the last track's, though)
                ok, png = False, b""
            GLib.idle_add(lambda: (self.art_url == url and self.decoded(url, png if ok else b""), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def decoded(self, url: str, png: bytes) -> None:
        try:
            tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(png)) if png else None
        except GLib.Error:
            tex = None
        self.art = (url, tex)
        self.show_art(tex)

    def show_art(self, tex) -> None:
        if tex is not None:
            self.cover.set_from_paintable(tex)
        else:
            self.cover.clear()
        self.cover_stack.set_visible_child_name("art" if tex is not None else "glyph")

    def refresh_modes(self) -> None:
        """Have a button for each mode: the built-in ones, CUSTOM and the saved ones."""
        names = [*labels.BUILTIN_MODES, "custom", *saved_modes(THEMES)]
        if names == [*self.mode_btns]:
            return
        while (old := self.mode_rows.get_last_child()) is not self.mode_rows.get_first_child():
            self.mode_rows.remove(old)
        self.mode_btns = {}
        for i in range(0, len(names), MODES_A_ROW):
            row = names[i:i + MODES_A_ROW]
            box, btns = self.buttons([(m, mode_markup(m)) for m in row], lambda n: (run("theme", n), self.soon_ctl()))
            for b in btns.values():
                b.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            for _ in range(MODES_A_ROW - len(row)):      # as wide as those above
                box.append(Gtk.Box())
            self.mode_rows.append(box)
            self.mode_btns |= btns

    def refresh_ctl(self) -> bool:
        st = state()
        mode = st["mode"]
        self.refresh_modes()
        for name, b in self.mode_btns.items():
            b.set_css_classes(["on"] if mode == name else [])
            if b.get_child().get_label() != (text := mode_markup(name, mode)):      # its name and colour are from the palette
                b.get_child().set_markup(text)
        for name, b in self.fx_btns.items():
            b.set_css_classes(["on"] if st["fx"] == name else [])
        # From state.json, which the command writes. wall.pid can be left behind by a wallpaper that
        # was killed, and is there a second before a new one shows.
        live = st["wall_on"]
        item = self.wall_item(st)
        kind = item["kind"]
        for name, b in self.wall_btns.items():
            b.set_css_classes(["on"] if (live and kind == name) or (not live and name == "off") else [])
        _L, lib = self.wall_library()
        name = labels.item_name(item, lib)
        if self.wall_name.get_text() != name:
            self.wall_name.set_text(name)
        self.wall_name.set_css_classes(["v"] if live else ["v", "dim"])        # off: the one that Super+W brings back
        perf = st["perf"]
        # A switch keeps its new state for 2 s, or until state.json has it.
        if perf != self.perf.get_active() and time.monotonic() - self.perf_touched > 2.0:
            self.perf.handler_block(self.perf_hid)       # a reading, not a click: don't run the command
            self.perf.set_active(perf)
            self.perf.handler_unblock(self.perf_hid)
            self.show_perf(perf)
        elif perf == self.perf.get_active():
            self.perf_touched = 0.0
            self.show_perf(perf)
        return False

    @staticmethod
    def local_ip() -> str:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except OSError:
            return "offline"

    def quit(self) -> None:  # noqa: D401
        if hasattr(self, "spectrum"):
            self.spectrum.stop()
        resident.drop_pid("hud", SOCK)
        super().quit()


if __name__ == "__main__":
    sys.setswitchinterval(0.001)           # the poller's thread: see widgets/quick/quick.py
    Hud().run([])
