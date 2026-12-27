"""The idle dim, its restore and the brightness keys, on a made-up backlight."""
from __future__ import annotations

import contextlib
import io
import subprocess
import threading
import time

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
DEV = root / "panel"
refuse: list = []
DEV.mkdir()
(DEV / "max_brightness").write_text("1000")


def sh(*cmd, **_k):
    if refuse:
        return subprocess.CompletedProcess(cmd, 1)
    if "SetBrightness" in cmd:
        new = DEV / f"new.{threading.get_ident()}"      # whole, as sysfs: a reader never finds it empty
        new.write_text(cmd[-1])
        new.replace(DEV / "brightness")
    return subprocess.CompletedProcess(cmd, 0)


dg.backlight = lambda: DEV
dg.sh = sh
dg.osd_say = lambda line: True
dg.BRT_DIM_S = 0.2


def level() -> int:
    return round(int((DEV / "brightness").read_text()) / 10)


def cmd(*a) -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        dg.cmd_brightness(list(a))


def dimmed(at: int, to: int = 15) -> None:
    (DEV / "brightness").write_text(str(at * 10))
    (dg.RUN / "brightness.woke").unlink(missing_ok=True)
    (dg.RUN / "brightness.saved").unlink(missing_ok=True)
    cmd("dim", "15")
    assert level() == to and (dg.RUN / "brightness.saved").read_text() == str(at)


def test_dim_and_restore() -> None:
    dimmed(70)
    cmd("restore")
    assert level() == 70
    dimmed(70)
    cmd("up")
    assert level() == 75
    cmd("restore")
    assert level() == 75
    for at, to in ((12, 4), (2, 1)):                 # in a dark room, still a dim that can be seen
        dimmed(at, to)
        cmd("restore")
        assert level() == at


def test_a_refused_level_is_not_reported_as_set() -> None:
    dimmed(70)
    refuse.append(True)
    try:
        cmd("set", "40")
        raise AssertionError("said it was set")
    except dg.Fail as e:
        assert "The brightness didn't change" in str(e)
    finally:
        refuse.clear()


def test_a_key_against_the_restore() -> None:
    """The first key after the dim steps from the level before it.

    hypridle's restore for the same input is half-way, and either can come first.
    """
    dimmed(70)
    real, held = dg.claim_saved, []

    def slow_claim():
        got = real()
        if not held:                          # the restore stops here a moment, as a busy machine has it
            held.append(threading.Thread(target=cmd, args=("up",)))
            held[0].start()
            time.sleep(0.15)
        return got
    dg.claim_saved = slow_claim
    try:
        cmd("restore")
        held[0].join()
    finally:
        dg.claim_saved = real
    assert level() == 75, level()


def test_a_key_stops_the_dim() -> None:
    dg.BRT_DIM_S, was = 3.0, dg.BRT_DIM_S
    try:
        (DEV / "brightness").write_text("700")
        (dg.RUN / "brightness.woke").unlink(missing_ok=True)
        t = threading.Thread(target=cmd, args=("dim", "15"))
        t.start()
        time.sleep(0.3)
        t0 = time.monotonic()
        cmd("up")
        assert time.monotonic() - t0 < 0.5 and level() == 75, level()
        t.join()
        assert level() == 75, level()
    finally:
        dg.BRT_DIM_S = was


run(dict(globals()))
