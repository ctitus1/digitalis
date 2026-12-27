"""The drag zones' sums, with Hyprland's answers made up: no display, no compositor."""
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets" / "zones"))

try:
    import gi
    gi.require_version("Gtk", "4.0")
except (ImportError, ValueError) as e:
    print(f"skipped: no GTK here ({e})")
    raise SystemExit(0) from None
import zones  # noqa: E402
from gi.repository import GLib  # noqa: E402


def mon(name, x, w, h, scale, **k):
    return {"id": x, "name": name, "x": x, "y": 0, "width": w, "height": h, "scale": scale, "transform": 0,
            "reserved": [0, 30, 0, 0], "activeWorkspace": {"id": 1}, **k}


def test_an_arrow_finds_the_window_on_its_side():
    """Super+arrow leaves a floating window for a tile, and Super+Alt+arrow swaps only with a tile beside it."""
    def win(a, x, y, w, h, floating=False):
        return {"address": a, "at": [x, y], "size": [w, h], "floating": floating}
    left, top, low = win("left", 12, 70, 600, 700), win("top", 630, 70, 600, 340), win("low", 630, 430, 600, 340)
    over = win("over", 420, 260, 420, 300, floating=True)
    tiles = [left, top, low]
    assert zones.place.toward(over, tiles, "l") is left
    assert zones.place.toward(over, [*tiles, over][1:3], "r") in (top, low)
    assert zones.place.toward(low, [left, top], "u") is top
    assert zones.place.toward(low, [left, top], "d") is None
    assert zones.place.toward(top, [left, low], "r") is None


def test_screens_side_by_side() -> None:
    """Hyprland gives a scale of 4/3 as 1.33.

    The screen is 1920 wide, not 1924.8, and the first pixels of the one beside it belong to that
    one.
    """
    z = zones.Zones()
    zones.hj = lambda what: [mon("A", 0, 2560, 1600, 1.33), mon("B", 1920, 1920, 1080, 1.0)] if what == "monitors" else None
    z.read_mons()
    assert [m["lw"] for m in z.mons] == [1920, 1920], z.mons
    assert z.monitor_at((1919, 5))["name"] == "A"
    assert z.monitor_at((1922, 5))["name"] == "B"
    zones.hj = lambda what: [mon("A", 0, 2560, 1600, 1.25, transform=1)]
    z.read_mons()
    assert (z.mons[0]["lw"], z.mons[0]["lh"]) == (1280, 2048), z.mons


def test_a_drop_on_a_screen_unplugged_since() -> None:
    """The button is released over a zone of B.

    B goes or moves before the window is put there.
    """
    z, put = zones.Zones(), []
    z.geo = SimpleNamespace(gaps=(10,) * 4, gi=4, border=2, bar=0, group=0, dwindle=True)
    win = {"address": "0x1", "size": [400, 300], "at": [2000, 50], "floating": True, "class": "a", "title": "a"}
    real, zones.place.put = zones.place.put, lambda _w, _f, m, _g: put.append(m["x"])
    try:
        for screens, want in ((["A", "B"], [1920]), (["B"], [0]), (["A"], [])):
            there = [mon(name, 1920 * i, 1920, 1080, 1.0) for i, name in enumerate(screens)]
            zones.hj = lambda what, there=there: {"monitors": there, "clients": [win]}[what]
            put.clear()
            z.mem.clear()
            was = zones.place.logical(mon("B", 1920, 1920, 1080, 1.0))
            z.apply(SimpleNamespace(addr="0x1", over_with=False), {"mon": was, "how": "edge", "sub": "FLOAT", "frac": (0, 0, .5, .5),
                                                  "rect": z.cell(was, (0, 0, .5, .5))})
            assert put == want, (screens, put)
            assert not want or z.mem["0x1"]["rect"][0] == want[0] + 12, z.mem
    finally:
        zones.place.put = real


