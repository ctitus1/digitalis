"""What the machine has: GPUs and which one drives the screens, power, backlight, sensors, network.

All of it is read from files in /sys and /proc. Nothing here asks a GPU driver (no nvidia-smi, no
EGL or Vulkan list, no lspci), so a sleeping discrete GPU stays asleep. Only power_profile() asks a program. Each function also works
where the part is missing: a desktop has no battery or backlight, a virtual machine has no sensors.

lib/digitalis and the widgets share it: `from common import hw`.
"""
from __future__ import annotations

import contextlib
import functools
import os
from pathlib import Path

DRM = Path("/sys/class/drm")
PCI = Path("/sys/bus/pci/devices")
POWER = Path("/sys/class/power_supply")
VENDORS = {"0x8086": "intel", "0x10de": "nvidia", "0x1002": "amd"}
# The kernel binds a virtual machine's GPU through the bus, and names that driver, not the one of the GPU.
DRIVER_NAMES = {"virtio-pci": "virtio_gpu"}
MESA_DRIVERS = ("i915", "xe", "amdgpu", "radeon", "nouveau", "virtio_gpu", "vmwgfx")
# The wallpaper's word on the driver, kept between logins: only a program that draws can tell.
NO_DRIVER = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "digitalis" / "no-graphics-driver"
PANEL_CONNECTORS = ("eDP", "LVDS", "DSI")      # how a built-in screen's port begins


def read(path: Path, default: str = "") -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return default


# ───────────────────────────────────────────────────────────────── GPUs
def no_driver() -> bool:
    """Return whether the graphics had no driver when the wallpaper last drew, so that the processor draws."""
    return NO_DRIVER.exists()


def note_driver(renderer: str) -> bool:
    """Note what draws, by OpenGL's name for it. Return no_driver()."""
    # What Mesa calls its drivers that draw without a graphics card.
    software = any(name in renderer for name in ("llvmpipe", "softpipe", "swrast"))
    with contextlib.suppress(OSError):
        if software != no_driver():
            NO_DRIVER.parent.mkdir(parents=True, exist_ok=True)
            NO_DRIVER.write_text(renderer + "\n") if software else NO_DRIVER.unlink()
    return software


@functools.cache
def gpus() -> tuple[dict, ...]:
    """Return every GPU that has a DRM card node, the one that drives the screens first.

    The keys are pci, card, vendor, driver, boot_vga, panel and connected. `panel` is True for the
    GPU wired to the built-in panel (eDP, LVDS or DSI). `connected` lists its connected ports.
    """
    found = []
    for card in sorted(DRM.glob("card[0-9]*")):
        if "-" in card.name:
            continue
        dev = card / "device"
        try:
            pci = dev.resolve().name
            driver = (dev / "driver").resolve().name
        except OSError:
            continue
        connected = []
        for con in sorted(DRM.glob(f"{card.name}-*")):
            if read(con / "status") == "connected":
                connected.append(con.name.split("-", 1)[1])
        found.append({
            "pci": pci,
            "card": card.name,
            "vendor": VENDORS.get(read(dev / "vendor"), read(dev / "vendor")),
            "driver": DRIVER_NAMES.get(driver, driver),
            "boot_vga": read(dev / "boot_vga") == "1",
            "panel": any(c.startswith(PANEL_CONNECTORS) for c in connected),
            "connected": connected,
        })
    found.sort(key=lambda g: (not g["panel"], not g["boot_vga"], not g["connected"], g["card"]))
    return tuple(found)


def panel_port() -> str:
    """Return the port of the built-in screen, such as eDP-1, or "" without one."""
    return next((port for gpu in gpus() for port in gpu["connected"] if port.startswith(PANEL_CONNECTORS)), "")


def display_gpu() -> dict | None:
    """Return the GPU that draws the desktop, or None.

    That is the one wired to the built-in panel, else the one the firmware booted on, else the
    first with a screen connected.
    """
    g = gpus()
    return g[0] if g else None


def discrete_gpu() -> dict | None:
    """Return a second GPU that doesn't drive the screens, NVIDIA's first. None without one."""
    disp = display_gpu()
    rest = [g for g in gpus() if g is not disp]
    rest.sort(key=lambda g: g["vendor"] != "nvidia")
    return rest[0] if rest else None


