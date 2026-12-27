# long, covers: lib/digitalis/watch.py lib/digitalis/services.py
"""The session's watch (`digitalis idle watch`) and what it keeps running.

Records replace everything that it starts: no process is started or signalled.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
import types

from _sandbox import digitalis, patched, run, sandbox, unreadable

SLEEP = shutil.which("sleep")
root = sandbox()
dg = digitalis()


def quiet(fn, *a):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        fn(*a)
    return out.getvalue()


def test_two_idle_settings_at_once_leave_one_hypridle() -> None:
    """Two fast clicks in the POWER panel leave one hypridle and one watch.

    Each `idle` stops and starts both. If they overlap, two hypridles would dim, lock and sleep
    twice.
    """
    table: dict[int, str] = {}
    n = iter(range(100, 1000))
    guard = threading.Lock()
    real = dg.spawn, dg.pids_of, dg.running_pid, dg.stop_proc

    def spawn(*cmd, **_k):
        time.sleep(0.01)
        with guard:
            table[next(n)] = "hypridle" if cmd[0] == "hypridle" else "idle"
        return True

    def stop(pid, *_a, **_k):
        time.sleep(0.03)                  # it takes a moment to go
        with guard:
            table.pop(pid, None)
        return True

    def alive(name):
        with guard:
            return [p for p, x in table.items() if x == name]
    dg.spawn, dg.stop_proc = spawn, stop
    dg.pids_of = alive
    dg.running_pid = lambda name: next(iter(alive(name)), None)
    try:
        quiet(dg.cmd_idle, ["apply"])
        ts = [threading.Thread(target=dg.cmd_idle, args=(["lock", w],)) for w in ("2m", "10m", "30m")]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        assert sorted(table.values()) == ["hypridle", "idle"], table
        want = dg.IDLE_LOCK[dg.idle_settings()["lock"]]
        assert f"timeout = {want}\n" in dg.IDLE_CONF.read_text().replace(" " * 2, " "), (want, dg.IDLE_CONF.read_text())
    finally:
        dg.spawn, dg.pids_of, dg.running_pid, dg.stop_proc = real


def test_no_failed_read_turns_the_idle_lock_off() -> None:
    """A state.json that can't be read as the watch starts must not turn the idle lock off.

    The setting is "Like on battery", on the charger. The default is to stay awake, and with it
    nothing would lock until the next login.
    """
    ac = lambda v: json.dumps({"idle": {"ac": v}})  # noqa: E731
    dg.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    now = (60, "Charging")
    with patched(READ_AGAIN_S=0.1, on_ac=lambda: True, hw=lambda: type("hw", (), {"batteries": staticmethod(lambda: ["BAT"]), "battery": staticmethod(lambda: now)})):
        for bad in ("unreadable", "not JSON"):
            for said, held in (("same", False), ("awake", True)):
                Proc.made.clear()
                w = dg.Watch(lambda what, why: Proc(what))
                dg.STATE_FILE.write_text(ac(said) if bad == "unreadable" else ac(said)[:-1])
                with unreadable(dg.STATE_FILE) if bad == "unreadable" else contextlib.nullcontext():
                    assert dg.STATE_FILE.name in quiet(w.step, "charger", lambda w=w: dg.hold_awake(w))
                    assert not Proc.made, (bad, said)
                dg.STATE_FILE.write_text(ac(said))       # the next round finds it
                quiet(w.step, "charger", lambda w=w: dg.hold_awake(w))
                assert bool(Proc.made) == held, (bad, said)
        for now, held in (((60, "Discharging"), True), ((20, "Charging"), True), ((20, "Discharging"), False)):      # a weak charger
            dg.hold_awake(w)
            assert (w.hold is not None) == held, now
    dg.STATE_FILE.unlink()


def test_staying_awake_for_now() -> None:
    """`idle awake on` holds the idle steps off on battery and without one, until a lock or a login."""
    dg.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    locked = [None]
    for bats in (["BAT"], []):
        Proc.made.clear()
        with patched(on_ac=lambda bats=bats: not bats, running_pid=lambda _n: locked[0], tell=lambda *_a: True, spawn=lambda *_a, **_k: True,
                     hw=lambda bats=bats: type("hw", (), {"batteries": staticmethod(lambda: bats), "battery": staticmethod(lambda: None)})):
            w = dg.Watch(lambda what, why: Proc(what))

            def held(w=w) -> bool:
                w.ac_awake = None                        # as after the signal
                dg.hold_awake(w)
                return w.hold is not None
            assert not held()
            quiet(dg.cmd_idle, ["awake", "on"])
            assert held() and dg.idle_settings() == dg.IDLE_DEFAULT
            locked[0] = 1
            assert not held(), "the lock screen's own time to turn the screen off"
            locked[0] = None
            assert held()
            quiet(dg.cmd_idle, ["awake", "off"])
            assert not held()
    dg.STATE_FILE.unlink()


def test_hypridle_starts_whatever_cannot_be_read() -> None:
    """At login: with the timings there were, or the defaults, and never without hypridle.

    What was just set counts even when it can't be read back.
    """
    with patched(READ_AGAIN_S=0.1, spawn=lambda *a, **k: started.append(a[0]) or True):
        started: list = []
        quiet(dg.cmd_idle, ["lock", "10m"])
        ten = dg.IDLE_CONF.read_text()
        started.clear()
        with unreadable(dg.STATE_FILE):
            assert dg.STATE_FILE.name in quiet(dg.cmd_idle, ["apply"])
            assert dg.IDLE_CONF.read_text() == ten and started[0] == "hypridle" and len(started) == 2, started
            dg.IDLE_CONF.unlink()
            quiet(dg.cmd_idle, ["apply"])
            assert "timeout = 300" in dg.IDLE_CONF.read_text().replace("  ", " ")
        real = dg.idle_settings

        def lost(sure=False):
            raise dg.Unread("gone")
        with patched(idle_settings=lost):
            quiet(dg.cmd_idle, ["lock", "2m"])
        assert "timeout = 120" in dg.IDLE_CONF.read_text().replace("  ", " ") and real()["lock"] == "2m"
        started.clear()
        with unreadable(dg.REPO / "config" / "hypr" / "hypridle.conf"), contextlib.suppress(dg.Fail):
            quiet(dg.cmd_idle, ["apply"])
        assert started[:1] == ["hypridle"], started
    dg.STATE_FILE.unlink()


class Proc:
    """A helper the watch holds (systemd-inhibit): counted, never started."""
    made: list = []

    def __init__(self, what: str) -> None:
        self.what, self.dead = what, False
        Proc.made.append(self)

    def poll(self):
        return 0 if self.dead else None

    def kill(self) -> None:
        self.dead = True

    def wait(self) -> None:
        pass


def test_a_failing_step_does_not_stop_the_others() -> None:
    """One part of a round raises each time, such as a bad battery reading.

    The others still run, and the watch keeps the same two helpers, not two more each time.
    """
    Proc.made.clear()
    kept = []

    def broken(_warned):
        raise ValueError("not a number")
    with patched(in_hyprland=lambda: True, battery_warn=broken, on_ac=lambda: True, trim_hypr_log=lambda: None,
                 keep_residents=lambda *a: kept.append(1), drift_keep=lambda: None, games_watch=lambda: None,
                 hw=lambda: type("hw", (), {"batteries": staticmethod(lambda: ["BAT"]), "battery": staticmethod(lambda: (60, "Charging")), "on_ac": staticmethod(lambda: True)})):
        w = dg.Watch(lambda what, why: Proc(what), ac_awake=True)
        said = [quiet(dg.watch_round, w) for _ in range(5)]
    assert sorted(p.what for p in Proc.made) == ["handle-power-key", "idle"], [p.what for p in Proc.made]
    assert len(kept) == 5
    assert "battery: ValueError: not a number" in said[0] and not any(said[1:]), said      # told once


def test_the_idle_lock_goes_whatever_the_smear_does() -> None:
    """Unplugged, with no room to write Ghostty's file.

    The battery's timings apply all the same, and the file is written when that works again.
    """
    Proc.made.clear()
    ac, full, told, drivers, cards = [True], [False], [], [False], []

    def write() -> bool:
        if full[0]:
            raise OSError(28, "No space left on device")
        return True
    with patched(in_hyprland=lambda: False, battery_warn=lambda _w: None, on_ac=lambda: ac[0], trim_hypr_log=lambda: None,
                 write_ghostty_smear=write, signal_pids=lambda *_a: told.append(1), notify=lambda title, *_a, **_k: cards.append(title),
                 hw=lambda: type("hw", (), {"batteries": staticmethod(lambda: ["BAT"]), "battery": staticmethod(lambda: (60, "Charging")),
                                       "no_driver": staticmethod(lambda: drivers[0])})):
        w = dg.Watch(lambda what, why: Proc(what), ac_awake=True)
        quiet(dg.watch_round, w)
        assert w.hold and told == [1]
        ac[0], full[0] = False, True
        assert "No space" in quiet(dg.watch_round, w)
        assert w.hold is None and Proc.made[-1].dead
        full[0] = False
        quiet(dg.watch_round, w)
        quiet(dg.watch_round, w)
        assert told == [1, 1]
        drivers[0] = True                                # the wallpaper found out: said once
        quiet(dg.watch_round, w)
        ac[0] = True
        quiet(dg.watch_round, w)
        assert len(told) == 4 and cards == ["The graphics have no driver"], (told, cards)


def test_a_config_folder_the_kernel_had_no_watch_for() -> None:
    """The kernel had no watch for one folder.

    It is tried again, and the folders with a watch stay watched at every moment.
    """
    import ctypes
    import errno
    a, b = root / "a", root / "b"
    a.mkdir()
    b.mkdir()
    real, left, there = ctypes.CDLL, [1], set()

    class Libc:
        def __init__(self) -> None:
            self.c = real(None, use_errno=True)

        def inotify_init1(self, flags):
            return self.c.inotify_init1(flags)

        def inotify_add_watch(self, fd, folder, mask):
            if (fd, folder) not in there:        # one that is there is given again, whatever is left
                if left[0] <= 0:
                    ctypes.set_errno(errno.ENOSPC)
                    return -1
                left[0] -= 1
                there.add((fd, folder))
            return self.c.inotify_add_watch(fd, folder, mask)

        def inotify_rm_watch(self, fd, wd):
            return self.c.inotify_rm_watch(fd, wd)
    ctypes.CDLL = lambda *_a, **_k: Libc()
    try:
        with patched(HyprConfigWatch=type("W", (dg.HyprConfigWatch,), {"files": classmethod(lambda _c: {a / "x.conf", b / "y.conf"})})):
            w = dg.HyprConfigWatch()
            assert w.fd >= 0 and len(w.names) == 1 and w.short
            got = next(iter(w.names.values()))
            seen = a / "x.conf" if got == {b"x.conf"} else b / "y.conf"
            real_files, w.files = w.files, lambda: (seen.write_text("saved as it looks"), real_files())[1]
            fd = w.fd
            w.arm()                              # none to spare yet
            w.read()
            assert w.fd == fd and w.short and w.due, "a save was missed"
            w.files, w.due, left[0] = real_files, None, 9
            w.arm()
            assert len(w.names) == 2 and not w.short
            for f in (a / "x.conf", b / "y.conf"):
                w.due = None
                f.write_text("saved")
                w.read()
                assert w.due, f
            # one that the config names no more is let go, which is no reason to look again
            w.files, w.due = lambda: {a / "x.conf"}, None
            w.arm()
            (b / "y.conf").write_text("not ours now")
            w.read()
            assert len(w.names) == 1 and not w.due and not w.stale
            shutil.rmtree(a)                     # but one that goes is
            w.read()
            assert w.stale
            os.close(w.fd)
    finally:
        ctypes.CDLL = real


def test_a_file_the_config_has_only_just_named() -> None:
    """hyprland.conf names a new file, which is saved again right after Hyprland has read it."""
    conf, new = dg.CONF / "hypr" / "hyprland.conf", root / "elsewhere" / "mine.conf"
    for f in (conf, new):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
    reads = []

    def reload_(_c) -> str:
        reads.append(new.read_text())
        new.write_text("saved again")
        return ""
    with patched(hypr_ipc=reload_):
        w = dg.HyprConfigWatch()
        w.SETTLE = 0
        conf.write_text(f"source = {new}\n")
        w.read()
        w.fire()
        w.read()
        w.fire()
        os.close(w.fd)
    assert reads == ["", "saved again"], reads


def test_residents_come_back() -> None:
    clock, starts = [1000.0], []
    alive = {"wall": True, "zones": True, "thaw": False, "hypridle": False}
    wanted = {"thaw": False}

    def start(name):
        starts.append((name, clock[0]))
        if name == "wall":
            raise KeyError("driver")             # anything at all, not only what was thought of
    fake = type("t", (), {"monotonic": staticmethod(lambda: clock[0]), "strftime": staticmethod(time.strftime)})
    with patched(WATCHED=tuple(alive), resident_up=alive.get, service=start, resident_wanted=lambda n: wanted.get(n, True), time=fake):
        w = dg.Watch(lambda *_a: None, ac_awake=False)

        def rounds(seconds: float) -> list[str]:
            starts.clear()
            for _ in range(int(seconds / 30)):
                clock[0] += 30
                quiet(dg.keep_residents, w)
            return [n for n, _t in starts]
        # gone before the watch first looked: not at once (at login it is still starting), soon
        # after
        assert rounds(30) == [] and rounds(30) == ["hypridle"], starts
        alive["hypridle"] = True
        assert rounds(120) == []                 # thaw ends by itself where it isn't needed
        alive["wall"] = alive["zones"] = False
        assert rounds(30) == ["wall", "zones"], starts       # at once; the wallpaper's failure is its own
        alive["zones"] = True                    # it came back; the wallpaper dies each time it starts
        assert set(rounds(3600 * 3)) == {"wall"}
        at = [t for _n, t in starts]
        gaps = [b - a for a, b in zip(at, at[1:])]
        assert gaps == sorted(gaps) and gaps[0] >= 60 and gaps[-1] == gaps[-2] == 1800, gaps      # and never given up
        # up for a moment only is no recovery; up for good is, and its next death is a new one
        alive["wall"] = True
        rounds(30)
        alive["wall"] = False
        assert rounds(600) == []
        alive["wall"] = True
        rounds(120)
        alive["wall"] = False
        assert rounds(30) == ["wall"] and rounds(30) == []
        quiet(dg.retry_residents, w)             # the screens have changed: at once
        assert [n for n, _t in starts] == ["wall"], starts
        alive["wall"] = True                     # one stopped on purpose stays stopped
        rounds(120)
        alive["wall"] = False
        dg.stopped_mark("wall", True)
        assert rounds(3600) == []
        # one that ends while Hyprland doesn't say whether it is needed comes back with the answer, at once
        alive["thaw"], wanted["thaw"] = True, True
        rounds(120)
        alive["thaw"], wanted["thaw"] = False, None
        assert rounds(60) == []
        wanted["thaw"] = True
        assert rounds(30) == ["thaw"], starts
    dg.stopped_mark("wall", False)


def test_a_death_is_seen_at_once_and_written_down() -> None:
    """The watch's own loop, with a process of this test's as the overview: it ends, and is started again before the next
    look round. One that is back by itself within that second was restarted, and is left alone."""
    here = [subprocess.Popen([SLEEP, "60"], stdout=subprocess.DEVNULL)]
    others = [subprocess.Popen([SLEEP, "60"], stdout=subprocess.DEVNULL)]
    alive, starts, rounds = [True], [], []
    up = lambda procs: next((p.pid for p in procs if p.poll() is None), None)  # noqa: E731

    def start(name) -> None:
        starts.append((name, time.monotonic()))
        alive[0] = False
        os.kill(os.getpid(), signal.SIGUSR1)

    def look(w) -> None:
        rounds.append(1)
        if alive[0]:
            quiet(dg.keep_residents, w)
            assert len(w.ends.fds) == 2
            threading.Timer(0.2, lambda: (others[0].kill(), others.append(subprocess.Popen([SLEEP, "60"])))).start()
            threading.Timer(0.4, here[0].kill).start()
    dg.STARTS.unlink(missing_ok=True)
    t0 = time.monotonic()
    try:
        with patched(single_instance=lambda *_a, **_k: True, in_hyprland=lambda: True, hypr_alive=lambda: alive[0], watch_round=look,
                     HyprConfigWatch=lambda: None, DisplayWatch=lambda *_a: None, RouteWatch=lambda: None, Guard=lambda *_a: None, Unseen=lambda: None,
                     write_display_conf=lambda *_a, **_k: None, WATCHED=("overview", "hud"), RESIDENT_SETTLED=0.0, service=start,
                     resident_pid=lambda name: up(here if name == "overview" else others), resident_wanted=lambda _n: True):
            quiet(dg.idle_watch)
    finally:
        for p in here + others:
            p.kill()
            p.wait()
    assert [name for name, _t in starts] == ["overview"] and starts[0][1] - t0 < 5 and len(rounds) == 1, (starts, rounds)
    line, = map(json.loads, dg.STARTS.read_text().splitlines())
    assert line["name"] == "overview" and line["start"] == 1 and line["at"][:4].isdigit(), line


def test_the_deaths_written_down_stay_few() -> None:
    dg.STARTS.write_text("".join(f'{{"at": "2026-01-01T00:00:00+0000", "name": "wall", "start": {n}}}\n' for n in range(1200)))
    assert dg.STARTS.stat().st_size > dg.STARTS_MOST
    dg.record_start("hud", 1)
    lines = [json.loads(line) for line in dg.STARTS.read_text().splitlines()]
    assert dg.STARTS.stat().st_size < dg.STARTS_MOST and lines[-2]["start"] == 1199 and lines[-1]["name"] == "hud"
    dg.STARTS.unlink()


def test_one_guard_is_always_there() -> None:
    """The watch or hypridle runs at every moment of a change, because both lock before a sleep.

    The watch stays, and a signal makes it read new settings. `apply` starts a new watch once
    hypridle is back. The watch doesn't start a hypridle beside the one that is just starting.
    """
    alive, did, knows = {"idle": 7, "hypridle": 8}, [], [True]

    def stop(pid, *_a) -> None:
        name = next(k for k, v in alive.items() if v == pid)
        did.append(f"stop {name}")
        del alive[name]
        assert alive, "neither is there"
        dg.start_hypridle()                          # the watch finds none, just now

    def spawn(*cmd, **_k) -> bool:
        name = "hypridle" if cmd[0] == "hypridle" else "idle"
        did.append(name)
        alive[name] = 9
        return True
    with patched(stop_proc=stop, spawn=spawn, running_pid=alive.get, tell=lambda n, _s: did.append(f"tell {n}") or knows[0],
                 pids_of=lambda n: [alive[n]] if n in alive else []):
        for args, knows[0], want in ((["lock", "2m"], True, ["stop hypridle", "hypridle", "tell idle"]),
                                  (["lock", "5m"], False, ["stop hypridle", "hypridle", "tell idle", "stop idle", "idle"]),
                                  (["apply"], True, ["stop hypridle", "hypridle", "stop idle", "idle"])):
            did.clear()
            quiet(dg.cmd_idle, args)
            assert did == want, (args, did)
        del alive["hypridle"]
        did.clear()
        dg.start_hypridle()
        dg.start_hypridle()
        assert did == ["hypridle"], did


def test_new_settings_are_read_at_once() -> None:
    """A signal makes the watch read the settings in a round of its own, not after its 30 s.

    This also works in the middle of a round that has just read the old ones.
    """
    rounds, alive = [], [True]

    def look(w) -> None:
        rounds.append(w.ac_awake)
        if len(rounds) == 2:
            os.kill(os.getpid(), signal.SIGUSR1)
        w.ac_awake = True
    with patched(single_instance=lambda *_a, **_k: True, in_hyprland=lambda: False, hypr_alive=lambda: alive[0], watch_round=look):
        threading.Timer(0.3, os.kill, (os.getpid(), signal.SIGUSR1)).start()
        threading.Timer(0.6, lambda: (alive.clear(), alive.append(False), os.kill(os.getpid(), signal.SIGUSR1))).start()
        t0 = time.monotonic()
        dg.idle_watch()
        assert time.monotonic() - t0 < 5 and rounds == [None] * 3, rounds


def test_the_guards_hold_is_looked_after() -> None:
    """The watch's loop checks the guard's hold every other second, without a round for it."""
    rounds, looks, alive = [], [], [True]

    class Guard:
        hold = None

        def __init__(self, _tied, wake) -> None:
            self.wake = wake

        def run(self) -> None:
            time.sleep(0.3)
            self.hold = True
            self.wake()

        def free(self) -> None:
            looks.append(time.monotonic())
            if len(looks) == 2:
                self.hold = None
                alive[0] = False
                os.kill(os.getpid(), signal.SIGUSR1)
    with patched(single_instance=lambda *_a, **_k: True, in_hyprland=lambda: True, hypr_alive=lambda: alive[0], watch_round=rounds.append,
                 HyprConfigWatch=lambda: None, DisplayWatch=lambda *_a: None, write_display_conf=lambda *_a, **_k: None, Guard=Guard):
        t0 = time.monotonic()
        dg.idle_watch()
        assert len(looks) == 2 and looks[0] - t0 < 2 and looks[1] - looks[0] < 3 and len(rounds) == 1, (looks, rounds)


def test_what_is_wanted() -> None:
    with patched(hyprland_version=lambda: (0, 53, 3)), dg.state_change() as st:
        st["wall_on"], st["zones"] = False, False
    with patched(hyprland_version=lambda: (0, 53, 3)):
        assert not dg.resident_wanted("wall") and dg.resident_wanted("zones"), "zones runs without its drag zones too"
        assert dg.resident_wanted("thaw") and dg.resident_wanted("menu")
    with patched(hyprland_version=lambda: (0, 55, 0)):
        assert dg.resident_wanted("thaw") is False
    with patched(hyprland_version=lambda: None):             # no answer isn't a no
        assert dg.resident_wanted("thaw") is None
    with patched(kbd_present=lambda: True):
        assert not dg.resident_wanted("kbd")
        with dg.state_change() as st:
            st["kbd_on"] = True
        assert dg.resident_wanted("kbd")
    with patched(kbd_present=lambda: False):
        assert not dg.resident_wanted("kbd")
    with patched(READ_AGAIN_S=0.1), unreadable(dg.STATE_FILE), contextlib.suppress(dg.Unread):      # off, for all it knows
        raise AssertionError(dg.resident_wanted("wall"))
    dg.STATE_FILE.unlink()
    assert dg.resident_wanted("wall") and dg.resident_wanted("zones")


class Hypr:
    """Hyprland's two sockets, as far as the watch uses them."""

    def __init__(self) -> None:
        self.dir = root / "run" / "hypr" / "test"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.asked, self.clients, self.up = 0, [], True
        self.cmd, self.ev = (self.listen(n) for n in (".socket.sock", ".socket2.sock"))
        for s, fn in ((self.cmd, self.answer), (self.ev, self.clients.append)):
            threading.Thread(target=self.serve, args=(s, fn), daemon=True).start()

    def listen(self, name: str) -> socket.socket:
        s = socket.socket(socket.AF_UNIX)
        (self.dir / name).unlink(missing_ok=True)
        s.bind(str(self.dir / name))
        s.listen(16)
        return s

    def serve(self, s, fn) -> None:
        while True:
            try:
                fn(s.accept()[0])
            except OSError:
                return

    def answer(self, c) -> None:
        self.asked += 1
        with contextlib.suppress(OSError), c:            # hypr_alive only connects
            if c.recv(4096):
                c.sendall(b"[]")

    def close(self) -> None:
        for s in (self.cmd, self.ev, *self.clients):
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)
            s.close()
        for n in (".socket.sock", ".socket2.sock"):
            (self.dir / n).unlink(missing_ok=True)


