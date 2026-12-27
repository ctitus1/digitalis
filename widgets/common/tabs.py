"""The bar's workspace tabs: what each one shows, and how they share the room there is.

Waybar's own workspaces module has no limit: enough windows pushed the clock and power off the right
edge. So each tab is a custom module (custom/ws1 … ws10, the two special workspaces, one for any
other) that follows the file DIR/<output>/<slot> with `tail -F`. Waybar tells it the output in
WAYBAR_OUTPUT_NAME, and hides a module whose text is empty. One Watcher, a thread of `digitalis
bar`, listens to Hyprland and rewrites the files.

If room runs out, a tab steps down, the quiet ones first and the active one last (fit):

    full       01 ▣ ▣ ◍         one icon for each window, up to FULL_MAX
    merged     01 ▣³ ◍ +2       one icon for each app with a small count, MERGED_MAX at most
    count      01 ⁷             the number, and how many windows

Then the empty tabs go. If the bar is still too wide, readouts give way in the order of STEPS. The
last are the two names on it, the desktop's and the mode's (widgets/bar/name.sh). The
room is read from Waybar's accessibility tree, and only if the tabs want more than is always free.
"""
from __future__ import annotations

import contextlib
import html
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import threading
import time
from collections import namedtuple
from pathlib import Path

from common import env as _env
from common import hw, procs, xpopup
from common.labels import unseen
from common import hypr as ipc
from common.panels import DND_MARK, OWN_MARK, SCREENS_MARK
from common.protocol import BAR_CLAUDE, BAR_KBD, BAR_MODE, BAR_OWN, BAR_SCREENS
from common.runfiles import is_bar

RUN = _env.runtime_dir()
DIR = RUN / "ws"          # <output>/<slot>, the file that a module follows
# <output>: "title", "idle" (NOT PLAYING) or "": what the media module would show there.
WANT = DIR / "want"
ICON_FONT = "Symbols Nerd Font"

# key: (glyph, size in px, rise in Pango units (1024 = 1 px), advance in px at that size)
# The glyphs come from fonts with different heights. At these sizes each one is 12 or 13 device px
# high, like the digits, and centred on them. Measure on the live bar (GTK 3 draws it at scale 2 on
# a screen at 1.25): a calculation with Pango was wrong by up to 3 px.
ICONS = {
    "terminal":  ("", 11, 1152, 11.0),
    "half":      ("", 10.5, 1536, 10.2),      # Claude Code working (its spinner)
    "asterisk":  ("", 12, 960, 8.0),          # Claude Code waiting for the user
    "firefox":   ("\U000f0239", 11, 1344, 8.8),
    "web":       ("\U000f059f", 11, 1344, 8.8),
    "files":     ("\U000f024b", 13, 768, 11.0),
    "code":      ("\U000f0a1e", 11, 1344, 8.8),
    "steam":     ("\U000f04d3", 11, 1344, 8.8),
    "discord":   ("\U000f066f", 10.5, 1344, 8.8),
    "spotify":   ("\U000f04c7", 11, 1344, 8.8),
    "bluetooth": ("\U000f00af", 11.5, 1344, 6.2),
    "network":   ("\U000f06f3", 11, 1344, 8.8),
    "volume":    ("\U000f057e", 13, 576, 10.2),
    "picture":   ("\U000f02e9", 12, 960, 9.4),        # the wallpaper manager
    "screens":   ("\U000f0379", 11, 1344, 8.8),
}
WALL_MANAGER, SCREENS_WINDOW = "digitalis.wallpaper", "digitalis.screens"
OWN_WINDOWS = (WALL_MANAGER, SCREENS_WINDOW)    # the digitalis.* windows that are no terminals
TERM = re.compile(r".*ghostty.*|kitty|digitalis\..*")
RULES = [(re.compile(p), k) for p, k in (
    (r"firefox.*", "firefox"), (r"brave-browser|chromium.*|google-chrome.*", "web"),
    (r".*[Nn]autilus", "files"), (r"code|Code|code-url-handler", "code"), (r"steam|steam_app_.*", "steam"),
    (r"discord|vesktop", "discord"), (r"[Ss]potify", "spotify"), (r"blueman-manager", "bluetooth"),
    (r"nm-connection-editor", "network"), (r".*pavucontrol.*", "volume"), (re.escape(WALL_MANAGER), "picture"),
    (re.escape(SCREENS_WINDOW), "screens"))]
SPINNER = "◐◓◑◒"

FULL_MAX = 5              # windows that a tab shows one by one
MERGED_MAX = 4            # apps in a merged tab, the last one as +N
PERSISTENT = 5            # workspaces 1 … 5 keep their tab when empty
NUMBERED = 10             # custom/ws1 … ws10
SPECIAL = {"dropdown": "SH", "scratch": "SC"}
SLOTS = [*SPECIAL, *map(str, range(1, NUMBERED + 1)), "more"]
# A tab that shows a name starts with this. BarSpace tells it by that from a reading of the user's own.
NAME_MARK = "\u200c"
NAME_MOST = 8             # characters of a workspace's name
# px between a tab's icons, from ink to ink: the icons have no side bearings.
GAP = 5
# A tab's padding (7 + 7) and margin (1 + 1), as in waybar-style.css.
PAD = 16
DIGITS = 13.2             # two digits and their tracking
LETTER = 8.2              # a capital with its tracking, on average
BADGE = 5.2               # one small digit of a count


class Step(namedtuple("Step", "key text px signal of", defaults=("", 0, None, ""))):
    """A readout that can give way.

    key: its name in `fit`, which it looks for with bar_fit() (lib/digitalis/bar_text.py).
    text: what it says at its widest. The first word is the one by which it's found on the bar.
    px: the width of that text on the bar, for as long as the bar hasn't been asked. tools/dev width
        measures it, and tests/quick/test_bar_room.py compares.
    signal: has Waybar run it again as it gives way or returns. A stream follows `fit` by itself.
    of: the readout that it's a part of, if it can give way alone.
    """

    @property
    def word(self) -> str:
        return self.text.partition(" ")[0]


