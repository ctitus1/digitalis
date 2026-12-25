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
    ["menu", NAME, ARG, ...]        another menu on the same card, or the cheat sheet (keys)
"""
from __future__ import annotations

import json
import os
import re
import signal
import socket
import subprocess
import sys
import time

from .base import RUN, SELF, STATE_DIR, Fail, hw, near, usage
from .proc import TERMINAL, have, notify, running_pid, sh, tell, terminal
from .hypr import hypr_json, ipc
from .state import (
    BUILTIN_MODES, DRIFT_MODE, FX_NAMES, FX_ORDER, idle_settings, kbd_layers, load_state, load_themes,
)
from .palette import load_palette, mode_name
from .kbd import kbd_present
from .residents import VERBS, menu_tell, service
from .windows import opencode_exe
from .wall_core import wall_lib, wall_running_kinds

from common import binds, labels      # base has put widgets/ on sys.path
from common.ollama import url as ollama_url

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
    if not menu_tell(want):
        menu_ask({"op": "open", "what": want})


def cmd_emoji(_: list[str]) -> None:
    """Handle `digitalis emoji`: open the emoji picker."""
    if not menu_tell("emoji"):
        menu_ask({"op": "open", "what": "emoji"})


def cmd_keys(_: list[str]) -> None:
    """Handle `digitalis keys`: open the cheat sheet, or close it.

    If the menus aren't running, widgets/keys/keys.py shows the same card, and they are started for
    the next time.
    """
    if tell("keys", signal.SIGTERM) or menu_tell("keys"):
        return
    service("keys")
    cmd_menus(["start"])


def cmd_win(_: list[str]) -> None:
    """Handle `digitalis win`: open the window options of the focused window."""
    menu_open("win")


def menu_win(addr: str = "") -> dict | None:
    """Return the options of the focused window, or of `addr`, or None if there is no window."""
    w = (next((c for c in hypr_json("clients") or [] if c.get("address") == addr), {}) if addr else hypr_json("activewindow")) or {}
    addr = w.get("address")
    if not addr:
        notify("No window to act on", "Click one, then open its options again.", subject="Windows", tag="digitalis-win")
        return None
    target = f"address:{addr}"
    floating, pinned, fs = w.get("floating"), w.get("pinned"), w.get("fullscreen", 0)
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
    if ws != "special:scratch":                      # there, Move to workspace… takes it out
        rows += [row("Move to the scratchpad", [["dispatch", "movetoworkspacesilent", f"special:scratch,{target}"]],
                     section="Move", words="window hide", about="Out of sight until you open the scratchpad.")]
    rows += [
        row("Screenshot", [focus, ["wait", 0.15], ["digitalis", "shot", "window"]],
            "Super", "PrtSc", section="More", words="take a screenshot of the window capture"),
        row("Force quit", [["dispatch", "killwindow", target]], section="More", words="kill",
            about="Ends it now. Anything unsaved is lost."),
    ]
    # The place, by the name it has on the launcher's WINDOWS tab.
    where = {"scratch": "Scratchpad", "dropdown": "Drop-down"}.get(ws[8:], ws[8:]) if ws.startswith("special:") else f"Workspace {ws}"
    return {"tag": "WINDOW", "rows": rows, **_win_note(w), "status": where}


def _win_note(w: dict) -> dict:
    """Return the window's app and title for the foot of the card.

    The menus turn the class into the app's name (menu_from), and the card shortens a long text.
    """
    return {"app": w.get("class") or w.get("initialClass") or "", "note": w.get("title") or ""}


def menu_win_move(addr: str) -> dict:
    target = f"address:{addr}"
    w = next((c for c in (hypr_json("clients") or []) if c.get("address") == addr), {})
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
        import urllib.request
        try:
            with urllib.request.urlopen(f"{ollama_url()}/api/{path}", timeout=1.5) as r:
                return json.load(r)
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
    if not menu_tell(name):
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

    leads("Mode", "menu-mode", mode_rows(st), "colour color theme", hint=mode_name(load_palette()["mode"][mode]), hint_mode=True,
          about=labels.MODE_ABOUT.get(mode, ""))
    leads("Wallpaper", "menu-wall", wall_rows(st), "background", hint=labels.item_name(item, wall_index()[1], look=False) if item else "Off",
          about=labels.SCENE_ABOUT.get(item.get("scene", ""), ""))
    leads("Screen effect", "menu-fx", fx_rows(st), "fx shader", hint=f"{FX_NAMES[fx]}, waiting" if waits else FX_NAMES[fx],
          about=FX_WAITS if waits else labels.FX_ABOUT[fx])
    if kbd_present():
        names = [KBD_NAMES.get(k, k) for k in layers]
        said = f"{len(names)} layers" if len(names) > 3 else ", ".join(names)
        leads("Keyboard lighting", "menu-kbd", kbd_rows(st), "backlight rgb",
              hint="Not running" if lit is None and st["kbd_on"] else said[:1].upper() + said[1:] or "Off",
              about=labels.KBD_ABOUT[layers[0]] if len(layers) == 1 else "")
    rows += [
        dg_row("Window gaps", ["gaps", "toggle"], words="turn on off windows", section="Windows", hint=on(st["gaps"]),
               about="The space between tiled windows."),
        dg_row("Drag zones", ["zones", "toggle"], words="turn on off windows snap tile", section="Windows", hint=on(running_pid("zones")),
               about="Drag a window onto another and they share the tile."),
        dg_row("Performance mode", ["perf", "toggle"], words="turn on off system games fps", section="System", hint=on(st["perf"]),
               about="No blur, shadows or motion, and a still wallpaper."),
        dg_row("System console", ["hud"], "Super", "D", words="open dashboard hud", section="System",
               about="CPU, memory, graphics and sound on one card."),
        {"label": "Cheat sheet", "section": "System", "caps": ["Super", "/"], "do": [["menu", "keys"]],
         "text": "cheat sheet system shortcuts keys help", "about": "Every shortcut, and Enter runs it."},
        # These two show only while typing.
        {"label": "Replay the start-up check", "section": "System", "under": "System", "caps": ["Super", "Ctrl", "B"],
         "text": "replay the start-up check sequence bootseq",
         "do": [["spawn", TERMINAL if have(TERMINAL) else "kitty", "--class=digitalis.boot", "-e", SELF, "bootseq"]]},
        dg_row("Repaint everything", ["theme", "reload"], words="reapply current mode", section="System", under="System",
               about="For an app that missed the last colour change."),
        *own_part("menu"),
    ]
    return {"tag": "DIGITALIS", "placeholder": "Mode, wallpaper, screen effect…", "rows": rows}


FX_WAITS = "It comes on when performance mode ends."
# The layers whose name on the KEYBOARD LIGHTING panel isn't their ID.
KBD_NAMES = {"heat": "CPU load"}


def further_menu(tag: str, rows: list[dict], at: int = 0) -> dict:
    """Return a menu that the Digitalis menu leads to.

    It opens on the row that is on now, so that Enter changes nothing.
    """
    return {"tag": tag, "rows": rows, "back": ["menu", "menu"], "select": next((i for i, r in enumerate(rows) if r.get("current")), at)}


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
            dg_row("Wallpaper off" if on else "Wallpaper on", ["wall", "toggle"], "Super", "W", words="turn the"),
            dg_row("All wallpapers…", ["wall", "manage"], "Super", "Alt", "W", about="Your videos, 3D models and playlists.",
                   words="open the wallpaper manager library videos models playlists effects layers add import feeds meshes reels clips looks")]


def menu_fx() -> dict:
    return further_menu("SCREEN EFFECT", fx_rows(load_state()))


def fx_rows(st: dict) -> list[dict]:
    waits = lambda f: st["perf"] and f == st["fx"] != "off"
    return [dg_row(FX_NAMES[f], ["fx", f], words=f"fx {f}", current=f == st["fx"], hint="Waiting" if waits(f) else "",
                   about=FX_WAITS if waits(f) else labels.FX_ABOUT[f]) for f in FX_ORDER]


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
        return [], []
    except (OSError, ValueError) as e:
        return [], [(0, f"It can't be read: {e}.", "")]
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
    from .commands import USES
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
    """Return the question before a row of the user's own, with the apps that are open if it ends the session."""
    r = next((r for r in own_rows()[0] if r["in"] == menu and r["label"] == label and "then" in r), None)
    if r is None:                                    # the file was changed while the menu was open
        return None
    said = r["ask"] if isinstance(r["ask"], str) else ""
    lead = end_question(label, open_apps(), said) if r["ends"] else said or f"{label}?"
    return {"tag": "POWER" if menu == "power" else "DIGITALIS", "lead": lead, "back": ["menu", menu],
            "rows": [{"glyph": "󰜺", "label": "Cancel", "do": []}, {"glyph": r.get("glyph", ""), "label": label, "do": r["then"]}]}


