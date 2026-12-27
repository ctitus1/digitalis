"""The launcher (widgets/menu/menu.py): what each kind of entry starts, and how a search ranks.

Entries and programs are the test's own. Nothing is started, and no Hyprland is asked.
"""
from __future__ import annotations

import contextlib
import io
import os
import socket
import subprocess
import sys
import threading
import types

import _rig
from _rig import check

tmp = _rig.sandbox()
apps_dir = tmp / "data" / "applications"
apps_dir.mkdir()
bin_dir = tmp / "bin"
bin_dir.mkdir()


def program(name):
    (bin_dir / name).write_text('#!/bin/sh\necho "$0"\n')
    (bin_dir / name).chmod(0o755)


def entry(name, **keys):
    (apps_dir / f"{name}.desktop").write_text(
        "[Desktop Entry]\nType=Application\n" + "".join(f"{k}={v}\n" for k, v in {"Name": name, **keys}.items()),
        encoding="utf-8")


os.environ.update(XDG_DATA_DIRS=str(tmp / "none"), PATH=f"{bin_dir}:/usr/bin:/bin", DIGITALIS_TERMINAL="testterm")
ODD = ("tool", "Report Viewer", "a;b", "[", "A=B", "if", "exit")
for n in ("testterm", *ODD):
    program(n)
entry("Monitor", Exec=f'{bin_dir}/tool --name=%c "two words" 100%% %U', Terminal="true", Path="/tmp/my dir")
entry("Übersicht – 日本語", Exec=f"{bin_dir}/tool")
entry("Gone", Exec="nothere", TryExec="nothere")
entry("Hidden", Exec=f"{bin_dir}/tool", NoDisplay="true")
entry("Text Editor", Exec=f"{bin_dir}/tool", Keywords="write;")
entry("Editor Text", Exec=f"{bin_dir}/tool", Keywords="tv;")
entry("Old Theme Selector", Exec=f"{bin_dir}/tool")
entry("Settings", Exec=f"{bin_dir}/tool", Keywords="wifi;")            # both as install/desktop.sh makes them
entry("Screens", Exec=f"{bin_dir}/tool", Keywords="tv;")
sys.path.insert(0, str(_rig.REPO / "widgets" / "menu"))
import card  # noqa: E402
from card import Item  # noqa: E402
import menu  # noqa: E402
from common import find  # noqa: E402

started: list[str] = []
real_execute, menu.execute = menu.execute, started.append


def ran():
    out = started[:]
    started.clear()
    return out


# ── the entries ──
apps = menu.Apps(menu.load_state())
by_name = {it.label: it for it in apps.load()}
check("an entry whose TryExec is missing, or that says NoDisplay, isn't listed",
      set(by_name) == {"Monitor", "Übersicht – 日本語", "Text Editor", "Editor Text", "Settings", "Screens", "Old Theme Selector"})
apps.launch(by_name["Monitor"])
check("a terminal program opens in the terminal, in its folder, its field codes expanded",
      ran() == [f"cd '/tmp/my dir' && exec testterm -e {bin_dir}/tool --name=Monitor 'two words' 100%"])
apps.launch(by_name["Übersicht – 日本語"])
check("a graphical one goes through gio, its path one word", ran() == [f"gio launch '{apps_dir}/Übersicht – 日本語.desktop'"])
apps.items = None                                    # a snap was refreshed while the launcher was open
apps.launch(by_name["Text Editor"])
check("one picked from a list gone stale starts", ran() == [f"gio launch '{apps_dir}/Text Editor.desktop'"])


# ── the ranking ──
def search(text):
    words = find.words(text)
    got = [(s, it.label) for it in apps.load() if (s := apps.rank(it, words)) is not None]
    return [name for _s, name in sorted(got, key=lambda t: -t[0])]


