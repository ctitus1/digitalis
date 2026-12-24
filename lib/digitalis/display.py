"""The screens: the panel, a second one beside it, and what Super+P picks (`digitalis display`).

The choice becomes monitor rules in current/display.conf. hyprland.conf sources it after local.conf,
so the choice wins, and a reload keeps it.

Design: docs/decisions/0027-second-screen.md
"""
from __future__ import annotations

import re
import time
from pathlib import Path

from .base import CURRENT, usage, write_atomic
from .proc import notify
from .hypr import hypr_json, hyprctl, in_hyprland
from .state import fragment_lock, load_state, state_change
from .residents import osd_say

from common import hypr as ipc      # base has put widgets/ on sys.path
from common.hw import PANEL_CONNECTORS

DISPLAY_MODES = ("panel", "mirror", "extend", "external")     # Super+P's order
DISPLAY_WORDS = {"laptop": "panel", "pc": "panel", "duplicate": "mirror", "same": "mirror",
                 "second": "external", "tv": "external", "other": "external"}
DISPLAY_NAMES = {"panel": "laptop only", "mirror": "duplicate", "extend": "extend", "external": "second screen only"}
DISPLAY_DEFAULT = {"mode": "extend", "res": "", "scale": ""}     # "" keeps local.conf's rules
RES_RE = re.compile(r"\d{3,5}x\d{3,5}(@\d{2,3}(\.\d+)?)?|preferred|highres|highrr")
SCALE_RE = re.compile(r"0\.(2[5-9]|[3-9]\d?)\d{0,2}|[1-3](\.\d{1,4})?|4(\.0{1,4})?|auto")    # 0.25 is Hyprland's least


def is_internal(port: str) -> bool:
    return port.startswith(PANEL_CONNECTORS)


def display_settings(st: dict | None = None) -> dict:
    """Return the display choice from state.json. A part that isn't valid gets its default."""
    d = (st if st is not None else load_state()).get("display")
    d = {**DISPLAY_DEFAULT, **(d if isinstance(d, dict) else {})}
    if d["mode"] not in DISPLAY_MODES:
        d["mode"] = DISPLAY_DEFAULT["mode"]
    for k, pat in (("res", RES_RE), ("scale", SCALE_RE)):
        if not (isinstance(d[k], str) and (d[k] == "" or pat.fullmatch(d[k]))):
            d[k] = ""
    return {k: d[k] for k in DISPLAY_DEFAULT}


def kernel_ports() -> dict[str, bool]:
    """Return each display port of the kernel, such as eDP-1, and whether a screen is on it.

    It comes from sysfs, so it includes the ports of a GPU that Hyprland hasn't opened.
    """
    out: dict[str, bool] = {}
    for p in Path("/sys/class/drm").glob("card*-*"):
        port = p.name.split("-", 1)[1]
        try:
            on = (p / "status").read_text().strip() == "connected"
        except OSError:
            on = False
        out[port] = out.get(port, False) or on
    return out


def hypr_outputs() -> list[dict]:
    """Return the screens that Hyprland drives, disabled ones too, or [] outside Hyprland."""
    outs = hypr_json("monitors all") if in_hyprland() else None
    return outs if isinstance(outs, list) else []


def live_display_mode(outs: list[dict]) -> str | None:
    """Return what the screens show now, or None without both a panel and another screen."""
    panels = [o for o in outs if is_internal(o["name"])]
    others = [o for o in outs if not is_internal(o["name"])]
    if not panels or not others:
        return None
    if all(o.get("disabled") for o in panels):
        return "external"
    if all(o.get("disabled") for o in others):
        return "panel"
    if any(o.get("mirrorOf") not in (None, "", "none") for o in others):
        return "mirror"
    return "extend"


