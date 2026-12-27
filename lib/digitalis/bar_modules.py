"""`digitalis waybar MODULE`: the bar's readings, as a stream or as one answer.

A stream prints a JSON line when its module changes: Waybar repaints the bar for each line, also
for the same one. A module with empty text is left out of the bar.
"""
from __future__ import annotations

import contextlib
import html
import json
import os
import re
import sys
import time
from pathlib import Path

from .base import CURRENT, hw, usage
from .proc import have, running_pid
from .state import kbd_layers, load_state
from .palette import bar_mode
from .gpu import dgpu_reader
from .kbd import kbd_present
from .ollama import ollama_loaded
from .bar_text import bar_colors, bar_fit, bar_folder, bar_gone, FileWatch, pango_gap, text_width, wb_label
from .bar_media import wb_media
from .claude import bar_figure, claude_present, claude_usage

from common import labels                 # base has put widgets/ on sys.path
from common.hw import default_iface


def wb_gpu() -> dict:
    """Return the discrete GPU's reading: off (asleep), on (awake but unused), or its load.

    Reading it doesn't wake the GPU.
    """
    reader = dgpu_reader()
    if reader is None:
        return {"text": "", "class": "none"}
    state, _holders, r = reader()
    if state == "suspended":
        return {"text": f"{wb_label('GPU', True)} off", "class": "sleeping"}
    if state == "active" and r and None not in (r["temp"], r["util"]):
        t, u = r["temp"], r["util"]
        return {"text": f"{wb_label('GPU')} {u:.0f}%", "class": "hot" if t >= 80 else "busy", "percentage": round(u)}
    return {"text": f"{wb_label('GPU', True)} {'on' if state == 'active' else '—'}", "class": "awake"}


def wb_ollama() -> dict:
    if not have("ollama"):
        return {"text": "", "class": "none"}          # not installed
    models = ollama_loaded()
    if models is None:
        return {"text": f"{wb_label('LLM', True)} off", "class": "down"}
    if not models:
        return {"text": f"{wb_label('LLM', True)} idle", "class": "idle"}
    m = models[0]
    name = str(m.get("name", "?")).split(":")[0].split("/")[-1]
    if len(name) > 10:                          # for example Qwen3.6-35B-A3B becomes Qwen3.6
        name = name[:11].rsplit("-", 1)[0] if "-" in name[1:11] else name[:10]
    return {"text": f"{wb_label('LLM')} {html.escape(name, quote=False)}", "class": "loaded", "model": name}


def wb_ollama_stream() -> None:
    """Stream the local model's reading. One process costs less than a Python every 10 s."""
    last, out, due = None, {}, 0.0
    # A change of the room wakes the loop, but Ollama isn't asked sooner for that.
    room = FileWatch(bar_folder() / "fit")
    while True:
        try:
            if time.monotonic() >= due:
                out = wb_ollama()
                # Ollama writes each request to the journal, so ask no more often than this. If it
                # isn't installed, look now and then.
                due = time.monotonic() + (30 if out.get("class") != "none" else 120)
        except Exception as e:  # noqa: BLE001
            print(f"waybar ollama: {e!r}", file=sys.stderr, flush=True)
            out, due = {"text": f"{wb_label('LLM', True)} \u2007—", "class": "down"}, time.monotonic() + 30
        show = {"text": ""} if "llm" in bar_fit()[1] else out if claude_present() else {**out, "class": [out["class"], "lead"]}
        if show != last:
            try:
                print(json.dumps(show), flush=True)
            except BrokenPipeError:
                return
            last = show
        elif bar_gone():
            return
        room.wait(max(0.1, due - time.monotonic()))


class Slot:
    """The room that a figure has on the bar, so that its neighbours hold still.

    It grows at once and shrinks only after HOLD seconds of narrower figures. It isn't kept at the
    widest figure for good, because that reads as an uneven gap.
    """
    HOLD = 30.0

    def __init__(self, least: str) -> None:
        self.least = least
        self.px = self.lately = 0.0            # the room now, and the most needed since `since`
        self.since = 0.0

    def pad(self, text: str, last: bool = False) -> str:
        """Return the space to put after `text`. `last` means that it ends the module's line."""
        now, px = time.monotonic(), max(text_width(text), text_width(self.least))
        if px >= self.px:
            self.px, self.lately, self.since = px, 0.0, now
        else:
            self.lately = max(self.lately, px)
            if now - self.since >= self.HOLD:
                self.px, self.lately, self.since = self.lately, 0.0, now
        gap = self.px - text_width(text)
        return pango_gap(gap, "end" if last else "") if gap > 0.01 else ""


