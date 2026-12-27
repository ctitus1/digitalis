# long, covers: widgets/common/tabs.py widgets/bar/ lib/digitalis/own_parts.py templates/waybar-config.jsonc
"""The bar comes to rest at every width while a song plays, with and without readings of one's own.

BOX_KEEP=DIR leaves pictures in DIR/say. WIDTHS=1280,1290 tries others.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from _bar import Bar, enter_bar
from _rig import DG, SAY, check, done, until

enter_bar(__file__, 240)
WIDTHS = [int(w) for w in sys.argv[1].split(",")] if sys.argv[1:] else [683, 1290, 1310, 1366, 1440, 1700]
OWN = Path.home() / ".config/digitalis/bar.local.json"
os.environ["TZ"] = "UTC"
b = Bar()
b.player("Some Artist - A Rather Long Title of a Song")
b.sound()


def widths(name: str) -> None:
    for width in WIDTHS:
        b.screen(width, 900, 1)
        ok = b.fitted(width)
        shown = " ".join(t.replace("\u2064", "") for *_, t in b.frame()[3])
        ok = ok and "power" in shown.split()
        check(f"{name}, {width} px: at rest without {b.fit().get('out')}: {shown}", ok)
        subprocess.run(["grim", "-g", f"0,0 {width}x32", str(SAY / f"{name}-{width}.png")], check=False)


widths("plain")
OWN.write_text(json.dumps({
    "custom/load": {"after": "custom/system", "label": "LOAD", "exec": "echo 4.90", "interval": 5},
    "custom/disk": {"label": "DISK", "exec": "echo '42 GiB'; sleep 100"}}))
(b.dg / "local.json").write_text('{"alt": "HOME", "text": "local"}\n')
print(subprocess.run([DG, "bar", "restart"], capture_output=True, text=True).stderr)
b.screen(2400, 900, 1)
seen = lambda word: any(t.replace("\u2064", "").startswith(word) for *_, t in b.texts())
check("three readings of one's own, local.json's too", until(lambda: seen("LOAD 4.90") and seen("DISK 42 GiB") and seen("HOME local") and seen("CPU"), 8))
words = lambda: [t.replace("\u2064", "").split()[0] for *_, t in b.frame()[3] if t.split()]
check(f"LOAD stands where it was put: {words()}", until(lambda: "LOAD" in (w := words()) and w[w.index("LOAD") - 1] == "CPU", 8))
subprocess.run(["grim", "-g", "0,0 2400x32", str(SAY / "own-2400.png")], check=False)
widths("own")
b.screen(1290, 900, 1)
b.fitted(1290)
check("they give way in their turn", "own" in b.fit().get("out", ()) and not seen("LOAD") and not seen("HOME"))
b.screen(2400, 900, 1)
check("and come back", until(lambda: seen("LOAD") and seen("HOME"), 6))
check(f"no trouble in the logs ({b.troubles()})", not b.troubles())
done()
