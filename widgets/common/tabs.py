"""The bar's workspace tabs: what each shows, and how they share the room there is.

Waybar's own workspaces module draws one glyph per window and has no limit: a workspace full of
windows widened it until the clock, the mode tab and power were off the right edge of the screen.
So the tabs are ours. Each is a plain custom module (custom/ws1 … ws10, the two special workspaces
and one for any other) that follows a small file with `tail -F`; one watcher, a thread of the bar's
supervisor (`digitalis bar`), listens to Hyprland's event socket and rewrites the files that changed.
A tab whose line is empty is hidden by waybar.

A tab steps down as room runs out, the quiet ones first and the one you are on last:
    full       01 ▣ ▣ ◍         one icon per window (up to FULL_MAX)
    merged     01 ▣³ ◍ +2       one icon per app with a small count, MERGED_MAX apps, then +N
    count      01 ⁷             the number and how many windows
and after that the empty tabs go. The room is what the bar really has left (asked of waybar's
accessibility tree, only when the tabs want more than the bar could always give), so the right end
of the bar can't be pushed off the screen however many windows there are. The one thing that is
looked at again without an event: while the tabs are short of room, the room itself (a tray icon,
a recording or a longer readout takes some without Hyprland saying a word), every 4 s at first and
less often while it stays the same, up to every 30 s; Hyprland is not asked for that.

Every icon comes from Symbols Nerd Font at its own size and rise: Font Awesome's and Material
Design's are drawn to different heights, so one size left some a third taller than the digits beside
them and none centred. The sizes below were measured on the live bar (GTK 3 at scale 2 on a 1.25
output: an offline Pango fit was off by up to 3 px): each icon is 12 or 13 device pixels high, as
the digits are (13), and centred on them.
"""
from __future__ import annotations

import html
import json
import os
import re
import select
import socket
import threading
import time
from pathlib import Path

from common import env as _env

RUN = _env.runtime_dir()
DIR = RUN / "ws"
ICON_FONT = "Symbols Nerd Font"

# key: (glyph, size in px, rise in Pango units (1024 = 1 px), advance in px at that size)
ICONS = {
    "terminal":  ("", 11, 1152, 11.0),
    "half":      ("", 10.5, 1536, 10.2),      # Claude Code working (its spinner, held still)
    "asterisk":  ("", 12, 960, 8.0),          # Claude Code waiting for you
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
}
TERM = re.compile(r".*ghostty.*|kitty|digitalis\..*")
RULES = [(re.compile(p), k) for p, k in (
    (r"firefox.*", "firefox"), (r"brave-browser|chromium.*|google-chrome.*", "web"),
    (r".*[Nn]autilus", "files"), (r"code|Code|code-url-handler", "code"), (r"steam|steam_app_.*", "steam"),
    (r"discord|vesktop", "discord"), (r"[Ss]potify", "spotify"), (r"blueman-manager", "bluetooth"),
    (r"nm-connection-editor", "network"), (r".*pavucontrol.*", "volume"))]
SPINNER = "◐◓◑◒"

FULL_MAX = 5              # windows a tab shows one by one
MERGED_MAX = 4            # apps a merged tab shows before +N
PERSISTENT = 5            # workspaces 1 … 5 keep their tab when empty
NUMBERED = 10             # custom/ws1 … ws10
SPECIAL = {"dropdown": "SH", "scratch": "SC"}
SLOTS = [*SPECIAL, *map(str, range(1, NUMBERED + 1)), "more"]
GAP = 5                   # px between a tab's icons (ink to ink: the icons have no side bearings)
PAD = 16                  # a tab's padding (7 + 7) and margin (1 + 1), as in waybar-style.css
DIGITS = 13.2             # two digits and their tracking
BADGE = 5.2               # one small digit of a count
# what the rest of the bar can take at its fullest (every readout at its widest, recording, the PERF
# tab, three tray icons and their drawer), and the logo: the tabs may always have what is left of
# the screen after these, without asking
RIGHT_MOST, LEFT_FIXED, TRANSPORT = 1654, 116, 75
RECHECK = (4.0, 30.0)     # s between two looks at the room while short of it: at first, and at most
THAW_CLASS = "digitalis-thaw"   # widgets/thaw's 1 x 1 window, there for 10 ms: not one of the workspace's
MEDIA_KEEP = 96           # of the media title, while there is one: its label and a few letters
TRANSPORT_GLYPHS = set("\U000f04ae\U000f03e4\U000f040a\U000f04ad")