def hybrid_nvidia() -> bool:
    """Return whether Mesa draws the desktop with an NVIDIA card beside it.

    Then the widgets have to keep away from NVIDIA's driver, or they would wake the card and keep
    it awake.
    """
    disp, dis = display_gpu(), discrete_gpu()
    return bool(disp and dis and disp["driver"] in MESA_DRIVERS and dis["vendor"] == "nvidia")


def pci_node(gpu: dict | None) -> Path | None:
    """Return the GPU's PCI device in sysfs, which has power/runtime_status."""
    return PCI / gpu["pci"] if gpu else None


def by_path(gpu: dict | None) -> Path | None:
    """Return the /dev/dri/by-path link of the GPU's card. Card numbers change between boots."""
    if not gpu:
        return None
    p = Path(f"/dev/dri/by-path/pci-{gpu['pci']}-card")
    return p if p.exists() else None


MESA_EGL = Path("/usr/share/glvnd/egl_vendor.d/50_mesa.json")
VA_DRIVERS = {"i915": "iHD", "xe": "iHD", "amdgpu": "radeonsi", "radeon": "r600"}
MESA_VK = {"i915": ("intel_icd", "intel_hasvk_icd"), "xe": ("intel_icd",), "amdgpu": ("radeon_icd",)}


def igpu_env(base: dict | None = None) -> dict:
    """Return an environment in which GL, Vulkan and VA-API use the GPU of the screens.

    A decoder, a render helper or a GL check needs it to keep off NVIDIA's driver. The variables
    are set again whatever `base` (or this process) has: child_env() in env.py removes the one for
    EGL, and a shell has none. Without a hybrid NVIDIA card, only VA-API's driver is set.
    """
    env = dict(os.environ if base is None else base)
    gpu = display_gpu() or {}
    drv = gpu.get("driver", "")
    if drv in VA_DRIVERS:
        env["LIBVA_DRIVER_NAME"] = VA_DRIVERS[drv]
    if hybrid_nvidia():
        if MESA_EGL.exists():
            env["__EGL_VENDOR_LIBRARY_FILENAMES"] = str(MESA_EGL)
        icds = [f"/usr/share/vulkan/icd.d/{n}.json" for n in MESA_VK.get(drv, ())]
        icds = [i for i in icds if os.path.exists(i)]
        if icds:
            env["VK_DRIVER_FILES"] = env["VK_ICD_FILENAMES"] = ":".join(icds)
        else:
            env["VK_LOADER_DRIVERS_DISABLE"] = "*nvidia*"
        env["CUDA_VISIBLE_DEVICES"] = ""          # nothing here may start CUDA
    env.pop("LD_PRELOAD", None)
    return env


def render_node(gpu: dict | None = None) -> Path | None:
    """Return a GPU's render node (such as /dev/dri/renderD128), by default of the screens' GPU.

    Give it to each video decoder and GL helper. Without it, VA-API, Mesa and GStreamer's va plugin
    try every node in turn, also the discrete GPU's. The by-path link is resolved, so a sandbox can
    bind the node alone.
    """
    gpu = gpu if gpu is not None else display_gpu()
    if not gpu:
        return None
    p = Path(f"/dev/dri/by-path/pci-{gpu['pci']}-render")
    try:
        node = p.resolve(strict=True)
    except OSError:
        return None
    return node if node.name.startswith("renderD") else None


def _pci_ids_name(vendor_id: str, device_id: str) -> str:
    """Return the device's name from the PCI ID database (pciutils or hwdata), "" if unknown."""
    v, d = vendor_id.removeprefix("0x").lower(), device_id.removeprefix("0x").lower()
    for db in (Path("/usr/share/misc/pci.ids"), Path("/usr/share/hwdata/pci.ids")):
        try:
            with db.open(encoding="utf-8", errors="replace") as f:
                in_vendor = False
                for line in f:
                    if line.startswith(v + " "):
                        in_vendor = True
                    elif in_vendor:
                        if line.startswith("\t" + d + " "):
                            return line.split(None, 1)[1].strip()
                        if line[:1] not in ("\t", "#", "\n"):
                            return ""
        except OSError:
            continue
    return ""


