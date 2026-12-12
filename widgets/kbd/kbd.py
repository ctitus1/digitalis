#!/usr/bin/env python3
"""digitalis-kbd: drives the MSI MysticLight MS-1605 keyboard (USB 0db0:1605, 26 zones + W).

No Linux tool supports this controller yet (OpenRGB included), so this speaks its HID
protocol directly. Only two commands are ever sent, both used by MSI Center and by
OpenRGB's sibling drivers:

  02 01 <zone bitmask, 32 bytes LSB-first>        select zones
  02 02 01 00 00 00 00 0A 01 00 00 R G B 64 R G B  set the selected zones to a steady colour
  02 02 00 00 00 00 00 0A 01                       ... or dark (mode 0: off)

Bytes 3-4 of the colour command are a cycle duration in 1/100 s. At 0 a colour lands at once;
anything else turns every frame into a slow fade, which is what made the effects crawl.

Nothing is written to the keyboard's flash (no 0xA0 "save"), so every change is
volatile: a power cycle restores whatever was saved in Windows / firmware.

The layout was measured on this board (each zone lit in turn and filmed): one LED per zone, 12
across the top three rows (F-keys, numbers, QWERTY; zone 0 at Tab, zone 11 at the numpad's - and +)
and 14 across the bottom three (zone 12 at Caps / Shift / Ctrl, then A, S and D on their own, through
to the numpad Enter at 25). The space bar's strip sits on zones 16-17. W has no bit of its own: it
only takes a colour sent to every bit at once, which every zone shows too until its own colour lands
after it. So W moves only where that can't be seen: it follows the board while the board is one
colour, and otherwise holds its colour (taking the accent once a mode switch has landed).

Effects are layers, rendered in software and sent as frames (zones sharing a colour go in one
select+colour pair, and only what changed is sent). Any of them can be on at once:

  backgrounds, which fill the board and mix evenly with each other
  flow     swells of the accent rolling left to right, falling to near dark between passes
  solid    the mode's accent, steady
  breathe  the accent breathing
  rainbow  the hue wheel drifting across the board
  heat     CPU load per core across the board on the palette's sequential colormap

  on top, adding light in the accent; the background ducks
  under them while they are busy and comes back when they go quiet
  wave     an accent band sweeping left to right across both rows
  music    the spectrum (lows left, 32 bars blended across the zones), each column a bar two rows
           tall filling continuously from the bottom row into the top, at 60 fps; a kick on the
           beat; dark in silence
  keys     each key press sends a ripple out from where it was hit

  e.g. `kbd.py flow+music`; `off` (no layers) is dark. Toggled layers fade in and out (MIX_TIME).
  test     VOLATILE one-shot: light zone 0 in the accent for 2 s, then restore the theme

The start-up sequence (`digitalis bootseq`, at login and on Super+Ctrl+B) plays over all of them:
its loading bar fills the board left to right as the bar on screen fills (RUN/kbd-boot holds the
fraction, written by the sequence), stays full while "Ready" shows, and when the sequence's screen
goes away a quick accent wave wipes it: behind the wave, light, a beat of dark, then the board's
own effects fading in (BootOverlay).
Only the same two commands are sent.

Settings (state.json, set with `digitalis kbd brightness|speed N`): kbd_brightness 0-100 scales
every colour, kbd_speed 0-100 (50 = normal) the animated effects.

Key presses reach the daemon without reading the keyboard: while `keys` runs it adds non-consuming
Hyprland binds (bindni ... event, by keycode, whatever modifiers are held) for every key but Super:
letters, F-keys, the numpad, arrows, editing keys and modifiers. They post `custom>>kz:<part>` on Hyprland's
event socket. Only the patch of the keyboard is posted (two key rows by about two keys: 3-9 keys
each), never the key itself, and the binds are removed when the effect stops.

Idle costs nothing: a frame a second (sent only if it differs) whenever nothing moves: music in
silence (cava's frames standing still; cava's own output wakes the loop when sound comes), keys
with no ripple left (a key wakes it), a still layer. While the session is locked or every screen
is off the board holds the steady accent (as in perf mode): no cava, no key binds, nothing to
watch at 30-60 fps on an unattended laptop. The daemon ends with the Hyprland it was started for
(a logout), leaving the board on the steady accent; a controller that stalls or goes away is
waited for and reopened, never the end of it.

Key presses never ripple while the password prompt (widgets/auth) holds the keyboard: each would
light the patch of the key typed.

Signals: SIGUSR1 freeze on the steady theme (perf mode) · SIGUSR2 reload palette/effect · SIGTERM quit
"""
from __future__ import annotations

import argparse
import fcntl
import glob
import json
import math
import os
import select
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

VID, PID = 0x0DB0, 0x1605
ZONES = 26
REPORT_LEN = 64
HOME = Path.home()
CONF = Path(os.environ.get("XDG_CONFIG_HOME", HOME / ".config"))
PALETTE = CONF / "digitalis" / "current" / "palette.json"
STATE = CONF / "digitalis" / "state.json"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/: common
from common import env as _env  # noqa: E402

RUN = _env.runtime_dir()
REPO_PALETTE = Path(__file__).resolve().parents[2] / "palette" / "digitalis.toml"


def log(msg: str) -> None:
    print(f"{time.strftime('%H:%M:%S')} kbd: {msg}", file=sys.stderr, flush=True)


def HIDIOCSFEATURE(n: int) -> int:          # _IOC(_IOC_WRITE|_IOC_READ, 'H', 0x06, n)
    return (3 << 30) | (n << 16) | (ord("H") << 8) | 0x06


# ───────────────────────────────────────────────────────────── device
def find_device() -> str | None:
    for p in sorted(glob.glob("/dev/input/by-id/usb-MSI_MysticLight_MS-1605*-hidraw")):
        return p
    for ue in glob.glob("/sys/class/hidraw/hidraw*/device/uevent"):
        try:
            text = Path(ue).read_text()
        except OSError:
            continue
        if f"HID_ID=0003:{VID:08X}:{PID:08X}" in text:
            return "/dev/" + Path(ue).parts[4]
    return None


