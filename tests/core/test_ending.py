"""Closing windows and ending the session: what is done when Hyprland doesn't answer.

No window is closed and no process signalled: Hyprland, the notification and os.kill are stand-ins.
"""
from __future__ import annotations

import contextlib
import io
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from _sandbox import digitalis, patched, run, sandbox

root = sandbox()
dg = digitalis()
EDITOR = {"address": "0x1", "pid": 4242, "class": "org.gnome.TextEditor", "title": "unsaved"}


@contextlib.contextmanager
def quietly(**names):
    with patched(**names), contextlib.redirect_stderr(io.StringIO()):
        yield


def test_gnome_gets_its_window_buttons_back() -> None:
    """GNOME reads the same button layout, and with title bars here its windows would have none."""
    kept = sys.modules["digitalis.looks"].BUTTONS_KEPT
    is_set = [""]

    def sh(*cmd, **_):
        if cmd[1] in ("set", "reset"):
            is_set[0] = cmd[4].strip("'") if cmd[1] == "set" else ""
        said = is_set[0] and f"'{is_set[0]}'" if cmd[0] == "dconf" else f"'{is_set[0] or ':minimize,maximize,close'}'"
        return subprocess.CompletedProcess(cmd, 0, said + "\n", "")
    for own in ("", "close,minimize,maximize:", "appmenu:close", "appmenu:", "appmenu:minimize,close"):
        is_set[0] = own
        for bars, here in ((False, "appmenu:close"), (True, "appmenu:")):
            with quietly(have=lambda _: True, sh=sh, spawn=sh, title_bars_on=lambda bars=bars: bars):
                with quietly(in_hyprland=lambda: False):
                    dg.apply_window_buttons()
                    assert is_set == [own], (own, is_set)
                with quietly(in_hyprland=lambda: True):
                    dg.apply_window_buttons()
                    dg.apply_window_buttons()
                    assert is_set == [own if own == "appmenu:minimize,close" else here], (own, is_set)
                dg.give_buttons_back()
                assert is_set == [own] and not kept.exists(), (own, is_set)


def answers(*seq):
    """hypr_json("clients") giving these in turn, the last one from then on."""
    left = list(seq)
    return lambda what: left.pop(0) if len(left) > 1 else left[0]


def test_no_answer_is_not_closed() -> None:
    with quietly(hypr_alive=lambda: True):
        with quietly(hypr_json=answers(None)):
            assert dg.wait_closed([EDITOR], 0.1) == [EDITOR]
        with quietly(hypr_json=answers(None, [EDITOR], None, [])):
            assert dg.wait_closed([EDITOR], 2) == []
    with quietly(hypr_alive=lambda: False, hypr_json=answers(None)):       # it has gone, its windows with it
        assert dg.wait_closed([EDITOR], 2) == []


def ending(clients, alive=True, first=None) -> dict:
    """session_end("logout") with these answers for the clients: what it did."""
    did = {"asked": [], "sent": [], "stopped": 0, "notes": []}
    os.environ["DIGITALIS_SESSION_END"] = "logout"
    try:
        with quietly(hypr_json=clients, hypr_alive=lambda: alive, single_instance=lambda *a: True,
                     hypr_ipc=lambda c: did["sent"].append(c) or "", hyprctl=lambda *a: did["sent"].append(" ".join(a)),
                     confirm_end=lambda how, rest: did["asked"].append(rest) or False,
                     stop_residents=lambda: did.update(stopped=1), sh=lambda *a, **k: None,
                     notify=lambda t, *a, **k: did["notes"].append(t), CLOSE_WAIT_S=0.2):
            dg.session_end("logout", first)
    finally:
        del os.environ["DIGITALIS_SESSION_END"]
    return did