apps.state["apps"] = {}
check("a name that starts with the word comes first", search("ed")[0] == "Editor Text")
apps.state["apps"] = {"Text Editor.desktop": [50, menu.time.time()]}
check("however often the other is opened", search("ed")[0] == "Editor Text")
check("a name in another alphabet is found", search("übers") == search("ubersicht") == search("uebersicht") == search("日本") == ["Übersicht – 日本語"])
check("a slip is forgiven", search("edtior")[:1] == ["Text Editor"] or search("edtior")[:1] == ["Editor Text"])
apps.count(by_name["Text Editor"], "ed")
check("what was picked for a search comes first the next time", search("ed")[0] == "Text Editor" and search("edi")[0] == "Editor Text")
apps.state["typed"].clear()
apps.state["apps"] = {"Text Editor.desktop": [3, menu.time.time() - 60 * 86400], "Editor Text.desktop": [2, menu.time.time()]}
apps.sort()
check("used lately comes before used more, long ago", [it.label for it in apps.items][:2] == ["Editor Text", "Text Editor"])
low = by_name["Text Editor"]
for words in (["w"], ["w", "x"], ["w", "x", "y"]):
    apps.state["apps"], score = {}, find.score
    find.score = lambda w, *_a: 50
    base = apps.rank(low, words)
    apps.state["apps"] = {"Text Editor.desktop": [50, menu.time.time()]}
    check(f"use never outweighs a better fit ({len(words)} words)", 0 < apps.rank(low, words) - base < 1 / len(words))
    find.score = score
# ── an app that is open on another workspace ──
class Told:
    """Hyprland's events: another app's window asks for attention, then the one that was picked."""
    def lines(self, _left): return [b"urgent>>a", b"urgent>>b"]
    def close(self): went.append("closed")


went, real = [], (menu.hypr.Events, menu.hypr.get, menu.hypr.request)
apps.load()
apps.by_class |= {"org.text": ("Text Editor", None), "org.other": ("Other", None)}
menu.hypr.Events, menu.hypr.get, menu.hypr.request = Told, lambda _w: [{"address": "0xa", "class": "org.other"}, {"address": "0xb", "class": "org.text"}], went.append
apps.follow(by_name["Text Editor"])
[t.join(5) for t in threading.enumerate() if t.name == "follow"]
check(f"its window is shown, and no other ({went})", went == ["dispatch focuswindow address:0xb", "closed"])
menu.hypr.Events, menu.hypr.get, menu.hypr.request = real
# ── what else the launcher finds ──
every = menu.Everything(apps)
bind = {"description": "x", "dispatcher": "exec", "arg": "x"}
spec = {"rows": [{"label": "Lock", "under": "Power", "caps": ["Super", "L"], "text": "lock", "do": [["digitalis", "lock"]]},
                 {"label": "Screens", "under": "Settings", "text": "screens mirror dim", "do": [["digitalis", "display", "open"]]}, {"label": "Monitor", "under": "Settings"},
                 {"label": "Network", "under": "Settings", "text": "network wifi", "do": [["digitalis", "quick", "network"]]},
                 {"label": "Mode", "under": "Digitalis", "more": True, "text": "mode colour", "also": ["theme"], "about": "Also argon.", "do": [["menu", "menu-mode"]]},
                 {"label": "Argon", "under": "Mode", "text": "argon"}]}
every.take(spec, [Item(label="Lock it", caps=("Super", "L"), text="lock it away", data=bind), Item(label="Fullscreen", section="Windows", caps=("Super", "F"), text="fullscreen exit edtor", data=bind),
                 Item(label="Pick a colour", data=bind)])
check("an app or a chord that is there already isn't there twice", [it.label for it in every.actions] == ["Lock", "Network", "Mode", "Argon", "Fullscreen", "Pick a colour"])
check("the same rows again are no news", not every.take(spec, [Item(label="Fullscreen", section="Windows", caps=("Super", "F"), text="fullscreen exit edtor", data=bind), Item(label="Pick a colour", data=bind)]))


def launcher(text):
    m = every.menu()
    shown = card.Card.matches(types.SimpleNamespace(menu=m), text)[0] if text else [it for it in m.items if not it.under]
    return [it.label for it in m.extra(text, shown)]