class Keyboard:
    def __init__(self, path: str, dry_run: bool = False):
        self.path, self.dry = path, dry_run
        self.fd = None if dry_run else os.open(path, os.O_RDWR | os.O_NONBLOCK)
        self.sent = 0
        self.w = None                       # W's colour: it only takes whole-board commands
        self.resync = False                 # reopened (replug, resume): the next frame goes out whole

    def _feature(self, payload: bytes) -> None:
        buf = bytearray(REPORT_LEN)
        buf[:len(payload)] = payload
        self.sent += 1
        if self.dry:
            return
        try:
            fcntl.ioctl(self.fd, HIDIOCSFEATURE(REPORT_LEN), bytes(buf))
        except OSError as e:
            if e.errno not in (19, 5):        # ENODEV / EIO: replugged or resumed
                raise
            self.reopen()
            fcntl.ioctl(self.fd, HIDIOCSFEATURE(REPORT_LEN), bytes(buf))

    def reopen(self, wait: float = 20.0) -> None:
        """The board went away (resume, replug): wait for it to come back, up to `wait` seconds (after
        a resume it can take a few), rather than end the daemon. What it shows is unknown now, so
        the next frame is sent whole (W included)."""
        try:
            os.close(self.fd)
        except OSError:
            pass
        end = time.monotonic() + wait
        while True:
            time.sleep(0.5)
            # only the board itself, found again by its id: its old hidraw number may now be another device's
            path = find_device()
            try:
                if path:
                    self.fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
                    self.path = path
                    break
            except OSError:
                pass
            if time.monotonic() > end:
                raise OSError(19, "keyboard gone")
        self.w, self.resync = None, True

    def select(self, zones) -> None:
        mask = 0
        for z in zones:
            mask |= 1 << z
        self._feature(bytes([0x02, 0x01]) + mask.to_bytes(32, "little"))

    def select_all(self) -> None:
        """Every bit: the 26 zones and W, which has no bit of its own."""
        self._feature(bytes([0x02, 0x01]) + b"\xff" * 32)

    def steady(self, rgb) -> None:
        r, g, b = (max(0, min(255, int(c))) for c in rgb)
        if r == g == b == 0:                # a steady black still glows faintly: mode 0 is off
            self._feature(bytes([0x02, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0A, 0x01]))
            return
        # duration 0: the colour lands at once (the effects animate in software)
        self._feature(bytes([0x02, 0x02, 0x01, 0x00, 0x00, 0x00, 0x00, 0x0A, 0x01, 0x00,
                             0x00, r, g, b, 0x64, r, g, b]))

    def frame(self, colors: list[tuple[int, int, int]], last: list | None, w=None) -> list:
        """Send only zones that changed, one select+steady pair per distinct colour. `w` is W's
        colour: setting it means a whole-board command, so that goes first and every zone takes it."""
        if w is not None and (last is None or w != self.w):
            self.select_all()
            self.steady(w)
            self.w, last = w, [tuple(w)] * len(colors)
        groups: dict[tuple, list[int]] = {}
        for z, c in enumerate(colors):
            if last is None or last[z] != c:
                groups.setdefault(c, []).append(z)
        for c, zs in groups.items():
            self.select(zs)
            self.steady(c)
        return list(colors)

    def close(self) -> None:
        if self.fd is not None:
            os.close(self.fd)


