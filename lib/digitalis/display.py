"""The screens: the panel, a second one beside it, and what Super+P picks (`digitalis display`).

The choice becomes monitor rules in current/display.conf. hyprland.conf sources it after local.conf,
so the choice wins, and a reload keeps it.

Super+P's mode is for every other screen alike. A screen can also have settings of its own, from the
Screens window or `digitalis display screen`: they win over the mode until the next one is picked.

Design: docs/decisions/0027-second-screen.md, docs/decisions/0035-each-screen.md
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

from .base import CURRENT, Fail, near, NoSuch, point, REPO, RUN, usage, WELCOME, write_atomic
from .proc import catches, notify, osd_say, pids_named, sh
from .hypr import dispatch, fullscreen_on, hypr_json, hyprctl, in_hyprland, windows_now
from .pins import fate, settle
from .state import fragment_lock, load_state, read_json, state_change

from common import arrange, cards, hypr, labels      # base has put widgets/ on sys.path
from common.hw import PANEL_CONNECTORS
from common.protocol import BAR_SCREENS

DISPLAY_MODES = ("panel", "mirror", "extend", "external")     # Super+P's order
DISPLAY_WORDS = {"laptop": "panel", "pc": "panel", "duplicate": "mirror", "same": "mirror",
                 "second": "external", "tv": "external", "other": "external"}
DISPLAY_NAMES = {"panel": "laptop only", "mirror": "duplicate", "extend": "extend", "external": "second screen only"}
DISPLAY_DEFAULT = {"mode": "extend", "res": "", "scale": ""}     # "" keeps local.conf's rules
# A screen's own settings. `as` is extend, off, or mirror:KEY for the picture of another one. `at` is
# where its top left corner is on the desktop. `turn` counts quarter turns, as Hyprland's transform.
SCREEN_DEFAULT = {"as": "", "res": "", "scale": "", "at": "", "turn": 0}
PORT_RE = re.compile(r"[A-Za-z]+(-[A-Z]+)?-\d+")
AT_RE = re.compile(r"-?\d{1,5}x-?\d{1,5}")
# A virtual screen takes any size, and names none. These are offered for it.
VIRTUAL_MODES = ("3840x2160@60", "2560x1440@120", "2560x1440@60", "1920x1080@120", "1920x1080@60")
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
    screens = d.get("screens")
    return {**{k: d[k] for k in DISPLAY_DEFAULT},
            "screens": {k: screen_settings(v) for k, v in screens.items() if usable_key(k) and isinstance(v, dict)}
            if isinstance(screens, dict) else {}}


def usable_key(key: object) -> bool:
    """Return whether a screen's description or port can stand in a rule: no comma, comment or line break."""
    return isinstance(key, str) and bool(key.strip()) and key.isprintable() and not set(key) & set(",#{}$")


def screen_settings(d: dict) -> dict:
    """Return a screen's own settings. A part that isn't valid gets its default."""
    out = {**SCREEN_DEFAULT, **{k: d[k] for k in SCREEN_DEFAULT if k in d}}
    if not (isinstance(out["as"], str) and (out["as"] in ("", "extend", "off") or out["as"].startswith("mirror:") and usable_key(out["as"][7:]))):
        out["as"] = ""
    for k, pat in (("res", RES_RE), ("scale", SCALE_RE), ("at", AT_RE)):
        if not (isinstance(out[k], str) and pat.fullmatch(out[k])):
            out[k] = ""
    if type(out["turn"]) is not int or not 0 <= out["turn"] <= 7:
        out["turn"] = 0
    return out


def screen_keys(outs: list[dict]) -> dict[str, str]:
    """Return the key of each screen's settings by its port.

    It's the maker, model and serial number, so that a screen keeps its settings on another port. It's
    the port for a screen that doesn't say, and for two that say the same.
    """
    said = [str(o.get("description") or "").strip() for o in outs]
    return {o["name"]: d if usable_key(d) and said.count(d) == 1 else o["name"] for o, d in zip(outs, said, strict=True)}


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


def hypr_outputs(sure: bool = False) -> list[dict]:
    """Return the screens that Hyprland drives, disabled ones too, or [] outside Hyprland.

    Without an answer it's [] as well. With `sure` it's a Fail, for a caller that would write what [] means.
    """
    outs = hypr.get("monitors all", timeout=5) if in_hyprland() else []      # it is busy while it sets a mode
    if sure and not isinstance(outs, list):
        raise Fail("Hyprland isn't answering, so the screens stay as they are. Try again in a moment.")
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
    """Return Hyprland's monitor rules for the mode in `d`, with each screen's own resolution and scale.

    Every other port gets a rule, plugged in or not, so that a screen plugged in later comes up as
    chosen at once. The panel is switched off only while Hyprland drives another screen.
    """
    live = [o["name"] for o in outs]
    others = sorted({p for p in [*ports, *live] if not is_internal(p)})
    panels = [p for p in live if is_internal(p)] or [p for p, on in sorted(ports.items()) if on and is_internal(p)]
    if not panels or not others:
        return []                       # a desktop, or a laptop without ports
    mode, keys = d["mode"], screen_keys(outs)
    rules = []
    for x in others:
        its = d["screens"].get(keys.get(x, x), SCREEN_DEFAULT)
        res, scale = its["res"] or d["res"], its["scale"] or d["scale"]
        # With neither set, "extend" and "external" leave the other screen to local.conf's rule.
        own = bool(res or scale)
        res, scale = res or "preferred", scale or "auto"
        if mode == "panel" and (not live or panels[0] in live):       # not while the panel can't light up
            rules.append(f"{x}, disable")
        elif mode == "mirror":
            rules.append(f"{x}, {res}, auto, {scale}, mirror, {panels[0]}")
        elif own:
            rules.append(f"{x}, {res}, {'auto-right' if mode == 'extend' else 'auto'}, {scale}")
    if mode == "external" and any(not is_internal(p) for p in live):
        rules += [f"{p}, disable" for p in panels]
    return rules


