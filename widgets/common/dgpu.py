"""The discrete GPU, read without keeping it awake: for the bar's system readout, the System panel
and the console's GRAPHICS panel.

Its power state comes from sysfs, which never wakes it. Its load comes from nvidia-smi, asked only
while the card is awake and something holds it open. Each question is work for the driver, though,
and it starts the driver's idle countdown over: the card powers down once nothing has touched it
for about 5 s. Hyprland holds the card open for as long as it runs: its EGL loads NVIDIA's library
alongside Mesa's, and that library opens the card to list it. So the readouts asked every few
seconds from the first moment anything woke the card, and it never slept again, drawing 8 W with
nothing on it.

So an idle answer stands until the set of holders changes, or for RECHECK seconds in case one of
them has started working. An answer that shows load is asked again at the caller's own pace. The
card then sleeps within seconds of its last user leaving.

Three readouts ask (the bar's system stream, the System panel, the console), each in its own
process, and each question restarts the card's countdown: asked apart, they kept it awake three
times as long. So an answer is shared, in one small file in the runtime dir (SHARED): a reader
takes another's answer while it is fresh for the same holders (SHARE_FRESH while it shows load,
RECHECK while idle), and only one process asks at a time; the others keep what they have meanwhile.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

try:
    from common import env as _env
except ImportError:                     # loaded by its path (bin/digitalis): widgets/ is the package root
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common import env as _env

RECHECK = 30.0
SHARE_FRESH = 1.5                       # s another process's answer showing load is as good as ours
SHARED = _env.runtime_dir() / "dgpu.json"
FIELDS = ("temp", "power", "util", "mem")
QUERY = "temperature.gpu,power.draw,utilization.gpu,memory.used"   # in FIELDS' order


def state(node: Path | None) -> str:
    """The card's runtime power state (active, suspended, ...) from sysfs. 'none' without a
    discrete GPU, 'unknown' when it can't be read."""
    if node is None:
        return "none"
    try:
        return (node / "power" / "runtime_status").read_text().strip()
    except OSError:
        return "unknown"


def holders() -> dict[int, str]:
    """The processes holding /dev/nvidia* open, the control node aside, by PID. Read from /proc,
    which never touches the card."""
    found = {}
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            fds = list((p / "fd").iterdir())
        except OSError:                    # gone, or someone else's
            continue
        for fd in fds:
            try:
                t = os.readlink(fd)
            except OSError:
                continue
            if t.startswith("/dev/nvidia") and not t.endswith("ctl"):
                try:
                    found[int(p.name)] = (p / "comm").read_text().strip()
                except OSError:
                    pass
                break
    return found


def ask(timeout: float = 3.0) -> dict | None:
    """nvidia-smi's reading of the first NVIDIA card: FIELDS as numbers, or None where it has none
    ([N/A]). None when it doesn't answer."""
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


def _shared(pids: frozenset) -> tuple[float, dict | None] | None:
    """Another process's answer for these holders: (its age in s, the reading), or None."""
    try:
        d = json.loads(SHARED.read_text())
        if set(d["pids"]) != pids:
            return None
        # CLOCK_MONOTONIC is the machine's, the same in every process: ages compare across them
        return time.monotonic() - float(d["at"]), d["reading"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _share(pids: frozenset, reading: dict | None) -> None:
    tmp = SHARED.with_name(f".{SHARED.name}.{os.getpid()}")
    try:
        SHARED.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({"at": time.monotonic(), "pids": sorted(pids), "reading": reading}))
        tmp.replace(SHARED)                # whole or not at all: a reader never sees half
    except OSError:
        tmp.unlink(missing_ok=True)


class Reader:
    """One readout's view of the card. Calling it returns (state, holder names, reading). The
    reading is ask()'s answer (or another process's, shared: see the top), the last one while an
    idle answer stands, and None while the card sleeps, while nothing holds it, or when nvidia-smi
    gave no answer. Call it from one thread only: each readout keeps its own."""

    def __init__(self, node: Path | None):
        self.node = node
        self.asked: frozenset | None = None   # the holders when it last asked, and when that was
        self.at = 0.0
        self.reading: dict | None = None

    def __call__(self) -> tuple[str, list[str], dict | None]:
        st = state(self.node)
        if st in ("suspended", "unknown", "none"):
            self.asked, self.reading = None, None      # the next time it wakes, ask once
            return st, [], None
        held = holders()
        if not held:
            self.asked, self.reading = None, None
            return st, [], None
        pids, now = frozenset(held), time.monotonic()
        busy = bool(self.reading and self.reading.get("util"))
        # never while it is powering down or up ("suspending", "resuming"): a question would only
        # wake it again
        if st == "active" and (busy or pids != self.asked or now - self.at >= RECHECK):
            self.fetch(pids, now)
        return st, sorted(set(held.values())), self.reading

    def fetch(self, pids: frozenset, now: float) -> None:
        """A reading for these holders: another process's while it is fresh, else asked, by one
        process at a time (the others keep their last meanwhile)."""
        got = _shared(pids)
        if got is not None:
            age, reading = got
            if age < (SHARE_FRESH if reading and reading.get("util") else RECHECK):
                self.asked, self.at, self.reading = pids, now - age, reading
                return
        try:
            SHARED.parent.mkdir(parents=True, exist_ok=True)
            with open(SHARED.with_name(".dgpu.lock"), "a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    return                     # another readout is asking this moment
                self.asked, self.at = pids, now
                self.reading = ask()
                _share(pids, self.reading)
        except OSError:
            self.asked, self.at = pids, now
            self.reading = ask()
