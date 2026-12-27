#!/usr/bin/python3
"""digitalis-menu: the launcher, every menu, the emoji picker and the cheat sheet, on one card.

One resident process, so that a menu opens within a frame. When idle it has no timer and no polling.
The card is widgets/menu/card.py. The rows of the window, Digitalis, power and clipboard menus, and
what they do, come from MENUS in lib/digitalis/menus.py, which this process loads. Others, such as
the list of Ollama's models, `digitalis` sends as rows and waits for the pick.

What it takes on RUN/menu.fifo and RUN/menu.sock is in widgets/common/protocol.py. SIGUSR2 reads the
colours again, SIGTERM ends it. Files: menu.only (lock), menu.pid, menu.log.

Contracts:
- The FIFO is open before the PID file and the process name exist: config/hypr/scripts/menu.sh
  writes only once it finds both.
- Hyprland starts what a row starts (execute), so an app gets the session's environment and not
  that of the shell the menu was restarted from.
- No menu opens over the password prompt. See widgets/common/modal.py.
"""
from __future__ import annotations

import ctypes
import dataclasses
import fcntl
import importlib.machinery
import importlib.util
import json
import os
import shlex
import shutil
import signal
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
from card import Gio, GLib, Gtk, Item, Menu  # noqa: E402
from common.apps import desktop_file  # noqa: E402
from common import find, hypr, layout, modal, resident, xpopup  # card.py has put widgets/ on the path
import files
from sums import answer, grouped

# What starts from here must not inherit the driver settings that this widget draws with
# (widget_env in lib/digitalis/gpu.py). Use CLEAN_ENV.
from common import env as _env  # noqa: E402

RUN = _env.runtime_dir()
SOCK, FIFO = RUN / "menu.sock", RUN / "menu.fifo"
STATE = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "digitalis" / "menu.json"
TERMINAL = os.environ.get("DIGITALIS_TERMINAL", "ghostty")     # as in lib/digitalis/proc.py
CLI = HERE.parents[1] / "bin" / "digitalis"
MODES = ("APPS", "RUN", "WINDOWS")
OPEN = {"launcher": 0, "apps": 0, "run": 1, "windows": 2}
# The class of the window that widgets/thaw opens for 10 ms. Leave it out of the list.
THAW_CLASS = "digitalis-thaw"

CLEAN_ENV = _env.child_env()
LAUNCH_HINTS = (("ENTER", "OPEN"), ("CTRL+TAB", "NEXT TAB"), ("ESC", "CLOSE"))
# Left of a row in the launcher that is no app: a sum, something the desktop does, a shortcut.
SUM_GLYPH, ACTION_GLYPH, KEYS_GLYPH = "\U000f00ec", "\U000f0493", "\U000f030c"
EMOJI_GROUPS = ("Smileys", "People", "Components", "Animals and nature", "Food and drink", "Travel and places",
                "Activities", "Objects", "Symbols", "Flags")


# The commands of `digitalis` that change the whole desktop at once, or close what is in front.
WHOLE = frozenset("theme wall fx gaps zones perf night text pointer motion kbd dnd notifications lock sleep close".split())
MACHINE = frozenset(("computer", "pc"))      # what to shut down, and what Windows calls its files


HALF_LIFE = 14 * 86400.0     # s until an app that was opened counts half as much
FOLLOW = 5.0                 # s after a start in which the app may ask for attention
TYPED_MOST = 200             # searches whose pick is remembered


def load_state() -> dict:
    """Return how much each app is used, what was picked for a search, and the emoji used last.

    apps: {ID: [weight, time]}. An opening adds 1 to the weight, which halves every two weeks. Older
    files have the number of openings instead. Without a usable file, the numbers come from rofi's
    history, which keeps the order.
    """
    st = {"apps": {}, "typed": {}, "emoji": []}
    now = time.time()
    try:
        got = json.loads(STATE.read_text())
        if isinstance(got.get("apps"), dict):
            for k, v in got["apps"].items():
                weight, at = v if isinstance(v, list) and len(v) == 2 else (v, now)
                if isinstance(weight, (int, float)) and isinstance(at, (int, float)):
                    st["apps"][k] = [weight, min(at, now)]
        if isinstance(got.get("typed"), dict):
            st["typed"] = {k: v for k, v in got["typed"].items() if isinstance(v, str)}
        if isinstance(got.get("emoji"), list):
            st["emoji"] = [str(e) for e in got["emoji"]][:24]
        return st
    except (OSError, ValueError, AttributeError):
        pass
    try:
        for line in (Path.home() / ".cache" / "rofi3.druncache").read_text().splitlines():
            n, _, app = line.partition(" ")
            if n.isdigit() and int(n) > 0 and app:
                st["apps"][app] = [int(n), now]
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


def open_file(path: str) -> None:
    """Open a file or folder with its app, or say that there is none."""
    try:
        kind = Gio.File.new_for_path(path).query_info("standard::content-type", Gio.FileQueryInfoFlags.NONE, None).get_content_type()
        app = Gio.AppInfo.get_default_for_type(kind, False)
    except GLib.Error as e:
        notify("Files", f"{Path(path).name} can't be opened", e.message)
        return
    if app is None:
        notify("Files", f"No app opens {Path(path).name}", "Right-click it in Files to choose one.")
        return
    execute(shlex.join(["gio", "open", path]))


def execute(command: str) -> None:
    """Have Hyprland start a program, as a shortcut would. Blocks for up to 1 s.

    If Hyprland can't be reached, start it here, in the home directory with CLEAN_ENV. If it got the
    request but didn't answer, it runs that later: don't start the program a second time.
    """
    try:
        said = hypr.request(f"dispatch exec {command}").strip()
        if said in ("ok", ""):
            return
        print("menu: exec:", said[:200], file=sys.stderr, flush=True)
    except (TimeoutError, ConnectionResetError) as e:
        print("menu: exec:", repr(e), file=sys.stderr, flush=True)
        return
    except OSError as e:
        print("menu: exec:", repr(e), file=sys.stderr, flush=True)
    spawn(["sh", "-c", command])


