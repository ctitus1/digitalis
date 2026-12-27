#!/usr/bin/env python3
"""SYSTEM: closed, it reads only what its graphs draw.

Opened, it reads everything, whatever else is being read at that moment.
"""
import threading
import time

from _rig import App, panels, run, spin, world

world()
q = panels("system")


class Igpu:
    """Like igpu.Meter, whose first read has no figure, nor one right after another.

    `says` has the figures of the next reads.
    """
    found, asked, busiest = True, 0, ()

    def __init__(self) -> None:
        self.says: list[int] = []

    def read(self):
        self.asked += 1
        return (self.says.pop(0), 1000, 2000) if self.says else None


def test_closed_open_ahead() -> None:
    q.IGPU = Igpu()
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
    q.IGPU, q.default_iface = Igpu(), lambda: "wlan0"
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
    q.DGPU = None
    meter = q.IGPU = q.igpu.Meter()
    meter.pci, meter.freq, meter.top = "0000:00:02.0", None, None
    work = [0]
    meter._clients = lambda: {"7": ("1", {"render": (work[0], None)})}
    p, bg = q.System(App()), q.bg
    assert spin(lambda: meter._last)
    q.bg = lambda *_a: None                            # the priming thread hasn't had its turn
    try:
        p.app.asleep = True
        p.retime()
        meter._last, p.cpu_last = (time.monotonic() - 8 * 3600, meter._clients()), p.cpu_last._replace(user=0)
        p.app.asleep = False
        p.retime()
        d = p.read(labels_too=False)
        assert d["igpu"] is None and p.ig is None and d["cpu"] == 0.0, d
        meter._last = (time.monotonic() - 1, meter._clients())      # and a second on, it is one
        work[0] = 500_000_000
        assert p.read(labels_too=False)["igpu"][0] == 50
    finally:
        q.bg = bg


def test_load_is_work_and_not_time_awake() -> None:
    """Each engine adds up over the programs, and the fullest one is the figure."""
    i915 = {"drm-engine-render": "300000000 ns", "drm-engine-video": "900000000 ns", "drm-engine-capacity-video": "2"}
    assert q.igpu.engines(i915) == {"render": (300_000_000, None), "video": (450_000_000, None)}
    xe = {"drm-cycles-rcs": "250", "drm-total-cycles-rcs": "1000", "drm-cycles-ccs": "5"}
    assert q.igpu.engines(xe) == {"rcs": (250, 1000)}
    meter = q.igpu.Meter()
    meter.pci, meter.freq, meter.top = "0000:00:02.0", None, None
    now = {}
    meter._clients = lambda: now
    a_second = 1_000_000_000
    meter._last = (time.monotonic() - 1, {"1": ("1", {"render": (5, None), "video": (0, None)}), "2": ("1", {"render": (0, None)})})
    now = {"1": ("1", {"render": (5 + a_second // 5, None), "video": (a_second // 4, None)}), "2": ("1", {"render": (a_second // 10, None)}),
           "3": ("1", {"render": (90 * a_second, None)})}  # new: its past has no time to it
    assert meter.read()[0] == 30
    assert meter.read() is None                         # at once again: too short to say
    meter._last = (time.monotonic() - 1, {"1": ("1", {"rcs": (0, 0)})})
    now = {"1": ("1", {"rcs": (250, 1000)})}
    assert meter.read()[0] == 25


def test_clients_are_found_and_go() -> None:
    """A look into every process is rare. A new one's clients are found at the next look, and a closed descriptor isn't the end of a client."""
    igpu, meter = q.igpu, q.igpu.Meter()
    meter.pci, asked = "0000:00:02.0", []
    files = {("1", "5"): "7", ("1", "6"): "7"}
    real = igpu.dgpu.open_devices, igpu._read, igpu.os.listdir
    pids = ["1"]
    igpu.dgpu.open_devices = lambda _p, among=None: (asked.append(among), [(p, f, "") for p, f in files if among is None or p in among])[1]
    igpu._read = lambda path: next((f"drm-client-id: {c}\ndrm-pdev: 0000:00:02.0\ndrm-engine-render: 9 ns" for (p, f), c in files.items()
                                    if str(path) == f"/proc/{p}/fdinfo/{f}"), "")
    igpu.os.listdir = lambda _p: pids
    try:
        assert set(meter._clients()) == {"7"} and asked == [None]
        del files["1", "5"]
        assert set(meter._clients()) == {"7"} and asked == [None]      # by its other descriptor
        pids.append("2")
        files["2", "3"] = "8"
        meter._looked -= igpu.LOOK_S
        assert set(meter._clients()) == {"7", "8"} and asked == [None, ["2"]], asked
        files.clear()
        assert meter._clients() == {} == meter._files
        meter._looked = meter._looked_all = -1e9
        meter._clients()
        assert asked[-1] is None
    finally:
        igpu.dgpu.open_devices, igpu._read, igpu.os.listdir = real


if __name__ == "__main__":
    run(globals())
