# long, covers: lib/digitalis/menus.py lib/digitalis/session.py docs/guides/extend.md
"""The guide's row for the Power menu, "Restart into Windows": found by typing, asked about, and carried out.

If the password isn't given, every window stays. If it is, the session ends as with a built-in row.
"""
import json
import re
import socket
import subprocess
from pathlib import Path

from _rig import SAY, Session, check, done, enter, script, said, until

enter(__file__)
page = (Path.home() / "digitalis/docs/guides/extend.md").read_text()
row = next(x for x in re.findall(r"^```json\n(.*?)^```", page, re.M | re.S) if '"power"' in x)
(Path.home() / ".config/digitalis/menu.local.json").write_text(row)
script(SAY / "bin/pkexec", f'#!/bin/sh\necho "$*" >> {SAY}/pkexec\nexit "$(cat {SAY}/pkexec-says)"\n')
script(SAY / "bin/efibootmgr", "#!/bin/sh\nprintf 'BootOrder: 0001,0003\\nBoot0001* Ubuntu\\tHD(1)\\nBoot0003* Windows Boot Manager\\tHD(1)\\n'\n")
s = Session()
s.window("work")
until(lambda: any(c["class"] == "work" for c in s.json("clients")))


def card() -> dict:
    try:
        with socket.socket(socket.AF_UNIX) as c:
            c.connect(str(s.dg / "menu.sock"))
            c.sendall(b'{"op": "state"}\n')
            return json.loads(c.recv(65536))
    except (OSError, ValueError):
        return {}


def shows(selected: str) -> bool:
    return until(lambda: selected in (card().get("selected") or ""), 5)


def pick(answer: int) -> None:
    (SAY / "pkexec-says").write_text(str(answer))
    s.open("super+Escape")
    for ch in "dual":
        s.keys.press(ch)
    check("typing finds the row", shows("Windows"))
    s.keys.press("Return")
    check("Enter asks first, with Cancel lit", shows("Cancel"))
    s.keys.press("Down")
    check("and the answer is one down", shows("Windows"))
    s.keys.press("Return")


pick(126)
check("it asks for the password", until(lambda: said("pkexec").strip() == "efibootmgr --quiet --bootnext 0003", 4))
told = lambda: subprocess.run(["makoctl", "list"], capture_output=True, text=True).stdout
check("refused, it says so", until(lambda: "Nothing was closed" in told(), 4))
cards = subprocess.run(["busctl", "--user", "-j", "call", "org.freedesktop.Notifications", "/fr/emersion/Mako", "fr.emersion.Mako", "ListNotifications"],
                       capture_output=True, text=True).stdout
check("and why", "The password wasn't given. Your session stays open." in cards) or print(cards)
check("and the window is there", [c["class"] for c in s.json("clients")] == ["work"] and s.compositor.poll() is None)
check("with the animations on", s.json("getoption animations:enabled")["int"] == 1)
pick(0)
check("given, Hyprland ends", until(lambda: s.compositor.poll() is not None, 15))
check("and the computer restarts", until(lambda: said("systemctl").rstrip().endswith("reboot"), 8))
done()
