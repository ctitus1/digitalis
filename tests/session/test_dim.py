# long, covers: lib/digitalis/idle.py lib/digitalis/brightness.py config/hypr/hypridle.conf
"""The idle dim on battery, by the real hypridle, and what brings the panel back.

That is a key, the charger, or a key after something kept the computer awake. In the last case that
program can still run or have ended, and hypridle runs nothing when the user comes back.
"""
import time
from pathlib import Path

from _rig import SAY, Session, check, done, enter, running, until

WRITABLE = ("widgets/common/hw.py", "config/hypr/hypridle.conf")
HW, IDLE = (Path.home() / "digitalis" / f for f in WRITABLE)
enter(__file__, writable=WRITABLE)

HW.write_text(HW.read_text().replace("/sys/class/power_supply", f"{SAY}/power").replace("/sys/class/backlight", f"{SAY}/backlight"))
IDLE.write_text(IDLE.read_text().replace("{dim}", "2"))
for name, files in {"backlight/panel": {"type": "raw", "max_brightness": 1000, "brightness": 700},
                    "power/BAT0": {"type": "Battery", "capacity": 80, "status": "Discharging"},
                    "power/AC": {"type": "Mains", "online": 0}}.items():
    (SAY / name).mkdir(parents=True)
    for f, what in files.items():
        (SAY / name / f).write_text(f"{what}\n")
s = Session()


def level(want: int, seconds: float) -> bool:
    return until(lambda: int((SAY / "backlight/panel/brightness").read_text()) == want, seconds)


def charger(there: bool) -> None:
    (SAY / "power/BAT0/status").write_text("Charging" if there else "Discharging")
    (SAY / "power/AC/online").write_text(str(int(there)))
    s.look()


check("left alone, the panel dims", level(150, 8))
s.keys.press("Escape")
check("a key brings it back", level(700, 3))
check("it dims again", level(150, 8))
charger(True)
check("the charger brings it back", level(700, 3))
charger(False)
check("without it, it dims again", level(150, 12))

import gi  # noqa: E402

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

bus = Gio.bus_get_sync(Gio.BusType.SESSION)


def ask(method: str, body: GLib.Variant) -> tuple:
    return bus.call_sync("org.freedesktop.ScreenSaver", "/org/freedesktop/ScreenSaver", "org.freedesktop.ScreenSaver", method, body,
                         None, 0, 3000, None).unpack()


cookie = ask("Inhibit", GLib.Variant("(ss)", ("box", "a film")))
s.keys.press("Escape")
check("a film has started meanwhile: a key brings it back", level(700, 3))
check("and it stays", not level(150, 4))
ask("UnInhibit", GLib.Variant("(u)", cookie))
check("the film is over: it dims", level(150, 8))
cookie = ask("Inhibit", GLib.Variant("(ss)", ("box", "a sound")))
time.sleep(0.2)
ask("UnInhibit", GLib.Variant("(u)", cookie))
time.sleep(0.2)
s.keys.press("Escape")
check("a sound came and went meanwhile: a key brings it back", level(700, 3))
check("nothing of the dim is left", until(lambda: not running("digitalis", "brightness"), 3))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
