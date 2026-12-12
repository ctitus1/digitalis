"""Names, formatters and motion values shared by the quick panels, the console and the prompt.

One thing has one name on every surface: the wallpaper scenes, the screen effects, what the battery
is doing, how a rate, a memory figure or a duration is written. The CLI's menu can import the same tables
(`sys.path` + `from common import labels`), so a rename happens in one place.
"""
from __future__ import annotations

import time
from pathlib import Path

from common import hw  # the machine's GPUs, read from sysfs (nothing woken)

SEP = " · "                                   # the one separator, single spaces

# the order Super+T and `digitalis theme toggle` cycle in (bin/digitalis: BUILTIN_MODES). The last,
# IRIDIUM, walks the spectrum: a built-in all the same, with no hue of its own to edit
BUILTIN_MODES = ("orange", "green", "purple", "blue", "pink", "rainbow")

# wallpaper scenes and screen effects: state.json's id, then the name people see
WALLS = (("lidar", "LiDAR"), ("highway", "Highway"), ("rain", "Rain"), ("soundbar", "Soundbar"), ("powder", "Powder"))
FX = (("off", "Off"), ("crt", "CRT"), ("phosphor", "Bloom"), ("chroma", "Chromatic"), ("glitch", "Glitch"))

BATTERY = {"Discharging": "on battery", "Charging": "charging", "Full": "full", "Not charging": "plugged in"}

# motion: a card arriving (drop, cross-fade, glide, dim) and a card leaving. The stylesheets carry the
# same numbers (templates/hud.css: --panel), and their hover feedback (--fast, 120 ms), which no code moves.
PANEL_MS = 150
EXIT_MS = 70


def mode_name(m: dict | None, fallback: str = "") -> str:
    """A mode as it is named everywhere, the bar's mode tab first: its glyph, then its label
    ("◢ SODIUM"). `m` is the mode's entry in palette.json; without one, the fallback in capitals."""
    m = m or {}
    return f"{m.get('glyph') or '◢'} {m.get('label') or fallback.upper()}"


def mode_markup(m: dict | None, fallback: str = "") -> str:
    """mode_name as Pango markup in the mode's own accent (primary_text, the tab's colour): a list of
    modes shows each in its colour, whatever mode is on. Plain where the palette has no colour."""
    name = mode_name(m, fallback).replace("&", "&amp;").replace("<", "&lt;")
    col = (m or {}).get("primary_text")
    return f'<span foreground="{col}">{name}</span>' if col else name


def battery_word(status: str) -> str:
    """sysfs' status in the words every surface uses ("Discharging" is "on battery")."""
    return BATTERY.get(status, status.lower() or "unknown")


def human_rate(bps: float) -> str:
    """'2.3 M/s': one decimal under 100, none above, binary steps."""
    bps = max(0.0, bps)
    if bps < 1024:
        return f"{bps:.0f} B/s"
    for unit in ("K", "M", "G"):
        bps /= 1024
        if bps < 1024 or unit == "G":
            return f"{bps:.0f} {unit}/s" if bps >= 100 else f"{bps:.1f} {unit}/s"
    return ""


def rates(rx: float, tx: float) -> str:
    return f"↓ {human_rate(rx)}   ↑ {human_rate(tx)}"


def gib(used: float, total: float | None = None) -> str:
    """'21.4 / 62.5 GiB' (bytes in), or '0.3 GiB' for one figure."""
    g = 1 << 30
    return f"{used / g:.1f} GiB" if total is None else f"{used / g:.1f} / {total / g:.1f} GiB"


def span(seconds: float) -> str:
    """A duration, written one way on every surface: '6d 14h', '16h 08m', '12m'. (A track's position
    is a clock, not a duration: mmss.)"""
    s = max(0, int(seconds))
    d, rem = divmod(s, 86400)
    h, rem = divmod(rem, 3600)
    if d:
        return f"{d}d {h}h"
    if h:
        return f"{h}h {rem // 60:02d}m"
    return f"{max(1, rem // 60) if s else 0}m"         # under a minute still reads as "1m", not "0m"


def mmss(seconds: float) -> str:
    """'3:07', or '1:02:05' from an hour up."""
    s = max(0, int(seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def discrete_gpu() -> Path | None:
    """The discrete GPU's sysfs PCI node (power/runtime_status and the rest): the GPU that doesn't
    drive the screens, NVIDIA's first (common/hw.py decides). None on a machine without one (the
    panels then leave it out)."""
    return hw.pci_node(hw.discrete_gpu())


def _int(path: Path | None) -> int | None:
    try:
        return int(path.read_text()) if path else None
    except (OSError, ValueError):
        return None


class IgpuMeter:
    """How busy the GPU that draws the desktop (common/hw.py: the one wired to the panel) is: the
    share of time its render engine was awake rather than asleep in RC6 between two reads, the figure
    intel_gpu_top shows. Read from sysfs, so no root and nothing is woken. Intel's i915 and xe; on any
    other GPU `found` is False and read() gives None (the panels then leave it out)."""

    def __init__(self) -> None:
        self.idle = self.freq = self.top = None
        self._last: tuple[float, int] | None = None
        gpu = hw.display_gpu()                      # the one wired to the panel, else the boot GPU
        if gpu is None:
            return
        card, driver = Path("/sys/class/drm") / gpu["card"], gpu["driver"]
        if driver == "i915":                # gt0 renders; gt1 (newer chips) only decodes video
            gt = card / "gt" / "gt0"
            if not gt.is_dir():              # older i915: one GT, its counters on the card
                self.idle, self.freq, self.top = (card / "power" / "rc6_residency_ms",
                                                  card / "gt_act_freq_mhz", card / "gt_RP0_freq_mhz")
            else:
                self.idle, self.freq, self.top = (gt / "rc6_residency_ms", gt / "rps_act_freq_mhz",
                                                  gt / "rps_RP0_freq_mhz")
        elif driver == "xe":
            gt = card / "device" / "tile0" / "gt0"
            self.idle, self.freq, self.top = (gt / "gtidle" / "idle_residency_ms",
                                              gt / "freq0" / "act_freq", gt / "freq0" / "rp0_freq")
        if self.idle is not None and not self.idle.exists():
            self.idle = None

    @property
    def found(self) -> bool:
        return self.idle is not None

    def read(self) -> tuple[int, int | None, int | None] | None:
        """(busy %, clock now in MHz, top clock in MHz) since the previous read; None on the first
        read, or without a GPU to read."""
        if self.idle is None:
            return None
        now, idle = time.monotonic(), _int(self.idle)
        if idle is None:
            return None
        last, self._last = self._last, (now, idle)
        if last is None or now - last[0] < 0.2:
            return None
        busy = 100 * (1 - (idle - last[1]) / ((now - last[0]) * 1000))
        return round(min(100.0, max(0.0, busy))), _int(self.freq), _int(self.top)
