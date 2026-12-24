"""Which window is playing, for the bar's title (`digitalis media focus`) and the media panel.

MPRIS names a process and no window, a browser has one player for all its windows, and Brave can't
raise the tab that plays (CanRaise is false). The title of a browser window is that of its front
tab. That helps while the track shows in it, but a site can write the title differently, and a
paused Spotify tab shows the name of a list.

So the window is remembered while it shows the track. The panels' process looks a moment after each
change of a player (learn), and a click that finds the window remembers it too. A click takes the
window that shows the track, else the one remembered for the player, else one that shows the artist,
else the one that had focus last. Only the player's own open windows count.
"""
from __future__ import annotations

import json
import os
import re
import unicodedata

from common import env as _env

_WORD = re.compile(r"[^\w]+")
MEMO = _env.runtime_dir() / "media-window.json"
MPRIS = "org.mpris.MediaPlayer2."


def norm(s: str) -> str:
    """Return a text for comparing: 'Drop Dead • Noise' and 'drop dead - noise' become the same."""
    return " ".join(_WORD.sub(" ", unicodedata.normalize("NFKC", s).casefold()).split())


def score(window_title: str, title: str, artist: str = "") -> int:
    """Return how surely a window title shows this track.

    3 is the whole title, 2 every word of it with three letters or more, 1 only the artist, 0 none.
    """
    w, t, a = norm(window_title), norm(title), norm(artist)
    if not t and not a:
        return 0
    if t and f" {t} " in f" {w} ":
        return 3
    words = [x for x in t.split() if len(x) >= 3]
    have = set(w.split())
    if words and all(x in have for x in words):
        return 2
    if a and f" {a} " in f" {w} ":
        return 1
    return 0


def _key(player: str) -> str:
    """Return one name for a player, whether it comes from D-Bus or from playerctl.

    D-Bus says 'org.mpris.MediaPlayer2.brave.instance82472', playerctl 'brave.instance82472'.
    """
    return player[len(MPRIS):] if player.startswith(MPRIS) else player


def _read() -> dict:
    try:
        d = json.loads(MEMO.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def remember(player: str, address: str) -> None:
    if not player or not address:
        return
    d = _read()
    if d.get(_key(player)) == address:
        return
    d.pop(_key(player), None)                             # to the end: the order is by last use
    d[_key(player)] = address
    d = dict(list(d.items())[-8:])                       # the few players used last
    tmp = MEMO.with_name(f".{MEMO.name}.{os.getpid()}")
    try:
        MEMO.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(d))
        tmp.replace(MEMO)
    except OSError:
        tmp.unlink(missing_ok=True)


def learn(windows: list[dict], title: str, artist: str, player: str) -> dict | None:
    """Return the window whose title shows the track, and remember it. Call this while it plays."""
    best = max(windows, key=lambda c: score(c.get("title", ""), title, artist), default=None)
    if best is not None and score(best.get("title", ""), title, artist) >= 2:
        remember(player, best.get("address", ""))
        return best
    return None


def pick(windows: list[dict], title: str, artist: str = "", player: str = "") -> dict | None:
    """Return the player's window to show, or None if it has none. The header has the order."""
    if not windows:
        return None
    if found := learn(windows, title, artist, player):
        return found
    if player and (addr := _read().get(_key(player))):
        if (kept := next((c for c in windows if c.get("address") == addr), None)) is not None:
            return kept
    return max(windows, key=lambda c: (score(c.get("title", ""), title, artist), -c.get("focusHistoryID", 99)))
