"""The menus over a real session.

A window that closes while its menu is open takes no other with it. An entry of the clipboard
history pastes as text. GTK's inspector leaves no window behind.
"""
import json
import os
import signal
import socket
import subprocess
from pathlib import Path

from _rig import Session, check, done, enter, said, time, until

enter(__file__)
s = Session()


def pick(key: str, words: str, meanwhile=lambda: None) -> None:
    """The menu this key opens, a search, and what is left at the top of it."""
    s.open(key)
    for ch in words:
        s.keys.press(ch)
    time.sleep(0.1)
    meanwhile()
    s.keys.press("Return")
    s.modal(False)


def windows() -> dict:
    return {c["class"]: c["fullscreen"] for c in s.json("clients")}


def closes(pid: int) -> None:
    was = len(windows())
    os.kill(pid, signal.SIGTERM)
    until(lambda: len(windows()) < was)


s.window("bystander")
for words in ("force", "enter full"):
    victim = s.window("victim")
    pick("super+m", words, lambda pid=victim: closes(pid))
    check(f'"{words}" on a window that has closed: the other one is as it was', not until(lambda: windows() != {"bystander": 0}, 1))
s.window("victim")
pick("super+m", "force")
check("Force quit ends the window it was opened for", until(lambda: windows() == {"bystander": 0}, 2))



# ── what a few typed letters do, and the way back
def card() -> dict:
    with socket.socket(socket.AF_UNIX) as c:
        c.connect(str(s.dg / "menu.sock"))
        c.sendall(b'{"op": "state"}\n')
        return json.loads(c.recv(65536))


def shows(**want) -> bool:
    return bool(until(lambda: want.items() <= card().items(), 3))


def state() -> dict:
    return json.loads((Path.home() / ".config/digitalis/state.json").read_text())


pick("super+shift+t", "gaps")
check("gaps, Enter: the gaps are off", until(lambda: state().get("gaps") is False, 4))
pick("super+shift+t", "argon")
check("argon, Enter: that mode", until(lambda: state()["mode"] == "purple", 6))
pick("super+shift+t", "rain")
check("rain, Enter: the wallpaper is Rain · Spectrum", until(lambda: state().get("wall_on") and state()["wall"] == "rain", 4))
s.open("super+shift+t")
check("the control menu opens on Mode", shows(name="menu", selected="Mode", foot="The violet of an argon tube."))
s.keys.press("Down")
s.keys.press("Return")
check("Enter goes a level down, to what is on", shows(name="menu-wall", selected="Rain · Spectrum"))
s.keys.press("BackSpace")
check("and Backspace back, to the row", shows(name="menu", selected="Wallpaper"))
s.keys.press("Return")
shows(name="menu-wall")
s.keys.press("super+shift+t")
check("its key closes it from there too", s.modal(False))
s.open("super+m")
for ch in ("m", "o", "v", "e", " ", "t", "o", " ", *"workspace"):
    s.keys.press(ch)
s.keys.press("Return")
check("move to workspace, Enter: which one? (not away to an empty one)", shows(name="win-move", selected="Workspace 1"))
s.keys.press("Escape")
s.modal(False)
s.open("super+Escape")
for ch in "bios":
    s.keys.press(ch)
s.keys.press("Return")
check(f"bios, Enter: the question, with what is open {card()}", shows(name="power-ask", selected="Cancel",
      lead="Restart to UEFI setup with Bystander open?\nIt'll be asked to close. Save first: not every app reminds you."))
s.keys.press("BackSpace")
check("Backspace leaves it unanswered", shows(name="power", selected="Restart to UEFI setup"))
s.keys.press("Escape")
s.modal(False)
s.open("super+/")
check("the cheat sheet reads Hyprland's own list as 72 rows", shows(name="keys", rows=72))
for ch in "swap":
    s.keys.press(ch)
s.keys.press("Return")
check("a family opens", shows(name="keys-family", rows=4))
s.keys.press("BackSpace")
check("and goes back", shows(name="keys", selected="Swap with the window that way"))
s.keys.press("Return")
shows(name="keys-family")
s.keys.press("super+/")
check("Super+/ closes it from there too", s.modal(False))
pick("super+/", "workspace 7")
check("workspace 7, Enter: there", until(lambda: s.json("activeworkspace")["id"] == 7, 2))
s.do("workspace 1")
until(lambda: s.json("activeworkspace")["id"] == 1, 2)
s.open("super+/")
for k in ("s", "u", "p", "e", "r", "shift+=", "7"):
    s.keys.press(k)
check("super+7 finds one row", shows(query="super+7", rows=1, selected="Go to workspace 7"))
s.keys.press("Return")
check("and Enter goes there", until(lambda: s.json("activeworkspace")["id"] == 7, 2))
s.do("workspace 1")
s.open("super+Escape")
for ch in "reboot":
    s.keys.press(ch)
check("reboot finds one row", shows(query="reboot", rows=1, selected="Restart"))
s.keys.press("Return")
check("and Enter asks first", shows(name="power-ask", selected="Cancel"))
s.keys.press("Escape")
s.modal(False)

# ── the clipboard history
script = b"#!/usr/bin/perl\nprint 1;\n"


def paste() -> bytes:
    return subprocess.run(["wl-paste", "-n", "-t", "text/plain;charset=utf-8"], capture_output=True, timeout=3).stdout


def copy(data: bytes) -> None:
    subprocess.run(["wl-copy", "-t", "text/plain"], input=data, check=True)
    until(lambda: subprocess.run("cliphist list | head -1 | cliphist decode", shell=True, capture_output=True).stdout == data, 3)


copy(script)
copy(b"precious")
pick("super+v", "perl")
check("a script from the history pastes as text", until(lambda: paste() == script, 2))
copy(b"precious")
pick("super+v", "perl", lambda: subprocess.run(["cliphist", "wipe"], check=True))
check("one deleted meanwhile leaves the clipboard alone, and says so",
      until(lambda: "That entry is gone" in said("notify"), 2) and paste() == b"precious")

# ── GTK's inspector
s.open("super+ ")
for key in ("ctrl+shift+i", "ctrl+shift+d"):
    s.keys.press(key)
time.sleep(0.6)
check("Ctrl+Shift+I and D over the launcher open nothing", windows() == {"bystander": 0} and s.cards())
s.keys.press("Escape")
check("and it closes", s.modal(False))
check(f"nothing wrong in the logs {s.troubles()}", not s.troubles())
done()
