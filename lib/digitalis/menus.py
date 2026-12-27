"""The menus' rows, and the commands that open them.

Each builder in MENUS returns the rows of one menu and what they do. The resident menus
(widgets/menu) load this file and call the builders themselves, so a key opens its menu without a
start of Python, which takes 40 ms. The commands here only send the menu's name. A builder returns
None if there is nothing to show, and has then said why in a notification.

A row's "do" is a list of steps, which the menus carry out in order once the card has closed:
    ["dispatch", DISPATCHER, ARG]   Hyprland's; a focuswindow that finds no window ends the list
    ["digitalis", ARG, ...]         this program
    ["spawn", PROGRAM, ARG, ...]    any other program
    ["wait", SECONDS]
    ["menu", NAME, ARG, ...]        another menu on the same card. Also one that isn't in MENUS: the
                                    cheat sheet (keys), emoji, and apps, run or windows, with a search
"""
from __future__ import annotations

import contextlib
import functools
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from .base import CONF, HOME, REPO, RUN, SELF, STATE_DIR, Fail, hw, near, usage
from .proc import TERMINAL, have, is_quiet, notify, running_pid, sh, tell, terminal
from .hypr import hypr_json
from .state import (
    BUILTIN_MODES, DRIFT_MODE, FX_NAMES, FX_ORDER, idle_settings, kbd_layers, load_state, load_themes,
)
from .palette import load_palette, mode_name
from .kbd import kbd_present
from .pins import tagged
from .residents import VERBS, heard, menu_tell, service, told_already
from .windows import opencode_exe
from . import autostart
from .wall_core import wall_lib, wall_running_kinds

from common import binds, labels      # base has put widgets/ on sys.path
from common.ollama import get as ollama_get

LOCAL_MENU = STATE_DIR / "menu.local.json"  # the user's own rows for the Digitalis and the Power menu


def menu_ask(msg: dict) -> dict:
    """Send the resident menus a request, and block until they answer. Start them if needed.

    The answer comes when a row is picked. {} means that the menu was closed: it was asked for over
    a second ago, or `digitalis menus stop` ended it meanwhile. If the menus end right after the
    request, the new ones get it.
    """
    # Never remove their socket here after a failed call. It may already belong to new menus, and
    # nothing could reach those then.
    end, off = None, RUN / "menu.off"
    was_off = off.exists()                       # stopped before this request: start them
    while end is None or time.monotonic() < end:
        asked, there = time.monotonic(), False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as so:
                so.settimeout(1.0)
                so.connect(str(RUN / "menu.sock"))
                there = True
                so.sendall(json.dumps(msg).encode() + b"\n")
                so.settimeout(None)
                data = b""
                while not data.endswith(b"\n") and (chunk := so.recv(65536)):
                    data += chunk
            if not data and time.monotonic() - asked > 1.0:
                return {}
            return json.loads(data)
        except (OSError, ValueError):
            if off.exists() and (there or not was_off):
                return {}
            if end is None:
                cmd_menus(["start"])
                was_off, end = False, time.monotonic() + 5.0
            time.sleep(0.02)
    raise Fail(f"The menus didn't answer.\n  digitalis menus restart\n  Log: {RUN / 'menu.log'}")


def menu_pick(tag: str, rows: list, name: str = "", **opts) -> int | None:
    """Show rows on the menu card, and return the index of the one picked, or None if it was closed.

    A row is a label, or a dict with fields of Item (widgets/menu/card.py). The tag is in capitals.

    Args:
        name: Which menu this is. Asking for the one that is open closes it.
        opts: Fields of Menu (the same file). `app`, a window's class, puts that app's name before
            the note.
    """
    reply = menu_ask({"op": "show", "name": name, "tag": tag, **opts,
                      "rows": [r if isinstance(r, dict) else {"label": r} for r in rows]})
    i = reply.get("pick")
    return i if isinstance(i, int) and 0 <= i < len(rows) else None


def menu_say(word: str) -> bool:
    """Tell the menus to open something. Return False if they don't run, or hung and were ended."""
    return (told_already() or menu_tell(word)) and heard("menu")


def cmd_menus(args: list[str]) -> None:
    """Handle `digitalis menus`: start, restart or stop the resident menus (widgets/menu)."""
    want = args[0] if args else "start"
    if len(args) > 1 or want not in VERBS:
        usage("menus")
    service("menu", want)


def cmd_launcher(args: list[str]) -> None:
    """Handle `digitalis launcher`: open the launcher on a tab, or close it if it's open.

    The keys use config/hypr/scripts/menu.sh, which does this without Python.
    """
    want = args[0] if args else "apps"
    if len(args) > 1 or want not in ("apps", "run", "windows"):
        usage("launcher")
    if not menu_say(want):
        menu_ask({"op": "open", "what": want})


def cmd_emoji(_: list[str]) -> None:
    """Handle `digitalis emoji`: open the emoji picker."""
    if not menu_say("emoji"):
        menu_ask({"op": "open", "what": "emoji"})


def cmd_keys(_: list[str]) -> None:
    """Handle `digitalis keys`: open the cheat sheet, or close it.

    If the menus aren't running, widgets/keys/keys.py shows the same card, and they are started for
    the next time.
    """
    if tell("keys", signal.SIGTERM) or menu_say("keys"):
        return
    service("keys")
    cmd_menus(["start"])


def cmd_win(_: list[str]) -> None:
    """Handle `digitalis win`: open the window options of the focused window."""
    menu_open("win")


# Seconds for Hyprland's answer. On a busy computer, a key that takes none for "no window" opens nothing.
PATIENT = 10


