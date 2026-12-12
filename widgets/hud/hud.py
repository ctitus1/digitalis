#!/usr/bin/env python3
"""digitalis-hud: the system console. A GTK4 layer-shell overlay (Super+D).

Live: per-core CPU heat strip + history trace, memory, the display GPU's clock, a discrete
GPU's power state (read from sysfs, so the console never wakes it), Ollama models, battery
draw, network throughput, now playing (MPRIS) with a cava spectrum, audio output. What the
machine doesn't have (a battery, a second GPU, Ollama) is left out or said plainly.
Every panel opens the tool behind it on a click or Enter (Tab reaches it): btop, nvidia-smi,
the model menu, network settings, the mixer; or acts in place (media keys, volume, power profile).
Controls: mode, screen fx, wallpaper scene, perf mode. Esc or Super+D closes it.

Resident: the session starts it hidden (--hidden) and Super+D only shows it (SIGUSR1 toggles),
so it opens in a frame. While hidden nothing is read and nothing is drawn.
"""
from __future__ import annotations

import json
import math
import os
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
    unix_signal_add, unix_fd_add_full = GLibUnix.signal_add, GLibUnix.fd_add_full
except (ValueError, ImportError):
    unix_signal_add, unix_fd_add_full = GLib.unix_signal_add, GLib.unix_fd_add_full

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

import psutil  # noqa: E402

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
REPO = Path(os.environ.get("DIGITALIS_REPO", Path(__file__).resolve().parents[2]))
DG = str(REPO / "bin" / "dg")             # bin/digitalis, from its bytecode cache
RUN = _env.runtime_dir()
from common import dgpu  # noqa: E402  (the discrete GPU's state and load, read without keeping it awake)
from common import hw  # noqa: E402  (what this machine has: GPUs, batteries, the CPU's sensor; sysfs only)
from common import labels  # noqa: E402  (names, formatters and motion values shared with the quick panels)
from common import modal  # noqa: E402  (a layer holding the keyboard puts Hyprland's binds aside)

DISPLAY_GPU = hw.display_gpu()            # the one that draws the desktop (an iGPU, or a desktop's only card)
DGPU_INFO = hw.discrete_gpu()             # a second one beside it (a hybrid laptop's), None without
DGPU = hw.pci_node(DGPU_INFO)             # its PCI node in sysfs
NVIDIA = bool(DGPU_INFO and DGPU_INFO["vendor"] == "nvidia")
MODES = (*labels.BUILTIN_MODES, "custom")
WIDTH = 1060                              # at most: narrower on a screen with less room (fit)
MARGIN = 40                               # around the card, for its shadow
# the footer's hints, as on the cheat sheet and the capture toolbar: a key in a chip, then its word
HINTS = (("CLICK · ENTER", "OPEN"), ("ESC", "CLOSE"), ("SUPER+D", "TOGGLE"), ("SUPER+SHIFT+T", "MENU"))
# the terminal bin/digitalis opens tools in ($term in hyprland.conf), kitty without it
TERMINAL = os.environ.get("DIGITALIS_TERMINAL", "ghostty")
# orange's own colours: what the console draws in when no palette has been rendered yet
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
    """A JSON file, parsed again only when it changes: a call costs one stat, so draw functions can
    ask for the palette every frame without reading files."""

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
    return STATE_FILE.get() or {"mode": "orange", "fx": "off", "perf": False, "wall": "lidar"}


def palette() -> dict:
    pal = PALETTE.get()
    modes = pal.get("modes") or {}
    m = modes.get(state().get("mode") or pal.get("mode") or "orange") or modes.get("orange")
    return m if m and "cmap" in m else FALLBACK


def mode_markup(mode: str) -> str:
    """A mode as the bar's tab names it: its glyph and label (◢ SODIUM) in its own accent."""
    return labels.mode_markup((PALETTE.get().get("modes") or {}).get(mode), mode)


def battery() -> tuple[float, str] | None:
    """Charge and what it is doing over every battery the machine has (common/hw.py: whatever the
    firmware calls them, weighted by capacity), from sysfs. psutil can't tell "Not charging",
    plugged in at the charge limit, from discharging: it looks for an adapter named AC. None on a
    machine without a battery."""
    b = hw.battery()
    return (float(b[0]), labels.battery_word(b[1])) if b else None


def bat_watts() -> float | None:
    """The batteries' draw, added up. Some report current and voltage, not power_now."""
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
    """The clock of the GPU that draws the desktop, by its driver (common/hw.py found the card: its
    number follows probe order, card0 on most machines and card1 here). None for one whose clock
    sysfs doesn't give (NVIDIA's)."""
    g = DISPLAY_GPU
    if not g:
        return None
    card = Path("/sys/class/drm") / g["card"]
    for p in (card / "device" / "tile0" / "gt0" / "freq0" / "act_freq",      # xe
              card / "gt" / "gt0" / "rps_act_freq_mhz", card / "gt_act_freq_mhz",   # i915
              card / "device" / "pp_dpm_sclk"):                              # amdgpu: the level marked *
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


def ollama_url() -> str:
    """Where Ollama listens: $OLLAMA_HOST read the way Ollama reads it, else its default; one bound
    to every address is asked on this machine's own. (As widgets/quick's ollama_url.)"""
    raw, scheme, port = os.environ.get("OLLAMA_HOST", "").strip(), "http", "11434"
    if "://" in raw:
        scheme, raw = raw.split("://", 1)
        port = {"http": "80", "https": "443"}.get(scheme, port)
    host = raw.split("/", 1)[0]
    if host.startswith("[") and "]" in host:
        host, _, rest = host.partition("]")
        host, port = host + "]", rest.lstrip(":") or port
    elif host.count(":") == 1:
        host, _, p = host.partition(":")
        port = p if p.isdigit() else port
    if host in ("", "0.0.0.0", "[::]", "[]"):
        host = "127.0.0.1"
    return f"{scheme}://{host}:{port}"


# Ollama here, or one elsewhere named by OLLAMA_HOST: without either the console has no OLLAMA panel
HAS_OLLAMA = bool(shutil.which("ollama")) or bool(os.environ.get("OLLAMA_HOST"))
# a local request never goes through the session's http_proxy
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def ollama() -> list[dict] | None:
    """The models in memory; None when Ollama isn't answering (off, not idle)."""
    try:
        with _DIRECT.open(f"{ollama_url()}/api/ps", timeout=0.4) as r:
            return json.load(r).get("models", [])
    except Exception:  # noqa: BLE001
        return None


def ollama_installed() -> int | None:
    """How many models are installed (None: Ollama isn't answering)."""
    try:
        with _DIRECT.open(f"{ollama_url()}/api/tags", timeout=0.4) as r:
            return len(json.load(r).get("models", []))
    except Exception:  # noqa: BLE001
        return None


def launch(*cmd: str) -> bool:
    """Start a program and leave it be: in the session's environment without the variables this
    widget was started with for its own drawing (common/env.py), so a terminal opened from here
    doesn't hand the Intel-only Vulkan list to all it runs; and waited for by a thread, so it doesn't
    stay a zombie under the console once it exits. False if it couldn't start."""
    try:
        p = subprocess.Popen(list(cmd), start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=_env.child_env())
    except OSError:
        return False
    threading.Thread(target=p.wait, daemon=True).start()
    return True


def run(*args: str) -> bool:
    """A digitalis command."""
    return launch(DG, *args)


