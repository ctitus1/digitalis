#!/usr/bin/env python3
"""digitalis-snap: screenshots and screen recordings, the GNOME way, in the house style.

A resident GTK4 layer-shell process (started with the session), so the overlay opens within a few
frames. The outputs are frozen first (grim, with and without the pointer, in parallel) and shown
under the selection UI, so a capture is exactly what was on screen when the key went down.

  toolbar     SELECTION | SCREEN | WINDOW · capture · show pointer · SCREENSHOT | RECORD
  selection   drag a region; drag inside it to move, its corners / edges to resize; arrows nudge
              (Shift x10, Ctrl resizes; with nothing selected, the first arrow or Enter puts half
              the screen in the middle to start from); double-click inside captures
  screen      the monitor under the pointer (click one to keep it)
  window      the window under the pointer (click one to keep it; double-click captures)
  keys        Enter / Space capture · Esc (or right click) cancel · S C W area · V shot/record · P pointer
              (the letters where they are on a Latin layout: on a Cyrillic or Greek one too)

Screenshots: Screenshots/*.png in the Pictures folder (~/Pictures, or its name in the user's language:
xdg-user-dirs), copied to the clipboard. Recordings: Screencasts/*.mp4 in the Videos folder, encoded
on the CPU (x264 in wf-recorder, else gpu-screen-recorder's CPU encoder) unless the toolbar's GPU
toggle is on (G; remembered): then gpu-screen-recorder when installed (native or flatpak), else
wf-recorder on the VA-API encoder of the GPU that drives the screens (Intel, AMD), else NVENC (wakes
the dGPU while it records), with x264 last. While recording, the bar shows a red dot and the time:
click it, or press the shortcut again, to stop. A recorder never outlives snap unwatched: it is told
to finish when snap dies, however it dies, and one still running then is taken over by the next snap.
Options in ~/.config/digitalis/snap.json: {"encoder": "cpu"|"gpu", "codec": "h264"|"hevc"|"av1", "fps": 60,
"audio": false, "backend": "auto"|"gsr"|"vaapi"|"nvenc"|"x264" (one recorder only)}.

`digitalis shot ...` talks to it over $XDG_RUNTIME_DIR/digitalis/snap.sock:
  toggle [shot|rec] [area|screen|window]   open the overlay (or close it; or stop a recording)
  screen | window                          capture now, no overlay (with it open: from its frozen frame)
  stop | quit
Signals: SIGUSR2 reload style · SIGTERM quit (a recording in progress is finished first)
"""
from __future__ import annotations

import ctypes
import json
import math
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import sysconfig
import threading
import time
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402  (first: gtk4-layer-shell must load before GTK)

LAYER_LIB = _env.preload_layer_shell()

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Graphene, Gtk  # noqa: E402

from common import hw  # noqa: E402  (which GPU drives the screens: sysfs only)
from common import notify as asking  # noqa: E402  (notifications that wait for a click; `notify` below is ours)
from common import modal  # noqa: E402  (a layer holding the keyboard puts Hyprland's binds aside)

try:                                    # GLib 2.80 moved its Unix helpers to GLibUnix; the old names warn
    gi.require_version("GLibUnix", "2.0")
    from gi.repository import GLibUnix  # noqa: E402
    unix_signal_add = GLibUnix.signal_add
except (ValueError, ImportError):
    unix_signal_add = GLib.unix_signal_add

try:
    gi.require_version("Gtk4LayerShell", "1.0")
    from gi.repository import Gtk4LayerShell as LayerShell  # noqa: E402
except (ValueError, ImportError):
    LayerShell = None

HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
SETTINGS = CONF / "digitalis" / "snap.json"
RUN = _env.runtime_dir()                # never a guessable name in /tmp
SOCK = RUN / "snap.sock"


def user_dir(which: GLib.UserDirectory, english: str) -> Path:
    """An XDG user folder as the file manager shows it: ~/Pictures, or ~/Bilder, ~/Images... on a
    system set up in another language (~/.config/user-dirs.dirs, which GLib reads as xdg-user-dir
    does). Not set, or set to the home folder itself (xdg-user-dirs' way of turning one off): the
    English name in the home folder. install/desktop.sh bookmarks the same folders."""
    d = GLib.get_user_special_dir(which)
    return Path(d) if d and Path(d) != HOME else HOME / english


SHOTS = user_dir(GLib.UserDirectory.DIRECTORY_PICTURES, "Pictures") / "Screenshots"
CASTS = user_dir(GLib.UserDirectory.DIRECTORY_VIDEOS, "Videos") / "Screencasts"
NS = "digitalis-snap"
REC_MARK = RUN / "recording"            # read by the bar's custom/rec (config/hypr/scripts/rec.sh)
REC_LOG = RUN / "snap-rec.log"
BAR_SIGNAL = signal.SIGRTMIN + 10         # its "signal": 10 in the waybar config
BAR_RESCAN = 10.0                         # s between looks through /proc for a bar when none was found

# Nerd Font (Material Design) glyphs
G = {"area": "\U000f0489", "screen": "\U000f0379", "window": "\U000f0614", "shot": "\U000f0100",
     "rec": "\U000f0567", "pointer": "\U000f01bf", "gpu": "\U000f08ae"}
AREAS = (("area", "SELECTION", "S"), ("screen", "SCREEN", "C"), ("window", "WINDOW", "W"))
KINDS = (("shot", "Screenshot"), ("rec", "Record the screen"))
DIM = 0.58            # the screen outside the capture: the mode's background at this alpha
FADE_IN, FADE_OUT = 0.15, 0.10
BAR_RISE = 10         # px the toolbar rises while it fades in
BAR_MARGIN = 40
GRAB = 9              # logical px around a selection edge that grabs it
# the recording options snap.json can set, and what they may be
CODECS = ("h264", "hevc", "av1")
BACKENDS = ("gsr", "vaapi", "nvenc", "x264")
NO_RECORDER = "install wf-recorder or gpu-screen-recorder"
# VA-API's driver for each kernel driver of a GPU that can drive the screens and encode with it
VA_DRIVERS = {"i915": ("iHD", "i965"), "xe": ("iHD",), "amdgpu": ("radeonsi",)}
VENDOR_NAMES = {"intel": "Intel", "amd": "AMD"}
M_MMAP_THRESHOLD = -3                     # mallopt's parameter (glibc's malloc.h)


def lib_dirs() -> tuple[str, ...]:
    """Where the system keeps its libraries: the multiarch directory this Python was built for
    (Debian and Ubuntu: /usr/lib/x86_64-linux-gnu, /usr/lib/aarch64-linux-gnu...), then Fedora's
    and Arch's."""
    arch = sysconfig.get_config_var("MULTIARCH")
    return (*([f"/usr/lib/{arch}"] if arch else []), "/usr/lib64", "/usr/lib")


LIBDIRS = lib_dirs()


# ─────────────────────────────────────────────────────────────── plumbing
def hypr(command: str) -> str:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        s.connect(str(path))
        s.sendall(command.encode())
        chunks = []
        while b := s.recv(1 << 16):
            chunks.append(b)
    return b"".join(chunks).decode(errors="replace")


def hj(what: str):
    try:
        return json.loads(hypr("j/" + what))
    except (OSError, ValueError):
        return None


def palette() -> dict:
    try:
        p = json.loads((CURRENT / "palette.json").read_text())
        try:
            mode = json.loads(STATE.read_text()).get("mode", p["mode"])
        except (OSError, ValueError):
            mode = p["mode"]
        return p["modes"].get(mode) or p["modes"][p["mode"]]
    except (OSError, ValueError, KeyError):
        return {}


def rgba(h: str | None, a: float = 1.0) -> Gdk.RGBA:
    c = Gdk.RGBA()
    if not h or not c.parse(h):
        c.parse("#808080")
    c.alpha = max(0.0, min(1.0, a))
    return c


def rect(x: float, y: float, w: float, h: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, max(0.0, w), max(0.0, h))


