# long, covers: lib/digitalis/lock.py lib/digitalis/guard.py config/hypr/scripts/
"""`digitalis lock` and `digitalis sleep`: a lock comes up whatever fails.

Only then the machine sleeps. The lock screens are stand-ins that write down that they ran. Nothing
locks here.
"""
from __future__ import annotations

import contextlib
import fcntl
import io
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import types

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
RAN = root / "ran"
LOCKED = root / "locked"
FAKE = root / "locker.py"
FAKE.write_text(f"""import os, sys, time, pathlib
ran, locked = pathlib.Path({str(RAN)!r}), pathlib.Path({str(LOCKED)!r})
ready = int(sys.argv.pop(sys.argv.index("--ready") + 1))
sys.argv.remove("--ready")
with open(ran, "a") as f:
    f.write("lock.py " + " ".join(sys.argv[1:]) + "\\n")
do = os.environ["FAKE_PLAIN" if "--plain" in sys.argv else "FAKE_DO"]
if do == "hang":
    time.sleep(60)
if do == "die-locked" and not (ran.parent / "died").exists():
    (ran.parent / "died").touch()
    locked.touch()
    os._exit(1)
if do == "broken":
    os._exit(2)
if do == "late":
    time.sleep(0.9)
if do == "refused":
    os._exit(3)
locked.touch()
os.write(ready, b"1")
if do == "hang-opened":
    locked.unlink()
if do.startswith("hang-"):
    time.sleep(60)
for _ in range(20 if do == "slow" else 3):
    time.sleep(0.1)
    os.write(ready, b"1")
locked.unlink()
""")
HYPRLOCK = root / "bin" / "hyprlock"
OURS, PLAIN, LAST = "lock.py ", "lock.py --plain", f"hyprlock {dg.HYPRLOCK_CONF}"


def hyprlock(rc: int) -> None:
    HYPRLOCK.write_text(f"#!/bin/sh\necho hyprlock $2 >> {RAN}\nexit {rc}\n")
    HYPRLOCK.chmod(0o755)


def own_named(name: str) -> dict[str, list[int]]:
    """Return dg.pids_named only for what this test has started.

    The user's own hyprlock isn't touched.
    """
    kids = [p for t in os.listdir("/proc/self/task") for p in open(f"/proc/self/task/{t}/children").read().split()]
    return {name: [int(p) for p in kids if open(f"/proc/{p}/comm").read().strip() == name]}


@contextlib.contextmanager
def world(do: str = "unlock", plain: str = "unlock", **names):
    for f in (RAN, LOCKED, root / "died"):
        f.unlink(missing_ok=True)
    os.environ["FAKE_DO"], os.environ["FAKE_PLAIN"] = do, plain
    hyprlock(1)
    names = {"LOCKER": [sys.executable, str(FAKE)], "LOCK_UP_S": 0.6, "LOCK_TRY_S": 0.6, "LOCK_AGAIN_S": 0.05, "LOCK_OUT_S": 0.05, "LOCK_BEAT_S": 0.4,
             "outside": lambda: False, "session_locked": LOCKED.exists, "pids_named": own_named, "lock_art_args": lambda: [], **names}
    real = {k: getattr(dg, k) for k in names}
    for k, v in names.items():
        setattr(dg, k, v)
    dg.notes.clear()
    dg.spawned.clear()
    try:
        with contextlib.redirect_stderr(io.StringIO()):
            yield
    finally:
        for k, v in real.items():
            setattr(dg, k, v)
        for f in dg._held:                         # each lock here is a process of its own in real life
            f.close()
        dg._held.clear()


def lock() -> list[str]:
    """Lock, and return what ran. A lock that failed says so to the user and to whoever ran the command."""
    failed = False
    try:
        dg.cmd_lock([])
    except dg.Fail:
        failed = True
    assert failed == bool(dg.notes), (failed, dg.notes)
    return RAN.read_text().split("\n")[:-1] if RAN.exists() else []


def test_the_usual_lock() -> None:
    with world():
        assert lock() == ["lock.py "] and not dg.notes