def cmd_power(_: list[str]) -> None:
    """Handle `digitalis power`: open the Power menu."""
    menu_open("power")


POWER = (
    # Not `loginctl lock-session` and `systemctl suspend`: they need hypridle to hear logind and
    # lock. Without it, Lock did nothing and the computer slept unlocked.
    ("󰌾", "Lock", ["digitalis", "lock"], ["Super", "L"], "", "Your apps keep running."),
    ("󰤄", "Sleep", ["digitalis", "sleep"], [], "suspend", "Locks first."),
    # What ends the session goes through session_end in session.py, which says why.
    ("󰍃", "Log out", ["digitalis", "session", "end", "logout"], [], "logout log off sign out", "Back to the login screen."),
    ("󰜉", "Restart", ["digitalis", "session", "end", "reboot"], [], "reboot", ""),
    ("󰍛", "Restart to UEFI setup", ["digitalis", "session", "end", "firmware"], [], "bios firmware",
     "The firmware settings, better known as the BIOS."),
    ("󰐥", "Shut down", ["digitalis", "session", "end", "poweroff"], [], "shutdown power turn off", ""),
)


def power_step(cmd: list[str]) -> list:
    """Return a POWER command as a menu step."""
    return list(cmd) if cmd[0] == "digitalis" else ["spawn", *cmd]