# ───────────────────────────────────────────────────────────── palette / layout
def hex3(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def load_mode() -> dict:
    for _attempt in range(3):
        try:
            pal = json.loads(PALETTE.read_text())
            break
        except ValueError:                  # caught mid-write: a moment later it is whole
            time.sleep(0.03)
        except OSError:
            pal = None
            break
    else:
        pal = None
    if not isinstance(pal, dict):
        import tomllib
        raw = tomllib.loads(REPO_PALETTE.read_text())
        pal = {"mode": raw["meta"]["default_mode"], "modes": raw["mode"]}
    try:
        mode = json.loads(STATE.read_text()).get("mode", pal["mode"])
    except (OSError, ValueError):
        mode = pal["mode"]
    return pal["modes"].get(mode) or next(iter(pal["modes"].values()))


BEDS = ("flow", "solid", "breathe", "rainbow", "heat")   # fill the board; several mix evenly
TOPS = ("wave", "music", "keys")                         # add light on top; the background ducks under them
EFFECTS = BEDS + TOPS
ALIASES = {"theme": "solid", "pulse": "breathe", "audio": "music", "default": "flow", "stock": "flow", "cpu": "heat"}
FPS = {"keys": 30, "music": 60, "wave": 30, "breathe": 30, "flow": 30, "rainbow": 15, "heat": 2, "solid": 1}
BARS = 32           # cava's spectrum bars, lows to highs; each zone averages the ones under its own width
MIX_TIME = 0.4      # s: a layer fades in or out over this when toggled
FADE_RATE = 2.5     # 1/s: the wallpaper's own crossfade (widgets/wall), so the board and the screen move as one


def parse(spec: str) -> list[str]:
    """'flow+music' (or one name; 'off' or '' for none) -> its layers, in drawing order."""
    names = {ALIASES.get(n, n) for n in spec.replace(",", "+").replace(" ", "+").lower().split("+") if n}
    return [n for n in EFFECTS if n in names]


def settings() -> dict:
    try:
        st = json.loads(STATE.read_text())
    except (OSError, ValueError):
        st = {}
    return {"brightness": max(0, min(100, int(st.get("kbd_brightness", 100)))),
            "speed": max(0, min(100, int(st.get("kbd_speed", 50))))}


# ───────────────────────────────────────────────────────────── layout (measured on this board)
# Positions in key widths from the board's left edge (x) and from the F-key row (y). Each zone's
# position is the middle of the keys its LED lights most:
#   0 ` Tab · 1 Esc F1 F2 1 2 Q · 2 F3 F4 3 4 E · 3 F5 F6 5 6 R T · 4 F7 F8 7 8 Y U · 5 F9 F10 9 0 I O
#   6 F11 F12 ScrLk - = P [ · 7 Ins Del Bksp ] \ · 8 NumLk KP7 · 9 PrtSc Home KP/ KP8 · 10 KP* KP9
#   11 End KP- KP+ · 12 Caps LShift LCtrl · 13 A · 14 S Z Win LAlt · 15 D X · 16 F C V space(left)
#   17 G H B N space · 18 J K M , AltGr · 19 L ; . / \(ISO) Copilot · 20 ' RShift Fn Left
#   21 Enter Up Down · 22 KP4 KP1 Right KP0 · 23 KP5 KP2 · 24 KP6 KP3 · 25 KP. KPEnter
ZONE_POS = (
    (0.1, 1.3), (1.3, 0.6), (3.7, 0.7), (5.7, 0.9), (7.9, 0.9), (10.0, 0.9),
    (12.2, 0.8), (14.5, 0.9), (16.1, 1.3), (16.9, 0.7), (18.2, 1.3), (18.9, 1.1),
    (0.3, 3.4), (1.7, 2.9), (2.7, 4.2), (3.7, 3.4), (5.2, 3.9), (7.3, 3.9), (9.5, 3.7),
    (11.6, 3.9), (13.4, 4.2), (15.0, 3.9), (16.6, 4.2), (17.3, 3.4), (18.4, 3.4), (19.0, 4.7),
)
WIDTH = 19.0
ZONE_X = [x / WIDTH for x, _ in ZONE_POS]                  # 0..1 across the board
TOP = [z < 12 for z in range(ZONES)]                        # the LED row: top three key rows or bottom three

# every key `keys` binds: name:evdev code. Bound by keycode, so Num Lock, Shift and the layout don't
# change what a key is. The Super key is left out: a bind on it would get in the way of tapping Super
# for the launcher.
KEY_CODES = """
grave:41 1:2 Esc:1 F1:59 F2:60 2:3 3:4 F3:61 F4:62 4:5 5:6 F5:63 F6:64 6:7 7:8 F7:65 F8:66 8:9 9:10
F9:67 F10:68 0:11 minus:12 ScrLk:70 F11:87 F12:88 equal:13 Ins:110 Del:111 BackSpace:14 NumLk:69
KP7:71 KP8:72 KPslash:98 PrtSc:99 Home:102 PgUp:104 KPstar:55 KP9:73 KPminus:74 KPplus:78 End:107
PgDn:109 Tab:15 q:16 w:17 e:18 r:19 t:20 y:21 u:22 i:23 o:24 p:25 bracketleft:26 bracketright:27
backslash:43 LShift:42 Caps:58 a:30 s:31 d:32 f:33 g:34 h:35 j:36 k:37 l:38 semicolon:39
apostrophe:40 Return:28 KP5:76 KP2:80 KP6:77 KP3:81 z:44 LAlt:56 x:45 c:46 v:47 b:48 n:49
m:50 AltGr:100 comma:51 period:52 less:86 slash:53 RShift:54 Up:103 KP4:75 KP1:79 KP0:82 LCtrl:29
space:57 RCtrl:97 Left:105 Down:108 Right:106 KPdot:83 KPenter:96
"""
KEY_CODE = {n: int(c) for n, c in (k.split(":") for k in KEY_CODES.split())}

# where each key really is: its centre in the 1920x1080 frames of the mapping video, in pixels
# (docs/keyboard/tools/key-centres.py). About 95 px to a key, the same across and down.
KEY_CENTRES = {
    302: "Esc:100 F1:185 F2:272 F3:360 F4:447 F5:535 F6:622 F7:708 F8:795 F9:880 F10:965 F11:1050 "
         "F12:1135 ScrLk:1212 Ins:1296 Del:1380 PrtSc:1468 Home:1560 End:1652 Power:1738",
    378: "grave:88 1:175 2:268 3:362 4:457 5:555 6:652 7:748 8:843 9:937 0:1030 minus:1123 equal:1215 "
         "BackSpace:1350 NumLk:1472 KPslash:1564 KPstar:1655 KPminus:1745",
    473: "Tab:108 q:215 w:312 e:408 r:506 t:604 y:702 u:798 i:890 o:985 p:1077 bracketleft:1172 "
         "bracketright:1265 backslash:1370 KP7:1478 KP8:1570 KP9:1660",
    520: "KPplus:1755",                                   # the tall +, beside 9 and 6
    570: "Caps:115 a:237 s:333 d:432 f:530 g:628 h:725 j:822 k:916 l:1010 semicolon:1103 apostrophe:1195 "
         "Return:1340 KP4:1483 KP5:1575 KP6:1667",
    668: "LShift:120 z:282 x:378 c:478 v:577 b:677 n:773 m:870 comma:963 period:1058 slash:1153 RShift:1272 "
         "Up:1390 KP1:1487 KP2:1580 KP3:1673",
    715: "KPenter:1770",
    765: "LCtrl:130 Win:278 LAlt:376 SpaceL:520 Space:672 SpaceR:830 AltGr:960 less:1045 Copilot:1125 Fn:1210 "
         "Left:1300 Down:1395 Right:1490 KP0:1587 KPdot:1680",
}
CENTRE = {k.split(":")[0]: (int(k.split(":")[1]), y) for y, row in KEY_CENTRES.items() for k in row.split()}
# keys without a cap of their own: PgUp/PgDn are Fn+Home/End here, the Copilot key sends RCtrl's
# code, and the light strip under the space bar is three LEDs' worth
CENTRE_OF = {"space": "Space", "PgUp": "Home", "PgDn": "End", "RCtrl": "Copilot",
             "stripL": "SpaceL", "stripM": "Space", "stripR": "SpaceR"}


def key_at(name: str) -> tuple[float, float]:
    """A key's position in key widths (x across, y down)."""
    x, y = CENTRE[CENTRE_OF.get(name, name)]
    return x / 95.0, y / 95.0


# the keys each zone's LED lights (docs/keyboard/layout.json): a ripple is drawn on the keys and
# each LED shows the keys it lights, so the light follows the keys, not the LEDs' two rows
ZONE_KEYS = (
    ("grave", "Tab"), ("Esc", "F1", "F2", "1", "2", "q"), ("F3", "F4", "3", "4", "e"),
    ("F5", "F6", "5", "6", "r", "t"), ("F7", "F8", "7", "8", "y", "u"), ("F9", "F10", "9", "0", "i", "o"),
    ("F11", "F12", "ScrLk", "minus", "equal", "p", "bracketleft"),
    ("Ins", "Del", "BackSpace", "bracketright", "backslash"), ("NumLk", "KP7"),
    ("PrtSc", "Home", "KPslash", "KP8"), ("KPstar", "KP9"), ("End", "KPminus", "KPplus"),
    ("Caps", "LShift"), ("a",), ("s", "z", "Win", "LAlt"), ("d", "x"), ("f", "c", "v", "stripL"),
    ("g", "h", "b", "n", "stripM", "stripR"), ("j", "k", "m", "comma", "AltGr"),
    ("l", "semicolon", "period", "slash", "less", "Copilot"), ("apostrophe", "RShift", "Fn", "Left"),
    ("Return", "Up", "Down"), ("KP4", "KP1", "Right", "KP0"), ("KP5", "KP2"), ("KP6", "KP3"),
    ("KPdot", "KPenter"),
)
ZONE_KEY_POS = [[key_at(k) for k in ks] for ks in ZONE_KEYS]


def _patches() -> tuple[dict, dict]:
    """What a key press is reported as: its patch, never the key. Bands of two key rows (F-keys and
    numbers · QWERTY and home · the bottom two) cut into columns about two keys wide; a patch of
    fewer than 3 keys joins its neighbour. 3-9 keys each. Each patch's middle is where its ripple
    starts: K's patch (I O K L) sits between the LED rows, numpad +'s (9 6 +) between 9 and 6."""
    cells: dict = {}
    for name in KEY_CODE:
        x, y = CENTRE[CENTRE_OF.get(name, name)]
        cells.setdefault((0 if y < 420 else 1 if y < 620 else 2, int((x - 60) // 200)), []).append(name)
    while small := next((k for k in sorted(cells) if len(cells[k]) < 3), None):
        near = min((k for k in cells if k[0] == small[0] and k != small), key=lambda k: abs(k[1] - small[1]))
        cells[near] += cells.pop(small)
    part = {n: f"p{b}{c}" for (b, c), ns in cells.items() for n in ns}
    pos = {f"p{b}{c}": (sum(key_at(n)[0] for n in ns) / len(ns), sum(key_at(n)[1] for n in ns) / len(ns))
           for (b, c), ns in cells.items()}
    return part, pos


_PART, PART_POS = _patches()
KEY_PART = {KEY_CODE[n]: p for n, p in _PART.items()}       # evdev code -> patch


def _spectrum_weights() -> list[list[tuple[int, float]]]:
    """For each zone, the bars it shows and how much of each: a triangle centred on the zone and
    reaching its row neighbours, so a bar between two zones lights both, in proportion (no zone
    picks one bar and jumps when the music moves to the next)."""
    out = []
    for z in range(ZONES):
        row = [i for i in range(ZONES) if TOP[i] == TOP[z]]
        xs = sorted(ZONE_X[i] for i in row)
        k = xs.index(ZONE_X[z])
        left = xs[k] - xs[k - 1] if k > 0 else xs[k + 1] - xs[k]
        right = xs[k + 1] - xs[k] if k + 1 < len(xs) else left
        c, w = ZONE_X[z] * (BARS - 1), max(1.0, max(left, right) * (BARS - 1))
        ws = [(i, 1 - abs(i - c) / w) for i in range(BARS) if abs(i - c) < w]
        tot = sum(v for _, v in ws)
        out.append([(i, v / tot) for i, v in ws])
    return out


SPECTRUM_W = _spectrum_weights()


def hypr_sock(name: str) -> Path:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    return Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / name


def hyprctl_batch(cmds: list[str]) -> None:
    if not cmds or not os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        return
    try:
        subprocess.run(["hyprctl", "--batch", " ; ".join(cmds)], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.SubprocessError) as e:     # a stalled Hyprland (a reload): next time
        log(f"hyprctl: {e!r}")


def hypr_json(what: str, timeout: float = 0.5):
    """One JSON request on Hyprland's socket: the answer, or None when it gave none in time.
    Raises ConnectionRefusedError / FileNotFoundError when there is no Hyprland there at all (and
    OSError when the socket can't be reached for another reason)."""
    end = time.monotonic() + timeout
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        s.connect(str(hypr_sock(".socket.sock")))
        try:
            s.sendall(f"j/{what}".encode())
            buf = b""
            while True:
                s.settimeout(max(0.01, end - time.monotonic()))
                chunk = s.recv(65536)
                if not chunk:
                    break
                buf += chunk
            return json.loads(buf)
        except (OSError, ValueError):
            return None


def locked() -> bool:
    """The session is locked: `digitalis lock` is running (its pid file names a live one)."""
    try:
        pid = int((RUN / "lock.pid").read_text())
        return b"lock" in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return False


def asking_password() -> bool:
    """The password prompt (widgets/auth) holds the keyboard: its process has a holder file in
    RUN/modal.d (widgets/common/modal.py), named by its pid."""
    try:
        auth = (RUN / "auth.pid").read_text().strip()
        return any(f.name.split(".")[0] == auth for f in (RUN / "modal.d").iterdir())
    except OSError:
        return False


class Session:
    """Is anybody there to see the board? Asked once a second: `dark` while the session is locked
    or every screen is off, `gone` once the Hyprland we were started for has ended (its socket
    refused us three times running). Outside Hyprland (a test from a TTY) never either."""

    def __init__(self) -> None:
        self.dark = self.gone = False
        self.at = 0.0
        self.refused = 0
        self.inside = bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))

    def look(self, now: float) -> None:
        if not self.inside or now - self.at < 1.0:
            return
        self.at = now
        try:
            mons = hypr_json("monitors")
            self.refused = 0
        except (ConnectionRefusedError, FileNotFoundError):     # nobody there: not a slow answer
            self.refused += 1
            self.gone = self.refused >= 3
            return
        except OSError:
            return                                              # can't tell: as it was
        off = isinstance(mons, list) and bool(mons) and all(not m.get("dpmsStatus", True) for m in mons)
        self.dark = off or locked()


class KeyBinds:
    """The non-consuming binds behind `keys`: added while it runs, removed after (and re-added when
    Hyprland reloads its config, which drops binds added at runtime)."""

    def __init__(self):
        self.on = False

    def cmds(self, add: bool) -> list[str]:
        out = []
        for key, part in KEY_PART.items():
            # i: whatever modifiers are held (Ctrl+C ripples too); n: the key still reaches the window;
            # u: in every submap (a menu holding the keyboard puts Hyprland in `modal`: typing there ripples too)
            out.append(f"keyword bindniu , code:{key + 8}, event, kz:{part}" if add else f"keyword unbind , code:{key + 8}")
        return out

    def set(self, on: bool, force: bool = False) -> None:
        if on == self.on and not force:
            return
        if on and self.on:                  # re-adding over live binds would double them
            hyprctl_batch(self.cmds(False))
        hyprctl_batch(self.cmds(on))
        self.on = on


def listen_hypr(on_part, on_reload) -> None:
    """Hyprland's event socket, on a thread: key parts (custom>>kz:..) and config reloads."""
    def loop():
        while True:
            try:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.connect(str(hypr_sock(".socket2.sock")))
                    buf = b""
                    while chunk := s.recv(4096):
                        buf += chunk
                        *lines, buf = buf.split(b"\n")
                        for ln in lines:
                            if ln.startswith(b"custom>>kz:"):
                                on_part(ln[11:].decode(errors="ignore"))
                            elif ln.startswith(b"configreloaded>>"):
                                on_reload()
            except OSError:
                pass
            time.sleep(2)
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        threading.Thread(target=loop, daemon=True).start()


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return round(r * 255), round(g * 255), round(b * 255)


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=False))


