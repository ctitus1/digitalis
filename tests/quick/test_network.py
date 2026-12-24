#!/usr/bin/env python3
"""NETWORK: a password typed for one network never reaches another.

The saved networks are the ones that NetworkManager has now.
"""
import os
from pathlib import Path

from _rig import App, panels, run, spin, world

world()
q = panels("network")
from gi.repository import Gdk  # noqa: E402


def net(ssid: str, **k) -> dict:
    return {"ssid": ssid, "signal": 60, "secure": True, "used": False, "enterprise": False,
            "hex": ssid.encode().hex().upper(), **k}


def panel(nets: list[dict], saved: dict | None = None):
    p = q.Network(App())
    p.sent = []
    p.do = lambda ssid, _msg, *_cmd, stdin=None: p.sent.append((ssid, stdin))
    p.show({"on": True, "dev": "wlan0", "eth": "", "ip": "", "saved": saved or {}, "rescan": False, "nets": nets})
    return p


def test_password_stays_with_its_network() -> None:
    a, b = net("A"), net("B")
    p = panel([a, b])
    p.pick("A")
    p.pass_entry.set_text("secret-of-A")
    p.pass_entry.get_delegate().set_visibility(True)          # the eye: shown while typing it
    p.show({**p.d, "nets": [{**a, "signal": 30}, b]})          # a live read under it keeps what is typed
    assert p.pass_entry.get_text() == "secret-of-A"
    p.pick("B")
    assert p.asking == "B" and p.pass_box.get_parent() is p.rows["B"][0]
    assert p.pass_entry.get_text() == "" and not p.pass_entry.get_delegate().get_visibility()
    p.connect_to()
    assert p.sent == [], p.sent
    p.pass_entry.set_text("secret-of-B")
    p.connect_to()
    assert p.sent == [("B", "secret-of-B\n")], p.sent


def test_a_slow_paste_stays_with_its_network() -> None:
    """The clipboard's owner answers after another network was picked.

    The paste isn't for that one.
    """
    Gdk.Display.get_default().get_clipboard().set_content(Gdk.ContentProvider.new_for_value("secret-of-A"))
    p = panel([net("A"), net("B")])
    p.pick("A")
    old = p.pass_entry
    old.get_delegate().activate_action("clipboard.paste", None)
    assert old.get_text() == ""                               # asked for, not there yet
    p.pick("B")
    assert spin(lambda: old.get_text() == "secret-of-A")
    assert p.pass_entry.get_text() == ""
    p.connect_to()
    assert p.sent == [], p.sent


def test_nmcli_fields() -> None:
    assert q.nm_split(r"*:Caf\: 5G:70:WPA2") == ["*", "Caf: 5G", "70", "WPA2"]
    assert q.nm_split(r" :back\\:50:") == [" ", "back\\", "50", ""]          # an SSID ending in a backslash
    assert q.nm_split("") == [""]


def test_no_answer_is_not_no_adapter() -> None:
    """NetworkManager is away for a moment, or nmcli is missing.

    nmcli then writes to stderr and exits with 8. The last reading stays, and the head says that it
    is old.
    """
    folder = Path(os.environ["XDG_RUNTIME_DIR"]) / "bin"
    folder.mkdir()
    (folder / "nmcli").write_text("#!/bin/sh\necho 'Error: NetworkManager is not running.' >&2\nexit 8\n")
    (folder / "nmcli").chmod(0o755)
    p, path = panel([net("Home", used=True)]), os.environ["PATH"]
    try:
        for os.environ["PATH"] in (f"{folder}:{path}", str(folder / "nothing")):
            p.sub_bad = False
            p.reader()
            assert spin(lambda: p.sub_bad) and p.last_sub == "Couldn't refresh", p.last_sub
            assert p.wifi_head.get_visible() and p.list.get_visible() and list(p.rows) == ["Home"]
    finally:
        os.environ["PATH"] = path


class Bus:
    """NetworkManager's settings, as its D-Bus gives them. A profile without settings fails."""

    def __init__(self, profiles: dict) -> None:
        self.profiles = profiles

    def call_sync(self, _name, path, _iface, method, *_a):
        if method == "ListConnections":
            return q.GLib.Variant("(ao)", (list(self.profiles),))
        s = self.profiles[path]
        if s is None:
            raise q.GLib.Error("gone")
        uuid, ssid, used = s
        d = {"connection": {"uuid": q.GLib.Variant("s", uuid), "timestamp": q.GLib.Variant("t", used)}}
        if ssid:
            d["802-11-wireless"] = {"ssid": q.GLib.Variant("ay", ssid)}
        return q.GLib.Variant("(a{sa{sv}})", (d,))


