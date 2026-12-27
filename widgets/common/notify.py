"""Notifications with buttons that wait for a click, sent over D-Bus.

`ask()` sends the Notify call itself (Gio, no GTK), and waits for ActionInvoked or
NotificationClosed for that card. It does so on a main context of its own, so any thread can call
it, also a worker thread of a GTK widget.
"""
# Not `notify-send -A`: version 0.8.8 (libnotify-bin) says "Actions are not supported by this
# notifications server" and leaves them out, although mako lists "actions" in its capabilities.
# A click on such a card did nothing.
from __future__ import annotations

import gi

gi.require_version("Gio", "2.0")
gi.require_version("GLib", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

BUS = "org.freedesktop.Notifications"
PATH = "/org/freedesktop/Notifications"
IFACE = "org.freedesktop.Notifications"
URGENCY = {"low": 0, "normal": 1, "critical": 2}


def pixels(pic) -> GLib.Variant:
    """Return a GdkPixbuf as the hint `image-data`.

    Make it small before: mako keeps the last 50 cards, each with its picture as it came.
    """
    head = (pic.get_width(), pic.get_height(), pic.get_rowstride(), pic.get_has_alpha(), pic.get_bits_per_sample(), pic.get_n_channels())
    return GLib.Variant.new_tuple(*(GLib.Variant(kind, v) for kind, v in zip("iiibii", head, strict=True)),
                                  GLib.Variant.new_from_bytes(GLib.VariantType("ay"), pic.read_pixel_bytes(), True))


def ask(title: str, body: str = "", actions: tuple[tuple[str, str], ...] = (("default", ""),), *,
        subject: str = "", icon="", urgency: str = "normal", tag: str = "",
        expire_ms: int = -1, wait: float = 3600.0, over=None) -> str | None:
    """Show a notification, and return the key of the action that the user picked.

    None: the card went without an answer, the bus failed, or `wait` seconds passed. This blocks.

    Args:
        actions: Pairs of key and label. mako runs "default" on a left click.
        icon: Its name, the path of a picture, or a GdkPixbuf.
        expire_ms: -1 is the server's own time.
        over: Called four times a second. Once it returns True, the card is closed.
    """
    ctx = GLib.MainContext.new()
    ctx.push_thread_default()
    subs: list[int] = []
    bus = None
    answer: dict[str, str | None] = {}
    nid = 0
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)

        def dbus(method: str, args: GLib.Variant, rtype: str):
            return bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", method,
                                 args, GLib.VariantType(rtype), Gio.DBusCallFlags.NONE, 5000, None).unpack()[0]

        server = ""

        def on_owner(_conn, _sender, _path, _iface, _name, params) -> None:
            # The server ended or gave the name up. Its cards are gone, and no answer will come.
            if params.unpack()[1] == server:
                answer.setdefault("key", None)

        # Listen before asking who the server is, or a change in between would be missed.
        subs.append(bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                         "/org/freedesktop/DBus", BUS, Gio.DBusSignalFlags.NONE, on_owner))
        # Use the server's own bus name for as long as the card is up. Another server counts from 1
        # again. A click on a different card with the same number would then be the answer, for
        # example "yes, close the apps with unsaved work".
        dbus("StartServiceByName", GLib.Variant("(su)", (BUS, 0)), "(u)")
        server = dbus("GetNameOwner", GLib.Variant("(s)", (BUS,)), "(s)")

        def on_signal(_conn, _sender, _path, _iface, name, params) -> None:
            args = params.unpack()
            if not nid or args[0] != nid:
                return
            answer.setdefault("key", args[1] if name == "ActionInvoked" else None)

        # Subscribe before the card exists, so that no answer is missed.
        subs += [bus.signal_subscribe(server, IFACE, sig, PATH, None, Gio.DBusSignalFlags.NONE, on_signal)
                 for sig in ("ActionInvoked", "NotificationClosed")]
        hints = {"urgency": GLib.Variant("y", URGENCY.get(urgency, 1)), "desktop-entry": GLib.Variant("s", "digitalis")}
        if tag:
            hints["x-canonical-private-synchronous"] = GLib.Variant("s", tag)
        if not isinstance(icon, str):
            hints["image-data"], icon = pixels(icon), ""
        flat = [s for key, label in actions for s in (key, label)]
        reply = bus.call_sync(server, PATH, IFACE, "Notify",
                              GLib.Variant("(susssasa{sv}i)", (subject or "Digitalis", 0, icon, title, body, flat, hints, expire_ms)),
                              GLib.VariantType("(u)"), Gio.DBusCallFlags.NONE, 5000, None)
        nid = reply.unpack()[0]
        timer = GLib.timeout_source_new(max(0, int(wait * 1000)))
        timer.set_callback(lambda *_: answer.setdefault("late", "") and False)
        timer.attach(ctx)
        look = GLib.timeout_source_new(250)
        look.set_callback(lambda *_: not over() or answer.setdefault("late", "") and False)
        if over is not None:
            look.attach(ctx)
        while not answer:
            ctx.iteration(True)
        timer.destroy()
        look.destroy()
        # Nobody answered in time, so close a question that nothing waits for.
        if "key" not in answer:
            bus.call_sync(server, PATH, IFACE, "CloseNotification", GLib.Variant("(u)", (nid,)),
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