def settings() -> dict:
    try:
        s = json.loads(SETTINGS.read_text())
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(key: str, value) -> None:
    s = settings()
    s[key] = value
    try:
        SETTINGS.parent.mkdir(parents=True, exist_ok=True)
        tmp = SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps(s, indent=1) + "\n")
        tmp.replace(SETTINGS)
    except OSError:
        pass


def options(cfg: dict) -> dict:
    """snap.json's recording options, each one checked: a value that isn't one of the choices is the
    default (an "fps": "60fps" made the overlay vanish with nothing recorded and nothing said).
    gpu is the toolbar's toggle: hardware encoders first. Off (the default) records on the CPU, so
    starting a recording never waits for a GPU to wake."""
    try:
        fps = max(1, min(240, int(cfg.get("fps") or 60)))
    except (TypeError, ValueError):
        fps = 60
    return {"gpu": cfg.get("encoder") == "gpu",
            "codec": cfg.get("codec") if cfg.get("codec") in CODECS else "h264",
            "fps": fps,
            "audio": cfg.get("audio") in (True, 1, "true", "yes", "on"),
            "backend": cfg.get("backend") if cfg.get("backend") in BACKENDS else None}


def launch(*cmd: str) -> None:
    """Start something for the user (an image viewer, the file manager, a notification) with the
    environment apps get, not this widget's own (the GPU it may draw with)."""
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, env=_env.child_env())
    except OSError:
        pass


def notify(title: str, body: str = "", icon: str = "", tag: str = "digitalis-snap", urgency: str = "normal") -> None:
    launch("notify-send", "-a", "digitalis", "-u", urgency, "-h", f"string:x-canonical-private-synchronous:{tag}",
           *(["-i", icon] if icon else []), title, body)


def notify_open(title: str, body: str, icon: str, path: Path, tag: str) -> None:
    """A notification that opens the file when clicked (mako: left click = default action).
    Blocks until it closes: call it on a worker thread. Not notify-send -A, whose actions never
    reached mako here: see widgets/common/notify.py."""
    act = asking.ask(title, body, (("default", "Open"), ("folder", "Show in folder")), icon=icon, tag=tag)
    if act == "default":
        launch("xdg-open", str(path))
    elif act == "folder":
        if shutil.which("nautilus"):
            launch("nautilus", "--select", str(path))
        else:
            launch("xdg-open", str(path.parent))


def stamp(folder: Path, ext: str) -> Path:
    """A new file's name, by the time, taken at once: the file is created here (empty), so two
    captures in the same second (Shift+Print twice) can't both pick the same free name and the
    second overwrite the first."""
    folder.mkdir(parents=True, exist_ok=True)
    base = time.strftime("digitalis-%Y%m%d-%H%M%S")
    n = 1
    while True:
        out = folder / (f"{base}.{ext}" if n == 1 else f"{base}-{n}.{ext}")
        try:
            os.close(os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC, 0o644))
            return out
        except FileExistsError:
            n += 1


def unlink(path: Path | None) -> None:
    if path is not None:
        try:
            path.unlink()
        except OSError:
            pass


def gdk_monitor(name: str) -> Gdk.Monitor | None:
    """GDK's monitor for a Hyprland output name (its connector)."""
    return next((g for g in Gdk.Display.get_default().get_monitors() if g.get_connector() == name), None)


# ─────────────────────────────────────────────────────────────── frozen frames
class Frame:
    """One monitor, frozen: its place in the layout (logical px) and its pixels (with and without the
    pointer), as grim saw them at the moment the overlay was asked for."""

    def __init__(self, mon: dict, gm: Gdk.Monitor | None = None):
        self.name = mon["name"]
        self.gm = gm
        self.x, self.y = mon.get("x", 0), mon.get("y", 0)
        self.scale = float(mon.get("scale") or 1.0)
        if gm is not None:
            # the logical size from GDK (xdg-output: exact). Hyprland's JSON gives the scale to two
            # decimals: 2560 px at "1.33" made 1925 logical px of a screen 1920 wide, and every crop
            # and outline then drifted apart, 6 px by the right edge
            geo = gm.get_geometry()
            self.lw, self.lh = geo.width, geo.height
        else:
            w, h = mon.get("width", 0), mon.get("height", 0)
            if mon.get("transform", 0) % 2:
                w, h = h, w
            self.lw, self.lh = round(w / self.scale), round(h / self.scale)
        self.pw = self.ph = 0
        self.pix = self.pix_c = None        # packed RGB, rows of pw * 3 bytes
        self.tex = self.tex_c = None

    @property
    def k(self) -> float:
        """Image pixels per logical px."""
        return self.pw / self.lw if self.lw and self.pw else self.scale

    @property
    def ratio(self) -> Fraction:
        """The same, exactly: 5/4 at a scale of 1.25, 4/3 at 1.333333."""
        if self.lw and self.pw:
            return Fraction(self.pw, self.lw)
        return Fraction(self.scale).limit_denominator(120)

    def contains(self, gx: float, gy: float) -> bool:
        return self.x <= gx < self.x + self.lw and self.y <= gy < self.y + self.lh

    def textures(self) -> None:
        for raw, attr in ((self.pix, "tex"), (self.pix_c, "tex_c")):
            if raw is not None:
                setattr(self, attr, Gdk.MemoryTexture.new(self.pw, self.ph, Gdk.MemoryFormat.R8G8B8,
                                                          GLib.Bytes.new(raw), self.pw * 3))

    def drop(self) -> None:
        self.tex = self.tex_c = None


def parse_ppm(b: bytes) -> tuple[int, int, int]:
    """P6 header -> (width, height, offset of the pixels)."""
    if b[:2] != b"P6":
        raise ValueError("not a P6 image")
    vals, i = [], 2
    while len(vals) < 3:
        while b[i:i + 1].isspace():
            i += 1
        j = i
        while not b[j:j + 1].isspace():
            j += 1
        vals.append(int(b[i:j]))
        i = j
    return vals[0], vals[1], i + 1