# What gives way when the bar is too wide, in this order. Those after "title" do so only on a very
# narrow or a very full bar. The clock, battery, volume and power always stay. A figure of
# the system module is also in SYSTEM (lib/digitalis/bar_modules.py).
READINGS = (
    Step("kbd", "KBD flow", 69, BAR_KBD),
    Step("brt", "BRT 100%", 79),
    Step("llm", "LLM Qwen3", 85),
    Step("igpu", "IGPU 100%", 83, of="system"),
    Step("dgpu", "DGPU 100%", 87, of="system"),
    Step("temp", "TEMP 100°", 80, of="system"),
    Step("claude", "CLAUDE 100%", 101, BAR_CLAUDE),
    Step("rates", "↓340K ↑12K", 71, of="net"),
    Step("own", "", 120, BAR_OWN),               # the user's, on whichever side
    Step("title"),
    Step("system", "CPU 88% MEM 88%", 143),
    Step("transport"),
    Step("net", "NET on", 57),
    Step("screens", f"{SCREENS_MARK}  2", 38, BAR_SCREENS),
    Step("names", "", 130, BAR_MODE),            # DIGITALIS and SODIUM, which get short
)
STEPS = tuple(s.key for s in READINGS)
WORDS = {s.word: s.key for s in READINGS if s.text and not s.of}
GUESS = {s.key: s.px for s in READINGS if s.px}
SIGNALS = {s.key: s.signal for s in READINGS if s.signal}
# DGPU is only GPU on a computer that shows no IGPU.
SYSTEM_WORDS = {s.word: s.key for s in READINGS if s.of == "system"} | {"GPU": "dgpu"}
# The right side without any of those, as a guess: BT, VOL, BAT, three icons, clock, mode, power.
REST = 580
# What is left of the mode tab without its name, and what the logo saves as one letter.
MODE_SHORT, LOGO_SAVES = 33, 77
# How many characters a reading of the user's own shows (widgets/bar/own.sh), and the … after them.
OWN_MOST = 40
# px to spare before a readout comes back, or it would come and go at the limit.
SLACK = 24
IDLE_TITLE = 104          # NOT PLAYING
# The most that the rest of the bar can take: the right side, the logo, and the media buttons. On the
# right, each readout is at its widest, with a recording, MIC, PERF, three tray icons, a layout and Do not disturb. What the screen has left
# after these is always free for the tabs, without asking.
# A clock in the user's own format adds its width to both (Watcher's `extra`).
RIGHT_MOST, LEFT_FIXED, TRANSPORT = REST + sum(px for key, px in GUESS.items() if key not in ("own", "names")) + 370, 116, 75
# Seconds between two looks at the room while it is short: at first, and at most. A tray icon, a
# recording or a longer readout takes room without an event of Hyprland.
RECHECK = (4.0, 10.0)
RETRY = 1.0               # while the bar can't be asked, or still fills
# Seconds after which a bar counts as full although a reading that it should have isn't there.
FILL = 10.0
# Seconds between two looks at the screens' sizes while no room is short. A mode or scale that is
# set with `hyprctl keyword` brings no event.
SCREENS = 10.0
# After an event that was drawn at once, more are drawn QUIET seconds after the last of them, but at
# most SETTLE seconds after the first. See Watcher.follow.
QUIET, SETTLE = 0.03, 0.06
THAW_CLASS = "digitalis-thaw"   # widgets/thaw's 1 x 1 window, there for 10 ms
# px kept for the title of the song, enough to read. bar_media drops it under 110.
MEDIA_KEEP = 126
# The title's label starts with this where the word PLAYING has given way (bar_media).
TITLE_MARK = "\u2060"


def layout_code(layouts: str, on: int) -> str:
    """Return the short name of a keyboard layout, "" if it's the only one.

    layouts: the value of Hyprland's kb_layout. Two of one country get a number.
    """
    names = [n.strip() for n in layouts.split(",")]
    if len(names) < 2 or not 0 <= on < len(names):
        return ""
    return names[on].upper() + (f" {names[:on + 1].count(names[on])}" if names.count(names[on]) > 1 else "")


def kern(px: float) -> str:
    return f"<span letter_spacing='{round(px * 1024)}'>\u200b</span>"


def icon_key(cls: str, title: str) -> str:
    """Return the icon of a window: a key of ICONS, or "" for the plain dot.

    "c" with one character is a terminal whose title starts with that symbol, which is shown.
    """
    if TERM.fullmatch(cls or "") and cls not in OWN_WINDOWS:
        t = title or ""
        if len(t) > 1 and t[1] == " " and not " " <= t[0] <= "~":
            if t[0] in SPINNER:
                return "half"
            if t[0] == "✳":
                return "asterisk"
            # No emoji from U+1F000: their font is taller than the bar.
            if ord(t[0]) < 0x1F000 and t[0].isprintable() and plain(t[0]):
                return "c" + t[0]
        return "terminal"
    for rx, key in RULES:
        if rx.fullmatch(cls or ""):
            return key
    return ""


_PLAIN: dict[str, bool] = {}


def plain(ch: str) -> bool:
    """Return whether a character has a plain text form, which icon() asks for with VS15.

    Some below U+1F000 are emoji by default, such as ⚡ ✅ ✨ ⏳. ✅ and ✨ exist only in colour,
    and on the bar colour means state. Pango is asked once for each character.
    """
    if ch not in _PLAIN:
        try:
            import cairo
            import gi
            gi.require_version("Pango", "1.0")
            gi.require_version("PangoCairo", "1.0")
            from gi.repository import Pango, PangoCairo
            layout = PangoCairo.create_layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)))
            layout.set_font_description(Pango.FontDescription.from_string(f"sans, {ICON_FONT} 9px"))
            layout.set_text(ch + "\ufe0e", -1)
            run = layout.get_iter().get_run_readonly()
            family = run.item.analysis.font.describe().get_family() if run else ""
            _PLAIN[ch] = "emoji" not in family.lower()
        except Exception:  # noqa: BLE001 - without Pango, keep the character
            _PLAIN[ch] = True
    return _PLAIN[ch]


def icon(key: str) -> tuple[str, float]:
    """Return an icon's markup and its width in px."""
    if key in ICONS:
        g, size, rise, adv = ICONS[key]
        return f"<span font='{ICON_FONT} {size}px' rise='{rise}' letter_spacing='0'>{g}</span>", adv
    if key.startswith("c"):
        # Any font may supply it. At the digits' size, the taller line of a fallback font moved the
        # tab's text up by a pixel. VS15 asks for the text form.
        return f"<span font_desc='12px' letter_spacing='0'>{html.escape(key[1])}\ufe0e</span>", 9.5
    # Any other window is a small dot. This is Font Awesome's circle, because Barlow's middle dot,
    # raised to the centre of the digits, made the line taller.
    return f"<span font='{ICON_FONT} 3px' rise='3500' letter_spacing='0'>\uf111</span>", 3.0


def badge(n: int, display: str) -> tuple[str, float]:
    """Return the markup and width of a small raised count."""
    s = str(n)
    return (f"{kern(1.5)}<span font_desc='{display}, SemiBold 9px' rise='3072' alpha='82%' letter_spacing='0'>{s}</span>",
            1.5 + BADGE * len(s))


def tab(label: str, keys: list[str], level: int, display: str) -> tuple[str, float]:
    """Return a tab's markup and its width in px, with padding and margin.

    Level 0 is full, 1 merged, 2 the count.
    """
    out, w = [html.escape(label)], PAD + (DIGITS if label.isdigit() else LETTER * (len(label) - 1) if label.startswith(NAME_MARK) else DIGITS + 2.4)
    if not keys:
        return out[0], w
    # One dot is no wider than its count, so it stays.
    if level >= 2 and not (len(keys) == 1 and icon(keys[0])[1] < BADGE):
        m, bw = badge(len(keys), display)
        return out[0] + kern(1) + m, w + 1 + bw
    if level == 0:
        cells = [(k, 1) for k in keys]
    else:
        seen: dict[str, int] = {}
        for k in keys:
            seen[k] = seen.get(k, 0) + 1
        cells = list(seen.items())
    more = 0
    if level == 1 and len(cells) > MERGED_MAX:
        more = sum(n for _, n in cells[MERGED_MAX - 1:])
        cells = cells[:MERGED_MAX - 1]
    for k, n in cells:
        m, iw = icon(k)
        out.append(kern(GAP) + m)
        w += GAP + iw
        if n > 1:
            m, bw = badge(n, display)
            out.append(m)
            w += bw
    if more:
        s = f"+{more}"
        out.append(f"{kern(GAP)}<span font_desc='{display}, SemiBold 10.5px' rise='1230' alpha='82%' letter_spacing='0'>{s}</span>")
        w += GAP + 5.6 * len(s)
    return "".join(out), w


def name_label(name: str) -> str:
    """Return the label for a workspace with a name, in capitals like SC, and cut short."""
    name = " ".join(name.split()).upper()
    return NAME_MARK + (name if len(name) <= NAME_MOST else name[:NAME_MOST - 1].rstrip() + "…")


def start_level(keys: list[str]) -> int:
    return 0 if len(keys) <= FULL_MAX else 1


