#!/usr/bin/env python3
"""digitalis-kbd: the lights of the MSI MysticLight MS-1605 keyboard (USB 0db0:1605).

It speaks the controller's HID protocol itself. docs/keyboard/README.md has the protocol, the light
under each key and how both were measured.

Safety: send only "select zones" and "set a colour", which a power cycle undoes. Never send 0xA0
(save to flash) or an unknown command. A bad write can leave the keyboard dark until its firmware is
flashed again.

The daemon draws the layers that are on, such as `flow+music`, and sends the zones that changed.
state.json has the layers (kbd), kbd_brightness, kbd_speed and perf. With nothing moving it draws
one frame a second. While the session is locked or all screens are off, it shows the steady accent.

Privacy: a key press arrives as a patch of 3-8 keys, never as the key (PATCHES). None is shown while
the password prompt holds the keyboard. DIGITALIS_KBD_TRACE=1 logs each patch.

SIGUSR1 and SIGUSR2 read state.json and the palette again. SIGTERM ends it.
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
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # widgets/, for common
from common import env as _env  # noqa: E402
from common import hypr, runfiles, sound  # noqa: E402
from common.settings import clean, read as read_settings  # noqa: E402

RUN = _env.runtime_dir()
TRACE = bool(os.environ.get("DIGITALIS_KBD_TRACE"))   # log each press: its patch and zones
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
        self.w = None                       # W's colour, None if unknown
        self.resync = False                 # opened again: send the next frame whole

    def _feature(self, payload: bytes) -> None:
        buf = bytearray(REPORT_LEN)
        buf[:len(payload)] = payload
        self.sent += 1
        if self.dry:
            return
        try:
            fcntl.ioctl(self.fd, HIDIOCSFEATURE(REPORT_LEN), bytes(buf))
        except OSError as e:
            if e.errno not in (19, 5):        # ENODEV, EIO: replugged or resumed
                raise
            self.reopen()
            fcntl.ioctl(self.fd, HIDIOCSFEATURE(REPORT_LEN), bytes(buf))

    def reopen(self, wait: float = 20.0) -> None:
        """Wait up to `wait` seconds for the keyboard to come back after a resume or a replug.

        What it shows is unknown then, so the next frame is sent whole. Raises OSError if it stays
        away.
        """
        try:
            os.close(self.fd)
        except OSError:
            pass
        end = time.monotonic() + wait
        while True:
            time.sleep(0.5)
            # Find it by its ID again: the old hidraw number may be another device's now.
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
        """Select the 26 zones and W, which has no bit of its own."""
        self._feature(bytes([0x02, 0x01]) + b"\xff" * 32)

    def steady(self, rgb) -> None:
        r, g, b = (max(0, min(255, int(c))) for c in rgb)
        if r == g == b == 0:                # steady black still glows, mode 0 is off
            self._feature(bytes([0x02, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0A, 0x01]))
            return
        # Bytes 3-4 are a duration in 1/100 s. Above 0, each frame fades slowly into the next.
        self._feature(bytes([0x02, 0x02, 0x01, 0x00, 0x00, 0x00, 0x00, 0x0A, 0x01, 0x00,
                             0x00, r, g, b, 0x64, r, g, b]))

    def frame(self, colors: list[tuple[int, int, int]], last: list | None, w=None) -> list:
        """Send the zones that changed since `last`, one select and one colour for each colour.

        `w` is W's colour, None to leave it. A new one goes to the whole board first, so every zone
        shows it for a few milliseconds. Returns what to pass as `last` the next time.
        """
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
        except ValueError:                  # read while it was being written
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
    mode = read_settings(STATE, mode=pal["mode"])["mode"]
    return pal["modes"].get(mode) or next(iter(pal["modes"].values()))


BEDS = ("flow", "solid", "breathe", "rainbow", "heat")   # backgrounds, which fill the board
TOPS = ("wave", "music", "keys")                         # add light on top, the background steps back
EFFECTS = BEDS + TOPS
ALIASES = {"theme": "solid", "pulse": "breathe", "audio": "music", "default": "flow", "stock": "flow", "cpu": "heat"}
FPS = {"keys": 30, "music": 60, "wave": 30, "breathe": 30, "flow": 30, "rainbow": 15, "heat": 2, "solid": 1}
RETRY = (3.0, 120.0)    # s to wait for the next cava: at first, at most
BARS = 32           # cava's bars, lows to highs
MIX_TIME = 0.4      # s in which a layer fades in or out
FADE_RATE = 2.5     # 1/s, as widgets/wall: board and screen fade together


def parse(spec: str) -> list[str]:
    """Return the layers of a text such as "flow+music" in drawing order, none for "off" or ""."""
    names = {ALIASES.get(n, n) for n in spec.replace(",", "+").replace(" ", "+").lower().split("+") if n}
    return [n for n in EFFECTS if n in names]


def settings() -> dict:
    st = read_settings(STATE)
    return {"brightness": st["kbd_brightness"], "speed": st["kbd_speed"]}


# ───────────────────────────────────────────────────────────── layout (measured on this board)

# The middle of the keys that each zone's LED lights most (ZONE_KEYS), in key widths from the left
# edge and down from the F-key row.
ZONE_POS = (
    (0.1, 1.3), (1.3, 0.6), (3.7, 0.7), (5.7, 0.9), (7.9, 0.9), (10.0, 0.9),
    (12.2, 0.8), (14.5, 0.9), (16.1, 1.3), (16.9, 0.7), (18.2, 1.3), (18.9, 1.1),
    (0.3, 3.4), (1.7, 2.9), (2.7, 4.2), (3.7, 3.4), (5.2, 3.9), (7.3, 3.9), (9.5, 3.7),
    (11.6, 3.9), (13.4, 4.2), (15.0, 3.9), (16.6, 4.2), (17.3, 3.4), (18.4, 3.4), (19.0, 4.7),
)
WIDTH = 19.0
ZONE_X = [x / WIDTH for x, _ in ZONE_POS]                  # 0 to 1 across the board
TOP = [z < 12 for z in range(ZONES)]                        # in the LED row of the top three key rows

# The keys that `keys` binds, as name:evdev code. A bind by code ignores Num Lock, Shift and the
# layout. Super is left out: a bind on it would get in the way of the launcher. Copilot sends F23
# with Shift and Super or, by a firmware setting, Right Ctrl.
KEY_CODES = """
grave:41 1:2 Esc:1 F1:59 F2:60 2:3 3:4 F3:61 F4:62 4:5 5:6 F5:63 F6:64 6:7 7:8 F7:65 F8:66 8:9 9:10
F9:67 F10:68 0:11 minus:12 ScrLk:70 F11:87 F12:88 equal:13 Ins:110 Del:111 BackSpace:14 NumLk:69
KP7:71 KP8:72 KPslash:98 PrtSc:99 PgUp:104 KPstar:55 KP9:73 KPminus:74 KPplus:78 PgDn:109
Tab:15 q:16 w:17 e:18 r:19 t:20 y:21 u:22 i:23 o:24 p:25 bracketleft:26 bracketright:27
backslash:43 LShift:42 Caps:58 a:30 s:31 d:32 f:33 g:34 h:35 j:36 k:37 l:38 semicolon:39
apostrophe:40 Return:28 KP5:76 KP2:80 KP6:77 KP3:81 z:44 LAlt:56 x:45 c:46 v:47 b:48 n:49
m:50 AltGr:100 comma:51 period:52 less:86 slash:53 RShift:54 Up:103 KP4:75 KP1:79 KP0:82 LCtrl:29
space:57 RCtrl:97 F23:193 Left:105 Down:108 Right:106 KPdot:83 KPenter:96 Power:116
"""
# The codes of the Fn layer, as name:code>key. Fn itself sends nothing, so only a code that needs it
# (FN_HELD) lights its light too. The F-row's codes don't tell: Quick FN Launch swaps F2 and Fn+F2,
# and Linux can't see which way it is set. Pause has no key here, because its key differs between
# boards.
FN_CODES = """
Mute:113>F1 VolumeDown:114>F2 VolumeUp:115>F3 TouchpadToggle:530>F4 F24:194>F4 MicMute:248>F5
Bluetooth:237>F6 RFKill:247>F6 Tools:171>F7 BrightnessDown:224>F9 BrightnessUp:225>F10
SwitchVideoMode:227>F11 Home:102>PgUp End:107>PgDn PlayPause:164>Left Pause:119>
FnEsc:465>Esc Performance:701>Up Macro1:656>Down DisplayOff:245>Right
"""
KEY_CODE = {n: int(c) for n, c in (k.split(":") for k in KEY_CODES.split())}
FN_CODE = {int(k.split(":")[1].split(">")[0]): k.split(">")[1] or None for k in FN_CODES.split()}
FN_HELD = {102, 107, 164, 119, 465, 701, 656, 245}   # Home, End, play, Pause and the four below
# Fn+Esc, Up, Down and Right send a code only if /etc/udev/hwdb.d/61-msi-ms1824.hwdb names their
# scancodes (docs/keyboard/README.md).

# F23 and F24: the firmware sends them after a Shift or Ctrl of its own, which isn't a key press.
CHORD_CODES = {193, 194}

# The centre of each key in pixels of the 1920x1080 video in which the lights were measured
# (docs/keyboard/tools/key-centres.py). A key is about 95 px wide and high. The caps with PgUp and
# PgDn are called Home and End, as in docs/keyboard/layout.json.
KEY_CENTRES = {
    302: "Esc:100 F1:185 F2:272 F3:360 F4:447 F5:535 F6:622 F7:708 F8:795 F9:880 F10:965 F11:1050 "
         "F12:1135 ScrLk:1212 Ins:1296 Del:1380 PrtSc:1468 Home:1560 End:1652 Power:1738",
    378: "grave:88 1:175 2:268 3:362 4:457 5:555 6:652 7:748 8:843 9:937 0:1030 minus:1123 equal:1215 "
         "BackSpace:1350 NumLk:1472 KPslash:1564 KPstar:1655 KPminus:1745",
    473: "Tab:108 q:215 w:312 e:408 r:506 t:604 y:702 u:798 i:890 o:985 p:1077 bracketleft:1172 "
         "bracketright:1265 backslash:1370 KP7:1478 KP8:1570 KP9:1660",
    520: "KPplus:1755",                                   # the tall one, beside 9 and 6
    570: "Caps:115 a:237 s:333 d:432 f:530 g:628 h:725 j:822 k:916 l:1010 semicolon:1103 apostrophe:1195 "
         "Return:1340 KP4:1483 KP5:1575 KP6:1667",
    668: "LShift:120 z:282 x:378 c:478 v:577 b:677 n:773 m:870 comma:963 period:1058 slash:1153 RShift:1272 "
         "Up:1390 KP1:1487 KP2:1580 KP3:1673",
    715: "KPenter:1770",
    765: "LCtrl:130 Win:278 LAlt:376 SpaceL:520 Space:672 SpaceR:830 AltGr:960 less:1045 Copilot:1125 Fn:1210 "
         "Left:1300 Down:1395 Right:1490 KP0:1587 KPdot:1680",
}
CENTRE = {k.split(":")[0]: (int(k.split(":")[1]), y) for y, row in KEY_CENTRES.items() for k in row.split()}
# Names of keys and light strips whose cap has another name in KEY_CENTRES.
CENTRE_OF = {"space": "Space", "PgUp": "Home", "PgDn": "End", "RCtrl": "Copilot", "F23": "Copilot",
             "stripL": "SpaceL", "stripM": "Space", "stripR": "SpaceR"}


def key_at(name: str) -> tuple[float, float]:
    """Return where a key is, in key widths across and down."""
    x, y = CENTRE[CENTRE_OF.get(name, name)]
    return x / 95.0, y / 95.0


# The keys that each zone's LED lights (docs/keyboard/layout.json). A ripple is drawn on the keys,
# and each LED shows those that it lights.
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
# Keys that no LED was measured to light, and the zone of the light beside them.
ZONE_NEAR = {"w": 2, "Space": 17, "LCtrl": 12, "Power": 11}

# A key press is reported as its patch, never as the key, so that the events don't tell what is
# typed. A patch is one zone, or two side by side where one has fewer than 3 keys that send a code.
# Patches must follow the zones: one that cuts across them lights a neighbour's light and not the
# key's own.
PATCHES = ((0, 12), (1,), (2,), (3,), (4,), (5,), (6,), (7,), (8, 9), (10, 11), (13, 14), (15, 16),
           (17,), (18,), (19,), (20,), (21,), (22, 23), (24, 25))
PATCH_OF_ZONE = {z: i for i, zs in enumerate(PATCHES) for z in zs}
FN_PATCH = PATCH_OF_ZONE[next(z for z, ks in enumerate(ZONE_KEYS) if "Fn" in ks)]
CHORD_PATCH = PATCH_OF_ZONE[12]            # has Left Shift and Left Ctrl


def cap_patch(cap: str) -> int:
    """Return the patch of a key by the name of its cap."""
    cap = CENTRE_OF.get(cap, cap)
    z = next((z for z, ks in enumerate(ZONE_KEYS) if cap in ks), None)
    return PATCH_OF_ZONE[ZONE_NEAR[cap] if z is None else z]


def _bind_parts() -> dict[int, str]:
    """Return for each evdev code what its bind posts, joined by "+".

    p<patch>: the key's patch. fn: Fn was held. chord: the firmware sent a modifier of its own
    first.
    """
    out = {}
    for name, code in KEY_CODE.items():
        out[code] = f"p{cap_patch(name)}" + ("+chord" if code in CHORD_CODES else "")
    for code, cap in FN_CODE.items():
        out[code] = "+".join(([f"p{cap_patch(cap)}"] if cap else []) + (["fn"] if code in FN_HELD else [])
                             + (["chord"] if code in CHORD_CODES else []))
    return out


BIND_PART = _bind_parts()

# For each patch and zone, how far the zone's keys are from the patch, in key widths, 0 inside it.
# So a hit lights the whole patch and the ring spreads from its edge.
_PATCH_PTS = [[key_at(k) for z in zs for k in ZONE_KEYS[z]] + [key_at(k) for k, z in ZONE_NEAR.items() if z in zs]
              for zs in PATCHES]
PATCH_DIST = [[[min(math.hypot(kx - px, ky - py) for px, py in pts) for kx, ky in keys] for keys in ZONE_KEY_POS]
              for pts in _PATCH_PTS]
# The same, with how brightly a hit on the patch lights the key at first.
PATCH_KEYS = [[[(d, math.exp(-d * d)) for d in keys] for keys in zones] for zones in PATCH_DIST]


def _spectrum_weights() -> list[list[tuple[int, float]]]:
    """Return for each zone the bars that it shows and their weights, which add up to 1.

    The weights are a triangle that reaches the zones beside it in its row. A bar between two zones
    lights both, so nothing jumps when the music moves along.
    """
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


def locked() -> bool:
    """Return whether `digitalis lock` runs, from its pid file."""
    try:
        pid = int((RUN / "lock.pid").read_text())
        return b"lock" in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except (OSError, ValueError):
        return False


def asking_password() -> bool:
    """Return whether the password prompt holds the keyboard, from RUN/modal.d.

    widgets/common/modal.py names the files there by process.
    """
    try:
        auth = (RUN / "auth.pid").read_text().strip()
        return any(f.name.split(".")[0] == auth for f in (RUN / "modal.d").iterdir())
    except OSError:
        return False


class Session:
    """Whether anybody can see the board, asked at most once a second.

    dark: the session is locked or all screens are off. gone: the Hyprland that this was started for
    has ended, after three refused connections in a row. Outside Hyprland, both stay False.
    """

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
            mons = json.loads(hypr.request("j/monitors", 0.5))
        except (ConnectionRefusedError, FileNotFoundError):     # nobody listens; a slow answer is below
            self.refused += 1
            self.gone = self.refused >= 3
            return
        except (OSError, ValueError):                           # no answer in time, or half of one
            mons = None
        self.refused = 0
        off = isinstance(mons, list) and bool(mons) and all(not m.get("dpmsStatus", True) for m in mons)
        self.dark = off or locked()


class KeyBinds:
    """The binds that report key presses, in Hyprland only while `keys` runs.

    A reload of Hyprland's configuration drops them, because they are added at runtime.
    """

    def __init__(self):
        self.on = False
        self.unsure = False             # no answer: what Hyprland has of them is unknown
        self.again = 0.0                # when to ask again, on time.monotonic()

    def cmds(self, add: bool) -> list[str]:
        out = []
        for key, part in BIND_PART.items():
            # n: the key still reaches the window. i: with any modifiers. t: another bind that took
            # a key held with it doesn't hide it. p: also while a window holds Hyprland's shortcuts
            # back, such as a virtual machine. u: in every submap, so also while a menu is open.
            out.append(f"keyword bindnitpu , code:{key + 8}, event, kz:{part}" if add else f"keyword unbind , code:{key + 8}")
        return out

    def set(self, on: bool, force: bool = False) -> None:
        if on == self.on and not force and not (self.unsure and time.monotonic() >= self.again):
            return
        if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            try:
                if on and (self.on or self.unsure):      # a second bind on a key would post twice
                    hypr.batch(*self.cmds(False), timeout=5)
                hypr.batch(*self.cmds(on), timeout=5)
            except OSError as e:            # Hyprland stalls during a reload
                log(f"key binds: {e!r}")
                self.on, self.unsure, self.again = on, True, time.monotonic() + 5
                return
        self.unsure = False
        if on:
            log(f"key binds: {len(BIND_PART)} added")
        self.on = on


def listen_hypr(on_part, on_reload) -> None:
    """Follow Hyprland's events on a thread of its own, on which both functions are called.

    on_reload also comes after each new connection, because a reload may have been missed.
    """
    def saw(ln: bytes) -> None:
        if ln.startswith(b"custom>>kz:"):
            on_part(ln[11:].decode(errors="ignore"))
        elif ln.startswith(b"configreloaded>>"):
            on_reload()
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        threading.Thread(target=hypr.follow, args=(saw, on_reload, "kbd"), daemon=True).start()


def hsv(h: float, s: float = 1.0, v: float = 1.0) -> tuple[int, int, int]:
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return round(r * 255), round(g * 255), round(b * 255)


def lerp(a, b, t):
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b, strict=False))


def scale_f(c, k):
    r, g, b = c
    return (r * k, g * k, b * k)


def mix3(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b, strict=False))


def cmap_at(cmap: list, t: float):
    x = max(0.0, min(1.0, t)) * (len(cmap) - 1)
    i = int(x)
    return lerp(cmap[i], cmap[min(i + 1, len(cmap) - 1)], x - i)


# ───────────────────────────────────────────────────────────── effects
BLACK = (0.0, 0.0, 0.0)
DARK = [BLACK] * ZONES                    # nothing lit, compared with `is`


def screen(a, b):
    """Return light a with light b on it, never darker and never past full.

    The peak channel is screened, 1 - (1-a)(1-b), and the colour is that of the sum. Screened
    channel by channel, the accent over itself would change its hue: orange turns yellow.
    """
    # Without loops and tuples: this runs 78 times a frame with music and keys on.
    ar, ag, ab = a
    br, bg, bb = b
    tr, tg, tb = ar + br, ag + bg, ab + bb
    top = tr if tr >= tg else tg
    if tb > top:
        top = tb
    if top <= 0:
        return BLACK
    pa = ar if ar >= ag else ag
    if ab > pa:
        pa = ab
    pb = br if br >= bg else bg
    if bb > pb:
        pb = bb
    peak = pa + pb - pa * pb / 255
    return (tr * peak / top, tg * peak / top, tb * peak / top)


BOOT_FILE = RUN / "kbd-boot"              # the start-up sequence's progress: "0.42", then "done"
BOOT_STALE = 8.0                           # s without news: the sequence died, so drop its bar
BOOT_HOLD = 0.0                            # s from "done" to the wave
BOOT_BAR = 0.75                            # the loading bar's level, below the wave's front
BOOT_WAVE = 0.25                           # s in which the wave crosses the board
# What trails the wave, as distances behind its front in board widths, so that a faster wave has the
# same trail. The bar's light dies away while the board's own light fades in from a little behind.
BOOT_SPEED = 1.35 / BOOT_WAVE              # board widths a second
BOOT_TAIL = 0.15                           # in which the light falls to 1/e
BOOT_GAP = 0.25                            # where the board's own light starts
BOOT_FADE = 1.60                           # from there until it is whole


class BootOverlay:
    """The start-up sequence on the keyboard: its loading bar, then a wave that clears it.

    The sequence writes BOOT_FILE, which is read each frame. It is removed here after the wave.
    """

    def __init__(self):
        self.shown = 0.0                   # the bar as drawn, which follows goal
        self.done_at: float | None = None
        self.seen: tuple | None = None     # (mtime, size) of the file as last read
        self.goal = 0.0
        self.active = False
        self.path = str(BOOT_FILE)

    def poll(self, now: float) -> None:
        try:
            st = os.stat(self.path)        # hardly ever there: the bare call, each frame
        except OSError:
            if self.done_at is None:
                self.active = False
            return
        if time.time() - st.st_mtime > BOOT_STALE and self.done_at is None:
            self.active = False            # left by a sequence that never finished
            return
        key = (st.st_mtime_ns, st.st_size)
        if key != self.seen:
            self.seen = key
            try:
                text = BOOT_FILE.read_text().strip()
            except OSError:
                return
            if not self.active:            # a new run starts with an empty bar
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
        """Return the board with the bar or the wave over `under`, the effects' own colours."""
        self.shown += (self.goal - self.shown) * (1 - math.exp(-dt * 18.0))
        if self.done_at is not None and self.goal >= 1.0:
            self.shown = max(self.shown, 0.999) if now - self.done_at > 0.1 else self.shown
        bar = []
        for x in ZONE_X:                   # lit up to the bar's end, the last zone in part
            lit = min(1.0, max(0.0, (self.shown * 1.06 - x) / 0.06))
            bar.append(scale_f(accent, BOOT_BAR * round(lit * 12) / 12))
        if self.done_at is None or now - self.done_at < BOOT_HOLD:
            return bar
        # The wave crosses from just off the left to just off the right at a steady pace, so that
        # its trail keeps its width. Ahead of it is the full bar. Behind it the light dies away, and
        # `under` fades in.
        since = now - self.done_at - BOOT_HOLD
        if since >= BOOT_WAVE + (BOOT_GAP + BOOT_FADE) / BOOT_SPEED:
            self.finish()
            return under
        u = min(1.0, since / BOOT_WAVE)
        head = -0.15 + 1.35 * u
        band = scale_f(accent, 255 / max(1.0, max(accent)))  # the accent at full, in its hue
        out = []
        for x, b, c in zip(ZONE_X, bar, under, strict=False):
            d = x - head
            if d > 0:                                       # not reached yet: the bar, lit by the coming front
                e = max(0.0, 1 - d / 0.08)
                out.append(mix3(b, band, round(e * 10) / 10))
                continue
            behind = since * BOOT_SPEED - (x + 0.15)        # how far the front is past this LED
            light = math.exp(-behind / BOOT_TAIL)
            f = min(1.0, max(0.0, (behind - BOOT_GAP) / BOOT_FADE))
            f = f * f * (3 - 2 * f)                         # smoothstep
            out.append(screen(scale_f(c, round(f * 32) / 32), scale_f(band, round(light * 32) / 32)))
        return out

    def finish(self) -> None:
        self.active, self.done_at = False, None
        try:
            if self.seen and (BOOT_FILE.stat().st_mtime_ns, BOOT_FILE.stat().st_size) == self.seen:
                BOOT_FILE.unlink()         # a newer run's file stays
        except OSError:
            pass