def test_a_log_that_cannot_be_written() -> None:
    """It also locks with no room in the runtime folder, or with a lock.log of another user."""
    def full(*_a, **_k):
        raise OSError(28, "No space left on device")
    with world(write_atomic=full):
        assert lock() == ["lock.py "]
    log = dg.RUN / "lock.log"
    log.unlink(missing_ok=True)
    log.mkdir()                                     # can't be opened, whoever asks
    try:
        with world():
            assert lock() == ["lock.py "]
        with world("broken", "broken"):
            hyprlock(0)
            assert lock() == [OURS, PLAIN, LAST]
    finally:
        log.rmdir()
    if os.path.exists("/dev/full"):
        log.symlink_to("/dev/full")                 # opens, and refuses every write
        try:
            with world("broken", "broken"):
                hyprlock(0)
                assert len(lock()) == 3
        finally:
            log.unlink()


def test_nothing_about_the_look_can_stop_it() -> None:
    def bad(*_a):
        raise TypeError("no GPU here")
    with world(widget_env=bad):
        assert lock() == ["lock.py "]


def test_a_locker_that_hangs_is_replaced() -> None:
    with world("hang"):
        t0 = time.monotonic()
        assert lock() == [OURS, PLAIN]
        assert time.monotonic() - t0 < 3
    with world(session_locked=lambda: None):         # Hyprland can't say: our lock screen says so itself
        assert lock() == ["lock.py "]


def test_the_last_resort() -> None:
    """hyprlock starts once both lock screens of the desktop have failed.

    If it doesn't come up, it is ended. If it is up, it stays for as long as it takes, whoever puts
    the machine to sleep meanwhile. After it, the desktop's own are tried again.
    """
    with world("broken", "broken"):
        HYPRLOCK.write_text(f"#!/bin/sh\necho hyprlock $2 >> {RAN}\nexec /bin/sleep 60\n")
        assert lock() == [OURS, PLAIN, LAST] and dg.notes == ["The screen is not locked"]
    for fails in (False, True):
        with world("broken", "broken"), dg.sleeping.hold(shared=True):
            HYPRLOCK.write_text(f"#!/bin/sh\necho hyprlock $2 >> {RAN}\n: > {LOCKED}\n"
                                f"[ $(/usr/bin/grep -c hyprlock {RAN}) = 1 ] && /bin/sleep 1.5 && {'exit 1' if fails else ':'}\n/usr/bin/rm -f {LOCKED}\n")
            assert lock() == [OURS, PLAIN, LAST] * (1 + fails) and not dg.notes      # 1.5 s: longer than LOCK_TRY_S


def test_a_locker_that_hangs_once_it_is_up() -> None:
    """Its main loop stands still: nobody can type in it.

    One that is only slow to be done isn't ended, nor one that is silent with a Hyprland that is
    too: it may be waiting for it.
    """
    with world("hang-locked"):
        t0 = time.monotonic()
        assert lock() == [OURS, PLAIN] and 0.8 < time.monotonic() - t0 < 3
    with world("hang-opened"):                       # it hangs as it has just opened: nothing is locked again
        assert lock() == ["lock.py "] and not dg.notes
    with world("slow"):
        assert lock() == ["lock.py "]
    silent = time.monotonic() + 2
    with world("hang-locked", session_locked=lambda: LOCKED.exists() if time.monotonic() > silent else None):
        assert len(lock()) == 2 and time.monotonic() > silent + 0.4


def test_refused_is_not_yet_locked() -> None:
    """A lock screen that says the lock is taken can be wrong.

    Its library says so for any failure. With nothing locked, or only a dead one's lock, the next
    lock screen is tried. A living one of another program stays.
    """
    with world("refused", "refused"):
        assert lock() == [OURS, PLAIN, LAST]
        assert dg.notes == ["The screen is not locked"]
    with world("refused"):
        LOCKED.touch()
        assert lock() == [OURS, PLAIN]
    asked = []

    def theirs():                                    # locked by another just as ours starts, open a moment later
        asked.append(1)
        return 2 < len(asked) < 8
    with world("refused", session_locked=theirs):
        assert set(lock()) == {"lock.py "} and not dg.notes