def test_evening_out_goes_by_the_layout_there_is_now() -> None:
    """Super+= right after a change of layout uses the new layout.

    The options are otherwise kept for a few seconds, for the edges.
    """
    now = {"dwindle": False}
    tiles = zones.tiles
    tiles.Geo = lambda: SimpleNamespace(border=2, gi=4, **now)
    tiles.option, tiles.ask = lambda _name, default=0: default, lambda *_q: []
    assert not tiles.geo().dwindle
    now["dwindle"] = True
    assert not tiles.geo().dwindle, "(kept)"
    assert "dwindle" not in tiles.equalize(), "evened out by the options from before"


def test_gaps_as_css_writes_them() -> None:
    for o, want in (({"custom": "1"}, (1, 1, 1, 1)), ({"int": 2}, (2, 2, 2, 2)), ({"custom": "1 2"}, (1, 2, 1, 2)), ({}, (7, 7, 7, 7)),
                    ({"custom": "1 2 3"}, (1, 2, 3, 2)), ({"custom": "1 2 3 4"}, (1, 2, 3, 4)), ({"custom": "x"}, (7, 7, 7, 7))):
        assert zones.place.sides(o, 7) == want, o


def test_no_answer_is_no_dwindle_layout() -> None:
    """Hyprland is too busy to give its options.

    What was asked for goes on without them and splits nothing.
    """
    real, zones.place.ipc.options = zones.place.ipc.options, lambda *names, **_k: [{}] * len(names)
    try:
        g = zones.place.Geo()
        assert (g.gi, g.border, g.dwindle) == (4, 2, False)
    finally:
        zones.place.ipc.options = real


def test_a_window_comes_back_inside_but_a_borderless_game_stays() -> None:
    g = SimpleNamespace(gaps=(10,) * 4, go=10, gi=4, border=2, bar=28, group=0, dwindle=True)
    m = zones.place.logical(mon("A", 0, 1920, 1080, 1.0))

    def put(at: tuple, size: tuple) -> tuple | None:
        return zones.place.inside({"at": at, "size": size, "floating": True, "class": "a", "title": "a"}, m, g)
    assert put((0, 0), (1920, 1080)) is None, "it covers the screen on purpose"
    assert put((300, 200), (800, 600)) is None
    x, y, w, h = put((1100, 700), (1000, 600))
    assert (w, h) == (1000, 600) and x == 1920 - 10 - 2 - 1000 and y == 1080 - 10 - 2 - 600, "grown past the lower right"
    assert put((0, 0), (800, 600))[1] == 30 + 10 + 2 + 28, "under the bar"
    assert put((500, 500), (3000, 600))[2] < 1900, "wider than the screen"


def test_slow_looks_leave_time_for_the_rest() -> None:
    """A busy Hyprland answers later than the next look is due. What waits for a quiet moment still gets its turn."""
    z, looks, ran = zones.Zones(), [], []

    def step() -> None:
        looks.append(1)
        time.sleep(zones.DRAG_MS * 1.5 / 1000)
    z.step, z.mode, z.ms = step, "drag", zones.DRAG_MS
    z.timer = GLib.timeout_add(z.ms, z.tick)
    try:
        while not looks:
            GLib.MainContext.default().iteration(True)
        GLib.idle_add(lambda: ran.append(1))
        while not ran and len(looks) < 20:
            GLib.MainContext.default().iteration(True)
        assert ran and len(looks) < 5, (ran, len(looks))
    finally:
        GLib.source_remove(z.timer)


def test_the_tabs_to_drop_on() -> None:
    """A tab with a name has no number to go to. The other tabs still take a window."""
    z, mark = zones.Zones(), zones.BarSpace.TAB
    left = [(10, 20, "01\u200b"), (40, 60, "\u200cMAIL\u200b"), (110, 20, "+2"), (140, 20, "SC")]
    assert mark.match(left[1][2]), "a name isn't written like that any more"
    z.bar_space.bars = lambda: [(1920, 900, left, [])]
    z.read_tabs()
    assert [(x, ws) for x, _w, ws, _said in z.bar_tabs[0][1]] == [(10, "1"), (140, "special:scratch")], z.bar_tabs
    z.bar_space.bars = lambda: None
    z.read_tabs()
    assert z.bar_tabs, "a bar that is busy keeps the tabs it had"


