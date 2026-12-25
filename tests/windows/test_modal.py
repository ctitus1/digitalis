"""The keyboard watcher (widgets/common/modal.py) when Hyprland drops a connection or is silent.

It runs against the stand-in of test_hypr.py: no display, no compositor.
"""
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

from test_hypr import Fake


def until(cond, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while not cond() and time.monotonic() < end:
        time.sleep(0.01)
    return bool(cond())


def screens(ws: int) -> list:
    return [{"id": 0, "name": "A", "focused": True, "activeWorkspace": {"id": ws, "name": str(ws)}, "specialWorkspace": {"id": 0, "name": ""}}]


def test_a_holder_hears_after_a_drop(modal, f: Fake) -> None:
    """A menu that loses its event connection still hears of a workspace switch, and so gives way.

    The menu holds the keyboard. The switch comes while the connection is down or once it listens
    again.
    """
    for meanwhile in (True, False):
        f.said["monitors"] = screens(1)
        front = modal._Front(None)
        c = f.ev.accept()[0]
        assert until(lambda front=front: front.mon == "A")
        time.sleep(0.05)
        if meanwhile:
            f.said["monitors"] = screens(2)
        c.close()
        c = f.ev.accept()[0]
        if not meanwhile:
            time.sleep(0.05)
            assert not front.moved
            f.said["monitors"] = screens(2)
            c.sendall(b"workspacev2>>2,2\n")
        assert until(lambda front=front: front.moved), f"not heard (while nobody listened: {meanwhile})"
        c.close()
    # an Escape right after the submap is on must find it listening: it connects before its thread runs
    class Slow(modal._Front):
        start = lambda self: None
    slow = Slow(None)
    f.ev.settimeout(1)
    c = f.ev.accept()[0]
    f.ev.settimeout(None)
    slow.ev.close()
    c.close()
    # a hold that ends takes its connection along, and makes no other
    front = modal._Front(None)
    c = f.ev.accept()[0]
    assert until(lambda: front.mon == "A")
    front.stop()
    c.settimeout(2)
    assert c.recv(1) == b"", "still connected after the hold"


def test_a_hold_that_ends_late_says_nothing_about_the_next(modal, f: Fake) -> None:
    """A hold that ends late mustn't change the next one.

    It still waits for what the screens show, and by then the next hold is on another screen.
    """
    real, asked, go = modal._fronts, threading.Event(), (threading.Event(), threading.Event())

    def says(focused: str, when: threading.Event):
        def fronts() -> tuple:
            asked.set()
            when.wait(3)
            return {"A": (0, 1), "B": (0, 2)}, focused
        return fronts
    modal._fronts = says("A", go[0])
    old = modal._Front(None)
    c = f.ev.accept()[0]
    assert asked.wait(3)
    old.stop()
    modal._fronts = says("B", go[1])
    new = modal._Front(None)
    d = f.ev.accept()[0]
    try:
        go[0].set()                              # the old one's answer first
        time.sleep(0.05)
        go[1].set()
        assert until(lambda: new.mon) and new.mon == "B", f"follows screen {new.mon}, not B"
        time.sleep(0.05)
        assert not new.moved and not old.moved
    finally:
        modal._fronts = real
        new.stop()
        c.close()
        d.close()


def test_a_repair_hyprland_did_not_answer(modal, f: Fake) -> None:
    """The focused screen is unplugged while Hyprland is too busy to answer.

    The keyboard is still brought back, with no other event as a reminder, also after a dropped
    connection.
    """
    f.said["monitors"] = screens(1)
    did, answers = [], ["default", "?", "?", "default"]

    def sync(refocus: bool = False) -> str:
        did.append(refocus)
        return answers.pop(0) if answers else "default"
    modal.sync = sync
    threading.Thread(target=modal.watch, daemon=True).start()
    c = f.ev.accept()[0]
    assert until(lambda: len(did) == 1)
    c.sendall(b"monitorremovedv2>>1,B,b\n")
    assert until(lambda: len(did) == 4), f"the repair was forgotten: {did}"
    time.sleep(0.5)
    assert did == [False, True, True, True], did
    answers[:] = ["?", "default"]
    c.close()
    c = f.ev.accept()[0]
    assert until(lambda: len(did) == 6), did
    assert did[4:] == [True, True], did
    # nor do other events put it off: a title changing all the time (a progress figure), ten times
    # as often; or another process that has the holders' lock (busy)
    for word in ("?", modal.BUSY):
        did.clear()
        answers[:] = [word, word, "default"]
        c.sendall(b"monitorremovedv2>>1,B,b\n")
        for _ in range(60):
            c.sendall(b"windowtitlev2>>1,x\n")
            time.sleep(0.01)
        assert did == [True, True, True], f"{word}: {did}"


def test_a_holder_that_dies_before_its_layer_is_up(modal, f: Fake) -> None:
    """Killed as it opened: no layer of its closed, no event came, and the keys stayed put aside."""
    did: list[str] = []
    modal.HOLDERS.mkdir(parents=True, exist_ok=True)

    def sync(refocus: bool = False) -> str:
        for h in modal.HOLDERS.glob("[0-9]*"):
            if not modal._alive(h.name):
                h.unlink()
        did.append("modal" if any(modal.HOLDERS.glob("[0-9]*")) else "default")
        return did[-1]
    real, modal.sync = modal.sync, sync
    threading.Thread(target=modal._follow, daemon=True).start()
    try:
        c = f.ev.accept()[0]
        assert until(lambda: did == ["default"]), did
        p = subprocess.Popen(["sleep", "30"])
        (modal.HOLDERS / f"{p.pid}.{modal._proc(p.pid)[1]}").write_text("hud\n1 modal\n")
        c.sendall(b"submap>>modal\n")
        time.sleep(0.2)
        assert did == ["default"], did                      # it lives: nothing to look at
        p.kill()                                             # not waited for: a zombie, as under Hyprland
        assert until(lambda: len(did) == 2), "its death was not noticed"
        time.sleep(0.2)
        assert did == ["default", "default"], did            # once
        p.wait()
        # dead before the watcher hears of it
        (modal.HOLDERS / f"{p.pid}.1").write_text("hud\n1 modal\n")
        c.sendall(b"submap>>modal\n")
        assert until(lambda: len(did) == 3), did
        c.close()
    finally:
        modal.sync = real


def test_a_hand_back_changes_nothing_that_is_shown(modal, f: Fake) -> None:
    """The window was chosen for one workspace, but another is visible when Hyprland focuses it.

    That focus brings the first workspace back, and the watcher corrects it at once.
    """
    front = {"ws": (1, "1"), "sp": (0, "")}
    home = {"0x1": ("ws", (1, "1")), "0x2": ("sp", (-98, "special:scratch")), "0x3": ("ws", (-1337, "mail"))}
    real, on = f.answer, ["A"]                       # a second screen, B, always shows its workspace 7

    def answer(q: str) -> str:
        if q == "j/monitors":
            return json.dumps([{"name": n, "focused": on == [n], **{k: dict(zip(("id", "name"), w, strict=True)) for k, w in shows}}
                               for n, shows in (("A", (("activeWorkspace", front["ws"]), ("specialWorkspace", front["sp"]))),
                                                ("B", (("activeWorkspace", (7, "7")), ("specialWorkspace", (0, "")))))])
        word, _, arg = q.removeprefix("dispatch ").partition(" ")
        on[0] = arg if word == "focusmonitor" else "A"
        if word == "focuswindow":
            if arg != "address:0x1" or front["ws"] != (1, "1"):
                front["sp"] = (0, "")                # one on a plain workspace puts the special one away
            which, place = home[arg.removeprefix("address:")]
            front[which] = place
        elif word == "workspace":
            front["ws"] = (-1337, "mail") if arg == "name:mail" else (int(arg), arg)
        elif word == "togglespecialworkspace":
            front["sp"] = (0, "") if front["sp"][0] else (-98, f"special:{arg}")
        return "ok"
    f.answer = answer
    try:
        for addr, ws, sp in (("0x1", (1, "1"), (0, "")), ("0x1", (2, "2"), (0, "")), ("0x1", (-1337, "mail"), (0, "")),
                             ("0x1", (2, "2"), (-98, "special:scratch")), ("0x2", (2, "2"), (0, "")), ("0x3", (2, "2"), (0, ""))):
            for screen in "AB":                      # B: you have gone to the other screen meanwhile
                front.update(ws=ws, sp=sp)
                on[0] = screen
                f.asked.clear()
                modal.focus_in_front(addr)
                assert (front, on) == ({"ws": ws, "sp": sp}, [screen]), (addr, ws, sp, screen, front, on, f.asked)
                assert len(f.asked) == (1 if addr == "0x1" and ws == (1, "1") and screen == "A" else 2), f.asked
    finally:
        f.answer = real


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "hypr" / "sig"
        d.mkdir(parents=True)
        os.environ.update(XDG_RUNTIME_DIR=t, HYPRLAND_INSTANCE_SIGNATURE="sig")
        # First here, as in every widget. Two threads that import it at once can get half of it, and a
        # hold then connects once more, in the place of the next test's.
        from gi.repository import GLib  # noqa: F401
        from common import modal
        f = Fake(d)
        f.ev.settimeout(3)
        test_a_hand_back_changes_nothing_that_is_shown(modal, f)
        test_a_holder_hears_after_a_drop(modal, f)
        test_a_hold_that_ends_late_says_nothing_about_the_next(modal, f)
        test_a_holder_that_dies_before_its_layer_is_up(modal, f)
        test_a_repair_hyprland_did_not_answer(modal, f)


if __name__ == "__main__":
    main()
