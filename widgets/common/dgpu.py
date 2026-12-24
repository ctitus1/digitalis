"""The state and load of the discrete GPU, read without keeping the card awake.

The power state comes from sysfs, which never wakes the card. The load comes from nvidia-smi, and
each question to the driver restarts its idle countdown: the card powers down after about 5 s
without one. Hyprland holds the card open for as long as it runs, because its EGL loads NVIDIA's
library too. So "something has it open" is no reason to ask, and polling kept an idle card awake
at 8 W. These rules hold instead:

- An answer without load stands until the holders change, or for RECHECK seconds.
- An answer with load is asked again at the caller's pace.
- The bar's system stream, the System panel and the console share their answers in SHARED, and only
  one of them asks at a time. Apart, they would keep the card awake three times as long.

A look for the holders reads every process's open files (5 to 10 ms), and nvidia-smi takes 23 ms of
a core.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import time
from pathlib import Path

from common import env as _env

RECHECK = 30.0
# Seconds that another process's answer with load is used. The readouts ask every 3 to 6 s.
SHARE_FRESH = 4.5
SHARED = _env.runtime_dir() / "dgpu.json"
FIELDS = ("temp", "power", "util", "mem")
QUERY = "temperature.gpu,power.draw,utilization.gpu,memory.used"   # in FIELDS' order


def state(node: Path | None) -> str:
    """Return the card's runtime power state from sysfs, such as "active" or "suspended".

    "none" means that there is no discrete GPU, "unknown" that the state can't be read.
    """
    if node is None:
        return "none"
    try:
        return (node / "power" / "runtime_status").read_text().strip()
    except OSError:
        return "unknown"


def open_devices(prefix: str):
    """Yield (PID, descriptor, path) for each open file whose path begins with prefix.

    Files of other users' processes are left out. This goes over some 5,000 paths every few
    seconds, so it uses plain strings and not Path.
    """
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        folder = f"/proc/{pid}/fd/"
        try:
            fds = os.listdir(folder)
        except OSError:                    # it ended, or is another user's
            continue
        for fd in fds:
            try:
                path = os.readlink(folder + fd)
            except OSError:
                continue
            if path.startswith(prefix):
                yield pid, fd, path


def holders() -> dict[int, str]:
    """Return the processes that have /dev/nvidia* open, as PID and name.

    The control node doesn't count. This reads /proc, which never touches the card.
    """
    found = {}
    for pid, _fd, path in open_devices("/dev/nvidia"):
        if not path.endswith("ctl") and int(pid) not in found:
            try:
                found[int(pid)] = Path(f"/proc/{pid}/comm").read_text().strip()
            except OSError:
                pass
    return found


def ask(timeout: float = 3.0) -> dict | None:
    """Return nvidia-smi's reading of the first card, or None if it gives none within `timeout`.

    The keys are FIELDS. A value is a number, or None where nvidia-smi says [N/A].
    """
    try:
        r = subprocess.run(["nvidia-smi", f"--query-gpu={QUERY}", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = r.stdout.strip().splitlines() if r.returncode == 0 else []
    vals = lines[0].split(",") if lines else []
    if len(vals) != len(FIELDS):
        return None
    reading = {}
    for k, v in zip(FIELDS, vals, strict=True):
        try:
            reading[k] = float(v)
        except ValueError:
            reading[k] = None
    return reading


def _shared() -> tuple[float, dict[int, str], dict | None] | None:
    """Return the last answer of any process as (time, holders, reading), or None."""
    try:
        d = json.loads(SHARED.read_text())
        # The time is CLOCK_MONOTONIC, so processes can compare it.
        return float(d["at"]), {int(p): str(n) for p, n in d["holders"].items()}, d["reading"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _share(at: float, held: dict[int, str], reading: dict | None) -> None:
    tmp = SHARED.with_name(f".{SHARED.name}.{os.getpid()}")
    try:
        SHARED.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"at": at, "holders": held, "reading": reading}))
        # The rename keeps other processes from reading half an answer.
        tmp.replace(SHARED)
    except OSError:
        tmp.unlink(missing_ok=True)


class Reader:
    """One readout's view of the card. A call returns (state, names of the holders, reading).

    The reading is ask()'s answer or another process's. The last one stays while an answer without
    load stands. It is None while the card sleeps, while nothing holds it, and if nvidia-smi gave
    no answer.

    Each readout has its own Reader and calls it from one thread only.
    """

    def __init__(self, node: Path | None):
        self.node = node
        # The holders and the time of the last question.
        self.asked: frozenset | None = None
        self.at = 0.0
        self.reading: dict | None = None

    def __call__(self) -> tuple[str, list[str], dict | None]:
        st = state(self.node)
        if st in ("suspended", "unknown", "none"):
            self.asked, self.reading = None, None      # ask once when it wakes
            return st, [], None
        now, got = time.monotonic(), _shared()
        if got and self.at < got[0] and now - got[0] < SHARE_FRESH and got[2] and got[2].get("util"):
            # Only one newer than the last: this reader finds its own answers in SHARED too.
            self.at, held, self.reading = got
            self.asked = frozenset(held)
            return st, sorted(set(held.values())), self.reading
        held = holders()
        if not held:
            self.asked, self.reading = None, None
            return st, [], None
        pids = frozenset(held)
        busy = bool(self.reading and self.reading.get("util"))
        # Never ask while it is suspending or resuming: that would wake it again.
        if st == "active" and (busy or pids != self.asked or now - self.at >= RECHECK):
            self.fetch(held, now)
        return st, sorted(set(held.values())), self.reading

    def fetch(self, held: dict[int, str], now: float) -> None:
        """Get a reading for these holders: a fresh one without load from another process, if any.

        Otherwise ask, one process at a time. Meanwhile the others keep their last reading.
        """
        pids, got = frozenset(held), _shared()
        if got and frozenset(got[1]) == pids and now - got[0] < RECHECK and not (got[2] and got[2].get("util")):
            self.asked, self.at, self.reading = pids, got[0], got[2]
            return
        try:
            SHARED.parent.mkdir(parents=True, exist_ok=True)
            with open(SHARED.with_name(".dgpu.lock"), "a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return                     # another readout is asking
                self.asked, self.at = pids, now
                self.reading = ask()
                _share(now, held, self.reading)
        except OSError:
            self.asked, self.at = pids, now
            self.reading = ask()
