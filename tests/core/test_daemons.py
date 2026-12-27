# long, covers: lib/digitalis/residents.py lib/digitalis/proc.py lib/digitalis/services.py lib/digitalis/menus.py
"""Starting the resident processes, telling them from other programs, and asking the menus.

The only processes started are short sleeps of this test.
"""
from __future__ import annotations

import fcntl
import json
import os
import pwd
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

from _sandbox import digitalis, run, sandbox

SLEEP = shutil.which("sleep")
root = sandbox()
dg = digitalis()
dg.RUN.mkdir(parents=True, exist_ok=True)


def test_a_name_of_any_bytes() -> None:
    """Another program's name can be bytes that aren't text.

    That mustn't end a look at the processes.
    """
    p = subprocess.Popen([sys.executable, "-c", "import time; open('/proc/self/comm', 'wb').write(b'\\xff\\xfe'); print(1, flush=True); time.sleep(60)"],
                         stdout=subprocess.PIPE)
    p.stdout.readline()
    try:
        code = f"from digitalis import proc; proc.elsewhere = lambda: False; from digitalis.proc import pids_named; import os; assert os.getpid() in pids_named({os.path.basename(sys.executable)!r}).popitem()[1]"
        got = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(dg.REPO / "lib")}, capture_output=True, text=True)
        assert got.returncode == 0, got.stderr
    finally:
        p.kill()
        p.wait()


def test_a_try_in_another_home_finds_nobody() -> None:
    """The programs of the real desktop have the same names, and a try mustn't signal them."""
    script = root / "tried.py"
    script.write_text("open('/proc/self/comm', 'w').write('tried-app'); print(1, flush=True); import time; time.sleep(60)")
    p = subprocess.Popen([sys.executable, str(script), "--ready"], stdout=subprocess.PIPE)
    p.stdout.readline()
    code = ("from digitalis import proc\n"
            "print(proc.elsewhere(), len(proc.pids_named('tried-app')['tried-app']), len(proc.script_pids('tried', '--ready')))")
    home, run_dir = pwd.getpwuid(os.getuid()).pw_dir, f"/run/user/{os.getuid()}"
    boxed = os.stat("/proc/self/ns/pid").st_ino != dg.HOST_PIDS
    try:
        for h, r, tried in ((home, run_dir, False), (str(root / "home"), run_dir, True), (home, str(root / "run"), os.path.isdir(run_dir))):
            env = {**os.environ, "PYTHONPATH": str(dg.REPO / "lib"), "HOME": h, "XDG_RUNTIME_DIR": r}
            got = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True)
            assert got.stdout.split() == (["True", "0", "0"] if tried and not boxed else ["False", "1", "1"]), (h, r, got)
    finally:
        p.kill()
        p.wait()


def test_not_one_in_a_box() -> None:
    """A process in a sandbox isn't always this session's.

    A desktop under test has lock screens of its own, which must not be counted or ended. Flatpak's
    apps are in a similar sandbox and do count by name: Steam's launch options must not be edited
    while its Flatpak runs.
    """
    if not os.path.exists("/usr/bin/bwrap") or subprocess.run(["/usr/bin/bwrap", "--unshare-pid", "--ro-bind", "/", "/", SLEEP, "0"],
                                                              capture_output=True).returncode:
        return
    script = root / "boxed.py"
    script.write_text("import time; open('/proc/self/comm', 'w').write('boxed-app'); print(1, flush=True); time.sleep(60)")
    code = ("from digitalis import proc\nfrom digitalis.proc import pids_named, script_pids\nproc.elsewhere = lambda: False\n"
            "print(len(script_pids('boxed', '--ready')), len(pids_named('boxed-app')['boxed-app']))")
    for box, count in (([], "1 1"), (["/usr/bin/bwrap", "--unshare-pid", "--die-with-parent", "--ro-bind", "/", "/", "--proc", "/proc"], "0 1")):
        p = subprocess.Popen([*box, sys.executable, str(script), "--ready"], stdout=subprocess.PIPE)
        p.stdout.readline()
        got = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PYTHONPATH": str(dg.REPO / "lib")}, capture_output=True, text=True)
        p.kill()
        p.wait()
        assert got.stdout.strip() == count, (box, got.stdout, got.stderr)


