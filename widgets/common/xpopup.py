"""Whether an X11 window is a menu, a tooltip or a hover card, which the user can't move or resize.

X11 apps draw those as unmanaged ("override-redirect") windows. Hyprland lists them with the other
floating windows, and nothing in its list tells them apart: Steam's menus have Steam's class. So the
X server is asked. As windows, Steam's menus had resize cursors along their sides, and the drag
zones took the clicks there.

    is_popup(client)        client: one entry of `hyprctl clients`

Only floating XWayland windows are asked about, and each one once, because the flag is set before a
window opens. If the server can't be asked, a floating X11 window without a title counts as a popup.
"""
from __future__ import annotations

from . import x11

KEEP = 256                              # answers to remember


def judge(client: dict, wins: list[x11.XWin]) -> bool | None:
    """Return whether this client is one of the popups in `wins`, or None if none matches it."""
    like = x11.match(client, wins)
    return all(w.popup for w in like) if like else None


_known: dict[tuple, bool] = {}


def is_popup(client: dict) -> bool:
    if not client.get("xwayland") or not client.get("floating"):
        return False
    if not client.get("class") and not client.get("initialClass"):
        return True
    key = tuple(client.get(k) for k in ("address", "pid", "initialClass", "initialTitle"))
    if key not in _known:
        try:
            told = judge(client, x11.windows())
        except OSError:
            told = None
        # Don't remember this: the window may be about to open.
        if told is None:
            return not client.get("title") and not client.get("initialTitle")
        if len(_known) >= KEEP:
            _known.clear()
        _known[key] = told
    return _known[key]
