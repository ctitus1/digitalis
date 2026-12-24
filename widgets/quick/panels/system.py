"""SYSTEM: CPU, memory, disk, both GPUs and the network, with graphs of the last minute."""
from __future__ import annotations

import os
import socket
import time
from pathlib import Path

from gi.repository import GLib

from common import dgpu, hw, labels
from common.hw import default_iface
from common.keep import keep
from common.labels import human_rate, SEP

from .core import DG, NMCLI, bg, launch, out, read, Reader
from .ui import kv, lbl, meter, section, Spark
from .values import NONE, colour, put
from .base import Panel

DGPU = hw.pci_node(hw.discrete_gpu())    # None without one: the panel leaves it out
IGPU = labels.IgpuMeter()                # not found without an Intel one: left out
_DRM: dict = {"t": 0.0, "ns": {}}
LINE = 41                                # characters of a value that fit beside its key
# Names for "busiest", by script, because every one of these processes is "python3".
DRM_NAMES = {"wall.py": "wallpaper", "quick.py": "panels", "zones.py": "drag zones", "hud.py": "system console",
             "osd.py": "volume card", "keys.py": "cheat sheet"}


def drm_engine(info: dict) -> tuple[int, int | None] | None:
    """Return a DRM client's use of the render engine from its fdinfo: (busy, total), or None.

    i915 (drm-engine-render) and amdgpu (drm-engine-gfx) count nanoseconds of wall time: `total` is
    None. xe counts GPU cycles: drm-cycles-rcs of drm-total-cycles-rcs.
    """
    try:
        for key in ("drm-engine-render", "drm-engine-gfx"):
            if key in info:
                return int(info[key].split()[0]), None
        if "drm-cycles-rcs" in info and "drm-total-cycles-rcs" in info:
            return int(info["drm-cycles-rcs"].split()[0]), int(info["drm-total-cycles-rcs"].split()[0])
    except (ValueError, IndexError):
        pass
    return None


def drm_busiest(top: int = 3) -> list[tuple[str, float]]:
    """Return the processes that used the integrated GPU most since the last call: (name, %).

    From the kernel's counters for each DRM client (/proc/PID/fdinfo). It needs no root and wakes no
    GPU.
    """
    now, ns, names = time.monotonic(), {}, {}
    for pid, fd, _path in dgpu.open_devices("/dev/dri/"):
        info = dict(ln.split(":", 1) for ln in read(Path(f"/proc/{pid}/fdinfo/{fd}")).splitlines() if ":" in ln)
        cid, eng = info.get("drm-client-id", "").strip(), drm_engine(info)
        if not cid or eng is None or (pid, cid) in ns:
            continue
        if pid not in names:
            comm = read(Path(f"/proc/{pid}/comm"))
            if comm.startswith("python"):
                argv = read(Path(f"/proc/{pid}/cmdline")).split("\0")
                script = os.path.basename(argv[1]) if len(argv) > 1 else comm
                names[pid] = DRM_NAMES.get(script, script.removesuffix(".py"))
            else:
                names[pid] = comm[:1].upper() + comm[1:]
        ns[(pid, cid)] = (names[pid], *eng)
    last, dt = _DRM["ns"], now - _DRM["t"]
    _DRM.update(t=now, ns=ns)
    by: dict[str, float] = {}
    for k, (name, v, total) in ns.items():
        if k not in last or dt <= 0:
            continue
        span = (total - last[k][2]) if total is not None and last[k][2] is not None else dt * 1e9
        if span > 0:
            by[name] = by.get(name, 0.0) + max(0, v - last[k][1]) * 100 / span
    return sorted(((n, u) for n, u in by.items() if u >= 1), key=lambda x: -x[1])[:top]


