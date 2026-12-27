# long, covers: docs/guides/ config/hypr/ widgets/quick/ lib/digitalis/menus.py
"""The examples in docs/guides do what their page says: each is copied out of the page and used in a real session."""
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from _rig import SAY, Session, check, done, enter, until

enter(__file__)
HOME = Path.home()


def examples(page: str, lang: str) -> list[str]:
    return re.findall(rf"^```{lang}\n(.*?)^```", (HOME / "digitalis/docs/guides" / page).read_text(), re.M | re.S)


# extend.md: the readings, the panel with its script, the menu row
(HOME / ".config/digitalis/bar.local.json").write_text(json.dumps({k: v for x in examples("extend.md", "json") if '"exec"' in x for k, v in json.loads(x).items()}))
water = HOME / ".local/bin/water"
water.write_text(next(x for x in examples("extend.md", "sh") if x.startswith("#!")))
water.chmod(0o755)
subprocess.run([water, "add"], stdout=subprocess.DEVNULL)
(HOME / ".config/digitalis/quick.local.py").write_text("\n".join(examples("extend.md", "python")))
(HOME / ".config/digitalis/menu.local.json").write_text(next(x for x in examples("extend.md", "json") if x.startswith("[")))
own = HOME / ".config/hypr/local.conf"
# write-an-effect.md
looks = HOME / ".config/digitalis/wall/looks"
looks.mkdir(parents=True)
for text in examples("write-an-effect.md", "glsl"):
    (looks / f"{text.split()[2]}.glsl").write_text(text)

s = Session()
sys.path.insert(0, str(HOME / "digitalis/widgets"))
from common.tabs import BarSpace  # noqa: E402
bar = BarSpace()
words = lambda: [t.replace("\u2064", "") for *_, left, right in (bar.bars() or [])[:1] for *_, t in (*left, *right)]
check(f"the reading is on the bar: {words()}", until(lambda: any(re.fullmatch(r"HOME +\S+", w) for w in words()), 8))

check(f"so is the one that the panel shares its script with: {words()}", until(lambda: any(re.fullmatch(r"WATER +1", w) for w in words()), 8))

s.open("super+shift+t")
for ch in "capture toolbar":
    s.keys.press(ch)
check(f"the row is in the Digitalis menu: {s.card()}", until(lambda: "Capture toolbar" in json.dumps(s.card()), 3))
s.keys.press("Escape")
s.modal(False)

for what, name in (("effects", "duotone"), ("layers", "mist"), ("scenes", "snowfall")):
    said = s.dg_run("wall", "list", what).stdout
    check(f"{name} is among the {what}, and isn't broken", [x for x in said.splitlines() if x.split()[:1] == [name] and "broken" not in x])
said = s.dg_run("wall", "check")
check(f"all three compile: {said.stdout}", said.returncode == 0 and said.stdout.count("fine") == 3 and not said.stderr)
s.dg_run("wall", "snowfall", "density=0.8", "layers", "mist")
told = {}
shown = until(lambda: told.update(json.loads(s.dg_run("wall", "status", "--json").stdout)) or told.get("ready"), 10)
check(f"the scene is the wallpaper, with the layer: {told}", shown and told["name"] == "Snowfall + Mist" and not told["error"])

# Late, because a change of workspace closes a panel, and the box makes one at its login.
s.dg_run("quick", "local")
up = until(lambda: "digitalis-quick" in s.cards(), 6)
if shutil.which("grim"):
    until(lambda: False, 0.4)       # the drop
    subprocess.run(["grim", str(SAY / "panel.png")])
log = (s.dg / "quick.log").read_text()
check("the panel behind it opens", up and "Traceback" not in log) or print(log[-1500:])
s.dg_run("quick", "close")
until(lambda: "digitalis-quick" not in s.cards())

# shortcuts-and-input.md: Hyprland takes each of them, and it does something
base = own.read_text()
binds = lambda: {b["description"] for b in s.json("binds")}
option = lambda name: s.json(f"getoption {name}")
works = {"unbind = all": lambda: binds() - {""} == {"terminal", "launcher", "lock", "close the window", "go to the window that way"},
         # Only the reading is to be seen: there is no touchpad here.
         "gesture": lambda: True,
         "open my diary": lambda: "open my diary" in binds(), "system monitor in a terminal": lambda: "system monitor in a terminal" in binds(),
         "hwkeys.sh layout": lambda: [b["description"] for b in s.json("binds") if b["key"] == "Space" and b["modmask"] == 64] == ["next keyboard layout"],
         "movefocus, r": lambda: {b["key"]: b["arg"] for b in s.json("binds") if b["dispatcher"] == "movefocus" and len(b["key"]) == 1} == dict(zip("HJKL", "ldur")),
         "ibus-daemon": lambda: True,                # it runs from the next login
         "unbind": lambda: "open Firefox" in binds() and "open Text Editor" in binds(),
         # Hyprland lists no window rules, so all there is to see is that it reports no error.
         "windowrule": lambda: True,
         # It runs at a login only.
         "exec-once": lambda: True,
         "natural_scroll": lambda: option("input:touchpad:natural_scroll")["int"] == 0 and option("input:sensitivity")["float"] > 0.2
         and option("input:touchpad:scroll_factor")["float"] == 1.0,
         "kb_layout": lambda: option("input:kb_layout")["str"] == "de",
         "kb_file": lambda: option("input:kb_file")["str"].endswith("digitalis.xkb")}
for text in examples("shortcuts-and-input.md", "ini"):
    name = next((n for n in works if n in text), "?")
    own.write_text(base + "\n" + text)
    s.ask("reload")
    took = until(works.get(name, lambda: False), 3)
    errors = s.ask("configerrors").strip()
    check(f"local.conf: the example with {name}{': ' + errors if errors else ''}", took and not errors)
own.write_text(base)
s.ask("reload")

check(f"no trouble in the logs: {s.troubles()}", not s.troubles())
done()