# The figures of the system module, in their order: the key, the label, and the room it has at least.
# Those that can give way alone are in READINGS too (widgets/common/tabs.py).
SYSTEM = (("cpu", "CPU", "88%"), ("mem", "MEM", "88%"), ("temp", "TEMP", "88°"), ("igpu", "IGPU", "88%"), ("dgpu", "DGPU", "off"))


class SystemFigures:
    """Reads the figures of SYSTEM."""

    def __init__(self) -> None:
        from common.igpu import Meter
        self.temp_file = hw().cpu_temp_input()       # None on a virtual machine, for example
        self.last_cpu = self.cpu_times()
        self.igpu = Meter()
        self.igpu.read()
        self.dgpu, self.dgpu_at = None, -1e9

    @staticmethod
    def cpu_times() -> tuple[int, int]:
        v = [int(x) for x in Path("/proc/stat").read_text().split("\n", 1)[0].split()[1:]]
        return sum(v), v[3] + v[4]

    def read(self) -> dict[str, tuple[str, str]]:
        """Return the text and the level ("", "warn", "bad" or "dim") of each figure that this computer has."""
        now = self.cpu_times()
        total, idle = (a - b for a, b in zip(now, self.last_cpu, strict=True))
        self.last_cpu = now
        cpu = round(100 * (1 - idle / total)) if total > 0 else 0
        mi = dict((ln.split(":")[0], int(ln.split()[1])) for ln in Path("/proc/meminfo").read_text().splitlines()
                  if ln.split(":")[0] in ("MemTotal", "MemAvailable"))
        mem = round(100 * (1 - mi["MemAvailable"] / mi["MemTotal"]))
        out = {"cpu": (f"{cpu}%", labels.level("cpu", cpu)), "mem": (f"{mem}%", labels.level("mem", mem))}
        if self.temp_file:
            with contextlib.suppress(OSError):
                temp = round(int(self.temp_file.read_text()) / 1000)
                out["temp"] = f"{temp}°", labels.level("temp", temp)
        if (ig := self.igpu.read()) is not None:
            out["igpu"] = f"{ig[0]}%", labels.level("igpu", ig[0])
        if dgpu_reader() is not None and time.monotonic() - self.dgpu_at >= 5:
            self.dgpu_at = time.monotonic()
            g = wb_gpu()
            self.dgpu = g["text"].rsplit(" ", 1)[-1], {"hot": "warn", "sleeping": "dim", "awake": "dim"}.get(g["class"], "")
        if self.dgpu:
            out["dgpu"] = self.dgpu
        return out


def wb_system() -> None:
    """Stream the figures of SYSTEM every 2 s, as one module with one panel.

    Each value is coloured by its own level and keeps its width (Slot). On a bar short of room,
    parts are left out (bar_fit). IGPU matters because that GPU draws the desktop, so its load is
    what shows as lag. While the screen is locked or all are off, nothing is read.
    """
    from .iridium import drift_held
    from common.tabs import STEPS                       # late: only this module needs it
    GAP = "<span letter_spacing='16384'>\u200b</span>"      # 16 px between two readings
    slots = {key: Slot(least) for key, _label, least in SYSTEM}
    figures = SystemFigures()
    got: dict[str, tuple[str, str]] = {}
    prev = None
    col: dict = {}
    # When a mode switch or IRIDIUM rewrites the bar's colours, print the last reading in the new
    # ones at once. That doesn't move `due`: IRIDIUM does it three times a second, and a wait that
    # started over each time would never end in a reading.
    recolour = FileWatch(CURRENT / "waybar.css", bar_folder() / "fit")
    due = time.monotonic() + 2.0
    away, rested = bar_fit()[1], False
    while True:
        woken = recolour.wait(max(0.0, due - time.monotonic()))
        was, away = away, bar_fit()[1]
        if woken and away == was and prev is not None and time.monotonic() < due:
            new = bar_colors()
            swap = {col[k]: new[k] for k in ("warn", "error", "fg_dim") if col.get(k) and new.get(k)}
            text = re.sub(r"foreground='(#[0-9a-fA-F]{6})'",
                          lambda mo: f"foreground='{swap.get(mo.group(1), mo.group(1))}'", prev["text"])
            col = new
            if text != prev["text"]:
                prev = {**prev, "text": text}
                try:
                    print(json.dumps(prev), flush=True)
                except BrokenPipeError:
                    return
            continue
        # If only the room has changed, draw the same readings again.
        if not (woken and away != was and prev is not None):
            due = time.monotonic() + 2.0
            if prev is not None and drift_held() in ("locked", "screen off"):
                rested = True
                if bar_gone():
                    return
                continue
            got = figures.read()
            if rested:                         # that one was an average since the rest began
                rested, due = False, time.monotonic() + 1.0
                continue
        col = bar_colors()

        def part(label, value, state):         # label and value share one colour
            text = f"{wb_label(label, state == 'dim')} {value}"
            c = {"warn": col.get("warn"), "bad": col.get("error"), "dim": col.get("fg_dim")}.get(state)
            return f"<span foreground='{c}'>{text}</span>" if c else text
        # CPU and MEM go together, as "system".
        shown = [(key, "GPU" if key == "dgpu" and not figures.igpu.found else label, *got[key]) for key, label, _least in SYSTEM
                 if key in got and (key if key in STEPS else "system") not in away]
        text = GAP.join(part(label, value, state) + slots[key].pad(value, last=key == shown[-1][0]) for key, label, value, state in shown)
        # The whole module has the class of the processor, the memory and the temperature.
        worst = max((got[key][1] for key in ("cpu", "mem", "temp") if key in got), key=["", "warn", "bad"].index)
        out = {"text": text, "class": {"": "ok", "bad": "crit"}.get(worst, worst), "percentage": int(got["cpu"][0][:-1])}
        if out != prev:
            try:
                print(json.dumps(out), flush=True)
            except BrokenPipeError:
                return
            prev = out
        elif bar_gone():
            return