def menu_power() -> dict:
    rows = []
    for i, (glyph, label, cmd, caps, words, about) in enumerate(POWER):
        asks = cmd[1] == "session"
        rows.append({"glyph": glyph, "label": label, "caps": caps, "more": asks, "text": f"{label} {words}", "about": about,
                     "do": [["menu", "power-ask", i]] if asks else [power_step(cmd)]})
    rows += own_part("power")
    rows.append(dg_row("Lock and sleep times…", ["quick", "power"], glyph="󰒲", words="open settings idle timers", about=idle_words()))
    return {"tag": "POWER", "rows": rows}


def idle_words() -> str:
    """Return when the screen locks and the computer sleeps by itself, as a sentence."""
    idle = idle_settings()
    after = {k: "" if idle[k] == "never" else f"after {idle[k][:-1]} {'min' if idle[k][-1] == 'm' else 'h'}" for k in ("lock", "sleep")}
    said = ", ".join(f"{k} {t}" if t else f"never {k}" for k, t in after.items()) if any(after.values()) else "never lock or sleep"
    # Plugged in, a laptop stays awake unless its setting says otherwise (hold_awake in watch.py).
    return f"On battery: {said}." if idle["ac"] == "awake" and hw().batteries() else f"{said[:1].upper()}{said[1:]}."


def open_apps() -> list[str] | None:
    """Return the apps that have a window, the last used first.

    None if Hyprland takes longer than 0.3 s, because a menu waits for this. Of Digitalis's own
    windows only the drop-down terminal counts, since something of the user's may run in it.
    """
    from common.apps import app_name                 # only when needed: it imports gi
    got = ipc.get("clients", timeout=0.3)
    if not isinstance(got, list):
        return None
    names = []
    for c in sorted(got, key=lambda c: c.get("focusHistoryID", 99)):
        cls = c.get("class") or c.get("initialClass") or ""
        if cls == "digitalis.dropdown":
            names.append("the drop-down terminal")
        elif c.get("mapped", True) and not cls.startswith(("digitalis.", "digitalis-")):
            name = app_name(cls)
            names.append(name[:1].upper() + name[1:] or c.get("title") or "an unnamed window")
    return list(dict.fromkeys(names))


