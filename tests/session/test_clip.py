# long, covers: widgets/clip/ config/hypr/hyprland.conf
"""What goes into the clipboard history, and what stays on the clipboard when its program ends."""
import json
import subprocess
import sys
from pathlib import Path

from _rig import Session, check, done, enter, until

enter(__file__)
s = Session()
SECRET = {"x-kde-passwordManagerHint": "secret"}
SEEN = Path("/run/box/seen")
SEEN.touch()
subprocess.Popen(["wl-paste", "--watch", "sh", "-c", f"echo >> {SEEN}"])


class Copier:
    """_copier.py in a window that has the focus."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.p = subprocess.Popen([sys.executable, str(Path(__file__).with_name("_copier.py")), name], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True, bufsize=1)
        until(lambda: s.json("activewindow").get("class") == name, 10)

    def copy(self, **offers: str) -> None:
        """Return once every program that watches the clipboard knows of it."""
        was = SEEN.stat().st_size
        self.p.stdin.write(json.dumps(offers) + "\n")
        self.p.stdout.readline()
        until(lambda: SEEN.stat().st_size > was, 5)

    def close(self) -> None:
        s.do("killactive")
        self.p.wait(5)


def history() -> list[str]:
    said = subprocess.run(["cliphist", "list"], capture_output=True, text=True).stdout
    return [line.partition("\t")[2] for line in said.splitlines()]


a = Copier("box.first")
a.copy(**{"text/plain": "one"})
check("a copy goes into the history", until(lambda: history() == ["one"], 5))
a.copy(**{"text/plain": "hunter2", **SECRET})
a.copy(**{"image/png": "9", **SECRET})
a.copy(**{"image/png": "8"})
check("a picture too", until(lambda: "png 8x8" in " ".join(history()), 5))
a.copy(**{"text/plain": "two"})
check("but nothing that is marked as secret, neither text nor a picture", until(lambda: history()[:1] == ["two"], 5) and not {"hunter2", "9x9"} & set(" ".join(history()).split()))
a.close()
b = Copier("box.second")
pasted = lambda: subprocess.run(["wl-paste", "-n"], capture_output=True, text=True).stdout
check("its program has ended: the copy is still there to paste", until(lambda: pasted() == "two", 8))
b.copy(**{"text/plain": "hunter3", **SECRET})
b.copy(**{"text/plain": "three"})
until(lambda: history()[:1] == ["three"], 5)
b.copy(**{"text/plain": "two"})
check("what was given back and is copied anew is the newest entry", until(lambda: history()[:1] == ["two"], 5))
b.copy()
check("a program that empties the clipboard and runs on: it stays empty", not until(pasted, 1))
b.copy(**{"text/plain": "hunter4", **SECRET})
b.close()
check("a secret goes with its program, and nothing older comes in its place", not until(pasted, 1))
c = Copier("box.third")
c.copy(**{"image/png": "7"})
until(lambda: "7x7" in " ".join(history()), 5)
c.close()
kinds = lambda: subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True).stdout.split()
check("a picture stays a picture", until(lambda: kinds() == ["image/png"], 8))
done()
