"""Notifications that wait for a click: what notify-send -A should do and, here, doesn't.

notify-send 0.8.8 (libnotify-bin) prints "Actions are not supported by this notifications server.
Displaying non-interactively." and shows the card without its actions, although mako lists
"actions" in its capabilities (libnotify's own notify_get_server_caps() sees them too). So a click
on such a card did nothing: "click to open" on a capture, the log-out question.

This sends the Notify call over D-Bus itself (Gio, no GTK) and waits for ActionInvoked or
NotificationClosed for that notification, on a private main context, so it can be called from any
thread, including a worker thread of a GTK widget whose main loop is busy elsewhere.
"""
from __future__ import annotations

import time

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

BUS = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
IFACE = "org.freedesktop.Notifications"
URGENCY = {"low": 0, "normal": 1, "critical": 2}


def ask(title: str, body: str = "", actions: tuple[tuple[str, str], ...] = (("default", ""),), *,
        app: str = "digitalis", icon: str = "", urgency: str = "normal", tag: str = "",
        expire_ms: int = -1, wait: float = 3600.0) -> str | None:
    """Show a notification with these (key, label) actions; mako runs "default" on a left click.
    Returns the key of the action the user picked, or None when the card was dismissed, expired
    (expire_ms; -1 = the server's default for its kind), replaced, or `wait` seconds went by (the
    card is then taken down). Never raises for a missing or broken notification server: None."""
    ctx = GLib.MainContext.new()
    ctx.push_thread_default()
    subs: list[int] = []
    bus = None
    answer: dict[str, str | None] = {}
    nid = 0
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        def on_signal(_conn, _sender, _path, _iface, name, params) -> None:
            args = params.unpack()
            if not nid or args[0] != nid:
                return
            answer.setdefault("key", args[1] if name == "ActionInvoked" else None)

        # subscribed on our context before the card exists, so no answer can come before we listen
        subs = [bus.signal_subscribe(None, IFACE, sig, PATH, None, Gio.DBusSignalFlags.NONE, on_signal)
                for sig in ("ActionInvoked", "NotificationClosed")]
        hints = {"urgency": GLib.Variant("y", URGENCY.get(urgency, 1))}
        if tag:
            hints["x-canonical-private-synchronous"] = GLib.Variant("s", tag)
        flat = [s for key, label in actions for s in (key, label)]
        reply = bus.call_sync(BUS, PATH, IFACE, "Notify",
                              GLib.Variant("(susssasa{sv}i)", (app, 0, icon, title, body, flat, hints, expire_ms)),
                              GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
        nid = reply.unpack()[0]
        end = time.monotonic() + wait
        while "key" not in answer:
            left = end - time.monotonic()
            if left <= 0:
                break
            timer = GLib.timeout_source_new(int(min(left, 1.0) * 1000) + 1)
            timer.set_callback(lambda *_: False)
            timer.attach(ctx)
            ctx.iteration(True)
            timer.destroy()
        if "key" not in answer:              # nobody answered in time: don't leave a question nobody hears
            bus.call_sync(BUS, PATH, IFACE, "CloseNotification", GLib.Variant("(u)", (nid,)),
                          None, Gio.DBusCallFlags.NONE, 2000, None)
        return answer.get("key")
    except GLib.Error:
        return None
    finally:
        if bus is not None:
            for s in subs:
                bus.signal_unsubscribe(s)
        ctx.pop_thread_default()


if __name__ == "__main__":
    import sys
    print(ask(sys.argv[1] if len(sys.argv) > 1 else "Test", sys.argv[2] if len(sys.argv) > 2 else "",
              (("default", "Go"), ("other", "Other")), wait=float(sys.argv[3]) if len(sys.argv) > 3 else 20.0))
