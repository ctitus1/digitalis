#!/usr/bin/env python3
"""SYSTEM: closed, it reads only what its graphs draw.

Opened, it reads everything, whatever else is being read at that moment.
"""
import os
import threading
import time
from pathlib import Path

from _rig import App, panels, run, spin, world

world()
q = panels("system")


class Igpu:
    """Like labels.IgpuMeter, whose first read has no figure, nor one right after another.

    `says` has the figures of the next reads.
    """
    found, asked = True, 0

    def __init__(self) -> None:
        self.says: list[int] = []

    def read(self):
        self.asked += 1
        return (self.says.pop(0), 1000, 2000) if self.says else None


def test_closed_open_ahead() -> None:
    q.IGPU, q.drm_busiest = Igpu(), lambda: []
    q.System.SAMPLE_MS = 3_600_000                     # its timer out of the way: ticks by hand
    p = q.System(App())
    p.read_slow = p.slow_reader.read = lambda: {"ip": "10.0.0.2", "ssid": "home"}
    asked, hold = [], threading.Event()
    hold.set()
    real = p.read
    assert spin(lambda: q.IGPU.asked)                  # primed, on its own thread
    q.IGPU.says = [20]                                 # a second later the next read has a figure

    def read(labels_too: bool = True) -> dict:
        asked.append(labels_too)
        assert hold.wait(3)
        return real(labels_too)
    p.read = read
    p.refresh()                                        # closed: the graphs alone
    assert spin(lambda: not p.busy) and asked == [False] and p.mem_v.get_text() == "—"
    assert not p.awaiting and p.sampled
    hold.clear()
    p.refresh()                                        # opened in the middle of a closed read
    p.opened()
    assert not p.fresh
    hold.set()
    assert spin(lambda: p.fresh), p.awaiting
    # the closed read took the Intel GPU's figure just before
    assert p.ig_v.get_text() == "20%", p.ig_v.get_text()
    assert asked == [False, False, True] and "GiB" in p.mem_v.get_text() and p.net_v.get_text() == "home"
    p.closed()
    del asked[:]
    p.mem_v.set_text("old")
    p.read_ahead()                                     # the pointer rests on its module
    assert spin(lambda: not p.busy) and asked == [True] and p.mem_v.get_text() != "old"
    p.opened()
    assert p.fresh                                     # in already: the drop waits for nothing
    assert spin(lambda: not p.busy)
    p.closed()
    p.app.asleep = True                                # a night with the screens off, and opened at once
    p.retime()
    p.app.asleep = False
    p.opened()
    assert spin(lambda: p.fresh and not p.busy)
    assert p.ig_v.get_text() == "—", p.ig_v.get_text()


def test_a_counter_that_cannot_be_read() -> None:
    """The interface goes down between two reads. What it has sent since the start is no rate."""
    q.IGPU, q.drm_busiest, q.default_iface = Igpu(), lambda: [], lambda: "wlan0"
    q.System.SAMPLE_MS = 3_600_000
    p = q.System(App())
    assert spin(lambda: q.IGPU.asked)
    counted, real = [50 << 30], q.read
    q.read = lambda f, default="": (str(counted[0]) if counted[0] else default) if f.name in ("rx_bytes", "tx_bytes") else real(f, default)
    try:
        for counted[0], ok in ((50 << 30, False), (0, False), (50 << 30, True)):
            d = p.read(labels_too=False)
            assert d.get("rx", 0.0) == d.get("tx", 0.0) == 0.0 and ("rx" in d) == ok, d
    finally:
        q.read = real


def test_a_night_is_no_reading() -> None:
    """The screens come back on, and SYSTEM is read before its graphs are primed.

    It must not show the night's average.
    """
    q.drm_busiest, q.DGPU = lambda: [], None
    idle = Path(os.environ["XDG_RUNTIME_DIR"]) / "rc6"
    meter = q.IGPU = q.labels.IgpuMeter()
    meter.idle = meter.freq = meter.top = idle
    idle.write_text("1000")
    p, bg = q.System(App()), q.bg
    assert spin(lambda: meter._last)
    q.bg = lambda *_a: None                            # the priming thread hasn't had its turn
    try:
        p.app.asleep = True
        p.retime()
        meter._last, p.cpu_last = (time.monotonic() - 8 * 3600, 0), p.cpu_last._replace(user=0)
        p.app.asleep = False
        p.retime()
        d = p.read(labels_too=False)
        assert d["igpu"] is None and p.ig is None and d["cpu"] == 0.0, d
        meter._last = (time.monotonic() - 1, 500)      # and a second on, it is one
        assert p.read(labels_too=False)["igpu"][0] == 50
    finally:
        q.bg = bg


if __name__ == "__main__":
    run(globals())