def grab(frames: list[Frame], plain: bool = True, pointer: bool = True) -> bool:
    """Freeze every output: grim writes raw PPM to a pipe (no PNG encode: ~45 ms for both variants)."""
    procs = []
    for f in frames:
        for cur in ((False,) if not pointer else (True,) if not plain else (False, True)):
            cmd = ["grim", *(["-c"] if cur else []), "-t", "ppm", "-o", f.name, "-"]
            try:
                procs.append((f, cur, subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)))
            except OSError:
                return False
    got: dict[int, bytes] = {}

    def read(i: int, p: subprocess.Popen) -> None:     # drain every pipe at once: no grim waits on another
        try:
            got[i] = p.stdout.read()
        except (OSError, ValueError):
            got[i] = b""
    readers = [threading.Thread(target=read, args=(i, p), daemon=True) for i, (_f, _c, p) in enumerate(procs)]
    for t in readers:
        t.start()
    deadline = time.monotonic() + 4
    for t in readers:
        t.join(max(0.0, deadline - time.monotonic()))
    ok = True
    for i, (f, cur, p) in enumerate(procs):
        try:
            p.wait(timeout=max(0.05, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            ok = False
            continue
        data = got.get(i, b"")
        try:
            if p.returncode != 0:
                raise ValueError("grim failed")
            w, h, off = parse_ppm(data)
            pix = data[off:off + w * h * 3]
            if len(pix) != w * h * 3:
                raise ValueError("short image")
        except (ValueError, IndexError):
            ok = False
            continue
        f.pw, f.ph = w, h
        setattr(f, "pix_c" if cur else "pix", pix)
    return ok and all((f.pix or f.pix_c) for f in frames)


def crop(pix: bytes, stride: int, x: int, y: int, w: int, h: int) -> bytes:
    if x == 0 and w * 3 == stride:
        return pix[y * stride:(y + h) * stride]
    mv = memoryview(pix)
    return b"".join(mv[(y + r) * stride + x * 3:(y + r) * stride + (x + w) * 3] for r in range(h))


def deliver_shot(pix: bytes, pw: int, x: int, y: int, w: int, h: int) -> None:
    """Worker thread: crop, save the PNG, put it on the clipboard, say so (click to open)."""
    out = None
    try:
        out = stamp(SHOTS, "png")
        data = crop(pix, pw * 3, x, y, w, h)
        pb = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes.new(data), GdkPixbuf.Colorspace.RGB, False, 8, w, h, w * 3)
        pb.savev(str(out), "png", ["compression"], ["3"])
    except (GLib.Error, OSError, ValueError) as e:
        unlink(out)
        notify("Screenshot failed", str(e), urgency="critical")
        return
    del data, pb
    copied = to_clipboard(out)
    # the notification waits for its click, up to the notification's timeout: on a thread of its
    # own, so this one ends now and the screen's pixels it was handed are freed with it
    threading.Thread(target=notify_open, args=("CAPTURED", f"{out.name}  ·  {w}\u202f×\u202f{h}\n{copied}", str(out),
                                               out, "digitalis-shot"), daemon=True).start()


def to_clipboard(png: Path) -> str:
    """The PNG onto the clipboard (wl-clipboard's wl-copy); what the notification says about it."""
    if not shutil.which("wl-copy"):
        return "saved; install wl-clipboard to have it copied too"
    try:
        with open(png, "rb") as fh:
            subprocess.run(["wl-copy", "--type", "image/png"], stdin=fh, timeout=5, env=_env.child_env(),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "copied to clipboard"
    except (OSError, subprocess.SubprocessError):
        return "saved"


def visible_windows(clients: list, monitors: list) -> list[dict]:
    """Windows that can be seen, topmost first: special workspace, pinned, fullscreen, floating
    (most recently focused first), tiled."""
    active = {(m.get("activeWorkspace") or {}).get("id") for m in monitors}
    special = {(m.get("specialWorkspace") or {}).get("id") for m in monitors} - {0, None}
    out = []
    for c in clients or []:
        if not c.get("mapped", True) or c.get("hidden"):
            continue
        wid = (c.get("workspace") or {}).get("id")
        if wid not in active and wid not in special and not c.get("pinned"):
            continue
        (x, y), (w, h) = c.get("at", (0, 0)), c.get("size", (0, 0))
        if w < 2 or h < 2:
            continue
        rank = 0 if wid in special else 1 if c.get("pinned") else 2 if c.get("fullscreen") else 3 if c.get("floating") else 4
        out.append((rank, c.get("focusHistoryID", 99), {"addr": c.get("address"), "rect": (x, y, w, h),
                                                          "cls": c.get("class") or c.get("initialClass") or "window"}))
    out.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in out]


def unit(f: Frame, even: bool) -> int:
    """Smallest logical step that is a whole (even) number of pixels on this monitor: 4 at 5/4
    (5 px), 8 for an even count (10 px)."""
    r = f.ratio
    n = r.denominator * (2 if even and r.numerator % 2 else 1)
    return n if n <= 16 else 2


def rec_geom(f: Frame, x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    """A pixel rect -> the layout rect a recorder takes (whole logical px, an even pixel size: H.264
    wants it), grown around its centre and kept on the monitor."""
    k = f.k
    lx0, ly0 = math.floor(x / k), math.floor(y / k)
    lx1, ly1 = math.ceil((x + w) / k), math.ceil((y + h) / k)
    us, ue = unit(f, False), unit(f, True)
    lx0, ly0 = lx0 - lx0 % us, ly0 - ly0 % us
    lw, lh = lx1 - lx0, ly1 - ly0
    lw, lh = max(ue, math.ceil(lw / ue) * ue), max(ue, math.ceil(lh / ue) * ue)
    lw, lh = min(lw, f.lw - f.lw % ue), min(lh, f.lh - f.lh % ue)
    lx0, ly0 = min(lx0, f.lw - lw), min(ly0, f.lh - lh)
    lx0, ly0 = max(0, lx0 - lx0 % us), max(0, ly0 - ly0 % us)
    return f.x + lx0, f.y + ly0, lw, lh


# ─────────────────────────────────────────────────────────────── recording
def vaapi_node() -> tuple[str, str] | None:
    """The render node of the GPU that drives the screens, if a VA-API driver that can encode on it
    is installed (Intel: intel-media-va-driver; AMD: Mesa's radeonsi), and that GPU's name for the
    label. That GPU only: a discrete one would be woken to encode, and NVENC is that choice, named as
    such. NVIDIA's own driver has no VA-API encoder."""
    gpu = hw.display_gpu()
    if not gpu or gpu["driver"] not in VA_DRIVERS:
        return None
    env_name = os.environ.get("LIBVA_DRIVER_NAME")
    names = [env_name] if env_name else VA_DRIVERS[gpu["driver"]]
    paths = [p for p in os.environ.get("LIBVA_DRIVERS_PATH", "").split(":") if p] or [d + "/dri" for d in LIBDIRS]
    if not any(Path(p, f"{n}_drv_video.so").exists() for p in paths for n in names):
        return None
    for node in sorted(Path("/sys/class/drm").glob("renderD*")):
        try:
            if (node / "device").resolve().name == gpu["pci"]:
                return f"/dev/dri/{node.name}", VENDOR_NAMES.get(gpu["vendor"], gpu["driver"])
        except OSError:
            continue
    return None


def nvenc_ok() -> bool:
    return any(Path(d, "libnvidia-encode.so.1").exists() for d in LIBDIRS) and Path("/dev/nvidiactl").exists()


def gsr_cmd() -> list[str] | None:
    if shutil.which("gpu-screen-recorder"):
        return ["gpu-screen-recorder"]
    if shutil.which("flatpak"):
        try:
            # system-wide only: the flatpak's screen-capture helper is found at /var/lib/flatpak, so a
            # per-user install starts and dies at once (checked: "kms server died or never started")
            if subprocess.run(["flatpak", "info", "--system", "com.dec05eba.gpu_screen_recorder"], capture_output=True,
                              timeout=3).returncode == 0:
                return ["flatpak", "run", "--command=gpu-screen-recorder", "com.dec05eba.gpu_screen_recorder"]
        except (OSError, subprocess.SubprocessError):
            pass
    return None


def find_tools() -> dict:
    """The programs captures use, looked up at the start and again after each capture, off the UI
    thread: asking flatpak is a process of its own (~10 ms), and the overlay never waits for it."""
    return {"grim": bool(shutil.which("grim")), "wf-recorder": bool(shutil.which("wf-recorder")),
            "gsr": gsr_cmd(), "vaapi": vaapi_node(), "nvenc": nvenc_ok()}


def backends(tools: dict, o: dict, output: str, geom, cursor: bool, out: Path) -> list[tuple[str, list[str]]]:
    """Recorders to try, best first (o: options()). Every one writes an MP4. A "backend" in snap.json
    is that one alone; otherwise the GPU toggle chooses the order."""
    codec, fps, audio = o["codec"], str(o["fps"]), o["audio"]
    pref = o["backend"] or ("auto" if o["gpu"] else "cpu")
    res = []
    gsr = tools.get("gsr")

    def gsr_way(k: str, cpu: bool) -> list[str]:
        where = ["-w", "region", "-region", "{2}x{3}+{0}+{1}".format(*geom)] if geom else ["-w", output]
        return gsr + where + ["-c", "mp4", "-k", k, "-f", fps, "-q", "very_high", *(["-encoder", "cpu"] if cpu else []),
                              "-cursor", "yes" if cursor else "no", *(["-a", "default_output"] if audio else []),
                              "-o", str(out)]
    if gsr and pref in ("auto", "gsr"):
        res.append((f"gpu-screen-recorder · {codec.upper()}", gsr_way(codec, False)))
    if tools.get("wf-recorder"):
        base = ["wf-recorder", "-y", "-r", fps, *(["-g", "{0},{1} {2}x{3}".format(*geom)] if geom else ["-o", output]),
                *(["--audio=@DEFAULT_MONITOR@"] if audio else []), "-f", str(out)]
        va = tools.get("vaapi") if pref in ("auto", "vaapi") else None
        if va:
            res.append((f"VA-API · {codec.upper()} ({va[1]})", base + ["-c", f"{codec}_vaapi", "-d", va[0]]))
        if pref in ("auto", "nvenc") and tools.get("nvenc"):
            res.append((f"NVENC · {codec.upper()} (dGPU)", base + ["-c", f"{codec}_nvenc", "-x", "yuv420p", "-p", "preset=p4",
                                                                  "-p", "rc=vbr", "-p", "cq=21", "-p", "b=0"]))
        if pref in ("auto", "x264", "cpu"):
            res.append(("x264 (CPU)", base + ["-c", "libx264", "-x", "yuv420p", "-p", "preset=veryfast", "-p", "crf=20"]))
    if gsr and pref == "cpu":
        # no wf-recorder, or it failed: gpu-screen-recorder's own CPU encoder (H.264 only), which
        # the GPU toggle being off used to rule out while the message said to install it
        res.append(("gpu-screen-recorder · H264 (CPU)", gsr_way("h264", True)))
    return res


def no_recorder(o: dict) -> str:
    """Why there is nothing to record with, and what to do about it."""
    if o["backend"]:
        return f'"backend": "{o["backend"]}" in {SETTINGS.name} can\'t run here: remove it to let snap choose'
    return NO_RECORDER


# what the reaper runs, $1 the recorder's process group: SIGINT, and SIGTERM 8 s later and SIGKILL
# 4 s after that if the group is still there; it leaves as soon as the group is gone. `kill -s SIG
# -- -PGID` is the form dash takes too (it refuses `kill -INT -- -PGID`)
REAPER = """read -r word
[ "$word" = "done" ] && exit 0
g="-$1"
for sig in INT TERM KILL; do
    kill -s "$sig" -- "$g" 2>/dev/null || exit 0
    n=4; [ "$sig" = INT ] && n=8
    while [ "$n" -gt 0 ]; do sleep 1; kill -s 0 -- "$g" 2>/dev/null || exit 0; n=$((n - 1)); done
done"""


class Reaper:
    """A recorder never outlives snap: a small sh beside it reads a pipe whose other end only snap
    holds. When snap ends, however it ends (a kill -9, a crash), the kernel closes that end, the
    read returns, and sh tells the recorder's whole process group to finish its file: SIGINT, then
    SIGTERM and SIGKILL as stop() does. Before, a recorder went on writing gigabytes an hour with
    no indicator and nothing to stop it. The group, not the process, and not PR_SET_PDEATHSIG: the
    flatpak's recorder runs under bwrap, whose exec (an AppArmor profile here) drops that signal,
    and the sandbox lived on (checked). When the recorder ends first, "done" sends sh away."""

    def __init__(self, pgid: int):
        self.proc: subprocess.Popen | None = None
        self.w = -1
        r, w = os.pipe2(os.O_CLOEXEC)            # the write end: in no other process, ever
        try:
            self.proc = subprocess.Popen(["sh", "-c", REAPER, "digitalis-snap-reaper", str(pgid)], stdin=r,
                                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         start_new_session=True)      # out of reach of stop()'s killpg
            self.w = w
        except OSError:
            os.close(w)
        finally:
            os.close(r)

    def done(self) -> None:
        """The recorder has ended: sh leaves without a word to anyone (from the thread that waited)."""
        if self.w >= 0:
            try:
                os.write(self.w, b"done\n")
            except OSError:
                pass
            os.close(self.w)
            self.w = -1
        if self.proc is not None:
            try:
                self.proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                pass


def started(pid: int) -> str | None:
    """When a process started (field 22 of /proc/PID/stat): tells it from a later one with its PID."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat[stat.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        return None


class Adopted:
    """A recorder an earlier snap started and left running (it died while it recorded). Not our child:
    waited for through a pidfd, its exit status unknown (the file it wrote tells)."""

    def __init__(self, pid: int, start: str):
        self.pid, self.start = pid, start

    def wait(self) -> int:
        try:
            fd = os.pidfd_open(self.pid)
        except OSError:
            fd = -1
        try:
            if started(self.pid) != self.start:       # gone already (its PID may be another's now)
                return 0
            if fd >= 0:
                select.select([fd], [], [])           # readable when it ends
            else:
                while started(self.pid) == self.start:
                    time.sleep(1)
        finally:
            if fd >= 0:
                os.close(fd)
        return 0


class Recorder:
    """The recorder process, the bar indicator that shows it, and what happens when it ends. A recorder that
    fails within its first seconds hands over to the next one (same file, same area)."""

    def __init__(self, app: "Snap"):
        self.app = app
        self.proc: subprocess.Popen | Adopted | None = None
        self.start_id = ""                    # the recorder's start time (started()), for the mark
        self.chain: list = []
        self.out: Path | None = None
        self.label = ""
        self.t0 = 0.0
        self.stopping = False
        self.pending = False                  # asked for, starting once the overlay is off the screen
        self.on_exit = None

    def active(self) -> bool:
        return self.proc is not None or self.pending

    def start(self, output: str, geom, cursor: bool) -> None:
        """The overlay is off the screen: record (a timer on the UI thread calls this)."""
        if not self.pending:
            return                            # stopped before it began (Print again, `shot stop`)
        self.pending = False
        o = options(settings())
        try:
            self.out = stamp(CASTS, "mp4")
            REC_LOG.write_text("")             # this recording's attempts, each appended below
        except OSError as e:
            notify("Recording failed", f"{CASTS}: {e.strerror or e}", urgency="critical")
            return
        self.chain = backends(self.app.tools, o, output, geom, cursor, self.out)
        if not self.chain:
            unlink(self.out)
            notify("Recording failed", f"no screen recorder: {no_recorder(o)}", urgency="critical")
            return
        self.next()

    def next(self) -> None:
        while self.chain:
            self.label, cmd = self.chain.pop(0)
            try:
                with open(REC_LOG, "a") as log:
                    log.write(f"── {time.strftime('%H:%M:%S')} {self.label}\n{' '.join(cmd)}\n")
                    log.flush()
                    # the recorders keep this widget's environment: on a hybrid laptop it keeps
                    # gpu-screen-recorder's EGL on the GPU that drives the screens, as the widget's
                    # own (a flatpak drops those variables itself). Each leads a process group of
                    # its own: stop() and the reaper signal all of it
                    self.proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                                 start_new_session=True)
            except OSError:
                continue
            self.start_id = started(self.proc.pid) or ""
            self.t0 = time.monotonic()
            self.stopping = False
            threading.Thread(target=self._wait, args=(self.proc, Reaper(self.proc.pid)), daemon=True).start()
            self.app.chip_show()
            print(f"snap: recording with {self.label}", file=sys.stderr, flush=True)
            return
        self.proc = None
        self.app.chip_hide()
        unlink(self.out)
        notify("Recording failed", f"no recorder worked; see {REC_LOG}", urgency="critical")

    def adopt(self, proc: Adopted, out: Path | None, label: str, t0: int, stopping: bool) -> None:
        """A recorder a snap before this one left running: shown and stopped as our own."""
        self.proc, self.start_id, self.out, self.label = proc, proc.start, out, label
        self.t0 = time.monotonic() - max(0.0, time.time() - t0)
        self.stopping, self.chain = False, []
        threading.Thread(target=self._wait, args=(proc, Reaper(proc.pid)), daemon=True).start()
        self.app.chip_show(t0)
        print(f"snap: took over a recording left running ({label}, pid {proc.pid})", file=sys.stderr, flush=True)
        if stopping:
            self.stop()                       # it was being stopped: see that it ends

    def mark(self) -> str:
        """The recorder, for the mark's second line (the bar reads the first): what adopt needs."""
        p = self.proc
        if p is None:
            return ""
        return json.dumps({"pid": p.pid, "start": self.start_id, "out": str(self.out or ""), "label": self.label})

    def _wait(self, proc, reaper: Reaper) -> None:
        rc = proc.wait()
        reaper.done()
        GLib.idle_add(self._exited, proc, rc)

    def _exited(self, proc, rc: int) -> bool:
        if proc is not self.proc:
            return False
        self.proc = None
        took = time.monotonic() - self.t0
        if not self.stopping and rc != 0 and took < 6 and self.chain:
            print(f"snap: {self.label} failed ({rc}); next recorder", file=sys.stderr, flush=True)
            unlink(self.out)
            self.next()
            return False
        self.app.chip_hide()
        out, label = self.out, self.label
        size = out.stat().st_size if out and out.is_file() else 0
        if size > 2048:
            mins, secs = divmod(int(took), 60)
            body = f"{out.name}  ·  {mins}:{secs:02d}  ·  {size / 1e6:.1f} MB\n{label}"
            threading.Thread(target=notify_open, args=("RECORDED", body, "video-x-generic", out, "digitalis-rec"),
                             daemon=True).start()
        else:
            try:
                tail = REC_LOG.read_text(errors="ignore").strip().splitlines()[-1:]
            except OSError:
                tail = []
            notify("Recording failed", (tail[0] if tail else f"{label} stopped") + f"\nlog: {REC_LOG}",
                   urgency="critical")
            if out and out.is_file():
                unlink(out)
        self.app.refresh_tools()
        if self.on_exit:
            self.on_exit()
        return False

    def stop(self) -> None:
        p = self.proc
        if p is None:
            self.pending = False              # asked for but not started yet: it won't start
            return
        if self.stopping:
            return
        self.stopping = True
        self.app.chip_stopping()
        try:
            os.killpg(p.pid, signal.SIGINT)        # both recorders finish the MP4 on SIGINT
        except OSError:
            pass

        def hard(sig):
            if self.proc is p:
                try:
                    os.killpg(p.pid, sig)
                except OSError:
                    pass
            return False
        GLib.timeout_add(8000, hard, signal.SIGTERM)
        GLib.timeout_add(12000, hard, signal.SIGKILL)


# ─────────────────────────────────────────────────────────────── widgets
class Canvas(Gtk.Widget):
    """The frozen frame, the dim around the capture, its border and handles: render nodes only, so a
    drag repaints at the display's rate."""

    def __init__(self, view: "MonView"):
        super().__init__()
        self.view = view
        self.set_hexpand(True)
        self.set_vexpand(True)

    def do_snapshot(self, s: Gtk.Snapshot) -> None:
        self.view.app.draw(self.view, s, self.get_width(), self.get_height())


class MonView:
    """One full-screen layer surface per monitor (only made where layer surfaces work: Snap.layer)."""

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
        LayerShell.set_exclusive_zone(win, -1)          # over the bar too: the whole frozen screen
        modal.keyboard(win, LayerShell.KeyboardMode.NONE)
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
        cancel.connect("pressed", lambda *_: app.close())
        self.canvas.add_controller(cancel)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda c, x, y: app.motion(self, x, y))
        self.canvas.add_controller(motion)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)    # before a toolbar button sees Enter / Space
        keys.connect("key-pressed", app.key)
        win.add_controller(keys)
        self.win = win
        self.cursor = None

    def set_cursor(self, name: str) -> None:
        if name != self.cursor:
            self.cursor = name
            self.canvas.set_cursor_from_name(name)

    def show(self, f: Frame, keyboard: bool) -> None:
        """On f's monitor, bound to it at every opening: a monitor unplugged and plugged back (a dock)
        is a new GdkMonitor, and a surface still bound to the old one mapped wherever the compositor
        chose, the frozen DP-1 over the laptop's panel. Cheap while the surface is unmapped."""
        self.frame = f
        LayerShell.set_monitor(self.win, f.gm)
        modal.keyboard(self.win, LayerShell.KeyboardMode.EXCLUSIVE if keyboard else LayerShell.KeyboardMode.NONE)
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
        self.sel: list | None = None          # [monitor, x, y, w, h] in that monitor's pixels; kept between opens
        self.screen_pick, self.screen_locked = None, False
        self.windows: list[dict] = []
        self.win_pick, self.win_locked = None, False
        self.drag: dict | None = None
        self.fade, self.anim = 0.0, None
        self.tick_w, self.tick_id = None, 0
        self.can_hide = False
        self.can_record = True                # some recorder is there to record with (sync)
        self.bar_view: MonView | None = None
        self.lit: set[str] = set()            # the monitors whose view shows the capture's outline
        self.col: dict = {}
        self.cfg: dict = {}                   # snap.json, read at each opening (not at each redraw)
        self.tools: dict = {}                 # find_tools(), kept fresh off the UI thread
        self.tools_t = 0.0
        self.layer = False
        self.css = Gtk.CssProvider()
        self.css_mtime = 0.0
        self.rec = Recorder(self)
        self.rec_t0 = 0
        self.chip_timer = 0
        self.rec_shown = -1
        self.bar_pids: list[int] = []
        self.bar_scan_t = 0.0
        self.connect("activate", self.build)

    # setup --------------------------------------------------------------------
    def load_css(self, force: bool = False) -> None:
        p = CURRENT / "snap.css"
        try:
            m = p.stat().st_mtime
            if force or m != self.css_mtime:
                self.css.load_from_path(str(p))
                self.css_mtime = m
        except (OSError, GLib.Error):
            pass

    def build(self, _app) -> None:
        self.hold()
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        self.load_css(True)
        self.col = palette()
        self.cfg = settings()
        self.tools, self.tools_t = find_tools(), time.monotonic()
        # without layer surfaces the overlay would be tiled windows beside the user's, holding the
        # keyboard: it stays shut (open says why); the captures without it still work
        self.layer = bool(LAYER_LIB and LayerShell is not None and LayerShell.is_supported())
        if not self.layer:
            print("snap: no layer surfaces here (gtk4-layer-shell missing, or the compositor lacks "
                  "wlr-layer-shell): the overlay is off; `digitalis shot screen|window` still work",
                  file=sys.stderr, flush=True)
        self.bar = self.build_bar()
        RUN.mkdir(parents=True, exist_ok=True)
        self.adopt()
        try:
            SOCK.unlink()
        except OSError:
            pass
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(str(SOCK))
        self.srv.listen(8)
        self.srv.setblocking(False)
        GLib.io_add_watch(self.srv.fileno(), GLib.PRIORITY_HIGH, GLib.IOCondition.IN, self.on_conn)
        (RUN / "snap.pid").write_text(str(os.getpid()))
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, lambda: (self.load_css(True), True)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, lambda: (self.shutdown_soon(), False)[1])
        unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, lambda: (self.shutdown_soon(), False)[1])
        if self.first:
            GLib.idle_add(lambda: (self.command(self.first.split()), False)[1])

    def adopt(self) -> None:
        """The mark a snap that died while it recorded left behind. Its recorder was told to finish
        then (Reaper); one still running (still finishing, or its reaper was killed too) is taken
        over: the bar shows it again, and Print or `digitalis shot stop` stops it. Otherwise
        nothing records now, and the mark goes."""
        try:
            first, second = (REC_MARK.read_text().splitlines() + ["", ""])[:2]
            state, t0 = first.split()[:2]
            info = json.loads(second)
            pid, start = int(info["pid"]), str(info["start"])
            t0 = int(t0)
        except (OSError, ValueError, KeyError, TypeError):
            self.rec_mark(None)
            return
        if not start or started(pid) != start:
            self.rec_mark(None)
            return
        out = Path(info["out"]) if info.get("out") else None
        self.rec.adopt(Adopted(pid, start), out, str(info.get("label") or "recorder"), t0, state == "stopping")

    def refresh_tools(self) -> None:
        """find_tools() again, on a worker (at most once a minute): something installed or removed
        since is noticed by the next capture."""
        if time.monotonic() - self.tools_t < 60:
            return
        self.tools_t = time.monotonic()

        def look() -> None:
            tools = find_tools()
            GLib.idle_add(lambda: (setattr(self, "tools", tools), False)[1])
        threading.Thread(target=look, daemon=True).start()

    def build_bar(self) -> Gtk.Box:
        bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["snap-bar"])
        bar.set_halign(Gtk.Align.CENTER)
        bar.set_valign(Gtk.Align.END)
        bar.set_margin_bottom(BAR_MARGIN)
        head = hbox("snap-head")
        self.tab = label("SCREENSHOT", "snap-tab")
        head.append(self.tab)
        hints = hbox("snap-hints", 5)
        hints.set_hexpand(True)
        hints.set_halign(Gtk.Align.END)
        for w in (label("ENTER", "snap-key"), label("CAPTURE", "snap-hint")):
            w.set_valign(Gtk.Align.CENTER)
            hints.append(w)
        self.hint_go = hints.get_last_child()
        head.append(hints)
        # Esc's hint is the cancel button as well (a ✕ beside it said the same thing twice)
        x = Gtk.Button(css_classes=["snap-x"], tooltip_text="Cancel (Esc or right click)")
        esc = hbox(None, 5)
        for w in (label("ESC", "snap-key"), label("CANCEL", "snap-hint")):
            w.set_valign(Gtk.Align.CENTER)
            esc.append(w)
        x.set_child(esc)
        x.set_valign(Gtk.Align.CENTER)
        x.connect("clicked", lambda *_: self.close())
        head.append(x)
        bar.append(head)

        body = Gtk.CenterBox(css_classes=["snap-body"])
        areas = hbox("snap-seg")
        self.area_btn = {}
        for key, word, k in AREAS:
            b = Gtk.Button(css_classes=["snap-area"], tooltip_text=f"{word.title()} ({k})")
            inner = hbox(None, 6)                # past the glyph's own overhang (snap.css .snap-glyph)
            inner.append(label(G[key], "snap-glyph"))
            inner.append(label(word, "snap-word"))
            b.set_child(inner)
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
        self.ptr = Gtk.Button(label=G["pointer"], css_classes=["snap-tog"], tooltip_text="Show pointer (P)")
        self.ptr.connect("clicked", lambda *_: self.toggle_pointer())
        right.append(self.ptr)
        self.gpu = Gtk.Button(label=G["gpu"], css_classes=["snap-tog"])
        self.gpu.connect("clicked", lambda *_: self.toggle_gpu())
        right.append(self.gpu)
        kinds = hbox("snap-seg")
        self.kind_btn = {}
        for key, tip in KINDS:
            b = Gtk.Button(label=G[key], css_classes=["snap-kind"], tooltip_text=f"{tip} (V)")
            b.connect("clicked", lambda _b, k=key: self.set_kind(k))
            kinds.append(b)
            self.kind_btn[key] = b
        right.append(kinds)
        right.set_valign(Gtk.Align.CENTER)
        body.set_end_widget(right)
        bar.append(body)
        return bar

    # ipc ------------------------------------------------------------------------
    def on_conn(self, *_a) -> bool:
        try:
            c, _ = self.srv.accept()
            with c:
                c.settimeout(0.3)
                msg = c.recv(256).decode(errors="ignore").split()
        except OSError:
            return True
        self.command(msg)
        return True

    def command(self, words: list[str]) -> None:
        cmd = words[0] if words else "toggle"
        if cmd in ("toggle", "open"):
            if self.rec.active():
                self.rec.stop()                  # the key that started a recording stops it
                return
            kind = next((w for w in words[1:] if w in ("shot", "rec")), None)
            area = next((w for w in words[1:] if w in ("area", "screen", "window")), "area")
            if self.shown:
                if cmd == "toggle" and (kind in (None, self.kind)):
                    self.close()
                else:
                    self.set_kind(kind or self.kind)
                return
            if any(v.win.get_visible() for v in self.views.values()):     # still fading out
                self.unmap()
                GLib.timeout_add(80, lambda: (self.open(kind or "shot", area), False)[1])
                return
            self.open(kind or "shot", area)
        elif cmd == "stop":
            self.rec.stop()
        elif cmd in ("screen", "window"):
            if not self.shown and any(v.win.get_visible() for v in self.views.values()):
                self.unmap()                     # still fading out: off the screen before grim looks
                GLib.timeout_add(80, lambda: (self.instant(cmd), False)[1])
                return
            self.instant(cmd)
        elif cmd == "quit":
            self.shutdown_soon()

    def shutdown_soon(self) -> None:
        self.rec.pending = False                 # one about to start doesn't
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
            notify("Capture overlay unavailable", "it needs gtk4-layer-shell (and layer surfaces from the "
                   "compositor); Shift+Print and Super+Print still capture", urgency="critical")
            return
        if not self.tools.get("grim"):
            notify("Screenshot failed", "grim is not installed: it takes the picture of the screen (package grim)",
                   urgency="critical")
            return
        mons = [m for m in (hj("monitors") or []) if not m.get("disabled")]
        # each view is bound to its output's GdkMonitor: an output GDK doesn't know yet (plugged in
        # this moment) can't be shown on, so it isn't frozen either
        frames = [f for f in (Frame(m, gdk_monitor(m["name"])) for m in mons) if f.gm is not None]
        if not frames:
            notify("Screenshot failed", "no monitors (is Hyprland running?)", urgency="critical")
            return
        q: dict = {}                     # Hyprland's answers, fetched while grim captures

        def ask():
            for what in ("cursorpos", "clients", "activewindow"):
                q[what] = hj(what)
        asker = threading.Thread(target=ask, daemon=True)
        asker.start()
        if not grab(frames):
            notify("Screenshot failed", "grim could not capture the screen", urgency="critical")
            return
        t1 = time.perf_counter()
        for f in frames:
            f.textures()
        self.load_css()
        self.col = palette()
        self.cfg = settings()
        asker.join(2)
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
        self.drag = None
        self.fade = 0.0
        names = {f.name for f in frames}
        for name, v in list(self.views.items()):
            if name not in names:                # unplugged: its surface goes with it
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
        self.shown = True
        self.sync()
        for f in frames:
            self.views[f.name].show(f, keyboard=f is home)
            self.views[f.name].set_cursor(self.cursor_for(None))
        self.animate(1.0, FADE_IN)
        print(f"snap: frozen in {(t1 - t0) * 1000:.0f} ms, shown in {(time.perf_counter() - t0) * 1000:.0f} ms",
              file=sys.stderr, flush=True)

    def close(self) -> None:
        if not self.shown:
            return
        self.shown = False
        self.drag = None
        self.animate(0.0, FADE_OUT, self.unmap)

    def unmap(self) -> None:
        """Off the screen. The frozen screens' pixels (2 x 12 MB a monitor, and the textures' copies)
        are freed with the frames, and go back to the system at once: see big_blocks_back."""
        self.shown = False
        self.anim = None
        self.stop_tick()
        for v in self.views.values():
            v.hide()
            v.frame = None
        for f in self.frames:
            f.drop()
        self.frames = []
        self.refresh_tools()

    def animate(self, to: float, dur: float, done=None) -> None:
        self.anim = (time.monotonic(), self.fade, to, dur, done)
        w = self.bar_view.canvas if self.bar_view else None
        if w is not None and self.tick_w is not w:
            self.stop_tick()
            self.tick_w, self.tick_id = w, w.add_tick_callback(self.tick)

    def stop_tick(self) -> None:
        if self.tick_w is not None:
            self.tick_w.remove_tick_callback(self.tick_id)
        self.tick_w, self.tick_id = None, 0

    def tick(self, _w, _clock) -> bool:
        if self.anim is None:
            self.tick_w, self.tick_id = None, 0
            return GLib.SOURCE_REMOVE
        t0, a, b, dur, done = self.anim
        p = min(1.0, (time.monotonic() - t0) / dur)
        e = 1 - (1 - p) ** 3
        self.fade = a + (b - a) * e
        self.bar.set_opacity(self.fade)
        self.bar.set_margin_bottom(round(BAR_MARGIN - BAR_RISE * (1 - self.fade)))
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
        """A window -> (frame, x, y, w, h) in the pixels of the monitor holding most of it."""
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
        """What a capture takes now: (frame, x, y, w, h) in that frame's pixels."""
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
        """The undimmed part of this monitor, in its logical px: (x, y, w, h, border inside?)."""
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
        # a plain texture node, sized so one image pixel is one device pixel: copied exactly. Not
        # append_scaled_texture(NEAREST): GTK filters that at the logical size (2048 wide at 1.25)
        # and stretches the result, which dropped a fifth of the rows and columns and blurred the rest
        s.append_texture(tex, full)
        a = self.fade
        if a <= 0.002:
            return
        c = self.col
        dim = rgba(c.get("bg"), DIM * a)
        hole = self.hole(f)
        if hole is None:
            s.append_color(dim, full)
            return
        x, y, w, h, inside = hole
        s.append_color(dim, rect(0, 0, W, y))
        s.append_color(dim, rect(0, y + h, W, H - y - h))
        s.append_color(dim, rect(0, y, x, h))
        s.append_color(dim, rect(x + w, y, W - x - w, h))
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

    def redraw(self, light: bool = False) -> None:
        """Everything again; light (a drag): only the monitors the outline is on or has just left, so
        a drag on one screen doesn't repaint every frozen screen at the display's rate."""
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
        self.shoot.set_sensitive(t is not None and (self.kind == "shot" or self.can_record))

    def plan(self, o: dict | None = None) -> list:
        """The recorders a recording would try now, as set and as installed."""
        return backends(self.tools, o or options(self.cfg), "", None, True, Path())

    def hides_pointer(self) -> bool:
        """The recorder a recording would start with can leave the pointer out (gpu-screen-recorder
        can, wf-recorder can't)."""
        first = self.plan()[:1]
        return bool(first) and "-cursor" in first[0][1]

    def sync(self) -> None:
        """Toolbar state and the size chips follow the model."""
        for key, b in self.area_btn.items():
            (b.add_css_class if key == self.area else b.remove_css_class)("on")
        for key, b in self.kind_btn.items():
            (b.add_css_class if key == self.kind else b.remove_css_class)("on")
        self.tab.set_label("SCREENSHOT" if self.kind == "shot" else "RECORD")
        self.hint_go.set_label("CAPTURE" if self.kind == "shot" else "RECORD")
        (self.shoot.add_css_class if self.kind == "rec" else self.shoot.remove_css_class)("rec")
        t = self.target()
        o = options(self.cfg)
        plan = self.plan(o) if self.kind == "rec" else []
        self.can_record = bool(plan)
        if self.kind == "rec" and not plan:
            # nothing to record with: said here, before Enter, not in a notification after
            self.shoot.set_sensitive(False)
            self.shoot.set_tooltip_text(f"No screen recorder: {no_recorder(o)}")
        else:
            self.shoot.set_sensitive(t is not None)
            self.shoot.set_tooltip_text("Capture (Enter)" if self.kind == "shot" else "Start recording (Enter)")
        if self.kind == "rec" and not self.can_hide:
            on, ok = True, False
        else:
            on, ok = self.pointer[self.kind], True
        (self.ptr.add_css_class if on else self.ptr.remove_css_class)("on")
        self.ptr.set_sensitive(ok)
        self.ptr.set_tooltip_text("Show pointer (P)" if ok else "wf-recorder always records the pointer")
        self.gpu.set_visible(self.kind == "rec")
        (self.gpu.add_css_class if o["gpu"] else self.gpu.remove_css_class)("on")
        if self.kind == "rec":
            self.gpu.set_tooltip_text(self.gpu_tip(o, plan))
        self.lit = {t[0].name} if t else set()
        for v in self.views.values():
            self.place_size(v, t)

    def gpu_tip(self, o: dict, plan: list) -> str:
        """The GPU toggle's tooltip: the recorder that will run, as it is and with the toggle flipped."""
        def name(pl: list) -> str:
            return pl[0][0] if pl else "no recorder"
        if o["backend"]:
            return f"Recording with {name(plan)}: the \"backend\" in {SETTINGS.name}"
        if o["gpu"]:
            return f"Encoding on the GPU (G): {name(plan)}. Off for the CPU"
        other = name(self.plan({**o, "gpu": True}))
        return f"Encoding on the CPU (G): {name(plan)}. On for the GPU ({other}), which may take a moment to wake"

    def place_size(self, v: MonView, t) -> None:
        f = v.frame
        if f is None or not t or t[0] is not f:
            v.size.set_visible(False)
            return
        _, x, y, w, h = t
        if self.area == "screen":
            text = f"{f.name}   {w} × {h}"
        elif self.area == "window":
            # the app's name as the snap zones show it ("com.mitchellh.ghostty" is "ghostty")
            name = self.windows[self.win_pick]["cls"].split(".")[-1].replace("-", " ")
            text = f"{name or 'window'}   {w} × {h}"
        else:
            text = f"{w} × {h}"
        v.size.set_label(text)
        v.size.set_visible(True)
        k = f.k
        cw = v.size.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        ch = v.size.measure(Gtk.Orientation.VERTICAL, -1)[1]
        lx, ly = x / k, y / k
        if self.area == "screen":
            px, py = 14, 14
        elif ly - ch - 8 >= 4:
            px, py = lx - 2 / k, ly - ch - 8
        else:
            px, py = lx + 8, ly + 8
        px = max(4, min(px, f.lw - cw - 4))
        v.fixed.move(v.size, px, py)

    # input ---------------------------------------------------------------------------
    def hit(self, f: Frame, x: float, y: float):
        """Selection mode, what a press here grabs: None (a new selection), "move", or edges (l, t, r, b)."""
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
        if self.area == "area":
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
        if not self.shown or v.frame is None:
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
        if not self.shown or self.area != "area" or v.frame is None:
            self.drag = None
            return
        f = v.frame
        h = self.hit(f, x, y)
        self.drag = {"f": f, "op": h, "x0": x * f.k, "y0": y * f.k, "moved": False,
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
        self.redraw(light=True)

    def drag_end(self, v: MonView) -> None:
        self.drag = None
        self.bar.remove_css_class("faded")
        if self.shown and v.frame is not None and self.area == "area":
            ptr = v.canvas.get_native().get_surface()
            seat = Gdk.Display.get_default().get_default_seat()
            ok, px, py, _m = ptr.get_device_position(seat.get_pointer()) if ptr and seat else (False, 0, 0, 0)
            if ok:
                v.set_cursor(self.cursor_for(self.hit(v.frame, px, py)))

    @staticmethod
    def latin(keyval: int, code: int) -> int:
        """The key as the letter shortcuts read it: as typed, or on a layout without Latin letters
        (Cyrillic, Greek...) the letter the first layout has on the same key, as GTK's own
        accelerators do. Keys that aren't letters (Escape, the arrows) are left as they are."""
        kv = Gdk.keyval_to_lower(keyval)
        if kv < 0x100:
            return kv
        ok, latin, *_ = Gdk.Display.get_default().translate_key(code, 0, 0)
        return Gdk.keyval_to_lower(latin) if ok and 0x20 < latin < 0x100 else kv

    def key(self, _c, keyval: int, code: int, state: Gdk.ModifierType) -> bool:
        if not self.shown:
            return False
        kv = self.latin(keyval, code)
        if kv == Gdk.KEY_Escape:
            self.close()
        elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            if self.area == "area" and self.target() is None:
                self.start_sel()             # nothing selected yet: a selection to start from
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
                w, h = max(2, min(f.pw - x, w + dx)), max(2, min(f.ph - y, h + dy))
            else:
                x, y = max(0, min(f.pw - w, x + dx)), max(0, min(f.ph - h, y + dy))
            self.sel = [f.name, x, y, w, h]
            self.redraw()
        else:
            return False
        return True

    def start_sel(self) -> None:
        """Selection mode from the keyboard alone: half the monitor under the pointer, in its middle,
        for the arrows to move (Ctrl: resize) and Enter to take."""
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
        for v in self.views.values():
            v.set_cursor(self.cursor_for(None) if area == "area" else "default")
        self.redraw()

    def set_kind(self, kind: str) -> None:
        self.kind = kind
        self.redraw()

    def toggle_gpu(self) -> None:
        save_setting("encoder", "cpu" if options(self.cfg)["gpu"] else "gpu")
        self.cfg = settings()
        self.can_hide = self.hides_pointer()
        self.redraw()

    def toggle_pointer(self) -> None:
        if self.kind == "rec" and not self.can_hide:
            return
        self.pointer[self.kind] = not self.pointer[self.kind]
        self.redraw()

    # capture -------------------------------------------------------------------------
    def capture(self) -> None:
        if not self.shown:
            return
        t = self.target()
        if not t:
            return
        f, x, y, w, h = t
        self.unmap()
        if self.kind == "rec":
            geom = None if self.area == "screen" else rec_geom(f, x, y, w, h)
            # the pointer can be left out only by a recorder that can: one further down the chain
            # (gpu-screen-recorder after wf-recorder) must show it too, as the toolbar said
            cursor = self.pointer["rec"] or not self.can_hide
            name = f.name
            self.rec.pending = True
            # the overlay has to be off the screen before the recorder's first frame
            GLib.timeout_add(150, lambda: (self.rec.start(name, geom, cursor), False)[1])
            return
        pix = f.pix_c if (self.pointer["shot"] and f.pix_c) else (f.pix or f.pix_c)
        threading.Thread(target=deliver_shot, args=(pix, f.pw, x, y, w, h), daemon=True).start()

    def instant(self, what: str) -> None:
        """Shift+Print / Super+Print: the monitor under the pointer, or the focused window, now. With
        the overlay open, from its frozen frames (the screen itself shows the overlay just then),
        and the overlay closes."""
        mons = [m for m in (hj("monitors") or []) if not m.get("disabled")]
        if not mons:
            return
        shown = self.shown and bool(self.frames)
        frames = self.frames if shown else [Frame(m, gdk_monitor(m["name"])) for m in mons]
        aw: dict = {}
        if what == "window":
            aw = hj("activewindow") or {}
            if not aw.get("address"):
                notify("No window focused")
                return
            name = next((m["name"] for m in mons if m.get("id") == aw.get("monitor")), None)
            f = next((f for f in frames if f.name == name), frames[0])
        else:
            cur = hj("cursorpos") or {}
            focused = next((m["name"] for m in mons if m.get("focused")), None)
            f = next((f for f in frames if f.contains(cur.get("x", 0), cur.get("y", 0))),
                     next((f for f in frames if f.name == focused), frames[0]))
        ptr = self.pointer["shot"]
        if shown:
            pix = f.pix_c if (ptr and f.pix_c) else (f.pix or f.pix_c)
        else:
            if not self.tools.get("grim"):
                notify("Screenshot failed", "grim is not installed: it takes the picture of the screen (package grim)",
                       urgency="critical")
                return
            if not grab([f], plain=not ptr, pointer=ptr):
                notify("Screenshot failed", "grim could not capture the screen", urgency="critical")
                return
            pix = f.pix_c or f.pix
        x, y, w, h = 0, 0, f.pw, f.ph
        if what == "window":
            (ax, ay), (aw_, ah) = aw.get("at", (0, 0)), aw.get("size", (0, 0))
            k = f.k
            x, y = max(0, round((ax - f.x) * k)), max(0, round((ay - f.y) * k))
            w, h = min(f.pw, round((ax + aw_ - f.x) * k)) - x, min(f.ph, round((ay + ah - f.y) * k)) - y
            if w < 2 or h < 2:
                return
        if shown:
            self.unmap()
        threading.Thread(target=deliver_shot, args=(pix, f.pw, x, y, w, h), daemon=True).start()

    # recording indicator: in the bar ----------------------------------------------------
    # It used to be a chip floating at the top right, over the close and maximize buttons of the
    # window there (and drawn into every full-screen recording). The bar's custom/rec module shows
    # it instead (config/hypr/scripts/rec.sh): REC_MARK says what to show, signal 10 says when.
    def rec_mark(self, state: str | None) -> None:
        """Write REC_MARK, or remove it, and tell the bar. Its first line ("rec"/"stopping" and the
        start, in epoch seconds) is the bar's; the second says which process records, for a snap
        started after this one died (adopt)."""
        try:
            if state is None:
                REC_MARK.unlink(missing_ok=True)
            else:
                tmp = REC_MARK.with_suffix(".tmp")
                tmp.write_text(f"{state} {self.rec_t0}\n{self.rec.mark()}\n")
                tmp.replace(REC_MARK)
        except OSError:
            pass
        self.bar_tell()

    def bar_tell(self) -> None:
        """Signal 10 to the bar (waybar re-runs custom/rec). Its PIDs are found once and checked
        each time, not looked up per second: a scan of /proc is a few ms; a comm read is not. With
        no waybar (another bar, or one restarting) the scan waits BAR_RESCAN before it looks again."""
        def waybar(pid: int) -> bool:
            try:
                with open(f"/proc/{pid}/comm") as f:
                    return f.read().rstrip("\n") == "waybar" and os.stat(f"/proc/{pid}").st_uid == os.getuid()
            except OSError:
                return False
        self.bar_pids = [p for p in self.bar_pids if waybar(p)]
        if not self.bar_pids and time.monotonic() >= self.bar_scan_t:
            self.bar_pids = [int(p) for p in os.listdir("/proc") if p.isdigit() and waybar(int(p))]
            if not self.bar_pids:
                self.bar_scan_t = time.monotonic() + BAR_RESCAN
        for pid in self.bar_pids:
            try:
                os.kill(pid, BAR_SIGNAL)
            except OSError:
                pass

    def chip_show(self, t0: int | None = None) -> None:
        """A recording began (t0: when, for one taken over from an earlier snap)."""
        self.rec_t0 = t0 or int(time.time())
        self.rec_shown = 0
        self.rec_mark("rec")
        if not self.chip_timer:
            self.chip_timer = GLib.timeout_add(250, self.chip_tick)

    def chip_tick(self) -> bool:
        if self.rec.proc is None:
            self.chip_timer = 0
            return False
        e = int(time.time()) - self.rec_t0
        if e != self.rec_shown:                  # the bar shows whole seconds: tell it when one turns
            self.rec_shown = e
            self.bar_tell()
        return True

    def chip_stopping(self) -> None:
        self.rec_mark("stopping")

    def chip_hide(self) -> None:
        if self.chip_timer:
            GLib.source_remove(self.chip_timer)
            self.chip_timer = 0
        self.rec_mark(None)

    def quit(self) -> None:  # noqa: D401
        for p in (RUN / "snap.pid", SOCK):
            try:
                p.unlink()
            except OSError:
                pass
        super().quit()


def big_blocks_back() -> None:
    """Every block of 1 MiB or more straight from the system and straight back to it when freed. A
    capture is a dozen 12 MB buffers (grim's pipe, the packed pixels, the textures' copies, the
    crop). glibc's allocator raises its mmap threshold each time such a block is freed, and from
    then on carves them from its heap, which goes back to the system only from its top: this
    resident process sat at 240 MB for good after one screenshot (105 before it). A fixed threshold
    turns that off; a malloc_trim after each capture did the same only for what was freed by then."""
    try:
        ctypes.CDLL(None).mallopt(M_MMAP_THRESHOLD, 1 << 20)
    except (OSError, AttributeError):          # not glibc
        pass


if __name__ == "__main__":
    big_blocks_back()
    sys.setswitchinterval(0.001)    # worker threads hand the interpreter back fast: drags draw at 240 Hz
    first = sys.argv[sys.argv.index("--do") + 1] if "--do" in sys.argv[:-1] else None
    Snap(first).run([])
