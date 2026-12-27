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


def test_a_hold_hyprland_did_not_answer(modal, f: Fake) -> None:
    """A layer opens while Hyprland stands still: the submap is set once it answers, with no other event."""
    did, words = [], ["?", "?", "modal"]
    real = modal.sync

    def sync(wait: float = 0, **_) -> str:
        if not wait:                                # the watch of another test
            return "default"
        did.append(words.pop(0) if words else "too many")
        return did[-1]
    modal.sync = sync
    try:
        modal._Syncer().request()
        assert until(lambda: len(did) == 3), f"the submap was forgotten: {did}"
        time.sleep(0.3)
        assert did == ["?", "?", "modal"], did
    finally:
        modal.sync = real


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
        (modal.HOLDERS / f"{p.pid}.{modal.procs.born(p.pid)}").write_text("hud\n1 modal\n")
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


def test_a_repair_undoes_no_switch(modal, f: Fake) -> None:
    """A hidden window has the focus, so the one in front is to get it. The user switches workspaces meanwhile."""
    at = [1]
    wins = [{"address": a, "workspace": {"id": ws}, "monitor": 0, "mapped": True, "class": "x", "at": [0, 0], "size": [9, 9], "tags": []}
            for a, ws in (("0x1", 1), ("0x2", 2))]
    real = modal._batch, modal._hypr.ask, modal.hypr

    def batch(*asked: str) -> list:
        said = {"monitors": screens(at[0]), "clients": wins, "activewindow": wins[1], "workspaces": [{"id": 1, "lastwindow": "0x1"}], "cursorpos": {}}
        got = [said.get(a, {}) for a in asked]
        if "workspaces" in asked:                            # its last look
            at[0] = 2
        return got

    def run(cmds: str) -> str:
        for c in cmds.removeprefix("[[BATCH]]").split(";"):
            if c.startswith("dispatch focuswindow"):
                at[0] = next(w["workspace"]["id"] for w in wins if c.endswith(w["address"]))
            elif c.startswith("dispatch workspace"):
                at[0] = int(c.split()[-1])
        return "default"

    def ask(*cmds: str, **_k) -> list:
        return [screens(at[0]) if c == "j/monitors" else run(c) for c in cmds if c == "j/monitors" or run(c) is None]
    modal._batch, modal._hypr.ask, modal.hypr = batch, ask, run
    try:
        assert modal.sync(refocus=True) == "default"
        assert at == [2], "the switch was undone"
    finally:
        modal._batch, modal._hypr.ask, modal.hypr = real


def test_a_hand_back_waits_for_an_answer(modal, f: Fake) -> None:
    """Hyprland stands still for longer than SEEN_S as a layer lets go. The window in front gets the focus all the same."""
    looks, focused = [TimeoutError("timed out")] * 2 + ["0x2", None], []

    def target() -> str | None:
        got = looks.pop(0)
        if isinstance(got, OSError):
            time.sleep(0.1)
            raise got
        return got
    real, modal.focus_in_front, modal.SEEN_S = (modal.focus_in_front, modal.SEEN_S), focused.append, 0.08
    try:
        modal.focus_until(target)
        assert (focused, looks) == (["0x2"], []), (focused, looks)
    finally:
        modal.focus_in_front, modal.SEEN_S = real


def test_a_window_that_opens_under_a_layer(modal, f: Fake) -> None:
    """It gets focus once the layer has closed, unless something else was picked, or the overview chooses itself."""
    opens, menu, closes = [b"openwindow>>b,1,app,App"], [b"openlayer>>digitalis-menu"], [b"closelayer>>digitalis-menu"]
    old, new, other = ([b"activewindowv2>>" + a] for a in (b"a", b"b", b"c"))
    said = f.answer
    for lines, extra, want in (
            (menu + opens + [b"activewindowv2>>"] + old + closes, {}, True), (menu + opens + closes + old, {}, True),
            (opens + new + menu + closes, {}, False), (menu + opens + closes + other, {}, False), (menu + closes + opens, {}, False),
            (menu + opens + [b"closewindow>>b"] + closes, {}, False), ([b"openlayer>>digitalis-hud"] + menu + opens + closes, {}, False),
            ([b"openlayer>>digitalis-overview"] + opens + [b"closelayer>>digitalis-overview"], {}, False),
            (menu + opens + closes, {"xwayland": True, "floating": True}, False), (menu + opens + closes, {"fullscreen": 1}, False),
            (menu + opens + closes, {"workspace": {"id": 2}}, False)):
        answers = {"monitors": screens(1), "clients": [{"address": "0xb", "workspace": {"id": 1}} | extra], "getoption cursor:no_warps": {"int": 0}}
        did = []
        f.answer = lambda q, answers=answers, did=did: json.dumps(answers[q[2:]]) if q.startswith("j/") else did.append(q) or "ok"
        under = modal._Under("0xa")
        for ln in lines:
            under.line(ln)
        under.act()
        assert ("dispatch focuswindow address:0xb" in did) == want, (lines, extra, did)
    f.answer = said