class Effects:
    """The layers that are on, mixed into one frame.

    BEDS mix evenly, so two of them meet halfway and don't add up to white. TOPS add light in the
    accent over them. While those are busy the background is dimmed (duck), so that they can be
    read. press() and heard() run on other threads.
    """

    def __init__(self, spec: str):
        self.want = parse(spec)
        self.mix = {n: 1.0 for n in self.want}             # each layer's level, on its way to 0 or 1
        self.frozen = False
        self.dark = False                                   # locked, or all screens off
        self.audio_proc = None
        self.audio_buf = b""
        self.audio_dead = False                             # cava has closed its output
        self.audio_line = b""                               # its newest frame as written
        self.audio_moved = 0.0                              # when that last changed
        self.audio_seen = 0.0                               # when a frame last came
        self.audio_retry = 0.0                              # when the next cava may start
        self.audio_wait = RETRY[0]                          # s to wait when that one ends too
        self.audio = [0.0] * BARS
        self.height = [0.0] * ZONES                         # music: each zone's bar
        self.zmean = [0.0] * ZONES                          # music: each zone's running mean and variance
        self.zvar = [0.0] * ZONES
        self.bass_avg = 0.0
        self.kick = 0.0
        self.duck = 0.0
        self.ripples: list[list] = []                       # [patch, birth in effect time, on time.monotonic()]
        self.boot = BootOverlay()
        self.t = 0.0
        self.t_real, self.t_from = 0.0, 0.0                 # s since the start; effect time = t_from + t_real * speed
        self.t_at = time.monotonic()                        # time.monotonic() when the effect time was self.t
        self.mix_t = time.monotonic()
        self.lock = threading.Lock()
        self.reload()

    # ── state
    def set_layers(self, names: list[str]) -> None:
        self.want = list(names)
        self.mix_t = time.monotonic()

    def live(self) -> list[str]:
        """Return the layers to draw. In perf mode, or with nobody to see it, that is the accent."""
        return (["solid"] if self.want else []) if self.frozen or self.dark else self.want

    def label(self) -> str:
        return "+".join(self.want) or "off"

    def reload(self) -> None:
        """Read the palette and the settings again.

        The colours glide to a new palette at the wallpaper's rate. The wallpaper gets its signal at
        the same time.
        """
        m = load_mode()
        self.drift = bool(m.get("drift"))                   # IRIDIUM: the accent never rests
        self.goal = {"accent": hex3(m["primary"]), "deep": hex3(m["a6"]), "cmap": [hex3(c) for c in m["cmap"]]}
        if not hasattr(self, "accent"):                      # the first palette is there at once
            self.accent, self.deep, self.cmap = self.goal["accent"], self.goal["deep"], list(self.goal["cmap"])
        self.fade_t = time.monotonic()
        self.fading = (self.accent, self.deep, self.cmap) != (self.goal["accent"], self.goal["deep"], self.goal["cmap"])
        st = settings()
        # The LEDs are linear, the eye isn't.
        self.bright = (st["brightness"] / 100) ** 1.8
        speed = 2 ** ((st["speed"] - 50) / 25)               # 0.25 to 4 times
        # Effect time goes on from here at the new speed. Otherwise a ripple that is out would be
        # minutes in the future (OverflowError in layer()) or in the past. Reckon from now and not
        # from the last frame: at rest that is up to a second old, and a key may have come since.
        with self.lock:
            was, now = getattr(self, "speed", speed), time.monotonic()
            gone = max(0.0, now - self.t_at)
            self.t, self.t_real, self.t_at = self.t + gone * was, self.t_real + gone, now
            self.t_from = self.t - self.t_real * speed
            self.speed = speed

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
        if "music" not in self.mix:
            self.stop_audio()
            self.audio_retry, self.audio_wait = 0.0, RETRY[0]    # on again, music gets its cava at once

    def mixing(self) -> bool:
        live = self.live()
        return any((n in live) != (v >= 1.0) for n, v in self.mix.items()) or any(n not in self.mix for n in live)

    def busy(self) -> bool:
        """Return whether anything still changes. If not, one frame a second is enough."""
        return self.boot.active or self.fading or self.mixing() or self.duck > 0.01 or any(self.moving(n) for n in self.mix)

    def moving(self, n: str) -> bool:
        """Return whether a layer moves now.

        Music does while cava's frames change and its bars settle, `keys` while a ripple is out.
        """
        if FPS[n] <= 1:
            return False
        if n == "music":
            return time.monotonic() - self.audio_moved < 0.5 or max(self.height) > 0.004 or self.kick > 0.004
        if n == "keys":
            with self.lock:
                return bool(self.ripples)
        return True

    def rest(self, wake_r: int, now: float) -> None:
        """Wait until the next frame is due, after one that began at `now`.

        A byte in wake_r ends the wait, and so does sound after a silence. While music plays, cava
        sets the pace and each of its frames is drawn as it comes. A second clock of 60 a second
        beside it would hold a frame back for up to 16 ms, or drop it.
        """
        busy, proc = self.busy(), self.audio_proc
        # Sending takes time too, so a slow controller gets fewer frames a second.
        period = 1.0 / self.fps() if busy else 1.0
        led = busy and proc is not None and now - self.audio_seen < 0.1 and self.fps() == FPS["music"]
        end = max(time.monotonic() + (0.0 if led else 0.005), now + period * (1.25 if led else 1.0))
        fds = [wake_r] + ([proc.stdout.fileno()] if proc and (led or not busy) else [])
        while True:
            got = select.select(fds, [], [], max(0.0, end - time.monotonic()))[0]
            if not got or wake_r in got or self._fill():
                return

    def _fill(self) -> bool:
        """Read what cava has written into audio_buf, without waiting.

        Returns True once a whole frame is there or cava has ended. It writes one bar at a time.
        """
        try:
            while data := os.read(self.audio_proc.stdout.fileno(), 65536):
                self.audio_buf += data
            self.audio_dead = True                          # end of file: cava has ended
        except BlockingIOError:
            pass
        except OSError:
            self.audio_dead = True
        return self.audio_dead or b"\n" in self.audio_buf

    def fps(self) -> float:
        rates = [FPS[n] for n in self.mix]
        top = max(rates, default=1)
        if self.boot.active:                         # the wave takes 0.25 s: every frame counts
            return max(60, top)
        return max(30, top) if (self.fading or self.mixing()) else top     # a fade never slows music down

    def press(self, part: str) -> list[int]:
        """Start a ripple for a key press and return the zones that it lights.

        `part` is what the key's bind posts (_bind_parts). Runs on the listener's thread. The ripple
        is born now, not at the last frame. At rest that is up to a second old, and the ripple would
        come faded or not at all. A chord's own Shift or Ctrl came just before, so drop that ripple.
        """
        words = part.split("+")
        ps = [int(w[1:]) for w in words if w[:1] == "p" and w[1:].isdigit() and int(w[1:]) < len(PATCHES)]
        ps += [FN_PATCH] if "fn" in words and FN_PATCH not in ps else []
        if not ps:
            return []
        now = time.monotonic()
        with self.lock:
            born = self.t + max(0.0, now - self.t_at) * self.speed
            keep = [r for r in self.ripples if born - r[1] < 1.4]
            if "chord" in words:
                keep = [r for r in keep if r[0] != CHORD_PATCH or now - r[2] > 0.08]
            self.ripples = keep[-12:] + [[p, born, now] for p in ps]
        return sorted(z for p in ps for z in PATCHES[p])

    # ── the frame
    def colors(self, t: float, dt: float = 0.05, now: float | None = None) -> list:
        """Return the zones' colours at `t` seconds since the start, `now` on time.monotonic().

        Read both together. With a slow answer in between, press() would put a ripple in the future.
        """
        now = time.monotonic() if now is None else now
        self.step_fade(now)
        self.step_mix(now)
        T, DT = self.t_from + t * self.speed, dt * self.speed
        with self.lock:                                     # press() reads them on its own thread
            self.t, self.t_at, self.t_real = T, now, t
        beds = [(n, self.mix[n]) for n in BEDS if n in self.mix]
        tops = [(n, self.mix[n]) for n in TOPS if n in self.mix]
        # An even mix. A single one fades in from dark.
        bed = DARK
        if beds:
            acc = [[0.0, 0.0, 0.0] for _ in range(ZONES)]
            for n, m in beds:
                for z, c in enumerate(self.layer(n, T, DT)):
                    for i in range(3):
                        acc[z][i] += c[i] * m
            div = max(1.0, sum(m for _, m in beds))
            bed = [tuple(v / div for v in a) for a in acc]
        else:                                               # no background: the glow that a top layer keeps
            floor = max((self.alone_floor(n, m) for n, m in tops), default=(0.0, 0.0, 0.0), key=sum)
            bed = [floor] * ZONES
        top = DARK
        for n, m in tops:
            lit = self.layer(n, T, DT)
            if lit is not DARK:
                top = [screen(a, scale_f(c, m)) for a, c in zip(top, lit, strict=False)]
        # Dim the background while the top layers are lit, quickly down and slowly back.
        act = min(1.0, 3.0 * sum(map(max, top)) / (255 * ZONES)) if beds else 0.0
        rate = 14.0 if act > self.duck else 1.6
        self.duck += (act - self.duck) * (1 - math.exp(-max(0.0, dt) * rate))
        gain = round((1 - 0.72 * self.duck) * 16) / 16
        out = [screen(scale_f(b, gain), c) for b, c in zip(bed, top, strict=False)]
        self.boot.poll(now)
        if self.boot.active and not self.frozen:
            out = self.boot.frame(out, self.accent, now, dt)
        k = self.bright
        return [(min(255, round(r * k)), min(255, round(g * k)), min(255, round(b * k))) for r, g, b in out]

    def w_color(self, colors: list):
        """Return W's colour, or None to leave it as it is.

        W takes a colour only with the whole board, so the board shows it for a few milliseconds.
        Over dim zones the accent at full reads as a flash. So W follows the board while that is one
        colour. Otherwise it changes only to the accent, once the fade of a mode switch has ended.
        In IRIDIUM the accent never rests, and each pause would flash.
        """
        if self.boot.active:
            return None
        if all(n in ("solid", "breathe") for n in self.mix) or all(c == colors[0] for c in colors):
            return colors[0]
        if self.fading or self.mixing() or self.drift:
            return None
        return tuple(min(255, round(v * self.bright)) for v in self.accent)

    def alone_floor(self, n: str, m: float):
        """Return the glow that a top layer keeps without a background. Music keeps none."""
        return scale_f(self.deep, {"keys": 0.15, "wave": 0.12}.get(n, 0.0) * m)

    def layer(self, n: str, t: float, dt: float) -> list:
        """Return one layer's light for each zone at effect time t, after a step of dt seconds."""
        if n == "solid":
            return [self.accent] * ZONES
        if n == "breathe":
            k = 0.04 + 0.96 * (0.5 - 0.5 * math.cos(t * 2 * math.pi / 3.6)) ** 1.4
            return [scale_f(self.accent, round(k * 32) / 32)] * ZONES
        if n == "flow":
            # Swells from left to right, the top row a little ahead. The slower one under them makes
            # each pass different. Between them it is nearly dark, so that each can be seen.
            floor = scale_f(self.deep, 0.08)
            out = []
            for x, top in zip(ZONE_X, TOP, strict=False):
                a = 0.5 + 0.5 * math.sin(2 * math.pi * (x * 1.0 - t / 5.0) + (0.6 if top else 0.0))
                b = 0.5 + 0.5 * math.sin(2 * math.pi * (x * 0.5 - t / 8.0))
                e = min(1.0, 1.25 * max(0.0, (0.7 * a + 0.3 * b - 0.25) / 0.75) ** 1.8)   # the crests reach full
                out.append(mix3(floor, self.accent, round(e * 14) / 14))
            return out
        if n == "rainbow":
            return [hsv(round(((x * 0.85 + (0.04 if top else 0) + t * 0.1) % 1.0) * 48) / 48)
                    for x, top in zip(ZONE_X, TOP, strict=False)]
        if n == "heat":
            loads = self._cpu_loads()
            return [cmap_at(self.cmap, round(loads[int(x * (len(loads) - 1) + 0.5)] * 8) / 8) for x in ZONE_X]
        if n == "wave":
            head = (t / 1.8) % 1.5 - 0.25                    # a sweep every 1.8 s, partly off the board
            out = []
            for x in ZONE_X:
                d = x - head
                e = max(0.0, 1 - abs(d) / 0.1) if d > 0 else math.exp(d / 0.1)   # sharp front, soft tail
                out.append(scale_f(self.accent, round(e * 10) / 10))
            return out
        if n == "keys":
            with self.lock:
                self.ripples = [r for r in self.ripples if t - r[1] < 1.4]
                rip = list(self.ripples)
            if not rip:
                return DARK
            # A hit on the patch, and a ring that spreads from its edge at 8 keys a second. An LED
            # is as bright as its brightest key, softened by the mean of all that it lights.
            exp = math.exp
            waves = [(PATCH_KEYS[p], exp(-age * 3.5), age * 8.0, max(0.0, 1 - age / 1.3))
                     for p, age in ((p, t - born) for p, born, _ in rip)]
            shades = [scale_f(self.accent, i / 12) for i in range(13)]
            out = []
            for z in range(ZONES):
                lit = [0.0] * len(ZONE_KEYS[z])
                for keys, hit, ring, ring_lit in waves:
                    for j, (d, near) in enumerate(keys[z]):
                        f = near * hit
                        if f > lit[j]:
                            lit[j] = f
                        f = exp(-((d - ring) / 1.1) ** 2) * ring_lit * 0.85
                        if f > lit[j]:
                            lit[j] = f
                v = 0.65 * max(lit) + 0.35 * sum(lit) / len(lit)
                out.append(shades[round(min(1.0, v) * 12)])
            return out
        if n == "music":
            self._read_audio()
            lows = sum(self.audio[:4]) / 4
            if lows - self.bass_avg > 0.22 and lows > 0.35:
                self.kick = 1.0
            self.bass_avg += (lows - self.bass_avg) * 0.15
            self.kick *= math.exp(-dt * 7.0)
            # Each zone against its own last few seconds: how far this moment is above the usual,
            # not how loud it is. So loud music isn't always lit and quiet music not always dark.
            # Tuned on real songs: the bottom row is lit about 2/3 of the time, the top row at the
            # peaks.
            al = 1 - math.exp(-dt / 2.5)
            rise, fall = 1 - math.exp(-dt / 0.02), 1 - math.exp(-dt / 0.11)
            out = []
            audio, zmean, zvar, height, accent, kick = self.audio, self.zmean, self.zvar, self.height, self.accent, self.kick
            for z in range(ZONES):
                raw = 0
                for i, w in SPECTRUM_W[z]:
                    raw += audio[i] * w
                d = raw - zmean[z]
                mean = zmean[z] = zmean[z] + d * al
                zvar[z] += (d * d - zvar[z]) * al
                spread = max(math.sqrt(zvar[z]), 0.025 + 0.12 * mean)       # at least this, or a held note flickers
                gate = min(1.0, max(0.0, (max(raw, mean) - 0.02) / 0.06))
            # Eased like a meter: quickly up, more slowly down.
                v = gate * min(1.0, max(0.0, 0.05 + 0.75 * d / spread))
                h = height[z]
                h = height[z] = h + (v - h) * (rise if v > h else fall)
                # The two LED rows are one bar. The bottom row fills over the first half of the
                # level, the top row over the second.
                fill = min(1.0, max(0.0, 2 * h - 1)) if TOP[z] else min(1.0, 2 * h)
                e = fill ** 1.5                              # the LED is linear, the eye isn't
                out.append(scale_f(accent, min(1.0, e + kick * (0.5 * e + 0.2))))   # with the beat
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
        """Read cava's newest whole frame into self.audio, and start cava if none runs.

        cava listens passively (node.passive), so it doesn't keep the sound card awake. When the
        last player stops, cava still writes the same frame. Music never repeats one, so 0.25 s of
        that is silence.

        With no sound at all, a new cava gives up after 30 s. The wait for the next one doubles each
        time (RETRY), and heard() ends it. widgets/wall/music.py does the same.
        """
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
                # Ends with this process: a cava stuck on its audio thread ignores SIGTERM.
                self.audio_proc = subprocess.Popen(["setpriv", "--pdeathsig", "KILL", "cava", "-p", str(cfg)],
                                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                                   env={**os.environ, "PULSE_PROP": "node.passive=true"})
            except OSError:
                self._audio_later(now)
                return
            self.audio_buf, self.audio_line, self.audio_dead = b"", b"", False
            os.set_blocking(self.audio_proc.stdout.fileno(), False)
        self._fill()
        dead = self.audio_dead
        *lines, self.audio_buf = self.audio_buf.split(b"\n")
        for line in reversed(lines):
            try:
                vals = [int(x) for x in line.split(b";") if x.strip()]
            except ValueError:
                continue
            if len(vals) >= BARS:
                if line != self.audio_line or now - self.audio_seen > 0.75:   # after a gap cava has slept: the same frame is news
                    self.audio_line, self.audio_moved = line, now
                self.audio_seen = now
                if any(vals):
                    self.audio_wait = RETRY[0]
                still = now - self.audio_moved
                self.audio = [min(1.0, v / 90) for v in vals[:BARS]] if still < 0.25 else [0.0] * BARS
                if still >= 4.0 and not dead:
                    # WORKAROUND(cava 0.10.7, docs/decisions/0013-hearing-the-music.md): once it has
                    # heard sound, it never sleeps again. The next frame starts a new one. 4 s is
                    # longer than its own sleep_timer.
                    self.stop_audio()
                    return
                break
        if dead:
            self.stop_audio()
            self._audio_later(now)

    def _audio_later(self, now: float) -> None:
        """Wait with the next cava, and twice as long the time after."""
        self.audio_retry, self.audio_wait = now + self.audio_wait, min(RETRY[1], self.audio_wait * 2)
        self.audio = [0.0] * BARS

    def heard(self) -> bool:
        """Start cava at the next frame if one is waited for, and return whether that is so.

        Runs on the sound listener's thread when something plays. It also resets the wait, in case
        the cava that runs is about to give up.
        """
        self.audio_wait = RETRY[0]
        waiting = self.audio_proc is None and self.audio_retry > time.monotonic()
        if waiting:
            self.audio_retry = 0.0
        return waiting

    def stop_audio(self) -> None:
        if self.audio_proc:
            self.audio_proc.kill()                          # SIGKILL: a stuck cava ignores SIGTERM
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
    fx = Effects(effect)
    binds = KeyBinds()
    session = Session()
    # Read state.json in the first pass. It may have changed while this started, without a signal.
    flags = {"reload": True, "frozen": False, "quit": False, "rebind": False}
    wake_r, wake_w = os.pipe()                    # signals write here too, which ends rest()
    os.set_blocking(wake_r, False)
    os.set_blocking(wake_w, False)
    signal.set_wakeup_fd(wake_w)
    signal.signal(signal.SIGUSR1, lambda *_: flags.update(reload=True))       # perf mode, which state.json has
    signal.signal(signal.SIGUSR2, lambda *_: flags.update(reload=True))
    signal.signal(signal.SIGTERM, lambda *_: flags.update(quit=True))
    signal.signal(signal.SIGINT, lambda *_: flags.update(quit=True))
    runfiles.write_pid("kbd")

    def wake() -> None:
        try:
            os.write(wake_w, b"k")
        except OSError:
            pass

    # On the listener's thread. No ripple while a password is typed: it would show where.
    def key(part: str) -> None:
        if asking_password():
            zones = None
        else:
            zones = fx.press(part)
            wake()
        if TRACE:
            log(f"key {part}: " + ("no ripple (password prompt)" if zones is None else f"lights zones {zones}"))

    def reloaded() -> None:                       # Hyprland dropped the binds: add them at once
        flags.update(rebind=True)
        wake()
    listen_hypr(key, reloaded)
    sound.follow(lambda: fx.heard() and wake())   # sound after a silence
    last = None
    fails = 0
    t0 = prev = time.monotonic()
    try:
        while not flags["quit"]:
            if flags["reload"]:
                flags["reload"] = False
                try:
                    st = clean(json.loads(STATE.read_text()), kbd=fx.label())
                    fx.set_layers(parse(st["kbd"]))
                    fx.frozen = st["perf"]
                except (OSError, ValueError):
                    pass
                fx.reload()
                last = None                               # send it all: the board may have been replugged
            now = time.monotonic()
            session.look(now)
            if session.gone:
                log("Hyprland has gone (the session ended): leaving the board on the accent")
                break
            if session.dark != fx.dark:
                fx.dark, fx.mix_t = session.dark, now     # the layers fade to the accent and back
            keys = "keys" in fx.live()
            if flags["rebind"]:
                flags["rebind"] = False
                binds.set(keys, force=True)
            binds.set(keys)
            now = time.monotonic()                        # Hyprland may have taken seconds to answer
            cols = fx.colors(now - t0, min(0.25, now - prev), now)
            if kb.resync:                                 # replugged: what it shows is unknown
                kb.resync, last = False, None
            try:
                last = kb.frame(cols, last, fx.w_color(cols))
                fails = 0
            except OSError as e:
                # The controller stalled, or was away for longer than reopen() waits. Wait for it,
                # with a line in the log now and then, and send it everything when it is back.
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
            fx.rest(wake_r, now)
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
            binds.set(False)                          # if Hyprland is gone, so are they
        fx.close()
        runfiles.drop_pid("kbd")


