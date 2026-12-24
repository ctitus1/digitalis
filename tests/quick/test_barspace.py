#!/usr/bin/env python3
"""The room the bar gives its title, asked of a made-up bar over a real bus."""
import subprocess
import sys

from _rig import WIDGETS, run, world

world(bus=True, display=False)
sys.path.insert(0, str(WIDGETS))
from common import tabs  # noqa: E402

# a bar 1000 px wide: left (logo 100, title 300), centre 0, right 400. Stdin: "title X W" moves the
# title, "says TEXT" renames it, "twice PART" names a box once more. Paths are waybar's: a window,
# its one box, the three boxes, the labels
BAR = '''
import sys, threading
from gi.repository import Gio, GLib
R = "/org/a11y/atspi/accessible/"
XML = """<node><interface name="org.a11y.atspi.Accessible"><method name="GetChildren"><arg type="a(so)" direction="out"/></method>
<method name="GetRole"><arg type="u" direction="out"/></method><property name="Name" type="s" access="read"/></interface>
<interface name="org.a11y.atspi.Component"><method name="GetExtents"><arg type="u" direction="in"/><arg type="(iiii)" direction="out"/>
</method></interface></node>"""
kids = {"root": ["win"], "win": ["box"], "box": ["left", "mid", "right"], "left": ["logo", "title"], "mid": [], "right": []}
at = {"win": (0, 0, 1000, 30), "left": (0, 0, 400, 30), "mid": (0, 0, 0, 30), "right": (600, 0, 400, 30),
      "logo": (0, 0, 100, 30), "title": (100, 0, 300, 30)}
name = {"logo": "DIGITALIS", "title": "PLAYING Song"}
bus = Gio.bus_get_sync(Gio.BusType.SESSION)
def call(_c, _s, path, _i, method, _args, inv):
    n = path[len(R):]
    inv.return_value(GLib.Variant("(a(so))", ([(bus.get_unique_name(), R + k) for k in kids[n]],)) if method == "GetChildren"
                     else GLib.Variant("(u)", (29 if n in name else 39,)) if method == "GetRole"
                     else GLib.Variant("((iiii))", (at[n],)))
for n in {*kids, *at}:
    for i in Gio.DBusNodeInfo.new_for_xml(XML).interfaces:
        bus.register_object_with_closures2(R + n, i, call, lambda _c, _s, p, _i, _n: GLib.Variant("s", name.get(p[len(R):], "")), None)
def do(line):
    word, rest = line.rstrip("\\n").split(" ", 1)
    if word == "says":
        name["title"] = rest
    elif word == "twice":
        kids["box"].append(rest)
    else:
        x, w = map(int, rest.split())
        at["title"], at["left"] = (x, 0, w, 30), (0, 0, 100 + (w if x >= 0 else 0), 30)
    print("done", flush=True)
def read():
    for line in sys.stdin:
        GLib.idle_add(do, line)
threading.Thread(target=read, daemon=True).start()
print(bus.get_unique_name(), flush=True)
GLib.MainLoop().run()
'''


class Outstanding:
    """The bus, noting how many answers are still to come as each question goes out."""

    def __init__(self, bus, out: list) -> None:
        self.bus, self.out, self.now = bus, out, 0

    def call(self, *a) -> None:
        self.now += 1
        self.out.append(self.now)

        def done(bus, res) -> None:
            self.now -= 1
            a[-1](bus, res)
        self.bus.call(*a[:-1], done)


def test_room() -> None:
    p = subprocess.Popen([sys.executable, "-c", BAR], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        from gi.repository import Gio
        s = tabs.BarSpace()
        s.bar, s.bus = (p.pid, p.stdout.readline().strip()), Gio.bus_get_sync(Gio.BusType.SESSION)
        s.find = lambda: None                        # there is no waybar to look for

        def do(what: str) -> None:
            p.stdin.write(what + "\n")
            p.stdin.flush()
            assert p.stdout.readline().strip() == "done"
        assert s.title_room() == 500                 # 1000 less the logo and the right side
        fpath, boxes, lab = s.title_at[0]
        out = []
        s.bus = Outstanding(s.bus, out)
        at, names = s.extents_and_names([fpath, *boxes, lab, fpath], [lab, lab])       # one named twice
        s.bus = s.bus.bus
        assert len(at) == 5 and names == {lab: "PLAYING Song"}
        assert out == list(range(1, 9)), out        # all asked before the first answer
        assert s.bars() == [(1000, 400, [(0, 100, "DIGITALIS"), (100, 300, "PLAYING Song")], [])]
        do("twice right")                            # the right box twice in the tree takes its room once
        s.title_at, s.tree = [], []
        assert s.title_room() == 500 and s.bars()[0][1] == 400
        assert s.title_room(1366) == 500             # the bar nearest that width: there is only this one
        do("title 100 200")
        assert s.title_room() == 500 and s.title_room() == 500
        do("says PAUSED Song")
        assert s.title_room() == 500
        do("title -1 0")                             # hidden: what it could have
        assert s.title_room() == 500
        do("title 100 450")                          # back, and too wide: the room it has now
        assert s.title_room() == 500
        do("says CLAUDE 5%")                         # not the title any more: its room isn't the title's
        assert s.title_room() == 50
        p.kill()
        p.wait()
        assert s.title_room() is None                # gone: no answer, and asked afresh next time
        assert s.bar is None and s.title_at == [] and s.bars() is None
    finally:
        p.kill()
        p.wait()


if __name__ == "__main__":
    run(globals())
