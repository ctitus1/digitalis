"""Closing windows and ending the session: what is done when Hyprland doesn't answer.

No window is closed and no process signalled: Hyprland, the notification and os.kill are stand-ins.
"""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
EDITOR = {"address": "0x1", "pid": 4242, "class": "org.gnome.TextEditor", "title": "unsaved"}


@contextlib.contextmanager
def patched(**names):
    real = {k: getattr(dg, k) for k in names}
    for k, v in names.items():
        setattr(dg, k, v)
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            yield
    finally:
        for k, v in real.items():
            setattr(dg, k, v)


def answers(*seq):
    """hypr_json("clients") giving these in turn, the last one from then on."""
    left = list(seq)
    return lambda what: left.pop(0) if len(left) > 1 else left[0]


def test_no_answer_is_not_closed() -> None:
    with patched(hypr_alive=lambda: True):
        with patched(hypr_json=answers(None)):
            assert dg.wait_closed([EDITOR], 0.1) == [EDITOR]
        with patched(hypr_json=answers(None, [EDITOR], None, [])):
            assert dg.wait_closed([EDITOR], 2) == []
    with patched(hypr_alive=lambda: False, hypr_json=answers(None)):       # it has gone, its windows with it
        assert dg.wait_closed([EDITOR], 2) == []


def ending(clients, alive=True) -> dict:
    """session_end("logout") with these answers for the clients: what it did."""
    did = {"asked": [], "sent": [], "stopped": 0, "notes": []}
    os.environ["DIGITALIS_SESSION_END"] = "logout"
    try:
        with patched(hypr_json=clients, hypr_alive=lambda: alive, single_instance=lambda *a: True,
                     hypr_ipc=lambda c: did["sent"].append(c) or "", hyprctl=lambda *a: did["sent"].append(" ".join(a)),
                     confirm_end=lambda how, rest: did["asked"].append(rest) or False,
                     stop_residents=lambda: did.update(stopped=1), sh=lambda *a, **k: None,
                     notify=lambda t, *a, **k: did["notes"].append(t), CLOSE_WAIT_S=0.2):
            dg.session_end("logout")
    finally:
        del os.environ["DIGITALIS_SESSION_END"]
    return did


def test_a_logout_never_guesses() -> None:
    d = ending(answers([EDITOR], None))                       # asked to close, then silence
    assert d["asked"] == [[EDITOR]] and not d["stopped"], d
    d = ending(answers(None))                                 # not even the first list: nobody knows what is open
    assert not d["stopped"] and "dispatch exit" not in d["sent"] and "reload" in d["sent"] and d["notes"], d
    d = ending(answers([EDITOR], []))                         # the usual way
    assert d["stopped"] and "dispatch exit" in d["sent"] and not d["asked"], d
    d = ending(answers(None), alive=False)                    # Hyprland has gone: nothing left to lose
    assert d["stopped"], d


def test_what_is_still_open_by_its_own_name() -> None:
    """A window has the name that every other surface gives it.

    From its desktop file, else its class, and without a class its title.
    """
    folder = root / "data" / "applications"
    folder.mkdir(parents=True)
    (folder / "org.example.Viewer9.desktop").write_text("[Desktop Entry]\nType=Application\nName=Pictures\nExec=/bin/sh\n")
    # in a process of its own, because GLib reads XDG_DATA_HOME once
    code = ("from digitalis.session import app_name as n\n"
            "print(*(n({'initialClass': c, 'title': 'A title'}) for c in ('org.example.Viewer9', 'org.example.no-such_app', 'KeePassQQ', '')), sep='|')")
    r = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(dg.REPO / "lib"), "XDG_DATA_HOME": str(root / "data")},
                       capture_output=True, text=True, timeout=30)
    assert r.stdout.strip() == "Pictures|No such app|KeePassQQ|A title", (r.stdout, r.stderr)


def test_a_logout_ends_only_this_desktop() -> None:
    """A desktop under test in a sandbox has a bar and notifications of its own."""
    killed = []
    real, dg.os.kill = dg.os.kill, lambda pid, sig: killed.append(pid)
    try:
        with patched(pids_named=lambda *names: {n: [10, 20] for n in names}, in_session=lambda pid: pid == 10, bar_strays=lambda: [],
                     running_pid=lambda name: None, gone=lambda pid: True):
            dg.stop_residents()
    finally:
        dg.os.kill = real
    assert set(killed) == {10}, killed


