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
card = {"holders": {41: "game"}, "util": 60.0, "cuda": {}}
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
    card.update(holders={41: "game"}, util=60.0, cuda={})
    return [dgpu.Reader(TMP / "node") for _ in range(n)]


def test_open_devices() -> None:
    f = TMP / "nvidia-like"
    with open(f, "w") as a, open(f, "a") as b:
        got = [(pid, fd) for pid, fd, path in dgpu.open_devices(str(f)) if path == str(f)]
        assert sorted(got) == sorted((str(os.getpid()), str(x.fileno())) for x in (a, b)), got
    assert not [x for x in dgpu.open_devices(str(f))]


cuda_uses, cuda_programs = dgpu.cuda_uses, dgpu.cuda_programs      # the real ones


def test_cuda_uses() -> None:
    real, dgpu.CUDA_USES = dgpu.CUDA_USES, TMP / "refcnt"
    assert cuda_uses() == 0, "the module isn't loaded"
    dgpu.CUDA_USES.write_text("4\n")
    assert cuda_uses() == 4
    dgpu.CUDA_USES = real


def test_cuda_programs_are_named() -> None:
    real, dgpu._smi = dgpu._smi, lambda *_: [str(os.getpid()), "999999999", "[N/A]"]
    assert cuda_programs() == {os.getpid(): Path("/proc/self/comm").read_text().strip()}
    dgpu._smi = real


dgpu.ask, dgpu.holders = ask, holders
dgpu.cuda_uses, dgpu.cuda_programs = lambda: 4 * len(card["cuda"]), lambda: dict(card["cuda"])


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


def test_another_users_model() -> None:
    panel, bar = readers(2)
    card.update(holders={}, cuda={77: "llama-server"})     # its open files can't be read
    for r in (bar, panel):
        st, names, reading = r()
        assert (st, names, reading["util"]) == ("active", ["llama-server"], 60.0), (st, names, reading)
    assert len(asked) == 1, "the panel has the bar's answer"
    card["holders"] = {41: "game"}
    clock[0] += 5
    assert bar()[1] == ["game", "llama-server"]
    card["cuda"] = {}
    assert bar()[1] == ["game"], "it has ended"
    card["holders"] = {}
    assert bar() == ("active", [], None)


def test_a_loaded_model_that_waits() -> None:
    (bar,) = readers(1)
    card.update(holders={}, cuda={77: "llama-server"}, util=0.0)
    start = clock[0]
    for s in range(0, 60, 5):                               # the bar's pace
        clock[0] = start + s
        assert bar()[2]["util"] == 0.0
    gaps = [b - a for a, b in zip(asked, asked[1:], strict=False)]
    assert gaps and min(gaps) > 5, f"the card sleeps after 5 s without a question: {gaps}"
    card["util"] = 70.0
    clock[0] = start + 70
    assert bar()[2]["util"] == 70.0, "a burst shows within CUDA_RECHECK"


def test_a_file_of_before() -> None:
    (bar,) = readers(1)
    dgpu.SHARED.write_text('{"at": 1.0, "pids": [41], "reading": {"util": 5.0}}')
    assert bar()[2]["util"] == 60.0
    dgpu.SHARED.write_text('{"at": %f, "holders": {"41": "old"}, "reading": {"util": 5.0}}' % (clock[0] + 1))
    clock[0] += 2
    assert bar()[1:] == (["game"], {"temp": 60.0, "power": 80.0, "util": 60.0, "mem": 900.0})


run(globals())