def fit(tabs: list[dict], budget: float, display: str) -> None:
    """Give each tab its markup ("text") and width ("w") so that together they fit `budget` px.

    Each tab has a label, keys and a rank: 0 for the active one, 1 for one that is urgent or visible
    on another screen, 2 for the rest. The highest rank steps down first. Then the empty tabs go,
    from the highest number down (their text is ""), and last the counts. If all of that isn't
    enough, the tabs stay wider than the budget.
    """
    for t in tabs:
        t["level"] = start_level(t["keys"])
        t["text"], t["w"] = tab(t["label"], t["keys"], t["level"], display)
    total = sum(t["w"] for t in tabs)
    while total > budget:
        # The next step down of each tab that has one, and how much it saves.
        steps = []
        for t in tabs:
            if t["keys"] and t["level"] < 2:
                text, w = tab(t["label"], t["keys"], t["level"] + 1, display)
                if w < t["w"]:
                    steps.append((t["rank"], -t["level"], t["w"] - w, id(t), t, text, w))
                else:
                    t["level"] += 1                 # two different icons merge to the same two
        if not steps:
            if any(t["keys"] and t["level"] < 2 for t in tabs):
                continue
            break
        # The quiet tabs come first. All of them merge before one is cut to its count, and the one
        # that saves the most goes first.
        *_, t, text, w = max(steps)
        total += w - t["w"]
        t["level"], t["text"], t["w"] = t["level"] + 1, text, w
    for t in reversed(tabs):
        if total <= budget:
            break
        if not t["keys"] and t["rank"] == 2:
            total -= t["w"]
            t["text"], t["w"] = "", 0.0
    # Last the counts, those of one rank together.
    for rank in (2, 1, 0):
        for t in tabs:
            if total > budget and t["rank"] == rank and t["keys"] and t["level"] == 2:
                text, w = tab(t["label"], [], 0, display)
                t["saves"], t["level"], t["text"], t["w"] = t["w"] - w, 3, text, w
        total -= sum(t.pop("saves", 0) for t in tabs)


TITLES = ("PLAYING", "PAUSED", "NOT PLAYING", TITLE_MARK)      # how the text of the media title starts
MEDIA_GLYPHS = "\U000f04ae\U000f03e4\U000f040a\U000f04ad"         # prev, pause, play, next


class BarSpace:
    """Where the bar's labels are and how much of it is free, from Waybar's accessibility tree.

    It asks over GDBus and never over libatspi, which isn't thread-safe: GTK's main loop serves its
    connection too, and both deadlock when the bar restarts. Only Waybar is asked, with a timeout of
    TIMEOUT ms for each call, so another app that hangs can't hold it up. The answer is None if the
    bar can't be asked, for example while it starts. One thread at a time.
    """

    ROOT = "/org/a11y/atspi/accessible/root"
    ACC, COMP = "org.a11y.atspi.Accessible", "org.a11y.atspi.Component"
    LABEL, WINDOW, TIMEOUT = 29, 1, 400                      # ATSPI_ROLE_LABEL, ATSPI_COORD_TYPE_WINDOW
    TREE_S = 60.0
    # The label of a tab: its number ("01" … "10", "11" or "+2" for those past ten, SH, SC), then
    # nothing or the zero-width space that its icons start with. Or a name after NAME_MARK.
    TAB = re.compile(NAME_MARK + r"|(\d{2,}|\+\d+|" + "|".join(SPECIAL.values()) + r")(\u200b|$)")

    def __init__(self) -> None:
        self.bus = None
        self.bar: tuple[int, str] | None = None        # Waybar's PID, and its name on the accessibility bus
        self.roles: dict[str, int] = {}
        self.gi = None
        self.ctx = None                                 # a main context for `bus` alone
        self.title_at: list[list] = []                  # [window, its boxes, the title's label or None]
        self.tree: list[tuple] = []                     # (window, its boxes, labels left, labels right)
        self.tree_at = 0.0
        self.windows: list[str] = []                    # the bar's windows when the tree was walked
        self.held: tuple[dict, list] | None = None      # the last look: where the boxes were, and the answer
        self.held_at = 0.0

    def call(self, dest: str, path: str, iface: str, method: str, args, rtype: str):
        Gio, GLib = self.gi
        if self.bus is None or self.bus.is_closed():
            session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            addr = session.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None,
                                     GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, self.TIMEOUT, None).unpack()[0]
            # In a context that forget() runs. `digitalis bar` has no main loop, and each closed one stayed: 9 KB.
            self.ctx.push_thread_default()
            try:
                self.bus = Gio.DBusConnection.new_for_address_sync(
                    addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                    None, None)
            finally:
                self.ctx.pop_thread_default()
        return self.bus.call_sync(dest, path, iface, method, args, GLib.VariantType(rtype),
                                  Gio.DBusCallFlags.NO_AUTO_START, self.TIMEOUT, None).unpack()

    def forget(self) -> None:
        """Start afresh with the next question, over a new connection.

        Close this one: the error that led here refers to it, and Python can keep both for hours.
        """
        bus, self.bus, self.bar, self.tree, self.title_at = self.bus, None, None, [], []
        if bus is not None:
            with contextlib.suppress(self.gi[1].Error):      # closed already
                bus.close_sync(None)
            while self.ctx.iteration(False):                # it lasts until its context has said so
                pass

    def kids(self, path: str) -> list[str]:
        """Return the children of a part of the bar, each once. Waybar can name one twice."""
        return list(dict.fromkeys(p for _, p in self.call(self.bar[1], path, self.ACC, "GetChildren", None, "(a(so))")[0]))

    def extents_and_names(self, paths: list[str], named: list[str]) -> tuple[dict, dict]:
        """Return where each of `paths` is and what each of `named` says, by path.

        All questions go out together and are waited for once. One after another, they woke Waybar
        and this process once for each. The first failed call is raised.
        """
        Gio, GLib = self.gi
        at: dict[str, tuple] = {}
        names: dict[str, str] = {}
        answered, failed = [], []

        def ask(path: str, iface: str, method: str, args, rtype: str, into: dict) -> None:
            def done(bus, res) -> None:
                answered.append(path)
                try:
                    into[path] = bus.call_finish(res).unpack()[0]
                except GLib.Error as e:
                    failed.append(e)
            self.bus.call(self.bar[1], path, iface, method, args, GLib.VariantType(rtype),
                          Gio.DBusCallFlags.NO_AUTO_START, self.TIMEOUT, None, done)
        self.ctx.push_thread_default()
        try:
            win = GLib.Variant("(u)", (self.WINDOW,))
            for p in paths:
                ask(p, self.COMP, "GetExtents", win, "((iiii))", at)
            for p in named:
                ask(p, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (self.ACC, "Name")), "(v)", names)
            while len(answered) < len(paths) + len(named):       # each call has a timeout
                self.ctx.iteration(True)
        finally:
            self.ctx.pop_thread_default()
        if failed:
            raise failed[0]
        return at, names

    def find(self) -> None:
        Gio, GLib = self.gi
        if self.bar and is_bar(self.bar[0]):            # it still runs, so don't scan
            return
        want = {p for p in procs.everyone() if is_bar(p)}
        self.bar, self.roles = None, {}
        if not want:
            return
        for name, _ in self.call("org.a11y.atspi.Registry", self.ROOT, self.ACC, "GetChildren", None, "(a(so))")[0]:
            try:
                pid = self.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                                "GetConnectionUnixProcessID", GLib.Variant("(s)", (name,)), "(u)")[0]
            except GLib.Error:
                continue
            if pid in want:
                self.bar = (pid, name)
                return

    def connect(self) -> bool:
        """Find the bar, and return whether there is one to ask."""
        if self.gi is None:
            from gi.repository import Gio, GLib
            self.gi, self.ctx = (Gio, GLib), GLib.MainContext.new()
        had = self.bar
        self.find()
        if self.bar != had:
            self.title_at, self.tree = [], []
        return self.bar is not None

    def leaves(self, path: str) -> list[str]:
        """Return the labels in a part of the bar, hidden ones too: Waybar makes all at start."""
        found, stack = [], [(path, 0)]
        while stack:
            path, depth = stack.pop()
            role = self.roles.get(path)
            if role is None:
                role = self.roles[path] = self.call(self.bar[1], path, self.ACC, "GetRole", None, "(u)")[0]
            if role == self.LABEL:
                found.append(path)
            elif depth < 14:
                stack.extend((k, depth + 1) for k in self.kids(path))
        return found

    def bars(self, room: bool = False) -> list[tuple[int, int, list[tuple[int, int, str]], list[tuple[int, int, str]]]] | None:
        """Return what each bar window holds, or None if the bar can't be asked.

        For each window: its width, the width of its centre and right side, and the visible labels
        on the left and on the right as (x, width, text). Centre and right are measured whole. They
        are two of the three boxes in the window's one box.

        With `room`, the words may be old: while no box has another width, the last answer holds for
        TREE_S. The walk that finds the labels asks over 100 times, one by one, so it is only for
        another bar window and for a change after TREE_S.
        """
        try:
            if not self.connect():
                return None
            now = time.monotonic()
            outer = None
            if self.tree and self.kids(self.ROOT) == self.windows:
                outer, _ = self.extents_and_names([p for f, boxes, *_ in self.tree for p in (f, *boxes)], [])
                same = self.held is not None and self.held[0] == outer
                if room and same and now - self.held_at < self.TREE_S:
                    return self.held[1]
            if outer is None or not same and now - self.tree_at > self.TREE_S:
                self.tree, self.tree_at, self.windows = [], now, self.kids(self.ROOT)
                for fpath in self.windows:
                    top = self.kids(fpath)
                    boxes = self.kids(top[0]) if len(top) == 1 else []
                    if len(boxes) >= 2:                 # otherwise it isn't built like a bar
                        self.tree.append((fpath, boxes, self.leaves(boxes[0]), self.leaves(boxes[-1])))
            asked = [p for f, boxes, left, right in self.tree for p in (f, *boxes, *left, *right)]
            at, names = self.extents_and_names(asked, [p for *_, left, right in self.tree for p in (*left, *right)])

            def seen(p: str) -> bool:
                return at[p][0] >= 0 and at[p][2] > 0

            def texts(paths: list[str]) -> list[tuple[int, int, str]]:
                return sorted((at[p][0], at[p][2], names[p] or "") for p in paths if seen(p))
            got = [(at[f][2], sum(at[b][2] for b in boxes[1:] if seen(b)), texts(left), texts(right))
                   for f, boxes, left, right in self.tree]
            self.held, self.held_at = ({p: at[p] for f, boxes, *_ in self.tree for p in (f, *boxes)}, got), now
            return got
        except Exception:  # noqa: BLE001 - no accessibility bus, or the bar restarts
            self.forget()
            return None

    def title_room(self, screen: float = 0) -> int | None:
        """Return the px that the bar gives the media title's module, with its padding.

        That is the window's width without everything else in it. bar_media.TitleScroller draws the
        title to fit, because Waybar would cut a title of fixed width with a "…" while it scrolls.
        The places of the boxes and of the label are kept, so this is a few calls.

        `screen` is the width of the bar that is meant. The narrowest counts if two are alike, or if
        it is 0 (not known). None means that the bar can't be asked.
        """
        try:
            if not self.connect():
                return None
            Gio, GLib = self.gi
            n = self.bar[1]
            win = GLib.Variant("(u)", (self.WINDOW,))

            kids = self.kids

            def seen(at: tuple[int, int, int, int]) -> int:
                """Return the width of what is at `at`, 0 if it is hidden."""
                return at[2] if at[0] >= 0 and at[2] > 0 else 0

            def width(path: str) -> int:
                return seen(self.call(n, path, self.COMP, "GetExtents", win, "((iiii))")[0])

            def is_title(name: str | None) -> bool:
                return (name or "").startswith(TITLES)

            def title(path: str) -> bool:
                return is_title(self.call(n, path, "org.freedesktop.DBus.Properties", "Get",
                                          GLib.Variant("(ss)", (self.ACC, "Name")), "(v)")[0])

            def label(left: str) -> str | None:
                """Return the visible label in the left box that reads like a title, or None."""
                stack = [left]
                while stack:
                    path = stack.pop()
                    role = self.roles.get(path)
                    if role is None:
                        role = self.roles[path] = self.call(n, path, self.ACC, "GetRole", None, "(u)")[0]
                    if role == self.LABEL:
                        if width(path) and title(path):
                            return path
                    else:
                        stack.extend(kids(path))
                return None

            if not self.title_at:
                for fpath in kids(self.ROOT):
                    top = kids(fpath)
                    boxes = kids(top[0]) if len(top) == 1 else []
                    if len(boxes) >= 2:
                        self.title_at.append([fpath, boxes, None])
            asked = [p for fpath, boxes, lab in self.title_at for p in (fpath, *boxes, *([lab] if lab else ()))]
            at, names = self.extents_and_names(asked, [lab for *_, lab in self.title_at if lab])
            rooms = []
            for kept in self.title_at:
                fpath, boxes, lab = kept
                taken = seen(at[lab]) if lab and is_title(names[lab]) else 0
                if not taken:
                    lab = kept[2] = label(boxes[0])
                    taken = width(lab) if lab else 0
                room = seen(at[fpath]) - sum(seen(at[b]) for b in boxes) + taken
                rooms.append((abs(seen(at[fpath]) - screen) if screen else 0, room))
            near = min((off for off, _ in rooms), default=0)
            return min((room for off, room in rooms if off <= near + 1), default=None)
        except Exception:  # noqa: BLE001 - no accessibility bus, or the bar restarts
            self.forget()
            return None