def hold_as(*cmd: str) -> subprocess.Popen:
    """A `digitalis CMD` that has the lock of those who see the machine to sleep."""
    script = root / "digitalis"
    script.write_text("import sys, time; sys.path.insert(0, %r); from common import sleeping; f = sleeping.hold(shared=True); "
                      "print(1, flush=True); time.sleep(60)" % str(dg.REPO / "widgets"))
    p = subprocess.Popen([sys.executable, str(script), *cmd], stdout=subprocess.PIPE)
    p.stdout.readline()
    return p


def test_one_that_is_stopped_is_ended() -> None:
    """A lock screen that is stopped while it holds the lock is ended.

    No password would open the session. That takes two looks that find it stopped. One that runs is
    never ended, nor any other program, stopped or not.
    """
    held = [hold_as(*cmd) for cmd in (("sleep",), ("idle", "watch"), ("idle", "apply"), ("sleep", "x"))]
    sleep, watch, *others = held
    seen = None

    def look() -> None:
        nonlocal seen
        seen = dg.sleeping.retire(seen, dg.sleeping.holders())
        time.sleep(0.05)
    try:
        for p in others:
            os.kill(p.pid, signal.SIGSTOP)
        time.sleep(0.05)
        assert dg.sleeping.holders() == {p.pid for p in held}
        for _ in range(4):
            look()
        assert seen is None and not any(p.poll() for p in held)
        for p in (sleep, watch):
            os.kill(p.pid, signal.SIGSTOP)
            time.sleep(0.05)
            look()
            assert seen and p.poll() is None
            os.kill(p.pid, signal.SIGCONT)           # it runs again
            time.sleep(0.05)
            look()
            assert seen is None and p.poll() is None
            os.kill(p.pid, signal.SIGSTOP)
            time.sleep(0.05)
            look()
            look()
            assert p.wait(5) == -9 and seen is None
        assert not any(p.poll() for p in others)
    finally:
        for p in held:
            p.kill()
            p.wait()


def test_a_recording_ends_as_the_lock_begins() -> None:
    """Whichever lock screen comes up, and whether the capture overlay listens or not."""
    sock = dg.RUN / "snap.sock"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.bind(str(sock))
        s.listen(1)
        with world("broken"):
            assert len(lock()) == 2
            assert s.accept()[0].recv(99) == b"stop"
            s.setblocking(False)
            for _ in range(5):                       # it hangs, and its queue is full
                dg.end_recording()
    sock.unlink()


def test_a_beat_that_comes_as_hyprland_is_asked() -> None:
    """A lock screen that stood still for as long as it may, and is back, stays.

    It is back while Hyprland answers. Nor is it ended for not coming up while Hyprland doesn't
    answer at all.
    """
    def slow() -> bool:
        time.sleep(0.5)
        return LOCKED.exists()
    with world("late", LOCK_UP_S=0.8, session_locked=slow):      # up after 0.9 s
        assert lock() == ["lock.py "]
    silent = time.monotonic() + 1.0
    with world("late", LOCK_UP_S=0.2, session_locked=lambda: LOCKED.exists() if time.monotonic() > silent else None):
        assert lock() == ["lock.py "]


def test_none_outlives_the_lock() -> None:
    """A lock screen whose `digitalis lock` was killed is ended by the next one, once its own is up.

    It also ends what it finds when the session is open. Before that it leaves it, because it can be
    the only one.
    """
    def left() -> subprocess.Popen:
        return subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    for do, plain, ends in (("unlock", "unlock", True), ("broken", "unlock", True), ("hang", "broken", False)):
        p = left()
        seen = []
        with world(do, plain, script_pids=lambda *_a, p=p, seen=seen: seen.append(LOCKED.exists()) or [p.pid] * (p.poll() is None)):
            if not ends:                             # the old one kept it locked, and hyprlock opens it
                LOCKED.touch()
                HYPRLOCK.write_text(f"#!/bin/sh\necho hyprlock $2 >> {RAN}\n/usr/bin/kill -0 {p.pid} && echo there >> {RAN}\n/usr/bin/rm -f {LOCKED}\n")
            ran = lock()
        assert p.wait(5) == -9 and seen[-1] is False, (do, seen)
        assert ends or ran[-1] == "there", ran


