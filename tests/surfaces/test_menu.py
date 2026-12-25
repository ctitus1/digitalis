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
entry("Editor Text", Exec=f"{bin_dir}/tool")
sys.path.insert(0, str(_rig.REPO / "widgets" / "menu"))
import card  # noqa: E402
import menu  # noqa: E402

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
      set(by_name) == {"Monitor", "Übersicht – 日本語", "Text Editor", "Editor Text"})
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
    words = text.lower().split()
    got = [(s, it.label) for it in apps.load() if (s := apps.rank(it, words)) is not None]
    return [name for _s, name in sorted(got, key=lambda t: -t[0])]


apps.state["apps"] = {}
check("a name that starts with the word comes first", search("ed")[0] == "Editor Text")
apps.state["apps"] = {"Text Editor.desktop": 50}
check("however often the other is opened", search("ed")[0] == "Editor Text")
check("a name in another alphabet is found", search("übers") == search("日本") == ["Übersicht – 日本語"])
low = by_name["Text Editor"]
for words in (["w"], ["w", "x"], ["w", "x", "y"]):
    apps.state["apps"], score = {}, menu.word_score
    menu.word_score = lambda w, *_a: 50
    base = apps.rank(low, words)
    apps.state["apps"] = {"Text Editor.desktop": 50}
    check(f"use never outweighs a better fit ({len(words)} words)", 0 < apps.rank(low, words) - base < 1 / len(words))
    menu.word_score = score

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
check(f"123 shortcuts are 72 rows ({len(binds)}, {len(rows_)}; after a change of binds.conf, put the new numbers here)", (len(binds), len(rows_)) == (123, 72))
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
                    ("Go to the window that way", "Super ← → ↑ ↓ or H K"), ("Go to the window on the left", "Super ← or Super H"),
                    ("Volume", "Vol + Vol −"), ("Lock", "Super L or Super Shift L"), ("Play or pause", "Play or Pause")):
    check(f"{label}: {want} ({' '.join(at[label].caps)})", " ".join(at[label].caps) == want)
for text, want in (("super+7", ["Go to workspace 7"]), ("workspace 7", ["Go to workspace 7", "Take the window to workspace 7"]),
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

got.clear()
after = [["dispatch", "fullscreen", "0"], ["dispatch", "last"]]
menu.carry_out([["dispatch", "togglefloating", "address:gone"], ["dispatch", "focuswindow", "address:here"], *after,
                ["dispatch", "focuswindow", "address:gone"], *after])
_rig.spin(2, lambda: len(got) >= 5)
_rig.spin(0.1)
check(f"a row's steps end at a window that has gone: they were for that one {got}",
      got == ["dispatch togglefloating address:gone", "dispatch focuswindow address:here", "dispatch fullscreen 0", "dispatch last",
              "dispatch focuswindow address:gone"])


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
    real = card.modal
    card.modal = type("modal", (), {"after_frame": staticmethod(lambda _w, fn: frames.append(fn)),
                                    "let_go": staticmethod(lambda _w, _done: did.append("the keyboard"))})
    try:
        w.hide()
        did.append("a frame")
        w.up = again
        frames[0]()
    finally:
        card.modal = real
    return did


check("a closed menu's card goes in the next frame, and the keyboard after it", closing() == [1 / 255, "a frame", 0.0, "the keyboard"])
check("one opened again before that keeps it", closing(again=True) == [1 / 255, "a frame"])
sys.exit(_rig.done())