def display_rules(d: dict, outs: list[dict], ports: dict[str, bool]) -> list[str]:
    """Return Hyprland's monitor rules for the choice `d`.

    Every other port gets a rule, plugged in or not, so that a screen plugged in later comes up as
    chosen at once. The panel is switched off only while Hyprland drives another screen.
    """
    live = [o["name"] for o in outs]
    others = sorted({p for p in [*ports, *live] if not is_internal(p)})
    panels = [p for p in live if is_internal(p)] or [p for p, on in sorted(ports.items()) if on and is_internal(p)]
    if not panels or not others:
        return []                       # a desktop, or a laptop without ports
    mode, res, scale = d["mode"], d["res"] or "preferred", d["scale"] or "auto"
    # With neither set, "extend" and "external" leave the other screen to local.conf's rule.
    own = bool(d["res"] or d["scale"])
    rules = []
    for x in others:
        if mode == "panel":
            rules.append(f"{x}, disable")
        elif mode == "mirror":
            rules.append(f"{x}, {res}, auto, {scale}, mirror, {panels[0]}")
        elif own:
            rules.append(f"{x}, {res}, {'auto-right' if mode == 'extend' else 'auto'}, {scale}")
    if mode == "external" and any(not is_internal(p) for p in live):
        rules += [f"{p}, disable" for p in panels]
    return rules


def write_display_conf(st: dict | None = None, outs: list[dict] | None = None) -> bool:
    """Write current/display.conf for the screens there are, and return whether it changed.

    `outs` [] stands for no screen, so that the panel is never left switched off.
    """
    d = display_settings(load_state(sure=True) if st is None else st)
    rules = display_rules(d, hypr_outputs() if outs is None else outs, kernel_ports())
    text = ("# DIGITALIS generated: the screens as Super+P or `digitalis display` set them, sourced after\n"
            f"# local.conf so they win. mode {d['mode']}, resolution {d['res'] or 'as local.conf'},"
            f" scale {d['scale'] or 'as local.conf'}\n" + "".join(f"monitor = {r}\n" for r in rules))
    return write_atomic(CURRENT / "display.conf", text)