check("nothing typed: only apps", launcher("") == [it.label for it in apps.items])
for text, first in (("mirror", "Screens"), ("how do i mirror the screens?", "Screens"), ("fulscreen", "Fullscreen"), ("lock", "Lock"), ("12*3", "= 36"), ("monitor", "Monitor"),
                    ("dim", "Screens"), ("away", "Lock"), ("wifi", "Network"), ("no wifi", "Network"), ("change colour", "Mode"), ("argon", "Argon"), ("theme", "Mode"), ("theme selector", "Old Theme Selector"), ("tv", "Screens"), ("edtor", "Fullscreen")):
    check(f"{text!r} finds {first} ({launcher(text)})", launcher(text)[:1] == [first])
# a near miss: never at once what changes the whole desktop
near = menu.Everything(apps)
CHROMA = {"label": "Chromatic", "under": "Effects", "text": "chromatic", "do": [["digitalis", "fx", "chromatic"]]}
near.take({"rows": [CHROMA, {"label": "ARGON", "under": "Mode", "text": "argon", "do": [["digitalis", "theme", "argon"]]},
                    {"label": "Shut down", "under": "Power", "more": True, "text": "shut down power off computer pc", "do": [["menu", "power-ask"]]},
                    {"label": "Text at 100%", "under": "Comfort", "current": True, "text": "text size", "do": [["digitalis", "text", "100"]]},
                    {"label": "Text at 110%", "under": "Comfort", "text": "text size bigger", "do": [["digitalis", "text", "110"]]}]},
          [Item(label="Files", section="Apps", caps=("Super", "E"), text="files my computer this pc", data=bind),
           Item(label="Web browser", section="Apps", caps=("Super", "B"), text="web browser chrome", data=bind)])


def lit(text):
    """Return the row that Enter picks, "" if none is lit, and the rows shown."""
    shown = card.Card.matches(types.SimpleNamespace(menu=near.menu()), text)[0]
    got = card.Card.best(types.SimpleNamespace(shown=shown, sections=False), text.split())
    return got.label if got else "", [it.label for it in shown]


for text, want in (("chrome", "Web browser"), ("my computer", "Files"), ("this pc", "Files"), ("chromatic", "Chromatic"), ("chromat", "Chromatic"), ("argon", "ARGON"),
                   ("shut down", "Shut down"), ("shut down computer", "Shut down"), ("text bigger", "Text at 110%"), ("text size", "Text at 110%")):
    check(f"{text!r}, Enter: {want} {lit(text)}", lit(text)[0] == want)
near.take({"rows": [CHROMA]}, [])
check(f"a near miss alone is shown, and not lit {lit('chrome')}", lit("chrome") == ("", ["Chromatic"]))
check("a menu says that the launcher may know more", len(menu.App.elsewhere("x", [Item(label="xy")])) == 1 and menu.App.elsewhere("x", [])[0].data == [["menu", "apps", "x"]])
check("also below rows that are only nearly it", [it.label for it in menu.App.elsewhere("printer", [Item(label="Pointer")])] == ["Pointer", "Look for “printer” in the launcher"])

# ── what a window is ──
entry("org.browser.Browser", Name="Browser", Exec=f"{bin_dir}/tool", Icon="browser")
entry("aaa-webapp", Name="A web app", Exec=f"{bin_dir}/tool --app=x", Icon="x")
apps.items = None
for cls, want in (("org.browser.Browser", "Browser"), ("org.example.TextTool", "TextTool"), ("org.example.app", "Example"), ("my-tool", "My tool")):
    check(f"a window of {cls} is {want}", apps.named(cls)[0] == want)
card.hypr.get = lambda _what: [{"class": "org.browser.Browser", "title": t, "workspace": {"name": "1"}, "address": "0x1"} for t in ("News", "Browser")]
m = menu.windows_menu(apps, "bro")
check("WINDOWS names the app, once", [(it.label, it.sub) for it in m.items] == [("News", "Browser"), ("Browser", "")])
check("is searched by the class too, and keeps what was typed", "org.browser" in m.items[0].text and m.query == "bro")
note = lambda title: menu.menu_from({"app": "org.browser.Browser", "note": title, "rows": []}, "win", apps).note
check("the window menu's foot: the app, then the title", (note("News"), note(""), note("Browser")) == ("Browser · News", "Browser", "Browser"))