def terminal(*cmd: str, title: str = "") -> bool:
    """A command in a terminal window, the one bin/digitalis uses (its terminal()): $DIGITALIS_TERMINAL
    or Ghostty, kitty without it. Both take these flags. False if there is neither."""
    term = TERMINAL if shutil.which(TERMINAL) else "kitty" if shutil.which("kitty") else None
    return bool(term) and launch(term, *([f"--title={title}"] if title else []), "-e", *cmd)


def out(*cmd: str, timeout: float = 1.5) -> str:
    try:
        return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout,
                              env=_env.child_env()).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def log_errors() -> None:
    """Started by the session with nowhere for errors to go (stderr on /dev/null): they go to
    RUN/hud.log, as the menus' go to menu.log. A terminal, or a log the starter gave, is kept."""
    try:
        if not os.path.samestat(os.fstat(2), os.stat("/dev/null")):
            return
        RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(RUN / "hud.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
        os.dup2(fd, 2)
        os.close(fd)
    except OSError:
        pass


class Latest:
    """Apply only the newest value (as in widgets/quick). A slider drag fires dozens of changes;
    one worker applies the latest and drops the ones in between, so they can't finish out of order."""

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
    """Every slow source (subprocesses, the /proc fd scan, nvidia-smi, HTTP) runs on this thread at
    its own rate; the UI thread only reads the newest values, so it never stalls on one of them."""

    def __init__(self):
        self.vals: dict = {}
        self.jobs: list = []
        self.told: dict = {}                           # key -> called (on this thread) after each new value
        self.awake = threading.Event()
        self.awake.set()
        threading.Thread(target=self._loop, daemon=True).start()

    def add(self, key: str, fn, every: float, first: float = 0.0) -> None:
        self.jobs.append([key, fn, every, time.monotonic() + first])

    def pause(self) -> None:
        self.awake.clear()

    def resume(self, later: dict | None = None) -> None:
        """Everything due at once; a job in `later` that many seconds on (one that measures a
        difference needs a moment to measure over)."""
        now, later = time.monotonic(), later or {}
        for j in self.jobs:
            j[3] = now + later[j[0]] if j[0] in later else 0.0
        self.awake.set()

    def get(self, key: str, default=None):
        return self.vals.get(key, default)

    def kick(self, key: str) -> None:
        for j in self.jobs:
            if j[0] == key:
                j[3] = 0.0

    def _loop(self) -> None:
        while True:
            self.awake.wait()                          # hidden: read nothing
            for j in list(self.jobs):
                if time.monotonic() >= j[3]:
                    try:
                        self.vals[j[0]] = j[1]()
                        if j[0] in self.told:
                            self.told[j[0]]()
                    except Exception:  # noqa: BLE001
                        pass
                    j[3] = time.monotonic() + j[2]
            time.sleep(0.05)


GPU_READER = dgpu.Reader(DGPU)


def gpu_state() -> tuple[str, list[str], str]:
    """dGPU power state, who holds it open, and (only while it is awake and held) nvidia-smi's
    reading. Never wakes it, and never asks often enough to keep it awake (widgets/common/dgpu.py)."""
    if DGPU is None:
        return "none", [], ""
    st, names, r = GPU_READER()
    if st == "suspended":
        return st, [], "D3cold · 0 W"
    if st == "unknown":
        return st, [], ""
    detail = st
    if r and None not in (r["temp"], r["power"], r["util"]):
        detail = f"{r['temp']:.0f}°C · {r['power']:.0f} W · {r['util']:.0f}%"
    return st, names, detail


def busy_pct(a, b) -> float:
    """How busy a CPU was between two psutil.cpu_times() readings, in %, the way psutil.cpu_percent
    counts (guest time is inside user time already; idle and iowait are idle). Kept here and not
    psutil's: cpu_percent keeps its last reading per thread, so a read from another thread than
    the one that primed it starts from nothing and says 0 %."""
    d = {f: max(0.0, getattr(b, f) - getattr(a, f)) for f in b._fields}
    total = sum(d.values()) - d.get("guest", 0.0) - d.get("guest_nice", 0.0)
    idle = d.get("idle", 0.0) + d.get("iowait", 0.0)
    return round(100 * (total - idle) / total, 1) if total > 0 else 0.0


class SysReader:
    """CPU, memory, temperatures, battery, network: everything the console shows each second.
    Runs on the poller thread (the battery's first read wakes the embedded controller: ~100 ms)."""

    def __init__(self):
        self.prime()

    def prime(self) -> None:
        """Measure from now. The CPU figures and the network rates are differences from the reading
        before, and while the console is hidden nothing is read: the first figure after opening was
        the average over all the hours it was closed. (The poller is paused when this runs.)"""
        self.cpus = psutil.cpu_times(percpu=True)
        self.net, self.t = psutil.net_io_counters(), time.monotonic()

    def __call__(self) -> dict:
        cpus = psutil.cpu_times(percpu=True)
        per = [busy_pct(a, b) for a, b in zip(self.cpus, cpus, strict=False)]
        self.cpus = cpus
        f = psutil.cpu_freq()
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        n, now = psutil.net_io_counters(), time.monotonic()
        dt = max(0.1, now - self.t)
        rx, tx = (n.bytes_recv - self.net.bytes_recv) / dt, (n.bytes_sent - self.net.bytes_sent) / dt
        self.net, self.t = n, now
        return {"at": now, "per": per, "freq": f.current if f else None, "temp": hw.cpu_temp(),
                "load": os.getloadavg()[:2], "vm": (vm.percent, vm.used, vm.total),
                # the same /proc/meminfo read: what could be had at once, and the page cache in it
                "avail": vm.available, "cache": getattr(vm, "cached", 0) + getattr(vm, "buffers", 0),
                "swap": (sw.used, sw.total),
                "dgpu": (hw.runtime_status(DGPU_INFO) or "unknown") if DGPU_INFO else "none", "igpu": igpu_freq(),
                "bat": battery(),
                "watts": bat_watts(),
                "net": (rx, tx), "up": time.time() - psutil.boot_time()}


def audio_state() -> tuple[str, str, str]:
    return (out("wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"), out("wpctl", "get-volume", "@DEFAULT_AUDIO_SOURCE@"),
            out("wpctl", "inspect", "@DEFAULT_AUDIO_SINK@"))


def mmss(us: float) -> str:
    s = max(0, int(us / 1e6))
    return f"{s // 60}:{s % 60:02d}"


class Tight(Gtk.BoxLayout):
    """A box layout that asks for its minimum width and no more. Centred in the full-screen surface
    the console would otherwise be given its natural width, which is that of every ellipsized label
    written out in full: it grew and shrank with the model's name and the track's title."""

    def do_measure(self, widget: Gtk.Widget, orientation: Gtk.Orientation, for_size: int):
        minimum, natural, min_base, nat_base = Gtk.BoxLayout.do_measure(self, widget, orientation, for_size)
        if orientation == Gtk.Orientation.HORIZONTAL:
            natural = minimum
        return minimum, natural, min_base, nat_base


class Spectrum(Gtk.DrawingArea):
    """Live audio spectrum from cava (raw ascii, mono): bass on the left, treble on the right, like
    the wallpaper's and the keyboard's. Coloured on the palette's colormap.

    cava's frames arrive on their own clock; the bars are eased toward them on the display's frame
    clock (quick up, slower down), so they move smoothly at the screen's rate. A fresh cava needs ~0.9 s
    to connect and then over-reads for about a second while its auto-gain settles, so its first frames
    fade in. Hidden, the bars stop drawing and cava is no longer read (it then waits on its full
    pipe, at no cost); it is kept 5 minutes more, so opening the console again shows a settled
    spectrum at once. A cava that exits while the console is open (it gives up after a while of
    silence) is started again when something plays, or after a pause; one that exits while hidden is
    reaped at once (only its hang-up is watched then)."""

    BARS = 48
    KEEP = 300
    INSTALLED = shutil.which("cava") is not None

    def __init__(self):
        super().__init__()
        self.vals = [0.0] * self.BARS                  # drawn (eased)
        self.target = [0.0] * self.BARS                # cava's newest frame
        self.cmap, self.cmap_src = [], None
        self.proc = None
        self.born = 0.0                                # when cava's first frame arrived
        self.frame_cb = None
        self.last = None
        self.reaper = None
        self.watch = None                              # cava's stdout source
        self.buf = ""                                  # the start of a frame whose end hasn't arrived
        self.line, self.moved = "", 0.0                # cava's newest frame, and when it last changed
        self.live = True                               # something is playing (see set_live)
        self.spawned_at = 0.0                          # when the running cava was started
        self.backoff = 0.0                             # and how long to wait before the next, after an exit
        self.next_try = 0.0
        self.set_content_height(34)
        self.set_visible(self.INSTALLED)               # no cava: no strip that would never move
        self.set_hexpand(True)
        self.set_draw_func(self.draw)

    def start(self) -> None:
        if self.reaper:
            GLib.source_remove(self.reaper)
            self.reaper = None
        if self.proc is None or self.proc.poll() is not None:
            self.stop()                                # reaps one that died
            self._spawn()
        else:                                          # kept while hidden, unread: listen again
            self._listen(drain=True)
        if self.frame_cb is None:
            self.last = None
            self.frame_cb = self.add_tick_callback(self.on_frame)

    def _spawn(self) -> None:
        if not self.INSTALLED:
            return
        RUN.mkdir(mode=0o700, parents=True, exist_ok=True)
        cfg = RUN / "hud-cava.conf"
        cfg.write_text(f"[general]\nframerate=60\nbars={self.BARS}\nsleep_timer=2\n[input]\nmethod=pulse\n"
                       "[output]\nmethod=raw\nraw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n"
                       "channels=mono\nmono_option=average\n[smoothing]\nnoise_reduction=10\n")
        try:
            # dies with us (a cava stuck on its audio thread ignores SIGTERM, and would outlive us)
            # It listens passively (node.passive, a stream property set through libpulse's environment):
            # its capture alone doesn't keep the speakers' sink running, so the sound card can sleep
            # with nothing playing, also for the KEEP seconds cava waits here unread (see on_data)
            self.proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)],
                                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         env=_env.child_env({"PULSE_PROP": "node.passive=true"}))
        except OSError:
            self.proc = None
            return
        self.spawned_at = time.monotonic()
        self.born = 0.0
        self.target = [0.0] * self.BARS
        os.set_blocking(self.proc.stdout.fileno(), False)
        self._listen()

    def _listen(self, drain: bool = False) -> None:
        if self.watch:                                 # the hang-up watch kept while hidden
            GLib.source_remove(self.watch)
            self.watch = None
        fd = self.proc.stdout.fileno()
        if drain:                                      # what it wrote before its pipe filled: old sound
            try:
                while os.read(fd, 65536):
                    pass
            except OSError:
                pass
        self.buf = ""
        self.watch = unix_fd_add_full(GLib.PRIORITY_HIGH, fd, GLib.IOCondition.IN | GLib.IOCondition.HUP,
                                      self.on_data)

    def on_data(self, fd, cond) -> bool:
        try:
            chunk = os.read(fd, 65536).decode(errors="ignore")
        except BlockingIOError:
            return True
        except OSError:
            chunk = ""
        if not chunk:                                  # cava has gone: reaped here, and started again
            self.watch = None
            self.gone()
            return False
        # a read can end in the middle of a frame: its start is kept for the next one (dropped, as
        # it was, one frame in ten never reached the bars)
        *lines, self.buf = (self.buf + chunk).split("\n")
        lines = [l for l in lines if l.count(";") >= self.BARS]
        if lines:
            # A passive listener gets nothing more the moment the last player stops, and cava then
            # writes its last frame over and over: one that has stopped changing for a quarter of a
            # second is silence (music never repeats a frame), and the bars fall
            now = time.monotonic()
            if lines[-1] != self.line:
                self.line, self.moved = lines[-1], now
            try:
                self.target = ([min(1.0, int(x) / 100) for x in lines[-1].strip(";").split(";")[:self.BARS]]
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
        moved = False
        for i, (v, g) in enumerate(zip(self.vals, self.target, strict=False)):
            nv = v + (g - v) * (rise if g > v else fall)
            if abs(nv - v) > 0.002:
                moved = True
            self.vals[i] = nv
        if moved or (self.born and time.monotonic() - self.born < 1.0):
            self.queue_draw()
        return True

    def gone(self) -> None:
        """cava exited. While the console is open it is started again: as soon as something plays
        (set_live), else after a pause, longer each time one dies young (2 s up to a minute)."""
        self.stop()
        if self.frame_cb is None:
            return
        now = time.monotonic()
        self.backoff = 2.0 if now - self.spawned_at > 10 else min(60.0, max(2.0, self.backoff * 2))
        self.next_try = now + self.backoff
        GLib.timeout_add(int(self.backoff * 1000), self._retry)

    def _retry(self) -> bool:
        if self.frame_cb is not None and self.proc is None and time.monotonic() >= self.next_try - 0.05:
            self._spawn()
        return False

    def set_live(self, live: bool) -> None:
        """Nothing playing: no 2 px floor under the bars, so the strip empties (the bars fall away as
        cava does) instead of standing as a row of grey dashes that read as a broken divider. Its
        place is kept: the card doesn't change height on play / pause."""
        if live and self.frame_cb is not None and self.proc is None and time.monotonic() >= self.next_try:
            self._spawn()                              # cava gave up in the silence: music again
        if live != self.live:
            self.live = live
            self.queue_draw()

    def suspend(self) -> None:
        """Hidden: stop drawing and listening now, stop cava after KEEP seconds unless shown again.
        Its hang-up alone is still watched (no wake-up for its frames), so a cava that exits
        meanwhile is reaped then, not left a zombie until the reaper comes round."""
        if self.frame_cb is not None:
            self.remove_tick_callback(self.frame_cb)
            self.frame_cb = None
        if self.watch:                                 # 60 reads a second for bars nobody sees
            GLib.source_remove(self.watch)
            self.watch = None
        if self.proc is not None:
            self.watch = unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.proc.stdout.fileno(),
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
        if self.watch:                                 # before its fd closes (a new pipe may reuse the number)
            GLib.source_remove(self.watch)
            self.watch = None
        if self.proc:
            self.proc.kill()                           # raw output, nothing to flush: SIGKILL always lands
            try:
                self.proc.wait(timeout=1)              # reaped: unwaited, it stayed a zombie until the next start
            except subprocess.TimeoutExpired:
                pass
            self.proc.stdout.close()
            self.proc = None

    def draw(self, _area, cr, w: int, h: int) -> None:
        src = palette()["cmap"]                        # cached: a stat, no file read per frame
        if src is not self.cmap_src:
            self.cmap, self.cmap_src = [rgb(c) for c in src], src
        cmap = self.cmap
        age = time.monotonic() - self.born if self.born else 0.0
        gain = min(1.0, age / 0.8)                     # a fresh cava's first frames fade in (it over-reads)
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
    """History trace + per-core heat strip, drawn with cairo."""

    def __init__(self, n_cores: int):
        super().__init__()
        self.hist: deque[float] = deque([0.0] * 90, maxlen=90)
        self.cores = [0.0] * n_cores
        self.pal, self.cols = None, None
        self.set_content_height(84)
        self.set_hexpand(True)
        self.set_draw_func(self.draw)

    def draw(self, _area, cr, w: int, h: int) -> None:
        pal = palette()
        if pal is not self.pal:
            self.pal, self.cols = pal, (rgb(pal["primary"]), rgb(pal["border"]), [rgb(c) for c in pal["cmap"]],
                                        rgb(pal.get("overlay", FALLBACK["overlay"])))
        p, m, cmap, track = self.cols
        strip = 12
        n = len(self.cores)
        cw = w / max(n, 1)
        for i, v in enumerate(self.cores):
            # each core a small meter: a quiet track, filled from the bottom as far as the core is busy,
            # in the palette's heat colours (grey to the accent). Idle cores are empty tracks, not the
            # row of flat grey blocks a full-height fill made of them
            cr.set_source_rgba(*track, 1.0)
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
        step = w / (len(self.hist) - 1)
        cr.move_to(0, top + gh)
        for i, v in enumerate(self.hist):
            cr.line_to(i * step, top + gh * (1 - v / 100))
        cr.line_to(w, top + gh)
        cr.close_path()
        cr.set_source_rgba(*p, 0.12)
        cr.fill_preserve()
        cr.new_path()
        for i, v in enumerate(self.hist):
            (cr.move_to if i == 0 else cr.line_to)(i * step, top + gh * (1 - v / 100))
        cr.set_source_rgba(*p, 0.95)
        cr.set_line_width(1.6)
        cr.stroke()


class Hud(Gtk.Application):
    def __init__(self):
        super().__init__(application_id=None, flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.css = Gtk.CssProvider()
        self.hint_css = Gtk.CssProvider()            # snap.css, for the footer's key chips (.snap-key, .snap-hint)
        self.held: dict = {}          # labels showing a transient message, until when (not `hold`: that is Gio.Application's)
        self.hints: dict = {}         # a panel's "OPENS ›" hint label, by panel
        self.since = 0.0              # when the console was last shown: readings from before are stale
        self.last_at = 0.0            # the system reading tick() last drew
        self.css_dirty = False        # restyled while hidden (see restyle)
        self.css_stamp = None         # the stylesheets as last loaded (mtime, inode of each)
        self.art_url = ""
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
        """A panel or row that opens something: on a click, and from the keyboard (Tab reaches it,
        Enter or Space opens it), as everything in the menus and the quick panels can be. The
        console holds the keyboard; its panels used to answer the pointer alone."""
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

    def panel(self, title: str, cls: str = "", action=None, hint: str = "") -> tuple[Gtk.Box, Gtk.Box]:
        # one that opens something is a button to a screen reader (its role is set as it is made)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4,
                      accessible_role=Gtk.AccessibleRole.BUTTON if action else Gtk.AccessibleRole.GROUP)
        box.add_css_class("panel")
        if cls:
            box.add_css_class(cls)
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
            w.set_valign(Gtk.Align.BASELINE_FILL)          # tag and hint on one line, whatever their fonts' metrics
        box.append(head)
        if action:
            self.clickable(box, action, f"{title}: open {hint.lower()}" if hint else title)
        return box, box

    def kv(self, parent: Gtk.Box, key: str, action=None) -> Gtk.Label:
        # 16 px: a long value (a device, a model) ends right at its key, and "output 800 Series…"
        # at 8 px read as one string in the mono font
        row = Gtk.Box(spacing=16, accessible_role=Gtk.AccessibleRole.BUTTON if action else Gtk.AccessibleRole.GENERIC)
        row.add_css_class("row")
        row.append(self.lbl(key, "k"))
        v = self.lbl("", "v", 1.0)
        v.set_hexpand(True)
        v.set_ellipsize(Pango.EllipsizeMode.END)       # a long model or device name can't widen the console
        row.append(v)
        if action:
            self.clickable(row, action, key)
        parent.append(row)
        return v

    def opened(self, started: bool, panel: Gtk.Box | None = None, why: str = "") -> None:
        """A tool was asked for: the console goes once it is on its way. If it couldn't start, it
        stays and says why on the panel's hint (it used to close and open nothing)."""
        if started:
            self.hide()
        elif panel is not None and panel in self.hints:
            self.say(self.hints[panel], why)

    def say(self, label: Gtk.Label, text: str) -> None:
        """A word in place of a label's own for a moment (a label no tick rewrites)."""
        was = label.get_text()
        if was == text:
            return
        label.set_text(text)
        GLib.timeout_add(1600, lambda: (label.set_text(was), False)[1])

    def flash(self, label: Gtk.Label, text: str) -> None:
        label.set_text(text)
        self.held[label] = time.monotonic() + 1.6

    # build --------------------------------------------------------------------
    def build(self, _app) -> None:
        self.load_css()
        win = Gtk.Window(application=self)
        win.add_css_class("hud")
        win.set_decorated(False)
        if LayerShell and LayerShell.is_supported() and "--window" not in sys.argv:
            LayerShell.init_for_window(win)
            LayerShell.set_namespace(win, "digitalis-hud")
            LayerShell.set_layer(win, LayerShell.Layer.OVERLAY)
            # The console takes the keyboard, so it takes the screen too, as the password prompt
            # does: the surface covers everything (dimmed), the card sits in its centre, and a click
            # on the dim closes it. A card-sized surface let clicks through to windows that could
            # not be typed in.
            for edge in (LayerShell.Edge.TOP, LayerShell.Edge.BOTTOM, LayerShell.Edge.LEFT, LayerShell.Edge.RIGHT):
                LayerShell.set_anchor(win, edge, True)
            LayerShell.set_exclusive_zone(win, -1)          # over the bar too
            modal.keyboard(win, LayerShell.KeyboardMode.EXCLUSIVE)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, kv, _k, _m: (self.hide(), True)[1] if kv == Gdk.KEY_Escape else False)
        win.add_controller(keys)

        frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        frame.set_layout_manager(Tight(orientation=Gtk.Orientation.VERTICAL))
        frame.add_css_class("hud-frame")
        # a fixed width: every value ellipsizes inside it, so the console is the same size whatever is
        # loaded (less on a screen without room for it: fit)
        frame.set_size_request(WIDTH, -1)
        for side in ("top", "bottom", "start", "end"):      # room for the shadow around the card
            getattr(frame, f"set_margin_{side}")(MARGIN)
        title = Gtk.Box(spacing=12)
        title.add_css_class("hud-title")
        title.append(self.lbl("DIGITALIS  ·  SYSTEM", "tab"))
        sp = Gtk.Box()
        sp.set_hexpand(True)
        title.append(sp)
        self.title_r = self.lbl("", "right")
        title.append(self.title_r)
        frame.append(title)
        self.title_box = title

        grid = Gtk.Grid(column_spacing=12, row_spacing=12, column_homogeneous=True)
        grid.add_css_class("hud-body")

        # CPU (wide). btop through `digitalis btop`: the bar's way, in the terminal it uses, and an
        # open btop is brought here rather than a second one started
        has_btop = shutil.which("btop") is not None
        btop = (lambda: self.opened(run("btop"))) if has_btop else None
        info_ = read(Path("/proc/cpuinfo"))
        model = info_.split("model name", 1)[1].split(":", 1)[1].split("\n", 1)[0].strip() if "model name" in info_ else "cpu"
        cpu, c = self.panel("CPU · " + model, action=btop, hint="BTOP" if has_btop else "")
        head = Gtk.Box(spacing=14)
        self.cpu_big = self.lbl("0%", "big")
        head.append(self.cpu_big)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        info.set_valign(Gtk.Align.CENTER)
        self.cpu_freq = self.lbl("", "v")                # readouts: the mono every other value is in
        self.cpu_temp = self.lbl("", "v")
        self.cpu_temp.set_visible(hw.cpu_temp_input() is not None)      # no sensor (a VM): no empty line
        self.load = self.lbl("", "v")
        for w in (self.cpu_freq, self.cpu_temp, self.load):
            info.append(w)
        head.append(info)
        c.append(head)
        self.spark = Spark(psutil.cpu_count())
        c.append(self.spark)
        grid.attach(cpu, 0, 0, 2, 1)

        # memory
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

        # gpus: a hybrid laptop's discrete GPU (asleep or awake) beside the one that draws the
        # desktop; on a machine with one GPU, that one by name. nvidia-smi only for NVIDIA's
        smi = NVIDIA or bool(not DGPU_INFO and DISPLAY_GPU and DISPLAY_GPU["vendor"] == "nvidia")
        gpu, g = self.panel("GRAPHICS", action=self.on_gpu if smi else None, hint="NVIDIA-SMI" if smi else "")
        self.gpu_panel = gpu
        self.dgpu_big = self.lbl("", "big")
        self.dgpu_big.set_ellipsize(Pango.EllipsizeMode.END)       # a GPU's name can be long
        g.append(self.dgpu_big)
        if DGPU_INFO:
            self.dgpu_detail = self.kv(g, "discrete")
            self.igpu = self.kv(g, "integrated")
            self.clients = self.kv(g, "clients")
            self.clients.get_parent().set_visible(NVIDIA)     # who holds /dev/nvidia*: NVIDIA's alone
        else:
            name = hw.gpu_name(DISPLAY_GPU["pci"]) if DISPLAY_GPU else ""
            self.dgpu_big.set_text(name or (DISPLAY_GPU["vendor"].upper() if DISPLAY_GPU else "NONE"))
            self.dgpu_big.set_css_classes(["big"] if DISPLAY_GPU else ["big", "dim"])
            self.igpu = self.kv(g, "clock")
            self.kv(g, "driver").set_text(DISPLAY_GPU["driver"] if DISPLAY_GPU else "—")
        # ollama: only where there is an Ollama; without one the graphics panel takes its place too
        grid.attach(gpu, 0, 1, 1 if HAS_OLLAMA else 2, 1)
        self.llm_big = self.lbl("", "big")
        self.llm_big.set_ellipsize(Pango.EllipsizeMode.END)        # and so can a model's
        if HAS_OLLAMA:
            llm, o = self.panel("OLLAMA", action=lambda: self.opened(run("llm")), hint="MODELS")
            o.append(self.llm_big)
            self.llm_detail = self.kv(o, "loaded")
            self.llm_vram = self.kv(o, "vram")
            self.llm_count = self.kv(o, "installed")
            grid.attach(llm, 1, 1, 1, 1)

        # power + net (without a battery: on mains, said once, and no battery line)
        pw, p = self.panel("POWER  ·  NETWORK")
        self.bat_big = self.lbl("", "big")
        p.append(self.bat_big)
        self.bat_detail = self.kv(p, "battery")
        if not hw.batteries():
            self.bat_big.set_text("AC POWER")
            self.bat_big.set_css_classes(["big", "dim"])
            self.bat_detail.get_parent().set_visible(False)
        has_profiles = shutil.which("powerprofilesctl") is not None
        self.profile = self.kv(p, "profile", action=self.cycle_profile if has_profiles else None)
        editor = shutil.which("nm-connection-editor") is not None
        self.net = self.kv(p, "rate", action=(lambda: self.opened(launch("nm-connection-editor"))) if editor else None)
        self.ip = self.kv(p, "address", action=self.copy_ip)
        grid.attach(pw, 2, 1, 1, 1)

        # now playing (wide)
        med, md = self.panel("NOW PLAYING", "media")
        row = Gtk.Box(spacing=14)
        self.cover = Gtk.Image()          # an Image, not a Picture: it never asks for the artwork's full size
        self.cover.add_css_class("cover")
        self.cover.set_pixel_size(104)
        # with no artwork: a glyph in a bordered tile (as the quick panels show it), not an empty square
        self.cover_stack = Gtk.Stack()
        self.cover_stack.add_named(self.lbl("\U000f075a", "hud-cover-glyph", 0.5), "glyph")
        self.cover_stack.add_named(self.cover, "art")
        self.cover_stack.set_size_request(104, 104)
        self.cover_stack.set_valign(Gtk.Align.START)
        row.append(self.cover_stack)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        info.set_hexpand(True)
        self.m_title = self.lbl("Nothing playing", "media-title")
        self.m_title.set_ellipsize(3)
        self.m_sub = self.lbl("Play something in Spotify or a browser and it shows up here.", "media-sub")
        self.m_sub.set_ellipsize(3)
        info.append(self.m_title)
        info.append(self.m_sub)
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
        for icon, cmd, tip in (("\U000f04ae", "previous", "previous"), ("\U000f040a", "play-pause", "play / pause"),
                               ("\U000f04ad", "next", "next")):
            b = Gtk.Button(label=icon, tooltip_text=tip)
            b.add_css_class("ctl")
            b.add_css_class("icon")
            b.connect("clicked", lambda _b, c=cmd: (launch("playerctl", c), self.soon("media", self.tick_media)))
            btns.append(b)
            self.m_btns.append(b)
        self.m_play = self.m_btns[1]
        self.m_player = self.lbl("", "k")
        self.m_player.set_margin_start(8)
        btns.append(self.m_player)
        info.append(btns)
        row.append(info)
        md.append(row)
        self.spectrum = Spectrum()
        md.append(self.spectrum)
        grid.attach(med, 0, 2, 2, 1)

        # audio output
        aud, a = self.panel("AUDIO", action=None)
        self.vol_big = self.lbl("", "big")
        a.append(self.vol_big)
        self.vol = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 1)
        self.vol.set_draw_value(False)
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
        arow.append(self.mute_btn)
        arow.append(self.mic_btn)
        a.append(arow)
        mixer = shutil.which("pavucontrol") is not None
        self.sink = self.kv(a, "output", action=(lambda: self.opened(launch("pavucontrol"))) if mixer else None)
        grid.attach(aud, 2, 2, 1, 1)

        # controls (wide): a small-caps label over each segmented row, the quick panels' own controls
        ctl, k = self.panel("CONTROL")
        rows = Gtk.Grid(column_spacing=14, row_spacing=6, column_homogeneous=True)
        # MODE takes the whole width: six named modes and CUSTOM
        self.mode_btns = self.seg(rows, 0, 0, "MODE", [(m, mode_markup(m)) for m in MODES],
                                  lambda n: (run("theme", n), self.soon_ctl()), span=2)
        self.wall_btns = self.seg(rows, 0, 1, "WALLPAPER", [*((key, name.upper()) for key, name in labels.WALLS), ("off", "OFF")],
                                  lambda n: (run("wall", n), self.soon_ctl()))
        self.fx_btns = self.seg(rows, 1, 1, "SCREEN FX", [(key, name.upper()) for key, name in labels.FX],
                                lambda n: (run("fx", n), self.soon_ctl()))
        self.perf_switch(rows, 0, 2)
        k.append(rows)
        grid.attach(ctl, 0, 3, 3, 1)

        # the body scrolls where the screen is shorter than the console (1080p at 1.25 or 1.5, 768
        # lines, a portrait screen); elsewhere it is as tall as it is, with no scrollbar (fit)
        self.scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER,
                                         vscrollbar_policy=Gtk.PolicyType.AUTOMATIC,
                                         propagate_natural_height=True, propagate_natural_width=True)
        self.scroll.set_child(grid)
        frame.append(self.scroll)
        foot = Gtk.Box(spacing=5, halign=Gtk.Align.END)
        foot.add_css_class("footer")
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
        # it fades in over the dimming screen and out again (the prompt's motion), not pops
        self.rev = Gtk.Revealer(transition_type=Gtk.RevealerTransitionType.CROSSFADE,
                                transition_duration=labels.PANEL_MS)
        self.rev.set_child(frame)
        self.rev.set_halign(Gtk.Align.CENTER)
        self.rev.set_valign(Gtk.Align.CENTER)
        self.rev.connect("notify::child-revealed", self.on_revealed)
        away = Gtk.GestureClick()
        away.connect("pressed", self.on_press)
        win.add_controller(away)
        win.set_child(self.rev)
        self.win = win
        self.set_vol = Latest(lambda v: out("wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{v / 100:.2f}"))

        RUN.mkdir(parents=True, exist_ok=True)
        (RUN / "hud.pid").write_text(str(os.getpid()))
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.quit(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, lambda: (self.toggle(), True)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (self.restyle(), True)[1])
        fmt = "{{status}}\t{{playerName}}\t{{title}}\t{{artist}}\t{{album}}\t{{mpris:artUrl}}\t{{position}}\t{{mpris:length}}"
        self.poll = Poller()
        self.poll.add("audio", audio_state, 1.0)
        self.poll.add("media", lambda: out("playerctl", "metadata", "--format", fmt), 1.0)
        # only what this machine has is asked for: no Ollama, no discrete GPU, no profiles daemon,
        # no question every few seconds that can only fail
        if HAS_OLLAMA:
            self.poll.add("models", ollama, 3.0)
            self.poll.add("installed", ollama_installed, 30.0)      # changes only with a pull or a remove
        self.poll.add("ip", self.local_ip, 10.0)
        if DGPU_INFO:
            self.poll.add("gpu", gpu_state, 3.0)             # the /proc fd scan and nvidia-smi: the old freeze
        if has_profiles:
            self.poll.add("profile", lambda: out("powerprofilesctl", "get", timeout=3), 15.0)
        else:
            self.profile.get_parent().set_visible(False)
        self.poll.vals["sys"] = self.sysread()
        self.poll.add("sys", self.sysread, 1.0, first=1.0)
        # the first reading after opening is drawn as it lands, not at the next whole second
        self.poll.told["sys"] = lambda: GLib.idle_add(
            lambda: (self.shown and self.last_at < self.since and self.tick(), False)[1])
        if "--hidden" in sys.argv:
            self.poll.pause()
        else:
            self.show()
        if "--snapshot" in sys.argv:
            GLib.timeout_add(2500, self.snapshot, sys.argv[sys.argv.index("--snapshot") + 1])

    def seg(self, grid: Gtk.Grid, col: int, row: int, title: str, options: list[tuple[str, str]], on_pick,
            span: int = 1) -> dict:
        """One labelled segmented row of CONTROL; returns its buttons by key."""
        cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        cell.append(self.lbl(title, "hud-ctl-label"))
        box = Gtk.Box(homogeneous=True)
        box.add_css_class("seg")
        btns = {}
        for key, text in options:
            b = Gtk.Button(label=text)
            b.get_child().set_use_markup(True)       # the modes come as markup, each in its own accent
            b.set_cursor_from_name("pointer")
            b.connect("clicked", lambda _b, n=key: on_pick(n))
            btns[key] = b
            box.append(b)
        cell.append(box)
        grid.attach(cell, col, row, span, 1)
        return btns

    PERF_NOTE = ("Strips effects for games and sims", "Animations, blur and wallpaper paused")

    def perf_switch(self, grid: Gtk.Grid, col: int, row: int) -> None:
        """PERFORMANCE MODE: a switch, as in the DISPLAY panel (an on / off setting is a switch
        everywhere), with what it does beside it; in the warn colour while on, as on the bar."""
        cell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        cell.append(self.lbl("PERFORMANCE MODE", "hud-ctl-label"))
        line = Gtk.Box(spacing=12)
        self.perf = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.perf.set_cursor_from_name("pointer")
        self.perf_touched = 0.0
        self.perf_hid = self.perf.connect("notify::active", self.on_perf)
        self.perf_note = self.lbl(self.PERF_NOTE[0], "hud-ctl-note")
        self.perf_note.set_valign(Gtk.Align.CENTER)
        line.append(self.perf)
        line.append(self.perf_note)
        line.set_vexpand(True)                       # centred in the row the segmented control beside it sets
        cell.append(line)
        grid.attach(cell, col, row, 1, 1)

    def on_perf(self, sw: Gtk.Switch, _p) -> None:
        on = sw.get_active()
        self.perf_touched = time.monotonic()          # state.json has the old value for a moment: keep this one
        self.show_perf(on)
        run("perf", "on" if on else "off")
        self.soon_ctl()

    def show_perf(self, on: bool) -> None:
        self.perf_note.set_text(self.PERF_NOTE[on])
        self.perf_note.set_css_classes(["hud-ctl-note", "warn"] if on else ["hud-ctl-note"])

    def soon_ctl(self) -> None:
        """After one of our own buttons: light it as soon as state.json has it (tick() follows it
        every second anyway, whoever changed it)."""
        for ms in (250, 600, 1100):
            GLib.timeout_add(ms, self.refresh_ctl)

    def on_press(self, gesture: Gtk.GestureClick, _n: int, x: float, y: float) -> None:
        hit = self.win.pick(x, y, Gtk.PickFlags.DEFAULT)
        if hit is None or not (hit is self.frame or hit.is_ancestor(self.frame)):
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)
            self.hide()

    def on_revealed(self, *_a) -> None:
        if not self.shown and not self.rev.get_child_revealed():
            self.win.set_visible(False)

    FRESH_S = 0.15            # the first system reading after opening measures over this long

    def show(self) -> None:
        if self.shown:
            return
        self.shown = True
        if self.css_dirty:                           # restyled while hidden: read the stylesheets now
            self.load_css()
        # measure from now, and read in a moment (see tick): not the figures of the last time open
        self.sysread.prime()
        self.since = time.monotonic()
        self.poll.resume(later={"sys": self.FRESH_S})
        self.tick()
        self.tick_media()
        self.tick_audio()
        self.refresh_ctl()
        self.timers = [GLib.timeout_add(self.to_next_second(), self.tick_aligned),
                       GLib.timeout_add(1000, self.tick_media), GLib.timeout_add(1000, self.tick_audio)]
        GLib.timeout_add(250, lambda: (self.shown and (self.tick_media(), self.tick_audio()), False)[1])   # fresh reads
        if "--snapshot" not in sys.argv:
            self.spectrum.start()
        self.win.present()
        # nothing focused until Tab (GTK would pick the first panel): Enter right after Super+D opens nothing
        self.win.set_focus(None)
        GLib.idle_add(lambda: (self.shown and self.win.set_focus(None), False)[1])
        self.win.add_css_class("shown")
        self.rev.set_reveal_child(True)

    def fit(self, w: int, h: int) -> None:
        """The card to the screen it is on (the surface covers it, so its size is the screen's in
        logical pixels): at most WIDTH wide, and the body scrolls rather than run off a short screen."""
        if (w, h) == self.fitted or w <= 0 or h <= 0:
            return
        self.fitted = (w, h)
        width = min(WIDTH, w - 2 * MARGIN)
        self.frame.set_size_request(max(480, width), -1)
        chrome = sum(x.measure(Gtk.Orientation.VERTICAL, width)[1] for x in (self.title_box, self.foot))
        self.scroll.set_max_content_height(max(240, h - 2 * MARGIN - chrome - 2))

    def hide(self) -> None:
        if not self.shown:
            return
        self.shown = False
        self.win.remove_css_class("shown")
        self.rev.set_reveal_child(False)             # on_revealed unmaps the window once it has faded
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
        """SIGUSR2: the stylesheets changed (a mode switch; IRIDIUM's drift sends it three times a
        second). Hidden, the console only notes it and reads them when it opens: it parsed both
        sheets for nobody all session long."""
        if self.shown:
            self.load_css()
        else:
            self.css_dirty = True

    def load_css(self) -> None:
        """The console's styles, and the capture toolbar's for the footer's key chips (every rule in
        snap.css is for a .snap- class but its tooltip, and hud.css, a step higher, has its own).
        Read again only when one of the files is new (a signal can come for a sheet unchanged)."""
        self.css_dirty = False
        stamp = []
        for name in ("hud.css", "snap.css"):
            try:
                st = (CURRENT / name).stat()
                stamp.append((st.st_mtime_ns, st.st_ino, st.st_size))
            except OSError:
                stamp.append(None)
        if stamp == self.css_stamp and self.css_added:
            return
        self.css_stamp = stamp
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
        if hasattr(self, "mode_btns"):               # a mode switch reloads the style: light its button too
            self.refresh_ctl()

    # live data ------------------------------------------------------------------
    def tick(self) -> bool:
        d = self.poll.get("sys")
        if not d:
            return True
        # the CPU figure and the rates are differences between two readings: one taken before the
        # console was shown measured the whole time it was hidden, so until the first reading since
        # (a fifth of a second, under the fade-in) they say "…", and the history starts from it
        fresh = d.get("at", 0.0) >= self.since
        per = d["per"]
        tot = sum(per) / len(per)
        if fresh and d["at"] != self.last_at:
            if d["at"] - self.last_at > 5:           # the first since the console was shown
                self.spark.hist.extend([tot] * self.spark.hist.maxlen)
            else:
                self.spark.hist.append(tot)
            self.last_at = d["at"]
            self.spark.cores = per
            self.spark.queue_draw()
        self.cpu_big.set_text(f"{tot:.0f}%" if fresh else "…")
        self.cpu_freq.set_text(f"{d['freq'] / 1000:.2f} GHz · {len(per)} threads" if d["freq"] else f"{len(per)} threads")
        t = d["temp"]
        if t is not None:
            self.cpu_temp.set_text(f"package {t:.0f}°C")
            self.cpu_temp.set_css_classes(["v", "hot" if t > 90 else ("warn" if t > 80 else "v")])
        l1, l5 = d["load"]
        self.load.set_text(f"load {l1:.2f} · {l5:.2f}")

        vp, vu, vt = d["vm"]
        self.mem_big.set_text(f"{vp:.0f}%")
        self.mem_bar.set_value(vp / 100)
        self.mem_used.set_text(labels.gib(vu, vt))
        self.mem_avail.set_text(labels.gib(d["avail"]))
        self.mem_cache.set_text(labels.gib(d["cache"]))
        su, st_ = d["swap"]
        self.swap.set_text(labels.gib(su, st_) if st_ else "none")      # as the quick panel writes it

        if DGPU_INFO:
            self.tick_dgpu(d["dgpu"])
        f_ = d["igpu"]
        self.igpu.set_text("idle" if f_.startswith("0 ") else f_)
        if HAS_OLLAMA:
            self.tick_ollama()

        if self.profile.get_parent().get_visible():
            self.profile.set_text(self.poll.get("profile") or "n/a")
        if d["bat"]:
            pct, doing = d["bat"]
            self.bat_big.set_text(f"{pct:.0f}%")
            watts = d["watts"]
            wt = f" · {watts:.1f} W" if watts and watts > 0.05 else ""
            self.bat_detail.set_text(doing + wt)
        rx, tx = d["net"]
        self.net.set_text(labels.rates(rx, tx) if fresh else "…")
        if self.held.get(self.ip, 0) < time.monotonic():
            self.ip.set_text(self.poll.get("ip", "…"))
        up = d["up"]
        self.title_r.set_text(f"{socket.gethostname()}{labels.SEP}up {labels.span(up)}{labels.SEP}"
                              f"{time.strftime('%H:%M:%S')}")
        self.refresh_ctl()                           # one cached stat: follows Super+T, the bar and the quick panel
        return True

    def tick_dgpu(self, st: str) -> None:
        """A hybrid laptop's discrete GPU: asleep (as it should be), awake and who holds it, or a
        state that can't be read."""
        _st, names, detail = self.poll.get("gpu", (st, [], st))
        if st in ("none", "unknown"):
            self.dgpu_big.set_text("UNKNOWN")
            self.dgpu_big.set_css_classes(["big", "dim"])
            self.dgpu_detail.set_text("—")
            self.clients.set_text("none")
        elif st == "suspended":
            self.dgpu_big.set_text("ASLEEP")
            self.dgpu_big.set_css_classes(["big", "dim"])
            if self.held.get(self.dgpu_detail, 0) < time.monotonic():
                self.dgpu_detail.set_text("D3cold · 0 W")
            self.clients.set_text("none")
        else:
            self.dgpu_big.set_text("AWAKE")
            self.dgpu_big.set_css_classes(["big"])
            self.clients.set_text(", ".join(names[:4]) or "none, will sleep")
            self.dgpu_detail.set_text(detail if _st != "suspended" else st)

    def tick_ollama(self) -> None:
        # a state is a word in capitals at hero size (OFF, IDLE), dimmed; a model keeps its name
        models = self.poll.get("models", [])
        installed = self.poll.get("installed")
        if models:
            mm = models[0]
            self.llm_big.set_text(mm.get("name", "?").split(":")[0])
            self.llm_big.set_css_classes(["big"])
            self.llm_detail.set_text(", ".join(x.get("name", "?") for x in models))
            self.llm_vram.set_text(labels.gib(sum(x.get("size_vram", 0) for x in models)))
        else:
            self.llm_big.set_text("OFF" if models is None else "IDLE")
            self.llm_big.set_css_classes(["big", "dim"])
            self.llm_detail.set_text("none")
            self.llm_vram.set_text("—")
        self.llm_count.set_text(f"{installed} model{'' if installed == 1 else 's'}" if installed is not None
                                and models is not None else "—")

    @staticmethod
    def to_next_second() -> int:
        return 1000 - int(time.time() % 1 * 1000) + 4

    def tick_aligned(self) -> bool:
        """tick() just after each wall-clock second, so the title's clock never skips or repeats one
        (a plain 1000 ms timer drifts later by its dispatch delay every time)."""
        self.tick()
        if self.shown:
            self.timers[0] = GLib.timeout_add(self.to_next_second(), self.tick_aligned)
        return False

    def soon(self, key: str, fn) -> None:
        """Re-read one source right after a click, then redraw once (no new repeating timer)."""
        def later() -> bool:
            self.poll.kick(key)
            GLib.timeout_add(150, lambda: (fn(), False)[1])
            return False
        GLib.timeout_add(120, later)

    # actions ------------------------------------------------------------------
    def on_gpu(self) -> None:
        """nvidia-smi, watched in a terminal (only built for an NVIDIA card). Not while a hybrid's
        card sleeps: asking would wake it."""
        if DGPU_INFO and hw.runtime_status(DGPU_INFO) == "suspended":
            self.flash(self.dgpu_detail, "asleep · opening it would wake it")
            return
        if not shutil.which("nvidia-smi"):
            self.opened(False, self.gpu_panel, "NOT INSTALLED")
            return
        self.opened(terminal("watch", "-n", "1", "nvidia-smi", title="nvidia-smi"), self.gpu_panel, "NO TERMINAL")

    def cycle_profile(self) -> None:
        order = ["power-saver", "balanced", "performance"]
        cur = self.poll.get("profile", "")
        nxt = order[(order.index(cur) + 1) % 3] if cur in order else "balanced"
        launch("powerprofilesctl", "set", nxt)
        self.profile.set_text(nxt)
        self.poll.vals["profile"] = nxt

    def copy_ip(self) -> None:
        launch("wl-copy", self.local_ip())
        self.flash(self.ip, "copied")

    def on_volume(self, scale) -> None:
        if getattr(self, "_vol_sync", False):
            return
        self.vol_touched = time.monotonic()
        self.set_vol(scale.get_value())              # newest value only: a drag is one wpctl at a time, in order
        self.vol_big.set_text(f"{scale.get_value():.0f}%")

    def tick_audio(self) -> bool:
        v, src, inspect = self.poll.get("audio", ("", "", ""))
        muted = "MUTED" in v
        try:
            pct = round(float(v.split()[1]) * 100)
        except (IndexError, ValueError):
            pct = 0
        if time.monotonic() - self.vol_touched > 1.5:
            self._vol_sync = True
            self.vol.set_value(min(100, pct))
            self._vol_sync = False
            self.vol_big.set_text("MUTED" if muted else f"{pct}%")
            self.vol_big.set_css_classes(["big", "dim"] if muted else ["big"])
        self.mute_btn.set_css_classes(["ctl", "warn-on"] if muted else ["ctl"])
        self.mute_btn.set_label("MUTED" if muted else "MUTE")
        mic = "MUTED" in src
        self.mic_btn.set_css_classes(["ctl", "warn-on"] if mic else ["ctl"])
        self.mic_btn.set_label("MIC OFF" if mic else "MIC")
        desc = ""
        for line in inspect.splitlines():
            if "node.description" in line:
                desc = line.split("=", 1)[1].strip().strip('"')
                break
        self.sink.set_text(desc or "none")
        return True

    def tick_media(self) -> bool:
        line = self.poll.get("media", "")
        parts = line.split("\t") if line and "\t" in line else []
        playing = len(parts) == 8
        for b in self.m_btns:
            b.set_sensitive(playing)
        if not playing:
            self.spectrum.set_live(False)
            self.m_title.set_text("Nothing playing")
            self.m_sub.set_text("Play something in Spotify or a browser and it shows up here.")
            self.m_time.set_text("")
            self.m_bar.set_value(0)
            self.m_player.set_text("")
            self.show_art(b"")
            self.art_url = ""
            return True
        status, player, title, artist, album, art, pos, length = parts
        self.spectrum.set_live(status == "Playing")
        self.m_title.set_text(title or "Unknown title")
        self.m_sub.set_text(" · ".join(x for x in (artist, album) if x))
        self.m_player.set_text(f"{player.split('.')[0]}{labels.SEP}{status.lower()}")
        self.m_play.set_label("\U000f03e4" if status == "Playing" else "\U000f040a")
        try:
            p, l = float(pos or 0), float(length or 0)
            self.m_bar.set_value(min(1.0, p / l) if l > 0 else 0)
            self.m_time.set_text(f"{mmss(p)} / {mmss(l)}" if l > 0 else mmss(p))
        except ValueError:
            pass
        if art != self.art_url:
            self.art_url = art
            self.load_art(art)
        return True

    def load_art(self, url: str) -> None:
        """Fetched, decoded and scaled on a worker thread (a full-size cover decoded on the UI thread
        cost a frame or two); only the newest URL is ever shown."""
        if not url.startswith(("file://", "http://", "https://")):
            self.show_art(b"")
            return

        def work():
            try:
                gi.require_version("GdkPixbuf", "2.0")
                from gi.repository import GdkPixbuf
                side = 104 * 2                             # the cover's size, at up to 2x scale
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
            GLib.idle_add(lambda: (self.art_url == url and self.show_art(png if ok else b""), False)[1])
        threading.Thread(target=work, daemon=True).start()

    def show_art(self, png: bytes) -> None:
        try:
            if png:
                self.cover.set_from_paintable(Gdk.Texture.new_from_bytes(GLib.Bytes.new(png)))
        except GLib.Error:
            png = b""
        if not png:
            self.cover.clear()
        self.cover_stack.set_visible_child_name("art" if png else "glyph")

    def refresh_ctl(self) -> bool:
        st = state()
        mode = st.get("mode")
        lit = mode if mode in labels.BUILTIN_MODES else "custom"       # a saved colour is a custom mode
        for name, b in self.mode_btns.items():
            b.set_css_classes(["on"] if lit == name else [])
            if b.get_child().get_label() != (text := mode_markup(name)):      # the palette names and colours them
                b.get_child().set_markup(text)
        for name, b in self.fx_btns.items():
            b.set_css_classes(["on"] if st.get("fx") == name else [])
        live = (RUN / "wall.pid").exists()
        for name, b in self.wall_btns.items():
            b.set_css_classes(["on"] if (live and st.get("wall", "lidar") == name) or (not live and name == "off") else [])
        perf = bool(st.get("perf"))
        # a switch just flipped keeps its place until the command has written state.json (or 2 s)
        if perf != self.perf.get_active() and time.monotonic() - self.perf_touched > 2.0:
            self.perf.handler_block(self.perf_hid)       # a read, not a click: don't run the command again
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
        try:
            (RUN / "hud.pid").unlink()
        except OSError:
            pass
        super().quit()


if __name__ == "__main__":
    sys.setswitchinterval(0.001)           # the poller thread hands back within 1 ms: no frame waits on it
    log_errors()
    Hud().run([])
