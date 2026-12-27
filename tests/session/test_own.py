# long, covers: lib/digitalis/session.py lib/digitalis/own.py lib/digitalis/own_parts.py lib/digitalis/switch.py lib/digitalis/bar.py templates/mako widgets/common/tabs.py
"""What somebody adds in their own files, in a session: an app's theme, the place of notifications, the clock.

BOX_KEEP=DIR leaves pictures in DIR/say.
"""
import json
import subprocess
import time
from pathlib import Path

from _bar import Bar, enter_bar
from _rig import DG, SAY, SLOW, check, done, running, said, script, until

enter_bar(__file__, 120)
CONF = Path.home() / ".config"
OWN = CONF / "digitalis/templates"
BAR_LOCAL, MAKO_LOCAL = CONF / "digitalis/bar.local.json", CONF / "mako/local"
MARK = "\u2063"
OWN.mkdir(parents=True)
MAKO_LOCAL.parent.mkdir(exist_ok=True)
(OWN / "manifest.toml").write_text("""[[t]]
src = "app.toml"
out = "@current/app.toml"
app = "own-app"
reload = "SIGUSR1"

[[t]]
src = "note"
out = "~/.config/note/colours"
reload = ["~/bin/told", "it's $HOME"]
""")
(OWN / "app.toml").write_text('background = "{{bg}}"\n')
(OWN / "note").write_text("# DIGITALIS\n{{mode}}\n")
script(Path.home() / "bin/told", '#!/bin/sh\necho "$1 $(tail -n 1 ~/.config/note/colours)" >> /run/box/told\n')
BAR_LOCAL.write_text('{"clock": {"time": "%H:%M:%S"}}')
MAKO_LOCAL.write_text("anchor=bottom-right\ndefault-timeout=3500\n")
bar = Bar({"mode": "sodium"})


def dg(*args: str) -> str:
    """What the command says when something is wrong."""
    return subprocess.run([DG, *args], capture_output=True, text=True).stderr


def clock() -> str:
    return next((t for *_, t in bar.texts() if t.startswith(MARK)), "")


def cards() -> list[tuple[int, int]]:
    """The right and lower end of each window of notifications."""
    return [(x["x"] + x["w"], x["y"] + x["h"]) for m in bar.json("layers").values() for level in m["levels"].values() for x in level
            if x["namespace"] == "notifications"]


def picture(name: str) -> None:
    subprocess.run(["grim", str(SAY / f"{name}.png")], check=False)


check("the clock has seconds", until(lambda: clock().count(":") == 2, 5))
was = clock()
check("and they run", until(lambda: clock() != was, 3))

# an app of one's own, which writes down each signal
app = subprocess.Popen(["python3", "-c", """
import signal, sys, time
signal.signal(signal.SIGUSR1, lambda *_: open('/run/box/app', 'a').write(open(sys.argv[1]).read()))
open('/proc/self/comm', 'w').write('own-app'); print(1, flush=True)
while True: time.sleep(100)
""", str(CONF / "digitalis/current/app.toml")], stdout=subprocess.PIPE)
app.stdout.readline()
check("a switch says nothing against any of it", dg("theme", "neon") == "")
colours = (CONF / "digitalis/current/app.toml").read_text()
check("the app got its signal after its file was written", until(lambda: said("app"), 2) == colours and "#" in colours)
check("the command ran once, with its words as they are", said("told") == "it's $HOME blue\n")

# One of Digitalis's with a time of its own, as notify() sends it
subprocess.run(["notify-send", "-a", "Battery", "-t", "20000", "-h", "string:desktop-entry:digitalis", "Battery at 20%", "Plug in soon."], check=False)
shown = time.monotonic()
check("a card is at the bottom right, 10 px from the edge", until(lambda: cards() == [(2048, 1270)], 3))
picture("card")
check("and goes at the time that was set", until(lambda: not cards(), 6) and 3 < time.monotonic() - shown < 5)

# At a login after a change, both programs are up before the files are rendered.
MAKO_LOCAL.write_text("anchor=bottom-left\ndefault-timeout=3500\n")
BAR_LOCAL.write_text('{"clock": {"time": "%H:%M:%S !"}}')
dg("session")
check("a login takes what changed since the last one: the bar", until(lambda: clock().endswith("!"), 8))
subprocess.run(["notify-send", "On the left"], check=False)
check("and notifications", until(cards, 3) and cards()[0][0] < 1000)

MAKO_LOCAL.write_text("anchor=bottom-right\nanchr=top\n")
check("a mistake is named with its line", f"{MAKO_LOCAL}, line 2" in dg("theme", "reload"))
subprocess.run(["notify-send", "Still there"], check=False)
# The one before may be up yet, in the other corner.
came = until(lambda: any(right > 1000 and low < 300 for right, low in cards()), SLOW)
there = subprocess.run("makoctl list; grep ^anchor ~/.config/mako/config", shell=True, capture_output=True, text=True).stdout
check(f"and notifications still come, where they always did {'' if came else (cards(), there)}", came)

(OWN / "waybar-style.css").write_text("/* DIGITALIS */ window#waybar { nonsense")
pid = running("waybar")
dg("bar", "restart")
check("a style that Waybar ends on goes after two tries, and the bar is back", until(lambda: (bar.dg / "own-bar.held").exists(), 12)
      and until(lambda: running("waybar") not in ([], pid) and bar.texts(), 8))
check("the doctor says so", "waybar-style.css" in subprocess.run([DG, "doctor"], capture_output=True, text=True).stdout)
(OWN / "waybar-style.css").unlink()
BAR_LOCAL.write_text(json.dumps({"clock": {"date": "", "time": "%I:%M %p"}, "bluetooth": False}))
dg("bar", "restart")
check("a clock without a date, and no BT", until(lambda: clock().endswith("M") and not any(t.startswith("BT") for *_, t in bar.texts()), 8))
picture("bar")
done()
