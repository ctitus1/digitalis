# long, covers: tools/dev tests/session/ docs/reference/files.md lib/digitalis/own_parts.py
"""`tools/dev` with a person's own files: a mode, a template, a layer, a reading, a layout, and what it refuses."""
import json

from _dev import REPO, WINDOW, check, dev, done, home, out, own, work
from PIL import Image, ImageStat

looks, templates = home / ".config/digitalis/wall/looks", home / ".config/digitalis/templates"
looks.mkdir(parents=True)
templates.mkdir()
(looks / "snow.glsl").write_text((REPO / "widgets/wall/looks/layer/grain.glsl").read_text().replace("look grain", "look snow"))
(templates / "manifest.toml").write_text('[[t]]\nsrc = "a.toml"\nout = "~/.config/thing/colours"\napp = "thing"\n')
(templates / "a.toml").write_text("# DIGITALIS {{mode}}\n")
(home / ".config/thing").mkdir()
(home / ".config/thing/main").write_text("include colours\n")
(home / ".config/mako").mkdir()
(home / ".config/mako/local").write_text("default-timeout=2500\nignore-timeout=1\n")
own.write_text("")
(home / ".config/digitalis/themes.json").write_text('{"saved": {"lagoon": {"hue": 182}}}')
code, said = dev("shot", "scene:rain", "--mode", "lagoon", "--screen", "640x400", "-o", str(out))
r, _g, b = ImageStat.Stat(Image.open(out / "scene-rain-lagoon.png").convert("RGB")).sum
check("a mode that the person saved", code == 0 and b > r, said)
(home / ".config/digitalis/state.json").write_text('{"mode": "lagoon"}')
code, said = dev("try", "--keys", "super+escape,reboot,Return", "-o", str(out))
check("try starts in the mode that the person uses", code == 0 and said.startswith("mode: lagoon\n"), said)
check("and says where a template went, and that the app's settings are there",
      "template a.toml -> ~/.config/thing/colours\n" in said and "~/.config/thing is here too" in said, said)
check("and which row of the menu is lit", 'reboot: typed; 1 row, "Restart" is lit' in said and 'asks "Restart now?"' in said, said)
code, said = dev("box", "--own", "cat ~/.config/thing/*; cat $XDG_RUNTIME_DIR/digitalis/bar.log")
check("both files of the app are there", "# DIGITALIS lagoon" in said and "include colours" in said, said)
code, said = dev("shot", "notify", "--own", "--time", "6", "-o", str(out))
check("how long each notification stays, by the person's settings", code == 0 and said.count("gone after 2.") == 2, said)
code, said = dev("shot", "scene:rain+snow", "--own", "--screen", "640x400", "-o", str(out))
check("a layer of the person's own", code == 0 and (out / "scene-rain+snow-lagoon.png").exists(), said)
# The rest is in one start: a Swiss keyboard, a second window, a folder by its own name, readings that say nothing.
(home / ".config/user-dirs.dirs").write_text('XDG_DOCUMENTS_DIR="$HOME/Dokumente"\n')
(home / ".config/digitalis/quick.local.py").write_text("class Local(Panel):\n    title = 'Pomodoro'\n    word = 'POMO'\n\n    def build(self):\n        self.body.append(lbl('x'))\n")
(home / ".config/digitalis/bar.local.json").write_text(json.dumps({"custom/pomo": {"exec": "echo 25:00", "interval": 5, "label": "POMO"}}))
code, said = dev("shot", "bar", "--own", "--hover", "POMO", "-o", str(out))
check("a reading of the person's own is named, and has its panel", code == 0 and "Yours: POMO\n" in said and "POMO opens a panel" in said, said)
code, said = dev("shot", "bar", "--own", "--widths", "1024", "-o", str(out))
check("and it's said when it gives way", "Yours: POMO gave way" in said, said)
(home / ".config/digitalis/bar.local.json").write_text(json.dumps({
    "custom/gone": {"exec": "no-such-reading", "interval": 5, "label": "GONE"}, "custom/mute": {"exec": "sleep 60", "label": "MUTE"}}))
own.write_text(f"input:kb_layout = ch\nbindd = SUPER, F7, two, exec, {WINDOW} own.one & sleep 0.5; {WINDOW} own.two\n"
               f"bindd = SUPER, F8, documents, exec, test -d ~/Dokumente && {WINDOW} own.docs\n")
code, said = dev("try", "--keys", "super+f7,super+f8,super+2,super+Page_Up,super+slash", "-o", str(out))
check("a reading without its command or a word is a mistake", code == 1 and "GONE shows nothing: sh" in said and "MUTE shows nothing: its command printed" in said, said)
check("both windows of a key are named", "super+f7: opened own.one; opened own.two\n" in said, said)
check("a folder of the person's is there", "super+f8: opened own.docs\n" in said, said)
check("a key by its other name is the shortcut", "super+Page_Up: went to workspace" in said, said)
check("and one that the layout can't type is named", "super+slash: nothing: the layout ch can't type that key" in said, said)
probe = work / "own.py"
probe.write_text("from _rig import Session, enter\nenter(__file__, own=True)\ns = Session()\nprint(s.compositor.poll())\n")
code, said = dev("box", "own.py")
check("a script that wants the person's files is told how", code == 1 and "tools/dev box --own" in said, said)
code, said = dev("box", "--own", "own.py")
check("and runs with them", code == 0 and said == "None\n", said)

for args, words in ((("bar", "--mode", "lagune"), "no mode called 'lagune'. There are sodium"), (("scene:rian",), "no scene called 'rian'"),
                    (("scene:rain+snow",), "Add --own"), (("effect:snow",), "Add --own"),
                    (("scene:rain+rings", "--set", "rings.react=80%"), "react takes 0 to 1, not '80%'"),
                    (("effect:halftone", "--set", "size=2"), "cell takes 3 to 12"), (("menu", "--hover", "CPU"), "are for the bar"),
                    (("effect:halftone", "--time", "1,2"), "takes one mode and one time"), (("bar", "--mode", "sodium,neon"), "make one sheet")):
    code, said = dev("shot", *args)
    check(f"refused: {' '.join(args)}", code == 1 and words in said, said)
done()
