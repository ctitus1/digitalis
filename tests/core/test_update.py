"""`digitalis update` on made-up checkouts: what goes through, what stops it, and that nothing of the user's is lost."""
from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys

from _sandbox import digitalis, run, sandbox

root = sandbox()
(root / "bin/git").symlink_to("/usr/bin/git")
os.environ |= {"GIT_CONFIG_GLOBAL": str(root / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1"}
(root / "gitconfig").write_text("[init]\n  defaultBranch = main\n[advice]\n  detachedHead = false\n")
dg = digitalis()
update = __import__("digitalis.update").update
real_lacking = update.lacking
update.single_instance = lambda _name: True
FILES = {"config/hypr/binds.conf": "".join(f"bind {n}\n" for n in range(1, 21)), "templates/mako": "anchor=top-right\n", "lib/a.py": "a = 1\n", "gone.txt": "old\n",
         "install/packages.txt": "\n[core]\nhyprland\n", "bin/dg": "", "CHANGELOG.md": "# Changelog\n\n## [Unreleased]\n\n## [0.2.1] - 2026-12-24\n\n### Fixed\n\n- An old thing.\n",
         "install/install.sh": f'#!/bin/sh\necho "$*" >> {root}/installed\n[ ! -e {root}/broken ]\n'}
NEWS = "# Changelog\n\n## [0.3.0] - 2027-01-01\n\n### Added\n\n- **A key** for `x`, see\n  [this](a.md). It does more.\n\n## [0.2.1] - 2026-12-24\n\n### Fixed\n\n- An old thing.\n"
count = 0


def g(tree, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(tree), "-c", "user.name=x", "-c", "user.email=x@x", *args], capture_output=True, text=True)
    assert not r.returncode, (args, r.stderr)
    return r.stdout.strip()


def write(tree, files: dict) -> None:
    for name, text in files.items():
        (tree / name).parent.mkdir(parents=True, exist_ok=True)
        (tree / name).write_text(text)
    (tree / "install/install.sh").chmod(0o755)


def pair(new: dict | None = None):
    """A new version somewhere, and a checkout one commit behind it that the desktop runs from."""
    global count
    count += 1
    up, tree = root / f"up{count}", root / f"tree{count}"
    up.mkdir()
    g(up, "init", "-q")
    write(up, FILES)
    g(up, "add", "-A")
    g(up, "commit", "-qm", "one")
    g(root, "clone", "-q", str(up), str(tree))
    if new is not None:
        write(up, {"CHANGELOG.md": NEWS, **new})
        (up / "gone.txt").unlink()
        g(up, "add", "-A")
        g(up, "commit", "-qm", "two")
    link = dg.HOME / ".local/bin/digitalis"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    link.symlink_to(tree / "bin/dg")
    (root / "installed").unlink(missing_ok=True)
    return up, tree


def go(*args: str, lacking=(), terminal: bool = True, sudo: bool = True) -> tuple[int, str]:
    update.lacking, update.can_ask, update.may_install = lambda _text: list(lacking), lambda: terminal, lambda: sudo
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            update.cmd_update(list(args))
        except dg.Fail as e:
            print(e)
            return e.status, out.getvalue()
        except SystemExit as e:
            return e.code, out.getvalue()
    return 0, out.getvalue()


def state(tree) -> tuple:
    """All that a stopped update must leave alone."""
    files = {str(f.relative_to(tree)): f.read_bytes() for f in tree.rglob("*") if f.is_file() and ".git" not in f.parts}
    return files, g(tree, "rev-parse", "HEAD"), g(tree, "status", "--porcelain"), g(tree, "branch"), g(tree, "stash", "list"), (tree / ".git/digitalis-update").exists()


installs = lambda: (root / "installed").read_text().splitlines() if (root / "installed").exists() else []
swap = lambda n, text: FILES["config/hypr/binds.conf"].replace(f"bind {n}\n", text)


def test_nothing_new() -> None:
    _up, tree = pair()
    was = state(tree)
    code, said = go()
    assert code == 0 and said.startswith("Digitalis is up to date: 0.2.1 · ") and state(tree) == was and not installs(), said


def test_the_plain_way() -> None:
    up, tree = pair({"lib/a.py": "a = 2\n", "lib/b.py": "b\n"})
    was = state(tree)
    code, said = go("--check")
    assert code == 0 and "Digitalis 0.2.1 to 0.3.0, 1 commit. This is only a look" in said and state(tree) == was and not installs(), said
    code, said = go()
    assert code == 0 and "  Added\n    A key for x, see this.\n" in said and "old thing" not in said, said
    assert g(tree, "rev-parse", "HEAD") == g(up, "rev-parse", "HEAD") and not g(tree, "status", "--porcelain") and not (tree / "gone.txt").exists()
    assert installs() == ["--update"] and said.endswith("so there was nothing to restart.\n") and g(tree, "branch") == "* main", said
    g(tree, "switch", "--detach", "main@{1}")            # the way back in docs/guides/troubleshooting.md
    assert state(tree)[0] == was[0] and g(tree, "rev-parse", "HEAD") == was[1]


def test_edits_are_carried_over() -> None:
    _up, tree = pair({"config/hypr/binds.conf": swap(2, "bind two\n")})
    write(tree, {"config/hypr/binds.conf": swap(18, "bind mine\n"), "templates/mako": "anchor=bottom-right\n", "notes.txt": "mine\n"})
    g(tree, "add", "templates/mako")                     # staged or not
    code, said = go("--check")
    assert code == 0 and "They would keep your changes." in said and "your own lines go in ~/.config/hypr/local.conf" in said, said
    code, said = go()
    text = (tree / "config/hypr/binds.conf").read_text()
    assert code == 0 and "bind two\n" in text and "bind mine\n" in text and (tree / "templates/mako").read_text() == "anchor=bottom-right\n", said
    assert (tree / "notes.txt").read_text() == "mine\n" and not g(tree, "stash", "list")
    kept = next(b.strip() for b in g(tree, "branch").splitlines() if "my-changes-" in b)
    assert kept in said and g(tree, "show", f"{kept}:config/hypr/binds.conf") + "\n" == swap(18, "bind mine\n")


def test_a_conflict_changes_nothing() -> None:
    _up, tree = pair({"config/hypr/binds.conf": swap(5, "bind five\n"), "lib/a.py": "a = 2\n"})
    write(tree, {"config/hypr/binds.conf": swap(5, "bind mine\n"), "templates/mako": "mine\n"})
    was = state(tree)
    for args in ((), ("--check",)):
        code, said = go(*args)
        assert code == 1 and "Nothing changed" in said and "config/hypr/binds.conf   your own lines go in ~/.config/hypr/local.conf" in said and "templates/mako" not in said, said
        assert "digitalis update --set-aside" in said and state(tree) == was and not installs(), said
    code, said = go("--set-aside")
    kept = next(b.strip() for b in g(tree, "branch").splitlines() if "my-changes-" in b)
    assert code == 0 and (tree / "config/hypr/binds.conf").read_text() == swap(5, "bind five\n") and not g(tree, "status", "--porcelain") and kept in said, said
    assert g(tree, "show", f"{kept}:templates/mako") == "mine" and "bind mine" in g(tree, "show", f"{kept}:config/hypr/binds.conf")


def test_set_aside_says_where_it_belongs() -> None:
    old = "$mod = SUPER\nbindd = $mod, Return, terminal, exec, $term\nbindd = $mod, T, next mode, exec, x\nbindd = $mod, E, files, exec, y\n"
    real = FILES["config/hypr/binds.conf"]
    FILES["config/hypr/binds.conf"] = old
    try:
        _up, tree = pair({"config/hypr/binds.conf": old.replace("exec, $term", "exec, $term --new")})
    finally:
        FILES["config/hypr/binds.conf"] = real
    write(tree, {"config/hypr/binds.conf": old.replace("terminal, exec, $term", "my terminal, exec,  kitty").replace("bindd = $mod, E, files, exec, y\n", ""), "lib/a.py": "a = 5\n"})
    want = "    unbind = SUPER, Return\n    bindd = SUPER, Return, my terminal, exec, kitty\n    unbind = SUPER, E\n"
    code, said = go()
    assert code == 1 and want.replace("    ", "      ") in said and "next mode" not in said and said.index("tools/dev try") < said.index("--set-aside"), said
    code, said = go("--set-aside")
    end = said.partition("out of the way")[2]
    assert code == 0 and want in end and "config/hypr/binds.conf   your own lines go in ~/.config/hypr/local.conf" in end and "lib/a.py" in end, said


def test_commits_of_ones_own() -> None:
    up, tree = pair({"lib/a.py": "a = 2\n"})
    write(tree, {"templates/mako": "mine\n"})
    g(tree, "commit", "-qam", "mine")
    mine = g(tree, "rev-parse", "HEAD")
    write(tree, {"config/hypr/binds.conf": swap(9, "bind nine\n")})      # and an edit on top
    code, said = go()                                                    # without a name in Git's settings
    assert code == 0 and "Your own 1 commit is merged with it." in said, said
    assert g(tree, "log", "-1", "--format=%P").split() == [mine, g(up, "rev-parse", "HEAD")]
    assert (tree / "templates/mako").read_text() == "mine\n" and (tree / "lib/a.py").read_text() == "a = 2\n" and "bind nine" in (tree / "config/hypr/binds.conf").read_text()
    assert g(tree, "status", "--porcelain").strip() == "M config/hypr/binds.conf"
    code, said = go()
    assert code == 0 and "It has 2 commits of your own." in said, said


def test_commits_that_clash() -> None:
    up, tree = pair({"lib/a.py": "a = 2\n"})
    write(tree, {"lib/a.py": "a = 3\n"})
    g(tree, "commit", "-qam", "mine")
    mine, was = g(tree, "rev-parse", "HEAD"), state(tree)
    code, said = go()
    assert code == 1 and "lib/a.py" in said and state(tree) == was, said
    code, said = go("--set-aside")
    kept = next(b.strip() for b in g(tree, "branch").splitlines() if "my-changes-" in b)
    assert code == 0 and g(tree, "rev-parse", "HEAD") == g(up, "rev-parse", "HEAD") and g(tree, "rev-parse", kept) == mine, said


def test_a_file_in_the_way() -> None:
    _up, tree = pair({"lib/new.py": "theirs\n"})
    write(tree, {"lib/new.py": "mine\n"})
    was = state(tree)
    for args in ((), ("--set-aside",)):
        code, said = go(*args)
        assert code == 1 and "lib/new.py" in said and state(tree) == was, said


def test_no_way_to_go_on() -> None:
    up, tree = pair({"lib/a.py": "a = 2\n"})
    was = state(tree)
    up.rename(root / "away")
    code, said = go()
    assert code == 1 and "can't be reached. Nothing changed." in said and state(tree) == was, said
    (root / "away").rename(up)
    code, said = go(lacking=["newthing"], terminal=False)
    assert code == 1 and "newthing" in said and "in a terminal" in said and state(tree) == was, said
    code, said = go(lacking=["newthing"], sudo=False)
    assert code == 1 and "administers" in said and "apt install --no-install-recommends newthing" in said and state(tree) == was, said
    g(tree, "switch", "-qc", "work")
    code, said = go()
    assert code == 1 and "on the branch work" in said and "switch main" in said and not installs(), said
    g(tree, "switch", "-q", "--detach", "main")
    code, said = go()
    assert code == 1 and "not on a branch" in said, said
    g(tree, "switch", "-q", "main")
    (tree / ".git/MERGE_HEAD").write_text(was[1] + "\n")
    code, said = go()
    assert code == 1 and "A merge is under way" in said, said
    (tree / ".git/MERGE_HEAD").unlink()
    g(tree, "remote", "remove", "origin")
    code, said = go()
    assert code == 1 and "remote add origin" in said, said
    (tree / ".git").rename(root / "nogit")
    code, said = go()
    assert code == 1 and "isn't a Git checkout" in said, said


def test_an_address_with_a_password_stays_out_of_the_words() -> None:
    _up, tree = pair()
    g(tree, "remote", "set-url", "origin", "https://me:secret@localhost:1/x")
    code, said = go()
    assert code == 1 and "secret" not in said and "localhost" in said, said


def test_an_installer_that_stops() -> None:
    """The next update goes on with it, also with nothing new."""
    _up, tree = pair({"lib/a.py": "a = 2\n"})
    (root / "broken").touch()
    code, said = go()
    assert code == 1 and "didn't finish" in said and (tree / "lib/a.py").read_text() == "a = 2\n", said
    assert "isn't finished" in go("--check")[1] and len(installs()) == 1
    (root / "broken").unlink()
    code, said = go()
    assert code == 0 and "Going on with it" in said and len(installs()) == 2, said
    assert "isn't finished" not in go()[1] and len(installs()) == 2


def test_a_mark_that_a_power_cut_emptied() -> None:
    for left in ("", "\0" * 41):
        _up, tree = pair({"lib/a.py": "a = 2\n"})
        (tree / ".git/digitalis-update").write_text(left)
        code, said = go()
        assert code == 0 and len(installs()) == 1 and not (tree / ".git/digitalis-update").exists(), said


def test_an_edit_made_meanwhile() -> None:
    """Someone saves a file after the plan was made: nothing is written over."""
    _up, tree = pair({"lib/a.py": "a = 2\n", "templates/mako": "theirs\n"})
    real, was = update.keep, []

    def late(p) -> str:
        name = real(p)
        write(tree, {"templates/mako": "just now\n"})
        return name
    write(tree, {"config/hypr/binds.conf": swap(9, "bind nine\n")})
    update.keep = late
    try:
        code, said = go()
    finally:
        update.keep = real
    assert code == 1 and "Run this again" in said and (tree / "templates/mako").read_text() == "just now\n", (said, was)
    assert (tree / "lib/a.py").read_text() == "a = 1\n" and g(tree, "branch") == "* main" and not (tree / ".git/digitalis-update").exists() and not installs()


def test_the_words_it_takes() -> None:
    assert go("--hard")[0] == 2 and go("--check", "--set-aside")[0] == 2


assert real_lacking and sys.modules["digitalis.update"] is update
run(dict(globals()))