def end_question(verb: str, apps: list[str] | None, own: str = "") -> str:
    """Return the Power menu's question, with what happens to open work on a second line.

    `own` is a question of the user's, which then stands on the first.
    """
    care = "Save first: not every app reminds you."
    if apps is None:
        return f"{own or verb + '?'}\nOpen apps will be asked to close. {care}"
    if not apps:
        return own or f"{verb} now?"
    named = f"{len(apps)} apps" if len(apps) > 3 else " and ".join(filter(None, (", ".join(apps[:-1]), apps[-1])))
    if own:
        return f"{own}\n{named[:1].upper()}{named[1:]} will be asked to close. {care}"
    return f"{verb} with {named} open?\n{'They' if len(apps) > 1 else 'It'}'ll be asked to close. {care}"


def menu_power_ask(which: int | str) -> dict | None:
    """Return the question before a row of POWER, by its place, or before one of the user's, by its label."""
    if isinstance(which, str):
        return own_ask("power", which)
    glyph, label, cmd, *_ = POWER[which]
    return {"tag": "POWER", "lead": end_question(label, open_apps()), "back": ["menu", "power"],
            "rows": [{"glyph": "󰜺", "label": "Cancel", "do": []}, {"glyph": glyph, "label": label, "do": [power_step(cmd)]}]}


def cmd_clip(_: list[str]) -> None:
    """Handle `digitalis clip`: open the clipboard history."""
    menu_open("clip")


# Puts an entry back on the clipboard. $1 is the line by which cliphist listed it. Text is offered
# as text/plain, because wl-copy would offer a script or a key only as its own type, which no text
# field takes. An entry deleted meanwhile decodes to nothing with status 0, and copying nothing
# would empty the clipboard.
CLIP_COPY = r"""entry() { printf '%s\n' "$1" | cliphist decode; }
if [ "$(entry "$1" | head -c 1 | wc -c)" -eq 0 ]; then
    if entry "$1" >/dev/null 2>&1; then set -- "That entry is gone" "It's no longer in the history."
    else set -- "The clipboard history couldn't be read"; fi
    exec notify-send -a Clipboard -h string:desktop-entry:digitalis -h string:x-canonical-private-synchronous:digitalis-clip "$@"
fi
if entry "$1" | iconv -f UTF-8 -t UTF-8 >/dev/null 2>&1; then entry "$1" | wl-copy --type text/plain
else entry "$1" | wl-copy; fi"""


def menu_clip() -> dict | None:
    say = lambda title, body="": notify(title, body, subject="Clipboard", tag="digitalis-clip")
    if not have("cliphist"):
        return say("Clipboard history needs cliphist", "sudo apt install cliphist, then log out and back in.")
    try:
        # An entry copied from an old Latin-1 file isn't UTF-8. cliphist finds it by its number.
        r = subprocess.run(["cliphist", "list"], text=True, errors="replace", capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return say("The clipboard history couldn't be read")
    # cliphist also fails if nothing was ever copied: "please store something first".
    if r.returncode and "store something" not in r.stderr:
        return say("The clipboard history couldn't be read")
    # Not splitlines(), which also cuts at control characters.
    lines = [ln for ln in r.stdout.split("\n") if ln.strip()][:200]
    if not lines:
        return say("Nothing copied yet", "Text and pictures you copy will be here.")
    rows = []
    for ln in lines:
        text = ln.partition("\t")[2]
        do = [["spawn", "sh", "-c", CLIP_COPY, "sh", ln]]
        # cliphist's words for a picture: "[[ binary data 2 MiB png 2560x1600 ]]"
        if m := re.fullmatch(r"\[\[ binary data (.+?) (\w+) (\d+)x(\d+) \]\]", text.strip()):
            rows.append({"glyph": "󰋩", "label": "Image", "hint": f"{m[2]} · {m[3]} × {m[4]} · {m[1]}",
                         "text": f"image picture {m[2]}", "do": do})
        else:
            rows.append({"glyph": "󰅍", "label": " ".join(text.split())[:300], "do": do})
    return {"tag": "CLIPBOARD HISTORY", "rows": rows, "noun": ["entry", "entries"], "verb": "copy", "width": 720}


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
MENUS = {"win": as_bound(menu_win), "menu": as_bound(menu_control), "power": as_bound(menu_power), "clip": menu_clip,
         "win-move": as_bound(menu_win_move), "power-ask": menu_power_ask, "menu-ask": lambda label: own_ask("menu", label),
         "menu-mode": menu_mode, "menu-wall": as_bound(menu_wall), "menu-fx": menu_fx, "menu-kbd": menu_kbd}
