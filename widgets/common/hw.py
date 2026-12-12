"""The machine, read from sysfs: which GPUs there are and which one drives the screens, whether the
power is from the wall, the batteries, the backlight and the CPU's temperature sensor.

Everything here reads files only. Nothing asks a GPU driver anything (no nvidia-smi, no EGL or Vulkan
enumeration, no lspci), so a discrete GPU that is asleep stays asleep. Every function copes with the
thing being absent: a desktop has no battery or backlight, a VM has one GPU and no sensors.

Shared by bin/digitalis and the widgets (`sys.path` + `from common import hw`).
"""
from __future__ import annotations

import functools
import os
from pathlib import Path

DRM = Path("/sys/class/drm")
PCI = Path("/sys/bus/pci/devices")
POWER = Path("/sys/class/power_supply")
VENDORS = {"0x8086": "intel", "0x10de": "nvidia", "0x1002": "amd"}
MESA_DRIVERS = ("i915", "xe", "amdgpu", "radeon", "nouveau", "virtio_gpu", "vmwgfx")
PANEL_CONNECTORS = ("eDP", "LVDS", "DSI")


def _read(path: Path) -> str:
    try:
        return path.read_text().strip()
    except OSError:
        return ""


# ───────────────────────────────────────────────────────────────── GPUs
@functools.cache
def gpus() -> tuple[dict, ...]:
    """Every GPU with a DRM card node: {"pci", "card", "vendor", "driver", "boot_vga", "panel",
    "connected"}, the one that drives the screens first. `panel` is True for the GPU wired to the
    built-in panel (an eDP/LVDS/DSI connector that is connected); `connected` lists its connected
    connectors."""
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
            if _read(con / "status") == "connected":
                connected.append(con.name.split("-", 1)[1])
        found.append({
            "pci": pci,
            "card": card.name,
            "vendor": VENDORS.get(_read(dev / "vendor"), _read(dev / "vendor")),
            "driver": driver,
            "boot_vga": _read(dev / "boot_vga") == "1",
            "panel": any(c.startswith(PANEL_CONNECTORS) for c in connected),
            "connected": connected,
        })
    found.sort(key=lambda g: (not g["panel"], not g["boot_vga"], not g["connected"], g["card"]))
    return tuple(found)


def display_gpu() -> dict | None:
    """The GPU that draws the desktop: the one wired to the built-in panel, else the one the
    firmware booted on, else the first with a screen connected."""
    g = gpus()
    return g[0] if g else None


def discrete_gpu() -> dict | None:
    """A second GPU that does not drive the screens (a hybrid laptop's dGPU), NVIDIA's first.
    None on a machine with one GPU."""
    disp = display_gpu()
    rest = [g for g in gpus() if g is not disp]
    rest.sort(key=lambda g: g["vendor"] != "nvidia")
    return rest[0] if rest else None


def hybrid_nvidia() -> bool:
    """Mesa draws the desktop and an NVIDIA card sits beside it: the case where our own surfaces
    must keep away from the NVIDIA driver, or they would wake the dGPU and keep it awake."""
    disp, dis = display_gpu(), discrete_gpu()
    return bool(disp and dis and disp["driver"] in MESA_DRIVERS and dis["vendor"] == "nvidia")


def pci_node(gpu: dict | None) -> Path | None:
    """The GPU's PCI device in sysfs (power/runtime_status and the rest)."""
    return PCI / gpu["pci"] if gpu else None


def by_path(gpu: dict | None) -> Path | None:
    """The stable /dev/dri/by-path link for the GPU's card (card numbers change between boots)."""
    if not gpu:
        return None
    p = Path(f"/dev/dri/by-path/pci-{gpu['pci']}-card")
    return p if p.exists() else None


def _pci_ids_name(vendor_id: str, device_id: str) -> str:
    """The device's name from the PCI ID database (pciutils or hwdata), '' if unknown."""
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
    """A short name for the GPU at this PCI address ("RTX 5090", "Arc Graphics", "Radeon 780M"),
    read without waking it. '' if unknown."""
    info = Path(f"/proc/driver/nvidia/gpus/{pci}/information")
    for line in _read(info).splitlines():
        if line.startswith("Model:"):
            name = line.split(":", 1)[1].strip()
            for junk in ("NVIDIA ", "GeForce ", " Laptop GPU", " Graphics"):
                name = name.replace(junk, " ")
            return " ".join(name.split())
    dev = PCI / pci
    name = _pci_ids_name(_read(dev / "vendor"), _read(dev / "device"))
    if "[" in name and "]" in name:                  # "AD107M [GeForce RTX 4060 Max-Q / Mobile]"
        inner, outer = name[name.index("[") + 1:name.index("]")], name[:name.index("[")].strip()
        # Intel's brackets hold a generic "Intel Graphics": the codename before them says more
        name = outer if _read(dev / "vendor") == "0x8086" and outer else inner
    return " ".join(name.replace("GeForce ", "").split())[:28]