# ── a menu written as data ──
got = menu.menu_from({"note": "n", "select": 1, "back": ["menu", "power", 2], "rows": [
    {"label": "Close", "about": "Ends it.", "caps": ["Super", "Q", card.OR, "Alt", "F4"]}, {"label": "Argon", "under": "Mode", "text": "argon"}, {"label": "Old"}]}, "win")
check("a row's line, its place and its caps come through", [(it.about, it.under, it.counted) for it in got.items] == [("Ends it.", "", True), ("", "Mode", False), ("", "", True)]
      and got.items[0].caps == ("Super", "Q", card.OR, "Alt", "F4") and got.items[1].text == "argon mode")
check("and the way back", got.back == ["menu", "power", 2])
for bad in ("menu", ["menu"], ["spawn", "x"], ["menu", 3], None):
    check(f"which is a menu's name or nothing ({bad})", menu.menu_from({"rows": [], "back": bad}, "x").back is None)

# ── the cheat sheet ──
keys = menu.keys
for key, mods, want in (("XF86PowerOff", 0, ["Power"]), ("XF86AudioRandomPlay", 0, ["Audio random play"]), ("mouse:275", 64, ["Super", "Button 4"]),
                        ("F12", 0, ["F12"]), ("KP_Add", 4, ["Ctrl", "KP add"]), ("g", 68, ["Super", "Ctrl", "G"])):
    check(f"{key} reads {want} ({keys.caps({'key': key, 'modmask': mods})})", keys.caps({"key": key, "modmask": mods}) == want)


def ours() -> list[dict]:
    """The binds of binds.conf that have a description, as Hyprland lists them (j/binds)."""
    out = []
    for ln in (_rig.REPO / "config/hypr/binds.conf").read_text().splitlines():
        how, eq, rest = ln.partition("=")
        if eq and how.strip() in ("bindd", "bindde", "bindmd", "binddu", "bindrdu", "binddup", "bindeldu", "bindldu"):
            mods, key, about, *do = (x.strip() for x in rest.split(",", 4))
            mask = sum(bit for word, bit in (("$mod", 64), ("CTRL", 4), ("ALT", 8), ("SHIFT", 1)) if word in mods)
            out.append({"has_description": True, "description": about, "key": key, "modmask": mask, "mouse": "m" in how[4:],
                        "dispatcher": do[0], "arg": do[1] if len(do) > 1 else ""})
    return out


binds = ours()
m = keys.menu(menu.json.dumps(binds), ("us", "", ""))
rows_, members = [it for it in m.items if not it.under], [it for it in m.items if it.under]
check(f"139 shortcuts are 80 rows ({len(binds)}, {len(rows_)}; after a change of binds.conf, put the new numbers here)", (len(binds), len(rows_)) == (139, 80))
check("a description is in one section, and every one is of binds.conf's", "more" not in {it.section for it in m.items})
check("no old words for a row that isn't there", not set(keys.OLD_WORDS) - {b["description"] for b in binds})
reached = {(b["dispatcher"], b["arg"]) for it in rows_ for b in ([x.data for x in it.data] if isinstance(it.data, list) else [it.data])}
check("every one of them can be run", reached == {(b["dispatcher"], b["arg"]) for b in binds})


def found(text: str) -> list[str]:
    """What the card shows for it (card.refilter)."""
    hits = [it for it in m.items if all(w in it.text for w in text.lower().split())]
    leads = {it.label for it in hits if not it.under}
    return [it.label for it in hits if it.under not in leads]


