"""Which window is playing: shared by the bar's media title (`digitalis media focus`) and the
media cards in the quick panels (widgets/quick).

MPRIS names a process, not a window, and a browser has one player for all its windows. Brave
can't raise the playing tab either (CanRaise is false), so the window is found by its title: a
browser's window title is its front tab's. The title alone used to decide by a plain substring of
the track's first 24 characters, and when that missed the browser window used last won. With a
second browser window open, that was often the wrong one: the music in the drop-down terminal's
workspace lost to the window just used on the desktop. It missed often: a site writes its title its
own way (a bullet, a typographic quote, the artist first), and paused Spotify Web titles its tab
"Spotify – Liked Songs", not the track.

So the window is remembered while it shows the track: the quick panels' process, which hears every
player change, looks (learn) a moment after a track starts or changes, and a click that finds the
track in a title remembers it too. A click then takes, in order: the window that shows the track,
the one remembered for that player, one that shows the artist, the one focused last.
The memory is one small file in the runtime dir, swapped in whole: a crash leaves the old one or
none, and a stale entry (a closed window) is never used, since only a window still among the
player's own is taken.
"""
from __future__ import annotations

import json
import os
import re
import sys
import unicodedata
from pathlib import Path

try:
    from common import env as _env
except ImportError:                     # loaded by its path (bin/digitalis): widgets/ is the package root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import env as _env

_WORD = re.compile(r"[^\w]+")
MEMO = _env.runtime_dir() / "media-window.json"
MPRIS = "org.mpris.MediaPlayer2."


def norm(s: str) -> str:
    """Case, width and punctuation aside: 'Drop Dead • Noise' and 'drop dead - noise' match."""
    return " ".join(_WORD.sub(" ", unicodedata.normalize("NFKC", s).casefold()).split())


def score(window_title: str, title: str, artist: str = "") -> int:
    """How surely a window title shows this track: 3 the whole title in it, 2 every word of it
    that is three letters or longer, 1 the artist only, 0 nothing."""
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
    """One name for a player from either side: 'org.mpris.MediaPlayer2.brave.instance82472' (D-Bus)
    and 'brave.instance82472' (playerctl's playerInstance)."""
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
    d.pop(_key(player), None)                             # to the end: the order is last use
    d[_key(player)] = address
    d = dict(list(d.items())[-8:])                       # a few players at most, the ones used last
    tmp = MEMO.with_name(f".{MEMO.name}.{os.getpid()}")
    try:
        MEMO.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(d))
        tmp.replace(MEMO)
    except OSError:
        tmp.unlink(missing_ok=True)


def learn(windows: list[dict], title: str, artist: str, player: str) -> dict | None:
    """While a track plays: the window whose title shows it, remembered for the player."""
    best = max(windows, key=lambda c: score(c.get("title", ""), title, artist), default=None)
    if best is not None and score(best.get("title", ""), title, artist) >= 2:
        remember(player, best.get("address", ""))
        return best
    return None


def pick(windows: list[dict], title: str, artist: str = "", player: str = "") -> dict | None:
    """Of a player's windows: the one that shows the track, else the one remembered for the
    player, else one that shows the artist, else the one focused last."""
    if not windows:
        return None
    if found := learn(windows, title, artist, player):
        return found
    if player and (addr := _read().get(_key(player))):
        if (kept := next((c for c in windows if c.get("address") == addr), None)) is not None:
            return kept
    return max(windows, key=lambda c: (score(c.get("title", ""), title, artist), -c.get("focusHistoryID", 99)))