def menu_win(addr: str = "") -> dict | None:
    """Return the options of the focused window, or of `addr`, or None if there is no window."""
    got = hypr_json("clients" if addr else "activewindow", timeout=PATIENT)
    if got is None:
        notify("Hyprland isn't answering", "Open the window's options again in a moment.", subject="Windows", tag="digitalis-win")
        return None
    w = next((c for c in got if c.get("address") == addr), {}) if addr else got
    addr = w.get("address")
    if not addr:
        notify("No window to act on", "Click one, then open its options again.", subject="Windows", tag="digitalis-win")
        return None
    target = f"address:{addr}"
    floating, pinned, fs = w.get("floating"), w.get("pinned") or tagged(w), w.get("fullscreen", 0)
    grouped = bool(w.get("grouped"))
    ws = (w.get("workspace") or {}).get("name", "?")
    focus = ["dispatch", "focuswindow", target]      # for dispatchers that only act on the focused window

    def row(label: str, do: list, *caps: str, words: str = "", **more) -> dict:
        """Return a row. `words` are what else it is found by."""
        return {"label": label, "do": do, "caps": list(caps), "text": " ".join((label, words, *caps)), **more}
    rows = [
        row("Close", [["digitalis", "close", addr]], "Super", "Q", words="window quit"),
        row("Restore size" if fs == 1 else "Maximise", [focus, ["dispatch", "fullscreen", "1"]], "Super", "Shift", "F",
            words="window maximize"),
        row("Leave fullscreen" if fs == 2 else "Fullscreen", [focus, ["dispatch", "fullscreen", "0"]], "Super", "F",
            words="enter exit window"),
        row("Tile" if floating else "Float", [["dispatch", "togglefloating", target]], "Super", "G", words="window"),
    ]
    if floating:
        rows += [row("Centre", [focus, ["dispatch", "centerwindow"]], "Super", "C", words="center floating window"),
                 row("Unpin" if pinned else "Pin to every workspace", [["dispatch", "pin", target]], "Super", "O", words="on window")]
    else:
        rows += [row("Float and pin to every workspace", [["dispatch", "setfloating", target], ["dispatch", "pin", target]], words="on window")]
    if not floating and not fs:
        rows += [row("Even out the tiles", [["digitalis", "equalize"]], "Super", "=", words="tiled windows")]
    rows += [
        row("Leave the tab group" if grouped else "Start a tab group",
            [focus, ["dispatch", "moveoutofgroup" if grouped else "togglegroup"]], *(() if grouped else ("Super", "Ctrl", "G")),
            words="make"),
        row("Move to workspace…", [["menu", "win-move", addr]], section="Move", more=True, words="window"),
        row("Move to an empty workspace", [["dispatch", "movetoworkspace", f"empty,{target}"]], section="Move", words="window"),
    ]
    if ws in BEHIND and (back := behind(w.get("monitor"))):
        rows += [row(BEHIND[ws][0], [["dispatch", "movetoworkspace", f"{back},{target}"]], "Super", "Alt", BEHIND[ws][1],
                     section="Move", words="window restore unminimise unminimize")]
    if ws != "special:scratch":
        rows += [row("Move to the scratchpad", [["dispatch", "movetoworkspacesilent", f"special:scratch,{target}"]], "Super", "Alt", "S",
                     section="Move", words="window hide minimise minimize", about="Out of sight until you open the scratchpad.")]
    rows += [row(name, [focus, ["dispatch", "movewindow", f"mon:{screen}"]], section="Move", words="window other second screen monitor display")
             for screen, name in other_screens(w.get("monitor"))]
    rows += [
        row("Screenshot", [focus, ["wait", 0.15], ["digitalis", "shot", "window"]],
            "Super", "PrtSc", section="More", words="take a screenshot of the window capture"),
        row("Force quit", [["dispatch", "killwindow", target]], section="More", words="kill",
            about="Ends it now. Anything unsaved is lost."),
    ]
    # The place, by the name it has on the launcher's WINDOWS tab.
    where = {"scratch": "Scratchpad", "dropdown": "Drop-down"}.get(ws[8:], ws[8:]) if ws.startswith("special:") else f"Workspace {ws}"
    return {"tag": "WINDOW", "rows": rows, "rows_max": 17.5, **_win_note(w), "status": where}


# What takes a window out of the places that lie over the workspaces, and the key that does so.
BEHIND = {"special:scratch": ("Bring back from the scratchpad", "S"), "special:dropdown": ("Take out of the drop-down", "`")}


def behind(screen: int | None) -> str:
    """Return the workspace on a screen, as a dispatcher names it, or "" if the screen isn't there."""
    ws = next((m["activeWorkspace"] for m in hypr_json("monitors") or [] if m["id"] == screen), None)
    return "" if ws is None else str(ws["id"]) if ws["id"] > 0 else f"name:{ws['name']}"


def other_screens(here: int | None) -> list[tuple[str, str]]:
    """Return (its name in Hyprland, what the row says) for each screen but the one with this ID."""
    there = [m for m in hypr_json("monitors") or [] if m.get("id") != here]
    if len(there) == 1:
        return [(there[0]["name"], "Move to the other screen")]
    return [(m["name"], f"Move to {m.get('model') or m['name']}") for m in there]


def _win_note(w: dict) -> dict:
    """Return the window's app and title for the foot of the card.

    The menus turn the class into the app's name (menu_from), and the card shortens a long text.
    """
    return {"app": w.get("class") or w.get("initialClass") or "", "note": w.get("title") or ""}


def menu_win_move(addr: str) -> dict:
    target = f"address:{addr}"
    w = next((c for c in (hypr_json("clients", timeout=PATIENT) or []) if c.get("address") == addr), {})
    spaces = hypr_json("workspaces")
    occupied = {x.get("id"): x.get("windows", 0) for x in spaces or []}
    here = (w.get("workspace") or {}).get("id")
    rows = [{"label": f"Workspace {n}", "caps": ["Super", "Alt", str(n % 10)], "current": n == here,
             "hint": "—" if spaces is None else "Empty" if not occupied.get(n) else f"{occupied[n]:,} window{'s' if occupied[n] != 1 else ''}",
             "do": [["dispatch", "movetoworkspace", f"{n},{target}"]]} for n in range(1, 11)]
    return {"tag": "MOVE TO", "rows": rows, **_win_note(w), "verb": "move", "back": ["menu", "win", addr],
            "select": here - 1 if isinstance(here, int) and 1 <= here <= 10 else 0}


def cmd_llm(_: list[str]) -> None:
    """Handle `digitalis llm`: pick a local model to chat with, or unload one from memory.

    The chat opens in OpenCode, as the bar's LLM does, or with `ollama run` if that isn't installed.
    """
    def get(path: str):
        try:
            return ollama_get(path, timeout=1.5)
        except Exception:
            return None
    tags, ps = get("tags"), get("ps")
    if tags is None:
        if not have("ollama"):
            notify("Ollama isn't installed", "Get it from ollama.com.", subject="Ollama", tag="digitalis-llm")
        else:
            notify("Ollama isn't answering", "systemctl start ollama starts it if it's stopped.", subject="Ollama", tag="digitalis-llm")
        return
    loaded = [m["name"] for m in (ps or {}).get("models", [])]
    oc = opencode_exe()
    rows, acts = [], []
    for m in sorted(tags.get("models", []), key=lambda m: m["name"]):
        rows.append({"label": m["name"].removesuffix(":latest"), "section": "Chat", "hint": f"{m.get('size', 0) / 2**30:.1f} GiB",
                     "current": m["name"] in loaded})
        if oc:   # the chat view: the full one has no model option
            acts.append(lambda n=m["name"]: terminal(oc, "mini", "-m", f"ollama/{n}", title=f"opencode · {n}"))
        else:
            acts.append(lambda n=m["name"]: terminal("ollama", "run", n, title=f"ollama · {n}"))
    for n in loaded:
        rows.append({"label": f"Unload {n.removesuffix(':latest')}", "section": "In memory", "counted": False})
        acts.append(lambda n=n: sh("ollama", "stop", n, timeout=30))
    i = menu_pick("OLLAMA MODELS", rows, name="llm", noun=["model", "models"],
                  status=f"{len(loaded):,} in memory" if loaded else "Nothing in memory" if ps else "Ollama didn't say what's in memory",
                  empty=["No models on disk", "ollama pull NAME fetches one."])
    if i is not None:
        acts[i]()


