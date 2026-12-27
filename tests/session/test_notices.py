# long, covers: templates/mako lib/digitalis/base.py
"""Digitalis's notifications in mako.

mako knows them by the hint that they send (desktop-entry), and their heading is what they are
about. Another program's card isn't one, whatever it calls itself. BOX_KEEP=DIR leaves pictures of
the cards in DIR/say.
"""
import colorsys
import json
import subprocess
import sys
import threading
from collections import Counter
from pathlib import Path

from _rig import REPO, SAY, Session, check, done, enter, until

enter(__file__)
s = Session()
sys.path[:0] = [str(REPO / "lib"), str(REPO / "widgets")]
from digitalis.proc import notify  # noqa: E402
from common import notify as asking  # noqa: E402

palette = json.loads((Path.home() / ".config/digitalis/current/palette.json").read_text())
MODE = palette["modes"][palette["mode"]]


def other(title: str, *how: str) -> None:
    subprocess.run(["notify-send", "-a", "digitalis", *how, title], check=False)


def cards() -> list[str]:
    """The titles that are up."""
    said = subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout
    return [ln.split(": ", 1)[1] for ln in said.splitlines() if ln.startswith("Notification ")]


def clear() -> None:
    subprocess.run(["makoctl", "dismiss", "--all"], check=False)
    until(lambda: "notifications" not in s.layers(), 2)


def hue(rgb: bytes) -> float | None:
    return colorsys.rgb_to_hls(*(v / 255 for v in rgb))[0] if max(rgb) - min(rgb) > 50 else None      # a grey has none


def drawn(name: str, colour: str) -> bool:
    """Return whether the cards on the screen have this colour, by its hue.

    At 1.25 an edge of 1 px is blended with what is beside it. Keep a picture.
    """
    want = hue(bytes.fromhex(MODE[colour].lstrip("#")))

    def look() -> bool:
        px = subprocess.run(["grim", "-t", "ppm", "-g", "1650,30 398x500", "-"], capture_output=True).stdout.split(b"\n", 3)[-1]
        seen = Counter(px[i:i + 3] for i in range(0, len(px), 3))
        return sum(n for c, n in seen.items() if (h := hue(c)) is not None and abs(h - want) < 0.03) > 400
    ok = bool(until(look, 1.5, 0.1))
    subprocess.run(["grim", "-g", "1650,30 398x500", str(SAY / f"{name}.png")], check=False)
    return ok


notify("Battery at 20%", subject="Battery", tag="digitalis-battery")
check("ours has the accent on its edge", until(lambda: cards() == ["Battery at 20%"], 2) and drawn("ours", "primary"))
check("and goes after 2.4 s", until(lambda: not cards(), 4))
clear()                                                  # off the screen too, a frame after the list
other("Not ours")
check("one that only calls itself digitalis hasn't", until(cards, 2) and not drawn("other", "primary"))
check("and stays its 6 s", not until(lambda: not cards(), 3))
clear()
notify("Battery at 5%", "Save your work and plug in now.", urgency="critical", subject="Battery")
check("a critical one of ours is edged in red", until(cards, 2) and drawn("critical", "error"))
notify("Battery at 4%", "Save your work and plug in now.", urgency="critical", subject="Battery")
check("the next with its tag and subject takes its place", until(lambda: cards() == ["Battery at 4%"], 2))
notify("The bar stopped", "It won't restart.", urgency="critical", subject="Bar")
check("one about something else stands beside it", until(lambda: len(cards()) == 2, 2))
drawn("subjects", "error")
clear()
asking.ask("Shutdown is waiting for Text Editor", "It may have unsaved work.", subject="Power", urgency="critical", wait=1.0)
check("a question is one of ours, and goes when nobody answers", until(lambda: not cards(), 2))
notify("No subject")
check("without a subject it is one of ours all the same", until(cards, 2) and drawn("plain", "primary"))
clear()

# what a notification offers: mako draws no buttons, so a menu has them
taken = []
asker = threading.Thread(target=lambda: taken.append(asking.ask("Pair with phone?", "Key 12", (("accept", "Accept"), ("reject", "Reject")), wait=20)))
asker.start()
until(cards, 3)
number = subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout.split(":")[0].split()[-1]
s.dg_start("notifications", number)
check("a menu lists every choice", until(lambda: s.card().get("top") == ["Accept", "Reject", "Dismiss"], 5) and s.has_keys())
s.enter_keys(["reject", "Return"])
asker.join(5)
check(f"the pick reaches the app, and the card goes: {taken}", taken == ["reject"] and until(lambda: not cards(), 2))
# Not s.open: right after the pick, GTK can take this one for inactive, though it gets what is typed.
s.keys.press("super+ctrl+n")
check(f"the menu of all of them has the earlier ones: {s.card().get('top')}", until(lambda: "Pair with phone?" in (s.card().get("top") or []), 5))
check("and gets the keys", until(lambda: s.keys.press("p") or "p" in s.card()["query"], 3, 0.2))
s.keys.press("Escape")
until(lambda: not s.cards(), 3)
notify("First")
until(cards, 3)
notify("Second")
until(lambda: len(cards()) == 2, 3)
s.keys.press("super+n")
check("Super+N clears them", until(lambda: not cards(), 3))
s.keys.press("super+shift+n")
check("and the last one comes back, not the first", until(cards, 3) and "Second" in subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout)
clear()
s.dg_run("dnd", "on")
notify("Unseen")
check("Do not disturb hides them", until(cards, 3) and "notifications" not in s.layers() and s.dg_run("dnd", "get").stdout.strip() == "on")
notify("Battery at 5%", "Save your work and plug in now.", urgency="critical", subject="Battery")
check("but not a battery that is nearly empty", until(lambda: "notifications" in s.layers(), 3) and drawn("dnd", "error"))
clear()
notify("Unseen")
s.dg_run("dnd", "off")
check("and shows them again", until(lambda: "notifications" in s.layers(), 3))
done()