def test_a_logout_never_guesses() -> None:
    d = ending(answers([EDITOR], None))                       # asked to close, then silence
    assert d["asked"] == [[EDITOR]] and not d["stopped"], d
    d = ending(answers(None))                                 # not even the first list: nobody knows what is open
    assert not d["stopped"] and "dispatch exit" not in d["sent"] and "reload" in d["sent"] and d["notes"], d
    with quietly(confirm_end=lambda how, rest: "closed"):
        for later, ends in ((None, False), ([], True)):       # the last one has closed: is nothing else open?
            with quietly(windows_now=lambda now=later: now, close_windows=lambda c, wait: c, hypr_alive=lambda: True):
                assert dg.close_all("logout", [EDITOR], lambda _t: None) is ends, later
    d = ending(answers([EDITOR], []))                         # the usual way
    assert d["stopped"] and "dispatch exit" in d["sent"] and not d["asked"], d
    d = ending(answers(None), alive=False)                    # Hyprland has gone: nothing left to lose
    assert d["stopped"], d


def test_unsaved_work_is_lost_only_by_choice() -> None:
    """A click on the notification opens the choices. The window closing meanwhile ends the wait."""
    from common import notify

    from digitalis import menus
    session = sys.modules["digitalis.session"]
    asked, picks = [], []
    real = notify.ask, menus.menu_pick

    def card(*_a, over, **_k):
        asked.append(1)
        return None if over() else "default" if len(asked) < 4 else None
    notify.ask, menus.menu_pick = card, lambda *_a, **_k: picks.pop(0)
    try:
        for clients, chosen, want, cards in (([[EDITOR]], [2], "force", 1), ([[EDITOR]], [1], "", 1), ([[EDITOR]], [0, None, 2], "force", 3), ([[]], [], "closed", 1),
                                             ([None], [0, 0, 0], "", 4)):      # Hyprland says nothing: it counts as open
            asked.clear()
            picks[:] = chosen
            with quietly(hypr_json=lambda what, seq=clients: seq[0] if what == "clients" else [], hypr_alive=lambda: True, dispatch=lambda *_a: True):
                assert (session.confirm_end("logout", [EDITOR]), len(asked), picks) == (want, cards, []), (clients, chosen)
    finally:
        notify.ask, menus.menu_pick = real


def test_what_runs_first_decides() -> None:
    """`session end HOW -- COMMAND`: until it has worked nothing closes, and it can't wait for ever."""
    session = sys.modules["digitalis.session"]
    mark = root / "ran"
    real, session.ASKS_S = session.ASKS_S, 0.3
    try:
        for cmd, why in ((["/bin/sh", "-c", f": > {mark}"], ""), (["/bin/sh", "-c", "exit 1"], "failed (status 1)"), (["/nowhere"], "can't be started"), (["/bin/sleep", "60"], "no answer in")):
            began = time.monotonic()
            d = ending(answers([]), first=cmd)
            assert time.monotonic() - began < 5, cmd
            assert bool(d["stopped"]) == (why == ""), (cmd, d)
            if why:
                assert d["notes"] == ["Nothing was closed"] and not d["sent"], d       # the animations are as they were
            with contextlib.redirect_stderr(io.StringIO()):
                assert why in session.run_first(cmd, lambda _t: None), cmd
    finally:
        session.ASKS_S = real
    assert mark.exists()


def test_the_reason_is_in_words() -> None:
    """The card says what the command said last, by its name alone. A password that wasn't given is one, however it was asked for."""
    session = sys.modules["digitalis.session"]
    script = root / "next-start"
    no = "echo 'Error executing command as another user: Not authorized' >&2; echo >&2; echo 'This incident has been reported.' >&2; exit 127"
    for body, want in (("echo one >&2; echo 'There is no Windows here' >&2; echo >&2; exit 1", "next-start: There is no Windows here."), ("exit 3", "next-start failed (status 3)."),
                       ("exit 126", "The password wasn't given."), (no, "The password wasn't given."), ("nosuchprogram", "next-start: nosuchprogram: not found."), ("/bin/sleep 5 & echo Why? >&2; exit 1", "next-start: Why?")):
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)
        why = session.run_first([str(script)], lambda _t: None)
        assert why == want, (body, why)


