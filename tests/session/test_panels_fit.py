# long, covers: widgets/quick/panels/ui.py widgets/quick/panels/app.py widgets/quick/panels/base.py widgets/common/pixels.py
"""Each panel of the bar has one height, alone and on the way from another one, also with larger text.

If a wrapped line is measured at two widths, GTK says so in the log.
"""
import json
from pathlib import Path

from _rig import SLOW, Session, check, done, enter, until

LIGHTING = "widgets/quick/panels/lighting.py"
enter(__file__, 90, writable=(LIGHTING,))
# two layers, whose line about them wraps
KEYBOARD = json.dumps({"device": "/dev/hidraw0", "writable": True, "layers": ["music", "keys"], "effect": "music", "brightness": 80, "speed": 50})
with open(Path.home() / "digitalis" / LIGHTING, "a") as f:
    f.write(f"\n_asked = out\nout = lambda *cmd, **kw: {KEYBOARD!r} if 'kbd' in cmd else _asked(*cmd, **kw)\n")
s = Session({"kbd_on": True}, screen="2560x1600@1.25")
up = lambda: "digitalis-quick" in s.cards()
said = []
new = lambda: [t for t in s.troubles() if t not in said]
for text in ("100", "125"):
    s.dg_run("text", text)
    for panel in ("lighting", "display", "lighting", "calendar", "power", "lighting", "media"):     # narrow and wide, low and high
        s.dg_run("quick", panel)
        fits = until(up, SLOW) and not until(new, 0.4)
        check(f"{panel} at {text}% {new()}", fits)
        said += new()
    s.dg_run("quick", "close")
    until(lambda: not up(), SLOW)
done()
