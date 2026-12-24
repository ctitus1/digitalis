#!/usr/bin/env python3
"""MEDIA: what the players say over MPRIS, as the cards show it."""
import subprocess
import sys
import time

from _rig import panels, run, spin, world

world(bus=True, display=False)
q = panels("mpris")


def test_a_new_rate_counts_from_now() -> None:
    m = q.Mpris()                                    # nothing on this bus: it hears nothing by itself
    p = q.Player("org.mpris.MediaPlayer2.test")
    m._update(p, {"PlaybackStatus": "Playing", "Rate": 1.0, "Position": 0,
                  "Metadata": {"xesam:title": "T", "mpris:length": 600_000_000}}, since=m.SINCE_BEFORE)
    p.pos_at -= 60                                   # a minute goes by
    m._update(p, {"Rate": 2.0})
    assert abs(p.position() - 60) < 1, p.position()
    p.pos_at -= 10
    assert abs(p.position() - 80) < 1, p.position()
    m._update(p, {"Rate": 1.0, "Position": 5_000_000})
    assert abs(p.position() - 5) < 1 and p.pos_at <= time.monotonic()


def test_whose_turn_it_is() -> None:
    def says(p, status: str, title: str = "T", **k) -> None:
        m._update(p, {"PlaybackStatus": status, "Position": 0, "Metadata": {"xesam:title": title}}, **k)
    m = q.Mpris()
    a, b = (m.players.setdefault(n, q.Player(n)) for n in ("org.mpris.MediaPlayer2.a", "org.mpris.MediaPlayer2.b"))
    says(a, "Paused", since=m.SINCE_BEFORE)
    says(b, "Playing", since=m.SINCE_BEFORE)
    assert m.pick("music") is b                      # both there at the start: the one that plays
    says(a, "Playing")
    assert m.pick("music") is a
    b.status, b.active = "Stopped", 0.0              # b is new: its first question failed, then it plays
    says(b, "Playing")
    assert m.pick("music") is b
    says(b, "Playing", since=m.SINCE_BEFORE)                 # and the question asked again is answered
    assert m.pick("music") is b


# a player, already playing: "NAME N", on the bus before it can answer, so that its first N
# questions fail
PLAYER = '''
import sys
from gi.repository import Gio, GLib
XML = """<node><interface name="org.freedesktop.DBus.Properties"><method name="GetAll">
<arg type="s" direction="in"/><arg type="a{sv}" direction="out"/></method></interface></node>"""
bus, asked = Gio.bus_get_sync(Gio.BusType.SESSION), []
SAYS = {"org.mpris.MediaPlayer2": {"Identity": GLib.Variant("s", "Late Player"), "CanRaise": GLib.Variant("b", True)},
        "org.mpris.MediaPlayer2.Player": {"PlaybackStatus": GLib.Variant("s", "Playing"),
                                          "Metadata": GLib.Variant("a{sv}", {"xesam:title": GLib.Variant("s", "Song")})}}
def call(_c, _s, _p, _i, _m, args, inv):
    asked.append(1)
    if len(asked) <= int(sys.argv[2]):
        inv.return_dbus_error("org.freedesktop.DBus.Error.Failed", "not yet")
    else:
        inv.return_value(GLib.Variant("(a{sv})", (SAYS[args[0]],)))
bus.register_object_with_closures2("/org/mpris/MediaPlayer2", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
Gio.bus_own_name_on_connection(bus, "org.mpris.MediaPlayer2." + sys.argv[1], 0, lambda *_: print("up", flush=True), None)
GLib.MainLoop().run()
'''


def test_a_player_that_answers_late() -> None:
    q.Mpris.ASK_AGAIN_MS = 50
    m = q.Mpris()
    player = subprocess.Popen([sys.executable, "-c", PLAYER, "late", "2"], stdout=subprocess.DEVNULL)
    try:
        assert spin(lambda: (p := m.pick("music")) is not None and p.identity and p.pid), m.players
        p = m.pick("music")
        assert (p.title, p.source(), p.can_raise, p.pid) == ("Song", "LATE", True, player.pid)
    finally:
        player.kill()
        player.wait()
    assert spin(lambda: not m.players)


def test_a_player_that_comes_playing_is_the_newest() -> None:
    """A player that comes up playing is the newest.

    Its first message is that it plays, while another has played since before the login.
    """
    def start(name: str) -> None:
        there.append(subprocess.Popen([sys.executable, "-c", PLAYER, name, "0"], stdout=subprocess.PIPE, text=True))
        assert there[-1].stdout.readline() == "up\n"
    there: list = []
    try:
        start("old")
        m = q.Mpris()
        assert spin(lambda: (p := m.pick("music")) is not None and p.app == "old")
        start("new")
        assert spin(lambda: len(m.players) == 2 and all(p.title for p in m.players.values()))
        assert m.pick("music").app == "new"
    finally:
        for p in there:
            p.kill()
            p.wait()
            p.stdout.close()


if __name__ == "__main__":
    run(globals())