def scale_f(c, k):
    return tuple(v * k for v in c)


def mix3(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b, strict=False))


def cmap_at(cmap: list, t: float):
    x = max(0.0, min(1.0, t)) * (len(cmap) - 1)
    i = int(x)
    return lerp(cmap[i], cmap[min(i + 1, len(cmap) - 1)], x - i)


# ───────────────────────────────────────────────────────────── effects
def screen(a, b):
    """Light on light: the brightness screens (1 - (1-a)(1-b), on each colour's peak channel) and the
    colour is that of the two lights added. Two of the same hue stay that hue, whatever their
    levels; two different ones mix as light does (red and green make yellow). Never darker, never
    past full. Screened channel by channel, the accent over itself went yellow: orange is near full
    in red already, so green climbed further (241,123,0 came out 254,187,0, 30.6 to 44 degrees), and
    the start-up wave's front, a key's ripple over the music and a wave over flow all flashed it."""
    total = tuple(x + y for x, y in zip(a, b, strict=False))
    top = max(total)
    if top <= 0:
        return (0.0, 0.0, 0.0)
    pa, pb = max(a), max(b)
    peak = pa + pb - pa * pb / 255
    return tuple(v * peak / top for v in total)


BOOT_FILE = RUN / "kbd-boot"              # the start-up sequence's progress: "0.42", then "done"
BOOT_STALE = 8.0                           # s without a word from the sequence: it has gone, so has the bar
BOOT_HOLD = 0.0                            # s between the screen going and the wave (it goes as it does)
BOOT_BAR = 0.75                            # the loading bar's level: the front of the wave is the accent at full, so it reads
BOOT_WAVE = 0.25                           # s the clearing wave takes to cross the board, at a steady pace
# behind the wave, as a distance behind its front (board widths: the board is 0..1, the head runs
# 1.35), so a quicker swipe keeps the same trail: the band's light dies away smoothly, and the
# board's own light fades in under it, slowly, from a little further back. The two overlap, so the
# trail blends: light, a soft dim stretch, then the pattern
BOOT_SPEED = 1.35 / BOOT_WAVE              # board widths a second
BOOT_TAIL = 0.15                           # the light's e-folding length behind the front
BOOT_GAP = 0.25                            # where the board's own light starts to come back
BOOT_FADE = 1.60                           # over how far it comes all the way back (eased both ends)