def spawn(argv: list[str]) -> bool:
    """Start a program from here, without a word to Hyprland. Return whether it started."""
    try:
        p = subprocess.Popen(argv, env=CLEAN_ENV, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as e:
        print("menu: start:", repr(e), file=sys.stderr, flush=True)
        return False
    threading.Thread(target=p.wait, daemon=True).start()
    return True


def terminal() -> str | None:
    """Return the session's terminal as lib/digitalis/proc.py chooses it, or None."""
    for t in (TERMINAL, "kitty"):
        if shutil.which(t):
            return t
    print(f"menu: no terminal: neither {TERMINAL} nor kitty is installed", file=sys.stderr, flush=True)
    return None


def in_terminal(argv: list[str], cwd: str = "", stay: bool = False) -> str | None:
    """Return the shell command that runs argv in a terminal, or None without one.

    stay: Leave a shell open afterwards, so that the output can be read. Without it, the window
    closes with the program. Ghostty and kitty both take -e.
    """
    term = terminal()
    if term is None:
        return None
    if stay:
        script = shlex.join(argv) if len(argv) > 1 else argv[0]
        argv = ["sh", "-c", script + '; exec "${SHELL:-sh}"']
    cmd = f"{shlex.quote(term)} -e {shlex.join(argv)}"
    return f"cd {shlex.quote(cwd)} && exec {cmd}" if cwd else cmd


def dbus_activatable(app) -> bool:
    """Return whether an app is started over the session bus, as Files is."""
    try:
        return app.has_key("DBusActivatable") and app.get_boolean("DBusActivatable")
    except (AttributeError, TypeError, GLib.Error):
        return False


def expand_exec(cmdline: str, name: str = "", path: str = "") -> list[str]:
    """Return a desktop entry's Exec line as argv, with the field codes expanded for no files.

    By the Desktop Entry spec: %c is the app's name, %k the path of its entry, %% a percent sign.
    The other codes are dropped, also inside an argument (--file=%f).
    """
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


def notify(sender: str, title: str, body: str = "") -> None:
    spawn(["notify-send", "-a", sender, "-h", "string:desktop-entry:digitalis", "-h",
           "string:x-canonical-private-synchronous:digitalis-menu", "--", title, body])


def copy(text: str, sender: str, said: str) -> None:
    """Put a text on the clipboard, and show `said` once it is there. Blocks for up to 3 s."""
    # wl-copy leaves a copy of itself behind for the selection and exits at once. That one mustn't
    # keep a folder in use.
    try:
        ok = subprocess.run(["wl-copy", "--", text], timeout=3, env=CLEAN_ENV, cwd=Path.home(), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired) as e:
        print("menu: copy:", type(e).__name__, file=sys.stderr, flush=True)       # its text has what was copied
        ok = False
    if said or not ok:
        notify(sender, said if ok else f"{text} wasn't copied")


# ── launcher: apps ─────────────────────────────────────────────────────────────
class Apps:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.items: list | None = None
        self.by_class: dict = {}         # class of a window -> (name of the app, its icon)
        # After an app was installed or removed, read them again when the launcher opens.
        self.monitor = Gio.AppInfoMonitor.get()
        self.monitor.connect("changed", lambda *_: setattr(self, "items", None))

    def load(self) -> list:
        if self.items is not None:
            return self.items
        items, self.by_class, by_exe = [], {}, {}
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
            for key in (app_id.removesuffix(".desktop").lower(), wmclass.lower()):
                if key and name:
                    self.by_class.setdefault(key, (name, a.get_icon()))
            by_exe.setdefault(exe, (name, a.get_icon()))
            if not name or not a.should_show():
                continue
            # The row shows only icon and name. The description is there for the search.
            desc = a.get_description() or generic
            it = Item(label=name, icon=a.get_icon() or card.NO_ICON, data=a)
            low = find.fold(name)
            it.match = (low, low.replace("-", " ").split(), [find.fold(k) for k in keys] + find.words(generic), exe, find.fold(desc))
            it.app_id = app_id
            items.append(it)
        # The program comes last: a browser's web apps run it too, but aren't its windows.
        self.by_class = {**{k: v for k, v in by_exe.items() if k and v[0]}, **self.by_class}
        self.items = items
        self.sort()
        return items

    def named(self, cls: str) -> tuple:
        """Return (name, icon) of the app that a window of this class belongs to.

        Without an entry, the name comes from the class: org.example.TextTool is TextTool,
        org.example.app is Example, my-tool is My tool.
        """
        self.load()
        name, icon = self.by_class.get(cls.lower(), ("", None))
        if not name:
            parts = [p for p in cls.split(".") if p.lower() not in ("", "app", "desktop")] or [cls]
            name = parts[-1].replace("-", " ").replace("_", " ").strip()
            name = name[:1].upper() + name[1:]
        return name, icon

    def used(self, app_id: str) -> float:
        """Return how much an app is used: its openings, each worth half as much after two weeks."""
        weight, at = self.state["apps"].get(app_id, (0, 0))
        return weight * 0.5 ** ((time.time() - at) / HALF_LIFE)

    def sort(self) -> None:
        """Sort for an empty search: the apps used most, then the others by name in the language's order."""
        self.items.sort(key=lambda it: (-self.used(it.app_id), GLib.utf8_collate_key(it.label.casefold(), -1)))

    def rank(self, it: Item, words: list, lent: tuple | list = ()) -> float | None:
        """Return how well an app fits. lent: the words of the desktop's own row that it stands for.

        Such an app goes before one that has the same keyword: "tv" means the screens, then a player.
        """
        name, parts, keys, *rest = it.match
        total = 0.0
        for w in words:
            s = find.score(w, name, parts, [*keys, *lent], *rest)
            if s is None:
                return None
            total += s + 1 if lent and s <= 55 else s
        if self.state["typed"].get(" ".join(words)) == it.app_id:
            return 200                             # what this search was for the last time
        # Between equal fits, prefer the app used more. The scores are whole numbers, and the sums
        # for two words can differ by 1 (55 + 50, 52 + 52), so the bonus stays below 1.
        return (total + min(self.used(it.app_id), 20) * 0.045) / len(words)

    def count(self, it: Item, query: str) -> None:
        """Remember that an app was opened, and by which search if others came before it."""
        self.state["apps"][it.app_id] = [self.used(it.app_id) + 1, time.time()]
        if words := " ".join(find.words(query)):
            typed = self.state["typed"]
            typed.pop(words, None)                 # it goes to the end: the oldest leaves first
            typed[words] = it.app_id
            while len(typed) > TYPED_MOST:
                del typed[next(iter(typed))]
        save_state(self.state)
        # None: an app was installed or removed meanwhile, and the next opening reads them again.
        if self.items is not None:
            self.sort()

    def put_away(self, it: Item) -> str:
        """Return the address of the app's window that was used last, if all it has are on the scratchpad, or "".

        A terminal there is one job of many, so another one opens.
        """
        categories = it.data.get_categories() if hasattr(it.data, "get_categories") else ""
        if "TerminalEmulator" in (categories or "").split(";"):
            return ""
        its = [c for c in hypr.get("clients") or () if self.named(c.get("class") or "")[0] == it.label and not xpopup.is_popup(c)]
        if any(c["workspace"]["name"] != "special:scratch" for c in its):
            return ""
        return min(its, key=lambda c: c.get("focusHistoryID", 99), default={}).get("address", "")

    def follow(self, it: Item) -> None:
        """Go to the app's window if the app, started now, only calls for attention with one it has.

        An app of a single instance shows its window that way. It has no token from here, so Hyprland
        reports the window as urgent and leaves it on its workspace: Enter would seem to do nothing.
        """
        try:
            events = hypr.Events()
        except OSError:
            return

        def work() -> None:
            end = time.monotonic() + FOLLOW
            try:
                while (left := end - time.monotonic()) > 0:
                    for ln in events.lines(left):
                        name, _, address = ln.decode(errors="replace").partition(">>")
                        if name != "urgent":
                            continue
                        cls = next((c["class"] for c in hypr.get("clients") or () if c["address"] == f"0x{address}"), "")
                        if self.named(cls)[0] == it.label:
                            hypr.request(f"dispatch focuswindow address:0x{address}")
                            return
            except OSError as e:
                print("menu: follow:", repr(e), file=sys.stderr, flush=True)
            finally:
                events.close()
        threading.Thread(target=work, daemon=True, name="follow").start()

    def launch(self, it: Item) -> None:
        a = it.data
        path = a.get_filename() if hasattr(a, "get_filename") else None
        try:
            text_mode = bool(path) and a.get_boolean("Terminal")
        except (TypeError, GLib.Error):
            text_mode = False
        if text_mode:
            # GLib knows only a fixed list of terminals, without Ghostty. Run the entry's command in
            # the session's terminal, in the entry's Path=.
            try:
                argv = expand_exec(a.get_string("Exec") or a.get_commandline() or "", it.label, path)
                cwd = a.get_string("Path") or "" if a.has_key("Path") else ""
            except (TypeError, GLib.Error, ValueError) as e:
                print("menu: launch:", repr(e), file=sys.stderr, flush=True)
                return
            if argv and (cmd := in_terminal(argv, cwd)):
                execute(cmd)
        elif path and dbus_activatable(a):
            # The session bus starts this app, so ask it from here. `gio launch` exits at once, and
            # the bus drops a request whose sender is gone while the app starts: Files or Settings
            # would open only if already running. The app gets the session's environment.
            try:
                a.launch([], None)
            except GLib.Error as e:
                print("menu: launch:", repr(e), file=sys.stderr, flush=True)
                execute(f"gio launch {shlex.quote(path)}")
        elif path:
            execute(f"gio launch {shlex.quote(path)}")
        else:
            execute(a.get_commandline() or "")


def changes_all(it: Item) -> bool:
    """Return whether Enter on this row changes the whole desktop, by its steps or its shortcut."""
    if it.more:
        return False                         # another menu, or a question
    run = (it.data.get("arg") or "").split() if isinstance(it.data, dict) else [str(w) for w in (it.data or [[]])[0]]
    at = next((i for i, w in enumerate(run[:3]) if Path(w).name in ("digitalis", "dg.sh", "makoctl")), None)
    if at is None or "manage" in run:
        return False
    return Path(run[at]).name == "makoctl" or run[at + 1:at + 2] != [] and run[at + 1] in WHOLE


# ── launcher: everything else that a search finds ──────────────────────────────
class Everything:
    """The first tab: the apps and, once something is typed, also what the desktop itself can do, the
    files of the home and the answer to a sum. So one search field is enough to know.
    """

    def __init__(self, apps: Apps) -> None:
        self.apps, self.files = apps, files.Files()
        self.actions: list = []              # rows of the other menus and the shortcuts, see take()
        self.lent: dict[str, list] = {}      # {an app's name: the words of the rows it stands for}

    def take(self, spec: dict | None, shortcuts: list) -> bool:
        """Make the rows for what the desktop can do, and return whether they changed.

        spec: the rows of MENUS["find-rows"]. shortcuts: those of the cheat sheet. What is an app
        already, or does the same as a row before it, is left out. Its words find the one that stays.
        """
        self.lent = {find.fold(it.label).rstrip("."): [] for it in self.apps.load()}
        names, caps, got = dict(self.lent), {}, []          # each with the words of its row
        mine = menu_from(spec or {}, "").items
        for it in mine + [dataclasses.replace(it, section="", under=it.under or "Shortcut", row=None) for it in shortcuts]:
            low = find.fold(it.label).rstrip(".")          # an ellipsis is three of them now
            chord = it.caps[:it.caps.index(card.OR)] if card.OR in it.caps else it.caps
            stays = names[low] if low in names else caps.get(chord) if chord else None
            if stays is not None:
                stays += it.text.split()
                continue
            it.shortcut = it not in mine
            it.whole = changes_all(it)
            it.glyph = it.glyph or (KEYS_GLYPH if it.shortcut else ACTION_GLYPH)
            parts = low.replace("-", " ").split()
            names[low] = caps[chord] = keys = [w for w in it.text.split() if w not in parts]
            it.match = (low, parts, keys, "", find.fold(it.about))
            got.append(it)
        shows = lambda its: [(it.label, it.hint, it.current, it.caps) for it in its]
        if shows(got) == shows(self.actions):
            return False
        self.actions = got
        return True

    def rank(self, it: Item, words: list) -> float | None:
        if hasattr(it, "app_id"):
            return self.apps.rank(it, words, self.lent.get(find.fold(it.label).rstrip("."), ()))
        # Its whole name comes first. Otherwise an app that fits as well goes before it. But a panel
        # goes before GNOME's Settings, Restart before the app Power menu, a menu before a shortcut
        # (colour: Mode, then Pick a colour), and the guides come last.
        ours = it.more and not it.shortcut or it.under in ("Settings", "Power")
        if it.under == "Power" and MACHINE.issuperset(words):
            return None
        less = 45 if it.under == "Guides" else 5 if ours else 25 if it.shortcut else 15
        total, it.guess = 0.0, False
        for w in words:
            s = 100 if w in it.also else find.score(w, *it.match)
            if s is None or s < 20:                # letters in order are for the names of apps
                return None
            # "chrome" is Chromatic with a slip in its beginning, but "argn" is all of ARGON.
            it.guess |= it.whole and (s < 50 or s == 52) and not any(abs(len(p) - len(w)) < 2 and find.far(w, p) == 1 for p in it.match[1])
            total += 99 if s == 100 else s + 1 if ours and s <= 55 else s - less
        # Of rows that fit as well, what is on already comes last: a search is for a change.
        return min(total / len(words), 5) if it.guess else total / len(words) - 0.5 * it.current

    def more(self, query: str, shown: list) -> list:
        """Put the answer to a sum before the rows found, and files after them."""
        if (value := answer(query)) is not None:
            shown = [Item(label=f"= {grouped(value)}", glyph=SUM_GLYPH, hint="Enter copies it", data=[["copy", value]], counted=False), *shown]
        for path, folder in self.files.search(find.words(query)):
            where, _, name = path.rpartition("/")
            if folder and any(hasattr(it, "app_id") and it.match[4] == find.fold(f"~/{path} in Files") for it in shown):
                continue                           # install/desktop.sh made an entry for it
            icon = Gio.ThemedIcon.new("folder") if folder else Gio.content_type_get_icon(Gio.content_type_guess(name, None)[0])
            shown = [*shown, Item(label=name, sub=f"~/{where}", icon=icon, counted=False, data=[["open", str(Path.home() / path)]])]
        return shown

    def menu(self, query: str = "") -> Menu:
        return Menu(tag="APPS", query=query, items=self.apps.load() + self.actions, name="launcher", noun=("app", "apps"),
                    hits=("result", "results"), rank=self.rank, extra=self.more, hints=LAUNCH_HINTS, modes=MODES, mode=0, rows=10.5,
                    placeholder="Apps, files, settings, sums", empty=("No apps found", "Ctrl+Tab goes to commands."),
                    nomatch=("Nothing found", "Ctrl+Tab looks for a command instead."))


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
        names: dict[str, str] = {}
        for d, _ in stamp:
            try:
                with os.scandir(d) as scan:
                    for e in scan:
                        if not e.name.startswith(".") and e.name not in names and e.is_file() and os.access(e.path, os.X_OK):
                            # The first in PATH, as in a shell. Not abspath(): it shortens
                            # "link/..", which can be another folder.
                            names[e.name] = os.path.join(os.getcwd(), e.path)
            except OSError:
                pass
        # Letters first and case ignored. Otherwise the list starts with "3cpio", "GET" and "[".
        self.stamp = stamp
        self.items = [Item(label=n, data=names[n]) for n in sorted(names, key=lambda n: (not n[:1].isalpha(), n.lower(), n))]
        return self.items

    @staticmethod
    def rank(it: Item, words: list) -> float | None:
        w = words[0]                         # the program; its arguments follow
        return 100 if it.text == w else 90 - len(it.text) * 0.01 if it.text.startswith(w) else 50 if w in it.text else None

    @staticmethod
    def typed(query: str, shown: list) -> list:
        """Add a row that runs the line as typed.

        With arguments it is the only row, because no program has such a name. Otherwise it comes
        last, unless a program has exactly this name.
        """
        row = Item(label=query, hint="Run as typed", data=query, counted=False)
        row.typed = True
        if " " in query:
            return [row]
        return shown if any(it.label == query for it in shown) else shown + [row]

    def menu(self, query: str = "") -> Menu:
        return Menu(tag="RUN", query=query, items=self.load(), name="launcher", noun=("command", "commands"), rank=self.rank,
                    extra=self.typed, modes=MODES, mode=1, rows=10.5,
                    placeholder="Any command. Shift+Enter runs it in a terminal",
                    hints=(("ENTER", "RUN"), ("CTRL+TAB", "NEXT TAB"), ("ESC", "CLOSE")),
                    empty=("No command found", "Type the full path to a program."))

    @staticmethod
    def run(it: Item, query: str, shift: bool) -> None:
        # A line as typed goes to the shell. For a program's row, quote its path: the name can have
        # a space ("Report Viewer") or mean something to the shell ("if", "A=B").
        command = it.data if getattr(it, "typed", False) else shlex.quote(it.data)
        if not shift:
            execute(command)
        # In a terminal, pass the line as one argument to a shell, with its pipes, and stay open:
        # otherwise the output of `df -h` is gone before anyone reads it.
        elif cmd := in_terminal([command], stay=True):
            execute(cmd)


# ── launcher: windows ──────────────────────────────────────────────────────────
def windows_menu(apps: Apps, query: str = "") -> Menu:
    got = hypr.get("clients")
    try:
        clients = [c for c in got or () if c.get("mapped", True) and not c.get("hidden")
                   and c.get("class") != THAW_CLASS and not xpopup.is_popup(c)]
    except (AttributeError, TypeError):
        clients = []
    clients.sort(key=lambda c: c.get("focusHistoryID", 99))          # last used first
    items = []
    for c in clients:
        cls = c.get("class") or c.get("initialClass") or ""
        ws = (c.get("workspace") or {}).get("name", "")
        ws = {"scratch": "Scratchpad", "dropdown": "Drop-down"}.get(ws[8:], ws[8:]) if ws.startswith("special:") else f"Workspace {ws}"
        app, icon = apps.named(cls)
        title = c.get("title") or app or "Untitled"
        items.append(Item(label=title, sub=app if app.lower() != title.lower() else "", hint=ws, icon=icon or card.NO_ICON,
                          text=f"{title} {app} {cls} {ws}".lower(), data=c.get("address")))
    # The first row is the window in front. Select the one used before it, as Alt+Tab does.
    return Menu(tag="WINDOWS", query=query, items=items, name="launcher", noun=("window", "windows"), modes=MODES, mode=2,
                rows=10.5, select=1 if len(items) > 1 else 0,
                hints=(("ENTER", "GO TO"), ("CTRL+TAB", "NEXT TAB"), ("ESC", "CLOSE")),
                empty=("No windows open anywhere", "") if isinstance(got, list) else ("The windows couldn't be listed", "Close this, then press the key again."),
                nomatch=("No window matches", ""))


# ── emoji ──────────────────────────────────────────────────────────────────────
class Emoji:
    def __init__(self, state: dict) -> None:
        self.state = state
        self.items: list | None = None

    def load(self) -> list:
        """Return the emoji of GTK's own chooser, so that nothing has to be installed."""
        if self.items is None:
            self.items = []
            try:
                data = Gio.resources_lookup_data("/org/gtk/libgtk/emoji/en.data", Gio.ResourceLookupFlags.NONE)
                table = GLib.Variant.new_from_bytes(GLib.VariantType.new("a(aussasasu)"), data, True).unpack()
            except (GLib.Error, TypeError, ValueError) as e:
                print("menu: GTK's emoji table:", repr(e), file=sys.stderr, flush=True)
                table = []
            for codes, name, _short, words, _more, group in table:
                # 0 and U+1F3FB mark the place of a skin tone. Without them it is the plain emoji.
                ch = "".join(chr(c) for c in codes if c not in (0, 0x1F3FB))
                it = Item(label=name[:1].upper() + name[1:], emoji=ch, data=ch,
                          section=EMOJI_GROUPS[group] if group < len(EMOJI_GROUPS) else "More",
                          text=" ".join([name, *words]))
                it.match = (find.fold(name), find.words(name), [find.fold(w) for w in words], "", "")
                self.items.append(it)
        return self.items

    def rank(self, it: Item, words: list) -> float | None:
        """Return how well an emoji fits, or None unless every word is in its name or keywords.

        No match by letters in order: with 1,900 rows it finds everything. The copies under Recent
        are left out, because their originals are found. An emoji used lately wins a tie, the last
        one first. That bonus stays below the 2 points between two kinds of fit.
        """
        if it.section == "Recent":
            return None
        total = 0.0
        for w in words:
            if w not in it.text:
                return None
            total += find.score(w, *it.match) or 20
        recent = self.state["emoji"]
        bonus = (1 - recent.index(it.data) / len(recent)) * 0.9 if it.data in recent else 0.0
        return total / len(words) + bonus

    def menu(self) -> Menu:
        every = self.load()
        by_char = {it.data: it for it in every}
        recent = []
        for ch in self.state["emoji"]:
            if ch in by_char:
                it = Item(label=by_char[ch].label, emoji=ch, data=ch, section="Recent", text=by_char[ch].text, counted=False)
                it.match = by_char[ch].match
                recent.append(it)
        return Menu(tag="EMOJI", items=recent + every, name="emoji", noun=("emoji", "emoji"), rank=self.rank,
                    hints=(("ENTER", "COPY AND PASTE"), ("SHIFT+ENTER", "COPY"), *card.HINTS[1:]),
                    empty=("The emoji couldn't be loaded", "menu.log has the details."),
                    nomatch=("No emoji for that", ""))

    def pick(self, it: Item) -> list:
        """Note an emoji as used, and return the step that pastes it."""
        self.state["emoji"] = [it.data] + [e for e in self.state["emoji"] if e != it.data][:23]
        save_state(self.state)
        # Not typed with wtype: a Chromium program takes half of an emoji from a key.
        return [["paste", "wl-copy", "--", it.data]]


# ── menus written as data (the socket's, and bin/digitalis' MENUS) ─────────────
def menu_from(spec: dict, name: str, apps: Apps | None = None) -> Menu:
    rows = [r for r in spec.get("rows", []) if isinstance(r, dict)]
    items = [Item(label=str(r.get("label", "")), section=str(r.get("section", "")),
                  caps=tuple(str(c) for c in r.get("caps", ())), hint=str(r.get("hint", "")), hint_mode=r.get("hint_mode") is True,
                  sub=str(r.get("sub", "")), glyph=str(r.get("glyph", "")),
                  current=bool(r.get("current")), more=bool(r.get("more")), accent=str(r.get("accent", "")),
                  mode=r.get("mode") is True, counted=r.get("counted") is not False,
                  about=str(r.get("about", "")), under=str(r.get("under", "")),
                  text=str(r.get("text", "")), also=tuple(r.get("also", ())), forget=r.get("forget"), keep=r.get("keep"), kept=r.get("kept") is True, picture=tuple(r.get("picture", ())), size=tuple(r.get("size", (0, 0))), data=r.get("do")) for r in rows]
    opt = {k: spec[k] for k in ("status", "note", "lead", "placeholder") if isinstance(spec.get(k), str)}
    if apps is not None and isinstance(spec.get("app"), str) and spec["app"]:
        # The menu is about a window. MENUS gives its class; the apps' names are known only here.
        app = apps.named(spec["app"])[0]
        opt["note"] = " · ".join(dict.fromkeys(x for x in (app, opt.get("note")) if x))
    opt["status_mode"] = spec.get("status_mode") is True
    back = spec.get("back")                  # a step ["menu", NAME, ARG, ...]
    if isinstance(back, (list, tuple)) and len(back) > 1 and back[0] == "menu" and isinstance(back[1], str):
        opt["back"] = list(back)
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
    if isinstance(also := spec.get("also"), (list, tuple)) and len(also) == 2:
        first, *others = opt.get("hints", card.HINTS)
        opt["hints"] = (first, *others[:1], tuple(also), *others[1:])
    if any(it.forget for it in items):
        hints = opt.get("hints", card.HINTS)
        opt["hints"] = (hints[0], card.FORGET_HINT, *([card.KEEP_HINT] if any(it.keep for it in items) else []), *hints[2:])
    return Menu(tag=str(spec.get("tag", "MENU")), items=items, name=name, **opt)


def load_cli():
    """Load bin/digitalis as a module, for its MENUS. A key and the command then use the same code.

    Loaded here, it needs no new Python process for each menu.
    """
    loader = importlib.machinery.SourceFileLoader("digitalis_cli", str(CLI))
    spec = importlib.util.spec_from_loader("digitalis_cli", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


BUSY_S = 10.0                    # how long a paste waits at most for a Hyprland that is busy
NO_FOCUS, OTHER = "no window has the focus", "another window has the focus"
PICTURE, TOLD = 3, 4             # a command's status: CLIP_COPY in lib/digitalis/menus.py
# Programs where Ctrl+V does something else, and Ctrl+Shift+V as well.
NO_PASTE = frozenset("xterm uxterm urxvt rxvt st emacs gvim".split())
TERMINALS = frozenset("ghostty kitty alacritty foot wezterm-gui gnome-terminal- ptyxis kgx konsole xfce4-terminal tilix terminator".split())


def paste_keys(window: dict, text: bool) -> str | None:
    """Return the keys that paste into a window, as `sendshortcut` takes them, or None if none are known to."""
    cls = window.get("class") or ""
    try:
        program = Path(f"/proc/{window['pid']}/comm").read_text().strip()
    except (OSError, KeyError):
        program = ""
    if {program, cls.lower()} & NO_PASTE or not window.get("address"):
        return None
    info = desktop_file(cls)
    if {program, cls.lower()} & TERMINALS or info and "TerminalEmulator" in (info.get_categories() or "").split(";"):
        return "CTRL SHIFT, V" if text else None         # a terminal takes no picture
    return "CTRL, V"


class Behind(threading.Thread):
    """Which window has the focus as a menu opens, once Hyprland says so."""

    def __init__(self) -> None:
        super().__init__(daemon=True, name="behind")
        self.addr = ""
        self.start()

    def run(self) -> None:
        # One question and a long wait. Asked again, a window that opened over the menu could be the answer.
        try:
            self.addr = hypr.answers("activewindow", timeout=BUSY_S)[0].get("address", "")
        except (OSError, ValueError) as e:
            print("menu: the window behind:", repr(e), file=sys.stderr, flush=True)

    def address(self) -> str:
        """Return its address, or "" without one. Blocks."""
        self.join()
        return self.addr


def back_in(addr: str, seconds: float = 3.0) -> tuple[dict, str]:
    """Wait until the menu is off the screen and this window has the keyboard.

    Return the window and "", or {} and why it isn't there. The `seconds` begin once the menu is gone:
    on a slow computer its fade alone can take longer. Another window can have the focus first.
    """
    last = time.monotonic() + BUSY_S
    end, why = time.monotonic() + seconds, NO_FOCUS
    while addr and time.monotonic() < min(end, last):
        try:
            layers, window = hypr.answers("layers", "activewindow")
        except (OSError, ValueError):
            if hypr.gone():
                break
            layers, why = None, "no answer"
        if layers is None or "digitalis-menu" in json.dumps(layers):
            end, why = time.monotonic() + seconds, why if layers is None else "the menu is still up"
        elif (on := window.get("address")) == addr:
            return window, ""
        else:
            why = OTHER if on else NO_FOCUS
        time.sleep(0.02)
    return {}, why


def stays(addr: str, seconds: float = 0.3) -> bool:
    """Return whether a window keeps the focus for a moment.

    As the menu goes, Hyprland can give the focus back to its window and a few ms later to the one under the
    pointer. The first one then loses the clipboard's offer before it has read it.
    """
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if (hypr.get("activewindow") or {}).get("address", addr) != addr:
            return False
        time.sleep(0.02)
    return True


def put(argv: list) -> int | None:
    """Put something on the clipboard with this command, and say so if that fails. Blocks until it has ended.

    Return 0 for text, PICTURE for a picture, and None if it isn't there.
    """
    # wl-copy stays behind for the clipboard, so it must have no pipe from here.
    try:
        code = subprocess.run([str(a) for a in argv], timeout=10, env=CLEAN_ENV, cwd=Path.home(), stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        print("menu: put:", type(e).__name__, file=sys.stderr, flush=True)        # its text has what was copied
        code = 1
    if code in (0, PICTURE):
        return code
    if code != TOLD:
        notify("Clipboard", "It wasn't copied")
    return None


def paste(argv: list, gone: threading.Event, to: str) -> None:
    """Put something on the clipboard with this command, and paste it into the window with the address `to`.

    That is the one the menu was opened over. If another one has the focus by now, nothing is pasted:
    a password must not end up in a chat. Then a card says how to paste. Blocks until the command has ended,
    and until the menu's surface has `gone`.
    """
    if (code := put(argv)) is None:
        return
    # What is on the clipboard is offered to a window each time it gets the keyboard, and the offer before
    # is void. So a paste that began while the menu held the keyboard would come out empty.
    window, why = back_in(to) if gone.wait(BUSY_S) else ({}, "the menu keeps the keyboard")
    keys = paste_keys(window, code == 0)
    # Hyprland sends the keys to this window alone, and no shortcut of the desktop sees them. A layout without
    # a V, such as a Russian one, has it at the same place (code 55), where most programs look for it too, but no terminal.
    send = lambda keys: hypr.request(f"dispatch sendshortcut {keys}, address:{to}", BUSY_S).strip() == "ok"
    try:
        done = keys and (send(keys) or keys == "CTRL, V" and send("CTRL, code:55"))
    except OSError as e:
        done, why = False, repr(e)
    if done and not stays(to):
        done, why = False, OTHER
    if not done:
        print("menu: not pasted:", why or f"keys: {keys}", file=sys.stderr, flush=True)
        notify("Clipboard", "Copied", f"{'Another window has the focus now. ' if why == OTHER else ''}Ctrl+V pastes it.")


_copying: threading.Thread | None = None     # the last pick that changes the clipboard


def carry_out(steps: list, gone: threading.Event | None = None, over: Behind | None = None) -> None:
    """Run a picked row's steps on a thread of its own, once the card is gone.

    For a "paste" step, `gone` is set once its surface is off the screen too, and `over` is the window
    that the menu was opened over. A pick that changes the clipboard waits for the one before it, which
    would paste this one's text otherwise.

    If a focuswindow step fails, drop the steps after it: its window closed meanwhile, and they
    would act on another one.
    """
    def start(argv: list) -> None:
        execute(shlex.join(str(a) for a in argv))

    def work() -> None:
        time.sleep(0.1)                  # until the layer is gone and the window has the keyboard
        if before:
            before.join()
        for step in steps:
            aims = step[:2] == ["dispatch", "focuswindow"]
            try:
                kind, args = step[0], step[1:]
                if kind == "dispatch":
                    # A busy Hyprland does it later. The next step has to wait for that.
                    said = hypr.request(" ".join(["dispatch", *(str(a) for a in args)]), 10.0)
                    if aims and said.strip() != "ok":
                        raise ValueError(said)
                elif kind == "digitalis":
                    start([sys.executable, str(CLI.with_name("dg")), *args])     # bin/dg uses the bytecode cache
                elif kind == "spawn":
                    if not shutil.which(str(args[0]), path=CLEAN_ENV.get("PATH")):
                        notify("Menu", f"{args[0]} isn't installed", "The row you picked starts it.")
                        return
                    start(args)
                elif kind == "open":
                    open_file(*args)
                elif kind == "copy":
                    copy(args[0], "Clipboard", f"Copied {args[0]}")
                elif kind == "paste":
                    paste(args, gone or threading.Event(), over.address() if over else "")
                elif kind == "put":
                    put(args)
                elif kind == "wait":
                    time.sleep(float(args[0]))
            except (OSError, ValueError, IndexError, TypeError, subprocess.TimeoutExpired) as e:
                # Not the step itself, nor the command that hung: they have what was copied.
                print("menu: step", *step[:1], type(e).__name__ if isinstance(e, subprocess.TimeoutExpired) else repr(e), file=sys.stderr, flush=True)
                if aims:
                    return
    global _copying
    before, own = None, threading.Thread(target=work, daemon=True)
    if any(step[0] in ("copy", "paste", "put") for step in steps):
        before, _copying = _copying, own
    if steps:
        own.start()


# ── the resident app ───────────────────────────────────────────────────────────
class App(Gtk.Application):
    def __init__(self, first: str | None, plain: bool) -> None:
        super().__init__(application_id=None)
        self.first, self.plain = first, plain
        self.state = load_state()
        self.apps, self.commands, self.emoji = Apps(self.state), Commands(), Emoji(self.state)
        self.everything = Everything(self.apps)
        self.keys_cache = None           # (Hyprland's answer, the menu made from it)
        self.cli = None                  # bin/digitalis as a module, for its MENUS
        self.cli_stamp = None            # st_mtime_ns of that file when it was loaded
        self.name = None                 # name of the open menu
        self.conn = None                 # connection of the CLI that waits for a pick
        self.handler = None              # or a function that takes the pick
        self.keep = False                # the handler closes the card itself
        self.over: Behind | None = None  # the window with the focus when the card opened
        self.linger = 0                  # timer: the card stays up for a submenu on its way
        self.bufs: dict = {}             # socket -> [bytes read so far, its watch]
        self.building: str | None = None     # name of the menu the builder thread works on
        self.cli_lock = threading.Lock()
        self.jobs: list = []                 # for the builder thread, one at a time
        self.jobs_cv = threading.Condition()
        threading.Thread(target=self.builder, daemon=True, name="menus").start()
        self.connect("activate", self.build)

    def build(self, _app) -> None:
        self.hold()                      # resident: don't quit without a window
        _env.steady_icons()              # before the first row looks up an icon
        _env.panel_theme()               # the colours of menu.css
        self.win = card.Window(self, "digitalis-menu", self.picked, self.close, self.set_mode, plain=self.plain,
                               back=self.back, typed=self.typed, forget=lambda it: carry_out(it.forget), keep=self.keep_row)
        self.win.load_css()
        resident.on_signal(signal.SIGTERM, self.quit)
        resident.on_signal(signal.SIGUSR2, self.win.restyle, stay=True)      # a mode switch
        self.server = resident.listen(SOCK)
        self.server.setblocking(False)
        GLib.io_add_watch(self.server.fileno(), GLib.IO_IN, self.on_connect)
        # main() opened the FIFO before the PID file was written. What came meanwhile is in it.
        GLib.io_add_watch(self.fifo, GLib.IO_IN, self.on_fifo)
        # Make the launcher's rows now, so that the first opening has nothing to build. The builder
        # thread loads MENUS.
        GLib.idle_add(lambda: self.first is None and self.win.warm(self.everything.menu()) and False)
        self.job(self.builders)
        if self.first:
            self.open(self.first)

    # what is up -----------------------------------------------------------------
    def show(self, menu: Menu, conn=None, handler=None, keep: bool = False) -> None:
        self.building = None             # it would replace this one
        if self.linger:
            GLib.source_remove(self.linger)
            self.linger = 0
        if self.conn is not None and self.conn is not conn:
            # A new menu takes the card, so the waiting CLI's menu counts as closed.
            self.answer(self.conn, {"pick": None})
        self.name, self.conn, self.handler, self.keep = menu.name, conn, handler, keep
        if menu.name != "launcher":
            self.everything.files.forget()
        self.win.show(menu)

    def close(self) -> None:
        self.building = None
        if self.linger:
            GLib.source_remove(self.linger)
            self.linger = 0
        if self.conn is not None:
            self.answer(self.conn, {"pick": None})
        self.name = self.conn = self.handler = self.win.place = None
        self.everything.files.forget()
        self.win.hide()

    def picked(self, it: Item, query: str, shift: bool) -> None:
        if self.linger or self.building:
            # A second Enter: the menu that the first one asked for is on its way.
            return
        conn, handler = self.conn, self.handler
        if conn is not None:
            menu = self.win.card.menu
            self.conn = self.name = None
            if it.more:
                # The CLI sends the next menu in a moment. Keep the card up, without taking picks,
                # so that one menu changes into the other. Don't make it insensitive: GTK would
                # grey the text.
                self.linger = GLib.timeout_add(700, self.linger_over)
            else:
                self.win.hide()
            self.answer(conn, {"pick": menu.items.index(it)})
        elif handler is not None:
            if not self.keep:            # a handler that may open another menu closes it itself
                self.close()
            handler(it, query, shift)

    def back(self, step: list) -> None:
        """Return to the menu that led to this one. See Menu.back."""
        if not (self.linger or self.building):       # another menu is on its way
            self.lead(step)

    def lead(self, step: list) -> None:
        """Show the menu of a step ["menu", NAME, ARG, ...] on the card as it is."""
        if step[1] == "keys":
            self.show_keys()
        elif step[1] == "emoji":
            self.show_emoji()
        elif step[1] in OPEN:
            self.set_mode(OPEN[step[1]], *step[2:3])
        else:
            self.built(*step[1:])

    def linger_over(self) -> bool:
        self.linger = 0
        self.close()
        return False

    def open(self, what: str) -> None:
        """Open a menu by its name, or close it if it is the open one.

        Never over the password prompt: a password typed next would go into the menu.
        """
        self.win.place = None
        # Ask before the card is up: a new window can take the focus then.
        if not self.win.up:
            self.over = Behind()
        if what == "close":
            self.close()
        elif modal.refused():
            print(f"menu: {what}: not over the password prompt", file=sys.stderr, flush=True)
        elif what in OPEN:
            if self.name == "launcher" and self.win.up:
                self.close()
            else:
                self.set_mode(OPEN[what])
        elif what == "titlebar":
            self.open("win")
            self.win.place = hypr.get("cursorpos") if self.building == "win" else None
        elif what == "emoji":
            if self.name == "emoji":
                self.close()
            else:
                self.show_emoji()
        elif what == "keys":
            if self.name and self.name.split("-")[0] == "keys":
                self.close()
            else:
                self.show_keys()
        elif "-" not in what and (self.cli is None or what in self.cli.MENUS):
            if (self.name and self.name.split("-")[0] == what) or (self.building and self.building.split("-")[0] == what):
                self.close()                                       # also a menu that it led to
            else:
                self.built(what)
        else:
            print("menu: unknown menu:", what, file=sys.stderr, flush=True)

    def builders(self) -> dict:
        """Return MENUS of bin/digitalis. Any thread may call this.

        Loads the file again after a change, so that rows and actions aren't older than the CLI's.
        If it fails to load, the previous copy stays.
        """
        with self.cli_lock:
            try:
                stamp = CLI.stat().st_mtime_ns
            except OSError:
                stamp = self.cli_stamp
            if self.cli is None or stamp != self.cli_stamp:
                try:
                    self.cli, self.cli_stamp = load_cli(), stamp
                except Exception as e:  # noqa: BLE001  the launcher has to work whatever is wrong with that file
                    print(f"menu: loading {CLI}:", repr(e), file=sys.stderr, flush=True)
                    if self.cli is None:
                        return {}
            return self.cli.MENUS

    def built(self, name: str, *args) -> None:
        """Build a menu from MENUS on the builder thread, which can take a while, and show it.

        ready() drops it if the menu was closed or another one opened meanwhile.
        """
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

    def keep_row(self, it: Item) -> None:
        """Keep an entry, or let it go, and show the menu's rows as they are then."""
        name, menu = self.name, self.win.card.menu
        if self.building or self.linger:
            return

        def work() -> None:
            spec = self.builders()[it.keep[0]](*it.keep[1:])

            def take() -> bool:
                if spec and self.name == name and self.win.card.menu is menu:
                    self.win.card.renew(menu_from(spec, name).items, it)
                return False
            GLib.idle_add(take)
        self.job(work)

    def job(self, fn) -> None:
        with self.jobs_cv:
            self.jobs.append(fn)
            self.jobs_cv.notify()

    def builder(self) -> None:
        """Run the jobs one after another. The only thread for this, as long as the process runs.

        With a thread for each menu, malloc kept an arena for each and the memory grew.
        """
        while True:
            with self.jobs_cv:
                while not self.jobs:
                    self.jobs_cv.wait()
                fn = self.jobs.pop(0)
            try:
                fn()
            except Exception as e:  # noqa: BLE001  a job that fails must not end the thread
                print("menu: builder:", repr(e), file=sys.stderr, flush=True)

    @staticmethod
    def elsewhere(query: str, shown: list) -> list:
        """Offer the launcher for what the Digitalis menu or the cheat sheet doesn't have, or only nearly."""
        typed = find.words(query)
        if any(all(w in it.text for w in find.subject(typed) or typed) for it in shown):
            return shown
        return [*shown, Item(label=f"Look for “{query}” in the launcher", more=True, counted=False, data=[["menu", "apps", query]])]

    def ready(self, name: str, spec: dict | None) -> None:
        """Show a menu that was built, if it is still the one asked for."""
        if self.building != name:
            return
        self.building = None
        # None: the builder has logged why. The password prompt may have come up during the build.
        if spec is None or modal.refused():
            self.close()
            return

        menu = menu_from(spec, name, self.apps)
        if name == "menu":
            menu.extra = self.elsewhere
        self.show(menu, handler=lambda it, _q, shift: self.step(it.data or [], shift), keep=True)

    def show_emoji(self) -> None:
        self.show(self.emoji.menu(), handler=lambda it, _q, shift: self.step(self.emoji.pick(it), shift), keep=True)

    def set_mode(self, i: int, query: str = "") -> None:
        """Show a tab of the launcher, with what was typed in the one before."""
        if self.name == "launcher" and self.win.up:
            query = self.win.card.entry.get_text()
        if i == 0:
            self.show(self.everything.menu(query), handler=self.found, keep=True)
            self.job(self.gather)
            self.typed(query)
        elif i == 1:
            self.show(self.commands.menu(query), handler=self.commands.run)
        else:
            # Wait for the menu to release the keyboard: Hyprland would undo the focus.
            self.show(windows_menu(self.apps, query), handler=lambda it, _q, _s: GLib.timeout_add(
                60, lambda: bool(hypr.request(f"dispatch focuswindow address:{it.data}")) and False))

    def gather(self) -> None:
        """Bring the launcher what the desktop can do now. Runs on the builder thread."""
        fn = self.builders().get("find-rows")
        spec, shortcuts = fn() if fn else None, self.keys_menu().items

        def take() -> bool:
            if self.everything.take(spec, shortcuts):
                self.again(self.everything.menu().items)
            return False
        GLib.idle_add(take)

    def typed(self, query: str) -> None:
        """Read the names of the files once something is typed that could be one."""
        if self.name == "launcher" and self.win.card.menu.mode == 0 and len(query) >= files.FROM:
            self.everything.files.read(lambda: GLib.idle_add(self.again))

    def again(self, items: list | None = None) -> bool:
        """Search once more, because there is more to find, if the launcher's first tab is up."""
        if self.name == "launcher" and self.win.up and self.win.card.menu.mode == 0:
            self.win.card.again(items)
        return False

    def found(self, it: Item, query: str, shift: bool) -> None:
        """Do what a row of the launcher's first tab is for. With Shift, an app opens anew."""
        if hasattr(it, "app_id"):
            self.close()
            self.apps.count(it, query)

            def start() -> bool:
                self.apps.follow(it)
                self.apps.launch(it)
                return False

            def work() -> None:
                try:
                    if (away := self.apps.put_away(it)) and hypr.request(f"dispatch focuswindow address:{away}").strip() == "ok":
                        return
                except (OSError, ValueError, KeyError, TypeError) as e:
                    print("menu: put away:", repr(e), file=sys.stderr, flush=True)
                GLib.idle_add(start)
            if shift:
                start()
            else:
                threading.Thread(target=work, daemon=True).start()
        elif getattr(it, "shortcut", False):
            self.key_picked(it, query, False)
        else:
            self.step(it.data or [])

    def step(self, steps: list, shift: bool = False) -> None:
        """Do what a row of MENUS is for: show another menu, or close this one and carry it out.

        With Shift, what would be pasted is only copied.
        """
        if shift:
            steps = [["put", *st[1:]] if st[0] == "paste" else st for st in steps]
        if steps and steps[0][0] == "menu":
            self.lead(steps[0])
        else:
            for st in steps:
                modal.before_lock(" ".join(map(str, st)))
            self.close()
            gone = threading.Event()
            if any(st[0] == "paste" for st in steps):
                self.win.hide(gone.set)
            carry_out(steps, gone, self.over)

    def show_keys(self) -> None:
        self.show(self.keys_menu(), handler=self.key_picked, keep=True)

    def key_picked(self, it: Item, _query: str, _shift: bool) -> None:
        """Run a shortcut picked on the cheat sheet, or show the members of its family."""
        if family := keys.family(it):
            self.show(family, handler=self.key_picked, keep=True)
        elif isinstance(it.data, list):
            self.step(it.data)
        else:
            modal.before_lock(it.data.get("arg") or "")
            self.close()
            keys.run_bind(it.data)

    def keys_menu(self) -> Menu:
        """Return the cheat sheet, made anew only if the shortcuts or the keyboard's layout changed.

        While Hyprland is too busy to answer, it is the last one. The first one waits for the answer.
        """
        read = bool(self.keys_cache and self.keys_cache[0][0])
        try:
            raw = hypr.request("j/binds", 1.0 if read else 5.0)
        except OSError:
            if read:
                return self.keys_cache[1]
            raw = ""
        names = layout.now()
        if self.keys_cache is None or self.keys_cache[0] != (raw, names):
            self.keys_cache = ((raw, names), keys.menu(raw, names))
            self.keys_cache[1].extra = self.elsewhere
        return self.keys_cache[1]

    # the CLI's menus ------------------------------------------------------------
    def from_cli(self, conn, msg: dict) -> None:
        op = msg.get("op")
        if op == "ping":
            self.answer(conn, {"ok": True})
        elif op == "state":
            # for `digitalis menus state` and the tests
            c, up = self.win.card, self.win.up
            sel = c.selected()
            self.answer(conn, {"open": up, "name": self.name, "tag": c.menu.tag if c.menu else None, "lead": c.menu.lead if c.menu else "",
                               "foot": c.note.get_label(), "keyboard": self.win.win.is_active(), "query": c.entry.get_text(),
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
            if name and name == self.name and self.win.up:
                self.close()                              # asked for again: close it
                self.answer(conn, {"pick": None})
                return
            if modal.refused():
                self.answer(conn, {"pick": None})        # the password prompt is up, see open()
                return
            self.show(menu_from(msg, name, self.apps), conn=conn)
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
        # GLib removes this watch when the callback returns False, so drop() must not do it.
        tag, buf[1] = buf[1], 0
        try:
            chunk = conn.recv(1 << 16)
        except BlockingIOError:
            buf[1] = tag
            return True
        except OSError:
            chunk = b""
        if not chunk:
            # The CLI exited or gave up: close its menu.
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


def open_fifo() -> int:
    """Open RUN/menu.fifo and return its descriptor. Make it if it isn't there.

    A FIFO left by a killed process is used again, with the words that came meanwhile. Opened for
    reading and writing, it never reports an end when a writer closes it.
    """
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
        # Two malloc arenas instead of eight for each core. Otherwise every thread that allocates
        # gets its own, and a resident process grows with each thread it ever ran.
        ctypes.CDLL("libc.so.6").mallopt(-8, 2)          # M_ARENA_MAX
    except (OSError, AttributeError):
        pass
    RUN.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chdir(Path.home())                # don't keep the starting shell's folder in use
    args = sys.argv[1:]
    first = args[args.index("--open") + 1] if "--open" in args and args.index("--open") + 1 < len(args) else None
    lock = os.open(RUN / "menu.only", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o644)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        if first:                        # another one runs: have it open the menu
            try:
                fd = os.open(FIFO, os.O_WRONLY | os.O_NONBLOCK)   # fails without a reader
                os.write(fd, (first + "\n").encode())
                os.close(fd)
            except OSError:
                pass
        return
    fifo = open_fifo()                   # before the PID and the name, see the contracts above
    # A mode switch signals this process as soon as there is a PID file (switch.py). Without a
    # handler SIGUSR2 would end it, so ignore it until GTK has one.
    signal.signal(signal.SIGUSR2, signal.SIG_IGN)
    resident.write_pid("menu")
    try:
        # The name in /proc/PID/comm, by which menu.sh knows that the PID is still this process's.
        ctypes.CDLL(None).prctl(15, b"digitalis-menu", 0, 0, 0)
    except (OSError, AttributeError):
        pass
    try:
        app = App(first, "--window" in args)
        app.fifo = fifo
        app.run([])
    finally:
        resident.drop_pid("menu", SOCK, FIFO)
        os.close(lock)


import keys  # the cheat sheet

if __name__ == "__main__":
    main()