def rate_short(bps: float) -> str:
    """Return a rate in at most four characters: 0K, 34K, 340K, 1.2M, 12M."""
    k = bps / 1024
    if k < 999.5:
        return f"{k:.0f}K"
    m = k / 1024
    return f"{m:.1f}M" if m < 9.95 else f"{m:.0f}M"


def wb_net() -> None:
    """Stream the download and upload rates of the default route every 2 s.

    Each rate keeps its width (Slot). On a bar short of room the reading is only on or off
    (bar_fit).
    """
    down_slot, up_slot = Slot("88K"), Slot("8K")
    prev, ema, last = None, [0.0, 0.0], None
    room = FileWatch(bar_folder() / "fit")

    def arrow(glyph):
        return f"<span alpha='55%' size='90%'>{glyph}</span>"
    while True:
        iface, away = default_iface(), bar_fit()[1]
        if not iface:
            out, prev, ema = {"text": f"{wb_label('NET', True)} off", "class": "off"}, None, [0.0, 0.0]
        else:
            now = time.monotonic()
            stats = Path("/sys/class/net") / iface / "statistics"
            try:
                cur = [int((stats / "rx_bytes").read_text()), int((stats / "tx_bytes").read_text())]
            except (OSError, ValueError):
                cur = None                   # the next rate covers the time since the last good reading
            if prev and prev[0] != iface:
                prev, ema = None, [0.0, 0.0]
            if cur and prev and now > prev[2]:
                for i in (0, 1):
                    ema[i] += (max(0.0, (cur[i] - prev[1][i]) / (now - prev[2])) - ema[i]) * 0.6
            if cur:
                prev = (iface, cur, now)
            kind = "wifi" if (Path("/sys/class/net") / iface / "wireless").exists() else "wired"
            down, up = rate_short(ema[0]), rate_short(ema[1])
            idle = ema[0] < 1024 and ema[1] < 1024
            out = {"text": f"{wb_label('NET', idle)} {arrow('↓')}{down}{down_slot.pad(down)} {arrow('↑')}{up}{up_slot.pad(up, last=True)}",
                   "class": [kind, "idle" if idle else "busy"]}
            if "rates" in away:
                out = {"text": f"{wb_label('NET')} on", "class": kind}
        if "net" in away:
            out = {"text": "", "class": "none"}
        if out != last:
            try:
                print(json.dumps(out), flush=True)
            except BrokenPipeError:          # the bar has ended, and a new one starts this again
                return
            last = out
        elif bar_gone():
            return
        room.wait(2)


def wb_claude() -> dict:
    if not claude_present():
        return {"text": "", "class": "none"}
    if "claude" in bar_fit()[1]:
        return {"text": "", "class": "none"}
    u = claude_usage()
    w = u.get("week")
    if not (figure := bar_figure(u)):
        return {"text": f"{wb_label('CLAUDE', True)} \u2007—", "class": "none"}      # a figure space keeps the dash off the label
    stale = bool(u.get("stale"))
    return {"text": f"{wb_label('CLAUDE', stale)} {figure}", "percentage": round(w or 0),
            "class": "none" if stale else {"": "ok", "bad": "crit"}.get(lev := labels.level("plan", w), lev)}


