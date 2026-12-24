#!/usr/bin/env python3
"""The bar's title: a track whose name holds a tab or a line break is a track like any other."""
import os
import select
import shutil
import subprocess
import sys
import time

from _rig import REPO, run, world

world(bus=True, display=False)
sys.path.insert(0, str(REPO / "lib"))
from digitalis.bar_text import bar_safe  # noqa: E402
from digitalis.media import player_format, player_records  # noqa: E402

FORMAT = player_format("status", "title", "artist", "album", "playerName")
ODD = ["Playing", "A\tside\nand B", "", "", "odd"]

PLAYER = '''
from gi.repository import Gio, GLib
XML = """<node><interface name="org.mpris.MediaPlayer2.Player"><property name="PlaybackStatus" type="s" access="read"/>
<property name="Metadata" type="a{sv}" access="read"/><property name="CanPlay" type="b" access="read"/></interface></node>"""
SAYS = {"PlaybackStatus": GLib.Variant("s", "Playing"), "CanPlay": GLib.Variant("b", True),
        "Metadata": GLib.Variant("a{sv}", {"xesam:title": GLib.Variant("s", "A\\tside\\nand B")})}
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
bus.register_object_with_closures2("/org/mpris/MediaPlayer2", Gio.DBusNodeInfo.new_for_xml(XML).interfaces[0],
                                   None, lambda _c, _s, _p, _i, name: SAYS[name], None)
Gio.bus_own_name_on_connection(bus, "org.mpris.MediaPlayer2.odd", 0, None, None)
GLib.MainLoop().run()
'''


def test_records() -> None:
    odd = ("\x1f".join(ODD) + "\x1e\n").encode()
    assert player_records(b"") == ([], b"")
    assert player_records(odd + b"\n" + odd[:9]) == ([ODD, [""]], odd[:9])
    assert player_records(odd[:9] + odd[9:]) == ([ODD], b"")
    assert bar_safe(ODD[1]) == "A side and B"            # one line on the bar, whatever the title


def test_what_playerctl_writes() -> None:
    if shutil.which("playerctl") is None:
        return
    p = subprocess.Popen([sys.executable, "-c", PLAYER])
    ctl = subprocess.Popen(["playerctl", "--follow", "metadata", "--format", FORMAT], stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL)
    got, buf, end = [], b"", time.monotonic() + 4
    try:
        while time.monotonic() < end and got[-1:] != [[""]]:
            if select.select([ctl.stdout], [], [], 0.2)[0]:
                records, buf = player_records(buf + os.read(ctl.stdout.fileno(), 8192))
                got += records
                if ODD in records:
                    p.kill()                               # the last player goes
    finally:
        for proc in (p, ctl):
            proc.kill()
            proc.wait()
    assert ODD in got and got[-1] == [""], got


if __name__ == "__main__":
    run(globals())
