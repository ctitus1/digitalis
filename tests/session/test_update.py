# long, covers: lib/digitalis/update.py tools/dev install/link.sh
"""`digitalis update` in the desktop that it changes: the files change under it, and what runs the old ones starts again.

The checkout is a copy with a new version waiting for it. The installer's part for the packages is a stand-in.
"""
import shutil
import subprocess
from pathlib import Path

from _rig import Session, check, done, enter, running, until

enter(__file__, 170)
HOME, ro = Path.home(), Path.home() / "digitalis"
tree, new, up = HOME / "copy", HOME / "new", HOME / "up.git"
HUD, BINDS = "widgets/hud/hud.py", "config/hypr/binds.conf"


def git(at: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(at), "-c", "user.name=x", "-c", "user.email=x@x", "-c", "init.defaultBranch=main", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


shutil.copytree(ro, tree, symlinks=True, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", "docs", "assets"))
(tree / "install/install.sh").write_text('#!/bin/sh\nexec "$(dirname "$0")/link.sh"\n')
(tree / "CHANGELOG.md").write_text("# Changelog\n")
git(HOME, "init", "-q", str(tree))
git(tree, "add", "-A")
git(tree, "commit", "-qm", "one")
git(HOME, "clone", "-q", "--bare", str(tree), str(up))
git(tree, "remote", "add", "origin", str(up))
git(HOME, "clone", "-q", str(up), str(new))
for link in [HOME / ".local/bin/digitalis", *(HOME / ".config/hypr").iterdir()]:       # the desktop runs from the copy
    if link.is_symlink() and link.readlink().is_relative_to(ro):
        to = tree / link.readlink().relative_to(ro)
        link.unlink()
        link.symlink_to(to)

s = Session()
env = {k: v for k, v in s.env().items() if k != "DIGITALIS_REPO"}
missing = s.up()
check(f"the desktop is up (missing: {missing})", not missing)


def update(*args: str) -> tuple[int, str]:
    r = subprocess.run([str(HOME / ".local/bin/digitalis"), "update", *args], env=env, capture_output=True, text=True, timeout=140)
    return r.returncode, r.stdout + r.stderr


def release(**changes: tuple[str, str, str]) -> None:
    for file, old, text in changes.values():
        was = (new / file).read_text()
        assert old in was, (file, old)
        (new / file).write_text(was.replace(old, text, 1))
    git(new, "commit", "-qam", "new")
    git(new, "push", "-q", "origin", "HEAD:main")


said_by = lambda: {b["description"] for b in s.json("binds")}
hud = lambda: running("hud.py")
before = hud()
release(hud=(HUD, '"""', '"""New. '), binds=(BINDS, "bindd = $mod, B, web browser,", "bindd = $mod, B, the new words,"))
(tree / BINDS).write_text((tree / BINDS).read_text() + "bindd = $mod CTRL, F9, an edit of mine, exec, true\n")
code, out = update()
check("it goes through", code == 0) or print(out)
check("the console starts again with the new code", until(lambda: hud() and hud() != before, 8)) or print(out)
check("Hyprland has the new shortcut, and the edited one", until(lambda: {"the new words", "an edit of mine"} <= said_by(), 5)) or print(out)
check("there's no need to log out", "no need to log out" in out) or print(out)
missing = s.up()
check(f"nothing is missing afterwards: {missing}", not missing)

release(session=("lib/digitalis/session.py", '"""', '"""New. '))
code, out = update()
check("what starts with the session asks for a new login", code == 0 and "Log out and in again" in out) or print(out)
check(f"no trouble in the logs: {s.troubles()}", not s.troubles())
done()