# ───────────────────────────────────────────────────────────── menus
def menu_open(name: str) -> None:
    if not menu_say(name):
        menu_ask({"op": "open", "what": name})


def cmd_menu(_: list[str]) -> None:
    """Handle `digitalis menu`: open the Digitalis menu."""
    menu_open("menu")


def dg_row(label: str, do: list, *caps: str, words: str = "", **more) -> dict:
    """Return a row that runs `digitalis DO...`. `words` are what else it is found by."""
    return {"label": label, "do": [["digitalis", *do]], "caps": list(caps), "text": f"{label} {words}", **more}


def menu_control() -> dict:
    """Return the Digitalis menu: its rows, and what each is set to now.

    A row that leads to another menu brings that menu's rows along, so that typing finds them here.
    """
    st = load_state()
    mode, fx, lit = st["mode"], st["fx"], kbd_lit(st)
    layers = lit or []
    waits = st["perf"] and fx != "off"
    item = labels.state_item(st) if running_pid("wall") else {}
    on = lambda yes: "On" if yes else "Off"
    rows: list[dict] = []

    def leads(label: str, name: str, further: list[dict], words: str, **more) -> None:
        rows.append({"label": label, "section": "Look", "more": True, "do": [["menu", name]], "text": f"{label} look {words}", **more})
        rows.extend({**r, "section": "Look", "under": label} for r in further)

    leads("Mode", "menu-mode", mode_rows(st), "colour color theme appearance dark light", hint=mode_name(load_palette()["mode"][mode]), hint_mode=True,
          about=labels.MODE_ABOUT.get(mode, ""), also=["theme", "themes"])
    leads("Wallpaper", "menu-wall", wall_rows(st), "background picture image photo live animated moving", hint=labels.item_name(item, wall_index()[1], look=False) if item else "Off",
          about=labels.SCENE_ABOUT.get(item.get("scene", ""), ""))
    leads("Screen effect", "menu-fx", fx_rows(st), "fx shader", hint=f"{FX_NAMES[fx]}, waiting" if waits else FX_NAMES[fx],
          about=FX_WAITS if waits else labels.FX_ABOUT[fx])
    if kbd_present():
        names = [KBD_NAMES.get(k, k) for k in layers]
        said = f"{len(names)} layers" if len(names) > 3 else ", ".join(names)
        leads("Keyboard lighting", "menu-kbd", kbd_rows(st), "backlight rgb",
              hint="Not running" if lit is None and st["kbd_on"] else said[:1].upper() + said[1:] or "Off",
              about=labels.KBD_ABOUT[layers[0]] if len(layers) == 1 else "")
    leads("Comfort", "menu-comfort", comfort_rows(st), "eyes accessibility pointer cursor size", hint="Night light" if night_on(st) else "",
          about="Night light, the size of text and pointer, less motion.")
    rows += [
        {"label": "Apps", "section": "Open", "caps": ["Super", "Space"], "do": [["menu", "apps"]],
         "text": "apps launcher open start programs applications files search run command", "about": "Also files, settings and sums, as you type."},
        dg_row("Overview", ["overview"], "Super", "Tab", section="Open", words="open windows workspaces switch task view expose",
               about="Every window and workspace at once."),
        dg_row("Screenshot or recording", ["shot"], "PrtSc", section="Open", words="take open screen capture record video print snip picture photo"),
        dg_row("System console", ["hud"], "Super", "D", words="open dashboard hud cpu memory ram gpu temperature monitor", section="Open",
               about="CPU, memory, graphics and sound on one card."),
        {"label": "Cheat sheet", "section": "Open", "caps": ["Super", "/"], "do": [["menu", "keys"]],
         "text": "cheat sheet open shortcuts keys keyboard keybindings hotkeys help", "about": "Every shortcut, and Enter runs it."},
        {"label": "Power", "section": "Open", "more": True, "caps": ["Super", "Esc"], "do": [["menu", "power", "menu"]],
         "text": "power open menu shut down shutdown restart reboot log out sign out sleep suspend turn off", "about": "Lock, sleep, log out, restart, shut down."},
        dg_row("Window gaps", ["gaps", "toggle"], words="turn on off windows", section="Switches", hint=on(st["gaps"]),
               about="The space between tiled windows."),
        dg_row("Drag zones", ["zones", "toggle"], words="turn on off windows snap tile", section="Switches", hint=on(st["zones"]),
               about="Drag a window onto another and they share the tile."),
        dg_row("Performance mode", ["perf", "toggle"], words="turn on off system games gaming fps motion animations transparency blur reduce accessibility",
               section="Switches", hint=on(st["perf"]), about="No blur, shadows or motion, and a still wallpaper."),
        *further_settings(),
        # The rest shows only while typing.
        {"label": "Replay the start-up check", "under": "Digitalis", "caps": ["Super", "Ctrl", "B"],
         "text": "replay the start-up check sequence bootseq",
         "do": [["spawn", TERMINAL if have(TERMINAL) else "kitty", "--class=digitalis.boot", "-e", SELF, "bootseq"]]},
        {"label": "Programs at login", "under": "Digitalis", "more": True, "do": [["menu", "menu-login"]],
         "text": "programs at login apps startup autostart start automatically boot", "about": "What starts by itself when you log in."},
        dg_row("Repaint everything", ["theme", "reload"], words="reapply current mode", under="Digitalis",
               about="For an app that missed the last colour change."),
        *own_part("menu"),
    ]
    return {"tag": "DIGITALIS", "placeholder": "Mode, wallpaper, sound, network…", "rows": rows, "rows_max": 17.5}