def kern(px: float) -> str:
    return f"<span letter_spacing='{round(px * 1024)}'>\u200b</span>"


def icon_key(cls: str, title: str) -> str:
    """Which icon a window gets: a key of ICONS, 'c' + one character (a terminal whose title starts
    with a symbol shows that symbol), or '' for the plain dot."""
    if TERM.fullmatch(cls or ""):
        t = title or ""
        if len(t) > 1 and t[1] == " " and not " " <= t[0] <= "~":
            if t[0] in SPINNER:
                return "half"
            if t[0] == "✳":
                return "asterisk"
            if ord(t[0]) < 0x1F000 and t[0].isprintable():      # no emoji: their font is taller than the bar
                return "c" + t[0]
        return "terminal"
    for rx, key in RULES:
        if rx.fullmatch(cls or ""):
            return key
    return ""


def icon(key: str) -> tuple[str, float]:
    """An icon's markup and its width."""
    if key in ICONS:
        g, size, rise, adv = ICONS[key]
        return f"<span font='{ICON_FONT} {size}px' rise='{rise}' letter_spacing='0'>{g}</span>", adv
    if key.startswith("c"):
        # from whatever font has it, and small: at the digits' size a fallback font's taller line
        # moved the whole tab's text up a pixel
        return f"<span font_size='9216' letter_spacing='0'>{html.escape(key[1])}</span>", 9.5
    # any other window: a small dot (Font Awesome's circle, tiny: raising Barlow's own middle dot to
    # the digits' centre made the line taller and moved the digits)
    return f"<span font='{ICON_FONT} 3px' rise='3500' letter_spacing='0'>\uf111</span>", 3.0


def badge(n: int, display: str) -> tuple[str, float]:
    """A small raised count."""
    s = str(n)
    return (f"{kern(1.5)}<span font_desc='{display}, SemiBold 9px' rise='3072' alpha='82%' letter_spacing='0'>{s}</span>",
            1.5 + BADGE * len(s))


def tab(label: str, keys: list[str], level: int, display: str) -> tuple[str, float]:
    """One tab's markup and its width in px, padding and margin included. level: 0 full, 1 merged,
    2 count."""
    out, w = [html.escape(label)], PAD + (DIGITS if label.isdigit() else DIGITS + 2.4)
    if not keys:
        return out[0], w
    if level >= 2:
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


def start_level(keys: list[str]) -> int:
    return 0 if len(keys) <= FULL_MAX else 1


def fit(tabs: list[dict], budget: float, display: str) -> None:
    """Give every tab its markup ('text') and width ('w') so that together they fit `budget` px
    where that can be done. tabs: {label, keys, rank}; rank 0 = the one you are on, 1 = on show on
    another screen (or urgent), 2 = the rest: those step down first. Then the empty ones go
    ('text' = ''), the highest numbers first."""
    for t in tabs:
        t["level"] = start_level(t["keys"])
        t["text"], t["w"] = tab(t["label"], t["keys"], t["level"], display)
    total = sum(t["w"] for t in tabs)
    while total > budget:
        # the next step down of each tab that has one, and what it would save
        steps = []
        for t in tabs:
            if t["keys"] and t["level"] < 2:
                text, w = tab(t["label"], t["keys"], t["level"] + 1, display)
                if w < t["w"]:
                    steps.append((t["rank"], -t["level"], t["w"] - w, id(t), t, text, w))
                else:
                    t["level"] += 1                 # (two different icons merge to the same two)
        if not steps:
            if any(t["keys"] and t["level"] < 2 for t in tabs):
                continue
            break
        # the quiet ones first; among them every tab merges before any is cut to its count, and
        # the one that gives the most goes first
        *_, t, text, w = max(steps)
        total += w - t["w"]
        t["level"], t["text"], t["w"] = t["level"] + 1, text, w
    for t in reversed(tabs):
        if total <= budget:
            break
        if not t["keys"] and t["rank"] == 2:
            total -= t["w"]
            t["text"], t["w"] = "", 0.0


