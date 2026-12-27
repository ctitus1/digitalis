"""The settings and the colours as they are now, for what a widget draws: state.json and palette.json.

A file is parsed again only after a change, so a look costs a stat, and a drawing can ask each time.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from . import labels
from .settings import clean

CONF = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CURRENT = CONF / "digitalis" / "current"
STATE = CONF / "digitalis" / "state.json"
THEMES = CONF / "digitalis" / "themes.json"

# Before the first palette has been rendered: SODIUM's colours, and the fonts that Digitalis installs.
FALLBACK = {"label": "SODIUM", "primary": "#f17b00", "primary_fill": "#ff984f", "primary_text": "#ffb687", "primary_soft": "#3e200b",
            "on_primary": "#171514", "fg": "#f0ece9", "fg_dim": "#bfbbb8", "muted": "#868280", "bg": "#171514", "bg_alt": "#1d1b19",
            "overlay": "#2b2827", "border": "#3a3736", "border_strong": "#4a4745", "warn": "#debf47", "error": "#ffa4a8",
            "cmap": ["#4a4745", "#555250", "#5f5c5a", "#6a6765", "#74716f", "#7f7b79", "#8e857f", "#a38c7e",
                     "#bb9278", "#d4976f", "#ed9b64", "#ffa363", "#ffb382", "#ffc39d", "#ffd2b6", "#ffe1cf"],
            "font": "Barlow Semi Condensed", "ui": "Inter", "mono": "JetBrainsMono Nerd Font"}


class Cached:
    """A JSON file with an object, parsed only after a change."""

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
            except (OSError, ValueError):          # in the middle of a write: keep the last good one
                return self.val
            self.key, self.val = key, val if isinstance(val, dict) else {}
        return self.val


PALETTE = Cached(CURRENT / "palette.json")
STATE_FILE = Cached(STATE)
_made: tuple = (None, None, {})                    # what colours() was made from, and what came out


def state() -> dict:
    return clean(STATE_FILE.get())


def mode_markup(mode: str, now: str | None = None) -> str:
    """Return a mode's glyph and name as the bar's tab has them (◢ SODIUM), in its own accent.

    IRIDIUM gets its accent only if it is the mode that is on, `now`.
    """
    return labels.mode_markup((PALETTE.get().get("modes") or {}).get(mode), mode, on=mode == now)


def colours() -> dict:
    """Return the colours of the mode that is on, and the fonts: "font" for headings, "ui" and "mono". Don't change it."""
    global _made
    pal, given = PALETTE.get(), STATE_FILE.get()
    if _made[0] is not pal or _made[1] is not given:
        modes, fonts = pal.get("modes") or {}, pal.get("fonts") or {}
        mode = modes.get(clean(given, mode=pal.get("mode"))["mode"]) or modes.get("orange") or {}
        named = {"font": fonts.get("display"), "ui": fonts.get("ui"), "mono": fonts.get("mono")}
        _made = pal, given, {**FALLBACK, **mode, **{k: v for k, v in named.items() if v}}
    return _made[2]