def test_ours_is_what_runs_the_script() -> None:
    """A PID file outlives a killed process, and the kernel gives the number to another.

    An editor with wall.py open isn't the wallpaper, and must not get its signals.
    """
    w, py, cli = str(dg.REPO / "widgets" / "wall" / "wall.py"), "/usr/bin/python3", dg.SELF
    for name, *argv in (("wall", py, w), ("wall", py, "-u", w, "--x"), ("kbd", "python3", w.replace("wall", "kbd"), "flow"), ("wall", "python3.14", w),
                        ("bar", "python3", "/home/x/.local/bin/digitalis", "bar"), ("idle", py, cli, "idle", "watch"), ("lock", py, cli, "lock")):
        assert dg.runs(name, argv), (name, argv)
    folder = str(dg.REPO / "widgets" / "kbd")
    assert dg.runs("kbd", [py, "kbd.py", "flow"], folder) and not dg.runs("kbd", [py, "kbd.py", "flow"], "/home/x/keyboards")
    for name, *argv in (("wall", "/usr/bin/vim", w), ("wall", py, "/usr/bin/meld", w), ("wall", "tail", "-f", "/tmp/wall.py"), ("wall", py),
                        ("wall", py, "/home/x/another/wall.py"), ("wall", py, "-m", "wall"),
                        ("bar", py, cli, "idle", "watch"), ("bar", "grep", "digitalis", "bar"), ("lock", py, cli, "sleep"), ("wall",)):
        assert not dg.runs(name, argv), (name, argv)
    p = subprocess.Popen([SLEEP, "30"])
    (dg.RUN / "wall.pid").write_text(str(p.pid))
    assert dg.running_pid("wall") is None and not dg.tell("wall", signal.SIGTERM) and p.poll() is None
    p.kill()
    p.wait()


def test_what_is_started_is_known_again() -> None:
    """Each resident as `digitalis <name> start` starts it.

    One not known again is started every time the session's watch looks, and can't be stopped (the
    modal watcher, whose script is in common/).
    """
    starts = {"modal": dg.cmd_modal, "quick": dg.cmd_quick, "hud": dg.cmd_hud, "overview": dg.cmd_overview, "osd": dg.cmd_osd,
              "zones": dg.cmd_zones, "thaw": dg.cmd_thaw, "clip": dg.cmd_clip, "snap": dg.cmd_shot, "menu": dg.cmd_menus, "wall": dg.cmd_wall,
              "keys": lambda _a: dg.cmd_keys([]), "kbd": lambda _a: dg.kbd_start(),
              "auth": lambda _a: dg.spawn(*dg.AUTH_AGENT)}    # as its supervisor does, auth_watch
    real = dg.widget_env, dg.kbd_probe, dg.kbd_present        # they ask the machine's GPUs and keyboard
    dg.widget_env, dg.kbd_probe, dg.kbd_present = dict, lambda: {"writable": True}, lambda: True
    try:
        for name, start in starts.items():
            dg.spawned.clear()
            start(["start"])
            argv = list(dg.spawned[0])
            assert dg.runs(name, argv) and os.path.isfile(argv[1]), (name, dg.spawned)
    finally:
        dg.widget_env, dg.kbd_probe, dg.kbd_present = real
    modal = str(dg.REPO / "widgets" / "common" / "modal.py")
    assert not dg.runs("modal", ["python3", modal, "sync"]) and not dg.runs("modal", ["python3", modal])
    # a watcher that is up is left alone by a start, hours later too, and ended by a stop
    copy = root / "widgets" / "common" / "modal.py"
    copy.parent.mkdir(parents=True)
    copy.write_text("import time\ntime.sleep(30)\n")
    p = subprocess.Popen([sys.executable, str(copy), "watch"])
    threading.Thread(target=p.wait, daemon=True).start()
    (dg.RUN / "modal.pid").write_text(str(p.pid))
    os.utime(dg.RUN / "modal.lock", (1, 1))
    dg.spawned.clear()
    dg.cmd_modal(["start"])
    assert not dg.spawned and p.poll() is None
    dg.cmd_modal(["stop"])
    assert not dg.spawned and dg.gone(p.pid)