@functools.cache
def gpu_name(pci: str) -> str:
    """Return a short name for the GPU at this PCI address, such as "RTX 5090". "" if unknown.

    This doesn't wake the GPU.
    """
    info = Path(f"/proc/driver/nvidia/gpus/{pci}/information")
    for line in read(info).splitlines():
        if line.startswith("Model:"):
            name = line.split(":", 1)[1].strip()
            for junk in ("NVIDIA ", "GeForce ", " Laptop GPU", " Graphics"):
                name = name.replace(junk, " ")
            return " ".join(name.split())
    dev = PCI / pci
    name = _pci_ids_name(read(dev / "vendor"), read(dev / "device"))
    if "[" in name and "]" in name:                  # as in "AD107M [GeForce RTX 4060 Max-Q / Mobile]"
        inner, outer = name[name.index("[") + 1:name.index("]")], name[:name.index("[")].strip()
        # Intel's brackets say only "Intel Graphics". The codename before them says more.
        name = outer if read(dev / "vendor") == "0x8086" and outer else inner
    return " ".join(name.replace("GeForce ", "").split())[:28]


def runtime_status(gpu: dict | None) -> str:
    """Return "suspended", "active" and so on, "" if unknown. This never wakes the GPU."""
    node = pci_node(gpu)
    return read(node / "power" / "runtime_status") if node else ""


# ───────────────────────────────────────────────────────────────── power
def batteries() -> list[Path]:
    """Return the machine's own batteries. Those of a mouse or headset have the scope Device."""
    out = []
    for d in sorted(POWER.glob("*")):
        if read(d / "type") == "Battery" and read(d / "scope") != "Device" and (d / "capacity").exists():
            out.append(d)
    return out


def on_battery() -> bool:
    """Return whether the machine runs from its own battery.

    A machine without a battery doesn't, nor does one with a Mains or USB supply online. If there
    is no supply to ask, the status of the batteries decides.
    """
    bats = batteries()
    if not bats:
        return False
    supplies = [d for d in POWER.glob("*") if read(d / "type") in ("Mains", "USB", "USB_C", "USB_PD")]
    if any(read(d / "online") == "1" for d in supplies):
        return False
    if supplies:
        return True
    return any(read(b / "status") == "Discharging" for b in bats)


def on_ac() -> bool:
    return not on_battery()


def battery() -> tuple[int, str] | None:
    """Return (percent, status) over all batteries, or None without one.

    The percentage is weighted by capacity if the batteries tell it. The status is the kernel's:
    "Discharging", "Charging", "Not charging", "Full".
    """
    pcts, weights, statuses = [], [], []
    for b in batteries():
        try:
            pcts.append(int(read(b / "capacity")))
        except ValueError:
            continue
        full = read(b / "energy_full") or read(b / "charge_full")
        weights.append(int(full) if full.isdigit() and int(full) > 0 else 1)
        statuses.append(read(b / "status"))
    if not pcts:
        return None
    pct = round(sum(p * w for p, w in zip(pcts, weights, strict=True)) / sum(weights))
    for s in ("Discharging", "Charging", "Not charging", "Full"):
        if s in statuses:
            return pct, s
    return pct, statuses[0] if statuses else ""


# ───────────────────────────────────────────────────────────────── panel, sensors
def backlight() -> Path | None:
    """Return the built-in panel's backlight, or None.

    The kernel's documentation prefers firmware, then platform, then raw.
    """
    rank = {"firmware": 0, "platform": 1, "raw": 2}
    devs = [d for d in Path("/sys/class/backlight").glob("*") if (d / "max_brightness").exists()]
    devs.sort(key=lambda d: (rank.get(read(d / "type"), 3), d.name))
    return devs[0] if devs else None


# The hwmon drivers that report the CPU package, best first, and the label of the reading to take.
CPU_SENSORS = (("coretemp", ("Package id 0",)), ("k10temp", ("Tctl", "Tdie")), ("zenpower", ("Tdie", "Tctl")),
               ("cpu_thermal", ()), ("acpitz", ()))