# What the bar's panels, other menus and commands are for, in the words of somebody who looks for it.
ELSEWHERE = (
    ("Sound", ["digitalis", "quick", "audio"], "volume louder quieter mute speakers headphones microphone mixer output input audio device", "Super", "A"),
    ("Network", ["digitalis", "quick", "network"], "wifi wi-fi wireless internet ethernet connection password on off"),
    ("Bluetooth", ["digitalis", "quick", "bluetooth"], "pair connect headset headphones mouse device wireless on off"),
    ("Brightness", ["digitalis", "quick", "display"], "screen display brighter darker dark dim light backlight"),
    ("Screens", ["digitalis", "display", "open"],
     "display monitor second external tv projector mirror duplicate extend resolution refresh rate rotate arrange "
     "connect cable hdmi scale scaling zoom magnify magnifier text size font bigger larger smaller large accessibility"),
    ("Battery and power profile", ["digitalis", "quick", "power"], "charge saver balanced performance energy"),
    ("Calendar and time zone", ["digitalis", "quick", "calendar"], "date clock month week"),
    ("Lock and sleep times", ["digitalis", "quick", "power"], "idle timeout screen screensaver off suspend blank black goes awake keep on stop sleeping"),
    ("USB sticks and drives", ["digitalis", "quick", "system"], "disk card phone memory stick thumb drive open mount eject remove safely"),
    ("What is playing", ["digitalis", "quick", "media"], "music media player song video pause"),
    ("Clipboard history", ["menu", "clip"], "paste copied copy", "Super", "V"),
    ("Emoji", ["menu", "emoji"], "emoticon smiley symbol character picker", "Super", "."),
    ("Ollama models", ["digitalis", "llm"], "llm ai local chat model"),
)


def further_settings() -> list[dict]:
    """Return the rows for what is on the bar or in another menu. They show only while typing."""
    term = [TERMINAL if have(TERMINAL) else "kitty", "-e", "sh", "-c"]
    stay = '; echo; exec "${SHELL:-sh}"'
    rows = [{"label": label, "do": [do], "caps": caps, "text": f"{label} {words} settings"} for label, do, words, *caps in ELSEWHERE
            if label != "Ollama models" or have("ollama")]
    rows += [
        dg_row("Do not disturb", ["dnd", "toggle"], words="dnd notifications silence quiet hide focus presentation turn on off",
               hint="On" if is_quiet(0.5) else "Off", about="Notifications wait unseen until you turn it off."),
        {"label": "Check for problems", "do": [["spawn", *term, f"{SELF} doctor{stay}"]],
         "text": "check for problems something crash crashed screen black doctor repair fix broken wrong error troubleshoot help"},
        {"label": "Update Digitalis", "do": [["spawn", *term, f"{SELF} update{stay}"]], "text": "update upgrade newest version install digitalis"},
        {"label": "Guides", "do": [["digitalis", "docs"]], "text": "guides help documentation docs manual handbook how", "about": "How everything works, in your browser."},
    ]
    if have("gnome-control-center"):
        rows.append({"label": "Printers", "do": [["spawn", "env", "XDG_CURRENT_DESKTOP=GNOME", "gnome-control-center", "printers"]],
                     "text": "printers printer add scanner print queue settings"})
    return [{**r, "under": "Settings" if r["do"][0][1] in ("quick", "display") else "Digitalis"} for r in rows]


# More words for a page of the guides than its title has.
GUIDE_WORDS = {
    "shortcuts-and-input": "mouse pointer speed sensitivity acceleration scroll scrolling direction natural language keymap layout",
    "extend": "own row menu panel bar",
    "troubleshooting": "problem broken black screen",
    "from-another-desktop": "gnome kde plasma windows macos i3 sway switch migrate",
    "undo": "uninstall remove delete digitalis",
}


@functools.lru_cache(maxsize=1)
def guides() -> list[tuple[str, str]]:
    """Return (page, title) of each guide."""
    found = []
    for f in [*sorted((REPO / "docs" / "guides").glob("*.md")), *(REPO / "docs" / "start" / f"{page}.md" for page in ("from-another-desktop", "undo"))]:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            found.append((f.stem, f.read_text().partition("\n")[0].lstrip("# ")))
    return found


def find_rows() -> dict:
    """Return what the launcher finds beside the apps: the Digitalis menu, the Power menu and the guides."""
    said = [(r, "Power") for r in menu_power()["rows"] if r["label"] != TIMES] + [(r, "Digitalis") for r in menu_control()["rows"] if r["label"] not in ("Apps", "Power")]
    said += [({"label": title, "do": [["digitalis", "docs", title]], "text": f"{title} {GUIDE_WORDS.get(page, '')} guide"}, "Guides")
             for page, title in guides()]
    # Among everything else, "Off" doesn't say what goes off.
    return {"rows": [{**r, "section": "", "under": (of := r.get("under") or menu), "label": f"{of} off" if r["label"] == "Off" else r["label"]} for r, menu in said]}


def menu_login() -> dict:
    """Return the programs that start at login, each as a switch, and the way to add one."""
    def row(e: autostart.Login) -> dict:
        if e.why and not e.off:
            return {"label": e.name, "hint": "Doesn't start", "do": [], "text": e.name, "about": f"{e.why[:1].upper()}{e.why[1:]}."}
        return dg_row(e.name, ["autostart", "toggle", e.id], hint="Off" if e.off else "On", about=f"Enter switches it {'on' if e.off else 'off'}, in GNOME too.")
    # What the system would start and Digitalis doesn't is no choice: `digitalis autostart` lists it.
    rows = [row(e) for e in autostart.login_programs() if e.listed and (e.path.parent == autostart.LOGIN_OWN or not e.why)]
    return further_menu("PROGRAMS AT LOGIN", [*rows, {"label": "Add a program…", "more": True, "do": [["menu", "menu-login-add"]], "text": "add a program app"}])


def menu_login_add() -> dict:
    there = {e.id for e in autostart.login_programs()}
    apps = sorted(((name, i) for i, (name, _f) in autostart.installed_apps().items() if i not in there), key=lambda a: a[0].casefold())
    return {**further_menu("ADD A PROGRAM", [dg_row(name, ["autostart", "on", i]) for name, i in apps]), "back": ["menu", "menu-login"],
            "placeholder": "Which program should start at login?"}


FX_WAITS = "It comes on when performance mode ends."
# The layers whose name on the KEYBOARD LIGHTING panel isn't their ID.
KBD_NAMES = {"heat": "CPU load"}


def further_menu(tag: str, rows: list[dict], at: int = 0) -> dict:
    """Return a menu that the Digitalis menu leads to.

    It opens on the row that is on now, so that Enter changes nothing.
    """
    return {"tag": tag, "rows": rows, "rows_max": 16.5, "back": ["menu", "menu"], "select": next((i for i, r in enumerate(rows) if r.get("current")), at)}


def menu_mode() -> dict:
    return further_menu("MODE", mode_rows(load_state()))


def mode_rows(st: dict) -> list[dict]:
    """Return the modes as the bar's tab names them, each in its own accent.

    IRIDIUM's row has no accent, because the hue it stopped at would look like another mode's.
    """
    pal, themes = load_palette()["mode"], load_themes()

    def row(m: str, **more) -> dict:
        return dg_row(pal[m]["label"].upper(), ["theme", m], words=f"{m} colour theme", current=m == st["mode"], glyph=pal[m]["glyph"],
                      mode=True, accent="" if m == DRIFT_MODE else pal[m]["primary_text"], about=labels.MODE_ABOUT.get(m, ""), **more)
    custom = {"current": True, "hint": f"Hue {themes['hue']}°"} if st["mode"] == "custom" else {}
    return [*map(row, BUILTIN_MODES), *(row(n, hint=f"Hue {v['hue']}°") for n, v in themes["saved"].items()),
            dg_row("Custom colour…", ["quick", "display"], words="hue", glyph=pal[BUILTIN_MODES[0]]["glyph"],
                   about="Any hue. Save it and it joins the other modes.", **custom)]