def wb_kbd() -> dict:
    if not kbd_present() or "kbd" in bar_fit()[1]:
        return {"text": "", "class": "none"}          # no such keyboard, or no room
    st = load_state()
    on = st.get("kbd_on") and running_pid("kbd")
    layers = kbd_layers(st.get("kbd", "flow"))
    shown = ["cpu load" if n == "heat" else n for n in layers]
    name = "+".join(shown) if len(shown) <= 2 else f"{shown[0]} +{len(shown) - 1}"
    lit = bool(on and layers)
    return {"text": f"{wb_label('KBD', not lit)} {(name or 'off') if on else '—'}", "class": "fx" if lit else "off"}


def wb_screens() -> dict:
    """Return the screen icon, with the number of screens if there is more than one."""
    if "screens" in bar_fit()[1]:
        return {"text": "", "class": "none"}
    from .display import hypr_outputs                    # late: only this module of the bar needs it
    on = sum(not o.get("disabled") for o in hypr_outputs())
    return {"text": wb_label("\U000f0379") + (f"  {on}{labels.unseen(' screens')}" if on > 1 else labels.unseen(" one screen"))}


def wb_mode() -> dict:
    """Return the mode tab from the palette, for a start before its file exists."""
    return json.loads(bar_mode()[1])


def wb_perf() -> dict:
    """Return PERF while performance mode is on, by hand or through GameMode."""
    if load_state()["perf"]:
        return {"text": "PERF", "class": "on"}
    return {"text": "", "class": "off"}


TRAY_INLINE = 3            # icons outside the drawer (waybar-style.css)
WB_STREAMS = {"media": wb_media, "net": wb_net, "system": wb_system, "ollama": wb_ollama_stream}
WB_ONCE = {"gpu": wb_gpu, "mode": wb_mode, "perf": wb_perf, "claude": wb_claude, "kbd": wb_kbd, "screens": wb_screens}


def cmd_waybar(args: list[str]) -> None:
    if len(args) != 1 or args[0] not in (*WB_STREAMS, *WB_ONCE, "transport", "tray"):
        usage("waybar")
    if args[0] in WB_STREAMS:
        return WB_STREAMS[args[0]]()
    if args[0] == "tray":
        # The number on the tray's drawer: how many icons are beyond TRAY_INLINE (+2). An empty text
        # hides the handle, also for one icon more: that stands in its place (waybar-style.css).
        # The count comes from Waybar's own tray watcher, read when that signals a change or
        # restarts, or an icon's status changes: a passive one isn't on the bar. exec leaves no
        # Python behind, only dbus-monitor, asleep in between.
        watcher, icon = "org.kde.StatusNotifierWatcher", "org.kde.StatusNotifierItem"
        os.execvp("sh", ["sh", "-c", f"""
say() {{
  n=-{TRAY_INLINE}
  for item in $(busctl --user get-property {watcher} /StatusNotifierWatcher {watcher} RegisteredStatusNotifierItems 2>/dev/null | cut -d' ' -f3- | tr -d '"'); do
    case $item in */*) path=/${{item#*/}} ;; *) path=/StatusNotifierItem ;; esac
    case $(busctl --user --timeout=2 get-property "${{item%%/*}}" "$path" {icon} Status 2>/dev/null) in *[Pp]assive*) ;; *) n=$((n + 1)) ;; esac
  done
  if [ "$n" -gt 1 ]; then t="+$n"; else t=; fi
  [ "$t" = "$last" ] || printf '{{"text":"%s"}}\n' "$t" || exit 0
  last=$t
}}
last=-; say
dbus-monitor --session "type='signal',interface='{watcher}'" "type='signal',interface='{icon}',member='NewStatus'" \
    "type='signal',sender='org.freedesktop.DBus',member='NameOwnerChanged',arg0='{watcher}'" 2>/dev/null |
while read -r kind _; do [ "$kind" = signal ] && say; done"""])
    if args[0] == "transport":
        # The previous, play and next buttons: the player's status as JSON lines from playerctl. An
        # empty line, for no player, becomes empty text, which hides the button. exec as above.
        fmt = '{"text":"{{status}}","alt":"{{status}}","class":"{{lc(status)}}"}'
        os.execvp("sh", ["sh", "-c", f"playerctl --follow metadata --format '{fmt}' 2>/dev/null"
                                     " | sed -u 's/^$/{\"text\":\"\"}/'"])
    try:
        out = WB_ONCE[args[0]]()
    except Exception as e:  # noqa: BLE001 - a failed reading must not break the bar
        print(f"waybar {args[0]}: {e!r}", file=sys.stderr, flush=True)
        # The mode tab keeps its place. PERF shows only if performance mode is known to be on.
        out = {"text": {"perf": "", "mode": "—"}.get(args[0], f"{wb_label(args[0].upper(), True)} \u2007—"), "class": "off"}
    print(json.dumps(out), flush=True)
