"""One of each program, whatever happens to its PID file (docs/develop/architecture.md#one-of-each).

The programs are stand-ins at the real paths, in a checkout of this test's: they take their lock and
write their PID file as the real ones do.
"""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time

from _sandbox import REPO, digitalis, run, sandbox

root = sandbox()
dg = digitalis()
doctor = sys.modules.get("digitalis.doctor") or __import__("digitalis.doctor").doctor
proc = sys.modules["digitalis.proc"]
dg.RUN.mkdir(parents=True, exist_ok=True)
dg.LOCK_FREE_S = 0.1            # nothing here is about to end
BWRAP = "/usr/bin/bwrap"
STAND_IN = f"""import sys, time
sys.path.insert(0, {str(REPO / "widgets")!r})
from common import runfiles
if "--render" not in sys.argv:
    runfiles.write_pid("NAME")
print("up", flush=True)
time.sleep(60)
"""
for name in ("wall", "hud"):
    script = root / f"widgets/{name}/{name}.py"
    script.parent.mkdir(parents=True)
    script.write_text(STAND_IN.replace("NAME", name))


@contextlib.contextmanager
def desk():
    """Start programs with `begin(name)`, in the way of start_daemon or, with `alone`, without a lock."""
    procs: list[subprocess.Popen] = []

    def begin(name: str, *args: str, alone: bool = False, box: tuple = (), env: dict | None = None) -> subprocess.Popen:
        def spawn(*cmd, pass_fds=(), **_k) -> bool:
            p = subprocess.Popen([*box, *cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, pass_fds=pass_fds,
                                 start_new_session=True, env={**os.environ, **(env or {})})
            procs.append(p)
            p.said = p.stdout.readline().strip()
            threading.Thread(target=p.wait, daemon=True).start()          # so that it leaves no zombie
            return True
        cmd = (sys.executable, str(root / f"widgets/{name}/{name}.py"), *args)
        real, dg.spawn = dg.spawn, spawn
        try:
            started = spawn(*cmd) if alone else dg.start_daemon(name, *cmd)
        finally:
            dg.spawn = real
        return procs[-1] if started else None
    try:
        yield begin
    finally:
        for p in procs:
            p.kill()
            p.wait()
            p.stdout.close()
            p.stderr.close()
        for f in dg.RUN.iterdir():
            f.unlink()


def later(name: str) -> None:
    """The lock was taken a while ago."""
    os.utime(dg.RUN / f"{name}.lock", (1, 1))


def pid_file(name: str) -> str:
    f = dg.RUN / f"{name}.pid"
    return f.read_text() if f.exists() else ""


def two(begin) -> tuple[subprocess.Popen, subprocess.Popen]:
    """What an earlier version left: one whose lock file was removed, and one started on top of it."""
    old = begin("wall")
    for f in ("wall.lock", "wall.pid"):
        (dg.RUN / f).unlink()
    real, proc.copies = proc.copies, lambda *names: {n: [] for n in names}
    try:
        return old, begin("wall")
    finally:
        proc.copies = real


def test_a_lost_pid_file_starts_no_second_one() -> None:
    for spoil in (lambda f: f.unlink(), lambda f: f.write_text(str(os.getpid())), lambda f: f.write_text("")):
        with desk() as begin:
            p = begin("wall")
            assert pid_file("wall") == str(p.pid)
            spoil(dg.RUN / "wall.pid")
            later("wall")
            assert begin("wall") is None and pid_file("wall") == str(p.pid) and p.poll() is None
            assert dg.running_pid("wall") == p.pid


def test_a_stray_child_keeps_nobody_out() -> None:
    """Its parent has died, and it holds the lock. It isn't the program."""
    with desk() as begin:
        with open(dg.RUN / "wall.lock", "w") as f:
            proc.fcntl.flock(f, proc.fcntl.LOCK_EX)
            stray = subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE, pass_fds=(f.fileno(),))
        try:
            later("wall")
            p = begin("wall")
            assert p and p.said == "up" and pid_file("wall") == str(p.pid) and stray.poll() is None
        finally:
            stray.communicate()


def test_another_one_cannot_take_the_name() -> None:
    with desk() as begin:
        p = begin("wall")
        other = begin("wall", alone=True)
        assert other.wait(5) == 1 and other.said == "" and f"process {p.pid}" in other.stderr.read()
        assert pid_file("wall") == str(p.pid)
        (dg.RUN / "wall.pid").unlink()                # nor when the file is lost
        assert begin("wall", alone=True).wait(5) == 1 and not pid_file("wall")
        p.kill()
        p.wait()
        assert begin("wall", alone=True).said == "up"       # nobody has it now