def wall_index() -> tuple:
    """Return the wallpaper library's module and index, or (None, {}) if they can't be read."""
    try:
        return (lib := wall_lib()), lib.load()
    except Exception:  # noqa: BLE001 - the menu opens without the library
        return None, {}


def menu_wall() -> dict:
    st = load_state()
    rows = wall_rows(st)
    # While the wallpaper is off, open on the last one, so that Enter brings it back.
    name = labels.item_name(labels.state_item(st), wall_index()[1], look=False)
    return further_menu("WALLPAPER", rows, next((i for i, r in enumerate(rows) if r["label"] == name), 0))


def wall_rows(st: dict) -> list[dict]:
    """Return the scenes, the videos and models used last, and the playlists."""
    on, cur = bool(running_pid("wall")), labels.state_item(st)
    rows = [dg_row(labels.scene_name(sc), ["wall", sc], current=on and sc == cur.get("scene"), about=labels.scene_about(sc),
                   words=" ".join([sc, *(a for a, i in labels.WALL_ALIASES.items() if i == sc), "scene"]))
            for sc in labels.scene_ids()]
    lib, index = wall_index()
    kinds = wall_running_kinds() if lib else ()
    for kind, table, key in (("feed", "clips", "clip"), ("mesh", "models", "model")):
        words = " ".join([kind, *(a for a, i in labels.WALL_ALIASES.items() if i == kind)])
        rows += [dg_row(labels.item_name({"kind": kind, key: sid}, index, look=False), ["wall", kind, sid], words=f"{sid} {words}",
                        current=on and cur.get("kind") == kind and cur.get(key) == sid)
                 for sid in (lib.recent(index, table, 8) if kind in kinds else ())]
    rows += [dg_row(labels.item_name({"kind": "reel", "name": rid}, index), ["wall", "reel", rid], words=f"{rid} reel playlist",
                    current=on and cur == {"kind": "reel", "name": rid}, hint=f"{len(r['items']):,} item{'s' if len(r['items']) != 1 else ''}")
             for rid, r in (index.get("reels", {}) if "reel" in kinds else {}).items() if r["items"]]
    return [*rows,
            dg_row("Wallpaper off" if on else "Wallpaper on", ["wall", "toggle"], "Super", "W", words="turn the background stop still pause moving", section="More"),
            dg_row("All wallpapers…", ["wall", "manage"], "Super", "Alt", "W", about="Your videos, 3D models and playlists.", section="More",
                   words="open the wallpaper manager library videos models playlists effects layers add import feeds meshes reels clips looks")]


def menu_fx() -> dict:
    return further_menu("SCREEN EFFECT", fx_rows(load_state()))


def fx_rows(st: dict) -> list[dict]:
    waits = lambda f: st["perf"] and f == st["fx"] != "off"
    return [dg_row(FX_NAMES[f], ["fx", f], words=f"fx {f}", current=f == st["fx"], hint="Waiting" if waits(f) else "",
                   about=FX_WAITS if waits(f) else labels.FX_ABOUT[f]) for f in FX_ORDER]


def menu_comfort() -> dict:
    return further_menu("COMFORT", comfort_rows(load_state()))


def comfort_rows(st: dict) -> list[dict]:
    from . import comfort, display, night          # late: only the Digitalis menu and the launcher need them
    gnome = comfort.interface_now(("text-scaling-factor", "cursor-size", "enable-animations"))
    begin, end = map(night.clock, night.hours(st))
    text, pointer = comfort.text_size(gnome), comfort.cursor_size(gnome)
    rows = [dg_row(f"Night light {label}", ["night", word], section="Night light", current=st["night"] == word, about=about,
                   words="warm warmer blue light filter redshift eyes evening")
            for word, label, about in (("off", "off", ""), ("on", "on", "Warmer colours. DISPLAY has the warmth."),
                                       ("auto", f"from {begin} to {end}", "It fades in and out over a minute."))]
    outs = display.hypr_outputs()
    if len(outs) > 1 and st["night"] != "off":
        cold, keys = st.get("night_except") or [], display.screen_keys(outs)
        for o in outs:
            off = keys[o["name"]] in cold
            rows.append(dg_row(f"Night light on {o['name']}", ["night", "screen", o["name"], "on" if off else "off"], section="Night light",
                               hint="Off" if off else "On", about=" ".join(w for w in (o.get("make"), o.get("model")) if w)))
    rows += [dg_row(f"Text at {n}%", ["text", str(n)], section="Size", current=n == text, words=f"font size {way} zoom accessibility scaling")
             for n, way in from_here((100, 110, 125, 150), text)]
    rows += [dg_row(f"Pointer at {n} px", ["pointer", str(n)], section="Size", current=n == pointer, words=f"mouse cursor size {way} accessibility")
             for n, way in from_here(tuple(n for n in (24, 32, 48, 64, 96) if n <= comfort.cursor_most(outs)), pointer)]
    return [*rows, dg_row("Less motion", ["motion", "toggle"], section="Motion", hint="Off" if comfort.motion(gnome) else "On",
                          words="reduce motion animations animation still accessibility dizzy", about="Nothing slides or fades, and the wallpaper stands still.")]


def from_here(sizes: tuple, now: float) -> list[tuple[int, str]]:
    """Return each size with the words for the way there. "smaller" is only the next one down, as it would find the first."""
    more, less = [n for n in sizes if n > now] or sizes[-1:], ([n for n in sizes if n < now] or sizes)[-1 if now > sizes[0] else 0]
    return [(n, " ".join(["bigger larger large"] * (n in more) + ["smaller small"] * (n == less))) for n in sizes]


def night_on(st: dict) -> bool:
    from . import night
    return bool(night.level(st, time.time())[0])


def menu_kbd() -> dict:
    """Return the lighting menu. If the lighting isn't running, it opens on what there was.

    With several layers on, it opens on the row for the panel, where they are combined. A row here
    would leave only its own layer on.
    """
    rows, layers = kbd_rows(st := load_state()), kbd_layers(st["kbd"])
    menu = further_menu("KEYBOARD LIGHTING", rows)
    own = [i for i, r in enumerate(rows) if layers == r["do"][0][2:]]
    return {**menu, "select": own[0] if own else len(rows) - 1 if layers else 0}


