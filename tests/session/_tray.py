"""An app with a tray icon, for test_tray.py.

usage: _tray.py COLOUR STATUS [ENTRY...]: a square icon of that colour (rrggbb), and a menu. An entry is
a label, or - for a line. SIGUSR1 makes the icon passive, SIGUSR2 active. It ends by SIGTERM, or by its
own entry "Quit", and prints each entry that is clicked.
"""
import os
import signal
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

V = GLib.Variant
XML = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/><property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="Menu" type="o" access="read"/><signal name="NewStatus"><arg type="s"/></signal></interface>
<interface name="com.canonical.dbusmenu"><property name="Version" type="u" access="read"/><property name="Status" type="s" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
<arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/><arg type="a(ia{sv})" direction="out"/></method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="in"/><arg type="u" direction="in"/></method>
</interface></node>"""
colour, status, *entries = sys.argv[1:]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
SIZE = 32
item = {"Category": V("s", "ApplicationStatus"), "Id": V("s", colour), "Title": V("s", colour), "Status": V("s", status), "IconName": V("s", ""),
        "IconPixmap": V("a(iiay)", [(SIZE, SIZE, (b"\xff" + bytes.fromhex(colour)) * SIZE * SIZE)]),
        "Menu": V("o", "/menu")}
props = [{"type": V("s", "separator")} if e == "-" else {"label": V("s", e)} for e in entries]


def asked(_bus, _sender, _path, _iface, method, args, call) -> None:
    if method == "GetLayout":
        kids = [V("(ia{sv}av)", (i, p, [])) for i, p in enumerate(props, 1)]
        call.return_value(V("(u(ia{sv}av))", (1, (0, {"children-display": V("s", "submenu")}, kids))))
    elif method == "GetGroupProperties":
        call.return_value(V("(a(ia{sv}))", ([(i, props[i - 1]) for i in args[0] or range(1, len(props) + 1) if 0 < i <= len(props)],)))
    elif method == "AboutToShow":
        call.return_value(V("(b)", (False,)))
    else:
        call.return_value(None)
        if method == "Event" and args[1] == "clicked":
            print(entries[args[0] - 1], flush=True)
            if entries[args[0] - 1] == "Quit":
                os._exit(0)


for path, iface in zip(("/item", "/menu"), Gio.DBusNodeInfo.new_for_xml(XML).interfaces):
    values = item if path == "/item" else {"Version": V("u", 2), "Status": V("s", "normal")}
    bus.register_object(path, iface, asked, lambda *a, v=values: v[a[4]], None)


def turn(now: str) -> bool:
    item["Status"] = V("s", now)
    bus.emit_signal(None, "/item", "org.kde.StatusNotifierItem", "NewStatus", V("(s)", (now,)))
    return True


def register(*_a) -> None:
    bus.call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher", "RegisterStatusNotifierItem",
             V("(s)", ("/item",)), None, Gio.DBusCallFlags.NONE, 2000, None, None)


GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, turn, "Passive")
GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR2, turn, "Active")
Gio.bus_watch_name_on_connection(bus, "org.kde.StatusNotifierWatcher", Gio.BusNameWatcherFlags.NONE, register, None)
GLib.MainLoop().run()