def cmd_test(kb: Keyboard) -> None:
    accent = hex3(load_mode()["primary"])
    print(f"{'Simulating' if kb.dry else 'Testing'} zone 0 · RGB {accent} · 2 s", file=sys.stderr)
    kb.select_all()
    kb.steady((0, 0, 0))
    kb.select([0])
    kb.steady(accent)
    time.sleep(2)
    kb.select_all()
    kb.steady(accent)
    print(f"{'Simulated' if kb.dry else 'Completed'} {kb.sent:,} transfers · all zones · accent")


def cmd_bench(kb: Keyboard) -> None:
    """Measure how many frames a second the controller takes, with 26 colours in each."""
    accent, deep = hex3(load_mode()["primary"]), hex3(load_mode()["a6"])
    n, t = 0, time.monotonic()
    while time.monotonic() - t < 3:
        cols = [lerp(deep, accent, ((z + n) % ZONES) / ZONES) for z in range(ZONES)]
        kb.frame(cols, None)
        n += 1
    dt = time.monotonic() - t
    print(f"{'Simulation' if kb.dry else 'Keyboard'} · {n:,} full frames in {dt:.1f} s · {n / dt:.1f} fps\n  Transfers · {kb.sent:,}")
    kb.select_all()
    kb.steady(accent)