@functools.cache
def cpu_temp_input() -> Path | None:
    """Return the temp*_input file of the CPU package's sensor, or None. See CPU_SENSORS."""
    mons = {}
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        mons.setdefault(read(h / "name"), h)
    for name, labels in CPU_SENSORS:
        h = mons.get(name)
        if not h:
            continue
        for lab in labels:
            for f in sorted(h.glob("temp*_label")):
                if read(f) == lab:
                    return f.with_name(f.name.replace("_label", "_input"))
        if (h / "temp1_input").exists():
            return h / "temp1_input"
    return None


def cpu_temp() -> float | None:
    """Return the CPU package's temperature in °C, or None without a sensor."""
    f = cpu_temp_input()
    try:
        return int(read(f)) / 1000 if f else None
    except ValueError:
        return None


def power_profile() -> str:
    """Return the active power profile, or "" if it is unknown.

    Asks the daemon over D-Bus, 0.25 ms. `powerprofilesctl get` is a Python program that takes 70 ms
    of CPU, too much for every 2 s. It is the fallback.
    """
    from gi.repository import Gio, GLib                  # late, both: `digitalis` loads this module too
    from .jobs import out
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        for name, path in (("net.hadess.PowerProfiles", "/net/hadess/PowerProfiles"),
                           ("org.freedesktop.UPower.PowerProfiles", "/org/freedesktop/UPower/PowerProfiles")):
            try:
                p = bus.call_sync(name, path, "org.freedesktop.DBus.Properties", "Get",
                                  GLib.Variant("(ss)", (name, "ActiveProfile")), GLib.VariantType("(v)"),
                                  Gio.DBusCallFlags.NONE, 500, None).unpack()[0]
                if isinstance(p, str) and p:
                    return p
            except GLib.Error:
                continue
    except GLib.Error:
        pass
    return out("powerprofilesctl", "get", timeout=3).strip()


def busy_pct(a, b) -> float:
    """Return how busy a CPU was between two psutil.cpu_times() readings, in %.

    Counts as psutil.cpu_percent does: user time includes guest time, and iowait is idle. But that
    keeps its last reading for each thread, so the first call on another thread says 0 %.
    """
    d = {f: max(0.0, getattr(b, f) - getattr(a, f)) for f in b._fields}
    total = sum(d.values()) - d.get("guest", 0.0) - d.get("guest_nice", 0.0)
    idle = d.get("idle", 0.0) + d.get("iowait", 0.0)
    return round(100 * (total - idle) / total, 1) if total > 0 else 0.0


# ───────────────────────────────────────────────────────────────── network
ROUTES = Path("/proc/net/route"), Path("/proc/net/ipv6_route")


def default_iface() -> str | None:
    """Return the network interface of the default route: IPv4's, else IPv6's, else None."""
    v4, v6 = ROUTES
    for f in map(str.split, read(v4).splitlines()[1:]):
        if len(f) > 2 and f[1] == "00000000":
            return f[0]
    # A line has: destination, length of its prefix, source, length of its prefix, next hop, metric,
    # …, interface. The kernel also keeps such a line for lo, which leads nowhere.
    found = [(int(f[5], 16), f[-1]) for f in map(str.split, read(v6).splitlines())
             if len(f) > 9 and f[:2] == ["0" * 32, "00"] and f[-1] != "lo"]
    return min(found)[1] if found else None


# ───────────────────────────────────────────────────────────────── the lot
def summary() -> dict:
    """Return what `digitalis status` and the installer show."""
    disp, dis = display_gpu(), discrete_gpu()
    return {
        "display_gpu": disp and {**disp, "name": gpu_name(disp["pci"])},
        "discrete_gpu": dis and {**dis, "name": gpu_name(dis["pci"]), "state": runtime_status(dis)},
        "hybrid_nvidia": hybrid_nvidia(),
        "batteries": [b.name for b in batteries()],
        "on_battery": on_battery(),
        "backlight": (bl := backlight()) and bl.name,
        "cpu_sensor": (t := cpu_temp_input()) and str(t),
        "arch": os.uname().machine,
    }


if __name__ == "__main__":
    import json
    print(json.dumps(summary(), indent=1, default=str))