def test_two_drags_ask_the_bar_in_turn() -> None:
    z, inside, most = zones.Zones(), [], []

    def bars() -> list:
        inside.append(1)
        most.append(len(inside))
        time.sleep(0.05)
        inside.pop()
        return []
    z.bar_space.bars = bars
    both = [threading.Thread(target=z.read_tabs) for _ in range(2)]
    for t in both:
        t.start()
    for t in both:
        t.join()
    assert most == [1, 1], most


def test_esc_counts_from_its_own_time() -> None:
    """A key ends a drag at once. On a busy machine the main loop hears of the key only later."""
    z, now = zones.Zones(), time.monotonic()
    for dropped, key, counts in ((now - 1, now - 1.05, True), (now - 1, now - 0.95, True), (now - 1, now - 0.5, False)):
        d = SimpleNamespace(over_with=False)
        z.drag, z.dropped = None, (d, dropped)
        assert (z.held_now(key) is d) is counts, (dropped - now, key - now)


def test_a_tile_floated_in_a_drag_is_made_to_fit() -> None:
    """Super+G in a drag, on a computer so slow that zones took the tile for a floating window from the start."""
    tall = {"address": "0x1", "class": "a", "title": "a", "at": [8, 54], "size": [950, 1030], "floating": True, "monitor": 0, "workspace": {"id": 1}}
    wide = {**tall, "address": "0x2", "size": [3000, 600]}                # it opened floating meanwhile
    z, put, real = zones.Zones(), [], (zones.hj, zones.Geo, zones.place.float_to)
    zones.hj = lambda what: {"clients": [tall, wide], "monitors": [mon("A", 0, 1920, 1080, 1.0)]}[what]
    zones.Geo = lambda: SimpleNamespace(gaps=(10, 10, 10, 10), go=10, gi=4, border=2, bar=28, group=0)
    zones.place.float_to = lambda addr, rect: put.append((addr, rect[3]))
    z.rescue = lambda _addr: None
    try:
        z.mode = "drag"
        z.on_float("0x1")
        z.on_float("0x2", opened=True)
        assert not put, "in mid-drag it is left alone"
        z.mode = "idle"
        z.landed(SimpleNamespace(addr="0x1", tiled=False))
        assert [a for a, _h in put] == ["0x1", "0x2"] and put[0][1] < 1000, put
        z.landed(SimpleNamespace(addr="0x1", tiled=False))
        assert len(put) == 2, "a floating window that is only moved keeps its size"
    finally:
        zones.hj, zones.Geo, zones.place.float_to = real


def test_alt_tab_is_one_threads_work() -> None:
    """A click in the list and a lost release of Alt wait for no answer of Hyprland's on the drawing thread."""
    z, by = zones.Zones(), []
    z.recent.choose = lambda addr: by.append((addr, threading.current_thread().name))
    z.recent.stay = lambda: by.append(("stay", threading.current_thread().name))
    z.switcher.chosen("0x1")
    z.recent.held_at = 5.0
    z.lost_alt()
    z.recent.clicked = lambda addr: by.append((addr, threading.current_thread().name))
    assert not by, by
    follower = threading.Thread(target=z.jobs.run, args=("test",), name="events")
    follower.start()
    follower.join(2)
    assert by == [("0x1", "events"), ("stay", "events")], by
    by.clear()
    z.lost_alt()
    z.recent.held_at = 9.0                      # Alt was let go and pressed again before it was carried out
    z.jobs.run("test")
    assert not by, by


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