def test_the_keys_come_back() -> None:
    """The keys that Super+L took are given back when the lock screen comes up, and when none does.

    No other submap is touched.
    """
    for submap, do, told in (("locking", "unlock", True), ("locking", "broken", True), ("modal", "unlock", False)):
        said, now = [], [submap]

        def ipc(command: str, said=said, now=now) -> str:
            if command == "submap":
                return now[0] + "\n"
            if "submap reset" in command:
                now[0] = "default"
                said.append(LOCKED.exists())
            return "ok"
        with world(do, do, hypr_ipc=ipc):
            lock()
        assert said == [do == "unlock"] * told, (submap, do, said)


def test_who_draws_until_it_is_up() -> None:
    """Hyprland's picture for a missing lock screen is set each time.

    It shows the desktop until a new lock has drawn, and its own picture while one replaces another.
    A killed `digitalis lock` can leave the other setting, and the next Super+L would flash that
    picture.
    """
    for locked, ms in ((False, 1000), (True, 0)):
        said = []
        with world(hypr_ipc=lambda command, said=said: said.append((command, RAN.exists())) or ""):
            if locked:
                LOCKED.touch()
            lock()
        assert said[not locked] == (f"keyword misc:lockdead_screen_delay {ms}", False), said       # the guard for the keys is before it
        assert ("keyword misc:lockdead_screen_delay 1000", True) in said, said


def test_never_locked_out() -> None:
    """If the lock screen dies with the session locked, another is tried until one works.

    test_lock_model.py tries every order of what can go wrong.
    """
    with world("die-locked", "broken"):
        assert lock() == [OURS, PLAIN, LAST, OURS] and not dg.notes
    with world("die-locked", "broken", session_locked=lambda: None, in_hyprland=lambda: True, hypr_alive=lambda: False):
        assert len(lock()) == 3                      # it has gone: so has the session
    with world("broken", "broken"):                 # no lock works: it says so and doesn't try for ever
        assert len(lock()) == 3 and dg.notes == ["The screen is not locked"]


def test_asked_to_lock_as_it_is_opened() -> None:
    """hypridle asks for a lock before a sleep, just as a password opens the session.

    The lock before it is ending, and the session is locked again. One that stays is enough.
    """
    with world():
        old = threading.Timer(0.3, lambda: (LOCKED.unlink(), opening.close(), first.close()))
        LOCKED.touch()
        opening, first = dg.sleeping.hold(), open(dg.RUN / "lock.lock", "a")
        fcntl.flock(first, fcntl.LOCK_EX)
        old.start()
        assert lock() == ["lock.py "]
    with world():
        LOCKED.touch()
        with open(dg.RUN / "lock.lock", "a") as first:
            fcntl.flock(first, fcntl.LOCK_EX)
            assert lock() == []


def test_the_desktop_never_asks_itself() -> None:
    """outside() can be wrong in the session. Then each lock would ask Hyprland for another one, without end."""
    os.environ["WAYLAND_DISPLAY"] = "wayland-test"
    try:
        with world(outside=lambda: True, in_hyprland=lambda: True, hypr_alive=lambda: True, in_the_desktop=lambda _w: 1 / 0):
            assert lock() == ["lock.py "]
    finally:
        del os.environ["WAYLAND_DISPLAY"]


def test_a_stopped_one_is_no_lock_for_good() -> None:
    """A `digitalis lock` that is stopped in the open session has its lock, and shows no lock screen."""
    script = root / "digitalis"
    script.write_text("import fcntl, sys, time; f = open(%r, 'a'); fcntl.flock(f, fcntl.LOCK_EX); print(1, flush=True); time.sleep(60)" % str(dg.RUN / "lock.lock"))
    with world(LOCK_STALE_S=0.1), subprocess.Popen([sys.executable, str(script), "lock"], stdout=subprocess.PIPE) as p:
        p.stdout.readline()
        (dg.RUN / "lock.pid").write_text(str(p.pid))
        os.kill(p.pid, signal.SIGSTOP)
        try:
            assert lock() == ["lock.py "] and p.wait(5) == -9
        finally:
            p.kill()


