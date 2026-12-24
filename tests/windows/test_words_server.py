"""The server for words (widgets/common/words.py) when things go wrong.

That is no free descriptor, a word that raises, or a busy worker.
"""
import contextlib
import io
import json
import os
import resource
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "widgets"))
_run = tempfile.TemporaryDirectory()
os.environ["XDG_RUNTIME_DIR"] = _run.name                 # before common looks: never the session's
RUN = Path(_run.name) / "digitalis"
RUN.mkdir()
try:
    from common import words
except (ImportError, ValueError) as e:
    print(f"skipped: no GTK here ({e})")
    raise SystemExit(0) from None
main_loop = words.GLib.MainContext.default()
main_loop.iteration(False)                                # PyGObject opens a file the first time


def spin(until, seconds: float = 5) -> bool:
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:
        main_loop.iteration(False)
        time.sleep(0.001)
    return bool(until())


def say(name: str, what: str) -> socket.socket:
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(3)
    s.connect(str(RUN / f"{name}.sock"))
    s.sendall(what.encode())
    return s


def test_no_descriptor_left() -> None:
    """The word waits until there is one again.

    Meanwhile the loop rests: the socket stays readable.
    """
    heard: list = []
    server = words.serve(RUN / "overview.sock", heard.append)
    client = say("overview", "open")
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (3, hard))
    try:
        with contextlib.redirect_stderr(io.StringIO()) as said:
            assert spin(lambda: said.getvalue().count("could not accept") == 2) and not heard
            tries = said.getvalue().count("\n")
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, (soft, hard))
    assert tries == 2 and spin(lambda: heard == [["open"]])
    client.close()
    assert spin(lambda: not server.timer) and not server.clients, "idle, and still waking up"


def test_a_word_that_raises() -> None:
    heard: list = []

    def handler(said: list) -> None:
        heard.append(said)
        if said == ["screen"]:
            raise ValueError("test")
    words.serve(RUN / "snap.sock", handler)
    with contextlib.redirect_stderr(io.StringIO()) as log:
        for what in ("screen", "window"):
            say("snap", what).close()
        assert spin(lambda: heard == [["screen"], ["window"]]), heard
    assert "ValueError: test" in log.getvalue()


def test_a_busy_worker() -> None:
    """A key pressed while the last one is at work is handled after it.

    This holds even if that took longer than a silent client gets.
    """
    heard, go, at_work = [], threading.Event(), threading.Event()

    def handler(said: list) -> None:
        at_work.set()
        go.wait(10)
        heard.append(said)
    server = words.serve(RUN / "zones.sock", handler, worker=True)
    early = say("zones", "")                         # connected, and hasn't said it yet
    assert spin(lambda: server.clients)
    first = say("zones", "snap l")
    assert at_work.wait(5)
    early.sendall(b"equalize")
    server.clients = dict.fromkeys(server.clients, 0.0)     # its second is over
    go.set()
    assert spin(lambda: heard == [["snap", "l"], ["equalize"]]), heard
    for s in (first, early):
        s.close()


def test_ping_asks_the_main_loop() -> None:
    """The worker's thread runs, the main loop doesn't: no answer until it does."""
    asked = say("zones", "ping")
    asked.settimeout(0.2)
    try:
        raise AssertionError(f"answered without the main loop: {asked.recv(64)}")
    except TimeoutError:
        pass
    got: list = []

    def answer() -> bool:
        with contextlib.suppress(TimeoutError):
            got.append(asked.recv(64))
        return bool(got)
    assert spin(answer) and json.loads(got[0]) == {"ok": True}


for name, test in list(globals().items()):
    if name.startswith("test_"):
        test()