def screen_rules(d: dict, outs: list[dict]) -> list[str]:
    """Return the rules for the screens with settings of their own. They follow the mode's, and so win.

    One that isn't there has its rule too, so that it comes up right at once. A screen shows a desktop of
    its own while what it mirrors isn't there. If no screen would be left on, none is switched off.
    """
    own = {k: v for k, v in d["screens"].items() if v["as"]}
    # One of two alike has its settings under its port, also when the other is unplugged.
    keys = {n: n if n in own and k not in own else k for n, k in screen_keys(outs).items()}
    port = {k: n for n, k in keys.items()}
    if d["mode"] == "external":             # Super+P has switched the panel off
        own = {k: v for k, v in own.items() if not is_internal(port.get(k, k))}
    # What the mode has switched off, and nothing here switches on again.
    inside = {k for k, n in port.items() if is_internal(n)}
    gone = {"external": inside, "panel": port.keys() - inside - own.keys() if inside else set()}.get(d["mode"], set())
    dark = {k for k, v in own.items() if v["as"] == "off"}
    if all(k in dark | gone for k in port):
        dark = set()
    dark |= gone

    def source(key: str) -> str:
        """Return the port whose picture this screen shows, or "" for a desktop of its own."""
        seen = [key]
        while (how := own.get(seen[-1], SCREEN_DEFAULT)["as"]).startswith("mirror:"):
            if how[7:] in seen or how[7:] not in port:
                return ""
            seen.append(how[7:])
        return port[seen[-1]] if len(seen) > 1 and seen[-1] not in dark else ""

    # Hyprland takes the last rule that fits, and desc: also fits a longer description. So the screens
    # that are away come first, and one that is there goes by its port.
    # The places as they were set, without the gaps and overlaps that come when a screen is away or new.
    size = {o["name"]: f"{o['width']}x{o['height']}" for o in outs if o.get("width")}
    lit = {k: {**v, "res": v["res"] if arrange.mode(v["res"])[0] else size.get(port[k], "")}
           for k, v in own.items() if k in port and k not in dark and not source(k)}
    # The panel stays where local.conf has it while it has no settings here.
    fixed = {keys[o["name"]]: o for o in outs if is_internal(o["name"]) and keys[o["name"]] not in own
             and not o.get("disabled") and o.get("width") and o["name"] not in mirrors(outs)}
    lit |= {k: {"as": "extend", "res": size[port[k]], "scale": f"{o['scale']:.4f}", "at": f"{o['x']}x{o['y']}", "turn": o.get("transform", 0)}
            for k, o in fixed.items()}
    rects = arrange.arrange(lit, next(iter(fixed), ""))
    dx, dy = next(((o["x"] - rects[k][0], o["y"] - rects[k][1]) for k, o in fixed.items()), (0, 0))
    at = {k: f"{r[0] + dx}x{r[1] + dy}" for k, r in rects.items()}
    rules = []
    for key, v in sorted(own.items(), key=lambda kv: (kv[0] in port, len(kv[0]))):
        # Without a space, the key of one that is away can be a virtual screen's name or a description.
        away = [key] * (" " not in key) + [f"desc:{key}"] * (not PORT_RE.fullmatch(key))
        src = source(key)
        rule = "disable" if key in dark else (
            f"{v['res'] or 'preferred'}, {'auto' if src else at.get(key) or v['at'] or 'auto-right'}, {v['scale'] or 'auto'}"
            + (f", transform, {v['turn']}" if v["turn"] else "") + (f", mirror, {src}" if src else ""))
        rules += [f"{name}, {rule}" for name in ([port[key]] if key in port else away)]
    return rules


def all_rules(d: dict, outs: list[dict]) -> list[str]:
    """Return every rule of display.conf. The last one that fits a screen is the one that counts."""
    return display_rules(d, outs, kernel_ports()) + screen_rules(d, outs)


def display_conf(st: dict | None = None, outs: list[dict] | None = None) -> str:
    """Return what current/display.conf has to say for the screens there are."""
    d = display_settings(load_state(sure=True) if st is None else st)
    return ("# DIGITALIS generated: the screens as Super+P or `digitalis display` set them, sourced after\n"
            f"# local.conf so they win. mode {d['mode']}, resolution {d['res'] or 'as local.conf'},"
            f" scale {d['scale'] or 'as local.conf'}\n"
            + "".join(f"monitor = {r}\n" for r in all_rules(d, hypr_outputs() if outs is None else outs)))


