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

from common import dgpu, hw, procs

GAP_S = 10.0                    # an average over a longer time is no reading
LOOK_S = 5.0                    # between looks for new clients, in young processes
YOUNG_S = 20.0                  # a program opens the GPU soon after its start
FULL_S = 60.0                   # between looks into all processes: 4 to 40 ms each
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
    comm = procs.name(pid)
    if comm.startswith("python"):
        argv = procs.argv(pid)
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
        self._files: dict[str, list[tuple[str, str]]] = {}      # by client: (PID, descriptor), often several
        self._seen: dict[str, float] = {}            # each process, and when it was first there
        self._looked = self._looked_all = -FULL_S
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

    def _info(self, pid: str, fd: str) -> dict[str, str]:
        """Return the fdinfo of a descriptor if it is a client of this GPU, else {}."""
        info = {k: v.strip() for k, _, v in (ln.partition(":") for ln in _read(f"/proc/{pid}/fdinfo/{fd}").splitlines())}
        return info if "drm-client-id" in info and info.get("drm-pdev") == self.pci else {}

    def _look(self, now: float) -> None:
        """Find the clients: in every process once in FULL_S, and in the young ones in between."""
        self._looked = now
        every = now - self._looked_all >= FULL_S
        first = now if self._seen else now - YOUNG_S         # the first look is into all of them anyway
        self._seen = {pid: self._seen.get(pid, first) for pid in os.listdir("/proc") if pid.isdigit()}
        if every:
            self._looked_all, self._files = now, {}
        among = None if every else [pid for pid, since in self._seen.items() if now - since < YOUNG_S]
        for pid, fd, _path in dgpu.open_devices("/dev/dri/", among):
            if (info := self._info(pid, fd)) and (pid, fd) not in (known := self._files.setdefault(info["drm-client-id"], [])):
                known.append((pid, fd))

    def _clients(self) -> dict[str, tuple[str, dict]]:
        """Return the DRM clients of this GPU by ID, each with its PID and its engines."""
        now = time.monotonic()
        if now - self._looked >= LOOK_S:
            self._look(now)
        found = {}
        for client, files in list(self._files.items()):
            while files:                            # all of a client's descriptors say the same: one will do
                info = self._info(*files[0])
                if info.get("drm-client-id") == client:
                    found[client] = files[0][0], engines(info)
                    break
                files.pop(0)                        # closed, or another client's by now
            else:
                del self._files[client]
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
