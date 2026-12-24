"""Stand-ins for what the bar follows on the session bus.

usage: _stand.py [TITLE] [ICON...]: a player that plays TITLE ("" for none), and a tray icon for
each icon name.
"""
import sys

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

V = GLib.Variant
PLAYER = """<node><interface name="org.mpris.MediaPlayer2"><property name="Identity" type="s" access="read"/></interface>
<interface name="org.mpris.MediaPlayer2.Player">
<method name="PlayPause"/><method name="Next"/><method name="Previous"/>
<property name="PlaybackStatus" type="s" access="read"/><property name="Metadata" type="a{sv}" access="read"/>
<property name="Position" type="x" access="read"/><property name="CanControl" type="b" access="read"/>
<property name="CanPlay" type="b" access="read"/><property name="CanPause" type="b" access="read"/></interface></node>"""
ICON = """<node><interface name="org.kde.StatusNotifierItem">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/><property name="ItemIsMenu" type="b" access="read"/></interface></node>"""

title, icons = sys.argv[1] if sys.argv[1:] else "", sys.argv[2:]
bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def serve(path: str, xml: str, props: dict) -> None:
    for iface in Gio.DBusNodeInfo.new_for_xml(xml).interfaces:
        bus.register_object(path, iface, lambda *a: a[-1].return_value(None), lambda *a: props[a[4]], None)


if title:
    artist, _, name = title.partition(" - ")
    serve("/org/mpris/MediaPlayer2", PLAYER, {
        "Identity": V("s", "Box"), "PlaybackStatus": V("s", "Playing"), "Position": V("x", 0),
        "Metadata": V("a{sv}", {"mpris:trackid": V("o", "/t/1"), "xesam:title": V("s", name), "xesam:artist": V("as", [artist]),
                                "mpris:length": V("x", 240_000_000)}),
        "CanControl": V("b", True), "CanPlay": V("b", True), "CanPause": V("b", True)})
    Gio.bus_own_name_on_connection(bus, "org.mpris.MediaPlayer2.box", Gio.BusNameOwnerFlags.NONE, None, None)
for i, icon in enumerate(icons):
    serve(f"/item{i}", ICON, {"Category": V("s", "ApplicationStatus"), "Id": V("s", f"box{i}"), "Title": V("s", icon),
                              "Status": V("s", "Active"), "IconName": V("s", icon), "ItemIsMenu": V("b", False)})


def register(*_a) -> None:
    """The tray is there (Waybar has started, or started again)."""
    for i in range(len(icons)):
        bus.call("org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher", "org.kde.StatusNotifierWatcher",
                 "RegisterStatusNotifierItem", V("(s)", (f"/item{i}",)), None, Gio.DBusCallFlags.NONE, 2000, None, None)


Gio.bus_watch_name_on_connection(bus, "org.kde.StatusNotifierWatcher", Gio.BusNameWatcherFlags.NONE, register, None)
GLib.MainLoop().run()
