"""The drag zones' sums, with Hyprland's answers made up: no display, no compositor."""
import sys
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


def mon(name, x, w, h, scale, **k):
    return {"id": x, "name": name, "x": x, "y": 0, "width": w, "height": h, "scale": scale, "transform": 0,
            "reserved": [0, 30, 0, 0], "activeWorkspace": {"id": 1}, **k}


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
            z.apply(SimpleNamespace(addr="0x1"), {"mon": was, "how": "edge", "sub": "FLOAT", "frac": (0, 0, .5, .5),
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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