def until(what, seconds: float = 3.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if what():
            return True
        time.sleep(0.01)
    return False


def test_the_watch_and_hyprlands_sockets() -> None:
    """The watch with Hyprland's sockets.

    An event (each title change is four) doesn't make it ask whether Hyprland still runs. Hyprland
    drops a client with 64 waiting events: from the next round it listens again, and looks at the
    screens then. Once they have been still, what they ended is started again. A config watch that
    couldn't start is also tried again. If Hyprland is gone, the watch ends.
    """
    os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "test"
    hypr, synced, armed, retried, trouble = Hypr(), [], [], [], []

    def script() -> None:
        try:
            assert until(lambda: hypr.clients and synced), "no first look at the screens"
            asked = hypr.asked
            for _ in range(20):
                hypr.clients[0].sendall(b"windowtitle>>1\nactivewindow>>x,y\n")
                time.sleep(0.005)
            assert hypr.asked - asked <= 2, f"asked {hypr.asked - asked} times whether it is there, for 20 events"
            for _ in range(5):                   # a cable with a bad contact
                hypr.clients[0].sendall(b"monitoraddedv2>>1,TV,x\n")
                time.sleep(0.02)
            assert until(lambda: len(synced) == 2), "a new screen was missed"
            assert until(lambda: retried), "what the screens ended stays away"
            assert len(retried) == 1, "started again while the screens still changed"
            hypr.clients[0].shutdown(socket.SHUT_RDWR)
            hypr.clients[0].close()
            assert until(lambda: len(hypr.clients) == 2), "deaf to the screens for good"
            assert until(lambda: len(synced) == 3), "what came meanwhile was missed"
            assert until(lambda: len(armed) > 2), "the config watch was never tried again"
        except AssertionError as e:
            trouble.append(e)
        finally:
            hypr.close()

    pipe = os.pipe()

    class NoInotify(dg.HyprConfigWatch):
        def arm(self) -> None:
            armed.append(1)                  # no handle; then one, with a folder still to watch
            self.fd, self.names, self.short = -1 if len(armed) == 1 else pipe[0], {}, len(armed) < 3
    old = signal.getsignal(signal.SIGTERM)
    try:
        with patched(watch_round=lambda _w: None, display_sync=lambda _before: synced.append(1), WATCH_POLL_S=0.2,
                     SCREENS_STILL=0.3, retry_residents=lambda _w: retried.append(1), HyprConfigWatch=NoInotify,
                     Pins=lambda: types.SimpleNamespace(run=lambda: None),
                     Unseen=lambda: types.SimpleNamespace(run=lambda: None, stop=lambda: None)):
            t = threading.Thread(target=script)
            t.start()
            t0 = time.monotonic()
            dg.idle_watch()
            t.join()
        assert not trouble, trouble[0]
        assert time.monotonic() - t0 < 6
    finally:
        signal.signal(signal.SIGTERM, old)
        os.environ.pop("HYPRLAND_INSTANCE_SIGNATURE", None)


def test_a_battery_that_no_longer_runs_down_is_called_what_it_is() -> None:
    said = []
    for status, title in (("Charging", "Charging"), ("Not charging", "Plugged in"), ("Full", "Battery full"), ("Unknown", "Battery")):
        dg.CARDS.clear()
        with patched(battery_now=lambda status=status: (18, status), notify=lambda t, b, **_k: said.append((t, b))):
            assert dg.battery_warn(20) is None
        assert said.pop() == (title, "18%") and not said


def test_a_game_whose_gamemode_died_gives_performance_mode_back() -> None:
    """Only GameMode's hook ends the mode that a game began. One begun by hand, or with GameMode there, stays."""
    for game, daemon, ends in ((True, [], True), (True, [7], False), (False, [], False)):
        did = []
        with patched(load_state=lambda game=game: {"perf": True, "perf_game": game}, pids_named=lambda n, d=daemon: {n: d},
                     spawn=lambda *cmd, did=did, **_k: did.append(cmd[-2:])):
            dg.lost_game()
        assert did == ([("perf", "game-end")] if ends else []), (game, daemon, did)


def test_a_loose_plug_makes_two_cards_and_not_ten() -> None:
    said, warned = [], None
    dg.CARDS.clear()
    for status in ("Discharging", "Charging") * 5:
        with patched(battery_now=lambda status=status: (9, status), notify=lambda t, _b, **_k: said.append(t)):
            warned = dg.battery_warn(warned)
    assert said == ["Battery at 9%", "Charging"], said
    dg.CARDS.clear()                                 # a minute later the truth is shown
    with patched(battery_now=lambda: (9, "Discharging"), notify=lambda t, _b, **_k: said.append(t)):
        dg.battery_warn(warned)
    assert said[2:] == ["Battery at 9%"], said


def test_a_full_disk_is_said_once() -> None:
    said, low = [], False
    for free, cards in ((400, 0), (9, 1), (8, 1), (12, 1), (400, 1), (5, 2)):      # GB of 1000
        disk = type("d", (), {"f_bavail": free * 10**6, "f_frsize": 1000, "f_blocks": 10**9})
        with patched(os=type("o", (), {"statvfs": staticmethod(lambda _p, disk=disk: disk)}), notify=lambda t, _b, **_k: said.append(t)):
            low = dg.disk_warn(low)
        assert len(said) == cards, (free, said)


def test_a_config_that_sources_itself_is_not_reloaded() -> None:
    conf, own = dg.CONF / "hypr" / "hyprland.conf", root / "elsewhere" / "own.conf"
    for f in (conf, own):
        f.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text(f"source = {own}\n")
    own.write_text("")
    reads, said = [], []
    with patched(hypr_ipc=lambda _c: reads.append(1) or "", notify=lambda t, *_a, **_k: said.append(t)):
        w = dg.HyprConfigWatch()
        w.SETTLE = 0
        for text in (f"source = {own}\n", "gaps_in = 1\n"):
            own.write_text(text)
            w.read()
            quiet(w.fire)
        os.close(w.fd)
    assert len(said) == 1 and len(reads) == 1, (said, reads)


run(dict(globals()))