lost = [chord for b in binds if not found(chord := "+".join(keys.caps(b)))]
check(f"and is found by its chord {lost}", not lost)
at = {it.label: it for it in m.items}
for label, want in (("Launcher", "Super or Super Space"), ("Close the window and its tray icon", "Super Q or Alt F4"),
                    ("Resize a window", "Super Right drag or Super Shift Left drag"), ("Next workspace", "Super Wheel ↓ or ] or PgDn"),
                    ("Power menu", "Super Esc or Ctrl Alt Del or Power"), ("Go to a workspace", "Super 1 … 0"),
                    ("Go to the window that way", "Super ← → ↑ ↓"), ("Go to the window on the left", "Super ←"),
                    ("Volume", "Vol + Vol −"), ("Lock", "Super L or Super Shift L"), ("Play or pause", "Play or Pause")):
    check(f"{label}: {want} ({' '.join(at[label].caps)})", " ".join(at[label].caps) == want)
for text, want in (("super+7", ["Go to workspace 7"]), ("workspace 7", ["Go to workspace 7", "Take the window to workspace 7", "Send the window to workspace 7"]),
                   ("volume up", ["Volume · up"]), ("restart", ["Power menu"]), ("shut down", ["Power menu"]), ("help", ["This cheat sheet"]), ("turn volume", ["Volume"]), ("make narrower", ["Resize the window"]), ("left button", ["Move a window", "Resize a window"]),
                   ("super+shift+left", ["Snap to the left half", "Resize a window"])):
    check(f"{text!r} finds {want} ({found(text)})", found(text) == want)
sub = keys.family(at["Go to a workspace"])
check("one of a family doesn't repeat the family beside its own name", not any(it.beside for it in m.items if it.label.startswith(("Go to workspace", "Swap with", "Volume"))))
check("a family opens on its own, and goes back", [it.label for it in sub.items][6::3] == ["Go to workspace 7", "Go to workspace 10"]
      and sub.back == ["menu", "keys"] and not any(it.under for it in sub.items) and keys.family(at["Launcher"]) is None)
with contextlib.redirect_stderr(io.StringIO()):         # it reports that, and here it is no fault
    check("Hyprland not answering isn't a sheet without shortcuts", (keys.menu("", ("us", "", "")).empty[0], keys.menu("[]", ("us", "", "")).empty[0]) == ("The shortcuts couldn't be read", "No shortcuts here"))

# On a keyboard that can't type a key without Shift, the sheet has only the one that works there.
for names, want in {("de", "", ""): ("Super F1", "Super . or Super Shift E", "Super Ctrl E", "Super ^"), ("ch", "", ""): ("Super F1", "Super . or Super Shift E", "Super Ctrl E", "Super §"),
                    ("fr", "", ""): ("Super F1", "Super Shift E", "Super = or Super Ctrl E", "Super ²"), ("us", "", ""): ("Super / or Super F1", "Super . or Super Shift E", "Super = or Super Ctrl E", "Super `")}.items():
    real = [{**b, "key": "" if b["key"].startswith("code:") else b["key"], "keycode": int(b["key"][5:]) if b["key"].startswith("code:") else 0} for b in binds]
    has = {it.label: " ".join(it.caps) for it in keys.menu(menu.json.dumps(real), names).items}
    got = tuple(has[x] for x in ("This cheat sheet", "Emoji", "Even out the tiles", "Drop-down terminal"))
    check(f"{names[0]}: {got}", got == want and has["Go to a workspace"] == "Super 1 … 0")

# ── a command ──
rows = {it.label: it for it in menu.Commands().load()}
for name in ODD:
    menu.Commands.run(rows[name], name[:2], False)
    (line,) = ran()
    out = subprocess.run(["sh", "-c", line], capture_output=True, text=True).stdout
    check(f"the program {name!r} is run as that program ({line})", out == f"{bin_dir}/{name}\n")
check("a name typed whole is that row, not one more", menu.Commands.typed("tool", [rows["tool"]]) == [rows["tool"]])
typed = menu.Commands.typed("ls | wc -l", [])[0]
menu.Commands.run(typed, "ls | wc -l", False)
check("a line typed is the shell's", ran() == ["ls | wc -l"])
menu.Commands.run(typed, "ls | wc -l", True)
check("in a terminal too", ran() == ["testterm -e sh -c 'ls | wc -l; exec \"${SHELL:-sh}\"'"])