def test_an_app_is_only_quit_when_seen_without_windows() -> None:
    """Super+Q on one of an app's windows while Hyprland is busy: the other one is still there."""
    me = os.getpid()
    with patched(hypr_json=answers(None)):
        assert dg.left_without_window(me, 0.2) is False
    with patched(hypr_json=answers(None, [{"address": "0x2", "pid": me}])):
        assert dg.left_without_window(me, 0.2) is False
    with patched(hypr_json=answers(None, [])):
        assert dg.left_without_window(me, 0.2) is True
    killed = []
    real, dg.os.kill = dg.os.kill, lambda pid, sig: killed.append(pid)
    try:
        with patched(hypr_json=answers(None), ours_process=lambda pid: False, bus_names=lambda p: {}, tray_items=lambda: [("s", "/")],
                     bus_pid=lambda s: me, tray_quit=lambda s, p: False, STILL_OPEN_S=0.3):
            dg.quit_left_behind("0x1", me, "discord")
    finally:
        dg.os.kill = real
    assert killed == []


def test_a_flatpak_in_the_tray_is_quit() -> None:
    """A Flatpak app's tray icon belongs to its D-Bus proxy, a process of the same instance."""
    assert dg.flatpak_instance(os.getpid()) == ""
    app, proxy = 5_000_001, 5_000_002                         # past the highest a process can have
    for inst, asked in (({app: "7", proxy: "7"}, 1), ({app: "7", proxy: "8"}, 0), ({}, 0)):
        quits = []
        with patched(hypr_json=answers([]), ours_process=lambda pid: False, flatpak_instance=lambda pid, i=inst: i.get(pid, ""),
                     bus_names=lambda p: {}, bus_pid=lambda s: proxy, tray_items=lambda: [("s", "/")],
                     tray_quit=lambda s, p, q=quits: not q.append(s), left_without_window=lambda pid, wait, q=quits: not q):
            dg.quit_left_behind("0x1", app, "md.obsidian.Obsidian")
        assert len(quits) == asked, (inst, quits)


def test_hidden_window_comes_back() -> None:
    """Steam's window, out of sight with its close request, while Hyprland says nothing at first."""
    sent = []
    hidden = {"address": "0x1", "workspace": {"name": dg.CLOSE_HIDE_WS}}
    there = {"address": "0x1", "workspace": {"name": "3"}}
    with patched(hypr_json=lambda _w: [there if sent else hidden], hypr_ipc=sent.append, CLOSE_HIDE_BACK=0.2):
        assert dg.hidden_gone("0x1", "3") is False
    assert len(sent) == 1 and "movetoworkspacesilent 3,address:0x1" in sent[0]
    with patched(hypr_json=answers(None, []), CLOSE_HIDE_BACK=0.2):
        assert dg.hidden_gone("0x1", "3") is True
    clock = [0.0]                                             # it says nothing for two minutes
    fake = type("t", (), {"monotonic": staticmethod(lambda: clock[0]),
                          "sleep": staticmethod(lambda s: clock.__setitem__(0, clock[0] + s))})
    sent.clear()
    with patched(time=fake, hypr_json=lambda _w: [there if sent else hidden] if clock[0] > 120 else None, hypr_ipc=sent.append,
                 hypr_alive=lambda: True):
        assert dg.hidden_gone("0x1", "3") is False and sent
    clock[0] = 0.0
    with patched(time=fake, hypr_json=lambda _w: None, hypr_alive=lambda: clock[0] < 60):
        assert dg.hidden_gone("0x1", "3") is True             # Hyprland has gone, and the window with it
    # Asked to bring the window back, Hyprland is busy again, or answers and does nothing. It is
    # asked until the window is there.
    for says in (TimeoutError, None):
        for times in (1, 3):
            clock[0], told = 0.0, []

            def busy(c, told=told, says=says) -> None:
                told.append(c)
                if says:
                    raise says
            with patched(time=fake, hypr_json=lambda _w, told=told, n=times: [there if len(told) >= n else hidden], hypr_ipc=busy,
                         hypr_alive=lambda: True):
                assert dg.hidden_gone("0x1", "3") is False and len(told) == times, (says, told)


def test_a_close_without_an_answer_is_followed() -> None:
    """Hyprland hid Steam's window but was too busy to say so.

    Whoever brings it back runs all the same.
    """
    steam = {"address": "0x1", "pid": 4242, "class": "steam", "workspace": {"id": 3, "name": "3"}}
    forked = []

    def busy(_c) -> None:
        raise TimeoutError
    real, os.fork = os.fork, lambda: forked.append(1) or 1
    try:
        with patched(hypr_json=lambda _w: steam, hypr_ipc=busy):
            dg.cmd_close([])
    finally:
        os.fork = real
    assert forked


run(dict(globals()))