def test_a_layer_that_closes_moves_no_focus(modal, _f: Fake) -> None:
    """Hyprland then focuses the pointer's screen, A. The window with the keys is on B. A move of one's own stays."""
    work, there, hidden = ({"address": "0x1", "monitor": m, "workspace": {"id": ws}} for m, ws in ((1, 2), (0, 1), (1, 3)))
    real, sent, now = (modal._batch, modal.hypr), [], {}
    here, moved, shut, up, down = {"x": 600, "y": 500}, {"x": 601, "y": 500}, b"closelayer>>x", b"submap>>modal", b"submap>>"
    goes = b"custom>>digitalis:goes"

    def look(focused: str, act: dict, at: dict, locked: bool = False, when: float = 5.0) -> None:
        mons = [{"name": n, "id": i, "focused": n == focused, "activeWorkspace": {"id": i + 1}, "specialWorkspace": {"id": 0}} for i, n in enumerate("AB")]
        now["is"] = [mons, act, at, {"locked": locked}, {"int": 0}]
        stays.line(b"focusedmonv2>>x,1", when)
        stays.act()
    modal._batch, modal.hypr = lambda *_a: now["is"], lambda command, *_a: sent.append(command) or ""
    try:
        for before, after, back in (([("B", work, here)], ("A", work, here), 1), ([("B", work, here), ("A", work, here)], ("A", work, here), 2),
                                    ([("B", {}, here)], ("A", work, here), 1), ([], ("A", work, here), 0), ([("B", work, here)], ("A", work, moved), 0),
                                    # The mouse moves there, and the first look comes before Hyprland's word of it.
                                    ([("B", work, here), ("A", work, moved)], ("A", work, moved), 0),
                                    ([("B", work, here)], ("A", there, here), 0), ([("B", work, here)], ("A", {}, here), 0), ([("B", work, here)], ("A", hidden, here), 0),
                                    ([("B", work, here)], ("A", work, here, True), 0), ([("B", work, here), ("A", work, here, True)], ("A", work, here), 1)):
            stays = modal._Stays()
            stays.line(shut, 5.0)
            sent.clear()
            for step in (*before, after):
                look(*step)
            assert sent == ["[[BATCH]]keyword cursor:no_warps 1;dispatch focusmonitor B;keyword cursor:no_warps 0"] * back, (before, after, sent)
        sent.clear()
        stays.line(shut, 5.0)
        stays.act()
        assert not sent and not stays.due
        # A shortcut to an empty screen can leave the pointer where it is, too. So only a move close to a layer's end is undone.
        for lines, when, back in (([], 5.0, False), ([(5.0, shut)], 5.6, True), ([(5.0, shut)], 65.0, False), ([(5.0, up)], 6.0, True),
                                  ([(5.0, up), (6.0, down)], 6.1, True), ([(5.0, up), (6.0, down), (9.5, shut)], 10.0, True), ([(5.0, up), (6.0, down)], 9.0, False),
                                  ([(5.0, shut), (5.2, b"workspacev2>>1,1")], 5.2, False),
                                  ([(5.0, shut), (5.1, goes), (5.3, shut)], 5.4, False),
                                  ([(5.0, goes), (5.2, b"workspacev2>>1,1"), (5.3, shut)], 5.4, True), ([(5.0, goes), (9.0, shut)], 9.1, True), ([(5.0, b"submap>>own"), (5.1, down)], 5.2, False)):
            stays = modal._Stays()
            sent.clear()
            look("B", work, here, when=1.0)
            for heard, ln in lines:
                stays.line(ln, heard)
            look("A", work, here, when=when)
            assert bool(sent) == back, (lines, when, sent)
    finally:
        modal._batch, modal.hypr = real