def write_display_conf(st: dict | None = None, outs: list[dict] | None = None) -> bool:
    """Write current/display.conf, and return whether it changed.

    `outs` [] stands for no screen, so that the panel is never left switched off.
    """
    return write_atomic(CURRENT / "display.conf", display_conf(st, outs))


def mirrors(outs: list[dict]) -> dict[str, str]:
    """Return the port that each mirroring screen shows, by its own port."""
    ids = {str(o.get("id")): o["name"] for o in outs}
    return {o["name"]: ids.get(str(o["mirrorOf"]), "") for o in outs if o.get("mirrorOf") not in (None, "", "none")}


def lit(outs: list[dict]) -> dict[str, dict]:
    """Return the screens that show a desktop of their own, by port."""
    return {o["name"]: o for o in outs if o.get("activeWorkspace") and not o.get("disabled") and o.get("mirrorOf") in (None, "", "none")}


def settled(outs: list[dict], want: dict[str, str]) -> bool:
    """Return whether these screens are as display.conf has them."""
    now = {o["name"]: "off" if o.get("disabled") else "on" for o in outs} | {k: f"mirror:{v}" for k, v in mirrors(outs).items()}
    return bool(now) and all(want.get(port, how) == how for port, how in now.items())


def wait_for(done, seconds: float) -> list[dict]:
    """Read the screens until done(them), for so many seconds at most, and return them."""
    end, at = time.monotonic() + seconds, None
    while time.monotonic() < end:
        outs, was = hypr_outputs(), at
        # Hyprland moves the screens a moment after it has switched them.
        at = [(o["name"], o.get("x"), o.get("y")) for o in outs]
        if done(outs) and at == was:
            break
        time.sleep(0.02)
    return outs


def leave_mirror(outs: list[dict], want: dict[str, str]) -> None:
    """Switch off each screen that is to stop mirroring, or to mirror another one than now.

    The reload that follows switches it on again. Blocks for up to 1 s.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0027-second-screen.md): Hyprland announces a screen
    # that stops mirroring without place and size. Waybar waits for those and makes no bar. And
    # after a change straight from one source to another, Hyprland crashes when the screen goes.
    names = [n for n, src in mirrors(outs).items() if want.get(n) != f"mirror:{src}"]
    for n in names:
        hyprctl("keyword", "monitor", f"{n},disable")
    if names:
        wait_for(lambda now: all(o.get("disabled") for o in now if o["name"] in names), 1.0)


# ── the workspaces and windows, when a screen goes or comes back ──
KEEP_IN = 100                           # px of a floating window, or less can't be reached
DESKS = RUN / "desks.json"              # the workspaces of screens that are off or mirror


def selector(ws: dict) -> str:
    """Return how a dispatcher names a workspace."""
    return str(ws["id"]) if ws["id"] > 0 else f"name:{ws['name']}"


def desks_now(outs: list[dict]) -> dict[str, dict]:
    """Return the workspaces of each screen by its port, and the one that it shows."""
    has: dict[str, list[str]] = {}
    for ws in hypr_json("workspaces") or []:
        if not ws["name"].startswith("special"):
            has.setdefault(ws["monitor"], []).append(selector(ws))
    return {port: {"shows": selector(o["activeWorkspace"]), "has": has.get(port, [])} for port, o in lit(outs).items()}


def in_front(outs: list[dict]) -> str:
    """Return the workspace that has the focus, or "" if none has."""
    return next((selector(o["activeWorkspace"]) for o in lit(outs).values() if o.get("focused")), "")


def show(workspace: str, unless: Callable[[], bool] = lambda: False) -> None:
    """Show a workspace on the screen that it is on, and focus it. `unless` is asked last."""
    if workspace and in_front(hypr_outputs()) != workspace and not unless():     # twice would go back (workspace_back_and_forth)
        dispatch("workspace", workspace)


def desks_saved() -> dict[str, dict]:
    saved = read_json(DESKS)
    return saved if isinstance(saved, dict) else {}


def keep_desks(going: list[str], desks: dict[str, dict]) -> None:
    """Note the workspaces of the screens that go, without those that are there for another one's sake."""
    saved = desks_saved()
    guests = {ws for port, d in saved.items() if port not in going for ws in d["has"]}
    write_atomic(DESKS, json.dumps(saved | {p: {**desks[p], "has": [ws for ws in desks[p]["has"] if ws not in guests]} for p in going}))


def give_back(desks: dict[str, dict], after: list[dict]) -> None:
    """Give each screen that shows a desktop again the workspaces that it had. `desks` is from before the change.

    Hyprland does so for a screen that was off, but not for one that mirrored. It also takes some along
    that were only shown there meanwhile.
    """
    now, saved = desks_now(after), desks_saved()
    on = {ws: port for port, d in now.items() for ws in d["has"]}
    back = {port: saved.pop(port) for port in now.keys() - desks.keys() if port in saved}
    home = {ws: port for port, d in desks.items() if port in now for ws in d["has"]} | {ws: port for port, d in back.items() for ws in d["has"]}
    for ws, port in home.items():
        if on.get(ws, port) != port:
            dispatch("moveworkspacetomonitor", f"{ws} {port}")
    for port, d in back.items():
        if d["shows"] in on and home.get(d["shows"]) == port:
            show(d["shows"])
    write_atomic(DESKS, json.dumps(saved))


