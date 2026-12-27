"""Whether a program that was sent a word hangs or is only busy: heard() in lib/digitalis/residents.py."""
from __future__ import annotations

import contextlib
import socket
import subprocess
import sys
import threading
import time

from _sandbox import digitalis, run, sandbox

sandbox()
dg = digitalis()
residents = sys.modules["digitalis.residents"]
dg.RUN.mkdir(parents=True, exist_ok=True)
SOCK = dg.RUN / "overview.sock"


def looked(code: str = "import time; time.sleep(60)", answer_s: float | None = None, still_s: float = 0.0, full: bool = False) -> tuple[bool, bool, float]:
    """Ask after a program whose main thread runs `code`. Return what heard() says, whether it ended the program, and the seconds it took.

    answer_s: When it answers. still_s: How long Hyprland stands still. full: Its queue of clients is full.
    """
    ended: list[str] = []
    program = subprocess.Popen([sys.executable, "-c", code])
    since = time.monotonic()

    def hyprland(_what: str) -> None:
        if time.monotonic() - since < still_s:
            time.sleep(0.1)
            raise TimeoutError
    patch = {"running_pid": lambda _name: program.pid, "stop_all": lambda name, _s: ended.append(name), "hypr_ipc": hyprland,
             "hypr_alive": lambda: True, "FROZEN_S": 0.6, "FROZEN_MOST": 1.8}
    real = {k: getattr(residents, k) for k in patch}
    vars(residents).update(patch)
    with socket.socket(socket.AF_UNIX) as srv, socket.socket(socket.AF_UNIX) as first:
        srv.bind(str(SOCK))
        srv.listen(0 if full else 8)
        if full:
            first.connect(str(SOCK))

        def answer() -> None:
            time.sleep(answer_s)
            with contextlib.suppress(OSError):
                srv.accept()[0].sendall(b'{"ok": true}\n')
        if answer_s is not None:
            threading.Thread(target=answer, daemon=True).start()
        try:
            got = residents.heard("overview")
            return got, bool(ended), time.monotonic() - since
        finally:
            vars(residents).update(real)
            program.kill()
            program.wait()
            SOCK.unlink()


def test_one_that_answers_late_stays() -> None:
    assert looked(answer_s=0.4)[:2] == (True, False)


def test_one_that_hangs_is_ended() -> None:
    got, ended, took = looked()
    assert (got, ended) == (False, True) and took < 1.6, took
    assert looked(full=True)[:2] == (False, True), "with as many words waiting as fit"


def test_one_that_works_gets_longer() -> None:
    got, ended, took = looked("while True: pass")
    assert (got, ended) == (False, True) and took > 1.7, took


def test_hyprland_standing_still_does_not_count() -> None:
    assert looked(answer_s=1.5, still_s=1.4)[:2] == (True, False)


def test_one_that_is_gone() -> None:
    assert residents.heard("overview") is False


run(dict(globals()))