def test_the_next_start_by_its_name() -> None:
    session = sys.modules["digitalis.session"]
    lister = root / "bin/efibootmgr"
    out = "BootCurrent: 0001\nBootOrder: 0001,0003\nBoot0001* Ubuntu\tHD(1,GPT,Windows)/File(x)\nBoot0003* Windows Boot Manager\tHD(1)\nBoot000A  Old disk\tHD(2)\n"
    lister.write_text(f"#!/bin/sh\n/bin/cat <<'X'\n{out}X\n")
    lister.chmod(0o755)
    for name, want in (("windows", "0003"), ("000a", "000A"), ("ubuntu", "0001")):
        assert session.start_entry(name) == (want, ""), (name, session.start_entry(name))
    assert session.start_entry("macOS") == ("", "Nothing called macOS can be started here. There is Ubuntu, Windows Boot Manager and Old disk.")
    assert session.start_entry("o")[1] == "More than one is called o: Windows Boot Manager (0003) and Old disk (000A). Use the number."
    lister.write_text("#!/bin/sh\necho 'EFI variables are not supported on this system.' >&2\nexit 2\n")
    assert "old BIOS way" in session.start_entry("Windows")[1]
    lister.unlink()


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


def test_only_this_sessions_hyprland_is_ended() -> None:
    """The PIDs come from the instance's own lock file, and count only while they are Hyprland's."""
    session = sys.modules["digitalis.session"]
    lock = Path(os.environ["XDG_RUNTIME_DIR"], "hypr/this/hyprland.lock")
    lock.parent.mkdir(parents=True)
    lock.write_text(f"{os.getpid()}\nwayland-1\n")
    assert session.compositor() == [], "no instance is named"
    os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "this"
    comm = Path("/proc/self/comm")
    was = comm.read_text()
    try:
        assert session.compositor() == [], "the PID is another program's"
        comm.write_text("Hyprland")
        assert session.compositor() == [os.getpid()], "Hyprland without its watchdog"
        named = Path(os.environ["XDG_RUNTIME_DIR"], "Xwayland")     # a program's name is the file's
        named.symlink_to(sys.executable)
        with subprocess.Popen([named, "-c", "input()"], stdin=subprocess.PIPE) as x:
            assert session.compositor() == [x.pid, os.getpid()], "Xwayland goes first: it dumps core when Hyprland has gone"
            x.kill()
        killed = []
        real, os.kill = os.kill, lambda pid, sig: killed.append((pid, sig))
        try:
            d = ending(answers([]))
        finally:
            os.kill = real
        assert killed == [(os.getpid(), signal.SIGKILL)] and "dispatch exit" not in d["sent"], (killed, d)
    finally:
        comm.write_text(was)
        del os.environ["HYPRLAND_INSTANCE_SIGNATURE"]


def test_plugins_that_apt_removed() -> None:
    session = sys.modules["digitalis.session"]
    conf = dg.CONF / "hypr/plugins.conf"
    conf.parent.mkdir(parents=True, exist_ok=True)
    so = root / "libhyprbars.so"
    so.touch()
    for text, there, kept in (("# written by install/plugins.sh\nplugin = %s\nsource = x\n", True, True), ("# mine\nplugin = %s\n", False, True),
                              ("# written by install/plugins.sh\nplugin = %s\nsource = x\n", False, False)):
        so.touch() if there else so.unlink(missing_ok=True)
        conf.write_text(text % so)
        session.drop_lost_plugins()
        assert (conf.read_text() == text % so) == kept, (text, there)


def test_a_logout_ends_only_this_desktop() -> None:
    """A desktop under test in a sandbox has a bar and notifications of its own."""
    killed = []
    real, dg.os.kill = dg.os.kill, lambda pid, sig: killed.append(pid)
    try:
        with quietly(pids_named=lambda *names: {n: [10, 20] for n in names}, in_session=lambda pid: pid == 10, bar_strays=lambda: [],
                     running_pid=lambda name: None, gone=lambda pid: True):
            dg.stop_residents()
    finally:
        dg.os.kill = real
    assert set(killed) == {10}, killed