def kbd_lit(st: dict) -> list[str] | None:
    """Return the layers on the keyboard now, or None if nothing runs that draws them."""
    return kbd_layers(st["kbd"]) if st.get("kbd_on") and running_pid("kbd") else None


def kbd_rows(st: dict) -> list[dict]:
    on = kbd_lit(st) or []
    return [*(dg_row(k.capitalize(), ["kbd", k], current=k in on, about=labels.KBD_ABOUT[k]) for k in ("flow", "solid", "music", "keys")),
            *([dg_row("Lighting off", ["kbd", "off"], words="turn")] if on else ()),
            dg_row("All lighting…", ["quick", "lighting"], words="open the panel", about="Every layer, with brightness and speed.")]


OWN_FIELDS = {"label": str, "do": list, "menu": str, "ask": (bool, str), "section": str, "about": str, "hint": str, "glyph": str, "caps": list, "words": str}
OWN_MENUS = {"digitalis": "menu", "power": "power"}
# Commands that end the session under its open windows or sleep unlocked, and what does it well.
ROUGH = {"reboot": "session end reboot", "poweroff": "session end poweroff", "halt": "session end poweroff", "shutdown": "session end poweroff",
         "suspend": "sleep"}


def own_rows() -> tuple[list[dict], list[tuple[int, str, str]]]:
    """Read menu.local.json. Return its rows, and what is wrong as (line, text, menu).

    A mistake takes only its own row out. The menu is "" if the mistake is in the file as a whole.
    """
    try:
        text = LOCAL_MENU.read_text()
    except FileNotFoundError:
        if LOCAL_MENU.is_symlink():
            return [], [(0, f"It's a link to {os.readlink(LOCAL_MENU)}, which isn't there.", "")]
        return [], []
    except PermissionError:
        return [], [(0, "You may not read it. chmod u+r repairs that.", "")]
    except UnicodeDecodeError:
        return [], [(0, "It isn't text in UTF-8.", "")]
    except (OSError, ValueError) as e:
        return [], [(0, f"It can't be read: {getattr(e, 'strerror', '') or e}.", "")]
    # Comments become spaces, so that the lines stay where they are.
    text = re.sub(r'("(?:[^"\\\n]|\\.)*")|//[^\n]*', lambda m: m[1] or " " * len(m[0]), text)
    line = lambda at: text.count("\n", 0, at) + 1
    skip = lambda at: re.compile(r"\s*").match(text, at).end()
    rows, wrong, decoder = [], [], json.JSONDecoder()
    at = skip(0)
    if text[at:at + 1] != "[":
        return [], [(line(at), "The file is a list of rows, and begins with [.", "")]
    at = skip(at + 1)
    while text[at:at + 1] != "]":
        try:
            raw, end = decoder.raw_decode(text, at)
        except ValueError as e:
            return rows, [*wrong, (getattr(e, "lineno", line(at)), "This isn't JSON any more. Look for a comma or a quote mark, here or just before.", "")]
        row, said = own_row(raw)
        menu = OWN_MENUS.get(str(raw.get("menu", "digitalis")) if isinstance(raw, dict) else "", "")
        rows += [row] if row else []
        wrong += [(line(at), said, menu)] if said else []
        at = skip(end)
        if text[at:at + 1] == ",":
            at = skip(at + 1)
            if text[at:at + 1] == "]":
                return rows, [*wrong, (line(at), "The last row has a comma after it. Take it out.", "")]
        elif text[at:at + 1] != "]":
            return rows, [*wrong, (line(at), "There's a comma missing between two rows, or the ] at the end.", "")]
    return rows, wrong


def own_row(raw: object) -> tuple[dict | None, str]:
    """Return a row of the user's as the menus take it, or None, and what is wrong with it, or ""."""
    if not isinstance(raw, dict):
        return None, 'A row is written in braces: {"label": "…", "do": […]}.'
    label, steps, menu = raw.get("label"), raw.get("do"), raw.get("menu", "digitalis")
    if not isinstance(label, str) or not label.strip():
        return None, "The row has no label."
    if not isinstance(menu, str) or menu not in OWN_MENUS:
        return None, f"{label}: menu can be \"digitalis\" or \"power\"."
    if not isinstance(steps, list) or not steps or not all(isinstance(s, list) and all(isinstance(a, str) for a in s) for s in steps):
        return None, f'{label}: do is a list of steps, and each step a list of words: [["spawn", "ghostty"]].'
    for s in steps:
        if len(s) < 2 or s[0] not in ("spawn", "digitalis"):
            return None, f"{label}: a step begins with \"spawn\" and a program, or with \"digitalis\" and a command."
    from .commands import SWITCH, USES
    if bad := next((s[1] for s in steps if s[0] == "digitalis" and s[1] not in {u.command for u in USES}), ""):
        return None, f"{label}: there's no command called digitalis {bad}."
    steps = [[os.path.expanduser(a) if a.startswith("~/") else a for a in s] for s in steps]      # there's no shell to do it
    kinds = {k: v for k, v in raw.items() if k in OWN_FIELDS and isinstance(v, OWN_FIELDS[k])}
    ends = any(s[1:3] == ["session", "end"] and s[0] == "digitalis" for s in steps)
    row = {"label": label, "own": True, "in": OWN_MENUS[menu], "text": f"{label} {kinds.get('words', '')}", "do": steps, "ends": ends,
           "section": kinds.get("section", "" if menu == "power" else "Local"), **{k: kinds[k] for k in ("hint", "glyph", "about") if k in kinds}}
    if all(isinstance(c, str) for c in kinds.get("caps", ())):
        row["caps"] = kinds.get("caps", [])
    if asks := kinds.get("ask", ends):
        row |= {"ask": asks, "more": True, "do": [["menu", f"{OWN_MENUS[menu]}-ask", label]], "then": steps}
    if odd := next((k for k in raw if k not in kinds), ""):
        return row, f"{label}: {odd} isn't a field." + near(odd, list(OWN_FIELDS)) if odd not in OWN_FIELDS else f"{label}: {odd} can't be {raw[odd]!r}."
    if bare := next((s[1] for s in steps if s[0] == "digitalis" and s[2:] == [] and s[1] in SWITCH), ""):
        return row, f"{label}: digitalis {bare} only says what is on. Write {json.dumps(['digitalis', *SWITCH[bare].split()])}."
    if rough := next((r for s in steps if s[0] == "spawn" and (r := ROUGH.get(s[2] if s[1] == "systemctl" and s[2:] else s[1]))), ""):
        return row, f"{label}: that {'can sleep unlocked' if rough == 'sleep' else 'leaves no app time to save'}. Use digitalis {rough}."
    return row, ""