class BootOverlay:
    """The start-up sequence on the keyboard: a bar that fills as the one on screen does, then a
    quick wave that clears it. Read from BOOT_FILE each frame while it lasts (a stat and a few
    bytes); the file is the sequence's, and is removed here once the wave has passed."""

    def __init__(self):
        self.shown = 0.0                   # the bar as drawn, easing toward the sequence's fraction
        self.done_at: float | None = None
        self.seen: tuple | None = None     # (mtime, size) of the file last read
        self.goal = 0.0
        self.active = False

    def poll(self, now: float) -> None:
        try:
            st = BOOT_FILE.stat()
        except OSError:
            if self.done_at is None:
                self.active = False
            return
        if time.time() - st.st_mtime > BOOT_STALE and self.done_at is None:
            self.active = False            # left behind by a sequence that never finished
            return
        key = (st.st_mtime_ns, st.st_size)
        if key != self.seen:
            self.seen = key
            try:
                text = BOOT_FILE.read_text().strip()
            except OSError:
                return
            if not self.active:            # a new run: from an empty bar
                self.active, self.shown, self.done_at = True, 0.0, None
            if text == "done":
                self.goal = 1.0
                if self.done_at is None:
                    self.done_at = now
            else:
                try:
                    self.goal = min(1.0, max(0.0, float(text)))
                except ValueError:
                    pass

    def frame(self, under: list, accent, now: float, dt: float) -> list:
        """The board with the overlay on: `under` is what the effects would show."""
        self.shown += (self.goal - self.shown) * (1 - math.exp(-dt * 18.0))
        if self.done_at is not None and self.goal >= 1.0:
            self.shown = max(self.shown, 0.999) if now - self.done_at > 0.1 else self.shown
        bar = []
        for x in ZONE_X:                   # lit up to the bar's end, the edge zone partly
            lit = min(1.0, max(0.0, (self.shown * 1.06 - x) / 0.06))
            bar.append(scale_f(accent, BOOT_BAR * round(lit * 12) / 12))
        if self.done_at is None or now - self.done_at < BOOT_HOLD:
            return bar
        # the wave: its head crosses from just off the left to just off the right at a steady pace
        # (so what trails it keeps its width: light, dark, pattern), a band brighter than the bar. Ahead of it the full bar. Behind
        # it each LED, timed from when the head passed it: the band's light dies away (BOOT_TAIL), a
        # beat of dark (BOOT_GAP), then what the board's own effects show there (`under`, live)
        # fades in (BOOT_FADE). So the swipe trails light, then dark, then the pattern; no LED snaps.
        since = now - self.done_at - BOOT_HOLD
        if since >= BOOT_WAVE + (BOOT_GAP + BOOT_FADE) / BOOT_SPEED:
            self.finish()
            return under
        u = min(1.0, since / BOOT_WAVE)
        head = -0.15 + 1.35 * u
        band = scale_f(accent, 255 / max(1.0, max(accent)))  # the front: the accent at full, its hue kept
        out = []
        for x, b, c in zip(ZONE_X, bar, under, strict=False):
            d = x - head
            if d > 0:                                       # not reached yet: the bar, lit by the coming front
                e = max(0.0, 1 - d / 0.08)
                out.append(mix3(b, band, round(e * 10) / 10))
                continue
            behind = since * BOOT_SPEED - (x + 0.15)        # how far the front has gone past this LED
            light = math.exp(-behind / BOOT_TAIL)
            f = min(1.0, max(0.0, (behind - BOOT_GAP) / BOOT_FADE))
            f = f * f * (3 - 2 * f)                         # smoothstep: eases in and out
            out.append(screen(scale_f(c, round(f * 32) / 32), scale_f(band, round(light * 32) / 32)))
        return out

    def finish(self) -> None:
        self.active, self.done_at = False, None
        try:
            if self.seen and (BOOT_FILE.stat().st_mtime_ns, BOOT_FILE.stat().st_size) == self.seen:
                BOOT_FILE.unlink()         # ours to clear once played; a newer run is left alone
        except OSError:
            pass


