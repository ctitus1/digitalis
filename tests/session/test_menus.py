# long, covers: widgets/menu/ widgets/common/modal.py lib/digitalis/menus.py config/hypr/
"""The menus over a real session.

A window that closes while its menu is open takes no other with it. An entry of the clipboard
history pastes as text. GTK's inspector leaves no window behind.
"""
import json
import os
import signal
import subprocess
from pathlib import Path

from _rig import PANEL, SLOW, Pointer, Session, check, done, enter, running, said, time, until

enter(__file__, 170)
s = Session()


def pick(key: str, words: str, meanwhile=lambda: None) -> None:
    """The menu this key opens, a search, and what is left at the top of it."""
    s.open(key)
    for ch in words:
        s.keys.press(ch)
    until(lambda: (now := s.card())["query"] == words and now["rows"], SLOW)
    meanwhile()
    s.keys.press("Return")
    s.modal(False)


def windows() -> dict:
    return {c["class"]: c["fullscreen"] for c in s.json("clients")}


def closes(pid: int) -> None:
    was = len(windows())
    os.kill(pid, signal.SIGTERM)
    until(lambda: len(windows()) < was, SLOW)


s.window("bystander")
for words in ("force", "enter full"):
    victim = s.window("victim")
    pick("super+m", words, lambda pid=victim: closes(pid))
    check(f'"{words}" on a window that has closed: the other one is as it was', not until(lambda: windows() != {"bystander": 0}, 1))
s.window("victim")
pick("super+m", "force")
check("Force quit ends the window it was opened for", until(lambda: windows() == {"bystander": 0}, SLOW))



# ── what a few typed letters do, and the way back
def shows(**want) -> bool:
    return bool(until(lambda: want.items() <= s.card().items(), SLOW))


def state() -> dict:
    return json.loads((Path.home() / ".config/digitalis/state.json").read_text())


pick("super+shift+t", "gaps")
check("gaps, Enter: the gaps are off", until(lambda: state().get("gaps") is False, SLOW))
pick("super+shift+t", "argon")
check("argon, Enter: that mode", until(lambda: state()["mode"] == "purple", SLOW))
pick("super+shift+t", "rain")
check("rain, Enter: the wallpaper is Rain · Spectrum", until(lambda: state().get("wall_on") and state()["wall"] == "rain", SLOW))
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
asked = shows(name="win-move", selected="Workspace 1")
check("move to workspace, Enter: which one? (not away to an empty one)" + ("" if asked else f" {s.card()} {said('notify')[-200:]!r} {s.json('activewindow')}"), asked)
s.keys.press("Escape")
s.modal(False)


def opens_late(menu: str) -> bool:
    """Hyprland can stand still for longer than a request waits, just as the menu asks which window it is over."""
    hyprland, = running("Hyprland")
    os.kill(hyprland, signal.SIGSTOP)
    opening = s.dg_start(menu)
    time.sleep(2.6)
    os.kill(hyprland, signal.SIGCONT)
    opening.wait(10)
    return s.modal(True) and shows(open=True, name=menu) and s.has_keys()


check("a window's options open once Hyprland goes on", opens_late("win") and shows(foot="Bystander · bystander"))
s.keys.press("Escape")
s.modal(False)
s.open("super+Escape")
for ch in "bios":
    s.keys.press(ch)
s.keys.press("Return")
check(f"bios, Enter: the question {s.card()}", shows(name="power-ask", selected="Cancel",
      lead="Restart to UEFI setup now?"))
s.keys.press("BackSpace")
check("Backspace leaves it unanswered", shows(name="power", selected="Restart to UEFI setup"))
s.keys.press("Escape")
s.modal(False)
s.open("super+/")
check("the cheat sheet reads Hyprland's own list as 80 rows", shows(name="keys", rows=80))
for ch in "swap":
    s.keys.press(ch)
s.keys.press("Return")
check("a family opens", shows(name="keys-family", rows=4))
s.keys.press("BackSpace")
check("and goes back", shows(name="keys", selected="Move the window that way"))
s.keys.press("Return")
shows(name="keys-family")
s.keys.press("super+/")
check("Super+/ closes it from there too", s.modal(False))
pick("super+/", "workspace 7")
check("workspace 7, Enter: there", until(lambda: s.json("activeworkspace")["id"] == 7, SLOW))
s.do("workspace 1")
until(lambda: s.json("activeworkspace")["id"] == 1, SLOW)
s.open("super+/")
for k in ("s", "u", "p", "e", "r", "shift+=", "7"):
    s.keys.press(k)
check("super+7 finds one row", shows(query="super+7", rows=1, selected="Go to workspace 7"))
s.keys.press("Return")
check("and Enter goes there", until(lambda: s.json("activeworkspace")["id"] == 7, SLOW))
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
    if not until(lambda: subprocess.run("cliphist list | head -1 | cliphist decode", shell=True, capture_output=True).stdout == data, SLOW):
        check(f"what is copied comes into the history: {data!r}", False)