EVENTS = {"workspace", "workspacev2", "focusedmon", "focusedmonv2", "activespecial", "activespecialv2",
          "openwindow", "closewindow", "movewindow", "movewindowv2", "createworkspace", "createworkspacev2",
          "destroyworkspace", "destroyworkspacev2", "moveworkspace", "moveworkspacev2", "renameworkspace",
          "monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2", "configreloaded"}


def follow_folder(path: Path) -> int:
    """Return a file descriptor that is readable once a file in `path` was replaced.

    -1 means that there is no inotify. Then the room is looked at only by the clock.
    """
    try:
        import ctypes
        path.mkdir(parents=True, exist_ok=True)
        libc = ctypes.CDLL(None, use_errno=True)
        fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
        if fd >= 0 and libc.inotify_add_watch(fd, os.fsencode(path), 0x8 | 0x80) < 0:     # IN_CLOSE_WRITE | IN_MOVED_TO
            os.close(fd)
            fd = -1
        return fd
    except (OSError, AttributeError):
        return -1


def follow_backlight(dev: Path, said) -> None:
    """Call said(per cent) now and at each change of the panel's brightness. This never returns.

    The kernel wakes a poll on actual_brightness whoever changed it: a key, a panel, the firmware.
    """
    most = int((dev / "max_brightness").read_text())
    with open(dev / "actual_brightness") as f:
        p = select.poll()
        p.register(f, select.POLLPRI | select.POLLERR)
        while True:
            f.seek(0)
            f.read()
            said(round(int((dev / "brightness").read_text()) * 100 / max(1, most)))
            p.poll(30000)


