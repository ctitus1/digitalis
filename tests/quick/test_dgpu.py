#!/usr/bin/env python3
"""The discrete GPU's readouts (widgets/common/dgpu.py).

While it works, one of them asks for all.
"""
import os
import tempfile
from pathlib import Path

from _rig import REPO, run, world

world(display=False)
import sys  # noqa: E402

sys.path.insert(0, str(REPO / "widgets"))
from common import dgpu  # noqa: E402

TMP = Path(tempfile.mkdtemp())
(TMP / "node/power").mkdir(parents=True)
(TMP / "node/power/runtime_status").write_text("active\n")
dgpu.SHARED = TMP / "dgpu.json"
clock, asked, scans = [1000.0], [], []
card = {"holders": {41: "game"}, "util": 60.0}
dgpu.time = type("Clock", (), {"monotonic": staticmethod(lambda: clock[0])})


def ask(timeout: float = 3.0) -> dict:
    asked.append(clock[0])
    clock[0] += 0.1                                  # nvidia-smi takes a moment
    return {"temp": 60.0, "power": 80.0, "util": card["util"], "mem": 900.0}


def holders() -> dict[int, str]:
    scans.append(clock[0])
    return dict(card["holders"])


def readers(n: int) -> list:
    dgpu.SHARED.unlink(missing_ok=True)
    asked.clear(), scans.clear()
    card.update(holders={41: "game"}, util=60.0)
    return [dgpu.Reader(TMP / "node") for _ in range(n)]


def test_open_devices() -> None:
    f = TMP / "nvidia-like"
    with open(f, "w") as a, open(f, "a") as b:
        got = [(pid, fd) for pid, fd, path in dgpu.open_devices(str(f)) if path == str(f)]
        assert sorted(got) == sorted((str(os.getpid()), str(x.fileno())) for x in (a, b)), got
    assert not [x for x in dgpu.open_devices(str(f))]


dgpu.ask, dgpu.holders = ask, holders


def test_one_asks_while_it_works() -> None:
    panel, bar = readers(2)
    start = clock[0]
    for s in range(60):
        clock[0] = start + s
        if s % 3 == 0:
            assert panel() == ("active", ["game"], {"temp": 60.0, "power": 80.0, "util": 60.0, "mem": 900.0})
        if s % 6 == 5:
            assert bar()[1:] == panel_said(panel), "the bar has the panel's answer"
    assert len(asked) == len(scans) == 20, (len(asked), len(scans))      # the panel's own, every 3 s


def panel_said(r) -> tuple:
    return sorted(set(card["holders"].values())), r.reading


def test_alone_it_asks_each_time() -> None:
    (bar,) = readers(1)
    for _ in range(5):
        bar()
        clock[0] += 3
    assert len(asked) == 5, "its own answer is not a newer one"


def test_an_idle_answer_stands_for_its_holders() -> None:
    panel, bar = readers(2)
    card["util"] = 0.0
    for _ in range(9):
        panel(), bar()
        clock[0] += 3
    assert len(asked) == 1, asked
    card["holders"] = {41: "game", 42: "model"}
    assert bar()[1] == ["game", "model"] and len(asked) == 2
    assert panel()[1] == ["game", "model"] and len(asked) == 2


def test_a_file_of_before() -> None:
    (bar,) = readers(1)
    dgpu.SHARED.write_text('{"at": 1.0, "pids": [41], "reading": {"util": 5.0}}')
    assert bar()[2]["util"] == 60.0


run(globals())