class Effects:
    """The layers that are on, mixed into one frame. Backgrounds (BEDS) fill the board and mix
    evenly (two of them meet halfway rather than adding up to white); the layers on top (TOPS) add
    light over them in the accent, brighter where they are stronger. While a top layer is busy (music
    playing, typing) the background ducks so it reads, and comes back when it goes quiet. Toggling
    a layer fades it in or out (MIX_TIME), and a new palette glides in at the wallpaper's rate."""

    def __init__(self, spec: str):
        self.want = parse(spec)
        self.mix = {n: 1.0 for n in self.want}             # each layer's level, easing toward on/off
        self.frozen = False
        self.dark = False                                   # nobody to see it: locked, or the screens off
        self.audio_proc = None
        self.audio_buf = b""
        self.audio_line = b""                               # cava's newest frame as written
        self.audio_moved = 0.0                              # and when it last differed from the one before
        self.audio_seen = 0.0                               # when a frame last came
        self.audio_retry = 0.0                              # when a cava that died may be started again
        self.audio = [0.0] * BARS
        self.height = [0.0] * ZONES                         # music: each column's bar, eased like a meter
        self.zmean = [0.0] * ZONES                          # music: each column's running level and spread
        self.zvar = [0.0] * ZONES
        self.bass_avg = 0.0
        self.kick = 0.0
        self.duck = 0.0
        self.ripples: list[list[float]] = []                # [x, y, born], in effect time
        self.boot = BootOverlay()                           # the start-up sequence's bar and wave
        self.t = 0.0
        self.mix_t = time.monotonic()
        self.lock = threading.Lock()
        self.reload()

    # ── state
    def set_layers(self, names: list[str]) -> None:
        self.want = list(names)
        self.mix_t = time.monotonic()

    def live(self) -> list[str]:
        """What is drawn: perf mode stills everything to the accent (or keeps it dark), and so
        does a session nobody can see (locked, the screens off)."""
        return (["solid"] if self.want else []) if self.frozen or self.dark else self.want

    def label(self) -> str:
        return "+".join(self.want) or "off"

    def reload(self) -> None:
        """Re-read palette and settings. A new palette is not jumped to: colours glide there at the
        wallpaper's rate, from the moment the signal came (the wallpaper gets it at the same time)."""
        m = load_mode()
        self.drift = bool(m.get("drift"))                   # IRIDIUM: the accent never stays put
        self.goal = {"accent": hex3(m["primary"]), "deep": hex3(m["a6"]), "cmap": [hex3(c) for c in m["cmap"]]}
        if not hasattr(self, "accent"):                      # first load: start there
            self.accent, self.deep, self.cmap = self.goal["accent"], self.goal["deep"], list(self.goal["cmap"])
        self.fade_t = time.monotonic()
        self.fading = (self.accent, self.deep, self.cmap) != (self.goal["accent"], self.goal["deep"], self.goal["cmap"])
        st = settings()
        # perceived brightness: the LEDs are linear, eyes are not
        self.bright = (st["brightness"] / 100) ** 1.8
        self.speed = 2 ** ((st["speed"] - 50) / 25)          # 0.25x .. 4x

    def step_fade(self, now: float) -> None:
        if not self.fading:
            return
        k = 1 - math.exp(-max(0.0, now - self.fade_t) * FADE_RATE)
        self.fade_t = now
        near = True

        def glide(c, g):
            nonlocal near
            out = tuple(a + (b - a) * k for a, b in zip(c, g, strict=False))
            near = near and max(abs(a - b) for a, b in zip(out, g, strict=False)) < 1.5
            return out
        self.accent = glide(self.accent, self.goal["accent"])
        self.deep = glide(self.deep, self.goal["deep"])
        self.cmap = [glide(c, g) for c, g in zip(self.cmap, self.goal["cmap"], strict=False)]
        if near or len(self.cmap) != len(self.goal["cmap"]):
            self.accent, self.deep, self.cmap = self.goal["accent"], self.goal["deep"], list(self.goal["cmap"])
            self.fading = False

    def step_mix(self, now: float) -> None:
        step = max(0.0, now - self.mix_t) / MIX_TIME
        self.mix_t = now
        live = self.live()
        for n in set(live) | set(self.mix):
            v = self.mix.get(n, 0.0)
            v = min(1.0, v + step) if n in live else max(0.0, v - step)
            if v > 0:
                self.mix[n] = v
            else:
                self.mix.pop(n, None)
        if "music" not in self.mix and self.audio_proc:
            self.stop_audio()

    def mixing(self) -> bool:
        live = self.live()
        return any((n in live) != (v >= 1.0) for n, v in self.mix.items()) or any(n not in self.mix for n in live)

    def busy(self) -> bool:
        """Anything still changing? Otherwise a frame a second (and only sent when it differs)."""
        return self.boot.active or self.fading or self.mixing() or self.duck > 0.01 or any(self.moving(n) for n in self.mix)

    def moving(self, n: str) -> bool:
        """Is this layer animating now? Music only while cava's frames change (and its bars settle
        after), keys only while a ripple is out; the rest always, at their own rate."""
        if FPS[n] <= 1:
            return False
        if n == "music":
            return time.monotonic() - self.audio_moved < 0.5 or max(self.height) > 0.004 or self.kick > 0.004
        if n == "keys":
            with self.lock:
                return bool(self.ripples)
        return True

    def audio_fd(self) -> int | None:
        """cava's output, for the main loop to wake on while it sleeps (music in silence)."""
        return self.audio_proc.stdout.fileno() if self.audio_proc else None

    def fps(self) -> float:
        rates = [FPS[n] for n in self.mix]
        top = max(rates, default=1)
        if self.boot.active:                         # the start-up wave crosses in a quarter second: every frame counts
            return max(60, top)
        return max(30, top) if (self.fading or self.mixing()) else top     # a fade never slows music down

    def press(self, part: str) -> None:
        """A key went down in this patch of the keyboard: start a ripple there."""
        pos = PART_POS.get(part)
        if pos:
            with self.lock:
                self.ripples = [r for r in self.ripples if self.t - r[2] < 1.4][-12:] + [[*pos, self.t]]

    # ── the frame
    def colors(self, t: float, dt: float = 0.05) -> list:
        now = time.monotonic()
        self.step_fade(now)
        self.step_mix(now)
        T, DT = t * self.speed, dt * self.speed
        self.t = T
        beds = [(n, self.mix[n]) for n in BEDS if n in self.mix]
        tops = [(n, self.mix[n]) for n in TOPS if n in self.mix]
        # backgrounds: an even mix (alone, one fades in from dark)
        bed = [(0.0, 0.0, 0.0)] * ZONES
        if beds:
            acc = [[0.0, 0.0, 0.0] for _ in range(ZONES)]
            for n, m in beds:
                for z, c in enumerate(self.layer(n, T, DT)):
                    for i in range(3):
                        acc[z][i] += c[i] * m
            div = max(1.0, sum(m for _, m in beds))
            bed = [tuple(v / div for v in a) for a in acc]
        else:                                               # no background: what each top layer keeps lit alone
            floor = max((self.alone_floor(n, m) for n, m in tops), default=(0.0, 0.0, 0.0), key=sum)
            bed = [floor] * ZONES
        top = [(0.0, 0.0, 0.0)] * ZONES
        for n, m in tops:
            top = [screen(a, scale_f(c, m)) for a, c in zip(top, self.layer(n, T, DT), strict=False)]
        # ducking: the background steps back while the top layers are lit (quick down, slow back)
        act = min(1.0, 3.0 * sum(max(c) for c in top) / (255 * ZONES)) if beds else 0.0
        rate = 14.0 if act > self.duck else 1.6
        self.duck += (act - self.duck) * (1 - math.exp(-max(0.0, dt) * rate))
        gain = round((1 - 0.72 * self.duck) * 16) / 16
        out = [screen(scale_f(b, gain), c) for b, c in zip(bed, top, strict=False)]
        self.boot.poll(now)
        if self.boot.active and not self.frozen:
            out = self.boot.frame(out, self.accent, now, dt)
        k = self.bright
        return [tuple(min(255, int(round(v * k))) for v in c) for c in out]

    def w_color(self, colors: list):
        """W's colour. It has no bit of its own and only takes whole-board commands, and every zone
        shows that colour too until the frame's own colours land after it: a few milliseconds, but
        the accent at full over a dim board reads as the whole keyboard flashing. So W moves only
        where that can't be seen: while the board is one colour (only uniform layers, or for the
        moment: music+keys at rest, music in silence) it takes that colour, at no cost to the zones;
        over anything busier it holds, and takes the accent once a mode switch's fade has landed
        (one blink, as the board changes colour anyway). Never while the accent glides (IRIDIUM):
        each pause in the glide let the fade land, and the board flashed every second or so."""
        if self.boot.active:
            return None
        if all(n in ("solid", "breathe") for n in self.mix) or all(c == colors[0] for c in colors):
            return colors[0]
        if self.fading or self.mixing() or self.drift:
            return None
        return tuple(min(255, round(v * self.bright)) for v in self.accent)

    def alone_floor(self, n: str, m: float):
        """With no background on, the dim glow a top layer keeps (music keeps none: dark in silence)."""
        return scale_f(self.deep, {"keys": 0.15, "wave": 0.12}.get(n, 0.0) * m)

    def layer(self, n: str, t: float, dt: float) -> list:
        """One layer's light per zone (black = none)."""
        if n == "solid":
            return [self.accent] * ZONES
        if n == "breathe":
            k = 0.04 + 0.96 * (0.5 - 0.5 * math.cos(t * 2 * math.pi / 3.6)) ** 1.4
            return [scale_f(self.accent, round(k * 32) / 32)] * ZONES
        if n == "flow":
            # swells of the accent rolling left to right (the top row a little ahead), a slower one
            # under them so no two passes match; the troughs fall to near dark, so each pass reads
            floor = scale_f(self.deep, 0.08)
            out = []
            for x, top in zip(ZONE_X, TOP, strict=False):
                a = 0.5 + 0.5 * math.sin(2 * math.pi * (x * 1.0 - t / 5.0) + (0.6 if top else 0.0))
                b = 0.5 + 0.5 * math.sin(2 * math.pi * (x * 0.5 - t / 8.0))
                e = min(1.0, 1.25 * max(0.0, (0.7 * a + 0.3 * b - 0.25) / 0.75) ** 1.8)   # crests at full
                out.append(mix3(floor, self.accent, round(e * 14) / 14))
            return out
        if n == "rainbow":
            return [hsv(round(((x * 0.85 + (0.04 if top else 0) + t * 0.1) % 1.0) * 48) / 48)
                    for x, top in zip(ZONE_X, TOP, strict=False)]
        if n == "heat":
            loads = self._cpu_loads()
            return [cmap_at(self.cmap, round(loads[int(x * (len(loads) - 1) + 0.5)] * 8) / 8) for x in ZONE_X]
        if n == "wave":
            head = (t / 1.8) % 1.5 - 0.25                    # a sweep every 1.8 s, a beat off-board
            out = []
            for x in ZONE_X:
                d = x - head
                e = max(0.0, 1 - abs(d) / 0.1) if d > 0 else math.exp(d / 0.1)   # sharp front, soft tail
                out.append(scale_f(self.accent, round(e * 10) / 10))
            return out
        if n == "keys":
            with self.lock:
                self.ripples = [r for r in self.ripples if t - r[2] < 1.4]
                rip = list(self.ripples)
            out = []
            for keys in ZONE_KEY_POS:
                # the ripple on the keys (a hit where the patch is, and a ring spreading from it at
                # 8 keys a second, measured on the board), and each LED as bright as the keys it
                # lights: its brightest key, softened by the rest. A press between the LED rows
                # lights both at once; simulated against the old LED-row model in the commit.
                best = tot = 0.0
                for (kx, ky) in keys:
                    f = 0.0
                    for (px, py, born) in rip:
                        age = t - born
                        d = math.hypot(kx - px, ky - py)
                        f = max(f, math.exp(-d * d) * math.exp(-age * 3.5),
                                math.exp(-((d - age * 8.0) / 1.1) ** 2) * max(0.0, 1 - age / 1.3) * 0.85)
                    best, tot = max(best, f), tot + f
                v = 0.65 * best + 0.35 * tot / len(keys)
                out.append(scale_f(self.accent, round(min(1.0, v) * 12) / 12))
            return out
        if n == "music":
            self._read_audio()
            lows = sum(self.audio[:4]) / 4
            if lows - self.bass_avg > 0.22 and lows > 0.35:
                self.kick = 1.0
            self.bass_avg += (lows - self.bass_avg) * 0.15
            self.kick *= math.exp(-dt * 7.0)
            # each column against its own last few seconds (running level and spread): the bar
            # shows how far above its usual this moment is, not how loud the band is, so a loud
            # band isn't always lit nor a quiet one always dark, whatever the mix. Tuned on real
            # songs: the bottom row lit ~2/3 of the time, the top on the peaks; true quiet is dark.
            al = 1 - math.exp(-dt / 2.5)
            rise, fall = 1 - math.exp(-dt / 0.02), 1 - math.exp(-dt / 0.11)
            out = []
            for z in range(ZONES):
                raw = sum(self.audio[i] * w for i, w in SPECTRUM_W[z])
                d = raw - self.zmean[z]
                self.zmean[z] += d * al
                self.zvar[z] += (d * d - self.zvar[z]) * al
                spread = max(math.sqrt(self.zvar[z]), 0.025 + 0.12 * self.zmean[z])   # a held note doesn't flicker
                gate = min(1.0, max(0.0, (max(raw, self.zmean[z]) - 0.02) / 0.06))
                # eased like a meter (quick up, slower down)
                v = gate * min(1.0, max(0.0, 0.05 + 0.75 * d / spread))
                h = self.height[z] = self.height[z] + (v - self.height[z]) * (rise if v > self.height[z] else fall)
                # the two LED rows are one bar two cells tall: the bottom fills over the first half of
                # the level, the top over the second, its edge partly lit (the level reads continuously)
                fill = min(1.0, max(0.0, 2 * h - 1)) if TOP[z] else min(1.0, 2 * h)
                e = fill ** 1.5                              # the LED is linear, the eye is not
                out.append(scale_f(self.accent, min(1.0, e + self.kick * (0.5 * e + 0.2))))   # + the beat
            return out
        return [(0.0, 0.0, 0.0)] * ZONES

    def _cpu_loads(self) -> list[float]:
        try:
            import psutil
            vals = psutil.cpu_percent(percpu=True)
            return [v / 100 for v in vals] or [0.0]
        except ImportError:
            return [os.getloadavg()[0] / os.cpu_count()]

    def _read_audio(self) -> None:
        """cava's newest whole frame. Only complete lines count (a frame split across two reads
        would otherwise read as one with its treble at zero), and a cava that exits (no audio
        server yet at login, PipeWire restarted) is started again a few seconds later.

        cava listens passively (node.passive, a stream property set through libpulse's environment):
        its capture alone doesn't keep the speakers' sink running, so with nothing playing PipeWire
        suspends the sound card and cava, with no samples coming, sleeps. A passive listener gets
        nothing more the moment the last player stops, so cava goes on writing its last frame, and
        one that has heard sound once never sleeps again (0.10.7 writes zeros 60 times a second for
        good). A frame that stops changing is therefore silence (0.25 s: music never repeats one),
        and after 4 s of it (past cava's own sleep_timer) cava is replaced by a fresh one, which
        sleeps until there is sound. The wallpaper does the same (widgets/wall/wall.py, Audio)."""
        now = time.monotonic()
        if self.audio_proc is None:
            if now < self.audio_retry:
                self.audio = [0.0] * BARS
                return
            RUN.mkdir(parents=True, exist_ok=True)
            cfg = RUN / "kbd-cava.conf"
            cfg.write_text(f"[general]\nframerate=60\nbars={BARS}\nsleep_timer=3\n[input]\nmethod=pulse\n"
                           "[output]\nmethod=raw\nraw_target=/dev/stdout\ndata_format=ascii\nascii_max_range=100\n"
                           "channels=mono\n")
            try:
                # dies with us (a cava stuck on its audio thread ignores SIGTERM, and would outlive us)
                self.audio_proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)],
                                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                   env={**os.environ, "PULSE_PROP": "node.passive=true"})
            except OSError:
                self.audio_retry = time.monotonic() + 5
                self.audio = [0.0] * BARS
                return
            self.audio_buf = self.audio_line = b""
            os.set_blocking(self.audio_proc.stdout.fileno(), False)
        chunk = b""
        try:
            while data := os.read(self.audio_proc.stdout.fileno(), 65536):
                chunk += data
            dead = True                                     # end of file: cava has exited
        except BlockingIOError:
            dead = False
        except OSError:
            dead = True
        *lines, self.audio_buf = (self.audio_buf + chunk).split(b"\n")
        for line in reversed(lines):
            try:
                vals = [int(x) for x in line.split(b";") if x.strip()]
            except ValueError:
                continue
            if len(vals) >= BARS:
                if line != self.audio_line or now - self.audio_seen > 0.75:   # (a gap: cava slept; news)
                    self.audio_line, self.audio_moved = line, now
                self.audio_seen = now
                still = now - self.audio_moved
                self.audio = [min(1.0, v / 90) for v in vals[:BARS]] if still < 0.25 else [0.0] * BARS
                if still >= 4.0 and not dead:
                    self.stop_audio()                       # started again, fresh, on the next frame
                    return
                break
        if dead:
            self.stop_audio()
            self.audio_retry = time.monotonic() + 3
            self.audio = [0.0] * BARS

    def stop_audio(self) -> None:
        if self.audio_proc:
            self.audio_proc.kill()                          # raw output, nothing to flush: SIGKILL always lands
            try:
                self.audio_proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                pass
            self.audio_proc.stdout.close()
            self.audio_proc = None

    def close(self) -> None:
        self.stop_audio()


