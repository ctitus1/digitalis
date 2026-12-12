#!/usr/bin/env python3
"""digitalis-menu: every menu on one card, resident so a menu opens in a frame.

What it shows (the card is widgets/menu/card.py, the styles templates/menu.css):
  launcher   APPS (the installed apps, most used first), RUN (a command) and WINDOWS (go to one),
             three tabs of one menu: Ctrl+Tab or a click on the tab's name in the foot
  emoji      every emoji, by group, the last ones used first; Enter copies it (and types it when
             wtype is installed)
  keys       the cheat sheet (widgets/keys/keys.py), every bind live from Hyprland
  win menu power clip
             window options, the control menu, the power menu and the clipboard history. Their rows
             and what a pick does are written in bin/digitalis (MENUS); that file is loaded here
             once, so a key opens its menu without starting Python
  anything   a menu the CLI builds and waits on itself (Ollama's models): `digitalis` sends the rows
             and gets back the row picked

How it is told:
  RUN/menu.fifo   a word a line: launcher | run | windows | emoji | keys | win | menu | power | clip |
                  close. Asking for the menu that is open closes it. A shell writes here without
                  starting anything, which is how the keys reach it in a few milliseconds
                  (config/hypr/scripts/menu.sh).
  RUN/menu.sock   a line of JSON, answered with a line of JSON:
                  {"op": "show", "name": …, "tag": …, "rows": [{"label": …, "caps": […], …}], …}
                      -> {"pick": index} or {"pick": null} (closed)
                  {"op": "open", "what": "launcher"} · {"op": "close"} · {"op": "state"} · {"op": "ping"}

Idle it does nothing: no timers, no polling; the styles are checked when a menu opens, so a mode
switch needs no signal. One at a time (RUN/menu.only), pid in RUN/menu.pid, errors in RUN/menu.log.
The FIFO is there, and read, before the pid file and the process name say a menu is running (menu.sh
writes only once both do).

What it starts (an app, a command, a terminal, a pick's steps), Hyprland starts (`dispatch exec`):
with the session's environment and in the home directory, whatever shell the menu itself was
(re)started from; only the clipboard and typing helpers are our own children.
Signals: SIGTERM quit
"""
from __future__ import annotations

import ctypes
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import shlex
import shutil
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(1, str(HERE.parent / "keys"))
import card  # noqa: E402
from card import Gio, GLib, Gtk, Item, Menu, hypr, unix_signal  # noqa: E402

# what we were started with for our own drawing (bin/digitalis widget_env) is ours alone: a
# program started from here must not inherit our driver choice (common/env.py)
from common import env as _env  # noqa: E402

RUN = _env.runtime_dir()
SOCK, FIFO = RUN / "menu.sock", RUN / "menu.fifo"
STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "digitalis" / "menu.json"
TERMINAL = os.environ.get("DIGITALIS_TERMINAL", "ghostty")     # keep in step with bin/digitalis (terminal())
CLI = HERE.parents[1] / "bin" / "digitalis"
MODES = ("APPS", "RUN", "WINDOWS")
OPEN = {"launcher": 0, "apps": 0, "run": 1, "windows": 2}
THAW_CLASS = "digitalis-thaw"           # widgets/thaw's 10 ms window: not one to go to

CLEAN_ENV = _env.child_env()
LAUNCH_HINTS = (("ENTER", "OPEN"), ("CTRL TAB", "NEXT TAB"), ("ESC", "CLOSE"))
EMOJI_GROUPS = ("Smileys", "People", "Components", "Animals and nature", "Food and drink", "Travel and places",
                "Activities", "Objects", "Symbols", "Flags")


def load_state() -> dict:
    """How often each app was opened and the emoji used last. Missing or damaged, it starts again;
    the first time, the app counts come from rofi's history, so the launcher keeps its order."""
    st = {"apps": {}, "emoji": []}
    try:
        got = json.loads(STATE.read_text())
        if isinstance(got.get("apps"), dict):
            st["apps"] = {str(k): int(v) for k, v in got["apps"].items() if isinstance(v, int)}
        if isinstance(got.get("emoji"), list):
            st["emoji"] = [str(e) for e in got["emoji"]][:24]
        return st
    except (OSError, ValueError, AttributeError):
        pass
    try:
        for line in (Path.home() / ".cache" / "rofi3.druncache").read_text().splitlines():
            n, _, app = line.partition(" ")
            if n.isdigit() and int(n) > 0 and app:
                st["apps"][app] = int(n)
    except OSError:
        pass
    return st


def save_state(st: dict) -> None:
    try:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(st))
        tmp.replace(STATE)
    except OSError as e:
        print("menu: saving the history:", repr(e), file=sys.stderr, flush=True)