def main() -> None:
    ap = argparse.ArgumentParser(description="Control MSI MysticLight keyboard lighting (0db0:1605).", formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("effect", nargs="?", default="flow",
                    help=f"Join layers with + ({', '.join(EFFECTS)}). The default is flow. Use off for darkness, test to light the keyboard, bench to measure updates or probe to check access.")
    ap.add_argument("--once", action="store_true", help="Prepare one frame and exit.")
    ap.add_argument("--dry-run", action="store_true", help="Simulate updates without writing to the keyboard.")
    ap.add_argument("--frames", type=int, default=0, help="With --dry-run, prepare N effect frames and report transfers.")
    args = ap.parse_args()
    if args.effect not in ("test", "bench", "probe", "off") and not parse(args.effect):
        ap.error(f"Unknown keyboard layer selection {args.effect!r}.\n  Join layers with + or use off.\n  Layers · {', '.join(EFFECTS)}")

    path = find_device()
    if args.effect == "probe":
        print(json.dumps({"device": path, "writable": bool(path and os.access(path, os.W_OK))}, indent=1))
        return
    if not path and not args.dry_run:
        sys.exit("digitalis: Couldn't find the MSI MysticLight 0db0:1605 keyboard.\n  Check the connection and run digitalis kbd probe.")
    if path and not args.dry_run and not os.access(path, os.W_OK):
        sys.exit(f"digitalis: Can't write to the keyboard · {path}\n  Run \"{Path(__file__).resolve().parents[2] / 'install' / 'keyboard.sh'}\" once.")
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
            print(f"{'Simulated' if kb.dry else 'Sent'} {kb.sent:,} transfers")
        elif args.dry_run and args.frames:
            fx = Effects(args.effect)
            last, t, parts = None, 0.0, sorted(set(BIND_PART.values()))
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
