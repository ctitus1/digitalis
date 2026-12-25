"""The state and load of the discrete GPU, read without keeping the card awake.

The power state comes from sysfs, which never wakes the card. The load comes from nvidia-smi, and
each question to the driver restarts its idle countdown: the card powers down after about 5 s
without one. Hyprland holds the card open for as long as it runs, because its EGL loads NVIDIA's
library too. So "something has it open" is no reason to ask, and polling kept an idle card awake
at 8 W. These rules hold instead:

- An answer without load stands until the holders change, or for RECHECK seconds. While a program has
  CUDA open, that is CUDA_RECHECK: a model answers in bursts. It is still longer than the countdown.
- An answer with load is asked again at the caller's pace.
- The bar's system stream, the System panel and the console share their answers in SHARED, and only
  one of them asks at a time. Apart, they would keep the card awake three times as long.

Another user's open files can't be read, and Ollama's service runs as a user of its own. The use count
of NVIDIA's CUDA module shows that such a program is there, and nvidia-smi then names it.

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
from typing import NamedTuple

from common import env as _env

RECHECK = 30.0
CUDA_RECHECK = 10.0
CUDA_USES = Path("/sys/module/nvidia_uvm/refcnt")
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


def cuda_uses() -> int:
    """Return the use count of NVIDIA's CUDA module: 0 while no program of any user has CUDA open.

    One program counts several times. This reads sysfs, which never touches the card.
    """
    try:
        return int(CUDA_USES.read_text())
    except (OSError, ValueError):          # not loaded
        return 0


def _smi(query: str, timeout: float) -> list[str]:
    """Return the lines of nvidia-smi's answer. There are none if it fails or takes too long."""
    try:
        r = subprocess.run(["nvidia-smi", query, "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError):
        return []
    return r.stdout.strip().splitlines() if r.returncode == 0 else []


def cuda_programs(timeout: float = 3.0) -> dict[int, str]:
    """Return every user's programs that compute on the card, as PID and name. This asks the driver."""
    found = {}
    for line in _smi("--query-compute-apps=pid", timeout):
        try:
            found[int(line)] = Path(f"/proc/{int(line)}/comm").read_text().strip()
        except (OSError, ValueError):
            pass
    return found


def ask(timeout: float = 3.0) -> dict | None:
    """Return nvidia-smi's reading of the first card, or None if it gives none within `timeout`.

    The keys are FIELDS. A value is a number, or None where nvidia-smi says [N/A].
    """
    lines = _smi(f"--query-gpu={QUERY}", timeout)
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


class Answer(NamedTuple):
    """What one question found, and for whom it was asked."""

    at: float                              # CLOCK_MONOTONIC, so processes can compare it
    holders: dict[int, str]                # holders(): the user's own programs
    cuda: int                              # cuda_uses()
    computing: dict[int, str]              # cuda_programs(): every user's
    reading: dict | None

    @property
    def key(self) -> tuple[frozenset, int]:
        """What the answer stands for: as soon as this changes, it's out of date."""
        return frozenset(self.holders), self.cuda


def _shared() -> Answer | None:
    """Return the last answer of any process, or None."""
    try:
        d = json.loads(SHARED.read_text())
        held, computing = ({int(p): str(n) for p, n in d[k].items()} for k in ("holders", "computing"))
        return Answer(float(d["at"]), held, int(d["cuda"]), computing, d["reading"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _share(answer: Answer) -> None:
    tmp = SHARED.with_name(f".{SHARED.name}.{os.getpid()}")
    try:
        SHARED.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(answer._asdict()))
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
        # What the last question was asked for (Answer.key), and when.
        self.asked: tuple[frozenset, int] | None = None
        self.at = 0.0
        self.reading: dict | None = None
        self.computing: dict[int, str] = {}

    def __call__(self) -> tuple[str, list[str], dict | None]:
        st = state(self.node)
        if st in ("suspended", "unknown", "none"):
            self.forget()                          # ask once when it wakes
            return st, [], None
        now, got = time.monotonic(), _shared()
        if got and self.at < got.at and now - got.at < SHARE_FRESH and got.reading and got.reading.get("util"):
            # Only one newer than the last: this reader finds its own answers in SHARED too.
            self.take(got)
            return st, self.names(got.holders), self.reading
        held, cuda = holders(), cuda_uses()
        if not held and not cuda:
            self.forget()
            return st, [], None
        if not cuda:
            self.computing = {}
        busy = bool(self.reading and self.reading.get("util"))
        old = now - self.at >= (CUDA_RECHECK if cuda else RECHECK)
        # Never ask while it is suspending or resuming: that would wake it again.
        if st == "active" and (busy or old or (frozenset(held), cuda) != self.asked):
            self.fetch(held, cuda, now)
        return st, self.names(held), self.reading

    def names(self, held: dict[int, str]) -> list[str]:
        return sorted({*held.values(), *self.computing.values()})

    def forget(self) -> None:
        self.asked, self.reading, self.computing = None, None, {}

    def take(self, answer: Answer) -> None:
        self.asked, self.at, self.reading, self.computing = answer.key, answer.at, answer.reading, answer.computing

    def fetch(self, held: dict[int, str], cuda: int, now: float) -> None:
        """Get a reading for these holders: a fresh one without load from another process, if any.

        Otherwise ask, one process at a time. Meanwhile the others keep their last reading.
        """
        got = _shared()
        if (got and got.key == (frozenset(held), cuda) and now - got.at < (CUDA_RECHECK if cuda else RECHECK)
                and not (got.reading and got.reading.get("util"))):
            self.take(got)
            return
        try:
            SHARED.parent.mkdir(parents=True, exist_ok=True)
            with open(SHARED.with_name(".dgpu.lock"), "a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return                     # another readout is asking
                answer = Answer(now, held, cuda, cuda_programs() if cuda else {}, ask())
                _share(answer)
        except OSError:                        # no lock without a runtime folder
            answer = Answer(now, held, cuda, cuda_programs() if cuda else {}, ask())
        self.take(answer)