def leave_mirror(outs: list[dict]) -> None:
    """Switch off a screen that mirrors another before it gets a picture of its own.

    The reload that follows switches it on again. Blocks for up to 1 s.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0027-second-screen.md): Hyprland announces a screen
    # that stops mirroring without place and size. Waybar waits for those and makes no bar.
    names = [o["name"] for o in outs if o.get("mirrorOf") not in (None, "", "none")]
    if not names or display_settings()["mode"] not in ("extend", "external"):
        return
    for n in names:
        hyprctl("keyword", "monitor", f"{n},disable")
    end = time.monotonic() + 1.0
    while time.monotonic() < end and not all(o.get("disabled") for o in hypr_outputs() if o["name"] in names):
        time.sleep(0.02)


def display_sync() -> bool:
    """Write display.conf for the screens there are, and reload Hyprland if that changed it.

    Return whether it did. In a running session, write the file only through this function. If it
    were written without the reload, the next caller would find it right and do nothing.
    """
    outs = hypr_outputs()
    with fragment_lock():
        changed = write_display_conf(outs=outs)
    if changed:
        leave_mirror(outs)
        hyprctl("reload")
        return True
    return False


def unopened_ports(outs: list[dict]) -> list[str]:
    """Return the ports with a screen that Hyprland doesn't drive, because its GPU isn't open."""
    live = {o["name"] for o in outs}
    return [p for p, on in sorted(kernel_ports().items()) if on and not is_internal(p) and p not in live]


def dark_port_help() -> str:
    """Return the way out for unopened_ports. Hyprland chooses its GPUs at login (gpu.py)."""
    return ("digitalis gpus both, then log out and back in." if load_state()["gpus"] == "igpu" else
            "If it's on the second GPU, log out and back in.")


class DisplayWatch:
    """Follows Hyprland's screen events for the session's watch, and then runs display_sync."""
    EVENTS = (b"monitoraddedv2>>", b"monitorremovedv2>>")
    SETTLE, AGAIN = 0.1, 5.0

    def __init__(self) -> None:
        self.stream: ipc.Events | None = None
        self.due: float | None = None
        self.connect()

    def connect(self) -> None:
        """Connect to Hyprland's events, and have the screens looked at.

        The watch calls this again in each round without a connection. Hyprland drops a client that
        leaves 64 events unread, and an unplugged screen may be among them.
        """
        try:
            self.stream = ipc.Events()
        except OSError:
            pass
        self.due = time.monotonic()

    @property
    def fd(self) -> int:
        return self.stream.sock.fileno() if self.stream else -1

    def read(self) -> None:
        if self.stream is None:
            return
        try:
            lines = self.stream.lines(0)
        except OSError:                 # Hyprland has ended, or has dropped this client
            self.stream.close()
            self.stream = None
            return
        if any(ln.startswith(self.EVENTS) for ln in lines):
            self.due = time.monotonic() + self.SETTLE

    def fire(self) -> None:
        if self.due is not None and time.monotonic() >= self.due:
            self.due = time.monotonic() + self.AGAIN     # if it fails, try again: this may be the only screen
            display_sync()
            self.due = None


def cmd_display(args: list[str]) -> None:
    """Handle `digitalis display`: say what is on, or set the mode, resolution or scale.

    The last two are for the other screen. A size that it doesn't list becomes a custom mode.
    """
    word = DISPLAY_WORDS.get(args[0], args[0]) if args else ""
    outs = hypr_outputs()
    if not args or args == ["status"]:
        d = display_settings()
        live = live_display_mode(outs)
        print(f"{DISPLAY_NAMES[d['mode']].capitalize()} (Super+P) · resolution {d['res'] or 'default'}"
              f" · scale {d['scale'] or 'default'}" + ("" if live in (None, d["mode"]) else f"\n  On the screens now: {DISPLAY_NAMES[live]}"))
        names = {str(o.get("id")): o["name"] for o in outs}     # mirrorOf is an ID
        for o in outs:
            on = "off" if o.get("disabled") else f"{o['width']}x{o['height']}@{o['refreshRate']:.2f} scale {o['scale']:g}"
            src = str(o.get("mirrorOf"))
            mirror = f", showing {names.get(src, src)}" if o.get("mirrorOf") not in (None, "", "none") else ""
            print(f"  {o['name']:10} {on}{mirror}  ({o.get('description', '')})")
        for p in unopened_ports(outs):
            print(f"  {p:10} plugged in, but Hyprland isn't using it\n  {dark_port_help()}")
        return
    if word == "modes" and len(args) == 1:
        for o in outs:
            if not is_internal(o["name"]):
                print(f"{o['name']}: {' '.join(o.get('availableModes', []))}")
        print("A size that isn't listed can work too: digitalis display res WIDTHxHEIGHT@HZ")
        return
    if word == "next" and len(args) == 1:
        cur = live_display_mode(outs) or display_settings(load_state(sure=True))["mode"]
        change = {"mode": DISPLAY_MODES[(DISPLAY_MODES.index(cur) + 1) % len(DISPLAY_MODES)]}
    elif word in DISPLAY_MODES and len(args) == 1:
        change = {"mode": word}
    elif word in ("res", "scale") and len(args) == 2 and (args[1] == "default"
                                                         or (RES_RE if word == "res" else SCALE_RE).fullmatch(args[1])):
        change = {word: "" if args[1] == "default" else args[1]}
    else:
        usage(f"display {word}" if word in ("res", "scale") else "display")
    with state_change() as st:
        d = st["display"] = {**display_settings(st), **change}
    display_sync()
    if live_display_mode(outs) is None:
        print(f"Saved for when both screens are there: {DISPLAY_NAMES[d['mode']]} · resolution {d['res'] or 'default'} · scale {d['scale'] or 'default'}"
              + (f"\n  One is plugged in that Hyprland isn't using.\n  {dark_port_help()}" if unopened_ports(outs) else ""))
    else:
        print(DISPLAY_NAMES[d["mode"]].capitalize() + ("" if "mode" in change else f" · resolution {d['res'] or 'default'} · scale {d['scale'] or 'default'}"))
    if word == "next" and not args[1:] and not osd_say("disp show"):
        notify(DISPLAY_NAMES[d["mode"]].capitalize(), "" if live_display_mode(outs) else "Saved for when both screens are there.",
               tag="digitalis-display", subject="Second screen")