# ───────────────────────────────────────────────────────────── commands
def run_daemon(kb: Keyboard, effect: str) -> None:
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    (RUN / "kbd.pid").write_text(str(os.getpid()))
    fx = Effects(effect)
    binds = KeyBinds()
    session = Session()
    flags = {"reload": False, "frozen": False, "quit": False, "rebind": False}
    wake_r, wake_w = os.pipe()                    # signals land here too, cutting any sleep short
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)
    signal.set_wakeup_fd(wake_w)
    signal.signal(signal.SIGUSR1, lambda *_: flags.update(reload=True))       # perf mode: state.json says
    signal.signal(signal.SIGUSR2, lambda *_: flags.update(reload=True))
    signal.signal(signal.SIGTERM, lambda *_: flags.update(quit=True))
    signal.signal(signal.SIGINT, lambda *_: flags.update(quit=True))

    def key(part: str) -> None:                   # (the listener's thread) a ripple, unless a password is typed
        if not asking_password():
            fx.press(part)
            try:
                os.write(wake_w, b"k")            # the loop may be resting a second: draw it now
            except OSError:
                pass
    listen_hypr(key, lambda: flags.update(rebind=True))
    try:
        fx.frozen = bool(json.loads(STATE.read_text()).get("perf"))
    except (OSError, ValueError):
        pass
    last = None
    fails = 0
    t0 = prev = time.monotonic()
    try:
        while not flags["quit"]:
            if flags["reload"]:
                flags["reload"] = False
                try:
                    st = json.loads(STATE.read_text())
                    fx.set_layers(parse(st.get("kbd", fx.label())))
                    fx.frozen = bool(st.get("perf"))
                except (OSError, ValueError):
                    pass
                fx.reload()
                last = None                               # resend it all: cheap, and resyncs a replugged board
            now = time.monotonic()
            session.look(now)
            if session.gone:
                log("Hyprland has gone (the session ended): leaving the board on the accent")
                break
            if session.dark != fx.dark:
                fx.dark, fx.mix_t = session.dark, now     # the layers fade to the still accent and back
            keys = "keys" in fx.live()
            if flags["rebind"]:                           # Hyprland reloaded: its runtime binds are gone
                flags["rebind"] = False
                binds.set(keys, force=True)
            binds.set(keys)
            cols = fx.colors(now - t0, min(0.25, now - prev))
            if kb.resync:                                 # the board came back: what it shows is unknown
                kb.resync, last = False, None
            try:
                last = kb.frame(cols, last, fx.w_color(cols))
                fails = 0
            except OSError as e:
                # a controller that stalled a transfer, or went away for longer than reopen waits:
                # wait for it (quietly after the first word) and send it everything once it is back
                fails += 1
                if fails == 1 or fails % 60 == 0:
                    log(f"the keyboard didn't take a frame ({e!r}): waiting for it")
                last = None
                try:
                    kb.reopen(wait=5.0)
                except OSError:
                    pass
                continue
            prev = now
            # the transfers themselves take time: a slow controller lowers the frame rate, not the reverse
            period = 1.0 / fx.fps() if fx.busy() else 1.0
            fds = [wake_r] + ([fd] if (fd := fx.audio_fd()) is not None and not fx.busy() else [])
            select.select(fds, [], [], max(0.005, period - (time.monotonic() - now)))
            try:
                while os.read(wake_r, 64):
                    pass
            except BlockingIOError:
                pass
        if session.gone:
            accent = tuple(min(255, round(v * fx.bright)) for v in fx.goal["accent"])
            try:
                kb.frame([accent] * ZONES, last, accent)
            except OSError:
                pass
    finally:
        if not session.gone:
            binds.set(False)                          # (gone with its Hyprland otherwise)
        fx.close()
        try:
            if (RUN / "kbd.pid").read_text().strip() == str(os.getpid()):
                (RUN / "kbd.pid").unlink()
        except OSError:
            pass