def execute(command: str) -> None:
    """Start a program as a key would: by Hyprland, with the session's environment and its working
    directory, not as our child. Without Hyprland (the IPC failing), from here, in the home
    directory, with our environment less what is ours alone."""
    try:
        if hypr(f"dispatch exec {command}").strip() == "ok":
            return
    except OSError as e:
        print("menu: exec:", repr(e), file=sys.stderr, flush=True)
    try:
        p = subprocess.Popen(["sh", "-c", command], env=CLEAN_ENV, cwd=Path.home(), stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        threading.Thread(target=p.wait, daemon=True).start()
    except OSError as e:
        print("menu: exec:", repr(e), file=sys.stderr, flush=True)


def terminal() -> str | None:
    """The session's terminal, as bin/digitalis picks it: $DIGITALIS_TERMINAL (Ghostty), else kitty."""
    for t in (TERMINAL, "kitty"):
        if shutil.which(t):
            return t
    print(f"menu: no terminal: neither {TERMINAL} nor kitty is installed", file=sys.stderr, flush=True)
    return None


def in_terminal(argv: list[str], cwd: str = "", stay: bool = False) -> str | None:
    """The shell command that runs argv in a terminal window (both Ghostty and kitty take -e), in
    cwd when given. stay: the window stays open after it, at a shell, so its output can be read (a
    command run from the RUN tab; an app that is a terminal program closes with it)."""
    term = terminal()
    if term is None:
        return None
    if stay:
        script = shlex.join(argv) if len(argv) > 1 else argv[0]
        argv = ["sh", "-c", script + '; exec "${SHELL:-sh}"']
    cmd = f"{shlex.quote(term)} -e {shlex.join(argv)}"
    return f"cd {shlex.quote(cwd)} && exec {cmd}" if cwd else cmd


def dbus_activatable(app) -> bool:
    """Whether the entry is started over the session bus (DBusActivatable=true), as Files is."""
    try:
        return app.has_key("DBusActivatable") and app.get_boolean("DBusActivatable")
    except (AttributeError, TypeError, GLib.Error):
        return False


def expand_exec(cmdline: str, name: str = "", path: str = "") -> list[str]:
    """A desktop entry's Exec line as argv, its field codes expanded the way a launch with no files
    does (the Desktop Entry spec): %f %F %u %U %i and the deprecated ones go, %c is the app's
    name, %k its entry's path, %% a percent sign; a code inside an argument (--file=%f) goes the
    same way and leaves the rest of the argument."""
    out = []
    for arg in shlex.split(cmdline):
        if arg in ("%f", "%F", "%u", "%U", "%i", "%d", "%D", "%n", "%N", "%v", "%m"):
            continue
        val, i = [], 0
        while i < len(arg):
            if arg[i] == "%" and i + 1 < len(arg):
                code = arg[i + 1]
                val.append({"%": "%", "c": name, "k": path}.get(code, ""))
                i += 2
            else:
                val.append(arg[i])
                i += 1
        out.append("".join(val))
    return out


def word_score(w: str, name: str, words: list, keys: list, exe: str, desc: str) -> float | None:
    """How well one typed word fits an entry: its name first (whole, its start, a word's start,
    anywhere), then what it is also known by (keywords, the generic name, the program), then its
    description, then the letters in order ("frfx"). None: it doesn't."""
    if name == w:
        return 100
    if name.startswith(w):
        return 90
    if any(p.startswith(w) for p in words):
        return 80
    if w in keys:
        return 55                                  # "lock" is the power menu's word before it is part of "Clocks"
    if w in name:
        return 52
    if any(k.startswith(w) for k in keys):
        return 50
    if exe.startswith(w):
        return 48
    if len(w) > 1 and "".join(p[0] for p in words).startswith(w):
        return 45                                  # initials: "vsc" for Visual Studio Code
    if any(w in k for k in keys) or w in exe:
        return 35
    if w in desc:
        return 25
    if len(w) > 2:
        at = 0
        for ch in w:
            at = name.find(ch, at) + 1
            if not at:
                return None
        return 15
    return None


# ── launcher: apps ─────────────────────────────────────────────────────────────
class Apps:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.items: list | None = None
        self.by_class: dict = {}
        # an app installed or removed: read them again the next time the launcher opens
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", lambda *_: setattr(self, "items", None))

    def load(self) -> list:
        if self.items is not None:
            return self.items
        items, self.by_class = [], {}
        for a in Gio.AppInfo.get_all():
            try:
                name = a.get_display_name() or a.get_name() or ""
                app_id = a.get_id() or ""
                exe = Path(a.get_executable() or "").name.lower()
                generic = (a.get_generic_name() or "") if hasattr(a, "get_generic_name") else ""
                keys = [k.lower() for k in (a.get_keywords() or [])] if hasattr(a, "get_keywords") else []
                wmclass = (a.get_startup_wm_class() or "") if hasattr(a, "get_startup_wm_class") else ""
            except (TypeError, GLib.Error):
                continue
            for key in (app_id.removesuffix(".desktop").lower(), wmclass.lower(), exe):
                if key and a.get_icon() is not None:
                    self.by_class.setdefault(key, a.get_icon())
            if not name or not a.should_show():
                continue
            # a row is the icon and the name, as on any launcher; the description is only searched
            desc = a.get_description() or generic
            it = Item(label=name, icon=a.get_icon() or "application-x-executable", data=a)
            low = name.lower()
            it.match = (low, low.replace("-", " ").split(), keys + generic.lower().split(), exe, desc.lower())
            it.app_id = app_id
            items.append(it)
        self.items = items
        self.sort()
        return items

    def sort(self) -> None:
        """With nothing typed: the apps you open most, then the rest by name."""
        used = self.state["apps"]
        self.items.sort(key=lambda it: (-used.get(it.app_id, 0), it.label.lower()))

    def rank(self, it: Item, words: list) -> float | None:
        total = 0.0
        for w in words:
            s = word_score(w, *it.match)
            if s is None:
                return None
            total += s
        # between two that fit equally, the one opened more often; never enough to pass a better fit
        # (the closest two kinds of fit are 2 apart: the bonus stays under that)
        return total / len(words) + min(self.state["apps"].get(it.app_id, 0), 20) * 0.09

    def menu(self) -> Menu:
        return Menu(tag="APPS", items=self.load(), name="launcher", noun=("app", "apps"), rank=self.rank,
                    hints=LAUNCH_HINTS, modes=MODES, mode=0, rows=10.5, placeholder="Search apps",
                    empty=("No apps found", "Nothing installed has a launcher entry"),
                    nomatch=("No app matches", "Ctrl+Tab runs it as a command instead"))

    def launch(self, it: Item) -> None:
        a = it.data
        used = self.state["apps"]
        used[it.app_id] = used.get(it.app_id, 0) + 1
        save_state(self.state)
        self.sort()
        path = a.get_filename() if hasattr(a, "get_filename") else None
        try:
            in_terminal = bool(path) and a.get_boolean("Terminal")
        except (TypeError, GLib.Error):
            in_terminal = False
        if in_terminal:
            # GLib only knows a fixed list of terminals (ours isn't on it): run the entry's command
            # in the session's own terminal, its field codes expanded, in the entry's Path=
            try:
                argv = expand_exec(a.get_string("Exec") or a.get_commandline() or "", it.label, path)
                cwd = a.get_string("Path") or "" if a.has_key("Path") else ""
            except (TypeError, GLib.Error, ValueError) as e:
                print("menu: launch:", repr(e), file=sys.stderr, flush=True)
                return
            if argv and (cmd := in_terminal(argv, cwd)):
                execute(cmd)
        elif path and dbus_activatable(a):
            # Started by the session bus, not by a command: ask from here. `gio launch` sends the
            # request and exits at once, and while the bus starts the app it drops a request whose
            # sender has gone, so Files, Settings and the rest never opened unless already running.
            # The menu stays connected; the bus starts the app with the session's environment.
            try:
                a.launch([], None)
            except GLib.Error as e:
                print("menu: launch:", repr(e), file=sys.stderr, flush=True)
                execute(f"gio launch {shlex.quote(path)}")
        elif path:
            execute(f"gio launch {shlex.quote(path)}")
        else:
            execute(a.get_commandline() or "")


# ── launcher: run a command ────────────────────────────────────────────────────
class Commands:
    def __init__(self) -> None:
        self.stamp = None
        self.items: list = []

    def load(self) -> list:
        dirs = [d for d in dict.fromkeys(os.environ.get("PATH", "").split(os.pathsep)) if d]
        stamp = []
        for d in dirs:
            try:
                stamp.append((d, os.stat(d).st_mtime_ns))
            except OSError:
                pass
        if stamp == self.stamp:
            return self.items
        names = set()
        for d, _ in stamp:
            try:
                with os.scandir(d) as scan:
                    names.update(e.name for e in scan if not e.name.startswith(".") and e.is_file() and os.access(e.path, os.X_OK))
            except OSError:
                pass
        # letters first, case aside: sorted plainly the list opens on "3cpio", "GET" and "["
        self.stamp = stamp
        self.items = [Item(label=n, data=n) for n in sorted(names, key=lambda n: (not n[:1].isalpha(), n.lower(), n))]
        return self.items

    @staticmethod
    def rank(it: Item, words: list) -> float | None:
        w = words[0]                         # the program; the rest are its arguments
        return 100 if it.text == w else 90 - len(it.text) * 0.01 if it.text.startswith(w) else 50 if w in it.text else None

    @staticmethod
    def typed(query: str, shown: list) -> list:
        """What was typed runs as typed: first when it has arguments (no program is named like
        that), last when it is the start of a name that the rows above complete."""
        row = Item(label=query, glyph="\uf120", hint="run as typed", data=query)
        if " " in query:
            return [row]
        return shown if any(it.data == query for it in shown) else shown + [row]

    def menu(self) -> Menu:
        return Menu(tag="RUN", items=self.load(), name="launcher", noun=("command", "commands"), rank=self.rank,
                    extra=self.typed, modes=MODES, mode=1, rows=10.5,
                    placeholder="A command (Shift+Enter runs it in a terminal)",
                    hints=(("ENTER", "RUN"), ("CTRL TAB", "NEXT TAB"), ("ESC", "CLOSE")),
                    empty=("No commands found", "PATH is empty"))

    @staticmethod
    def run(it: Item, query: str, shift: bool) -> None:
        # a row completes the program's name; what was typed after it still goes along
        args = query.split(None, 1)[1] if " " in query and it.data != query else ""
        command = f"{it.data} {args}".strip()
        if not shift:
            execute(command)
        # in a terminal: the whole line one argument to a shell there (its pipes and && with it),
        # and the window kept open at a shell afterwards, so `df -h` can be read
        elif cmd := in_terminal([command], stay=True):
            execute(cmd)


# ── launcher: windows ──────────────────────────────────────────────────────────
def windows_menu(apps: Apps) -> Menu:
    apps.load()
    try:
        clients = [c for c in json.loads(hypr("j/clients")) if c.get("mapped", True) and not c.get("hidden")
                   and c.get("class") != THAW_CLASS]
    except (OSError, ValueError):
        clients = []
    clients.sort(key=lambda c: c.get("focusHistoryID", 99))          # most recently used first
    items = []
    for c in clients:
        cls = c.get("class") or c.get("initialClass") or ""
        ws = (c.get("workspace") or {}).get("name", "")
        ws = {"scratch": "scratchpad", "dropdown": "drop-down"}.get(ws[8:], ws[8:]) if ws.startswith("special:") else f"workspace {ws}"
        items.append(Item(label=c.get("title") or cls or "Untitled", sub=cls, hint=ws,
                          icon=apps.by_class.get(cls.lower()) or "application-x-executable", data=c.get("address")))
    # opened from a window, that window is the first row: start on the one before it, as Alt+Tab does
    return Menu(tag="WINDOWS", items=items, name="launcher", noun=("window", "windows"), modes=MODES, mode=2,
                rows=10.5, placeholder="Search windows", select=1 if len(items) > 1 else 0,
                hints=(("ENTER", "GO TO"), ("CTRL TAB", "NEXT TAB"), ("ESC", "CLOSE")),
                empty=("No windows open", "Ctrl+Tab goes back to the apps"))


# ── emoji ──────────────────────────────────────────────────────────────────────
class Emoji:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.items: list | None = None

    def load(self) -> list:
        """GTK's own emoji table (the one its emoji chooser uses): nothing to install."""
        if self.items is None:
            self.items = []
            try:
                data = Gio.resources_lookup_data("/org/gtk/libgtk/emoji/en.data", Gio.ResourceLookupFlags.NONE)
                table = GLib.Variant.new_from_bytes(GLib.VariantType.new("a(aussasasu)"), data, True).unpack()
            except (GLib.Error, TypeError, ValueError) as e:
                print("menu: GTK's emoji table:", repr(e), file=sys.stderr, flush=True)
                table = []
            for codes, name, _short, words, _more, group in table:
                # 0 and U+1F3FB mark where a skin tone may go: left out, the emoji is the plain one
                ch = "".join(chr(c) for c in codes if c not in (0, 0x1F3FB))
                it = Item(label=name[:1].upper() + name[1:], emoji=ch, data=ch,
                          section=EMOJI_GROUPS[group] if group < len(EMOJI_GROUPS) else "More",
                          text=" ".join([name.lower(), *words]))
                it.match = (name.lower(), name.lower().split(), list(words), "", "")
                self.items.append(it)
        return self.items

    def rank(self, it: Item, words: list) -> float | None:
        """Every word must be in the name or its keywords (no letters-in-order guesses: with 1,900
        rows they match everything); a name that starts with it comes before a keyword. The
        Recent copies are left out of a search (their originals are in it), and an emoji used
        lately wins a tie, the latest first (less than the 2 between two kinds of fit)."""
        if it.section == "Recent":
            return None
        total = 0.0
        for w in words:
            if w not in it.text:
                return None
            total += word_score(w, *it.match) or 20
        recent = self.state["emoji"]
        bonus = (1 - recent.index(it.data) / len(recent)) * 0.9 if it.data in recent else 0.0
        return total / len(words) + bonus

    def menu(self) -> Menu:
        every = self.load()
        by_char = {it.data: it for it in every}
        recent = []
        for ch in self.state["emoji"]:
            if ch in by_char:
                it = Item(label=by_char[ch].label, emoji=ch, data=ch, section="Recent", text=by_char[ch].text)
                it.match = by_char[ch].match
                recent.append(it)
        typing = shutil.which("wtype") is not None
        return Menu(tag="EMOJI", items=recent + every, name="emoji", noun=("emoji", "emoji"), rank=self.rank,
                    placeholder="Search emoji", hints=(("ENTER", "TYPE" if typing else "COPY"), ("↑ ↓", "MOVE"), ("ESC", "CLOSE")),
                    empty=("No emoji found", "GTK's emoji table didn't load"))

    def use(self, it: Item) -> None:
        ch = it.data
        self.state["emoji"] = [ch] + [e for e in self.state["emoji"] if e != ch][:23]
        save_state(self.state)
        home = Path.home()             # (wl-copy stays behind, holding the selection: never in a dir that may go)
        try:
            subprocess.Popen(["wl-copy", "--", ch], env=CLEAN_ENV, cwd=home, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if shutil.which("wtype"):
                # once the menu is gone and the window has the keyboard back
                GLib.timeout_add(150, lambda: bool(subprocess.Popen(["wtype", "--", ch], env=CLEAN_ENV, cwd=home)) and False)
            else:
                subprocess.Popen(["notify-send", "-a", "digitalis", "-t", "2500", "-h",
                                  "string:x-canonical-private-synchronous:digitalis-emoji",
                                  f"{ch}  copied", "Paste it with Ctrl+V"], env=CLEAN_ENV, cwd=home)
        except OSError as e:
            print("menu: emoji:", repr(e), file=sys.stderr, flush=True)


# ── menus written as data (the socket's, and bin/digitalis' MENUS) ─────────────
def menu_from(spec: dict, name: str) -> Menu:
    rows = [r for r in spec.get("rows", []) if isinstance(r, dict)]
    items = [Item(label=str(r.get("label", "")), section=str(r.get("section", "")),
                  caps=tuple(str(c) for c in r.get("caps", ())), hint=str(r.get("hint", "")),
                  sub=str(r.get("sub", "")), glyph=str(r.get("glyph", "")),
                  current=bool(r.get("current")), more=bool(r.get("more")), accent=str(r.get("accent", "")),
                  text=str(r.get("text", "")).lower(), data=r.get("do")) for r in rows]
    opt = {k: spec[k] for k in ("status", "note", "lead", "placeholder") if isinstance(spec.get(k), str)}
    opt["status_mode"] = spec.get("status_mode") is True
    for k in ("width", "select"):
        if isinstance(spec.get(k), int):
            opt[k] = spec[k]
    if isinstance(spec.get("rows_max"), (int, float)):
        opt["rows"] = float(spec["rows_max"])
    for k in ("noun", "empty"):
        if isinstance(spec.get(k), (list, tuple)) and len(spec[k]) == 2:
            opt[k] = tuple(str(x) for x in spec[k])
    if isinstance(spec.get("verb"), str):
        opt["hints"] = (("ENTER", spec["verb"].upper()),) + card.HINTS[1:]
    return Menu(tag=str(spec.get("tag", "MENU")), items=items, name=name, **opt)


def load_cli():
    """bin/digitalis as a module, for its MENUS: the rows of the window, control, power and clipboard
    menus are built by the same code whether a key or the command asks, and built here, in a
    process that is already running."""
    loader = importlib.machinery.SourceFileLoader("digitalis_cli", str(CLI))
    spec = importlib.util.spec_from_loader("digitalis_cli", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def carry_out(steps: list) -> None:
    """What a picked row does (bin/digitalis, "menus"), off the UI thread, once the card has gone."""
    def start(argv: list) -> None:
        # started by Hyprland, as a key would (execute): the session's environment, never the
        # shell's the menu was restarted from
        execute(shlex.join(str(a) for a in argv))

    def work() -> None:
        time.sleep(0.1)                  # the card's layer goes first: the window has the keyboard again
        for step in steps:
            try:
                kind, args = step[0], step[1:]
                if kind == "dispatch":
                    hypr(" ".join(["dispatch", *(str(a) for a in args)]))
                elif kind == "digitalis":
                    start([sys.executable, str(CLI.with_name("dg")), *args])     # bin/dg: from the bytecode cache
                elif kind == "spawn":
                    start(args)
                elif kind == "wait":
                    time.sleep(float(args[0]))
            except (OSError, ValueError, IndexError, TypeError) as e:
                print("menu: step", step, repr(e), file=sys.stderr, flush=True)
    if steps:
        threading.Thread(target=work, daemon=True).start()


# ── the resident app ───────────────────────────────────────────────────────────
class App(Gtk.Application):
    def __init__(self, first: str | None, plain: bool) -> None:
        super().__init__(application_id=None)
        self.first, self.plain = first, plain
        self.state = load_state()
        self.apps, self.commands, self.emoji = Apps(self.state), Commands(), Emoji(self.state)
        self.keys_cache = None           # (Hyprland's answer, the menu made from it)
        self.cli = None                  # bin/digitalis, for its MENUS
        self.name = None                 # the menu that is up
        self.conn = None                 # the CLI waiting for its answer
        self.handler = None              # or what to do with a pick ourselves
        self.keep = False                # that handler closes the card itself
        self.linger = 0                  # the card held for a submenu that is on its way
        self.bufs: dict = {}             # socket -> bytes read so far
        self.building: str | None = None     # a CLI menu being built (on a thread), to show when done
        self.cli_lock = threading.Lock()
        self.jobs: list = []                 # builds for the builder thread, one at a time
        self.jobs_cv = threading.Condition()
        threading.Thread(target=self.builder, daemon=True, name="menus").start()
        self.connect("activate", self.build)

    def build(self, _app) -> None:
        self.hold()                      # resident: no window is no reason to quit
        self.win = card.Window(self, "digitalis-menu", self.picked, self.close, self.set_mode, plain=self.plain)
        self.win.load_css()
        unix_signal(signal.SIGTERM, self.quit)
        try:
            SOCK.unlink()
        except OSError:
            pass
        self.server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_CLOEXEC)
        self.server.bind(str(SOCK))
        self.server.listen(8)
        self.server.setblocking(False)
        GLib.io_add_watch(self.server.fileno(), GLib.IO_IN, self.on_connect)
        # the FIFO, opened by main() before anyone was told we are here: what came meanwhile waits in it
        GLib.io_add_watch(self.fifo, GLib.IO_IN, self.on_fifo)
        # the launcher's rows are made now, so the first Super tap has nothing to build; the CLI's
        # menus are loaded on the builder thread (a 4,000-line file to run)
        GLib.idle_add(lambda: self.first is None and self.win.warm(self.apps.menu()) and False)
        self.job(self.builders)
        if self.first:
            self.open(self.first)

    # what is up -----------------------------------------------------------------
    def show(self, menu: Menu, conn=None, handler=None, keep: bool = False) -> None:
        self.building = None             # a menu still being built would only replace this one
        if self.linger:
            GLib.source_remove(self.linger)
            self.linger = 0
        if self.conn is not None and self.conn is not conn:
            self.answer(self.conn, {"pick": None})       # a new menu takes the card: the old one was closed
        self.name, self.conn, self.handler, self.keep = menu.name, conn, handler, keep
        self.win.show(menu)

    def close(self) -> None:
        self.building = None
        if self.linger:
            GLib.source_remove(self.linger)
            self.linger = 0
        if self.conn is not None:
            self.answer(self.conn, {"pick": None})
        self.name = self.conn = self.handler = None
        self.win.hide()

    def picked(self, it: Item, query: str, shift: bool) -> None:
        conn, handler = self.conn, self.handler
        if conn is not None:
            menu = self.win.card.menu
            self.conn = self.name = None
            if it.more:
                # the CLI answers with the next menu in a moment: the card stays, inert, so the two
                # read as one menu changing rather than one closing and another opening
                self.win.card.set_sensitive(False)
                self.linger = GLib.timeout_add(700, self.linger_over)
            else:
                self.win.hide()
            self.answer(conn, {"pick": menu.items.index(it)})
        elif handler is not None:
            if not self.keep:            # (a handler that may put up another menu closes the card itself)
                self.close()
            handler(it, query, shift)

    def linger_over(self) -> bool:
        self.linger = 0
        self.close()
        return False

    def open(self, what: str) -> None:
        """One of our own menus, by name; the one that is up closes instead."""
        if what == "close":
            self.close()
        elif what in OPEN:
            if self.name == "launcher" and self.win.win.get_visible():
                self.close()
            else:
                self.set_mode(OPEN[what])
        elif what == "emoji":
            if self.name == "emoji":
                self.close()
            else:
                self.show(self.emoji.menu(), handler=lambda it, _q, _s: self.emoji.use(it))
        elif what == "keys":
            if self.name == "keys":
                self.close()
            else:
                self.show(self.keys_menu(), handler=lambda it, _q, _s: keys.run_bind(it.data))
        elif "-" not in what and (self.cli is None or what in self.cli.MENUS):
            if (self.name and self.name.split("-")[0] == what) or (self.building and self.building.split("-")[0] == what):
                self.close()                                       # it, or a menu it led to
            else:
                self.built(what)
        else:
            print("menu: unknown menu:", what, file=sys.stderr, flush=True)

    def builders(self) -> dict:
        """bin/digitalis' MENUS, loaded once (from any thread)."""
        with self.cli_lock:
            if self.cli is None:
                try:
                    self.cli = load_cli()
                except Exception as e:  # noqa: BLE001  whatever is wrong with that file, the launcher still works
                    print(f"menu: loading {CLI}:", repr(e), file=sys.stderr, flush=True)
                    return {}
            return self.cli.MENUS

    def built(self, name: str, *args) -> None:
        """A menu from bin/digitalis' MENUS, built on a thread (a builder may run a program:
        cliphist, notify-send, the CLI itself loading) and shown when it is ready, unless the
        menu was closed or another taken meanwhile. A pick's steps run once the card has gone,
        unless the first is another menu, which takes the card over as it is."""
        self.building = name

        def work() -> None:
            try:
                fn = self.builders().get(name)
                if fn is None:
                    print("menu: unknown menu:", name, file=sys.stderr, flush=True)
                spec = fn(*args) if fn else None
            except Exception as e:  # noqa: BLE001  a builder that fails must not take the menus down
                print(f"menu: {name}:", repr(e), file=sys.stderr, flush=True)
                spec = None
            GLib.idle_add(lambda: self.ready(name, spec) and False)
        self.job(work)

    def job(self, fn) -> None:
        with self.jobs_cv:
            self.jobs.append(fn)
            self.jobs_cv.notify()

    def builder(self) -> None:
        """The one thread the CLI's menus are built on, for as long as the menu runs (a thread
        per menu left a malloc arena behind each time, and the memory grew with every menu)."""
        while True:
            with self.jobs_cv:
                while not self.jobs:
                    self.jobs_cv.wait()
                fn = self.jobs.pop(0)
            try:
                fn()
            except Exception as e:  # noqa: BLE001  a job that fails must not end the thread
                print("menu: builder:", repr(e), file=sys.stderr, flush=True)

    def ready(self, name: str, spec: dict | None) -> None:
        """A built menu is here: shown, if it is still the one asked for."""
        if self.building != name:
            return
        self.building = None
        if spec is None:                 # nothing to show (the builder has said why)
            self.close()
            return

        def pick(it: Item, _query: str, _shift: bool) -> None:
            steps = it.data or []
            if steps and steps[0][0] == "menu":
                self.built(*steps[0][1:])
            else:
                self.close()
                carry_out(steps)
        self.show(menu_from(spec, name), handler=pick, keep=True)

    def set_mode(self, i: int) -> None:
        if i == 0:
            self.show(self.apps.menu(), handler=lambda it, _q, _s: self.apps.launch(it))
        elif i == 1:
            self.show(self.commands.menu(), handler=self.commands.run)
        else:
            # after the menu has gone and Hyprland has given the keyboard back, or that would undo it
            self.show(windows_menu(self.apps), handler=lambda it, _q, _s: GLib.timeout_add(
                60, lambda: bool(hypr(f"dispatch focuswindow address:{it.data}")) and False))

    def keys_menu(self) -> Menu:
        """The cheat sheet, rebuilt only when the binds have changed."""
        try:
            raw = hypr("j/binds")
        except OSError:
            raw = ""
        if self.keys_cache is None or self.keys_cache[0] != raw:
            self.keys_cache = (raw, keys.menu(raw))
        return self.keys_cache[1]

    # the CLI's menus ------------------------------------------------------------
    def from_cli(self, conn, msg: dict) -> None:
        op = msg.get("op")
        if op == "ping":
            self.answer(conn, {"ok": True})
        elif op == "state":
            # what is on the card, for `digitalis menus state` and the tests
            c, up = self.win.card, self.win.win.get_visible()
            sel = c.selected()
            self.answer(conn, {"open": up, "name": self.name, "tag": c.menu.tag if c.menu else None,
                               "keyboard": self.win.win.is_active(), "query": c.entry.get_text(),
                               "rows": len(c.shown), "selected": sel.label if sel else None,
                               "index": c.shown.index(sel) if sel in c.shown else None,
                               "top": [it.label for it in c.shown[:6]]} if c.menu else {"open": False})
        elif op == "close":
            self.close()
            self.answer(conn, {"ok": True})
        elif op == "open":
            self.open(str(msg.get("what", "")))
            self.answer(conn, {"ok": True})
        elif op == "show":
            name = str(msg.get("name", ""))
            if name and name == self.name and self.win.win.get_visible():
                self.close()                              # the same key again closes it
                self.answer(conn, {"pick": None})
                return
            self.show(menu_from(msg, name), conn=conn)
        else:
            self.answer(conn, {"error": f"unknown op {op!r}"})

    def answer(self, conn, reply: dict) -> None:
        try:
            conn.sendall(json.dumps(reply).encode() + b"\n")
        except OSError:
            pass
        self.drop(conn)

    def drop(self, conn) -> None:
        tag = self.bufs.pop(conn, (None, 0))[1]
        if tag:
            GLib.source_remove(tag)
        try:
            conn.close()
        except OSError:
            pass

    def on_connect(self, _fd, _cond) -> bool:
        try:
            conn, _ = self.server.accept()
        except OSError:
            return True
        conn.setblocking(False)
        self.bufs[conn] = [b"", GLib.io_add_watch(conn.fileno(), GLib.IO_IN | GLib.IO_HUP, self.on_data, conn)]
        return True

    def on_data(self, _fd, _cond, conn) -> bool:
        buf = self.bufs.get(conn)
        if buf is None:
            return False
        # while we are in its own callback the watch is removed by returning False, not by drop()
        tag, buf[1] = buf[1], 0
        try:
            chunk = conn.recv(1 << 16)
        except BlockingIOError:
            buf[1] = tag
            return True
        except OSError:
            chunk = b""
        if not chunk:
            # the CLI went away (killed, or it gave up): its menu goes with it
            if conn is self.conn:
                self.conn = None
                self.close()
            self.drop(conn)
            return False
        buf[0] += chunk
        if b"\n" in buf[0]:
            line, buf[0] = buf[0].split(b"\n", 1)
            try:
                msg = json.loads(line)
                if not isinstance(msg, dict):
                    raise ValueError("not an object")
                self.from_cli(conn, msg)
            except Exception as e:  # noqa: BLE001  a bad request must not take the menus down
                print("menu: request:", repr(e), file=sys.stderr, flush=True)
                self.answer(conn, {"error": repr(e)})
        if conn in self.bufs:
            buf[1] = tag
            return True
        return False

    def on_fifo(self, fd, _cond) -> bool:
        try:
            data = os.read(fd, 4096)
        except OSError:
            return True
        for word in data.decode(errors="replace").split():
            if card.TRACE:
                print(f"menu: fifo {word} at {time.time():.3f}", file=sys.stderr, flush=True)
            try:
                self.open(word)
            except Exception as e:  # noqa: BLE001
                print("menu:", word, repr(e), file=sys.stderr, flush=True)
        return True


def log_errors() -> None:
    """Started by the session there is nowhere for errors to be read: they go to RUN/menu.log."""
    try:
        if os.isatty(2):
            return
    except OSError:
        pass
    try:
        fd = os.open(RUN / "menu.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        os.dup2(fd, 2)
        os.close(fd)
    except OSError:
        pass


def open_fifo() -> int:
    """RUN/menu.fifo, made if it isn't there (a FIFO left by one that was killed is taken over:
    a key that wrote to it meanwhile is read now) and opened read-write, so it never reports
    end-of-file when a writer closes it."""
    try:
        if not stat.S_ISFIFO(FIFO.lstat().st_mode):
            FIFO.unlink()
    except FileNotFoundError:
        pass
    try:
        os.mkfifo(FIFO, 0o600)
    except FileExistsError:
        pass
    return os.open(FIFO, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)


def main() -> None:
    try:
        # two malloc arenas, not eight per core: each thread that allocates gets one of its own
        # otherwise, and a resident process's memory grows with every thread it has ever run
        ctypes.CDLL("libc.so.6").mallopt(-8, 2)          # M_ARENA_MAX
    except (OSError, AttributeError):
        pass
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chdir(Path.home())                # never hold the directory of the shell that started us
    args = sys.argv[1:]
    first = args[args.index("--open") + 1] if "--open" in args and args.index("--open") + 1 < len(args) else None
    lock = os.open(RUN / "menu.only", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if first:                        # one is running: it opens the menu
            try:
                fd = os.open(FIFO, os.O_WRONLY | os.O_NONBLOCK)   # no reader: nothing to wait for
                os.write(fd, (first + "\n").encode())
                os.close(fd)
            except OSError:
                pass
        return
    fifo = open_fifo()                   # before the pid and the name: menu.sh writes once they say so
    (RUN / "menu.pid").write_text(f"{os.getpid()}\n")
    log_errors()
    try:
        # the name `ps` and /proc/PID/comm show, which is how menu.sh knows the pid is still ours
        ctypes.CDLL(None).prctl(15, b"digitalis-menu", 0, 0, 0)
    except (OSError, AttributeError):
        pass
    try:
        app = App(first, "--window" in args)
        app.fifo = fifo
        app.run([])
    finally:
        for p in (RUN / "menu.pid", SOCK, FIFO):
            try:
                p.unlink()
            except OSError:
                pass
        os.close(lock)


import keys  # noqa: E402  (widgets/keys/keys.py: the cheat sheet's rows and what a pick does)

if __name__ == "__main__":
    main()