def test_a_stop_right_after_a_start() -> None:
    """`hud stop` while the console is being started, with its lock held and no PID file yet: that one is ended too."""
    with open(dg.RUN / "hud.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        script = root / "widgets/hud/hud.py"
        script.parent.mkdir(parents=True, exist_ok=True)
        script.write_text(f"import os, time\ntime.sleep(0.3)\nopen({str(dg.RUN / 'hud.pid')!r}, 'w').write(str(os.getpid()))\ntime.sleep(30)\n")
        p = subprocess.Popen([sys.executable, str(script)], pass_fds=(f.fileno(),))
    threading.Thread(target=p.wait, daemon=True).start()
    try:
        assert not dg.running_pid("hud") and dg.starting("hud")
        dg.cmd_hud(["stop"])
        assert dg.gone(p.pid) and (dg.RUN / "hud.off").exists()
    finally:
        p.kill()
        for name in ("hud.off", "hud.pid", "hud.lock"):
            (dg.RUN / name).unlink(missing_ok=True)


def test_the_clock_goes_back() -> None:
    """What started before that isn't "still starting" until the clock is there again: hours, after a wrong hardware clock."""
    lock = dg.RUN / "hud.lock"
    with open(lock, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert dg.starting("hud")
        os.utime(lock, (time.time() + 7200,) * 2)
        assert not dg.starting("hud")
    lock.unlink()


def test_a_key_right_after_a_start() -> None:
    """`quick audio` while the panels are being started, before their socket: they get the word, and nothing is started."""
    heard, starts = [], []
    path = dg.RUN / "quick.sock"

    def listen() -> None:
        time.sleep(0.3)
        with socket.socket(socket.AF_UNIX) as srv:
            srv.bind(str(path))
            srv.listen()
            srv.settimeout(5)
            heard.append(srv.accept()[0].recv(64))
            asked = srv.accept()[0]                  # whether it hangs: see heard() in residents.py
            asked.recv(64)
            asked.sendall(b"ok")
    real, dg.start_daemon = dg.start_daemon, lambda *cmd, **_k: starts.append(cmd)
    try:
        with open(dg.RUN / "quick.lock", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            t = threading.Thread(target=listen)
            t.start()
            dg.cmd_quick(["audio"])
            t.join()
        assert heard == [b"toggle audio"] and not starts, (heard, starts)
        path.unlink()
        dg.cmd_quick(["audio"])                      # nobody there, and nobody coming
        assert len(starts) == 1

        # The watch starts it between the look and the start: the key still gets through.
        def watch_was_first(*_cmd, **_k) -> bool:
            threads.append(threading.Thread(target=listen))
            threads[0].start()
            return False
        threads: list[threading.Thread] = []
        dg.start_daemon = watch_was_first
        heard.clear()
        real_starting, dg.starting = dg.starting, lambda _name: bool(threads)
        try:
            dg.cmd_quick(["audio"])
        finally:
            dg.starting = real_starting
        threads[0].join()
        assert heard == [b"toggle audio"], heard
    finally:
        dg.start_daemon = real
        for name in ("quick.sock", "quick.lock", "quick.off"):
            (dg.RUN / name).unlink(missing_ok=True)


def test_restart_right_after_a_start() -> None:
    """`hud restart` works within 10 s of the console's start.

    The console's first thread can be a zombie while another still ends with the lock in hand. So
    gone() waits for all of it, and the start waits for a lock that is about to be free. Otherwise
    it takes the fresh lock for a console that is starting, and there is none.
    """
    lock = dg.RUN / "hud.lock"
    code = ("import ctypes, os, sys, threading, time\n"
            "threading.Thread(target=lambda: (time.sleep(0.4), os._exit(0))).start()\n"
            "print('up', flush=True)\n"
            "ctypes.CDLL(None).pthread_exit(None)\n")             # the first thread alone
    with open(lock, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, pass_fds=(f.fileno(),))
        p.stdout.readline()
    end = time.monotonic() + 2
    while time.monotonic() < end and open(f"/proc/{p.pid}/stat").read().rsplit(")", 1)[1].split()[0] != "Z":
        time.sleep(0.005)
    assert not dg.gone(p.pid)
    started = []
    real = dg.spawn
    dg.spawn = lambda *cmd, **_k: started.append(cmd) or True
    try:
        os.utime(lock)
        assert dg.start_daemon("hud", "again") and started == [("again",)]
    finally:
        dg.spawn = real
        p.wait()
    assert dg.gone(p.pid)


def test_a_watch_that_dies_comes_back_with_the_bar() -> None:
    """The session's watch restarts what dies, and the bar's supervisor restarts the watch.

    A program started here stands for each.
    """
    bar, watch = (subprocess.Popen([SLEEP, "30"]) for _ in range(2))
    here, started = {"idle": watch.pid}, []
    real = dg.running_pid, dg.spawn, dg.in_hyprland
    dg.running_pid = lambda name: here.get(name)
    dg.in_hyprland = lambda: True
    dg.WATCH_BACK_S = 0.05

    def spawn(*cmd, **_k):
        started.append(cmd[2:])
        bar.kill()                                     # which ends the wait
    dg.spawn = spawn
    try:
        t = threading.Thread(target=dg.keep_watch_until, args=(bar.pid,))
        t.start()
        time.sleep(0.2)
        assert not started and t.is_alive()            # both there: nothing to do
        here.clear()
        watch.kill()
        t.join(3)
        assert started == [("idle", "watch")] and not t.is_alive(), started
    finally:
        dg.running_pid, dg.spawn, dg.in_hyprland = real
        for p in (bar, watch):
            p.kill()
            p.wait()


def test_a_bar_that_locks_up_is_ended() -> None:
    """A bar whose main thread waits for good, for another thread or a command, is ended.

    One that waits for an event, or makes progress, isn't.
    """
    code = "import os, threading, time, sys\nprint(flush=True)\n"
    stuck, child, idle, slow = (subprocess.Popen([sys.executable, "-c", code + what], stdout=subprocess.PIPE) for what in (
        "a = threading.Lock(); a.acquire(); a.acquire()", "os.fork() and os.wait()\ntime.sleep(3)", "time.sleep(30)",
        "a = threading.Lock(); a.acquire()\nwhile True:\n a.acquire(timeout=.05)\n for i in range(400000): pass"))
    try:
        for p, want in ((stuck, True), (child, True), (idle, False), (slow, False)):
            p.stdout.readline()
            ended = threading.Event()
            assert dg.end_stuck(p.pid, ended, stuck_s=0.4, look_s=0.8, step=0.05) is want is ended.is_set(), (p.args, want)
        assert stuck.wait(3) == child.wait(3) == -signal.SIGKILL and idle.poll() is slow.poll() is None
    finally:
        for p in (stuck, child, idle, slow):
            p.kill()
            p.wait()
            p.stdout.close()


def test_a_waybar_of_the_users_own() -> None:
    """One that is given its files isn't Digitalis's, and its place on a screen doesn't count."""
    ours, theirs = (subprocess.Popen(["waybar", *more], executable=sys.executable, stdin=subprocess.PIPE) for more in ([], ["-i", "-c", "input()"]))
    real = dg.hypr_json
    try:
        assert dg.is_bar(ours.pid) and not dg.is_bar(theirs.pid) and not dg.is_bar(0)
        for pid, missing in ((ours.pid, False), (theirs.pid, True)):
            layer = {"namespace": "waybar", "pid": pid, "x": 0, "y": 1050}
            dg.hypr_json = lambda what, layer=layer: {"layers": {"A": {"levels": {"2": [layer]}}}, "monitors": [{"name": "A", "x": 0, "y": 0, "mirrorOf": "none"}]}[what]
            assert dg.bar_missing() is missing, pid
    finally:
        dg.hypr_json = real
        for p in (ours, theirs):
            p.kill()
            p.wait()


def test_a_bar_that_spins_is_ended() -> None:
    """A bar that works without a rest while a screen has no bar is ended.

    This holds if another screen has one. Not ended: a busy one with a bar on each screen (a
    mirroring screen has none), one that rests in between, and any while Hyprland doesn't answer.
    """
    code = "import time\nprint(flush=True)\nwhile True:\n end = time.monotonic() + .03\n while time.monotonic() < end: pass\n time.sleep({})"
    up, bare = ({"levels": {"0": [{"namespace": "digitalis-wall"}], "2": w}} for w in ([{"namespace": "waybar"}], []))
    screens = [{"name": "eDP-1", "mirrorOf": "none"}, {"name": "HDMI-A-9", "mirrorOf": "none"}]

    def says(panel, tv, mons=screens):
        return lambda what: {"layers": {"eDP-1": panel, "HDMI-A-9": tv}, "monitors": mons}[what]
    both, none, frozen, seen = says(up, up), says(bare, bare), says(up, bare), []
    mirrored = says(up, bare, [screens[0], {"name": "HDMI-A-9", "mirrorOf": "0"}])
    spins, still, rests = (subprocess.Popen([sys.executable, "-c", what], stdout=subprocess.PIPE) for what in (
        *["print(flush=True)\nwhile True: pass"] * 2, code.format(.03)))
    real, real_is = dg.hypr_json, dg.is_bar
    dg.is_bar = lambda _pid: True
    comes_back = lambda what: seen.append(1) or (both if len(seen) % 10 > 7 else none)(what)     # noqa: E731
    try:
        for p in (spins, still, rests):
            p.stdout.readline()
        for p, answer, want in ((spins, both, False), (spins, mirrored, False), (spins, lambda _w: None, False), (spins, comes_back, False),
                                (rests, none, False), (spins, none, True), (still, frozen, True)):
            dg.hypr_json, ended = answer, threading.Event()
            assert dg.end_stuck(p.pid, ended, stuck_s=0.5, look_s=0.9, step=0.05) is want is ended.is_set(), (p.args, want)
        assert spins.wait(3) == still.wait(3) == -signal.SIGKILL and rests.poll() is None
        t0 = time.monotonic()
        assert not dg.end_stuck(spins.pid, ended) and time.monotonic() - t0 < 1      # gone: nothing to look at
    finally:
        dg.hypr_json, dg.is_bar = real, real_is
        for p in (spins, still, rests):
            p.kill()
            p.wait()
            p.stdout.close()


def test_a_bar_full_of_old_files_is_ended() -> None:
    """A bar that still holds the files of many screens that are gone is ended.

    One with a few isn't.
    """
    code = "import os, time\nheld = [os.pipe() for _ in range({})]\nprint(flush=True)\ntime.sleep(60)"
    few, many = (subprocess.Popen([sys.executable, "-c", code.format(n)], stdout=subprocess.PIPE) for n in (100, dg.FULL // 2))
    try:
        for p, want in ((few, False), (many, True)):
            p.stdout.readline()
            ended = threading.Event()
            assert dg.end_full(p.pid, ended) is want is ended.is_set(), want
        assert many.wait(3) == -signal.SIGTERM and few.poll() is None
        assert not dg.end_full(many.pid, threading.Event())         # gone
    finally:
        for p in (few, many):
            p.kill()
            p.wait()
            p.stdout.close()


def test_full_while_the_screens_change() -> None:
    """A screen that changes again during each look at Waybar: its open files are looked at all the same."""
    from digitalis import bar
    looked, change = threading.Event(), []

    def follow(_wanted, both, _name) -> None:
        change.append(both)
        both()

    def stuck(_pid, _ended) -> bool:
        change[0]()                                  # the next change is due by the time this returns
        return False

    def full(_pid, _ended) -> None:
        looked.set()
        raise SystemExit                             # ends the thread, which never returns

    real_follow, bar.ipc.follow = bar.ipc.follow, follow
    stand_ins = {"end_stuck": stuck, "end_full": full, "bars": lambda: [1]}
    real = {n: getattr(bar, n) for n in stand_ins}
    for n, fn in stand_ins.items():
        setattr(bar, n, fn)
    try:
        watcher = threading.Thread(target=bar.watch_screens, args=(threading.Event(),), daemon=True)
        watcher.start()
        assert looked.wait(5), "never looked at while the screens change"
        watcher.join(5)
    finally:
        bar.ipc.follow = real_follow
        for n, fn in real.items():
            setattr(bar, n, fn)


def test_one_starter_of_two() -> None:
    """The lock file of the last run is hours old.

    Two starts at once: the second meets the lock the first has just taken, before the first has
    marked it as fresh.
    """
    started = []

    def spawn(*cmd, pass_fds=(), **_k):
        started.append((cmd, [os.dup(fd) for fd in pass_fds]))       # as the new process holds it
        return True
    real_spawn, real_utime = dg.spawn, dg.os.utime
    second = []

    def utime(fd, *a, **k):
        if not second:
            second.append(threading.Thread(target=dg.start_daemon, args=("quick", "two")))
            second[0].start()
            second[0].join(0.3)
        return real_utime(fd, *a, **k)
    lock = dg.RUN / "quick.lock"
    lock.touch()
    os.utime(lock, (1, 1))
    dg.spawn, dg.os.utime = spawn, utime
    try:
        dg.start_daemon("quick", "one")
        second[0].join(5)
        assert [c for c, _f in started] == [("one",)], started
        # a stray child of a dead one still holds the lock, hours later: a start isn't blocked, two
        # are one
        os.utime(lock, (1, 1))
        stray = started[0][1][0]
        started.clear()
        dg.start_daemon("quick", "three")
        dg.start_daemon("quick", "four")
        assert [c for c, _f in started] == [("three",)], started
        # and the stray ends before "three" has written its PID file: still two are one
        fcntl.flock(stray, fcntl.LOCK_UN)
        dg.start_daemon("quick", "five")
        assert [c for c, _f in started] == [("three",)], started
    finally:
        dg.spawn, dg.os.utime = real_spawn, real_utime


class Menus:
    """The resident menus' socket: each connection is answered by `reply`."""

    def __init__(self, reply) -> None:
        self.reply, self.asked = reply, 0
        self.path = str(dg.RUN / "menu.sock")
        self.s = socket.socket(socket.AF_UNIX)
        if os.path.exists(self.path):
            os.unlink(self.path)                          # the server's own to replace
        self.s.bind(self.path)
        self.s.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while True:
            try:
                c = self.s.accept()[0]
            except OSError:
                return
            self.asked += 1
            data = self.reply(self.asked, c)
            if data is not None:
                c.sendall(data)
            c.close()


def test_the_menus_keep_their_socket() -> None:
    real = dg.cmd_menus
    calls = []
    try:
        # one that is up, and drops the first caller (its card was being closed): asked again
        def reply(n, c):
            if n == 1:
                return None                               # closed with the question unread: a reset
            c.recv(4096)
            return json.dumps({"pick": 1}).encode() + b"\n"
        m = Menus(reply)
        dg.cmd_menus = lambda a: calls.append(a)          # they run: starting them does nothing
        assert dg.menu_ask({"op": "show"}) == {"pick": 1}
        assert os.path.exists(m.path), "a live menu's socket was removed"
        m.s.shutdown(socket.SHUT_RDWR)
        m.s.close()
        # one that ends as it has read the question, before it has answered: the new ones are asked
        m = Menus(lambda n, c: (c.recv(4096), None if n == 1 else b'{"pick": 2}\n')[1])
        assert dg.menu_ask({"op": "show"}) == {"pick": 2} and m.asked == 2
        m.s.shutdown(socket.SHUT_RDWR)
        m.s.close()
        # one that ends with its card up for a while (`digitalis menus stop`): closed, and not
        # started again
        calls.clear()
        m = Menus(lambda n, c: (c.recv(4096), time.sleep(1.1), None)[2])
        assert dg.menu_ask({"op": "show"}) == {} and m.asked == 1 and not calls
        m.s.shutdown(socket.SHUT_RDWR)
        m.s.close()
        # and the moment it was asked: stopped is stopped, however it ends (nothing said; or a
        # reset)
        for read in (4096, 0):
            m = Menus(lambda n, c, read=read: (read and c.recv(read), dg.stopped_mark("menu", True), None)[2])
            assert dg.menu_ask({"op": "show"}) == {} and m.asked == 1 and not calls, (read, calls)
            m.s.shutdown(socket.SHUT_RDWR)
            m.s.close()
            dg.stopped_mark("menu", False)
        # none: a dead one's socket is left behind, and the new one takes a moment to come up
        calls.clear()

        def start(a) -> None:
            calls.append(a)
            threading.Timer(0.2, lambda: Menus(lambda n, c: (c.recv(4096), b'{"pick": 0}\n')[1])).start()
        dg.cmd_menus = start
        assert dg.menu_ask({"op": "show"}) == {"pick": 0} and calls == [["start"]], calls
        # stopped between the key and our knock: stopped. Stopped long before: the key brings them
        # back
        real_time = dg.time
        for before in (False, True):
            calls.clear()
            (dg.RUN / "menu.sock").unlink(missing_ok=True)
            dg.stopped_mark("menu", before)

            def monotonic() -> float:
                if not calls:
                    dg.stopped_mark("menu", True)
                return time.monotonic()
            dg.time = type("t", (), {"monotonic": staticmethod(monotonic), "sleep": staticmethod(time.sleep)})
            dg.cmd_menus = lambda a: (dg.stopped_mark("menu", False), start(a))
            try:
                assert dg.menu_ask({"op": "show"}) == ({"pick": 0} if before else {}) and len(calls) == before, (before, calls)
            finally:
                dg.time = real_time
                dg.stopped_mark("menu", False)
    finally:
        dg.cmd_menus = real


def test_menus_that_cannot_start_say_why() -> None:
    """The traceback of an import that fails is in menu.log, and a restart doesn't wipe it."""
    fake = root / "fake"
    (fake / "widgets" / "menu").mkdir(parents=True)
    (fake / "widgets" / "common").symlink_to(dg.REPO / "widgets" / "common")
    log, code = dg.RUN / "menu.log", "import sys; from digitalis.menus import cmd_menus; cmd_menus(sys.argv[1:])"
    env = {**os.environ, "DIGITALIS_REPO": str(fake), "PYTHONPATH": str(dg.REPO / "lib")}
    for want, error in (("start", "first"), ("restart", "second")):
        (fake / "widgets" / "menu" / "menu.py").write_text(f"raise RuntimeError({error!r})\n")
        subprocess.run([sys.executable, "-c", code, want], env=env, check=True, timeout=20)
        end = time.monotonic() + 10
        while f"RuntimeError: {error}" not in (log.read_text() if log.exists() else "") and time.monotonic() < end:
            time.sleep(0.01)
        assert log.exists() and f"RuntimeError: {error}" in log.read_text(), want
    assert "RuntimeError: first" in log.read_text(), "the restart wiped the first one's log"


def test_models_menu_without_an_answer() -> None:
    """Ollama lists its models but is too busy to say which are loaded. That isn't "none"."""
    nouns = []                    # the search counts its models, and not "Unload"
    shown, real, asked = [], (dg.menu_pick, dg.ollama_get), {"tags": {"models": [{"name": "qwen"}]}}

    def get(what, **_k):
        if what not in asked:
            raise TimeoutError
        return asked[what]
    dg.menu_pick, dg.ollama_get = lambda *_a, **k: shown.append(k["status"]) or nouns.append(k["noun"][0]), get
    try:
        for ps in (None, {"models": []}, {"models": [{"name": "qwen"}]}):
            if ps:
                asked["ps"] = ps
            dg.cmd_llm([])
    finally:
        dg.menu_pick, dg.ollama_get = real
    assert shown == ["Ollama didn't say what's in memory", "Nothing in memory", "1 in memory"], shown
    assert set(nouns) == {"model"}, nouns


def test_a_program_still_starting_is_not_signalled() -> None:
    """A mode switch's "read your colours again" ended a terminal that had no handler for it yet.

    One that handles the signal gets it, and so does one that blocks it to read it from a descriptor
    (kitty).
    """
    say = "print(1, flush=True); "
    ways = {"starting": say + "time.sleep(30)",
            "handles": "signal.signal(signal.SIGUSR1, lambda *_: os._exit(7)); " + say + "time.sleep(30)",
            "blocks": "signal.pthread_sigmask(signal.SIG_BLOCK, [signal.SIGUSR1]); " + say
                      + "[time.sleep(0.01) for _ in iter(signal.sigpending, {signal.SIGUSR1})]; os._exit(7)"}
    procs = {k: subprocess.Popen([sys.executable, "-c", "import os, signal, time; " + code], stdout=subprocess.PIPE)
             for k, code in ways.items()}
    try:
        for p in procs.values():
            p.stdout.readline()
        dg.signal_pids([p.pid for p in procs.values()], signal.SIGUSR1)
        assert procs["handles"].wait(5) == procs["blocks"].wait(5) == 7
        assert procs["starting"].poll() is None, "ended by a nudge"
        dg.signal_pids([procs["starting"].pid], signal.SIGTERM)          # any other signal goes to all
        assert procs["starting"].wait(5) == -signal.SIGTERM
    finally:
        for p in procs.values():
            p.kill()


def test_stop_proc() -> None:
    p = subprocess.Popen([SLEEP, "30"])
    threading.Thread(target=p.wait, daemon=True).start()
    t0 = time.monotonic()
    assert dg.stop_proc(p.pid) and time.monotonic() - t0 < 1
    q = subprocess.Popen([sys.executable, "-c", "import signal,time; signal.signal(15, signal.SIG_IGN); print(1, flush=True); time.sleep(30)"],
                         stdout=subprocess.PIPE)
    q.stdout.readline()
    threading.Thread(target=q.wait, daemon=True).start()
    assert dg.stop_proc(q.pid, 0.2, kill=False) is False
    assert dg.stop_proc(q.pid, 0.2) is True
    assert dg.catches(os.getpid(), signal.SIGINT) and not dg.catches(os.getpid(), signal.SIGUSR2)


run(dict(globals()))