def stay_with(before: list[dict], under: dict[str, str], went: Callable[[], bool] = lambda: False) -> dict[str, str]:
    """Show what had the focus before a cable was pulled or plugged in, on the screen that has it now.

    Hyprland moves the workspaces of a screen that goes, and gives them back later. But the other
    screen keeps showing its own workspace, so the window in use would be out of sight.

    Args:
        before: The screens before the change.
        under: What a screen showed before it took over such a workspace, by port. This returns it for the next change.
        went: Whether the person is somewhere else by now, and stays there. Asked last, as Hyprland may be slow.
    """
    moved = False                                                   # by this, which looks like the person's doing
    was, outs = lit(before), hypr_outputs()
    port, o = next(((port, o) for port, o in was.items() if o.get("focused")), ("", {}))
    if not port or any(x["name"] == port and x.get("disabled") for x in outs):       # follow_screens has seen to it
        return under
    now, front = desks_now(outs), selector(o["activeWorkspace"])
    for p, ws in under.items():
        if p not in was or p not in now or selector(was[p]["activeWorkspace"]) in now[p]["has"] or now[p]["shows"] == ws:
            continue
        # What it had taken over is back on its own screen. An empty workspace opens on the screen with the focus.
        if not any(ws in d["has"] for port, d in now.items() if port != p):
            if not moved and went():
                return under
            moved = True
            dispatch("focusmonitor", p)
            dispatch("workspace", ws)
    here = next((p for p, d in now.items() if front in d["has"]), "")
    if port not in now:
        under = {here: selector(was[here]["activeWorkspace"])} if here in was else {}
    if here:                                                        # an empty one goes with its screen
        show(front, lambda: not moved and went())
    over = (o.get("specialWorkspace") or {}).get("name", "")
    if over and not any((x.get("specialWorkspace") or {}).get("name") == over for x in outs):
        dispatch("togglespecialworkspace", over.removeprefix("special:"))
    return under


def astray(outs: list[dict]) -> set[tuple]:
    """Return the layers, such as the bar and the wallpaper, that lie beside their screen.

    One larger than its screen has yet to follow a new size, and a reload would take back what `hyprctl keyword` set.
    """
    levels, found = hypr_json("layers") or {}, set()
    for port, o in lit(outs).items():
        w, h = arrange.logical(o)
        found |= {(port, x["namespace"], x["x"], x["y"]) for lv in levels.get(port, {}).get("levels", {}).values() for x in lv
                  if x["w"] <= w + 1 and x["h"] <= h + 1 and not (o["x"] - 1 <= x["x"] <= o["x"] + w - x["w"] + 1 and o["y"] - 1 <= x["y"] <= o["y"] + h - x["h"] + 1)}
    return found


def lay_layers(outs: list[dict]) -> None:
    """Have the bar and the wallpaper lie on their screen."""
    # WORKAROUND(hyprland 0.53, docs/decisions/0027-second-screen.md): when a reload moves a screen, as
    # when the one beside it is switched off, its layers stay where they were until the next reload.
    if astray(outs):
        hyprctl("reload")


def holds(o: dict, c: dict) -> bool:
    """Return whether enough of a floating window is on this screen to reach it."""
    (x, y), (cw, _), (w, h) = c["at"], c["size"], arrange.logical(o)
    left, top, right, bottom = o["reserved"]
    x, y = x - o["x"], y - o["y"]
    return left + KEEP_IN - cw <= x <= w - right - KEEP_IN and top <= y <= h - bottom - KEEP_IN


def bring_in(before: list[dict], clients: list[dict]) -> None:
    """Put each floating window at the same place of its screen as before, or as near as it fits.

    `before` and `clients` are the screens and the windows before the change. Hyprland leaves a
    floating window where it is when its screen moves on the desktop or gets smaller. It does the same
    when its workspace goes back to a screen that is plugged in.
    """
    try:
        now, outs = hypr.answers("clients", "monitors", timeout=5)
    except (OSError, ValueError):
        return
    was, at = list(lit(before).values()), {c["address"]: c for c in clients}
    # When the last screen goes, Hyprland moves all of it to one of its own, which it doesn't list. That is
    # where a screen to the right of the panel would be.
    was += [{**o, "id": -1, "x": arrange.logical(p)[0], "y": 0} for o in was for p in before if p.get("disabled") and p.get("width")]
    by_id, todo = {o["id"]: o for o in outs}, []
    for c in now:
        o = by_id.get(c["monitor"])
        if o is None or not c["floating"] or c["fullscreen"] or c.get("hidden") or not c.get("mapped", True):
            continue
        old = at.get(c["address"], c)
        # Its own screen, or else the one that it lies on.
        near_by = sorted([*was, *outs], key=lambda s, old=old: s["id"] != old["monitor"])
        here = next((s for s in near_by if holds(s, old)), o)
        c["at"], place = [old["at"][0] - here["x"] + o["x"], old["at"][1] - here["y"] + o["y"]], c["at"]
        if not holds(o, c):
            w, h = arrange.logical(o)
            left, top, right, bottom = o["reserved"]
            c["at"] = [o["x"] + max(left, min(c["at"][0] - o["x"], w - right - c["size"][0])),
                       o["y"] + max(top, min(c["at"][1] - o["y"], h - bottom - c["size"][1]))]
        if c["at"] != place:
            todo.append(f"dispatch movewindowpixel exact {c['at'][0]} {c['at'][1]},address:{c['address']}")
    if todo:
        hypr.batch(*todo, timeout=5)