def runtime_status(gpu: dict | None) -> str:
    """'suspended', 'active', … from runtime PM ('' if unknown). Reading it never wakes the GPU."""
    node = pci_node(gpu)
    return _read(node / "power" / "runtime_status") if node else ""


# ───────────────────────────────────────────────────────────────── power
def batteries() -> list[Path]:
    """The machine's own batteries (not a mouse's or a headset's: those have scope Device)."""
    out = []
    for d in sorted(POWER.glob("*")):
        if _read(d / "type") == "Battery" and _read(d / "scope") != "Device" and (d / "capacity").exists():
            out.append(d)
    return out


def on_battery() -> bool:
    """True only when the machine is running from its own battery: a desktop (no battery) is on
    the wall, and so is a laptop with any Mains/USB supply online. Without a supply that says
    either way, the batteries' own status decides."""
    bats = batteries()
    if not bats:
        return False
    supplies = [d for d in POWER.glob("*") if _read(d / "type") in ("Mains", "USB", "USB_C", "USB_PD")]
    if any(_read(d / "online") == "1" for d in supplies):
        return False
    if supplies:
        return True
    return any(_read(b / "status") == "Discharging" for b in bats)


def on_ac() -> bool:
    return not on_battery()


def battery() -> tuple[int, str] | None:
    """(percent, status) over every battery, weighted by capacity when the batteries say it;
    None without a battery. status is the kernel's ("Discharging", "Charging", "Full", …)."""
    pcts, weights, statuses = [], [], []
    for b in batteries():
        try:
            pcts.append(int(_read(b / "capacity")))
        except ValueError:
            continue
        full = _read(b / "energy_full") or _read(b / "charge_full")
        weights.append(int(full) if full.isdigit() and int(full) > 0 else 1)
        statuses.append(_read(b / "status"))
    if not pcts:
        return None
    pct = round(sum(p * w for p, w in zip(pcts, weights, strict=True)) / sum(weights))
    for s in ("Discharging", "Charging", "Not charging", "Full"):
        if s in statuses:
            return pct, s
    return pct, statuses[0] if statuses else ""


# ───────────────────────────────────────────────────────────────── panel, sensors
def backlight() -> Path | None:
    """The built-in panel's backlight, the kind the kernel docs say to prefer first: firmware,
    then platform, then raw. None on a desktop."""
    rank = {"firmware": 0, "platform": 1, "raw": 2}
    devs = [d for d in Path("/sys/class/backlight").glob("*") if (d / "max_brightness").exists()]
    devs.sort(key=lambda d: (rank.get(_read(d / "type"), 3), d.name))
    return devs[0] if devs else None


# hwmon drivers that report the CPU package, best first, with the label of the reading to take
CPU_SENSORS = (("coretemp", ("Package id 0",)), ("k10temp", ("Tctl", "Tdie")), ("zenpower", ("Tdie", "Tctl")),
               ("cpu_thermal", ()), ("acpitz", ()))


@functools.cache
def cpu_temp_input() -> Path | None:
    """The temp*_input file of the CPU package's sensor (Intel coretemp, AMD k10temp/zenpower, ARM
    cpu_thermal, else ACPI's zone). None if there is none."""
    mons = {}
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        mons.setdefault(_read(h / "name"), h)
    for name, labels in CPU_SENSORS:
        h = mons.get(name)
        if not h:
            continue
        for lab in labels:
            for f in sorted(h.glob("temp*_label")):
                if _read(f) == lab:
                    return f.with_name(f.name.replace("_label", "_input"))
        if (h / "temp1_input").exists():
            return h / "temp1_input"
    return None


def cpu_temp() -> float | None:
    """The CPU package temperature in °C, None without a sensor."""
    f = cpu_temp_input()
    try:
        return int(_read(f)) / 1000 if f else None
    except ValueError:
        return None


def hwmon_temp(name: str) -> float | None:
    """temp1 of the first hwmon called `name` (nvme, …) in °C."""
    for h in Path("/sys/class/hwmon").glob("hwmon*"):
        if _read(h / "name") == name:
            try:
                return int(_read(h / "temp1_input")) / 1000
            except ValueError:
                return None
    return None


def summary() -> dict:
    """What `digitalis status` and the installer show."""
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
