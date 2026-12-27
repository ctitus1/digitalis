"""Night light: warmer colours on the screens, by hand or between two times (`digitalis night`).

The session's watch holds NightWatch. It gives Hyprland a colour matrix for each screen, through
hyprland_ctm_control_manager_v1, and the graphics card applies it to the finished picture. It works
with every screen effect, costs no frame, and screenshots and the colour picker keep the true colours.
Why this way: docs/decisions/0038-night-light.md
"""
from __future__ import annotations

import math
import re
import signal
import struct
import time
from collections.abc import Callable

from .base import NoSuch, usage
from .display import find_screen, hypr_outputs, screen_keys, screens_list
from .proc import say, tell
from .state import load_state, state_change

from common.settings import NIGHT_HOURS, NIGHT_WARMTH       # base has put widgets/ on sys.path
from common.wayland import Client, read_string

MANAGER = "hyprland_ctm_control_manager_v1"
NEUTRAL = 6500                          # K: the screen's own white
FADE_S = 60                             # how long the change takes at its hour
DAY_S = 86400
TIME_RE = re.compile(r"([01]?\d|2[0-3])(?::([0-5]\d))?")


def white(kelvin: float) -> tuple[float, float, float]:
    """Return how much red, green and blue white has at a colour temperature up to NEUTRAL.

    The curve is Tanner Helland's fit of the black body, which redshift and hyprsunset use too. It is
    scaled so that NEUTRAL changes nothing.
    """
    def curve(k: float) -> tuple[float, float]:
        t = k / 100
        return 99.47 * math.log(t) - 161.12, (138.52 * math.log(t - 10) - 305.04 if t > 19 else 0.0)
    now, plain = curve(kelvin), curve(NEUTRAL)
    return 1.0, *(max(0.0, min(1.0, a / b)) for a, b in zip(now, plain, strict=True))


def minutes(text: str) -> int | None:
    """Return the minute of the day that "20", "7:30" or "07:30" names, or None."""
    m = TIME_RE.fullmatch(text)
    return int(m[1]) * 60 + int(m[2] or 0) if m else None


def hours(st: dict) -> tuple[int, int]:
    """Return when the night begins and ends, in minutes of the day."""
    a, _, b = st["night_hours"].partition("-")
    found = minutes(a), minutes(b)
    if None in found or found[0] == found[1]:
        a, _, b = NIGHT_HOURS.partition("-")
        found = minutes(a), minutes(b)
    return found


