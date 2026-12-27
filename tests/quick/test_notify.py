#!/usr/bin/env python3
"""A question asked with a notification is answered by its own card only."""
import subprocess
import sys
import threading
import time

from _rig import WIDGETS, run, world

world(bus=True, display=False)
sys.path.insert(0, str(WIDGETS))
from common import notify  # noqa: E402

# A notification server that numbers its cards from 1, as mako does each time it starts. On stdin,
# "click N" and "close N" send that signal for card N, and "leave 0" gives up the service but stays
# on the bus. It answers "done" once the bus has the message. The end of stdin ends it.
SERVER = '''
import sys, threading
from gi.repository import Gio, GLib
XML = """<node><interface name="org.freedesktop.Notifications">
<method name="Notify"><arg type="s" direction="in"/><arg type="u" direction="in"/><arg type="s" direction="in"/>
<arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="as" direction="in"/><arg type="a{sv}" direction="in"/>
<arg type="i" direction="in"/><arg type="u" direction="out"/></method>
<method name="CloseNotification"><arg type="u" direction="in"/></method></interface></node>"""
bus, last = Gio.bus_get_sync(Gio.BusType.SESSION), [0]
def call(_c, _s, _p, _i, method, args, inv):
    if method == "Notify":
        last[0] += 1
        inv.return_value(GLib.Variant("(u)", (last[0],)))
    else:
        inv.return_value(None)
    pic = args.unpack()[6].get("image-data") if method == "Notify" else None
    print(method, args.unpack()[0] if method != "Notify" else last[0], *(["picture", *pic[:6], len(pic[6])] if pic else []), flush=True)
bus.register_object_with_closures2("/org/freedesktop/Notifications", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0], call, None, None)
def say(line):
    word, n = line.split()
    if word == "leave":
        Gio.bus_unown_name(owned)
        return print("done", flush=True)
    sig, args = ("ActionInvoked", ("(us)", (int(n), "default"))) if word == "click" else ("NotificationClosed", ("(uu)", (int(n), 2)))
    bus.emit_signal(None, "/org/freedesktop/Notifications", "org.freedesktop.Notifications", sig, GLib.Variant(*args))
    # (an answer from the bus: it has passed on what came before. Flushed only, it could come after the next word's)
    bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "GetId", None, None, 0, 1000, None)
    print("done", flush=True)
loop = GLib.MainLoop()
def read():
    for line in sys.stdin:
        GLib.idle_add(say, line)
    GLib.idle_add(loop.quit)
threading.Thread(target=read, daemon=True).start()
owned = Gio.bus_own_name_on_connection(bus, "org.freedesktop.Notifications", 0, lambda *_: print("up", flush=True), None)
loop.run()
'''


class Server:
    def __init__(self, waits: bool = False) -> None:
        self.p = subprocess.Popen([sys.executable, "-c", SERVER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        if not waits:                                # another has the service: this one is only on the bus
            self.hears("up")

    def hears(self, what: str) -> None:
        assert self.p.stdout.readline().strip() == what

    def do(self, what: str) -> None:
        self.p.stdin.write(what + "\n")
        self.p.stdin.flush()
        self.hears("done")

    def end(self) -> None:
        self.p.stdin.close()
        self.p.wait(3)


def asking(**k):
    """ask() on a thread of its own: the thread, and where its answer goes."""
    got: list = []
    t = threading.Thread(target=lambda: got.append(notify.ask("Log out anyway?", **k)), daemon=True)
    t.start()
    return t, got


def test_its_own_answers() -> None:
    s = Server()
    for n, (what, want) in enumerate((("click", "default"), ("close", None)), 1):
        t, got = asking(wait=5)
        s.hears(f"Notify {n}")
        s.do("click 99")                             # someone else's card
        s.do(f"{what} {n}")
        t.join(3)
        assert got == [want], (what, got)
    t, got = asking(wait=0.1)                        # nobody answers: the card is taken down
    s.hears("Notify 3")
    t.join(3)
    s.hears("CloseNotification 3")
    assert got == [None]
    s.end()


def test_a_picture_goes_along_as_its_pixels() -> None:
    from gi.repository import GdkPixbuf
    s = Server()
    t, _got = asking(icon=GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, 64, 40), wait=5)
    s.hears(f"Notify 1 picture 64 40 192 False 8 3 {192 * 40}")
    s.do("close 1")
    t.join(3)
    s.end()


def test_a_new_server_answers_for_nobody() -> None:
    old = Server()
    t, got = asking(wait=5)
    old.hears("Notify 1")
    old.end()
    new = Server()
    t0 = time.monotonic()
    new.do("click 1")                                # another card, with our number
    t.join(3)
    assert got == [None] and time.monotonic() - t0 < 1, got
    new.end()
    assert notify.ask("nobody there", wait=1) is None


def test_only_the_server_that_shows_it() -> None:
    """Another program on the bus answers for this card's number while the card is up.

    Then the server gives up the service, but not its connection.
    """
    s = Server()
    other = Server(waits=True)
    t, got = asking(wait=5)
    s.hears("Notify 1")
    other.do("click 1")                              # on the bus before the next one, so a wrong listener has it
    s.do("leave 0")
    t.join(3)
    assert got == [None], got
    s.end()
    other.end()


if __name__ == "__main__":
    run(globals())