def test_saved_networks_are_read_afresh() -> None:
    bus = Bus({"/1": ("u1", b"A", 5), "/2": ("u2", b"", 9), "/3": ("u3", "Café".encode(), 1)})
    real, q.Gio.bus_get_sync = q.Gio.bus_get_sync, lambda *_a: bus
    try:
        assert q.Network.saved_networks() == {"41": "u1", "436166C3A9": "u3"}
        bus.profiles["/1"] = ("u1", b"B", 5)                       # its SSID edited: the same uuid
        bus.profiles["/3"] = None                                 # deleted between the two questions
        assert q.Network.saved_networks() == {"42": "u1"}
        bus.profiles["/3"] = ("u3", b"B", 7)                       # two profiles for one network
        assert q.Network.saved_networks() == {"42": "u3"}
    finally:
        q.Gio.bus_get_sync = real


def test_an_ssid_that_is_not_utf8() -> None:
    """Two saved networks have Latin-1 names.

    The panel shows NetworkManager's own reading of them, and each row brings up its own profile.
    """
    said = {"WIFI": "enabled", "DEVICE,TYPE,STATE": "wlan0:wifi:disconnected",
            "IN-USE,SSID,SIGNAL,SECURITY,SSID-HEX": " :Café:70:WPA2:436166E9\n :Cafè:60:WPA2:436166E8"}
    bus = Bus({"/1": ("ue", b"Caf\xe9", 5), "/2": ("ue2", b"Caf\xe8", 9)})
    real, q.Gio.bus_get_sync, out, q.out = q.Gio.bus_get_sync, lambda *_a: bus, q.out, lambda *cmd, **_k: said.get(cmd[3], "")
    try:
        d = q.Network.read()
    finally:
        q.Gio.bus_get_sync, q.out = real, out
    p = panel([])
    ran = []
    p.do = lambda ssid, _msg, *cmd, **_k: ran.append((ssid, cmd[-1]))
    p.show(d)
    p.pick("Café")
    p.pick("Cafè")
    assert ran == [("Café", "ue"), ("Cafè", "ue2")], ran


def test_a_network_without_a_name() -> None:
    p = panel([net("   "), net("A")])
    assert q.shown_name("   ") == "" and q.shown_name("A") == "A"
    said = []

    def walk(w) -> None:
        if hasattr(w, "get_text"):
            said.append(w.get_text())
        c = w.get_first_child()
        while c is not None:
            walk(c)
            c = c.get_next_sibling()
    walk(p.body)
    assert q.HIDDEN in said and "A" in said


def test_an_empty_password_is_not_sent() -> None:
    p = panel([net("A")])
    p.pick("A")
    p.connect_to()
    assert p.sent == [] and p.pass_entry.has_css_class("bad")


def test_a_refused_password_is_asked_for_again() -> None:
    """A refused password is asked for again, by nmcli's message and not by the text on the row.

    A network that signs in with a name has no field.
    """
    p = panel([net("A")])
    p.app.shown, p.app.current = True, "network"
    real, q.run = q.run, lambda *_a, **_k: (False, "Error: Secrets were required, but not provided.")
    try:
        q.Network.do(p, "A", "connecting…", "nmcli")
        assert spin(lambda: p.asking == "A") and "password" in p.errors["A"], p.errors
        q.run, p.asking = lambda *_a, **_k: (False, "No network with SSID 'A' found"), None
        q.Network.do(p, "A", "connecting…", "nmcli")
        assert spin(lambda: "A" in p.errors) and p.asking is None and p.errors["A"] == "It's no longer in range."
    finally:
        q.run = real
    assert q.Network.explain("no secrets", enterprise=True)[1] is False
    assert q.Network.explain("", doing="disconnecting…")[0] == "It didn't disconnect."


def test_still_on_only_while_it_is() -> None:
    """A switch-off that failed says so until Wi-Fi is off after all."""
    p = panel([])
    p.problem = (False, "Wi-Fi is still on.")
    p.show(p.d)
    assert p.status.get_text() == "Wi-Fi is still on." and p.status.has_css_class("bad")
    p.show({**p.d, "on": False})
    assert p.status.get_text() == "Wi-Fi is off" and not p.status.has_css_class("bad")


if __name__ == "__main__":
    run(globals())