def test_the_watch_finds_it_again() -> None:
    with desk() as begin:
        p = begin("wall")
        (dg.RUN / "wall.pid").unlink()
        later("wall")
        started, said = [], []
        names = {"service": started.append, "say": said.append, "resident_wanted": lambda _n: True, "RESIDENT_SETTLED": 0.0}
        real = {k: getattr(dg, k) for k in names}
        try:
            for k, v in names.items():
                setattr(dg, k, v)
            w = dg.Watch(lambda *_a: None, ac_awake=False)
            dg.keep_resident(w, "wall")
            assert not started and pid_file("wall") == str(p.pid) and len(said) == 1, (started, said)
            dg.keep_resident(w, "wall")
            assert not started and len(said) == 1
        finally:
            for k, v in real.items():
                setattr(dg, k, v)


def test_a_stop_reaches_every_copy() -> None:
    """And no render, no test with a runtime folder of its own, and none in a box."""
    with desk() as begin:
        render = begin("wall", "--render", alone=True)
        (root / "elsewhere").mkdir()
        apart = begin("wall", alone=True, env={"XDG_RUNTIME_DIR": str(root / "elsewhere")})
        old, new = two(begin)
        others = [render, apart]
        if os.path.exists(BWRAP) and not subprocess.run([BWRAP, "--unshare-pid", "--dev-bind", "/", "/", sys.executable, "-c", ""],
                                                        capture_output=True).returncode:
            for f in ("wall.lock", "wall.pid"):       # the same path in the box, and in it a lock of its own
                (dg.RUN / f).rename(dg.RUN / f"{f}.kept")
            with open(dg.RUN / "wall.lock", "w") as f:
                proc.fcntl.flock(f, proc.fcntl.LOCK_EX)
                boxed = subprocess.Popen([BWRAP, "--unshare-pid", "--dev-bind", "/", "/", "--proc", "/proc", sys.executable,
                                          str(root / "widgets/wall/wall.py"), "--render"], stdout=subprocess.PIPE, pass_fds=(f.fileno(),))
            boxed.stdout.readline()
            for f in ("wall.lock", "wall.pid"):
                (dg.RUN / f"{f}.kept").replace(dg.RUN / f)
            others.append(boxed)
        try:
            assert dg.copies("wall", "hud") == {"wall": [old.pid, new.pid], "hud": []}
            (dg.RUN / "wall.pid").unlink()
            dg.service("wall", "stop")
            assert dg.gone(old.pid) and dg.gone(new.pid) and (dg.RUN / "wall.off").exists()
            assert [p.poll() for p in others] == [None] * len(others)
        finally:
            for p in others[2:]:
                p.kill()
                p.wait()
                p.stdout.close()


def test_a_start_ends_what_was_left_behind() -> None:
    with desk() as begin:
        old, new = two(begin)
        assert begin("wall") is None and old.poll() is None       # one runs: a start changes nothing
        new.kill()
        new.wait()
        p = begin("wall")
        assert p and dg.gone(old.pid) and dg.copies("wall")["wall"] == [p.pid]


def test_a_supervisor_gets_its_file_back() -> None:
    """The second one is refused by the lock. It writes the first one's PID file again."""
    script = root / "bin2/digitalis"
    script.parent.mkdir()
    script.write_text(f"import sys, time\nsys.path.insert(0, {str(REPO / 'lib')!r})\nfrom digitalis.proc import single_instance\n"
                      "print(single_instance('idle'), flush=True)\ntime.sleep(60)\n")
    first = subprocess.Popen([sys.executable, str(script), "idle", "watch"], stdout=subprocess.PIPE, text=True)
    threading.Thread(target=first.wait, daemon=True).start()
    try:
        assert first.stdout.readline() == "True\n" and pid_file("idle") == str(first.pid)
        (dg.RUN / "idle.pid").write_text("1")
        later("idle")
        assert not dg.single_instance("idle") and pid_file("idle") == str(first.pid)
        (dg.RUN / "idle.pid").unlink()
        assert dg.stop_all("idle", 1.0) and dg.gone(first.pid)
    finally:
        first.kill()
        first.stdout.close()


def test_the_doctor_counts_them() -> None:
    with desk() as begin:
        seen = lambda: [doctor.Seen(s.name, "running" if dg.running_pid(s.name) else "off", dg.running_pid(s.name) or 0) for s in doctor.SERVICES]   # noqa: E731
        begin("hud")
        old, new = two(begin)
        found, = doctor.doubles(seen())
        assert found.about == ("wall",) and "2 times" in found.what and found.command == "digitalis wall restart", found
        os.kill(old.pid, signal.SIGKILL)
        old.wait()
        assert not doctor.doubles(seen()) and new.poll() is None


def test_the_look_is_short() -> None:
    took = []
    for _ in range(5):
        t0 = time.perf_counter()
        dg.copies(*(s.name for s in doctor.SERVICES if s.script))
        took.append(time.perf_counter() - t0)
    assert min(took) < 0.1, took                      # 5 ms. The limit is for a busy machine


if __name__ == "__main__":
    run(globals())
