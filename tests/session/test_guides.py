"""The examples in docs/guides do what their page says: each is copied out of the page and used in a real session."""
import json
import re
import shutil
import socket
import subprocess
from pathlib import Path

from _rig import SAY, Session, check, done, enter, until

enter(__file__)
HOME = Path.home()


def examples(page: str, lang: str) -> list[str]:
    return re.findall(rf"^```{lang}\n(.*?)^```", (HOME / "digitalis/docs/guides" / page).read_text(), re.M | re.S)


def card(s: Session) -> dict:
    with socket.socket(socket.AF_UNIX) as c:
        c.connect(str(s.dg / "menu.sock"))
        c.sendall(b'{"op": "state"}\n')
        return json.loads(c.recv(65536))


# extend.md: the reading and the line that starts it, the panel, the menu row
script = HOME / ".local/bin/home-free"
script.write_text(next(x for x in examples("extend.md", "sh") if x.startswith("#!")))
script.chmod(0o755)
(HOME / ".config/digitalis/quick.local.py").write_text("\n".join(examples("extend.md", "python")))
(HOME / ".config/digitalis/menu.local.json").write_text(next(x for x in examples("extend.md", "json") if x.startswith("[")))
own = HOME / ".config/hypr/local.conf"
own.write_text(own.read_text() + "\n" + examples("extend.md", "ini")[0])
# write-an-effect.md
looks = HOME / ".config/digitalis/wall/looks"
looks.mkdir(parents=True)
(looks / "duotone.glsl").write_text(examples("write-an-effect.md", "glsl")[0])

s = Session()
line = s.dg / "local.json"
check("the reading's script runs from the login on", until(lambda: line.exists() and line.read_text().endswith("\n"), 5))
free = json.loads(line.read_text())
check(f"it writes {free}", free["alt"] == "HOME" and re.fullmatch(r"\S+ free", free["text"]))

s.open("super+shift+t")
for ch in "capture toolbar":
    s.keys.press(ch)
check(f"the row is in the Digitalis menu: {card(s)}", until(lambda: "Capture toolbar" in json.dumps(card(s)), 3))
s.keys.press("Escape")
s.modal(False)

said = s.dg_run("wall", "list", "effects").stdout
check("the effect is in the list, and isn't broken", [x for x in said.splitlines() if x.split()[:1] == ["duotone"] and "broken" not in x])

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
works = {"unbind": lambda: "open Firefox" in binds() and "open Text Editor" in binds(),
         # Hyprland lists no window rules, so all there is to see is that it reports no error.
         "windowrule": lambda: True,
         "natural_scroll": lambda: option("input:touchpad:natural_scroll")["int"] == 0 and option("input:sensitivity")["float"] > 0.2,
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