def own_part(menu: str) -> list[dict]:
    """Return the user's rows for one menu, and a row that says so if the file has a mistake."""
    rows, wrong = own_rows()
    found = [r for r in rows if r["in"] == menu]
    if mine := [(line, what) for line, what, where in wrong if where in ("", menu)]:
        at, what = mine[0]
        print(f"menu.local.json, line {at}: {what}", file=sys.stderr, flush=True)
        found.append({"label": f"menu.local.json has a mistake in line {at}" if at else "menu.local.json can't be read", "own": True, "about": what,
                      "section": "" if menu == "power" else "Local", "do": [["spawn", "xdg-open", str(LOCAL_MENU)]]})
    return found


def own_ask(menu: str, label: str) -> dict | None:
    """Return the question before a row of the user's own."""
    r = next((r for r in own_rows()[0] if r["in"] == menu and r["label"] == label and "then" in r), None)
    if r is None:                                    # the file was changed while the menu was open
        return None
    said = r["ask"] if isinstance(r["ask"], str) else ""
    lead = labels.end_question(label, said) if r["ends"] else said or f"{label}?"
    return {"tag": "POWER" if menu == "power" else "DIGITALIS", "lead": lead, "back": ["menu", menu],
            "rows": [{"glyph": "󰜺", "label": "Cancel", "do": []}, {"glyph": r.get("glyph", ""), "label": label, "do": r["then"]}]}


def cmd_power(_: list[str]) -> None:
    """Handle `digitalis power`: open the Power menu."""
    menu_open("power")


POWER = (
    # Not `loginctl lock-session` and `systemctl suspend`: they need hypridle to hear logind and
    # lock. Without it, Lock did nothing and the computer slept unlocked.
    ("󰌾", "Lock", [str(CONF / "hypr/scripts/lock.sh")], ["Super", "L"], "", "Your apps keep running."),
    ("󰤄", "Sleep", ["digitalis", "sleep"], [], "suspend", "Locks first."),
    # What ends the session goes through session_end in session.py, which says why.
    ("󰍃", "Log out", ["digitalis", "session", "end", "logout"], [], "logout log off sign out switch user account", "Back to the login screen."),
    ("󰜉", "Restart", ["digitalis", "session", "end", "reboot"], [], "reboot", ""),
    ("󰍛", "Restart to UEFI setup", ["digitalis", "session", "end", "firmware"], [], "bios firmware",
     "The firmware settings, better known as the BIOS."),
    ("󰐥", "Shut down", ["digitalis", "session", "end", "poweroff"], [], "shutdown power turn off poweroff halt computer pc", ""),
)


def power_step(cmd: list[str]) -> list:
    """Return a POWER command as a menu step."""
    return list(cmd) if cmd[0] == "digitalis" else ["spawn", *cmd]


TIMES = "Lock and sleep times…"          # the launcher has it from ELSEWHERE, with more words


def menu_power(came_from: str = "") -> dict:
    rows = []
    for i, (glyph, label, cmd, caps, words, about) in enumerate(POWER):
        asks = "session" in cmd
        rows.append({"glyph": glyph, "label": label, "caps": caps, "more": asks, "text": f"{label} {words}", "about": about,
                     "do": [["menu", "power-ask", i]] if asks else [power_step(cmd)]})
    rows += own_part("power")
    rows.append(dg_row(TIMES, ["quick", "power"], glyph="󰒲", words="open settings idle timers", about=idle_words()))
    return {"tag": "POWER", "rows": rows, **({"back": ["menu", came_from]} if came_from else {})}


def idle_words() -> str:
    """Return when the screen locks and the computer sleeps by itself, as a sentence."""
    if load_state()["stay_awake"]:
        return "Staying awake until you switch it off."
    idle = idle_settings()
    after = {k: "" if idle[k] == "never" else f"after {idle[k][:-1]} {'min' if idle[k][-1] == 'm' else 'h'}" for k in ("lock", "sleep")}
    said = ", ".join(f"{k} {t}" if t else f"never {k}" for k, t in after.items()) if any(after.values()) else "never lock or sleep"
    # Plugged in, a laptop stays awake unless its setting says otherwise (hold_awake in watch.py).
    return f"On battery: {said}." if idle["ac"] == "awake" and hw().batteries() else f"{said[:1].upper()}{said[1:]}."


def menu_power_ask(which: int | str) -> dict | None:
    """Return the question before a row of POWER, by its place, or before one of the user's, by its label."""
    if isinstance(which, str):
        return own_ask("power", which)
    from common.apps import others_here              # only when needed: it imports gi
    glyph, label, cmd, *_ = POWER[which]
    return {"tag": "POWER", "lead": labels.end_question(label, others=others_here() if cmd[-1] != "logout" else None), "back": ["menu", "power"],
            "rows": [{"glyph": "󰜺", "label": "Cancel", "do": []}, {"glyph": glyph, "label": label, "do": [power_step(cmd)]}]}


def cmd_clip(args: list[str]) -> None:
    """Handle `digitalis clip`: open the clipboard history, or start, restart or stop what fills it."""
    if len(args) > 1 or args and args[0] not in VERBS:
        usage("clip")
    if args:
        service("clip", args[0])
    else:
        menu_open("clip")


# `cliphist list` cuts an entry after so many characters, and doesn't show that it did.
CLIP_CUT = 100
# Pixels of the largest picture that its row shows. Decoding takes 3 bytes for each, or 4, and a file of 5 MB, which
# the history still takes, can have 1,600 million of them. Two 8K screens beside each other are 66 million.
CLIP_PIXELS = 70_000_000
# The entries to keep, in a second history of cliphist's own: the first one drops its oldest, and
# "Forget all of it" empties that. cliphist has its file in XDG_CACHE_HOME.
CLIP_KEPT = Path(os.environ.get("XDG_STATE_HOME", HOME / ".local/state")) / "digitalis/clipboard"
CLIP_READ = """printf '%s\\n' "$1" | cliphist decode"""
CLIP_FORGET = """printf '%s\\n' "$1" | cliphist delete"""
# Puts an entry back on the clipboard. $1 is its number and a tab. Text is offered
# as text/plain, because wl-copy would offer a script or a key only as its own type, which no text
# field takes. An entry deleted meanwhile decodes to nothing with status 0, and copying nothing
# would empty the clipboard. It ends with 0 for text, 3 for a picture and 4 if there is nothing to paste
# and it has said so. After any other status the menu says that nothing was copied.
CLIP_COPY = r"""entry() { printf '%s\n' "$1" | cliphist decode; }
if [ "$(entry "$1" | head -c 1 | wc -c)" -eq 0 ]; then
    if entry "$1" >/dev/null 2>&1; then set -- "That entry is gone" "It's no longer in the history."
    else set -- "The clipboard history couldn't be read"; fi
    notify-send -a Clipboard -h string:desktop-entry:digitalis -h string:x-canonical-private-synchronous:digitalis-clip -- "$@"
    exit 4
fi
if entry "$1" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; then entry "$1" | wl-copy --type text/plain
else entry "$1" | wl-copy && exit 3; fi"""