# ── Hyprland slow, or not there ──
inst = tmp / "run" / "hypr" / "test"
inst.mkdir(parents=True)
os.environ["HYPRLAND_INSTANCE_SIGNATURE"] = "test"
here: list = []
menu.subprocess = type("subprocess", (), {**vars(menu.subprocess), "Popen": lambda a, **_k: here.append(a[-1]) or (_ for _ in ()).throw(OSError())})
sys.stderr = open(os.devnull, "w")
real_execute("one")
check("without a Hyprland it is started from here", here == ["one"])
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(str(inst / ".socket.sock"))
srv.listen(4)
got, held = [], []

# RUN: a folder in PATH through a link and back up is where the link leads, not the folder beside it
(tmp / "far/sub").mkdir(parents=True)
(tmp / "far/tool2").write_text("#!/bin/sh\n")
(tmp / "far/tool2").chmod(0o755)
(tmp / "tool2").write_text("#!/bin/sh\n")
(tmp / "tool2").chmod(0o755)
(tmp / "link").symlink_to(tmp / "far/sub")
path, os.environ["PATH"] = os.environ["PATH"], f"{tmp}/link/.."
found = {it.label: it.data for it in menu.Commands().load()}
os.environ["PATH"] = path
check("a program is run from the folder it was found in", os.path.samefile(found["tool2"], tmp / "far/tool2"))


def serve():
    """Takes every request, reading to its end, and answers the way its last word says."""
    while True:
        c, _ = srv.accept()
        text = b""
        while more := c.recv(1023):
            text += more
        got.append(text.decode())
        how = got[-1].split()[-1]
        if how == "silent":
            held.append(c)                           # never answered
            continue
        c.sendall({"empty": b"", "refused": b"Invalid dispatcher", "address:gone": b"No such window found"}.get(how, b"ok"))
        c.close()


threading.Thread(target=serve, daemon=True).start()
ask = card.hypr.request
card.hypr.request = lambda command, timeout=1.0: ask(command, min(timeout, 0.3))
here.clear()
for how, local in (("ok", []), ("silent", []), ("empty", []), ("refused", ["run refused"])):
    real_execute(f"run {how}")
    check(f"asked once, and started from here only if Hyprland wouldn't ({how})", got == [f"dispatch exec run {how}"] and here == local)
    got.clear()
    here.clear()
long = "x" * (1023 - len("dispatch exec  ok")) + " ok"    # Hyprland waits for more after exactly 1023 bytes
real_execute(long)
check("a request says where it ends", got == [f"dispatch exec {long}"] and len(got[0]) == 1023 and here == [])



def _hangs(argv, timeout=None, **_k):
    raise menu.subprocess.TimeoutExpired(argv, timeout)


got.clear()
after = [["dispatch", "fullscreen", "0"], ["dispatch", "last"]]
menu.carry_out([["dispatch", "togglefloating", "address:gone"], ["dispatch", "focuswindow", "address:here"], *after,
                ["dispatch", "focuswindow", "address:gone"], *after])
_rig.spin(2, lambda: len(got) >= 5)
_rig.spin(0.1)
check(f"a row's steps end at a window that has gone: they were for that one {got}",
      got == ["dispatch togglefloating address:gone", "dispatch focuswindow address:here", "dispatch fullscreen 0", "dispatch last",
              "dispatch focuswindow address:gone"])

log, real = io.StringIO(), (sys.stderr, menu.subprocess.run, menu.notify)
sys.stderr, menu.subprocess.run, menu.notify = log, _hangs, lambda *_a: None
menu.carry_out([["copy", "my secret"], ["paste", "wl-copy", "my secret"], ["wait", "x"]])
_rig.spin(3, lambda: "ValueError" in log.getvalue())
sys.stderr, menu.subprocess.run, menu.notify = real
check(f"the log never has what was copied {log.getvalue()!r}", log.getvalue().count("TimeoutExpired") == 2 and "secret" not in log.getvalue())