class BarSpace:
    """How much of the bar the tabs may have, from the bar itself: its labels and where they are,
    read from waybar's accessibility tree over plain GDBus (as widgets/quick does for its hover
    panels; every call has a timeout, and only waybar is asked). Asked only when the tabs want more
    than they could always have. None when it can't be had."""

    ROOT = "/org/a11y/atspi/accessible/root"
    ACC, COMP = "org.a11y.atspi.Accessible", "org.a11y.atspi.Component"
    LABEL, WINDOW, TIMEOUT = 29, 1, 300
    # a tab's label: its number ("01" … "10", "11" or "+2" for the workspaces past ten, SH, SC),
    # then nothing or the zero-width space its icons start with
    TAB = re.compile(r"(\d{2,}|\+\d+|" + "|".join(SPECIAL.values()) + r")(\u200b|$)")

    def __init__(self) -> None:
        self.bus = None
        self.bar: tuple[int, str] | None = None        # waybar's pid and its name on the a11y bus
        self.roles: dict[str, int] = {}
        self.gi = None

    def call(self, dest: str, path: str, iface: str, method: str, args, rtype: str):
        Gio, GLib = self.gi
        if self.bus is None or self.bus.is_closed():
            session = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            addr = session.call_sync("org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress", None,
                                     GLib.VariantType("(s)"), Gio.DBusCallFlags.NONE, self.TIMEOUT, None).unpack()[0]
            self.bus = Gio.DBusConnection.new_for_address_sync(
                addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
                None, None)
        return self.bus.call_sync(dest, path, iface, method, args, GLib.VariantType(rtype),
                                  Gio.DBusCallFlags.NO_AUTO_START, self.TIMEOUT, None).unpack()

    def find(self) -> None:
        Gio, GLib = self.gi
        if self.bar:                                    # the waybar we know, still running: no scan
            try:
                if Path(f"/proc/{self.bar[0]}/comm").read_text().strip() == "waybar":
                    return
            except OSError:
                pass
        want = set()
        for p in os.listdir("/proc"):
            if p.isdigit():
                try:
                    if Path(f"/proc/{p}/comm").read_text().strip() == "waybar":
                        want.add(int(p))
                except OSError:
                    pass
        if self.bar and self.bar[0] in want:
            return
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

    def labels(self) -> list[tuple[int, list[tuple[int, int, str]]]]:
        """Per bar window: its width and its labels as (x, width, text)."""
        Gio, GLib = self.gi
        n = self.bar[1]
        win = GLib.Variant("(u)", (self.WINDOW,))
        frames = []
        for _, fpath in self.call(n, self.ROOT, self.ACC, "GetChildren", None, "(a(so))")[0]:
            fw = self.call(n, fpath, self.COMP, "GetExtents", win, "((iiii))")[0][2]
            found: list[tuple[int, int, str]] = []

            def walk(path: str, depth: int = 0, found: list = found) -> None:
                if depth > 14:
                    return
                role = self.roles.get(path)
                if role is None:
                    role = self.roles[path] = self.call(n, path, self.ACC, "GetRole", None, "(u)")[0]
                if role == self.LABEL:
                    x, _y, w, _h = self.call(n, path, self.COMP, "GetExtents", win, "((iiii))")[0]
                    if x >= 0 and w > 0:
                        name = self.call(n, path, "org.freedesktop.DBus.Properties", "Get",
                                         GLib.Variant("(ss)", (self.ACC, "Name")), "(v)")[0]
                        found.append((x, w, name or ""))
                    return
                for _, child in self.call(n, path, self.ACC, "GetChildren", None, "(a(so))")[0]:
                    walk(child, depth + 1)
            walk(fpath)
            frames.append((fw, sorted(found)))
        return frames

    def free(self) -> float | None:
        try:
            if self.gi is None:
                from gi.repository import Gio, GLib
                self.gi = (Gio, GLib)
            self.find()
            if not self.bar:
                return None
            best = None
            for fw, labels in self.labels():
                # the tabs: the run of labels from the first one that reads like a tab (they sit
                # side by side, the logo before them and the media buttons after)
                i0 = next((i for i, l in enumerate(labels) if self.TAB.match(l[2])), None)
                if i0 is None or fw <= 0:
                    continue
                i1 = i0
                while i1 + 1 < len(labels) and self.TAB.match(labels[i1 + 1][2]):
                    i1 += 1
                first, last = labels[i0][0], labels[i1][0]
                after = [l for l in labels if l[0] > last]
                mid = [l for l in after if l[2] in TRANSPORT_GLYPHS]
                media = [l for l in after if l[2].startswith(("PLAYING", "PAUSED"))]
                right = [l for l in after if l not in mid and l not in media]
                if not right:
                    continue
                right_w = max(x + w for x, w, _ in right) - min(x for x, _, _ in right)
                fixed = (first - 1) + sum(w for _, w, _ in mid) + (MEDIA_KEEP if media else 0)
                room = fw - right_w - fixed - 10
                best = room if best is None else min(best, room)
            return best
        except Exception:  # noqa: BLE001 - no a11y bus, the bar restarting: the caller has a safe answer
            self.bar, self.bus = None, None
            return None


