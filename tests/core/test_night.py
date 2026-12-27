"""Night light: how warm it is at which time, and what its command saves."""
from __future__ import annotations

import contextlib
import io
import os
import time

from _sandbox import digitalis, run, sandbox

sandbox()
dg = digitalis()
from digitalis import night  # noqa: E402

DAY = time.mktime((2026, 6, 1, 0, 0, 0, 0, 0, -1))


def at(hour: float, **st) -> float:
    return night.level({**dg.DEFAULT_STATE, "night": "auto", **st}, DAY + hour * 3600)[0]


def cmd(*args: str) -> str:
    with contextlib.redirect_stdout(io.StringIO()) as out:
        night.cmd_night(list(args))
    return out.getvalue()


def test_the_hours() -> None:
    for hours, warm, cold in (("20:00-07:00", (20.1, 23.9, 0, 6.9), (7.1, 12, 19.9)), ("01:00-05:30", (1.1, 5.4), (0.9, 5.6, 23)),
                              ("nonsense", (21, 3), (8, 19))):
        assert all(at(h, night_hours=hours) == 1 for h in warm) and all(at(h, night_hours=hours) == 0 for h in cold), hours
    # half way through each fade
    assert abs(at(20 + 30 / 3600) - 0.5) < 0.01 and abs(at(7 + 30 / 3600) - 0.5) < 0.01
    # The watch sleeps just until something changes.
    assert night.level({**dg.DEFAULT_STATE, "night": "auto"}, DAY + 19 * 3600)[1] == 3600


def test_toggle_lasts_until_the_next_hour() -> None:
    real, now = time.time, [DAY + 22 * 3600]
    time.time = lambda: now[0]
    try:
        cmd("auto", "20", "7:00")
        warm = lambda: night.level(dg.load_state(), now[0])[0]
        assert warm() == 1 and cmd("toggle") == "off\n" and warm() == 0
        now[0] = DAY + 30 * 3600                          # 6 in the morning
        assert warm() == 0
        now[0] = DAY + 45 * 3600                          # the next evening, at 21:00
        assert warm() == 1
        cmd("toggle")
        assert warm() == 0 and cmd("toggle") == "on\n" and warm() == 1
        # In the minute of the fade, when somebody notices it, it lasts as long.
        now[0] = DAY + 68 * 3600 + 10
        assert 0 < warm() < 1 and cmd("toggle") == "off\n" and warm() == 0
        now[0] += 3600
        assert warm() == 0
    finally:
        time.time = real


def test_the_watch_follows_a_new_time_zone() -> None:
    """The session's watch is as old as the session. (TZ stands in for /etc/localtime: the C library keeps both.)"""
    class Screens:
        names = {1: "eDP-1"}

        def show(self, share, _kelvin: int) -> None:
            seen.append(share("eDP-1"))
    was, real, colours, seen = os.environ.get("TZ"), time.time, night.Colours, []
    noon = 1780315200                                     # 1 June 2026, 12:00 in Greenwich
    time.time, night.Colours = lambda: noon, Screens
    try:
        cmd("auto", "20", "7:00")
        os.environ["TZ"] = "AAA0"
        time.tzset()
        w = night.NightWatch()
        w.look()
        assert not seen
        os.environ["TZ"] = "BBB-12"                       # midnight there
        w.look()
        assert seen == [1.0]
    finally:
        time.time, night.Colours = real, colours
        os.environ.pop("TZ") if was is None else os.environ.update(TZ=was)
        time.tzset()


def test_white() -> None:
    assert night.white(night.NEUTRAL) == (1, 1, 1)
    whites = [night.white(k) for k in range(2500, 6501, 100)]
    assert all(r == 1 and 1 >= g >= b > 0 for r, g, b in whites) and whites == sorted(whites)


if __name__ == "__main__":
    run(globals())