# ── a paste goes to the window that the menu was opened over, however busy Hyprland is
def pasted(*looks, over="0xa", sends=("ok",)) -> tuple[list, list]:
    """Return what paste() sends to Hyprland and what its card says.

    Args:
        looks: What Hyprland says each time to who has the focus: an address, "" for none, "menu" while the
            menu is still up, None for no answer. The last one stays.
        sends: What it says to a shortcut. None for no answer.
    """
    said, cards, looks, sends, seen = [], [], list(looks), list(sends), []

    def answers(*_what, **_k):
        on = looks.pop(0) if len(looks) > 1 else looks[0]
        seen.append(on)
        if on is None:
            raise TimeoutError
        return [{"digitalis-menu": 1} if on == "menu" else {}, {"address": over if on == "menu" else on, "class": "kitty"} if on else {}]

    def request(command, *_a, **_k):
        said.append(command if seen[-1] == over else f"too early: {command}")
        if (got := sends.pop(0)) is None:
            raise TimeoutError
        return got

    was = menu.hypr, menu.notify, menu.subprocess.run
    menu.hypr = type("hypr", (), {"answers": staticmethod(answers), "request": staticmethod(request), "gone": staticmethod(lambda: False),
                                  "get": staticmethod(lambda what, *_a: (lambda got: got and got[what == "activewindow"])(_quiet(answers)))})
    menu.notify = lambda *a: cards.append(a[-1])
    menu.subprocess.run = lambda *_a, **_k: type("Done", (), {"returncode": 0})
    gone = menu.threading.Event()
    gone.set()
    try:
        menu.paste(["true"], gone, over)
    finally:
        menu.hypr, menu.notify, menu.subprocess.run = was
    return said, cards


def _quiet(fn):
    try:
        return fn()
    except TimeoutError:
        return None


there = ["dispatch sendshortcut CTRL SHIFT, V, address:0xa"]
check("it waits for the menu to be gone", pasted("menu", "menu", "0xa") == (there, []))
check("also for one that takes long to fade", pasted(*["menu"] * 70, "0xa") == (there, []))
check("no answer isn't an answer: it asks again", pasted(None, "menu", None, "0xa") == (there, []))
check("nor is a window without the keyboard yet", pasted("", "0xa") == (there, []))
check("another window can have it first: it waits", pasted("menu", "0xb", "0xb", "0xa") == (there, []))
said, cards = pasted("menu", "0xb")
check(f"another window has the focus: no paste, and a card says so {said} {cards}", not said and cards == ["Another window has the focus now. Ctrl+V pastes it."])
said, cards = pasted("0xa", "0xb")
check(f"the focus goes on at once: a card, as the paste may be lost {said} {cards}", (said, cards) == (there, ["Another window has the focus now. Ctrl+V pastes it."]))
real, menu.hypr = menu.hypr, type("hypr", (), {"answers": staticmethod(lambda *_a, timeout=1.0: menu.time.sleep(min(timeout, 1.3)) or ([{"address": "0xa"}] if timeout > 1.3 else 1 / 0))})
check("which window that is, Hyprland may say late", menu.Behind().address() == "0xa")
menu.hypr = real
check("no window: the card says how", pasted("", over="") == ([], ["Ctrl+V pastes it."]))


def told(status, shift: bool) -> list:
    """Return the cards that come when an emoji is picked and wl-copy ends with this status, or None: it isn't there."""
    def run(argv, **_k):
        if status is None:
            raise FileNotFoundError(argv[0])
        return type("Done", (), {"returncode": status})

    cards, was = [], (menu.subprocess.run, menu.notify)
    menu.subprocess.run, menu.notify = run, lambda *a: cards.append(a[1])
    app = type("App", (), {"close": lambda _s: None, "over": None, "win": type("Win", (), {"hide": lambda _s, then=None: then and then()})()})()
    menu.App.step(app, menu.Emoji({"emoji": []}).pick(card.Item(label="rocket", data="R")), shift)
    menu._copying.join()
    menu.subprocess.run, menu.notify = was
    return cards


