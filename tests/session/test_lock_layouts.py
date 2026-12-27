# long, covers: widgets/lock/ widgets/common/which_layout.py
"""A password on a keyboard with several layouts: dead keys count, and the wrong layout can be left.

PAM writes down what it gets.
"""
import subprocess

from _rig import SAY, Keyboard, Pointer, Session, check, done, enter, said, script, until

enter(__file__)
script(SAY / "pam-check", "#!/bin/bash\nIFS= read -r p\necho \"[$p]\" >> /run/box/pam\n[ \"$p\" = café ]\n")
s = Session()
s.keys = keys = Keyboard("de,il")
pointer = Pointer()
named = lambda: s.json("devices")["keyboards"][-1]["active_keymap"]


def enter_it(*pressed: str) -> str:
    before = len(said("pam"))
    for key in (*pressed, "Return"):
        keys.press(key)
    until(lambda: said("pam")[before:].endswith("]\n"))
    return said("pam")[before:].strip()


check("it locks", s.lock())
s.ask("switchxkblayout all 1")
check("in Hebrew the keys type Hebrew", named() == "Hebrew" and enter_it("c", "a", "f") == "[בשכ]")
# The name stands under the field. Look for it down the middle of the panel, which is as wide on every screen.
m = s.json("monitors")[0]
x, middle = m["width"] / m["scale"] / 2, m["height"] / m["scale"] / 2


def click_name() -> bool:
    for y in range(20, 140, 12):
        pointer.click(x, middle + y)
        if until(lambda: named() == "German", 0.3):
            return True
    return False




def picture() -> bytes:
    return subprocess.run(["grim", "-g", f"0,100 {int(x) - 250}x600", "-t", "ppm", "-"], capture_output=True).stdout


a = picture()
check("the rain falls", a and until(lambda: picture() != a, 2))
check("a click on the layout's name changes it", click_name())
check("´ and e make é, and that opens it", enter_it("c", "a", "f", "=", "e") == "[café]" and until(lambda: not s.locked()))
subprocess.run(["gsettings", "set", "org.gnome.desktop.interface", "enable-animations", "false"])
check("it locks again", s.lock())
still = lambda: (a := picture()) and until(lambda: picture() != a, 1) is False
check("without animations the rain stands still", until(still, 4))
check(f"no trouble in the logs ({s.troubles()})", not s.troubles())
done()
