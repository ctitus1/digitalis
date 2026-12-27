"""The bar's now-playing module: a title that scrolls in the room it has (`digitalis waybar media`).

It is a process of its own for each bar, and Waybar starts it again if it exits. Waybar's built-in
mpris module isn't used: it crashed the whole bar when Brave changed tracks.

It writes two files that others follow. ws/SCREEN/transport has the line of the previous, play and
next buttons. ws/want/SCREEN tells widgets/common/tabs.py what the title needs room for: title,
idle or nothing.
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
import time

from .base import REPO, write_atomic
from .proc import have, running_pid
from .hypr import fullscreen_on, hypr_ipc
from .palette import load_palette
from .media import own_player, player_format, player_records
from .peek import OVERLAY, bar_surfaces
from .bar_text import bar_fit, bar_folder, bar_safe, FileWatch, pango_gap, wb_label

# The room that the module wants while a title scrolls, in px, without its padding.
MEDIA_WIDTH = 480
MEDIA_UNSURE = 300         # the same while the bar can't say how much there is
MEDIA_WORD = 220           # in less room, PLAYING or PAUSED gives way to the title
MEDIA_LEAST = 110          # in less room, the title goes too and the buttons stay
# An invisible first character for a title without PLAYING, by which widgets/common/tabs.py
# (TITLE_MARK) and the panels' hover recognise it on the bar.
MEDIA_MARK = "\u2060"
MEDIA_PAD = 16             # 8 px on each side (waybar-style.css)
MEDIA_SPEED = 25.0         # px a second, in steps of 1 px, about 2 ms of Waybar each
MEDIA_HOLD = 1.8           # s at rest at each end
MEDIA_FADE = 22.0          # px over which characters fade at an edge
MEDIA_EASE = 0.3           # s in which a fade eases in or out at rest
MEDIA_GONE = 0.35          # s without a player before the title goes: tracks change
MEDIA_ROOM = 0.3           # s between looks at the room, about 0.5 ms of Waybar each
# What the buttons take besides their glyphs, in px (waybar-style.css). Previous has its
# margin, rule and padding (4 + 5 + 6 + 5), and the other two their padding (5 + 5 each).
MEDIA_TRANSPORT_PAD = 40
MEDIA_GLYPHS = ("󰒮", "󰏤", "󰐊", "󰒭")            # prev, pause, play, next (waybar-config.jsonc)


class TitleScroller:
    """Draws a part of a long title as Pango markup for Waybar.

    The title scrolls by whole pixels, and an empty space stands in for the part of a character
    that has left. Characters fade out on the left and in on the right, so that they come and go
    while they are invisible. Widths come from Pango, as GTK lays out the label.
    """

    def __init__(self, font: str, px: int = 13):
        import gi
        gi.require_version("Pango", "1.0")
        gi.require_version("PangoCairo", "1.0")
        import cairo
        from gi.repository import Pango, PangoCairo
        self.P = Pango
        self.layout = PangoCairo.create_layout(cairo.Context(cairo.ImageSurface(cairo.FORMAT_ARGB32, 4, 4)))
        self.layout.set_font_description(Pango.FontDescription.from_string(f"{font}, {px}px"))

    def width(self, markup: str) -> float:
        self.layout.set_markup(markup, -1)
        return self.layout.get_extents()[1].width / self.P.SCALE

    def edges(self, text: str) -> list[float]:
        """Return the x of each character boundary, in px."""
        import html
        self.layout.set_markup(html.escape(text), -1)
        xs, b = [], 0
        for ch in text:
            xs.append(self.layout.index_to_pos(b).x / self.P.SCALE)
            b += len(ch.encode())
        xs.append(self.layout.get_extents()[1].width / self.P.SCALE)
        return xs

    def cut(self, text: str, win: float) -> str:
        """Return as much of the beginning of a text as fits in win px, with a … if that isn't all.

        For Hebrew and Arabic, which Pango draws in their own order. frame() draws from left to right only.
        """
        import html
        if self.width(html.escape(text)) <= win:
            return text
        n, most = 0, len(text)                      # the longest that fits is between these
        while n < most:
            mid = (n + most + 1) // 2
            n, most = (mid, most) if self.width(html.escape(text[:mid].rstrip() + "…")) <= win else (n, mid - 1)
        return text[:n].rstrip() + "…"

    @staticmethod
    def frame(text: str, xs: list[float], off: int, win: float, fl: float, fr: float) -> str:
        """Return markup for the part [off, off + win) of the text, in px.

        It is exactly win wide, so nothing beside it moves. The fades reach fl px in from the left
        and fr px in from the right, 0 for none.
        """
        import html
        n = len(text)
        i = next((k for k in range(n + 1) if xs[k] >= off - 0.01), n)
        out = []
        end = xs[i] - off
        if end > 0.01:
            out.append(pango_gap(end, "start"))
        for k in range(i, n):
            left, right = xs[k] - off, xs[k + 1] - off
            if right > win:
                break
            # The ramp is always MEDIA_FADE wide. A shorter fade moves it out past the edge instead
            # of making it steeper, so that all of it eases together.
            a = min(1.0, (left - fl) / MEDIA_FADE + 1, (win - right - fr) / MEDIA_FADE + 1)
            ch = html.escape(text[k])
            out.append(ch if a >= 0.99 else f"<span alpha='{max(1, round(a * 100))}%'>{ch}</span>")
            end = right
        if win - end > 0.01:
            out.append(pango_gap(win - end, "end"))
        return "".join(out)


def right_to_left(text: str) -> bool:
    import unicodedata
    return any(unicodedata.bidirectional(ch) in ("R", "AL") for ch in text)


def bar_hidden() -> bool:
    """Return whether nobody can see the bar.

    That is so if a lock screen runs, or if each screen is off or has a fullscreen window over its
    bar. A bar on the overlay layer (Super+Z) is visible.
    """
    if running_pid("lock"):
        return True
    try:
        clients = json.loads(hypr_ipc("j/clients"))
        covered_all = all(not m.get("dpmsStatus", True) or fullscreen_on(m, clients)
                          for m in json.loads(hypr_ipc("j/monitors")))
    except (OSError, ValueError, KeyError):
        return False
    return covered_all and not any(level == OVERLAY for _, level, _ in bar_surfaces())


def wb_media() -> None:
    """Stream what is playing to the bar as JSON lines, from `playerctl --follow`.

    A title longer than its room scrolls to its end and back while it plays. When paused, it shows
    its start, as one in Hebrew or Arabic always does. Each step costs Waybar a layout, about 5% of a core in all, so nothing moves while
    the bar is hidden.

    On a full bar the word PLAYING goes first, then the title, and the buttons stay longest.
    Without the word, a dim title is a paused one. The buttons' file is written just before each
    line here, so that both change in the same frame.
    """
    import html
    import select
    try:
        fonts = load_palette()["fonts"]
        font, mono = fonts["ui"], fonts["mono"]
    except Exception:
        font, mono = "sans", "monospace"
    sc = TitleScroller(font)
    # The width of the buttons as the bar lays them out: a label is a whole number of pixels.
    try:
        g = TitleScroller(mono, 14)
        prev, pause, play, nxt = (math.ceil(g.width(c)) for c in MEDIA_GLYPHS)
        transport_w = MEDIA_TRANSPORT_PAD + prev + max(pause, play) + nxt
    except Exception:  # noqa: BLE001 - the title corrects its width a moment later
        transport_w = 0
    sys.path.insert(0, str(REPO / "widgets"))
    try:
        from common.tabs import BarSpace
        space = BarSpace()
    except Exception:  # noqa: BLE001 - without it the title keeps MEDIA_WIDTH
        space = None
    # Pad both labels to the wider one, so that a pause moves nothing beside the title.
    raw = {st: wb_label(st.upper()) for st in ("Playing", "Paused")}
    raw_w = {st: sc.width(m) for st, m in raw.items()}
    label_w = max(raw_w.values())
    labels = {st: m + (pango_gap(label_w - raw_w[st]) if label_w - raw_w[st] > 0.01 else "") for st, m in raw.items()}
    space_w = sc.width("a b") - sc.width("ab")
    # The text while nothing plays: empty, or NOT PLAYING if quick.local.py names a music player,
    # which a click then starts. None: ask again, as after each title.
    idle: str | None = None
    fmt = player_format("status", "title", "artist", "album", "playerName")
    # End playerctl with this process. It ignores a broken pipe and would stay for good
    # (bar.py, bar_strays).
    tied = ["setpriv", "--pdeathsig", "TERM"] if have("setpriv") else []
    proc = subprocess.Popen([*tied, "playerctl", "--follow", "metadata", "--format", fmt],
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    fd, buf = proc.stdout.fileno(), b""

    folder = bar_folder()
    for d in (folder, folder.parent / "want"):
        d.mkdir(parents=True, exist_ok=True)
    transport, want = folder / "transport", folder.parent / "want" / folder.name
    given = FileWatch(folder / "fit")          # changes when readings give way on this bar
    screen, away = bar_fit()

    def worded(room: int | None) -> bool:
        """Return whether PLAYING or PAUSED fits beside the title."""
        return room is None or room >= MEDIA_WORD

    def window(room: int | None) -> float:
        """Return the width for the scrolling part in px, given the module's room."""
        width = MEDIA_UNSURE if room is None else min(MEDIA_WIDTH, room - MEDIA_PAD)
        return max(24.0, width - (label_w + space_w if worded(room) else 0) - 2)

    said: list[str | None] = ["?"]
    wanted: list[str | None] = [None]

    def wants(what: str) -> None:
        if what != wanted[0]:
            write_atomic(want, what + "\n")
            wanted[0] = what

    def transport_shown() -> bool:
        """Return whether the buttons are on the bar now.

        Until this process has written their file, a line from before its restart counts.
        """
        if said[0] == "?":
            try:
                return '"text": ""' not in transport.read_text()
            except OSError:
                return False
        return said[0] is not None

    def buttons(status: str | None) -> None:
        if "transport" in away:
            status = None
        if status != said[0]:
            line = (json.dumps({"text": status, "alt": status, "class": status.lower()}) if status
                    else '{"text": ""}')
            write_atomic(transport, line + "\n")
            said[0] = status

    room: int | None = None
    room_at = 0.0
    cur = None
    quiet: list[str] | None = None              # the parts that would end the title, held back for a while
    quiet_at = 0.0                              # when they count
    off, direction, rest_until, step_at = 0, 1, 0.0, 0.0
    arrived = 0.0                               # when the title reached an end by scrolling, or 0
    hidden, hidden_at = False, 0.0
    last = None
    # Without a player, playerctl prints nothing. Wait a moment before saying so, or NOT PLAYING
    # would show for a frame before the title at each start.
    first = time.monotonic() + 0.3

    def take(parts: list[str]) -> None:
        """Set the title from the fields of one of playerctl's lines."""
        nonlocal cur, off, direction, rest_until, step_at, room, room_at, arrived
        arrived = 0.0
        if len(parts) != 5 or parts[0] not in ("Playing", "Paused"):
            cur = None
            return
        status, title, artist, _album, player = parts
        text = " · ".join(x for x in (bar_safe(title), bar_safe(artist)) if x) or player
        if not cur or cur[1] != text:           # a new track starts at its beginning
            if space is not None and not hidden:     # measure now, or the first frame may be too wide
                r = space.title_room(screen)
                if r is not None and not transport_shown():
                    # The buttons appear in the same frame and take their room from the title.
                    r -= transport_w
                room, room_at = room if r is None else r, time.monotonic() + MEDIA_ROOM
            xs = sc.edges(text)
            win = window(room)
            cur = (status, text, xs, 0.0 if right_to_left(text) else max(0.0, xs[-1] - win), win)
            off, direction, rest_until = 0, 1, time.monotonic() + MEDIA_HOLD
            step_at = rest_until
        elif status != cur[0]:
            cur = (status,) + cur[1:]
            # Back to the start. When played again, it rests there for a moment first.
            off, direction = 0, 1
            rest_until = time.monotonic() + (MEDIA_HOLD / 2 if status == "Playing" else 0.0)
            step_at = rest_until

    def edges(now: float) -> tuple[float, float]:
        """Return how far in px the fades reach at the left and right edges.

        An edge with text beyond it has the full MEDIA_FADE. Where the title rests, its fade eases
        out after the arrival and in again before the title leaves, MEDIA_EASE seconds each. The
        character at the edge has then faded by the time it is cut.
        """
        status, _text, _xs, span, _win = cur
        e = 0.0
        if status == "Playing" and not hidden:
            if arrived:
                e = max(e, 1 - (now - arrived) / MEDIA_EASE)
            e = max(e, 1 - (rest_until - now) / MEDIA_EASE)
        e = MEDIA_FADE * min(1.0, max(0.0, e))
        return (MEDIA_FADE if off > 0 else e), (MEDIA_FADE if off < span else e)

    def easing(now: float) -> bool:
        """Return whether a fade is easing in or out now."""
        return (cur is not None and cur[0] == "Playing" and cur[3] > 0 and not hidden
                and (0 <= now - arrived < MEDIA_EASE or 0 < rest_until - now < MEDIA_EASE))

    while True:
        now = time.monotonic()
        moving = cur is not None and cur[0] == "Playing" and cur[3] > 0
        if moving and now - hidden_at > 1.0:
            hidden, hidden_at = bar_hidden(), now
        waits = []
        if cur is not None and not hidden and space is not None and now >= room_at:
            r = space.title_room(screen)
            # None: the bar is busy or restarting, or there is no accessibility bus. Keep the last
            # room and ask less often. Without a limit, Waybar would cut the title with an ellipsis.
            room_at = now + (MEDIA_ROOM if r is not None else 1.0)
            if r is not None and r != room:
                waits.append(0.0)               # draw it in the new room at once
                room = r
                status, text, xs, span, win = cur
                win = window(room)
                span2 = 0.0 if right_to_left(text) else max(0.0, xs[-1] - win)
                if span2 > 0 and span <= 0:     # too long now: rest at the start first
                    off, direction, rest_until = 0, 1, now + MEDIA_HOLD
                    step_at = rest_until
                off = min(off, int(span2))
                cur = (status, text, xs, span2, win)
                moving = cur[0] == "Playing" and span2 > 0
        if first:
            waits.append(first - now)
        if quiet is not None:
            waits.append(quiet_at - now)
        if cur is not None and space is not None and not hidden:
            waits.append(room_at - now)
        if moving:
            waits.append(1.0 if hidden else step_at - now)
            if easing(now):
                waits.append(1 / MEDIA_SPEED)
            elif not hidden and rest_until - MEDIA_EASE > now:
                waits.append(rest_until - MEDIA_EASE - now)     # when its fade begins to ease in
        wait = max(0.0, min(waits)) if waits else None
        ready, _, _ = select.select([fd, *([given.fd] if given.fd >= 0 else [])], [], [], wait)
        if given.fd in ready:
            ready.remove(given.fd)
            given.wait(0.001)
            screen, away = bar_fit()
            # A title that has already given way prints no line, so the buttons are written here.
            if not first:
                buttons(None if cur is None else cur[0])
        if first and not ready and time.monotonic() < first:
            continue
        first = 0.0
        if ready:
            chunk = os.read(fd, 8192)
            if not chunk:
                buttons(None)
                wants("")
                return                          # playerctl has ended: Waybar starts this again
            buf += chunk
            lines, buf = player_records(buf)
            for parts in lines:
                titled = (len(parts) == 5 and parts[0] in ("Playing", "Paused")
                          and bool(bar_safe(parts[1]) or bar_safe(parts[2])))
                if cur is not None and not titled:
                    # No player, or one without a title. Often that is only between two tracks.
                    if quiet is None:
                        quiet_at = time.monotonic() + MEDIA_GONE
                    quiet = parts
                    continue
                quiet = None
                take(parts)
        now = time.monotonic()
        if quiet is not None and now >= quiet_at:
            take(quiet)
            quiet = None
        if cur is None:
            if idle is None:
                # The hair space keeps Waybar from cutting the label as NOT PLAYI…. A label ending
                # in letter-spaced text is measured slightly too narrow.
                idle = wb_label("NOT PLAYING") + "\u200a" if own_player() else ""
            wants("idle" if idle else "")
            out = {"text": "" if "title" in away else idle, "class": "stopped"}
        else:
            idle = None
            status, text, xs, span, win = cur
            if status == "Playing" and span > 0 and not hidden and now >= rest_until and now >= step_at:
                # Time each step from the one before. Timed from now, a late one would move 2 px.
                off += direction
                if not 0 < off < span:          # an end: rest, then turn round
                    off = int(min(span, max(0, off)))
                    direction = -direction
                    rest_until, arrived = now + MEDIA_HOLD, now
                    step_at = rest_until
                else:
                    step_at += 1 / MEDIA_SPEED
                    # After a stall, continue from now instead of catching up by 2 px in a frame.
                    if step_at < now:
                        step_at = now + 1 / MEDIA_SPEED
            elif hidden:
                step_at = max(step_at, now)     # continue from here when the bar shows again
            view = html.escape(sc.cut(text, win) if xs[-1] > win else text) if span <= 0 else sc.frame(text, xs, off, win, *edges(now))
            wants("title")
            text = f"{labels[status]} {view}" if worded(room) else MEDIA_MARK + view
            if "title" in away or room is not None and room < MEDIA_LEAST:
                text = ""
            out = {"text": text, "class": status.lower()}
        if out != last:
            buttons(None if cur is None else cur[0])
            try:
                print(json.dumps(out), flush=True)
            except BrokenPipeError:
                return
            last = out