for shift in (False, True):
    for status in (1, None):
        cards = told(status, shift)
        check(f"a copy that fails is told, shift {shift}, status {status}: {cards}", cards == ["It wasn't copied"])
check("a command that has said why isn't told again", told(menu.TOLD, False) == [])


def test_two_in_a_row() -> None:
    """The first is still waiting for the menu, which is up again, as the second is picked. Each pastes its own text."""
    board, sent, looks = [""], [], ["menu"] * 5
    was = menu.hypr, menu.subprocess.run

    def run(argv, **_k):
        board[0] = argv[-1]
        return type("Done", (), {"returncode": 0})

    window = {"address": "0xa", "class": "kitty"}
    menu.hypr = type("hypr", (), {"answers": staticmethod(lambda *_a, **_k: [{"digitalis-menu": 1} if looks and looks.pop() else {}, window]),
                                  "request": staticmethod(lambda *_a, **_k: sent.append(board[0]) or "ok"),
                                  "gone": staticmethod(lambda: False), "get": staticmethod(lambda *_a: window)})
    menu.subprocess.run = run
    gone, over = menu.threading.Event(), type("Over", (), {"address": lambda _s: "0xa"})()
    try:
        for text in ("one", "two"):
            menu.carry_out([["paste", "wl-copy", "--", text]], gone, over)
        gone.set()
        _rig.spin(5, lambda: len(sent) == 2)
        menu._copying.join()
    finally:
        menu.hypr, menu.subprocess.run = was
    check(f"two picks in a row paste one after the other {sent}", sent == ["one", "two"])


test_two_in_a_row()
check("no answer to the paste itself: the card says how", pasted("0xa", sends=(None,)) == (there, ["Ctrl+V pastes it."]))


# ── the dimming waits for the next card's, without holding up this one's drawing
scrim, asked = card.Scrim.__new__(card.Scrim), []
over = sys.modules[card.Scrim.__module__]
scrim.timer, scrim.waits, scrim._fade = 0, None, lambda: asked.append("fades") and False
scrim.win = type("Win", (), {"add_css_class": lambda _s, _c: None})()
real = over.modal.handing_over, over.dimmed_by_another
over.modal.handing_over = lambda: True
over.dimmed_by_another = lambda: bool(asked.append(threading.current_thread() is threading.main_thread()) or len(asked) > 2)
scrim.hide()
_rig.spin(3, lambda: "fades" in asked)
over.modal.handing_over, over.dimmed_by_another = real
check(f"no question to Hyprland on the drawing thread {asked}", asked == [False, False, False, "fades"])


# ── closing: a frame without the card, then the keyboard, and no frame after
# At opacity 0 GTK sends none.
def closing(again=False):
    """Return what happens, in order, as a menu closes.

    With `again`, it is opened before that frame.
    """
    did, frames = [], []
    w = card.Window.__new__(card.Window)
    w.up, w.layer, w.warming, w.then = True, True, False, []
    w.win = type("Win", (), {"set_opacity": lambda _s, o: did.append(o), "remove_css_class": lambda _s, _c: None, "get_visible": lambda _s: True})()
    w.scrim = type("Scrim", (), {"hide": lambda _s: None})()
    real = card.modal
    card.modal = type("modal", (), {"after_frame": staticmethod(lambda _w, fn: frames.append(fn)),
                                    "inert": staticmethod(lambda _w: did.append("no clicks")),
                                    "let_go": staticmethod(lambda _w, _done: did.append("the keyboard"))})
    try:
        w.hide()
        did.append("a frame")
        w.up = again
        frames[0]()
    finally:
        card.modal = real
    return did


check("a closed menu's card goes in the next frame, and the keyboard after it", closing() == [1 / 255, "no clicks", "a frame", 0.0, "the keyboard"])
check("one opened again before that keeps it", closing(again=True) == [1 / 255, "no clicks", "a frame"])
sys.exit(_rig.done())
