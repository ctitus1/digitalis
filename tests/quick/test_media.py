#!/usr/bin/env python3
"""MEDIA: what the players say over MPRIS, as the cards show it."""
import subprocess
import sys
import time

from _rig import App, panels, run, spin, world

world(bus=True)
q, media, hover = (panels(m) for m in ("mpris", "media", "hover"))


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
    assert next(iter(m.live()), None) is b                      # both there at the start: the one that plays
    says(a, "Playing")
    assert next(iter(m.live()), None) is a
    b.status, b.active = "Stopped", 0.0              # b is new: its first question failed, then it plays
    says(b, "Playing")
    assert next(iter(m.live()), None) is b
    says(b, "Playing", since=m.SINCE_BEFORE)                 # and the question asked again is answered
    assert next(iter(m.live()), None) is b



def player(name: str, status: str, title: str, active: float, **meta):
    p = q.Player(f"org.mpris.MediaPlayer2.{name}")
    p.status, p.active, p.meta = status, active, {"xesam:title": title, **meta}
    return p


def test_a_card_for_each_player() -> None:
    m = q.Mpris()
    app = App()
    app.mpris = m
    for p in (player("rhythmbox", "Paused", "Song", 1.0), player("brave.instance7", "Paused", "Page", 2.0, **{"xesam:album": "A"}),
              player("mpv", "Playing", "Film", 3.0), player("vlc", "Stopped", "Old", 9.0)):
        m.players[p.name] = p
    started = []
    cards = media.MediaCards(app, ("Mine", lambda: started.append(1)))

    def said() -> list[tuple[str, str]]:
        out, w = [], cards.get_first_child()
        while w is not None:
            c = w.get_child()
            if w.get_reveal_child():
                out.append((c.what.get_text(), c.title.get_text()))
            w = w.get_next_sibling()
        return out
    three = [("VIDEO", "Film"), ("MUSIC", "Page"), ("MUSIC", "Song")]
    cards.update(sort=True)
    assert said() == three, said()
    m.players["org.mpris.MediaPlayer2.rhythmbox"].active = 4.0       # it plays: no card moves until the next opening
    cards.update()
    assert said() == three, said()
    cards.update(sort=True)
    assert said() == [three[2], *three[:2]], said()
    for n in ("rhythmbox", "brave.instance7", "mpv"):
        del m.players[f"org.mpris.MediaPlayer2.{n}"]
        cards.update()
    assert said() == [("MUSIC", "Nothing playing")], said()          # the opener is back
    cards.cards[""].go()
    assert started == [1]
    late = player("spotify", "Playing", "New", 5.0)
    m.players[late.name] = late
    cards.update()
    assert said() == [("MUSIC", "New")] and [p.app for p in cards.players] == ["spotify"], said()


def test_the_title_opens_media_in_each_state() -> None:
    """PAUSED is padded with an invisible character. The pointer's module is the title all the same."""
    h = hover.Hover(App())
    for text in ("PLAYING Song", "PAUSED\u200b Song", "PAUSED\u200b\u200b Song", "\u2060Song", "NOT PLAYING\u200a"):
        assert (h.classify(text, set()) or ("", ""))[1] == "media", text


def test_the_clock_opens_its_panel_in_any_format() -> None:
    h = hover.Hover(App())
    for text in ("Wed 09 Dec 05:46", f"{hover.CLOCK_MARK}Wed 09 Dec 05:46:21", f"{hover.CLOCK_MARK}05:46 PM"):
        assert h.classify(text, set()) == ("clock", "calendar"), text
    assert h.classify("\u25cf  0:42", set()) is None                 # a recording's time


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


def test_a_place_picked_in_one_track_is_not_for_the_next() -> None:
    m, app = q.Mpris(), App()
    app.mpris, asked = m, []
    p = m.players["x"] = player("mpv", "Playing", "One", 1.0, **{"mpris:length": 100_000_000, "mpris:trackid": "/t/1"})
    p.can_seek = True
    m.seek = lambda _p, to: asked.append(round(to))
    card = media.MediaCards(app)
    card.update()
    bar = next(iter(card.cards.values())).bar
    bar.set_value(50)
    bar.set_value(60)
    assert spin(lambda: asked == [60]), asked                        # once, where it came to rest
    bar.set_value(70)
    p.meta = {**p.meta, "xesam:title": "Two"}
    card.update()
    assert not spin(lambda: len(asked) > 1, 0.3), asked


def test_a_player_that_answers_late() -> None:
    q.Mpris.ASK_AGAIN_MS = 50
    m = q.Mpris()
    player = subprocess.Popen([sys.executable, "-c", PLAYER, "late", "2"], stdout=subprocess.DEVNULL)
    try:
        assert spin(lambda: (p := next(iter(m.live()), None)) is not None and p.identity and p.pid), m.players
        p = next(iter(m.live()), None)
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
        assert spin(lambda: (p := next(iter(m.live()), None)) is not None and p.app == "old")
        start("new")
        assert spin(lambda: len(m.players) == 2 and all(p.title for p in m.players.values()))
        assert next(iter(m.live()), None).app == "new"
    finally:
        for p in there:
            p.kill()
            p.wait()
            p.stdout.close()


if __name__ == "__main__":
    run(globals())