def busy_pct(a, b) -> float:
    """Return how busy a CPU was between two psutil.cpu_times() readings, in %.

    Counts as psutil.cpu_percent does: user time includes guest time, and iowait is idle. But that
    keeps its last reading for each thread, so the first call on another thread says 0 %.
    """
    d = {f: max(0.0, getattr(b, f) - getattr(a, f)) for f in b._fields}
    total = sum(d.values()) - d.get("guest", 0.0) - d.get("guest_nice", 0.0)
    idle = d.get("idle", 0.0) + d.get("iowait", 0.0)
    return round(100 * (total - idle) / total, 1) if total > 0 else 0.0


class System(Panel):
    """CPU, memory, temperatures, both GPUs and the network. The discrete GPU is never woken.

    The graphs take a reading each second from this process's start, so an open shows the last
    minute. While closed, the panel reads only what the graphs draw. The disk's temperature alone
    takes the drive 38 ms, and asked each second, the drive could never rest.
    """
    name = "system"
    ahead = True
    interval = 0                                  # its own timer: SAMPLE_MS
    SAMPLE_MS = 1000

    def build(self) -> None:
        self.cpu_v = lbl("", "quick-tag reading", 1.0)        # its colour is the state, as on the bar
        self.cpu_spark = Spark()
        self.cpu_line, self.cpu_info = kv("load")
        self.clock_line, self.clock_info = kv("clock")
        self.mem_v = lbl("", "quick-tag reading", 1.0)
        self.mem_lv = meter()
        self.mem_line, self.mem_info = kv("swap")
        self.temp_line, self.temp_info = kv("temperature")
        self.nvme_line, self.nvme_info = kv("disk temperature")
        self.ig_v = lbl("", "quick-tag reading", 1.0)         # the load, in the bar's colours
        self.ig_spark = Spark()
        self.ig_line, self.ig_info = kv("clock")
        self.ig_top_line, self.ig_top = kv("busiest")
        self.gpu_v = lbl("", "quick-tag", 1.0)
        self.gpu_spark = Spark()                     # the load, or zero while it sleeps
        self.gpu_line, self.gpu_info = kv("now")       # visible while it is awake
        self.gpu_cl_line, self.gpu_cl = kv("used by")
        # The network's name as it is written. _show_net() cuts it, not Pango: with letter-spacing,
        # an ellipsized label is wider than its natural width, and "home" would become "HO…".
        self.net_v = lbl("", "quick-tag reading", 1.0)
        self.net_spark = Spark()
        self.net_line, self.net_info = kv("rate")
        self.peak_line, self.peak_info = kv("peak")
        self.ip_line, self.ip_info = kv("address")
        self.disk_line, self.disk_info = kv("disk /")
        igpu = (section("GPU · INTEGRATED", self.ig_v), self.ig_spark, self.ig_line, self.ig_top_line) if IGPU.found else ()
        gpu = (section("GPU · DISCRETE", self.gpu_v), self.gpu_spark, self.gpu_line, self.gpu_cl_line) if DGPU else ()
        for w in (section("CPU", self.cpu_v), self.cpu_spark, self.cpu_line, self.clock_line, self.temp_line,
                  section("MEMORY · DISK", self.mem_v), self.mem_lv, self.mem_line, self.disk_line, self.nvme_line,
                  *igpu, *gpu,
                  section("NETWORK", self.net_v), self.net_spark, self.net_line, self.peak_line, self.ip_line):
            self.body.append(w)
        for v in (self.cpu_v, self.cpu_info, self.clock_info, self.temp_info, self.mem_v, self.mem_info, self.disk_info,
                  self.ig_v, self.ig_info, self.ig_top, self.gpu_info, self.gpu_cl, self.net_v, self.net_info, self.ip_info):
            put(v, NONE)                             # until the first reading
        self.gpu_v.set_text(NONE)
        self.peak_line.set_visible(False)
        self.nvme_line.set_visible(False)
        self.temp_line.set_visible(hw.cpu_temp_input() is not None)       # no sensor, as in a VM: no line
        self.nvme = next((h / "temp1_input" for h in Path("/sys/class/hwmon").glob("hwmon*")
                          if read(h / "name") == "nvme" and (h / "temp1_input").exists()), None)
        self.foot("Processes in btop", lambda: (self.app.close(), launch(DG, "btop")), needs="btop")
        self.prev_net = None
        self.gpu_at = 0.0
        self.dgpu = dgpu.Reader(DGPU)
        self.gpu = ("", [], "", 0.0)
        self.gpu_temp: float | None = None
        self.ig: tuple | None = None                 # the integrated GPU's last reading
        self.drm_at = 0.0
        self.busiest: list[tuple[str, float]] = []
        self.slow_at = 0.0
        self.slow = {"ip": "", "ssid": ""}
        self.iface: str | None = None
        self.slow_reader = Reader(self.read_slow, self.reading("slow", self.show_slow))
        self.busy = self.again = False               # a reading runs; the labels are due after it
        self.shown = False
        self.sampled = 0.0                           # when the graphs last got a reading
        self.timer = 0
        self.retime()

    def retime(self) -> None:
        """Run the graphs' timer, or stop it while nobody can look (Quick.on_asleep).

        Before it starts again, prime() takes a first reading. The next one would otherwise be an
        average over the whole pause.
        """
        want = self.shown or not self.app.asleep
        if want and not self.timer:
            # Here and not in prime(), because a reading can come before it.
            self.prev_net = self.ig = self.cpu_last = None
            bg(self.prime)
            self.timer = GLib.timeout_add(self.SAMPLE_MS, keep(self.refresh))
        elif not want and self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0

    def opened(self) -> None:
        """Read what the closed panel left out. The graphs get no extra reading.

        Two readings a moment apart would bend their time axis.
        """
        self.shown = True
        self.retime()
        self.slow_at = self.drm_at = 0.0
        # The drop waits for both. They are apart because NetworkManager can be slow, and its answer
        # mustn't hold up the other figures.
        self.expect("labels", "slow")
        self.refresh(push=time.monotonic() - self.sampled > 1.5 * self.SAMPLE_MS / 1000)

    def closed(self) -> None:
        self.shown = False
        self.retime()

    def read_ahead(self) -> None:
        self.slow_at = 0.0
        self.refresh(push=False)                    # only the labels

    def prime(self) -> None:
        """Take the first readings, on a thread. Each CPU figure is a difference between two."""
        import psutil
        self.cpu_last = psutil.cpu_times()
        IGPU.read()
        drm_busiest()

    def read(self, labels_too: bool = True) -> dict:
        """Return what the graphs draw, and with `labels_too` everything else. Runs on a thread."""
        import psutil
        now = time.monotonic()
        t, last = psutil.cpu_times(), self.cpu_last
        self.cpu_last = t
        d = {"cpu": busy_pct(last, t) if last else 0.0, "labels": labels_too}
        if labels_too:
            d.update(load=os.getloadavg(), mem=psutil.virtual_memory(), swap=psutil.swap_memory(),
                     disk=psutil.disk_usage("/"))
            f = psutil.cpu_freq()
            d["freq"] = f.current / 1000 if f else 0.0
            # From sysfs, one file each: the CPU package's sensor (common/hw.py) and the disk's.
            # psutil reads every sensor in the machine, about 60 ms.
            d["tcpu"] = hw.cpu_temp()
            try:
                d["tnvme"] = int(self.nvme.read_text()) / 1000 if self.nvme else None
            except (OSError, ValueError):
                d["tnvme"] = None
        iface = default_iface()
        d["iface"] = iface
        if iface:
            base = Path("/sys/class/net") / iface / "statistics"
            try:                                      # a rate needs two good readings, as on the bar
                rx, tx = int(read(base / "rx_bytes")), int(read(base / "tx_bytes"))
            # The interface is going down. A 0 would show all that it ever sent as one burst.
            except ValueError:
                rx = tx = None
            if rx is not None:
                if self.prev_net and self.prev_net[0] == iface and now > self.prev_net[3]:
                    dt = now - self.prev_net[3]
                    d["rx"], d["tx"] = (rx - self.prev_net[1]) / dt, (tx - self.prev_net[2]) / dt
                self.prev_net = (iface, rx, tx, now)
        d["igpu"] = IGPU.read()
        if d["igpu"]:
            self.ig = d["igpu"]
        # Scans the open files of every process: each 3 s, and only while the panel is open.
        if IGPU.found and self.shown and now - self.drm_at > 3:
            self.drm_at = now
            self.busiest = drm_busiest()
        d["busiest"] = self.busiest
        # Scans /proc, and asks nvidia-smi only while the GPU is awake, not so often that this
        # keeps it awake.
        if DGPU and now - self.gpu_at > 3:
            self.gpu_at = now
            st, names, r = self.dgpu()
            detail, util = "", 0.0
            if r and r["util"] is not None:
                util = r["util"]
                if None not in (r["temp"], r["power"], r["mem"]):
                    detail = f"{r['temp']:.0f}°C · {r['power']:.0f} W · {util:.0f}% · {r['mem'] / 1024:.1f} GiB"
            self.gpu, self.gpu_temp = (st, names, detail, util), r["temp"] if r else None
        d["gpu"], d["gpu_temp"] = self.gpu, self.gpu_temp
        return d

    @staticmethod
    def read_slow() -> dict:
        """Return the address and the network's name. nmcli can take up to 2 s."""
        ip, iface = "", default_iface()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                ip = s.getsockname()[0]
        except OSError:
            pass
        con = out("nmcli", "-t", "-g", "GENERAL.CONNECTION", "dev", "show", iface, timeout=2,
                  env=NMCLI).strip() if iface else ""
        return {"ip": ip, "ssid": con}

    def show_slow(self, d) -> None:
        if isinstance(d, dict):
            self.slow = d
            self._show_net()

    def refresh(self, push: bool = True) -> None:
        labels_too = self.shown or not push
        if labels_too and time.monotonic() - self.slow_at > 10:
            self.slow_at = time.monotonic()
            self.slow_reader()
        if self.busy:
            # Skip the graphs' tick, but not an open: read its labels after this reading.
            self.again = self.again or labels_too
            return
        self.busy = True

        def done(d):
            self.busy = False
            again, self.again = self.again, False
            if again and isinstance(d, dict) and not d["labels"]:
                GLib.idle_add(lambda: (self.refresh(push=False), False)[1])
            try:
                self.show(d, push)
            finally:                                 # also after an error, or the drop waits
                if not isinstance(d, dict) or d["labels"]:
                    self.got("labels")
        bg(lambda: self.read(labels_too), done)

    def show(self, d, push: bool = True) -> None:
        if isinstance(d, Exception):
            self.fail(d)
            return
        if d["labels"]:
            self._show_labels(d)
        if not push:                                  # the graphs keep their own rate
            return
        self.sampled = time.monotonic()
        self.cpu_spark.push(d["cpu"], 100)
        ig = d.get("igpu")
        if ig is not None:
            self.ig_spark.push(ig[0], 100)
        st, _names, _detail, util = d["gpu"]
        self.gpu_spark.push(util if st not in ("suspended", "unknown", "") else 0.0, 100)
        # Asleep for the whole graph: its base line is enough.
        self.gpu_spark.set_content_height(6 if st == "suspended" and not any(self.gpu_spark.vals) else 34)
        self.net_spark.push(d.get("rx", 0.0))
        peak = max(self.net_spark.vals)
        self.peak_line.set_visible(bool(d["iface"]) and peak > 0)
        self.peak_info.set_text(f"↓ {human_rate(peak)}{SEP}last minute")

    def _show_labels(self, d) -> None:
        for v in (self.cpu_info, self.clock_info, self.net_info):
            colour(v, "")                             # not NONE any more
        # Each figure has the colour that the bar gives it. Round first: 89.6 % reads 90 %, and 90
        # is red on the bar.
        put(self.cpu_v, f"{d['cpu']:.0f}%", labels.level("cpu", round(d["cpu"])))
        l1, l5, _ = d["load"]
        self.cpu_info.set_text(f"1 min {l1:.2f}{SEP}5 min {l5:.2f}")
        self.clock_info.set_text(f"{d['freq']:.1f} GHz{SEP}{os.cpu_count()} threads")
        put(self.temp_info, f"{d['tcpu']:.0f}°C" if d["tcpu"] is not None else NONE, labels.level("temp", round(d["tcpu"] or 0)))
        m, sw = d["mem"], d["swap"]
        lev = labels.level("mem", round(m.percent))
        put(self.mem_v, labels.gib(m.used, m.total), lev)
        self.mem_lv.set_value(m.percent)
        colour(self.mem_lv, lev)
        put(self.mem_info, labels.gib(sw.used, sw.total) if sw.total else "none")
        full = int(d["disk"].percent)                 # down: 100 % means a full disk
        put(self.disk_info, f"{labels.capacity(d['disk'].used, d['disk'].total)}{SEP}{full}%", labels.level("disk", full))
        self.nvme_line.set_visible(self.nvme is not None)
        put(self.nvme_info, f"{d['tnvme']:.0f}°C" if d["tnvme"] is not None else NONE)
        # self.ig is the last reading if this one has none. A figure is a share of the time since
        # the one before, so there is none within 200 ms, as when the panel opens during a reading.
        # It is None after retime() started the graphs again.
        busy, mhz, top = self.ig or (None, None, None)
        put(self.ig_v, NONE if busy is None else f"{busy}%", labels.level("igpu", busy))
        put(self.ig_info, f"{mhz} / {top} MHz" if mhz and top else f"{mhz} MHz" if mhz else NONE)
        top3 = [f"{n} {u:.0f}%" for n, u in d["busiest"]]
        while len(top3) > 1 and len(SEP.join(top3)) > LINE:      # whole names only
            top3.pop()
        put(self.ig_top, SEP.join(top3) or (NONE if busy is None else "—"))
        st, names, detail, util = d["gpu"]
        asleep, error = st == "suspended", st == "error"      # the kernel's word if it failed to wake or to sleep
        awake = not (asleep or error) and st not in ("unknown", "")
        put(self.gpu_v, "ASLEEP" if asleep else "AWAKE" if awake else "ERROR" if error else "UNKNOWN", "warn" if error else "")
        (self.gpu_v.add_css_class if awake else self.gpu_v.remove_css_class)("on")
        # Asleep, the word above is enough.
        self.gpu_line.set_visible(not asleep)
        self.gpu_cl_line.set_visible(not asleep)
        put(self.gpu_info, detail if awake and detail else NONE,
            labels.level("dgpu", d.get("gpu_temp")) if awake and detail else "")
        fit = len(names) <= 3 and (len(names) == 1 or len(SEP.join(names)) <= LINE)
        put(self.gpu_cl, (SEP.join(names) if fit else f"{len(names)} programs") or "none of your apps" if awake or error else NONE)
        rx, tx = d.get("rx", 0.0), d.get("tx", 0.0)
        self.iface = d["iface"]
        self._show_net()
        self.net_line.set_visible(bool(d["iface"]))
        self.net_info.set_text(labels.rates(rx, tx))
        # The network graph's scale is its own highest point. show() writes that value below it, or
        # 1 K/s and 100 M/s would look the same.
        self.sub(f"CPU {d['cpu']:.0f}%{SEP}MEM {m.percent:.0f}%")

    def _show_net(self) -> None:
        name, ip = self.slow["ssid"] or self.iface or "offline", self.slow["ip"]
        put(self.net_v, name if len(name) <= 24 else name[:23].rstrip() + "…")
        self.ip_line.set_visible(bool(self.iface))
        put(self.ip_info, f"{ip}{SEP}{self.iface}" if ip and self.iface else ip or NONE)