def lines_of(program: str, *args: str) -> subprocess.Popen:
    """Start a program that ends with this one, to read what it prints. OSError if it isn't installed."""
    if not shutil.which(program):
        raise FileNotFoundError(program)
    tied = ["setpriv", "--pdeathsig", "TERM"] if shutil.which("setpriv") else []
    return subprocess.Popen([*tied, program, *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def follow_dnd(said) -> None:
    """Call said(whether Do not disturb is on) now and at each change. Returns if D-Bus can't be followed.

    mako says when its modes change, whoever changed them, and forgets them when it ends. Asking must
    not start it: the session does that, with its settings.
    """
    name, path, iface = "org.freedesktop.Notifications", "/fr/emersion/Mako", "fr.emersion.Mako"
    rules = (f"type='signal',path='{path}',member='PropertiesChanged'",
             f"type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='{name}'")

    def ask() -> None:
        r = subprocess.run(["busctl", "--user", "--auto-start=no", "get-property", name, path, iface, "Modes"],
                           capture_output=True, text=True, timeout=5)
        said('"dnd"' in r.stdout.split())
    with lines_of("dbus-monitor", "--session", *rules) as p:
        # The first signals are the monitor's own name: it listens from then on.
        for line in p.stdout:
            if line.startswith("signal"):
                with contextlib.suppress(subprocess.TimeoutExpired):
                    ask()


def microphones(objects: list, in_use: dict[int, bool]) -> str:
    """Return "live", "muted", or "" while no program listens to a microphone.

    objects is what pw-dump says has changed. in_use keeps the microphones that somebody listens to,
    by ID, and whether each is muted. PipeWire runs a source only for a listener. One that records
    what the speakers play (cava) has a sink for its source, so it doesn't count.
    """
    for o in objects:
        info = o.get("info") or {}                      # null: it is gone
        if str((info.get("props") or {}).get("media.class", "")).startswith("Audio/Source") and info.get("state") == "running":
            in_use[o["id"]] = any(p.get("mute") for p in (info.get("params") or {}).get("Props") or ())
        else:
            in_use.pop(o.get("id"), None)
    return "" if not in_use else "muted" if all(in_use.values()) else "live"


class DefaultMic:
    """Which microphone is the default, and whether it is muted.

    Each one has a mute of its own. So a headset that connects would be live in a call where the
    person has muted the microphone before it, and they'd go on believing that nobody hears them.
    """

    def __init__(self) -> None:
        self.there: dict[int, tuple[str, bool]] = {}     # ID -> its name, and whether it is muted
        self.wanted = ""                                 # the default's name, which can come before the microphone
        self.now, self.muted = "", False                 # the last default that was there

    def changed(self, objects: list) -> tuple[int | None, bool]:
        """Take in what pw-dump says has changed.

        Return the ID of the microphone to mute, as it took over from a muted one, and whether to
        say that the new one is muted.
        """
        for o in objects:
            info = o.get("info") or {}                   # null: it is gone
            props = info.get("props") or o.get("props") or {}
            if props.get("metadata.name") == "default":
                for m in o.get("metadata") or ():
                    if m.get("key") == "default.audio.source":
                        self.wanted = (m.get("value") or {}).get("name", "")
            elif str(props.get("media.class", "")).startswith("Audio/Source"):
                self.there[o["id"]] = props.get("node.name", ""), any(p.get("mute") for p in (info.get("params") or {}).get("Props") or ())
            else:
                self.there.pop(o.get("id"), None)
        new = next((i for i, (name, _) in self.there.items() if name == self.wanted), None)
        if new is None:                                  # none is there, or it is on its way: the mute is remembered
            return None, False
        first, same, was, is_ = not self.now, self.wanted == self.now, self.muted, self.there[new][1]
        self.now, self.muted = self.wanted, is_
        if first or same or not (was or is_):
            return None, False
        self.muted = True
        return None if is_ else new, True


def follow_mic(said, tell=lambda _line: None) -> None:
    """Call said(what microphones() returns) now and at each change. Returns if PipeWire is gone.

    A microphone that becomes the default is muted if the last one was. tell() sends the line for
    the card that says so.
    """
    in_use: dict[int, bool] = {}
    default = DefaultMic()
    run = Path(os.environ.get("PIPEWIRE_RUNTIME_DIR") or os.environ.get("XDG_RUNTIME_DIR", ""))
    if not (run / (os.environ.get("PIPEWIRE_REMOTE") or "pipewire-0")).exists():
        return                                          # pw-dump would only start, and end
    with lines_of("pw-dump", "--monitor", "--no-colors") as p:
        lines: list[str] = []
        for line in p.stdout:                           # an array for each change, closed on a line of its own
            lines.append(line)
            if line == "]\n":
                with contextlib.suppress(ValueError):
                    objects = json.loads("".join(lines))
                    mute, muted = default.changed(objects)
                    if mute is not None:
                        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
                            subprocess.run(["wpctl", "set-mute", str(mute), "1"], timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    if muted:
                        tell("mic 1")
                    said(microphones(objects, in_use))
                lines = []
    said("")


def steps_needed(need, width: float, now: int = 0) -> int:
    """Return how many of STEPS have to go so that the bar fits `width`.

    need(k) is the px of the whole bar without the first k. `now` is how many are gone already: one
    of those comes back only with SLACK px to spare.
    """
    for k in range(len(STEPS) + 1):
        if need(k) + (SLACK if k < now else 0) <= width:
            return k
    return len(STEPS)


class Side:
    """What a bar holds besides the tabs, the title and its buttons, measured or guessed (REST)."""

    def __init__(self, first: float = LEFT_FIXED, own: float = 0, right: float | None = None,
                 shown: dict[str, float] | None = None, away: tuple = STEPS[:-1]) -> None:
        # The logo, what on the left never gives way, the right side with the user's readings from the left.
        self.first, self.own, self.right = first, own, right
        self.shown = shown or {}                                  # the parts of STEPS visible there, and their width
        self.away = away                                          # those that had given way when it was asked

    @classmethod
    def of(cls, right: float, left: list[tuple[int, int, str]], texts: list[tuple[int, int, str]], away: tuple = ()) -> "Side":
        """Return a Side from the labels that BarSpace.bars() gives."""
        tab_at = [i for i, l in enumerate(left) if BarSpace.TAB.match(l[2])]
        # The tabs stand side by side. The logo is before them, the song and own readout after.
        mine = [w for _x, w, text in left if text.startswith(OWN_MARK)]
        first = left[tab_at[0]][0] - 1 if tab_at else sum(l[:2][1] for l in left[:1]) or LEFT_FIXED
        first -= sum(w for x, w, text in left if x < first and text.startswith(OWN_MARK))
        end = left[tab_at[-1]][0] if tab_at else first
        own = sum(w for x, w, text in left if x > end and not text.startswith((*TITLES, OWN_MARK)) and text.strip()[:1] not in MEDIA_GLYPHS)
        shown: dict[str, float] = {}
        if mine or any(text.startswith(OWN_MARK) for *_, text in texts):
            shown["own"] = sum(mine) + sum(w for _x, w, text in texts if text.startswith(OWN_MARK))
        for _x, w, text in texts:
            if text.startswith(OWN_MARK):
                continue
            words = text.split()
            part = WORDS.get(words[0]) if words else None
            if part == "system":
                for word, sub in SYSTEM_WORDS.items():
                    if re.search(rf"\b{word}\b", text):
                        shown[sub] = GUESS[sub]
                        w -= GUESS[sub]
            elif part == "net" and "\u2193" in text:
                shown["rates"] = w - GUESS["net"]
                w = GUESS["net"]
            elif not part and w > MODE_SHORT + 8 and re.match(r"[^\w\s] \S", text):      # the mode's mark and its name
                part, w = "names", w - MODE_SHORT + LOGO_SAVES
            if part:
                shown[part] = w
        return cls(first, own, right + sum(mine), shown, away)


class Watcher:
    """Follows Hyprland, and keeps the files of each bar right: tabs, `fit`, `brt`, `dnd`, `mic` and `layout`.

    Each file is DIR/<output>/<slot> with one line of JSON. `fit` says which readouts give way, and
    the bar's width. Each readout reads it before it writes its own line.
    """

    def __init__(self, display: str = "sans", write=None, missing=None, extra: float = 0, own: float = 0) -> None:
        """Set up the watcher for one bar process.

        Args:
            display: The font of the labels.
            write: write(output, {slot: line}). The default is write_file().
            missing: Returns the parts of STEPS that this machine doesn't have.
            extra: The px that the right side is wider than REST and RIGHT_MOST count with.
            own: The px of the readings in the user's bar.local.json, as a guess.
        """
        self.display = display
        self.extra, self.own = extra, own
        self.write = write or self.write_file
        self.missing = missing or set
        self.space = BarSpace()
        self.lock = threading.RLock()                   # the brightness comes on a thread of its own
        self.urgent: set[str] = set()
        self.thaw: set[str] = set()                     # windows of widgets/thaw that are open now
        self.keys: dict[str, tuple[str, str]] = {}     # window address: (class, icon key)
        self.last: dict[str, dict[str, str]] = {}       # output: the lines of its files
        self.tabs: list[dict] = []                      # as last read
        self.outs: dict[str, float] = {}                # output: the width of its bar
        self.sides: dict[str, Side] = {}                # output: what its bar said last
        self.asked_at = -1e9                            # when the bar was asked
        self.answered = False                           # and whether it answered
        self.bar = 0                                    # the PID of the Waybar that answered
        self.filling: dict[str, float] = {}             # output: when its bar answered first
        self.full: set[str] = set()                     # the outputs whose bar has all its readings
        self.px: dict[str, float] = {}                  # part of STEPS: its width when last visible
        self.own_said = ""                              # what local.json said when that was measured
        self.steps: dict[str, int] = {}                 # output: how many of STEPS have given way
        # The outputs whose tabs want more than they can always have.
        self.tight: set[str] = set()
        # What a thread of its own reads, with a class: the brightness, Do not disturb and the microphone.
        self.retyped = False                 # Hyprland said that the keyboard layout has changed
        self.others = {"brt": ("", ""), "dnd": ("", ""), "mic": ("", ""), "layout": ("", "")}
        self.gone = self.missing()                      # parts that this machine doesn't have
        self.there: set[str] = set()                    # those of them that the bar has shown all the same
        self.signals: set[int] = set()                  # Waybar modules to run again (SIGNALS)
        self.resized = False                            # the screens may have changed, look again

    @staticmethod
    def write_file(out: str, lines: dict[str, str]) -> None:
        """Write the changed lines of one bar, so that Waybar draws them in one frame.

        All are written aside first, then renamed microseconds apart, and their tails wake together.
        One by one, a frame could show no active tab, or two.
        """
        folder = DIR / out
        folder.mkdir(parents=True, exist_ok=True)
        moves = []
        for slot, line in lines.items():
            tmp = folder / f".{slot}.{os.getpid()}.tmp"
            tmp.write_text(line + "\n")
            moves.append((tmp, folder / slot))
        for tmp, dest in moves:
            tmp.replace(dest)

    # what there is -----------------------------------------------------------
    @staticmethod
    def widths(mons: list[dict]) -> dict[str, float]:
        """Return the width of each screen's bar in logical px, by the name of its output."""
        return {str(m["name"]): m["height" if m.get("transform", 0) % 2 else "width"] / (m.get("scale") or 1)
                for m in mons if m.get("width") and m.get("mirrorOf", "none") in ("none", "")}

    def read(self) -> tuple[list[dict], dict[str, float]]:
        """Return the tabs in order (for fit(), with slot and class), and the bars' widths."""
        clients, mons, wss = ipc.answers("clients", "monitors", "workspaces", timeout=2)
        clients = [c for c in clients if c.get("mapped", True) and c.get("class") != THAW_CLASS and not xpopup.is_popup(c)]
        wss = {w["id"]: w for w in wss}
        self.keys = {c["address"]: (c.get("class", ""), icon_key(c.get("class", ""), c.get("title", ""))) for c in clients}
        self.urgent &= set(self.keys)
        by_ws: dict[str, list[dict]] = {}
        for c in clients:
            w = c.get("workspace") or {}
            name = str(w.get("name", ""))
            slot = name[8:] if name.startswith("special:") else str(w.get("id"))
            by_ws.setdefault(slot, []).append(c)
        focused = next((m for m in mons if m.get("focused")), mons[0] if mons else {})
        active = str((focused.get("activeWorkspace") or {}).get("id"))
        # With the drop-down terminal or the scratchpad open, that is the active tab. The workspace
        # under it is only visible: two active tabs would read as two places.
        over = str((focused.get("specialWorkspace") or {}).get("name", ""))[8:]
        shown = {str((m.get("activeWorkspace") or {}).get("id")) for m in mons}
        special_on = {str((m.get("specialWorkspace") or {}).get("name", ""))[8:] for m in mons} - {""}
        outs = self.widths(mons)
        # A workspace that is visible has been seen, so its windows aren't urgent any longer.
        self.urgent -= {c["address"] for s in shown | special_on for c in by_ws.get(s, [])}

        def one(slot: str, label: str, cls: list[str], rank: int) -> dict:
            wins = by_ws.get(slot, [])
            keys = [self.keys[c["address"]][1] for c in wins]
            if any(c["address"] in self.urgent for c in wins) and "active" not in cls:
                cls, rank = [*cls, "urgent"], min(rank, 1)
            if not wins:
                cls = [*cls, "empty"]
            return {"slot": slot, "label": label, "keys": keys, "rank": rank, "class": ["ws", *cls]}

        def stand(slot: str) -> tuple[list[str], int]:
            if slot == active:
                return ["visible" if over else "active"], 0
            return (["visible"], 1) if slot in shown else ([], 2)

        tabs = []
        for name, label in SPECIAL.items():
            if name in special_on:
                tabs.append(one(name, label, ["special", "active" if name == over else "visible"], 0))
            elif name == "scratch" and by_ws.get(name):      # put away with windows in it: the way back
                tabs.append(one(name, label, [], 2))
        extra: list[tuple[str, str, list[str], int]] = []       # (slot in by_ws, label, classes, rank)
        ids = sorted({i for i in wss if i > 0} | {int(s) for s in shown if s.lstrip("-").isdigit() and int(s) > 0}
                     | set(range(1, PERSISTENT + 1)))
        for i in ids:
            s = str(i)
            cls, rank = stand(s)
            if i <= NUMBERED:
                if i <= PERSISTENT or s in by_ws or s in shown:
                    tabs.append(one(s, f"{i:02d}", cls, rank))
            elif s in by_ws or s in shown:
                extra.append((s, s, cls, rank))
        # Those that the user has named in local.conf. Hyprland gives them numbers below 0.
        for i, name in sorted((i, str(w.get("name", ""))) for i, w in wss.items() if i < 0):
            s = name[8:] if name.startswith("special:") else str(i)
            if name.startswith("special:"):
                if s not in SPECIAL and not s.startswith("digitalis-") and (s in special_on or s in by_ws):
                    extra.append((s, name_label(s), ["special", "active" if s == over else "visible"] if s in special_on else [], 0 if s in special_on else 2))
            elif s in by_ws or s in shown:
                cls, rank = stand(s)
                extra.append((s, name_label(name), cls, rank))
        if extra:
            # Workspaces past the ten that keys reach, and those with a name, share one tab: the active one's, if any.
            cur = min(extra, key=lambda e: ("active" not in e[2], e[3]))
            t = one(cur[0], cur[1] if cur[3] < 2 or len(extra) == 1 else f"+{len(extra)}", cur[2], cur[3])
            if len(extra) > 1 and cur[3] == 2:
                t["keys"] = [k for s, *_ in extra for k in one(s, "", [], 2)["keys"]]
            t["slot"] = "more"
            tabs.append(t)
        return tabs, outs

    def measure(self) -> None:
        """Ask the bars what they hold besides the tabs. Without an answer, the last one stays."""
        got = self.space.bars(room=True)
        self.asked_at, self.answered = time.monotonic(), bool(got)
        if not got:
            return
        pid = self.space.bar[0] if self.space.bar else 0
        if pid != self.bar:
            self.bar, self.filling, self.full = pid, {}, set()
        outs = sorted(self.outs.items(), key=lambda o: o[1])
        frames = sorted(got)
        for i, (name, width) in enumerate(outs):
            # Nothing tells which window belongs to which screen, so they are matched by width, in
            # order: a bar that doesn't fit is wider than its screen. Of two alike, the fuller one
            # counts.
            mine = frames[i] if len(frames) == len(outs) else min(frames, key=lambda f: abs(f[0] - width))
            _w, right, left, texts = max((f for f in frames if abs(f[0] - mine[0]) < 1), key=lambda f: f[1])
            side = self.sides[name] = Side.of(right, left, texts, STEPS[:self.steps.get(name, 0)])
            self.px.update(side.shown)
            self.there |= side.shown.keys() & self.gone
            # CPU comes last, 1 to 2 s after the window: it is the difference of two looks.
            since = self.filling.setdefault(name, self.asked_at)
            if "system" in {*side.shown, *side.away} or self.asked_at - since > FILL:
                self.full.add(name)

    def plan(self, out: str, width: float, tabs_px: float, bare_px: float | None = None) -> tuple[int, float]:
        """Return how many of STEPS give way on this bar, and the px that the tabs may then have.

        tabs_px is the width of the tabs at their smallest, and bare_px that without the empty ones,
        which go before the names do.
        """
        side, now = self.sides.get(out) or Side(), self.steps.get(out, 0)
        # What the bar has shown counts, whatever missing() says. Counted as 0 px, it would go without
        # making room, and come back at the next look, for ever.
        gone = self.gone - self.there
        guesses = GUESS | {"own": self.own_px()}
        px = {p: 0.0 if p in gone else self.px.get(p, guess) for p, guess in guesses.items()}
        px["net"] = GUESS["net"]
        # The right side with everything on it: what it took, and what had given way by then. On a
        # bar that wasn't asked yet, REST and all of STEPS.
        full = (REST + self.extra if side.right is None else side.right) + sum(px.get(p, 0) for p in side.away if p not in side.shown)
        try:
            wants = (WANT / out).read_text().strip()
        except OSError:
            wants = ""
        title = {"title": MEDIA_KEEP, "idle": IDLE_TITLE}.get(wants, 0)

        def need(k: int) -> float:
            """Return the px of everything but the tabs, with the first k gone."""
            left = side.first + side.own + 10
            if "title" not in STEPS[:k]:
                left += title
            if "transport" not in STEPS[:k] and wants == "title":
                left += TRANSPORT
            return left + full - sum(px.get(p, 0) for p in STEPS[:k])
        k = steps_needed(lambda k: need(k) + (tabs_px if bare_px is None or k < len(STEPS) - 1 else bare_px), width, now)
        return k, width - need(k)

    def own_px(self) -> float:
        """Return the px to count for the user's own readings before the bar has shown them. 0 without any."""
        try:
            said = json.loads((RUN / "local.json").read_text())
            words = re.sub(r"<[^>]*>", "", f"{said.get('alt', '')} {said['text']}") if said["text"] else ""
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            words = ""
        if words != self.own_said:
            # Its width is another now. While it has given way, the bar can't tell which.
            self.own_said = words
            self.px.pop("own", None)
        return self.own + (24 + 8 * min(len(words), OWN_MOST + 1) if words else 0)

    @staticmethod
    def want(tabs: list[dict], level: int = 0) -> float:
        return sum(tab(t["label"], t["keys"], max(level, start_level(t["keys"])), "sans")[1] for t in tabs)

    def update(self, ask: bool = False) -> bool:
        tabs, outs = self.read()
        with self.lock:
            for name in [n for n in self.last if n not in outs]:     # unplugged: write all of it when it is back
                for kept in (self.last, self.sides, self.steps, self.filling):
                    kept.pop(name, None)
                self.full.discard(name)
            self.tabs, self.outs = tabs, outs
            return self.settle(ask)

    def settle(self, ask: bool = False) -> bool:
        """Fit the tabs of each bar to its room, and return whether something was written.

        With `ask`, the bars are asked for the room now. Otherwise only if it isn't known, or the
        last answer is older than RECHECK[1]. A switch of the workspace doesn't change the room, and
        asking would delay each redraw.
        """
        want, least = self.want(self.tabs), self.want(self.tabs, 2)
        bare = self.want([t for t in self.tabs if t["keys"] or t["rank"] < 2], 2)
        own = max(self.own_px(), self.px.get("own", 0))
        safe = {out: w - RIGHT_MOST - self.extra - own - LEFT_FIXED - TRANSPORT for out, w in self.outs.items()}
        self.tight = {out for out in self.outs if want > safe[out]}
        if self.tight and (ask or time.monotonic() - self.asked_at > RECHECK[1] or self.tight - self.sides.keys() and self.answered):
            self.gone = self.missing()
            self.measure()
        wrote = False
        for out, width in self.outs.items():
            k, budget = self.plan(out, width, least, bare) if out in self.tight else (0, want)
            was = self.steps.get(out, 0)
            if out in self.tight and self.fills(out):
                k = max(k, was)  # its readings are still to come
            self.steps[out] = k
            changed = {STEPS[i] for i in range(min(k, was), max(k, was))}
            self.signals |= {sig for part, sig in SIGNALS.items() if part in changed}
            wrote = self.put(out, width, k, budget) or wrote
        self.nudge()
        return wrote

    def soon(self) -> bool:
        """Return whether the next look can't wait: a bar is short of room, and it hasn't said all yet."""
        return bool(self.tight) and (not self.answered or any(map(self.fills, self.tight)))

    def fills(self, out: str) -> bool:
        """Return whether the bar has answered, but without all its readings: it has just started."""
        return out in self.filling and out not in self.full

    def put(self, out: str, width: float, k: int, budget: float) -> bool:
        tabs = [dict(t) for t in self.tabs]
        fit(tabs, budget, self.display)
        lines = {s: '{"text": ""}' for s in SLOTS}
        for t in tabs:
            cls = t["class"] + (["folded"] if t["level"] >= 2 and t["keys"] else [])
            if t["text"]:
                lines[t["slot"]] = json.dumps({"text": t["text"] + self.said(t), "class": cls}, ensure_ascii=False)
        lines["fit"] = json.dumps({"width": round(width, 1), "out": list(STEPS[:k])})
        lines |= {slot: self.other(out, slot) for slot in self.others}
        last = self.last.setdefault(out, {})
        changed = {slot: line for slot, line in lines.items() if last.get(slot) != line}
        if changed:
            self.write(out, changed)
            last.update(changed)
        return bool(changed)

    def nudge(self) -> None:
        """Run the modules in SIGNALS again, so that they read what has given way.

        Only a Waybar that has set its handlers gets the signal. Before that, it would end Waybar.
        """
        if not self.signals or not self.space.bar:
            return
        pid = self.space.bar[0]
        try:
            caught = next(int(ln.split()[1], 16) for ln in Path(f"/proc/{pid}/status").read_text().splitlines()
                          if ln.startswith("SigCgt:"))
            for sig in self.signals:
                n = signal.SIGRTMIN + sig
                if caught >> (n - 1) & 1:
                    os.kill(pid, n)
        except (OSError, ValueError, StopIteration):
            pass
        self.signals = set()

    @staticmethod
    def said(t: dict) -> str:
        """Return what a screen reader hears after a tab's number."""
        words = {"active": "in use", "visible": "on show", "urgent": "wants attention", "empty": "empty"}
        n = len(t["keys"])
        said = [words[c] for c in t["class"] if c in words] + ([f"{n} window{'s' * (n > 1)}"] if n else [])
        return unseen("\u200b" + "".join(f", {w}" for w in said)) if said else ""

    def other(self, out: str, slot: str) -> str:
        text, cls = self.others[slot]
        return json.dumps({"text": "" if slot in STEPS[:self.steps.get(out, 0)] else text, "class": cls}, ensure_ascii=False)

    def tell(self, slot: str, text: str, cls: str = "") -> None:
        """Write one of `others` on every bar that shows it."""
        with self.lock:
            self.others[slot] = text, cls
            for out in self.outs:
                line, last = self.other(out, slot), self.last.setdefault(out, {})
                if last.get(slot) != line:
                    self.write(out, {slot: line})
                    last[slot] = line

    def brightness(self, percent: int) -> None:
        """Write the brightness readout, in the same markup as the others on the bar."""
        self.tell("brt", f"<span font_desc='{self.display}, SemiBold 12.667px' letter_spacing='800' alpha='78%'>BRT</span> {percent}%")

    def dnd(self, on: bool) -> None:
        self.tell("dnd", DND_MARK + unseen(" Do not disturb is on") if on else "")

    def mic(self, how: str) -> None:
        alpha = "" if how == "muted" else " alpha='78%'"
        self.tell("mic", f"<span font_desc='{self.display}, SemiBold 12.667px' letter_spacing='800'{alpha}>MIC</span> {how}" if how else "", how)

    def keyboard(self) -> None:
        """Write which keyboard layout is on, if there is more than one."""
        there = ipc.get("devices", 2)
        if boards := there.get("keyboards") if isinstance(there, dict) else None:
            board = next((b for b in boards if b.get("main")), boards[0])
            code = layout_code(board.get("layout", ""), board.get("active_layout_index", 0))
            # The space without a width is in the values' font, and puts the code on their line.
            self.tell("layout", f"<span font_desc='{self.display}, SemiBold 12.667px' letter_spacing='800' alpha='78%'>{html.escape(code)}</span>\u200b"
                      + unseen(f" keyboard layout: {board.get('active_keymap', '')}") if code else "")

    # what changes it ---------------------------------------------------------
    def relevant(self, line: str) -> bool:
        name, _, data = line.partition(">>")
        if name == "openwindow" and data.split(",", 3)[2:3] == [THAW_CLASS]:
            self.thaw.add("0x" + data.split(",", 1)[0])  # from widgets/thaw, on each switch
            return False
        if name in ("closewindow", "movewindow", "movewindowv2") and "0x" + data.split(",", 1)[0] in self.thaw:
            if name == "closewindow":
                self.thaw.discard("0x" + data)
            return False
        self.retyped = self.retyped or name in ("activelayout", "configreloaded")
        if name in EVENTS:
            # A screen's new size or scale applies some frames later, without an event.
            self.resized = self.resized or name.startswith("monitor") or name == "configreloaded"
            if name == "closewindow":
                self.urgent.discard("0x" + data)
            return True
        if name == "urgent":
            self.urgent.add("0x" + data)
            return True
        if name == "activewindowv2":
            if "0x" + data in self.urgent:
                self.urgent.discard("0x" + data)
                return True
            return False
        if name == "windowtitlev2":
            # A spinner changes a title many times a second. Only one that changes the icon counts.
            addr, _, title = data.partition(",")
            if "0x" + addr in self.thaw:
                return False
            known = self.keys.get("0x" + addr)
            return known is None or icon_key(known[0], title) != known[1]
        return False

    def run(self) -> None:
        """Follow Hyprland as long as this process runs. A connection that ends is made again."""
        while True:
            try:
                self.follow()
            except Exception:  # noqa: BLE001 - the tabs must come back whatever happens
                pass
            time.sleep(2.0)

    def follow(self) -> None:
        # The media module says in WANT when a title comes or goes: its buttons need room at once.
        told = follow_folder(WANT)
        with contextlib.closing(ipc.Events()) as ev, contextlib.ExitStack() as after:
            if told >= 0:
                after.callback(os.close, told)
            self.last = {}
            self.update()
            self.keyboard()
            every = RETRY if self.soon() else RECHECK[0]
            due, first, again = None, 0.0, time.monotonic() + every
            drawn = 0.0
            while True:
                # Draw an event after a quiet spell at once, or the tab is 40 to 80 ms behind the
                # windows. Hyprland finishes a request before it answers this one, so the first draw
                # already shows the end. Draw what follows once, by QUIET and SETTLE: a stream of
                # events, as from a held key or a swipe, must not keep the tabs waiting.
                now = time.monotonic()
                wait = max(0.0, (due if due is not None else again) - now)
                hit = False
                # Take every line: relevant() also keeps track of the urgent windows.
                for raw in ev.lines(wait, (told,) if told >= 0 else ()):
                    hit = self.relevant(raw.decode(errors="replace")) or hit
                if self.retyped:                    # once, though each keyboard says it
                    self.retyped = False
                    self.keyboard()
                if told >= 0:
                    with contextlib.suppress(BlockingIOError):
                        os.read(told, 65536)
                        with self.lock:
                            self.settle()
                if hit:
                    now = time.monotonic()
                    if due is None and now - drawn >= QUIET:
                        due = now                       # now
                    else:
                        first = now if due is None else first
                        due = min(now + QUIET, first + SETTLE)
                now = time.monotonic()
                if due is not None:
                    if now < due:
                        continue
                    due = None
                    self.update()
                    drawn = time.monotonic()
                    every = RETRY if self.resized or self.soon() else RECHECK[0] if self.tight else SCREENS
                elif now >= again and not (self.tight or self.resized):
                    every = SCREENS
                    if self.widths(*ipc.answers("monitors", timeout=2)) != self.outs:
                        self.update()
                        self.resized, every = True, RETRY      # and once more when the bar has followed
                elif now >= again:
                    self.resized = False
                    wrote = self.update(ask=True)
                    # Ask less often while the answer stays the same. A bar whose readouts have
                    # given way has nothing to spare for a tray icon, so keep asking that one.
                    every = RECHECK[0] if wrote or any(self.steps.values()) else min(RECHECK[1], every * 2)
                    if self.soon():
                        every = RETRY
                else:
                    continue
                again = time.monotonic() + every


def keep_on(program: str, follow, say, pause: float = 5) -> None:
    """Call follow(say) again and again, whatever ends it. Return if its program isn't installed."""
    told = ""
    while shutil.which(program):
        try:
            follow(say)
        except Exception as e:  # noqa: BLE001 - the mark must come back
            if repr(e) != told:
                told = repr(e)
                print(f"tabs: {program}: {told}", file=sys.stderr, flush=True)
        time.sleep(pause)


def watch(display: str = "sans", missing=None, extra: float = 0, own: float = 0, tell=lambda _line: None) -> threading.Thread:
    """Start the threads that keep the tabs, the brightness, MIC and the mark of Do not disturb. Return that of the tabs.

    tell: Sends a line to the card of the volume keys.
    """
    w = Watcher(display, missing=missing, extra=extra, own=own)
    t = threading.Thread(target=w.run, daemon=True, name="tabs")
    t.start()

    def light() -> None:
        while True:
            try:
                dev = hw.backlight()
                if dev is None:                         # a desktop has nothing to follow
                    return
                follow_backlight(dev, w.brightness)
            except (OSError, ValueError):               # a driver that reloads is back in a moment
                time.sleep(5)
    threading.Thread(target=light, daemon=True, name="backlight").start()

    threading.Thread(target=keep_on, args=("dbus-monitor", follow_dnd, w.dnd), daemon=True, name="dnd").start()
    threading.Thread(target=keep_on, args=("pw-dump", lambda said: follow_mic(said, tell), w.mic), daemon=True, name="mic").start()
    return t