copy(script)
copy(b"precious")
pick("super+v", "perl")
check("a script from the history pastes as text", until(lambda: paste() == script, SLOW))
copy(b"precious")
pick("super+v", "perl", lambda: subprocess.run(["cliphist", "wipe"], check=True))
check("one deleted meanwhile leaves the clipboard alone, and says so",
      until(lambda: "That entry is gone" in said("notify"), SLOW) and paste() == b"precious")
# the cross at the end of a row, by mouse
for word in (b"one", b"two", b"three"):
    copy(word)
s.open("super+v")
check("the history is up", shows(name="clip", selected="three"))
grid = s.json("layers")[PANEL]["levels"]["3"]
box = next(x for x in grid if x["namespace"] == "digitalis-menu")
mouse = Pointer()
# The card is 720 wide and starts at 14 % of the height; its rows begin 77 below, each 32.
x, y = box["w"] / 2 + 360 - 22, round(box["h"] * 0.14) + 77 + 32 + 16


def reached() -> bool:
    """The first move that a card sees only tells it where the pointer is, so move on."""
    for off in (200, 100, 0):
        mouse.move(x - off, y)
        time.sleep(0.05)
    return s.card()["selected"] == "two"


check("the pointer selects its row", until(reached, SLOW))
mouse.click(x, y)
listed = lambda: subprocess.run(["cliphist", "list"], capture_output=True, text=True).stdout
check("a click on the cross forgets it, copies nothing and leaves the card", until(lambda: "\ttwo\n" not in listed(), SLOW) and "\tone\n" in listed()
      and paste() == b"three" and shows(name="clip", selected="one"))
s.keys.press("ctrl+s")
kept = Path.home() / ".local/state/digitalis/clipboard"
check("Ctrl+S keeps the next one, and the card stays", until(lambda: "\tone\n" not in listed(), SLOW) and s.card()["name"] == "clip"
      and "\tone\n" in subprocess.run(["cliphist", "list"], capture_output=True, text=True, env={**os.environ, "XDG_CACHE_HOME": str(kept)}).stdout)
s.keys.press("Escape")
s.modal(False)

# ── and Enter pastes there and then
typed = Path.home() / "typed"
term = subprocess.Popen(["kitty", "sh", "-c", f"stty raw -echo; echo > {typed}; cat >> {typed}"], stderr=subprocess.DEVNULL)
until(lambda: typed.exists() and s.json("activewindow").get("class") == "kitty", 20)
for words in ("one", "two", "three"):
    copy(words.encode())
    copy(b"precious")
    pick("super+v", words)
    came = until(lambda w=words: typed.read_text().endswith(w), SLOW)
    check(f"Enter pastes into the terminal: {words}" + ("" if came else f" {typed.read_text()!r} {paste()!r} {s.card()} {said('notify')[-90:]!r}"), came)
copy(b"precious")
s.open("super+v")
for key in ("t", "w", "o", "shift+Return"):
    s.keys.press(key)
check("Shift+Enter only copies", until(lambda: paste() == b"two", SLOW) and typed.read_text().endswith("three"))
s.modal(False)
was = typed.read_text()
check("the history opens once Hyprland goes on", opens_late("clip"))
s.keys.press("Return")
came = until(lambda: typed.read_text() == was + "one", SLOW)      # it is kept, so it comes first
check("and Enter pastes all the same" + ("" if came else f" {typed.read_text()!r} {said('notify')[-90:]!r}"), came)
s.modal(False)
pick("super+.", "rocket")
check("Enter pastes an emoji as well", until(lambda: typed.read_text().endswith("one🚀"), SLOW))
# A password goes to the window that the history was opened over, or nowhere. So does an emoji.
chat = Path.home() / "chat"
later: list[subprocess.Popen] = []


def chat_opens() -> None:
    later.append(subprocess.Popen(["kitty", "--class", "chat", "sh", "-c", f"stty raw -echo; echo > {chat}; cat >> {chat}"], stderr=subprocess.DEVNULL))
    until(lambda: chat.exists() and s.json("activewindow").get("class") == "chat", 20)


for key, words, what in (("super+v", "three", "three"), ("super+.", "rocket", "🚀")):
    before, notes = typed.read_text(), len(said("notify"))
    pick(key, words, chat_opens)
    # As the menu closes, Hyprland gives the focus to either of them.
    came = until(lambda n=notes, now=before + what: "Another window has the focus now" in said("notify")[n:] or typed.read_text() == now, SLOW)
    check(f"a window that opened over {key} gets no paste {chat.read_text()!r} {typed.read_text()!r}", came and chat.read_text() == "\n")
    later[-1].terminate()
    until(lambda: "chat" not in windows(), SLOW)
    chat.unlink()
s.do("workspace 9")
until(lambda: s.json("activeworkspace")["id"] == 9, SLOW)
notes = len(said("notify"))
pick("super+v", "three")
check("without a window, a card says how", until(lambda: "Ctrl+V pastes it" in said("notify")[notes:], SLOW))
term.terminate()
s.do("workspace 1")
until(lambda: "kitty" not in windows(), SLOW)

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