def clock(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def by_hours(st: dict, now: float) -> tuple[bool, float, float]:
    """Return whether it's night by the clock, for how many seconds it has been so, and in how many that changes."""
    t = time.localtime(now)
    second = t.tm_hour * 3600 + t.tm_min * 60 + t.tm_sec + now % 1
    start, end = (m * 60 for m in hours(st))
    since, since_end = (second - start) % DAY_S, (second - end) % DAY_S
    night = since < since_end                  # the last of the two hours to pass was the evening's
    return night, min(since, since_end), ((end if night else start) - second) % DAY_S


def level(st: dict, now: float) -> tuple[float, float | None]:
    """Return how warm the screens should be, from 0 to 1, and the seconds until that changes, or None.

    `night_turned` is until when `toggle` has turned round what the hours say.
    """
    if st["night"] != "auto":
        return float(st["night"] == "on"), None
    night, past, left = by_hours(st, now)
    if now < st["night_turned"]:
        return float(not night), st["night_turned"] - now
    if past < FADE_S:
        return (past / FADE_S if night else 1 - past / FADE_S), 1.0
    return float(night), left


class Colours(Client):
    """A connection to Hyprland that holds the screens' colour matrices. They end with it.

    Raise OSError if Hyprland doesn't offer the protocol, or if another program, such as hyprsunset, has it.
    """

    def __init__(self) -> None:
        self.manager = 0
        # A screen's number in the registry -> its object. One that goes isn't released:
        # docs/decisions/0023-screens-that-come-back.md
        self.outputs: dict[int, int] = {}
        self.names: dict[int, str] = {}         # object -> port
        super().__init__(timeout=2.0)           # what there is
        try:
            self.roundtrip()                    # the ports, and whether another program is first
            if not self.manager:
                raise OSError("Hyprland offers no colour matrix")
        except OSError:
            self.close()
            raise

    def came(self, number: int, iface: str, version: int) -> None:
        if iface == "wl_output" and version >= 4:                # from 4 on it says its port
            def on_output(op: int, p: bytes) -> None:
                if op == 4:                                      # wl_output.name
                    self.names[obj] = read_string(p)
            obj = self.outputs[number] = self.bind(iface, 4, on_output, number)
        elif iface == MANAGER and version >= 2:                  # from 2 on it says if another program has it
            self.manager = self.bind(iface, 2, self.blocked, number)

    def went(self, number: int) -> None:
        self.names.pop(self.outputs.pop(number, 0), None)

    def blocked(self, _op: int, _p: bytes) -> None:
        raise OSError("another program sets the screens' colours")

    def read(self) -> bool:
        """Take what has come. Return whether the screens are others now."""
        before = list(self.names.values())
        self.dispatch(0)
        return before != list(self.names.values())

    def show(self, share: Callable[[str], float], kelvin: int) -> None:
        """Give each screen its white. `share` says for a port how much of the warmth it gets, from 0 to 1."""
        for obj, port in self.names.items():
            r, g, b = (1 - share(port) * (1 - c) for c in white(kelvin))
            self.send(self.manager, 0, struct.pack("<I9i", obj, *(round(v * 256) for v in (r, 0, 0, 0, g, 0, 0, 0, b))))
        self.send(self.manager, 1)                               # commit


class NightWatch:
    """Keeps the screens at the warmth of the settings and the hour, for the session's watch.

    Without any warmth it holds no connection, so that hyprsunset or another program can have the screens.
    """
    REST_S = 3.0                                # Hyprland's own fade back takes less

    def __init__(self) -> None:
        self.colours: Colours | None = None
        self.due: float | None = 0.0
        self.shown: object = None               # what the screens were last told
        self.said = ""

    @property
    def fd(self) -> int:
        return self.colours.sock.fileno() if self.colours else -1

    def look(self) -> None:
        """Show what the settings and the clock ask for now. The watch calls it when `due` has come and each round."""
        time.tzset()                            # the time zone can change after login
        st = load_state()
        share, wait = level(st, time.time())
        self.due = None if wait is None else time.monotonic() + wait
        if not share and not self.colours:
            return
        if not share and self.shown == 0.0:
            return self.drop()
        try:
            if not self.colours:
                self.colours, self.shown = Colours(), None
            cold = st.get("night_except") or []
            keys = screen_keys(hypr_outputs()) if cold else {}
            want = (share, st["night_warmth"], sorted(cold), sorted(self.colours.names.values())) if share else 0.0
            if want != self.shown:
                self.colours.show(lambda port: 0.0 if keys.get(port, port) in cold else share, st["night_warmth"])
                self.shown = want
            if not share:                       # let the fade end, then let go
                self.due = min(self.due or math.inf, time.monotonic() + self.REST_S)
            self.said = ""
        except (OSError, KeyError) as e:        # also while another program has them: try again soon
            self.drop()
            self.due = time.monotonic() + self.REST_S
            if self.said != str(e):
                self.said = str(e)
                say(f"night light: {e}")

    def read(self) -> None:
        """Take Hyprland's events. A screen that comes gets its warmth at once."""
        try:
            if self.colours and self.colours.read():
                self.look()
        except OSError as e:
            say(f"night light: {e}")
            self.drop()
            self.due = time.monotonic() + 1.0

    def fire(self) -> None:
        if self.due is not None and time.monotonic() >= self.due:
            self.look()

    def drop(self) -> None:
        if self.colours:
            self.colours.close()
        self.colours = self.shown = None


def describe(st: dict) -> str:
    """Return what is set, as a line for a person."""
    begin, end = map(clock, hours(st))
    lit = "on" if level(st, time.time())[0] else "off"
    text = {"on": "Night light is on", "off": "Night light is off", "auto": f"Night light comes on from {begin} to {end}. It is {lit} now"}[st["night"]]
    if st["night"] == "auto" and time.time() < st["night_turned"]:
        text += f", until {time.strftime('%H:%M', time.localtime(st['night_turned']))}"
    return f"{text}.\nWarmth: {st['night_warmth']} K"


def cmd_night(args: list[str]) -> None:
    """Handle `digitalis night`. It saves the setting, and the session's watch shows it."""
    word, rest = args[0] if args else "", args[1:]
    if not args:
        st = load_state()
        print(describe(st))
        if cold := st.get("night_except"):
            print("Not on: " + ", ".join(cold))
        return
    if word == "screen":
        if len(rest) != 2 or rest[1] not in ("on", "off"):
            usage("night")
        key = find_screen(rest[0], screens_list()["screens"])["key"]
        with state_change() as st:
            others = [k for k in st.get("night_except") or [] if k != key]
            st["night_except"] = others if rest[1] == "on" else [*others, key]
    elif word == "warmth":
        if len(rest) != 1:
            usage("night")
        low, high = NIGHT_WARMTH
        number = rest[0].upper().removesuffix("K")
        if not number.isdecimal() or not low <= int(number) <= high:
            raise NoSuch(f"The warmth is a number from {low} to {high}, not {rest[0]!r}. The lower, the warmer.")
        with state_change() as st:
            st["night_warmth"] = int(number)
    elif word == "auto" and len(rest) in (0, 2):
        times = [minutes(t) for t in rest]
        if None in times or len(times) == 2 and times[0] == times[1]:
            raise NoSuch("The hours are two times of day, such as: digitalis night auto 20:00 7:00")
        with state_change() as st:
            st["night"], st["night_turned"] = "auto", 0
            if times:
                st["night_hours"] = "-".join(map(clock, times))
        print(describe(st).splitlines()[0])
    elif word in ("on", "off", "toggle") and not rest:
        now = time.time()
        with state_change() as st:
            if word != "toggle":
                st["night"], st["night_turned"] = word, 0
            elif st["night"] == "auto":
                # Until the hours next change it. A second time takes that back.
                st["night_turned"] = 0 if now < st["night_turned"] else math.ceil(now + by_hours(st, now)[2])
            else:
                st["night"] = "off" if st["night"] == "on" else "on"
        print("on" if level(st, now)[0] else "off")
    else:
        usage("night")
    tell("idle", signal.SIGUSR1)                # the session's watch reads the settings again