def test_an_app_is_only_quit_when_seen_without_windows() -> None:
    """Super+Q on one of an app's windows while Hyprland is busy: the other one is still there."""
    me = os.getpid()
    with quietly(hypr_json=answers(None)):
        assert dg.left_without_window(me, 0.2) is False
    with quietly(hypr_json=answers(None, [{"address": "0x2", "pid": me}])):
        assert dg.left_without_window(me, 0.2) is False
    with quietly(hypr_json=answers(None, [])):
        assert dg.left_without_window(me, 0.2) is True
    killed = []
    real, dg.os.kill = dg.os.kill, lambda pid, sig: killed.append(pid)
    try:
        with quietly(hypr_json=answers(None), ours_process=lambda pid: False, bus_names=lambda p: {}, tray_items=lambda: [("s", "/")],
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
        with quietly(hypr_json=answers([]), ours_process=lambda pid: False, flatpak_instance=lambda pid, i=inst: i.get(pid, ""),
                     bus_names=lambda p: {}, bus_pid=lambda s: proxy, tray_items=lambda: [("s", "/")],
                     tray_quit=lambda s, p, q=quits: not q.append(s), left_without_window=lambda pid, wait, q=quits: not q):
            dg.quit_left_behind("0x1", app, "md.obsidian.Obsidian")
        assert len(quits) == asked, (inst, quits)


def test_quit_from_the_bar_lets_an_app_ask_first() -> None:
    """The Quit that the bar adds to a tray menu closes the app's windows, and ends it only without them."""
    me, win = os.getpid(), {"address": "0x1", "pid": os.getpid()}
    for windows, flatpak, ended in ((None, "", 0), ([win], "", 0), ([], "", 1), ([], "7", 0)):
        killed, asked, ran = [], [], []
        real, dg.os.kill = dg.os.kill, lambda pid, sig, k=killed: k.append(pid)
        try:
            with quietly(bus_pid=lambda s: me, ours_process=lambda pid: False, hypr_json=answers(windows), flatpak_instance=lambda pid, f=flatpak: f,
                         dispatch=lambda *a, q=asked: q.append(a), sh=lambda *a, r=ran, **k: r.append(a), offer_kill=lambda name: False,
                         STILL_OPEN_S=0.2, HUNG_S=0.1):
                dg.quit_from_tray(":1.5")
        finally:
            dg.os.kill = real
        assert len(killed) == ended and len(asked) == len(windows or ()), (windows, killed, asked)
        assert ran == ([("flatpak", "kill", "7")] if flatpak else []), ran


def test_hidden_window_comes_back() -> None:
    """Steam's window, out of sight with its close request, while Hyprland says nothing at first."""
    sent = []
    hidden = {"address": "0x1", "workspace": {"name": dg.CLOSE_HIDE_WS}}
    there = {"address": "0x1", "workspace": {"name": "3"}}
    with quietly(hypr_json=lambda _w: [there if sent else hidden], hypr_ipc=sent.append, CLOSE_HIDE_BACK=0.2):
        assert dg.hidden_gone("0x1", "3") is False
    assert len(sent) == 1 and "movetoworkspacesilent 3,address:0x1" in sent[0]
    with quietly(hypr_json=answers(None, []), CLOSE_HIDE_BACK=0.2):
        assert dg.hidden_gone("0x1", "3") is True
    clock = [0.0]                                             # it says nothing for two minutes
    fake = type("t", (), {"monotonic": staticmethod(lambda: clock[0]),
                          "sleep": staticmethod(lambda s: clock.__setitem__(0, clock[0] + s))})
    sent.clear()
    with quietly(time=fake, hypr_json=lambda _w: [there if sent else hidden] if clock[0] > 120 else None, hypr_ipc=sent.append,
                 hypr_alive=lambda: True):
        assert dg.hidden_gone("0x1", "3") is False and sent
    clock[0] = 0.0
    with quietly(time=fake, hypr_json=lambda _w: None, hypr_alive=lambda: clock[0] < 60):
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
            with quietly(time=fake, hypr_json=lambda _w, told=told, n=times: [there if len(told) >= n else hidden], hypr_ipc=busy,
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
        with quietly(hypr_json=lambda _w: steam, hypr_ipc=busy):
            dg.cmd_close([])
    finally:
        os.fork = real
    assert forked


run(dict(globals()))