def cmd_test(kb: Keyboard) -> None:
    accent = hex3(load_mode()["primary"])
    print(f"zone 0 -> {accent} for 2 s (volatile)")
    kb.select_all()
    kb.steady((0, 0, 0))
    kb.select([0])
    kb.steady(accent)
    time.sleep(2)
    kb.select_all()
    kb.steady(accent)
    print(f"done: {kb.sent} transfers, all zones back on the accent")


def cmd_bench(kb: Keyboard) -> None:
    """How fast can the controller take frames? 26 distinct colours = worst case."""
    accent, deep = hex3(load_mode()["primary"]), hex3(load_mode()["a6"])
    n, t = 0, time.monotonic()
    while time.monotonic() - t < 3:
        cols = [lerp(deep, accent, ((z + n) % ZONES) / ZONES) for z in range(ZONES)]
        kb.frame(cols, None)
        n += 1
    dt = time.monotonic() - t
    print(f"{n} full frames in {dt:.1f} s = {n / dt:.1f} fps worst case ({kb.sent} transfers)")
    kb.select_all()
    kb.steady(accent)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("effect", nargs="?", default="flow",
                    help=f"layers joined by + ({', '.join(EFFECTS)}; off for none), or test | bench | probe")
    ap.add_argument("--once", action="store_true", help="send one frame and exit")
    ap.add_argument("--dry-run", action="store_true", help="build packets but send nothing")
    ap.add_argument("--frames", type=int, default=0, help="with --dry-run: render N frames, report transfers")
    args = ap.parse_args()
    if args.effect not in ("test", "bench", "probe", "off") and not parse(args.effect):
        ap.error(f"unknown effect {args.effect!r}: layers are {', '.join(EFFECTS)} (joined by +), or off")

    path = find_device()
    if args.effect == "probe":
        print(json.dumps({"device": path, "writable": bool(path and os.access(path, os.W_OK))}, indent=1))
        return
    if not path and not args.dry_run:
        sys.exit("kbd: MSI MysticLight 0db0:1605 not found")
    if path and not args.dry_run and not os.access(path, os.W_OK):
        sys.exit(f"kbd: no write access to {path}. Install the udev rule: ~/digitalis/install/keyboard.sh")
    kb = Keyboard(path or "/dev/null", dry_run=args.dry_run)
    try:
        if args.effect == "test":
            cmd_test(kb)
        elif args.effect == "bench":
            cmd_bench(kb)
        elif args.once:
            fx = Effects(args.effect)
            cols = fx.colors(0.0)
            kb.frame(cols, None, fx.w_color(cols))
            print(f"sent {kb.sent} transfers")
        elif args.dry_run and args.frames:
            fx = Effects(args.effect)
            last, t, parts = None, 0.0, sorted(PART_POS)
            for i in range(args.frames):
                cols = fx.colors(t, 1 / 30)
                if "keys" in fx.want and i % 7 == 0:
                    fx.press(parts[i % len(parts)])
                last = kb.frame(cols, last, fx.w_color(cols))
                t += 1 / 30
            print(json.dumps({"effect": fx.label(), "frames": args.frames, "transfers": kb.sent,
                              "last": ["%02x%02x%02x" % c for c in cols]}))
        else:
            run_daemon(kb, args.effect)
    finally:
        kb.close()


if __name__ == "__main__":
    main()