def test_pictures_never_hold_it_up() -> None:
    """No pictures are drawn yet.

    The lock comes up plain, or with another set, while they are drawn.
    """
    def slow(*_a, **_k):
        raise AssertionError("the lock waited for its pictures")
    real, dg.lock_build = dg.lock_build, slow
    try:
        dg.spawned.clear()
        with contextlib.redirect_stderr(io.StringIO()) as err:
            assert dg.lock_art_args() == [] and "waited" not in err.getvalue()
        assert [c[-2:] for c in dg.spawned] == [("lockart", "build")]
        other = dg.LOCK_DIR / "0123456789abcdef"
        other.mkdir(parents=True)
        for f in dg.LOCK_FILES:
            (other / f).write_text("x")
        assert dg.lock_art_args() == ["--art", str(other)]
    finally:
        dg.lock_build = real


def test_pictures_are_drawn_for_the_new_mode() -> None:
    """The drawing starts by reading which mode is on.

    Started before a switch had saved it, it found the old mode's pictures there and drew nothing:
    the next lock was in another mode's colours, under that mode's name.
    """
    real, seen = dg.spawn, []

    def spawn(*cmd, **_k):
        if cmd[-2:] == ("lockart", "build"):
            seen.append(dg.load_state()["mode"])
        return True
    dg.spawn = spawn
    was = dg.load_state()["mode"]
    try:
        for mode in ("purple", was):
            with dg.theme_lock():
                dg.apply_mode(mode, hypr=False)
        assert seen == ["purple", was], seen
    finally:
        dg.spawn = real


def test_sleep_waits_for_the_lock() -> None:
    SLEPT = root / "slept"

    def systemctl(rc: int = 0) -> None:
        SLEPT.unlink(missing_ok=True)
        f = root / "bin" / "systemctl"
        f.write_text(f"#!/bin/sh\n[ -e {LOCKED} ] && l=locked || l=open\n"
                     f"/usr/bin/flock -n {dg.RUN}/opening.lock true && l=$l-free\necho $1 $l >> {SLEPT}\n"
                     f"[ {rc} = 0 ] || echo Operation inhibited >&2\nexit {rc}\n")
        f.chmod(0o755)

    def again() -> None:                            # each is a process of its own
        dg._held.pop().close()

    def refused(why: str) -> None:
        try:
            dg.cmd_sleep([])
        except dg.Fail as e:
            assert why in str(e) and dg.notes, (e, dg.notes)
            return
        raise AssertionError("it did not say so")
    systemctl()
    asked = []
    with world(spawn=lambda *c, **k: (asked.append(c[-1]), LOCKED.touch())):
        dg.cmd_sleep([])
        assert asked == ["lock"] and SLEPT.read_text() == "suspend locked\n", (asked, SLEPT.read_text())
        again()
        dg.cmd_sleep([])                            # locked already: no second lock screen
        assert asked == ["lock"] and SLEPT.read_text() == "suspend locked\n" * 2
    systemctl()
    with world(spawn=lambda *c, **k: None, SLEEP_LOCK_S=0.3):       # no lock came up: it stays awake, and says so
        refused("hadn't said that the screen was locked")
        assert not SLEPT.exists()
    with world(spawn=lambda *c, **k: None, SLEEP_LOCK_S=0.3, session_locked=lambda: None):    # nobody can say: as well
        refused("hadn't said that the screen was locked")
        assert not SLEPT.exists()
    with world(session_locked=lambda: True), dg.sleeping.hold():    # a password opens it, and never gets done
        dg.SLEEP_HOLD_S, was = 0.1, dg.SLEEP_HOLD_S
        dg.cmd_sleep([])
        dg.SLEEP_HOLD_S = was
        assert not SLEPT.exists()
    with world(session_locked=lambda: True), open(dg.RUN / "sleep.lock", "a") as other:    # another one is at it
        fcntl.flock(other, fcntl.LOCK_EX)
        dg.cmd_sleep([])
        assert not SLEPT.exists()
    real, said = dg.sleeping.slept, [0.0, 30.0]
    dg.sleeping.slept = lambda: said.pop(0)          # another `digitalis sleep` had it until the machine woke up
    with world(session_locked=lambda: True):
        dg.cmd_sleep([])
        assert not SLEPT.exists()
    dg.sleeping.slept = real
    hold = dg.sleeping.hold
    dg.sleeping.hold = lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "No space left on device"))
    with world(session_locked=lambda: True):
        refused("No space left")
        assert not SLEPT.exists()
    dg.sleeping.hold = hold
    systemctl(1)
    with world(session_locked=lambda: True):
        refused("Operation inhibited")