def tell_bar() -> None:
    """Have the bar count the screens again."""
    for pid in pids_named("waybar")["waybar"]:
        if catches(pid, signal.SIGRTMIN + BAR_SCREENS):      # it would end a bar that is still starting
            os.kill(pid, signal.SIGRTMIN + BAR_SCREENS)


def display_sync(before: list[dict] | None = None) -> bool:
    """Run follow_screens, one at a time: the end of an earlier one would take the focus from a later one."""
    RUN.mkdir(parents=True, exist_ok=True)
    with open(RUN / "display.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        return follow_screens(before)


def on_trial() -> bool:
    """Return whether the settings are ones that `display apply` waits to have kept."""
    d = load_state().get("display")
    return isinstance(d, dict) and isinstance(d.get("before"), dict)


def trial_over() -> None:
    """Take back a setup on trial if the `display apply` that asked about it has ended, by a power cut for example."""
    if on_trial():
        with open(RUN / "trial.lock", "w") as f, contextlib.suppress(BlockingIOError):
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            take_back()


def take_back() -> None:
    """Set the settings from before the trial. Super+P or another change since then has ended it."""
    with state_change() as st:
        if isinstance(before := st["display"].get("before"), dict):
            st["display"] = before


def follow_screens(before: list[dict] | None = None) -> bool:
    """Write display.conf for the screens there are, and have Hyprland follow if that changed it.

    Return whether it did. In a running session, write the file only through display_sync. If it
    were written without the reload, the next caller would find it right and do nothing. The
    workspace that has the focus stays in view, also if its screen goes off. `before` is what the
    screens were if one has just been unplugged.
    """
    trial_over()
    with fragment_lock():
        outs = hypr_outputs(sure=True)
        text = display_conf(outs=outs)
        try:
            old = (CURRENT / "display.conf").read_text()
        except OSError:
            old = ""
        if old == text:
            return False
        want, front, desks = fate(text), in_front(outs), desks_now(outs)
        clients = windows_now() or []
        going = [port for port in lit(outs) if want.get(port, "on") != "on"]
        write_atomic(CURRENT / "display.conf", text)
        if going:
            try:
                settle()
            except (OSError, ValueError):       # Hyprland would end with the screen
                write_atomic(CURRENT / "display.conf", old)
                raise
            keep_desks(going, desks)
        leave_mirror(outs, want)
        hyprctl("reload")
    now = wait_for(lambda now: settled(now, want), 3.0)
    give_back(desks, now)
    show(front)
    lay_layers(now)
    bring_in(outs if lit(outs) else before or [], clients)
    tell_bar()
    return True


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
    FILLS = (b"fullscreen>>", b"workspacev2>>", b"activespecialv2>>", b"focusedmonv2>>", b"closewindow>>", b"configreloaded>>", *EVENTS)
    PANELS = tuple(b"openlayer>>digitalis-" + n for n in (b"menu", b"keys", b"quick", b"hud", b"snap", b"overview"))
    SETTLE, AGAIN, CARDS_AGAIN = 0.1, 5.0, 1.0
    LAY_S, LAY_AGAIN = 3.0, 0.15            # how long lay() looks, and how often
    lay_at: float | None = None
    lay_end = 0.0
    beside: frozenset | set = frozenset()   # those beside their screen at the last look
    given_up: frozenset | set = frozenset() # those that a reload was for already

    def __init__(self, laid: Callable[[list[dict]], None] = lambda _outs: None) -> None:
        """`laid` is called with the screens once a change of them is over."""
        self.laid = laid
        self.stream: hypr.Events | None = None
        self.sync_at: float | None = None
        self.cards_at: float | None = None
        self.aside: bool | None = None          # what mako was told last
        self.outs: list[dict] = []              # the screens before the event
        self.changed = False                    # a screen came or went since the last sync
        self.went = False                       # and the person has gone somewhere since then
        self.under: dict[str, str] = {}         # see stay_with
        self.missed = False                     # events were lost, so one of a screen may be among them
        self.connect()

    def connect(self) -> None:
        """Connect to Hyprland's events, and have the screens looked at.

        read() calls this again if the connection is lost, and the watch in each round without one.
        Hyprland drops a client that leaves 64 events unread, and an unplugged screen may be among them.
        """
        try:
            self.stream = hypr.Events()
        except OSError:
            pass
        self.missed = bool(self.outs)
        self.sync_at = self.cards_at = time.monotonic()

    @property
    def due(self) -> float | None:
        """Return when fire() has something to do."""
        return min((t for t in (self.sync_at, self.cards_at, self.lay_at) if t is not None), default=None)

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
            self.connect()
            return
        for ln in lines:
            if ln.startswith(self.EVENTS):
                self.changed, self.went = True, False
            elif ln.startswith((b"workspacev2>>", b"focusedmonv2>>")):      # Hyprland's own come before the screen's event
                self.went = True
        if any(ln.startswith(self.EVENTS) for ln in lines):
            self.sync_at = time.monotonic() + self.SETTLE
        elif self.sync_at is None and any(ln.startswith(b"configreloaded>>") for ln in lines) and on_trial():
            self.sync_at = time.monotonic() + self.AGAIN
        if any(ln.startswith((b"configreloaded>>", *self.EVENTS)) for ln in lines):
            self.lay_at = time.monotonic() + self.LAY_AGAIN
            self.lay_end = time.monotonic() + self.LAY_S
        if any(ln.startswith(self.FILLS) for ln in lines):
            self.cards_at = time.monotonic()
        if any(ln.startswith((b"openwindow>>", *self.PANELS)) for ln in lines):
            self.greeted(any(ln.startswith(self.PANELS) for ln in lines))

    @staticmethod
    def greeted(asked: bool) -> None:
        """Take the welcome card away once a panel or a menu opens: it lies over them, and has done its work.

        A window counts only when there was time to read the card, as programs that start at login open some.
        """
        try:
            number, up = WELCOME.read_text(), time.time() - WELCOME.stat().st_mtime
        except OSError:
            return
        if asked or up * 1000 > cards.LONGEST:
            WELCOME.unlink(missing_ok=True)
            sh("makoctl", "dismiss", "-n", number)

    def see(self) -> list[dict]:
        """Return the screens, and note them for the next change if none is under way.

        A change that comes meanwhile has its event waiting by the time that Hyprland answers. While the
        session is locked, Hyprland gives the focus to the screen with the pointer, which nobody chose.
        """
        now = hypr_outputs(sure=True)
        shut = (hypr_json("locked") or {}).get("locked") and lit(now).keys() == lit(self.outs).keys()
        self.read()
        if not (self.changed or self.missed or shut) and lit(now):
            self.outs = now
        return now

    def cards(self) -> None:
        """Have the notifications come up on the built-in screen while something fills another one.

        Slides and films are shown to others. It is a mode of mako's (templates/mako). fire() calls this
        again if Hyprland or mako didn't answer.
        """
        due = self.cards_at
        outs = lit(self.see())
        others = [o for port, o in outs.items() if not is_internal(port)]
        aside = bool(others) and len(others) < len(outs)
        if aside:
            if (clients := windows_now()) is None:
                return
            aside = any(fullscreen_on(o, clients) for o in others)
        if aside != self.aside:
            done = sh("makoctl", "mode", "-a" if aside else "-r", "aside", capture=True)
            self.aside = aside if done is not None and done.returncode == 0 else None
            if self.aside is None:
                return
        if self.cards_at == due:                # nothing has happened meanwhile
            self.cards_at = None

    def lay(self) -> None:
        """Have the layers placed again if they are beside their screen at two looks: it moves a moment after the event.

        display_sync does so for what it changes. This is for a screen that the user's local.conf moves.
        """
        self.lay_at = time.monotonic() + self.LAY_AGAIN if time.monotonic() < self.lay_end else None
        before, self.beside = self.beside, astray(outs := hypr_outputs())
        if self.lay_at is None:
            self.laid(outs)
        if not self.beside:
            self.given_up = self.beside
        elif self.beside & before - self.given_up:
            self.given_up, self.lay_at = self.beside, None
            hyprctl("reload")

    def fire(self) -> None:
        if self.lay_at is not None and time.monotonic() >= self.lay_at:
            self.lay()
        if self.cards_at is not None and time.monotonic() >= self.cards_at:
            self.cards_at = time.monotonic() + self.CARDS_AGAIN
            self.cards()
        if self.sync_at is not None and time.monotonic() >= self.sync_at:
            self.sync_at = time.monotonic() + self.AGAIN     # if it fails, try again: this may be the only screen
            if not display_sync(self.outs):
                bring_in([], [])
                tell_bar()
            due = self.sync_at
            self.read()
            if self.sync_at == due:             # or another change came meanwhile
                if self.missed and lit(self.outs).keys() != lit(hypr_outputs(sure=True)).keys():
                    self.changed, self.went = True, False
                if self.changed and not self.went:
                    self.under = stay_with(self.outs, self.under, lambda: (self.read(), self.went or self.sync_at != due)[1])
                if self.sync_at != due:         # a screen came or went during that
                    return
                self.changed = self.missed = False
                self.sync_at = time.monotonic() + self.AGAIN if on_trial() else None
                self.see()


def screen_now(o: dict, outs: list[dict], keys: dict[str, str]) -> dict:
    """Return what Hyprland shows on a screen now, in the form of its settings."""
    if o.get("disabled"):
        return {**SCREEN_DEFAULT, "as": "off"}
    src = keys.get(mirrors(outs).get(o["name"], ""), "")
    # A virtual screen says 0.06 Hz, which it doesn't mean.
    rate = f"@{o['refreshRate']:.2f}".removesuffix(".00") if o["refreshRate"] >= 10 else ""
    return screen_settings({"as": f"mirror:{src}" if src else "extend",
                            "res": f"{o['width']}x{o['height']}{rate}",
                            "scale": f"{o['scale']:.4f}".rstrip("0").rstrip("."),
                            "at": "" if src else f"{o['x']}x{o['y']}", "turn": o.get("transform", 0)})


def screens_list(sure: bool = False) -> dict:
    """Return all there is to know about the screens, for `digitalis display json`.

    `now` is what a screen shows, and `set` its settings if it has any.
    """
    d, outs = display_settings(), hypr_outputs(sure)
    keys, rows = screen_keys(outs), []
    for o in outs:
        key = keys[o["name"]]
        modes = [m for m in dict.fromkeys(re.sub(r"(\.00)?Hz$", "", m) for m in o.get("availableModes") or []) if arrange.mode(m)[2] >= 10]
        rows.append({"key": key, "port": o["name"], "name": "Built-in screen" if is_internal(o["name"]) else
                     " ".join(w for w in (o.get("make"), o.get("model")) if w) or o["name"],
                     "internal": is_internal(o["name"]), "modes": modes or list(VIRTUAL_MODES),
                     "now": screen_now(o, outs, keys), "set": d["screens"].get(key)})
    return {"mode": d["mode"], "screens": rows, "unopened": unopened_ports(outs)}


def find_screen(word: str, rows: list[dict]) -> dict:
    """Return the screen that a word names: its port, its name or its description, in any case."""
    for r in rows:
        if word.lower() in (r["port"].lower(), r["name"].lower(), r["key"].lower()):
            return r
    raise NoSuch(f"There is no screen {word}.{near(word, [w for r in rows for w in (r['port'], r['name'])])}\n"
                 f"  There is: {', '.join(r['port'] for r in rows) or 'none'}")


def save_screens(screens: dict, first: str = "", trial: bool = False) -> None:
    """Save the settings of these screens, and have Hyprland follow.

    `first` is one that was just put somewhere: the others make room for it. A `trial` keeps the
    settings from before with them.
    """
    lit = {k: v for k, v in screens.items() if v.get("as") == "extend" and arrange.mode(v.get("res") or "")[0]}
    for k, r in arrange.arrange(lit, first).items():
        screens[k] = {**screens[k], "at": f"{r[0]}x{r[1]}"}
    with state_change() as st:
        d = display_settings(st)
        # Each screen that is there says for itself what it shows, and a new one gets a desktop of its own.
        st["display"] = {**d, "mode": "extend", "screens": {**d["screens"], **{k: screen_settings(v) for k, v in screens.items()}}} | ({"before": d} if trial else {})
    display_sync()


def cmd_screen(args: list[str]) -> None:
    """Handle `digitalis display screen`: a screen's own settings, any number of them at once."""
    if len(args) < 2:
        usage("display screen")
    rows = screens_list(sure=True)["screens"]
    row = find_screen(args[0], rows)
    new = dict(row["now"])
    if new["as"] == "off":                  # what it had before
        new = {**new, **{k: v for k, v in (row["set"] or {}).items() if k != "as"}}
    words = args[1:]
    while words:
        w = DISPLAY_WORDS.get(words[0], words[0])
        v = words[1] if len(words) > 1 else ""
        if w in ("extend", "off"):
            new["as"] = w
            words = words[1:]
            continue
        if w == "mirror" and v:
            other = find_screen(v, rows)
            if other["key"] == row["key"]:
                raise Fail("A screen can't show its own picture.")
            new["as"] = f"mirror:{other['key']}"
        elif w == "res" and RES_RE.fullmatch(v) or w == "scale" and SCALE_RE.fullmatch(v) or w == "at" and AT_RE.fullmatch(v):
            new[w] = v
        elif w == "turn" and v in ("0", "90", "180", "270"):
            new[w] = int(v) // 90
        else:
            usage("display screen", f"Not understood: {' '.join(words[:2])}")
        words = words[2:]
    if new["as"] == "off" and not any(r["now"]["as"] != "off" for r in rows if r["key"] != row["key"]):
        raise Fail("It's the only screen that is on.")
    # The others stay as they are now, also if they were so by Super+P's mode.
    save_screens({**{r["key"]: r["now"] for r in rows}, row["key"]: new}, row["key"] if "at" in args else "")
    new = display_settings()["screens"][row["key"]]
    print(f"{row['name']}: {describe(new, rows)}")


def stdin_line(seconds: float | None) -> str:
    """Return the next line of standard input, or "" at its end or after `seconds`."""
    got, end = b"", None if seconds is None else time.monotonic() + seconds
    while not got.endswith(b"\n"):
        left = None if end is None else max(0.0, end - time.monotonic())
        if not select.select([sys.stdin], [], [], left)[0] or not (c := os.read(sys.stdin.fileno(), 1)):
            break
        got += c
    return got.decode(errors="replace").strip()


def cmd_apply(seconds: int) -> None:
    """Handle `digitalis display apply`: several screens at once, from a line of JSON.

    With `seconds`, all of it is undone unless a line `keep` follows in that time. This program does
    that and not the window that asks, whose end would leave a screen dark.
    """
    try:
        new = json.loads(stdin_line(None))
        ok = isinstance(new, dict) and all(usable_key(k) and isinstance(v, dict) for k, v in new.items())
    except ValueError:
        ok = False
    if not ok:
        usage("display apply", "It reads {KEY: SETTINGS}, with the settings that `digitalis display json` has, on one line.")
    new = {r["key"]: r["now"] for r in screens_list(sure=True)["screens"]} | new      # the others stay as they are
    if not seconds:
        save_screens(new)
        return

    def answer(word: str) -> None:
        try:
            print(word, flush=True)
        except BrokenPipeError:                  # the window has died, and all of it still goes back
            sys.stdout = open(os.devnull, "w")
    trial_over()
    with open(RUN / "trial.lock", "w") as f:     # held for as long as this program lives (trial_over)
        fcntl.flock(f, fcntl.LOCK_EX)
        save_screens(new, trial=True)
        answer("applied")
        if stdin_line(seconds) == "keep":
            with state_change() as st:
                st["display"].pop("before", None)
            answer("kept")
            return
        take_back()
        display_sync()
    answer("undone")


def describe(v: dict, rows: list[dict]) -> str:
    """Return a screen's settings in words."""
    if v["as"] == "off":
        return "off"
    if v["as"].startswith("mirror:"):
        return "shows " + next((r["name"] for r in rows if r["key"] == v["as"][7:]), v["as"][7:])
    return labels.SEP.join(w for w in (v["res"], v["scale"] and f"scale {v['scale']}", v["at"] and f"at {v['at']}",
                                       v["turn"] and f"turned {v['turn'] % 4 * 90}°") if w) or "extend"


def open_window(args: list[str]) -> None:
    """Handle `digitalis display open`: the Screens window (widgets/screens), or bring it to the front."""
    from .gpu import widget_env
    folder = REPO / "widgets" / "screens"
    # Imported as a module, because Python keeps the bytecode of modules and not of scripts.
    code = f"import sys; sys.path.insert(0, {str(folder)!r}); import window; sys.exit(window.main(sys.argv[1:]))"
    with open(RUN / "screens.log", "a") as log:
        subprocess.Popen([sys.executable, "-c", code, *args], env=dict(os.environ) | widget_env(), start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=log)


def cmd_display(args: list[str]) -> None:
    """Handle `digitalis display`: say what is on, or set the mode, resolution or scale.

    The last two are for the other screen. A size that it doesn't list becomes a custom mode.
    """
    args = [point(a) for a in args]
    word = DISPLAY_WORDS.get(args[0], args[0]) if args else ""
    if word == "screen":
        return cmd_screen(args[1:])
    if word == "open" and len(args) <= 2:
        return open_window(args[1:])
    if args == ["json"]:
        print(json.dumps(screens_list(), ensure_ascii=False))
        return None
    if word == "apply" and (len(args) == 1 or len(args) == 2 and re.fullmatch(r"[1-9]\d?", args[1])):
        return cmd_apply(int(args[1]) if len(args) == 2 else 0)
    outs = hypr_outputs(sure=bool(args) and word not in ("status", "modes"))
    if not args or args == ["status"]:
        d = display_settings()
        live = live_display_mode(outs)
        print(f"{DISPLAY_NAMES[d['mode']].capitalize()} · resolution {d['res'] or 'default'}"
              f" · scale {d['scale'] or 'default'}" + ("" if live in (None, d["mode"]) else f"\n  On the screens now: {DISPLAY_NAMES[live]}"))
        names = {str(o.get("id")): o["name"] for o in outs}     # mirrorOf is an ID
        for o in outs:
            on = "off" if o.get("disabled") else f"{o['width']}x{o['height']}@{o['refreshRate']:.2f} scale {o['scale']:g}"
            src = str(o.get("mirrorOf"))
            mirror = f", showing {names.get(src, src)}" if o.get("mirrorOf") not in (None, "", "none") else ""
            print(f"  {o['name']:10} {on}{mirror}  ({o.get('description', '')})")
        for p in unopened_ports(outs):
            print(f"  {p:10} plugged in, but Hyprland isn't using it\n  {dark_port_help()}")
        return None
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
        d = display_settings(st)
        if "mode" in change:                # it's for all screens: each keeps only its size and scale
            keys = screen_keys(outs)
            inside = {keys[o["name"]] for o in outs if is_internal(o["name"])}
            d["screens"] = {k: {**v, "as": "extend"} if k in inside else {**v, "as": "", "at": ""} for k, v in d["screens"].items()}
        d = st["display"] = {**d, **change}
    display_sync()
    if live_display_mode(outs) is None:
        print(f"Saved for when both screens are there: {DISPLAY_NAMES[d['mode']]} · resolution {d['res'] or 'default'} · scale {d['scale'] or 'default'}"
              + (f"\n  One is plugged in that Hyprland isn't using.\n  {dark_port_help()}" if unopened_ports(outs) else ""))
    else:
        print(DISPLAY_NAMES[d["mode"]].capitalize() + ("" if "mode" in change else f" · resolution {d['res'] or 'default'} · scale {d['scale'] or 'default'}"))
    if word in ("res", "scale"):            # docs/decisions/0035-each-screen.md
        keys = screen_keys(outs)
        for o in outs:
            if not is_internal(o["name"]) and (has := d["screens"].get(keys[o["name"]], SCREEN_DEFAULT)[word]) and has != change[word]:
                print(f"  {o['name']} keeps its own, {has}. To change it: digitalis display screen {o['name']} {word}"
                      f" {change[word] or {'res': 'preferred', 'scale': 'auto'}[word]}")
    if word == "next" and not args[1:] and not osd_say("disp show"):
        notify(DISPLAY_NAMES[d["mode"]].capitalize(), "" if live_display_mode(outs) else "Saved for when both screens are there.",
               tag="digitalis-display", subject="Second screen")
