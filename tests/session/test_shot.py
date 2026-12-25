# long, covers: tools/dev tests/session/ widgets/quick/ templates/
"""`tools/dev shot` draws a widget, and its readings have nothing of this machine in them."""
import json
import os
import pwd
import re
import subprocess
import sys

import _rig
import shot
from _rig import INSIDE, check, done


COMMON = ("ubuntu", "localhost", "laptop", "desktop", "computer", "digitalis", "hyprland")      # as in tools/docs/pages.py: no secret


def own_names() -> list[str]:
    """Return this machine's name, its addresses and its owner's name."""
    addresses = subprocess.run(["ip", "addr"], capture_output=True, text=True).stdout
    found = re.findall(r"(?:link/ether|inet6?) ([0-9a-f.:]+)", addresses)
    return [n for n in {os.uname().nodename, pwd.getpwuid(os.getuid()).pw_gecos.split(",")[0], *found}
            if len(n) > 2 and n not in ("127.0.0.1", "::1", "box") and n.lower() not in COMMON]


def said(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout


if not os.environ.get(INSIDE):
    sys.argv[1:] = [json.dumps({"what": [], "mode": "sodium", "screen": "1920x1080@1"}), json.dumps(own_names())]
_rig.STUBS.update(shot.STUBS)
shot.enter_bar(__file__, 90)
bar = shot.Bar()
bar.screen(1920, 1080, 1)
shot.feed(bar)
_rig.until(lambda: any("Slow Lantern" in t for *_, t in bar.texts()), 8)
sources = [said("hostname"), said("ip", "addr"), said("nmcli", "-t", "-f", "IN-USE,SSID,SIGNAL,SECURITY,SSID-HEX", "dev", "wifi", "list"),
           said("nmcli", "-g", "IP4.ADDRESS", "dev", "show", "wlan0"), said("bluetoothctl", "devices"), said("playerctl", "metadata"),
           (bar.dg / "claude-usage.json").read_text(), *(str(p) for p in _rig.Path.home().rglob("*")), *(t for *_, t in bar.texts())]
check("the readings are the made-up ones", all(word in "\n".join(sources) for word in ("Harbour", "192.0.2.17", "Headphones", "Slow Lantern")))
found = [name for name in json.loads(sys.argv[2]) if any(name in s for s in sources)]
check(f"nothing of this machine's in them ({len(found)} found, the first letters: {[n[:3] for n in found]})", not found)
check("a panel is drawn", shot.shoot(bar, "quick:network", (1920, 1080), 1.0))
check("a word digitalis doesn't know is a failure", not shot.shoot(bar, "wall:nonsense", (1920, 1080), 1.0))
done()