def test_a_lock_with_nobody_at_it() -> None:
    """`digitalis lock` and its lock screen both killed: the watch puts another up.

    Not while either is there, hyprlock is, or nothing is locked (or nobody can say).
    """
    def full(*_a):
        raise OSError(28, "No space left on device")
    names = ("running_pid", "session_locked", "pids_named", "script_pids", "spawn")
    real = {n: getattr(dg, n) for n in names}
    started, w = [], types.SimpleNamespace(stopped=None)
    try:
        for sup, locked, hyprlock, screen, want in ((None, True, [], [], 1), (7, True, [], [], 0), (None, True, [7], [], 0),
                                                    (None, True, [], [7], 0), (None, False, [], [], 0), (None, None, [], [], 0)):
            dg.running_pid = lambda name, sup=sup: sup
            dg.session_locked = lambda locked=locked: locked
            dg.pids_named = lambda *n, hyprlock=hyprlock: {x: hyprlock for x in n}
            dg.script_pids = lambda name, arg, screen=screen: screen
            dg.spawn = lambda *cmd, **_k: started.append(cmd[2:])
            started.clear()
            # nor does it matter that idle.log takes no line
            with contextlib.redirect_stderr(types.SimpleNamespace(write=full, flush=full)):
                dg.keep_lock(w)
            assert started == [("lock",)] * want, (sup, locked, hyprlock, screen, started)
        # `digitalis lock` is there, but stopped: it makes way, once nothing else has a field to
        # type in
        p = hold_as("lock")
        dg.running_pid = lambda _n: p.pid if p.poll() is None else None
        dg.session_locked = lambda: True
        dg.keep_lock(w)
        dg.keep_lock(w)
        assert p.poll() is None and w.stopped is None, "ended one that runs"
        os.kill(p.pid, signal.SIGSTOP)
        for screens in ([7], [], [7], []):           # seen twice in a row, that is
            dg.script_pids = lambda _n, _a, screens=screens: screens
            dg.keep_lock(w)
            time.sleep(0.05)
            assert p.poll() is None and not started
        dg.keep_lock(w)
        assert p.wait(5) == -9
        with contextlib.redirect_stderr(io.StringIO()):
            dg.keep_lock(w)
        assert started == [("lock",)]
    finally:
        for n, v in real.items():
            setattr(dg, n, v)


def test_sleep_wants_the_compositors_word() -> None:
    """logind's hint, left set by an earlier lock, says nothing about now."""
    busctl = root / "bin" / "busctl"
    busctl.write_text("#!/bin/sh\necho b true\n")
    busctl.chmod(0o755)
    try:
        assert dg.session_locked() is None
    finally:
        busctl.unlink()


def test_the_power_menu_does_it_itself() -> None:
    """Lock and Sleep don't rest on hypridle being there to hear logind."""
    rows = {r["label"]: r["do"] for r in dg.menu_power()["rows"]}
    assert [(kind, os.path.basename(cmd)) for kind, cmd in rows["Lock"]] == [("spawn", "lock.sh")] and rows["Sleep"] == [["digitalis", "sleep"]], rows


run(dict(globals()))