def clip_history(kept: bool, *args: str, data: bytes | None = None) -> bytes:
    """Run cliphist on the history, or on the kept entries, and return what it prints. OSError if it fails."""
    env = {**os.environ, "XDG_CACHE_HOME": str(CLIP_KEPT)} if kept else None
    try:
        r = subprocess.run(["cliphist", *args], input=data or b"", capture_output=True, timeout=5, env=env)
    except subprocess.TimeoutExpired as e:
        raise OSError("cliphist hangs") from e
    # It fails too if nothing was ever copied: "please store something first".
    if r.returncode and b"store something" not in r.stderr:
        raise OSError(r.stderr.decode(errors="replace").strip())
    return r.stdout


def clip_list(kept: bool) -> list[str]:
    """Return the entries, newest first, as cliphist lists them: a number, a tab and the beginning."""
    if kept and not CLIP_KEPT.is_dir():
        return []
    # An entry copied from an old Latin-1 file isn't UTF-8: cliphist finds it by its number. And no
    # splitlines(), which also cuts at control characters.
    return [ln for ln in clip_history(kept, "list").decode(errors="replace").split("\n") if ln.strip()][:200]


def menu_clip_keep(number: str, keep: bool) -> dict | None:
    """Keep an entry of the history, or put a kept one back at its top. Return the menu as it is then.

    It leaves the one place only once it is in the other.
    """
    try:
        if data := clip_history(not keep, "decode", data=f"{number}\t".encode()):
            CLIP_KEPT.mkdir(parents=True, exist_ok=True, mode=0o700)
            clip_history(keep, "-max-items", "100000" if keep else "500", "store", data=data)
            clip_history(not keep, "delete", data=f"{number}\t".encode())
    except OSError as e:
        print(f"digitalis: keeping a copied entry: {e}", file=sys.stderr, flush=True)
    return menu_clip()


def menu_clip() -> dict | None:
    def say(title: str, body: str = "") -> None:             # not notify()'s number: that would pass for a menu
        notify(title, body, subject="Clipboard", tag="digitalis-clip")
    if not have("cliphist"):
        return say("Clipboard history needs cliphist", "sudo apt install cliphist, then log out and back in.")
    try:
        kept, lines = clip_list(True), clip_list(False)
        # A kept text that was used again is in the history too. It needs no second row, and is forgotten in both.
        same = {text: n for n, _, text in (ln.partition("\t") for ln in kept) if not text.startswith("[[ binary")}
        read = lambda kept, n: clip_history(kept, "decode", data=f"{n}\t".encode())
        twice = {same[text]: n for n, _, text in (ln.partition("\t") for ln in lines) if text in same and read(True, same[text]) == read(False, n)}
        lines = [ln for ln in lines if ln.partition("\t")[0] not in twice.values()]
    except OSError:
        return say("The clipboard history couldn't be read")
    if not kept and not lines:
        return say("Nothing copied yet", "Text and pictures you copy will be here.")
    rows = []
    for ln in [*kept, *lines]:
        mine = len(rows) < len(kept)
        number, _, text = ln.partition("\t")
        # The number is enough for cliphist, and any account can read a command line.
        ln = f"{number}\t"
        run = [*(["env", f"XDG_CACHE_HOME={CLIP_KEPT}"] if mine else []), "sh", "-c"]
        does = {"do": [["paste", *run, CLIP_COPY, "sh", ln]], "forget": [["spawn", *run, CLIP_FORGET, "sh", ln]],
                "keep": ["clip-keep", number, not mine], "kept": mine, "section": "" if not kept else "Kept" if mine else "Copied"}
        if mine and number in twice:
            does["forget"].append(["spawn", "sh", "-c", CLIP_FORGET, "sh", f"{twice[number]}\t"])
        # cliphist's words for a picture: "[[ binary data 2 MiB png 2560x1600 ]]"
        if m := re.fullmatch(r"\[\[ binary data (.+?) (\w+) (\d+)x(\d+) \]\]", text.strip()):
            size = [int(m[3]), int(m[4])]                      # from the picture's header
            rows.append({"glyph": "󰋩", "label": "Image", "picture": [*run, CLIP_READ, "sh", ln] if size[0] * size[1] <= CLIP_PIXELS else [], "size": size, "hint": f"{m[2]} · {m[3]} × {m[4]} · {m[1]}",
                         "text": f"image picture {m[2]}", **does})
        else:
            cut = "…" if len(text) >= CLIP_CUT else ""
            rows.append({"glyph": "󰅍", "label": " ".join(text.split())[:300] + cut, **does})
    if lines:
        rows.append({"glyph": "󰩺", "label": "Forget all of it…", "more": True, "counted": False, "text": "forget all clear delete empty history", "do": [["menu", "clip-ask"]]})
    return {"tag": "CLIPBOARD HISTORY", "rows": rows, "noun": ["entry", "entries"], "empty": ["Nothing left here", "Text and pictures you copy will be here."], "verb": "paste", "also": ["SHIFT+ENTER", "COPY"], "width": 720}


def menu_clip_ask() -> dict:
    stays = "What is on the clipboard now stays there" + (", and so do the entries you keep." if CLIP_KEPT.is_dir() and clip_list(True) else ".")
    return {"tag": "CLIPBOARD HISTORY", "lead": f"Forget everything you copied?\n{stays}", "back": ["menu", "clip"],
            "rows": [{"glyph": "󰜺", "label": "Cancel", "do": []}, {"glyph": "󰩺", "label": "Forget all of it", "do": [["spawn", "cliphist", "wipe"]]}]}


def as_bound(build):
    """Return a builder whose rows show the keys that are bound now, not those of binds.conf."""
    def built(*args) -> dict | None:
        spec = build(*args)
        rows = [r for r in (spec or {}).get("rows", ()) if r.get("caps") and not r.get("own")]
        if rows:
            live = binds.now()
            for r in rows:
                r["caps"] = live.caps(*r["caps"])
        return spec
    return built


# Each menu's builder. A key or a command opens the first four. NAME-... opens from NAME, and the
# key of NAME closes it.
MENUS = {"win": as_bound(menu_win), "menu": as_bound(menu_control), "power": as_bound(menu_power), "clip": menu_clip, "clip-ask": menu_clip_ask, "clip-keep": menu_clip_keep,
         "find-rows": as_bound(find_rows), "win-move": as_bound(menu_win_move), "power-ask": menu_power_ask, "menu-ask": lambda label: own_ask("menu", label),
         "menu-mode": menu_mode, "menu-wall": as_bound(menu_wall), "menu-fx": menu_fx, "menu-comfort": menu_comfort, "menu-kbd": menu_kbd,
         "menu-login": menu_login, "menu-login-add": menu_login_add}
