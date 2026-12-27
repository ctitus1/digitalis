# long, covers: tools/dev tests/session/ widgets/wall/headless.py docs/reference/files.md
"""`tools/dev` in a home of its own. It tries a person's shortcuts, runs a script in the sealed session and compares pictures.

Its pictures need a pointer, a second card, a width or a moment.
"""
import re

from _dev import WINDOW, check, dev, done, home, out, own, work
from PIL import Image

(home / "bin").mkdir()
(home / "bin/notes.sh").write_text(f"#!/bin/sh\nexec {WINDOW} own.notes\n")
(home / "bin/notes.sh").chmod(0o755)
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
code, said = dev("box", "--screen", "1366x768", "--x11", "--lang", "de_DE.UTF-8", "-o", str(out),
                 'ls; digitalis status > "$OUT/status.json"; hyprctl reload; sleep 0.5; hyprctl monitors | grep 1366x768; echo $DISPLAY; date -d 2026-12-26 +%A')
check("so do a shell line's", code == 0 and said.startswith("probe.py\n") and (out / "status.json").stat().st_size > 100, said)
check("a small screen outlives a reload, X11 programs can start, and the language is German", "1366x768@60" in said and "\n:0\n" in said and "Samstag" in said, said)

code, said = dev("shot", "bar", "--widths", "2560,1366", "-o", str(out))
check("the bar at two widths, with what is left at each", code == 0 and "2560 px: CLAUDE LLM CPU" in said and "Nothing has given way" in said
      and "1366 px: " in said and "Gone: KBD, BRT, LLM" in said and Image.open(out / "bar-sodium-1366.png").width == 1366, said)
code, said = dev("shot", "bar", "--hover", "TEMP", "--mode", "neon", "-o", str(out))
check("a panel under the pointer", code == 0 and "TEMP opens a panel." in said and Image.open(out / "bar-temp-neon.png").height > 300, said)
code, said = dev("shot", "power", "notify:critical", "--keys", "reboot,Return", "-o", str(out))
check("the power menu's question, and a notification on the whole screen",
      code == 0 and Image.open(out / "power-reboot-sodium.png").height < 300 and Image.open(out / "notify-critical-sodium.png").size == (1920, 1080), said)

code, said = dev("shot", "scene:rain+rings", "--set", "rings.react=1", "--mode", "sodium,neon", "--time", "3,20", "--screen", "640x400", "-o", str(out))
sheet = Image.open(out / "scene-rain+rings-sheet.png") if code == 0 else Image.new("RGB", (1, 1))
check("a scene in two modes at two moments is one sheet", sheet.size == (1280, 800) and "Traceback" not in said, said)
check("each is another picture", len({sheet.crop((x, y, x + 640, y + 400)).tobytes() for x in (0, 640) for y in (0, 400)}) == 4)
code, said = dev("shot", "menu", "--against", "HEAD", "--screen", "1366x768", "-o", str(out))
check("a picture is compared with a branch's", code == 0 and re.search(r"menu-sodium.png: (the same as in|.* differs from) HEAD", said), said)
done()
