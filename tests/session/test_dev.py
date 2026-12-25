# long, covers: tools/dev tests/session/ widgets/wall/headless.py docs/reference/files.md
"""`tools/dev` in a home of its own. It tries a person's shortcuts and runs a script in the sealed session.

Its pictures need a pointer, a second card, a width or a moment.
"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageStat

REPO = Path(__file__).resolve().parents[2]
WINDOW = "python3 ~/digitalis/tests/session/_window.py"
failed: list[str] = []


def check(what: str, ok: object, more: str = "") -> None:
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        failed.append(what)
        print(more[-3000:])


def dev(*args: str) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("DIGITALIS_REPO", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "WAYLAND_DISPLAY")}
    done = subprocess.run([sys.executable, str(REPO / "tools/dev"), *args], env=env | {"HOME": str(home)}, cwd=work, capture_output=True, text=True)
    if "skipped: " in done.stdout + done.stderr:
        print(done.stdout + done.stderr)
        sys.exit(0)
    return done.returncode, done.stdout + done.stderr


with tempfile.TemporaryDirectory(prefix="digitalis-dev-") as d:
    home, work, out = Path(d, "home"), Path(d, "work"), Path(d, "out")
    (home / ".config/hypr").mkdir(parents=True)
    (home / "bin").mkdir()
    (home / ".local/share").mkdir(parents=True)
    (home / ".local/share/fonts").symlink_to(Path.home() / ".local/share/fonts")      # the installed ones: they set the bar's widths
    work.mkdir()
    (home / "bin/notes.sh").write_text(f"#!/bin/sh\nexec {WINDOW} own.notes\n")
    (home / "bin/notes.sh").chmod(0o755)
    own = home / ".config/hypr/local.conf"
    own.write_text(f"unbind = SUPER, T\nbindd = SUPER, T, terminal, exec, {WINDOW} own.terminal\nunbind = SUPER SHIFT, N\nbindd = SUPER SHIFT, N, notes, exec, ~/bin/notes.sh\n"
                   "bindd = SUPER, F7, gone, exec, no-such-program\n")
    was = own.read_text()

    code, said = dev("try", "--keys", "super+t,super+shift+n", "-o", str(out))
    check("both shortcuts open their window, one by a script of the home",
          code == 0 and "super+t: opened own.terminal\n" in said and "super+shift+n: opened own.notes" in said and "bound" not in said, said)
    check("and it says what the keys did before", "SUPER, T was: next mode. Now: terminal\n" in said and "SUPER SHIFT, N was: bring back" in said, said)
    check("there is a picture, and the person's file is as it was", (out / "try.png").exists() and own.read_text() == was, said)

    own.write_text(was + f"bindd = SUPER SHIFT, T, two things, exec, {WINDOW} own.second\nwindowrule = nonsense 1, class:x\n")
    code, said = dev("try", "--keys", "super+shift+t,Escape,super+f7", "-o", str(out))
    check("a line that Hyprland can't read is named", code == 1 and "~/.config/hypr/local.conf, line 7: " in said, said)
    check("so is a key that does two things, with its cure", "SUPER SHIFT, T is bound 2 times" in said and "unbind = SUPER SHIFT, T," in said, said)
    check("and a program that isn't there", "There's no program no-such-program here" in said, said)

    (work / "probe.py").write_text("import sys\nfrom _rig import OUT, Session\ns = Session()\ns.open('super+shift+t')\n"
                                   "(OUT / 'card').write_text(s.card()['name'])\nprint('said', sys.argv[1])\nsys.exit(3)\n")
    code, said = dev("box", "-o", str(out), "probe.py", "this")
    check("a script from anywhere uses the session, and its code, its words and its files come back",
          code == 3 and said == "said this\n" and (out / "card").exists(), said)
    code, said = dev("box", "-o", str(out), 'ls; digitalis status > "$OUT/status.json"')
    check("so do a shell line's", code == 0 and said == "probe.py\n" and (out / "status.json").stat().st_size > 100, said)

    code, said = dev("shot", "bar", "--widths", "2560,1366", "-o", str(out))
    check("the bar at two widths, with what is left at each", code == 0 and "2560 px: CLAUDE LLM CPU" in said and "Nothing has given way" in said
          and "1366 px: " in said and "Gone: KBD, BRT, LLM" in said and Image.open(out / "bar-sodium-1366.png").width == 1366, said)
    code, said = dev("shot", "bar", "--hover", "TEMP", "--mode", "neon", "-o", str(out))
    check("a panel under the pointer", code == 0 and "TEMP opens a panel." in said and Image.open(out / "bar-temp-neon.png").height > 300, said)
    code, said = dev("shot", "power", "notify:critical", "--keys", "reboot,Return", "-o", str(out))
    check("the power menu's question, and a notification on the whole screen",
          code == 0 and Image.open(out / "power-reboot-sodium.png").height < 300 and Image.open(out / "notify-critical-sodium.png").size == (1920, 1080), said)

    for mode, moment in (("sodium", "3"), ("neon", "3"), ("neon", "20")):
        code, said = dev("shot", "scene:rain+rings", "--set", "rings.react=1", "--mode", mode, "--time", moment, "--screen", "640x400", "-o", str(out))
        check(f"a scene at {moment} s in {mode}, without a display", code == 0 and "Traceback" not in said, said)
        (out / f"scene-rain+rings-{mode}.png").rename(out / f"{mode}-{moment}.png")
    pictures = {(out / f"{name}.png").read_bytes() for name in ("sodium-3", "neon-3", "neon-20")}
    check("each is another picture", len(pictures) == 3)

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
    own.write_text(f"input:kb_layout = ch\nbindd = SUPER, F7, two, exec, {WINDOW} own.one & sleep 0.9; {WINDOW} own.two\n"
                   f"bindd = SUPER, F8, documents, exec, test -d ~/Dokumente && {WINDOW} own.docs\n")
    code, said = dev("try", "--keys", "super+f7,super+f8,super+Page_Up,super+slash", "-o", str(out))
    check("a reading without its command or a word is a mistake", code == 1 and "GONE shows nothing: sh" in said and "MUTE shows nothing: its command printed" in said, said)
    check("both windows of a key are named", "super+f7: opened own.one; opened own.two\n" in said, said)
    check("a folder of the person's is there", "super+f8: opened own.docs\n" in said, said)
    check("a key by its other name is the shortcut", "super+Page_Up: went to workspace" in said, said)
    check("and one that the layout can't type is named", "super+slash: nothing: the layout ch can't type that key" in said, said)
    code, said = dev("shot", "scene:rain", "--time", "1,9", "--mode", "sodium,lagoon", "--screen", "640x400", "-o", str(out))
    check("two modes at two moments are one sheet", code == 0 and Image.open(out / "scene-rain-sheet.png").size == (1280, 800), said)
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
print(f"{len(failed)} failed" if failed else "all ok")
sys.exit(1 if failed else 0)
