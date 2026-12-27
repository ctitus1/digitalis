"""Notifications: what they offer, what you missed, and Do not disturb (`digitalis notifications`, `digitalis dnd`).

mako shows no buttons. A click takes a notification's default action, and the menu here has them all.
"""
from __future__ import annotations

import html
import json
import re

from .base import Fail, usage
from .proc import is_quiet, notify, osd_say, sh
from .menus import menu_pick

BUS = ("busctl", "--user", "--json=short", "call", "org.freedesktop.Notifications", "/fr/emersion/Mako", "fr.emersion.Mako")
SILENT = "The notification service isn't answering."
# At most this many earlier ones, as max-history in templates/mako.
KEPT = 50


def listed(what: str) -> list[dict] | None:
    """Return mako's notifications, newest first, or None if it doesn't answer. `what` is a method of its bus."""
    r = sh(*BUS, what, capture=True, timeout=2)
    try:
        cards = [{k: v.get("data") for k, v in c.items()} for c in json.loads(r.stdout)["data"][0]]
    except (AttributeError, ValueError, KeyError, IndexError, TypeError):
        return None
    return sorted(cards, key=lambda c: -c.get("id", 0))


def plain(text: str) -> str:
    """Return a title or a text on one line, without markup."""
    return " ".join(html.unescape(re.sub(r"</?(?:b|i|u|a|img)\b[^<>]*>", "", text or "")).split())


def choices(card: dict) -> list[tuple[str, str]]:
    """Return a notification's actions as (key, label), the one that a click takes first."""
    acts = card.get("actions") or {}
    first = [("default", plain(acts["default"]) or "Open")] if "default" in acts else []
    return first + [(k, plain(label) or k) for k, label in sorted(acts.items()) if k != "default"]


def about(card: dict) -> tuple[str, str, str]:
    """Return a notification's title, text and app, each on one line and none empty but the text."""
    app = plain(card.get("app-name")) or "Notification"
    title, body = plain(card.get("summary")), plain(card.get("body"))
    return title or body or app, body if title else "", app


def gone() -> None:
    notify("That notification has gone", "It timed out, and what it offered went with it.", subject="Notifications", tag="digitalis-notes")


def act(n: int, key: str) -> None:
    """Take a notification's action, or dismiss it with the key ""."""
    if key:
        if n not in {c.get("id") for c in listed("ListNotifications") or []}:
            return gone()
        sh("makoctl", "invoke", "-n", str(n), key)
    sh("makoctl", "dismiss", "-n", str(n))           # invoke leaves it up, unlike a click


def pick_choice(card: dict) -> None:
    """Show what one notification offers."""
    title, body, app = about(card)
    offered = [*choices(card), ("", "Dismiss")]
    i = menu_pick("NOTIFICATION", [{"label": label, "section": app} for _key, label in offered], name="notifications",
                  note=" · ".join(x for x in (title, body) if x))
    if i is not None:
        act(card["id"], offered[i][0])


def copy(card: dict) -> None:
    # Not as an argument: wl-copy stays for as long as this is on the clipboard, and any account can read its command line.
    r = sh("wl-copy", "--type", "text/plain", input="\n".join(x for x in (card.get("summary"), card.get("body")) if x))
    notify("Notification copied" if r and r.returncode == 0 else "Notification not copied", subject="Clipboard", tag="digitalis-clip")


def clear() -> None:
    """Dismiss them all, the newest last, as `makoctl restore` takes the last one dismissed.

    `makoctl dismiss --all` begins with the newest, and leaves the oldest to be restored.
    """
    up = listed("ListNotifications")
    if up is None:
        raise Fail(SILENT)
    for c in reversed(up):
        sh("makoctl", "dismiss", "-n", str(c["id"]))


def cmd_notifications(args: list[str]) -> None:
    """Handle `digitalis notifications [ID|clear]`. With an ID, as from a middle click, only that one."""
    if args == ["clear"]:
        return clear()
    if len(args) > 1 or args and not args[0].isdigit():
        usage("notifications")
    up = listed("ListNotifications")
    if up is None:
        raise Fail(SILENT)
    if args:
        card = next((c for c in up if c.get("id") == int(args[0])), None)
        return pick_choice(card) if card else gone()
    rows, does = [], []
    for c in up:
        title, body, app = about(c)
        rows.append({"label": title, "hint": app, "section": "On the screen", "about": body, "text": f"{title} {app} {body}", "more": True})
        does.append(lambda c=c: pick_choice(c))
    for c in (listed("ListHistory") or [])[:KEPT]:
        title, body, app = about(c)
        rows.append({"label": title, "hint": app, "section": "Earlier, to copy", "about": body, "text": f"{title} {app} {body}"})
        does.append(lambda c=c: copy(c))
    quiet = bool(is_quiet())
    rows.append({"label": "Do not disturb", "hint": "On" if quiet else "Off", "section": "All", "counted": False,
                 "text": "do not disturb dnd quiet silence"})
    does.append(lambda: set_quiet(not quiet))
    if up:
        rows.append({"label": "Clear all", "section": "All", "counted": False})
        does.append(clear)
    i = menu_pick("NOTIFICATIONS", rows, name="notifications", noun=["notification", "notifications"])
    if i is not None:
        does[i]()


def set_quiet(on: bool) -> None:
    r = sh("makoctl", "mode", "-a" if on else "-r", "dnd", timeout=2)
    if not r or r.returncode:
        raise Fail(SILENT)
    osd_say(f"dnd {int(on)}")


def cmd_dnd(args: list[str]) -> None:
    """Handle `digitalis dnd [on|off|toggle|get]`."""
    want = args[0] if args else "toggle"
    if len(args) > 1 or want not in ("on", "off", "toggle", "get"):
        usage("dnd")
    was = is_quiet()
    if want == "get":
        return print({None: "none", True: "on", False: "off"}[was])
    if was is None:
        raise Fail(SILENT)
    on = not was if want == "toggle" else want == "on"
    set_quiet(on)
    print("on" if on else "off")
