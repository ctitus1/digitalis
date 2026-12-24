"""How hard the integrated GPU works, and for which programs.

The figure is the share of the time in which an engine had work, as `intel_gpu_top` shows it: 100 %
leaves no room for more. It isn't the time that the GPU was awake, which RC6 counts. With a few
short jobs in every frame the GPU hardly gets to sleep, so that says 60 % while the engines do 7 %.

The kernel counts the work of each DRM client in /proc/PID/fdinfo. Reading it needs no root and
wakes no GPU, but shows only the user's own programs. All that draws on the desktop is one of them.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from common import dgpu, hw

GAP_S = 10.0                    # an average over a longer time is no reading
LOOK_S = 5.0                    # a look for new clients goes over all open files, 6 ms
# Names for the programs, by script, because every one of these processes is "python3".
NAMES = {"wall.py": "wallpaper", "quick.py": "panels", "zones.py": "drag zones", "hud.py": "system console",
         "osd.py": "volume card", "keys.py": "cheat sheet"}


def _read(path: Path | str) -> str:
    try:
        return Path(path).read_text(errors="replace").strip()
    except OSError:
        return ""


def _int(path: Path | None) -> int | None:
    try:
        return int(path.read_text()) if path else None
    except (OSError, ValueError):
        return None


def engines(info: dict[str, str]) -> dict[str, tuple[int, int | None]]:
    """Return the work of a DRM client by engine, from its fdinfo: {engine: (busy, total)}.

    i915 counts nanoseconds, and `total` is None. xe counts the GPU's cycles, and `total` is all
    that went by. An engine that there are several of counts as one: the sum over their number.
    """
    found = {}
    for key, value in info.items():
        for start, all_of in (("drm-engine-", None), ("drm-cycles-", "drm-total-cycles-")):
            name = key.removeprefix(start)
            if name == key or name.startswith("capacity-"):
                continue
            try:
                many = max(1, int(info.get(f"drm-engine-capacity-{name}", "1").split()[0]))
                total = int(info[all_of + name].split()[0]) if all_of else None
                found[name] = int(value.split()[0]) // many, total
            except (KeyError, ValueError, IndexError):
                continue
    return found


def program(pid: str) -> str:
    """Return the name that a process goes by in a panel."""
    comm = _read(f"/proc/{pid}/comm")
    if comm.startswith("python"):
        argv = _read(f"/proc/{pid}/cmdline").split("\0")
        script = os.path.basename(argv[1]) if len(argv) > 1 else comm
        return NAMES.get(script, script.removesuffix(".py"))
    return comm[:1].upper() + comm[1:]


class Meter:
    """The load of the GPU that draws the desktop, if its driver is Intel's i915 or xe.

    On another GPU, `found` is False and read() returns None.
    """

    def __init__(self) -> None:
        self.pci, self.freq, self.top = "", None, None
        self.busiest: list[tuple[str, float]] = []   # programs of the last reading: (name, %)
        self._files: list[tuple[str, str]] = []
        self._looked = -LOOK_S
        self._last: tuple[float, dict] | None = None
        gpu = hw.display_gpu()                      # the one wired to the panel, else the boot GPU
        if gpu is None or gpu["driver"] not in ("i915", "xe"):
            return
        self.pci, card = gpu["pci"], Path("/sys/class/drm") / gpu["card"]
        if gpu["driver"] == "xe":
            clock = card / "device" / "tile0" / "gt0" / "freq0"
            self.freq, self.top = clock / "act_freq", clock / "rp0_freq"
        elif (card / "gt" / "gt0").is_dir():       # gt0 renders, and gt1 of newer chips only decodes
            self.freq, self.top = (card / "gt" / "gt0" / f for f in ("rps_act_freq_mhz", "rps_RP0_freq_mhz"))
        else:                                       # older i915
            self.freq, self.top = card / "gt_act_freq_mhz", card / "gt_RP0_freq_mhz"

    @property
    def found(self) -> bool:
        return bool(self.pci)

    def _clients(self) -> dict[str, tuple[str, dict]]:
        """Return the DRM clients of this GPU by ID, each with its PID and its engines."""
        now = time.monotonic()
        if now - self._looked >= LOOK_S:
            self._looked = now
            self._files = [(pid, fd) for pid, fd, _path in dgpu.open_devices("/dev/dri/")]
        found = {}
        for pid, fd in self._files:                 # a client can have several descriptors
            info = {k: v.strip() for k, _, v in (ln.partition(":") for ln in _read(f"/proc/{pid}/fdinfo/{fd}").splitlines())}
            if "drm-client-id" in info and info.get("drm-pdev") == self.pci:
                found.setdefault(info["drm-client-id"], (pid, engines(info)))
        return found

    def read(self) -> tuple[int, int | None, int | None] | None:
        """Return (load in %, clock in MHz, highest clock in MHz) since the last read, or None.

        The load is that of the busiest engine: that one is full first. None is also the first
        answer, and the first after GAP_S without a read: an average over a night is no reading.
        """
        if not self.found:
            return None
        now, clients = time.monotonic(), self._clients()
        if self._last and 0 <= now - self._last[0] < 0.2:
            return None                             # too short to say, and the next one has it all
        last, self._last = self._last, (now, clients)
        if last is None or now - last[0] >= GAP_S:
            return None
        load: dict[str, float] = {}
        by: dict[str, float] = {}
        for cid, (pid, does) in clients.items():
            was = last[1].get(cid, ("", {}))[1]
            most = 0.0
            for name, (busy, total) in does.items():
                if name not in was:                 # new here: what it did before has no time to it
                    continue
                span = (now - last[0]) * 1e9 if total is None else total - (was[name][1] or 0)
                share = max(0, busy - was[name][0]) * 100 / span if span > 0 else 0.0
                load[name] = load.get(name, 0.0) + share
                most = max(most, share)
            if most:
                who = program(pid)
                by[who] = by.get(who, 0.0) + most
        self.busiest = sorted(((n, u) for n, u in by.items() if u >= 1), key=lambda x: -x[1])[:3]
        return round(min(100.0, max(load.values(), default=0.0))), _int(self.freq), _int(self.top)