def test_a_window_that_opens_late(modal, f: Fake) -> None:
    """It comes in front if its special workspace was put away. It stays if a rule of the user's own puts windows there."""
    own = Path(os.environ["XDG_CONFIG_HOME"]) / "hypr/local.conf"
    own.parent.mkdir(parents=True)
    answers = {"monitors": screens(1), "clients": [{"address": "0xb", "monitor": 0, "workspace": {"id": -98, "name": "special:music"}}], "getoption cursor:no_warps": {"int": 0}}
    said, did = f.answer, []
    f.answer = lambda q: json.dumps(answers[q[2:]]) if q.startswith("j/") else did.append(q) or "ok"
    for text, moves in (("", True), ("bind = SUPER, Y, togglespecialworkspace, music", True), ("windowrule = workspace special:musical silent, match:class x", True),
                        ("# workspace = special:music", True), ("windowrule {\n  match:class = x\n  workspace = special:music silent\n}", False),
                        ("source = ./more.conf", False)):
        own.write_text(text + "\n")
        own.with_name("more.conf").write_text("exec-once = [workspace special:music silent] x\n")
        late, now = modal._Late(screens(1)), time.monotonic()
        for ln in (b"activespecialv2>>-98,special:music,A", b"openwindow>>b,special:music,app,App", b"activespecialv2>>,,A"):
            late.line(ln, now)
        did.clear()
        late.act()
        assert any("movetoworkspacesilent 1,address:0xb" in q for q in did) == moves, (text, did)
    f.answer = said


def test_a_lock_key_of_ones_own(modal, _f: Fake) -> None:
    """It gets what Super+L has: the guard, with the same flags. A key that has it, and other commands, get nothing."""
    def bind(arg: str, dispatcher: str = "exec", **more) -> dict:
        return {"submap": "", "submap_universal": "false", "modmask": 64, "key": "F12", "keycode": 0, "release": False, "longPress": False, "dispatcher": dispatcher, "arg": arg, **more}
    for arg in ("~/.config/hypr/scripts/lock.sh", "digitalis lock", "~/.local/bin/digitalis lock", "~/.config/hypr/scripts/dg.sh lock", "loginctl lock-session"):
        assert modal._lock_binds([bind(arg)]) == [f"keyword bind SUPER, F12, exec, {modal.LOCK_KEYS}", "keyword bind SUPER, F12, submap, locking"], arg
    assert modal._lock_binds([bind("digitalis lock", submap_universal="true", release=True)])[1] == "keyword bindur SUPER, F12, submap, locking"
    for binds in ([bind("x/lock.sh bound"), bind("locking", "submap")], [bind("digitalis lock"), bind("locking", "submap")], [bind("digitalis lockart")], [bind("digitalis idle lock 10m")], [bind("digitalis lock", submap="own")]):
        assert modal._lock_binds(binds) == [], binds


def main() -> None:
    with tempfile.TemporaryDirectory() as t:
        d = Path(t) / "hypr" / "sig"
        d.mkdir(parents=True)
        os.environ.update(XDG_RUNTIME_DIR=t, HYPRLAND_INSTANCE_SIGNATURE="sig", XDG_CONFIG_HOME=f"{t}/config")
        # First here, as in every widget. Two threads that import it at once can get half of it, and a
        # hold then connects once more, in the place of the next test's.
        from gi.repository import GLib  # noqa: F401
        from common import modal
        f = Fake(d)
        f.ev.settimeout(3)
        test_a_hand_back_changes_nothing_that_is_shown(modal, f)
        test_a_repair_undoes_no_switch(modal, f)
        test_a_hand_back_waits_for_an_answer(modal, f)
        test_a_window_that_opens_under_a_layer(modal, f)
        test_a_layer_that_closes_moves_no_focus(modal, f)
        test_a_window_that_opens_late(modal, f)
        test_a_lock_key_of_ones_own(modal, f)
        test_a_holder_hears_after_a_drop(modal, f)
        test_a_hold_that_ends_late_says_nothing_about_the_next(modal, f)
        test_a_holder_that_dies_before_its_layer_is_up(modal, f)
        test_a_repair_hyprland_did_not_answer(modal, f)
        test_a_hold_hyprland_did_not_answer(modal, f)


if __name__ == "__main__":
    main()