def hypr(cmd: str) -> str:
    sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
    path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as so:
        so.settimeout(2)
        so.connect(str(path))
        so.sendall(cmd.encode())
        chunks = []
        while b := so.recv(65536):
            chunks.append(b)
    return b"".join(chunks).decode(errors="replace")


EVENTS = {"workspace", "workspacev2", "focusedmon", "focusedmonv2", "activespecial", "activespecialv2",
          "openwindow", "closewindow", "movewindow", "movewindowv2", "createworkspace", "createworkspacev2",
          "destroyworkspace", "destroyworkspacev2", "moveworkspace", "moveworkspacev2", "renameworkspace",
          "monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2", "configreloaded"}


class Watcher:
    """Follows Hyprland and keeps the tabs' files (DIR/<slot>, one JSON line each) as they should be."""

    def __init__(self, display: str = "sans", write=None, budget=None) -> None:
        self.display = display
        self.write = write or self.write_file
        self.fixed_budget = budget
        self.space = BarSpace()
        self.urgent: set[str] = set()
        self.keys: dict[str, tuple[str, str]] = {}     # window address: (class, icon key)
        self.last: dict[str, str] = {}
        self.tight = False                              # the tabs want more than they may always have
        self.room: float | None = None
        self.seen: tuple[list[dict], float] = ([], 1920.0)   # the tabs last read, and the screen's width

    @staticmethod
    def write_file(slot: str, line: str) -> None:
        DIR.mkdir(parents=True, exist_ok=True)
        tmp = DIR / f".{slot}.{os.getpid()}.tmp"
        tmp.write_text(line + "\n")
        tmp.replace(DIR / slot)

    # what there is -----------------------------------------------------------
    def read(self) -> tuple[list[dict], dict, float]:
        """The tabs to show (dicts for fit(), with their slot, classes and tooltip), in order."""
        clients = [c for c in json.loads(hypr("j/clients")) if c.get("mapped", True) and c.get("class") != THAW_CLASS]
        mons = json.loads(hypr("j/monitors"))
        wss = {w["id"]: w for w in json.loads(hypr("j/workspaces"))}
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
        shown = {str((m.get("activeWorkspace") or {}).get("id")) for m in mons}
        special_on = {str((m.get("specialWorkspace") or {}).get("name", ""))[8:] for m in mons} - {""}
        width = min((m["width"] / (m.get("scale") or 1) for m in mons if m.get("width")), default=1920.0)
        # looked at is answered: going to a workspace clears what its windows asked for
        self.urgent -= {c["address"] for s in shown | special_on for c in by_ws.get(s, [])}

        def one(slot: str, label: str, cls: list[str], rank: int) -> dict:
            wins = by_ws.get(slot, [])
            keys = [self.keys[c["address"]][1] for c in wins]
            if any(c["address"] in self.urgent for c in wins) and "active" not in cls:
                cls, rank = [*cls, "urgent"], min(rank, 1)
            if not wins:
                cls = [*cls, "empty"]
            lines = [f"<b>{html.escape(label)}</b>  ·  {len(wins)} window{'s' if len(wins) != 1 else ''}"
                     if wins else f"<b>{html.escape(label)}</b>  ·  empty"]
            for c in wins[:12]:
                app = c.get("class", "") or "?"
                title = " ".join((c.get("title") or "").split())
                title = title if len(title) <= 64 else title[:63] + "…"
                lines.append(html.escape(f"{app}  {title}" if title and title != app else app))
            if len(wins) > 12:
                lines.append(f"… and {len(wins) - 12} more")
            return {"slot": slot, "label": label, "keys": keys, "rank": rank, "class": ["ws", *cls], "tip": "\n".join(lines)}

        tabs = []
        for name, label in SPECIAL.items():
            if name in special_on:
                tabs.append(one(name, label, ["special", "active"], 0))
        extra = []
        ids = sorted({i for i in wss if i > 0} | {int(s) for s in shown if s.lstrip("-").isdigit() and int(s) > 0}
                     | set(range(1, PERSISTENT + 1)))
        for i in ids:
            s = str(i)
            cls, rank = (["active"], 0) if s == active else (["visible"], 1) if s in shown else ([], 2)
            if i <= NUMBERED:
                if i <= PERSISTENT or s in by_ws or s in shown:
                    tabs.append(one(s, f"{i:02d}", cls, rank))
            elif s in by_ws or s in shown:
                extra.append((i, cls, rank))
        if extra:
            # workspaces past the ten the keys reach: one tab for them all (the one you are on, if any)
            cur = min(extra, key=lambda e: e[2])
            t = one(str(cur[0]), str(cur[0]) if cur[2] < 2 or len(extra) == 1 else f"+{len(extra)}", cur[1], cur[2])
            if len(extra) > 1:
                t["tip"] = "\n".join(one(str(i), str(i), [], 2)["tip"] for i, _, _ in extra)
                if cur[2] == 2:
                    t["keys"] = [k for i, _, _ in extra for k in one(str(i), "", [], 2)["keys"]]
            t["slot"] = "more"
            tabs.append(t)
        return tabs, {"width": width}, width

    def budget(self, width: float, want: float) -> float:
        if self.fixed_budget is not None:
            return self.fixed_budget
        safe = width - RIGHT_MOST - LEFT_FIXED - TRANSPORT
        self.tight = want > safe
        if not self.tight:
            self.room = None
            return max(safe, want)
        room = self.space.free()
        self.room = room
        return max(safe, 0.0) if room is None else room

    def update(self) -> None:
        tabs, _, width = self.read()
        self.seen = (tabs, width)
        self.refit(tabs, width, self.budget(width, self.want(tabs)))

    def want(self, tabs: list[dict]) -> float:
        return sum(tab(t["label"], t["keys"], start_level(t["keys"]), self.display)[1] for t in tabs)

    def recheck(self) -> bool:
        """While short of room: the room asked again (Hyprland isn't), the tabs fitted to it if it
        has changed. True if it had."""
        tabs, width = self.seen
        was = self.room
        budget = self.budget(width, self.want(tabs))
        if (self.room is None) == (was is None) and (self.room is None or abs(self.room - was) < 1):
            return False                                # the same answer (or still none)
        self.refit([dict(t) for t in tabs], width, budget)
        return True

    def refit(self, tabs: list[dict], width: float, budget: float) -> None:
        fit(tabs, budget, self.display)
        lines = {s: '{"text": ""}' for s in SLOTS}
        for t in tabs:
            cls = t["class"] + (["folded"] if t["level"] == 2 and t["keys"] else [])
            lines[t["slot"]] = json.dumps({"text": t["text"], "class": cls, "tooltip": t["tip"]}, ensure_ascii=False) \
                if t["text"] else '{"text": ""}'
        for slot, line in lines.items():
            if self.last.get(slot) != line:
                self.write(slot, line)
                self.last[slot] = line

    # what changes it ---------------------------------------------------------
    def relevant(self, line: str) -> bool:
        name, _, data = line.partition(">>")
        if name in EVENTS:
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
        if name == "windowtitlev2":                 # a title changes many times a second under a
            addr, _, title = data.partition(",")    # spinner: only one that changes the icon counts
            known = self.keys.get("0x" + addr)
            return known is None or icon_key(known[0], title) != known[1]
        return False

    def run(self) -> None:
        """For good: Hyprland going away (or not there yet) is waited out."""
        while True:
            try:
                self.follow()
            except Exception:  # noqa: BLE001 - the tabs must come back whatever went wrong
                pass
            time.sleep(2.0)

    def follow(self) -> None:
        sig = os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "")
        path = Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / "hypr" / sig / ".socket2.sock"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as so:
            so.connect(str(path))
            self.last = {}
            self.update()
            buf, dirty, again, every = b"", False, time.monotonic() + RECHECK[0], RECHECK[0]
            while True:
                # an event: wait a moment for the ones that come with it, then draw once. While the
                # tabs are short of room the bar is asked again now and then (a tray icon, a
                # recording or a longer readout takes room without Hyprland saying a word): less
                # often while the answer stays the same
                wait = 0.03 if dirty else max(0.1, again - time.monotonic()) if self.tight else None
                ready, _, _ = select.select([so], [], [], wait)
                if ready:
                    chunk = so.recv(65536)
                    if not chunk:
                        return
                    buf += chunk
                    *lines, buf = buf.split(b"\n")
                    for raw in lines:
                        if self.relevant(raw.decode(errors="replace")):
                            dirty = True
                    continue
                if dirty:
                    dirty = False
                    self.update()
                    every = RECHECK[0]
                elif self.tight:
                    every = RECHECK[0] if self.recheck() else min(RECHECK[1], every * 2)
                again = time.monotonic() + every


def watch(display: str = "sans") -> threading.Thread:
    t = threading.Thread(target=Watcher(display).run, daemon=True, name="tabs")
    t.start()
    return t
