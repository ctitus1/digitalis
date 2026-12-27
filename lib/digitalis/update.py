"""Get the newest version of Digitalis into the checkout and install it (`digitalis update`).

Git works out the result beside the checkout first: the user's own commits and edits merged with what
is new. Only if that is whole do the files change, all in one step. A running desktop sees each file
once, and a conflict or a lost network leaves everything as it was.
"""
from __future__ import annotations

import grp
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path
from typing import NamedTuple

from .base import Fail, usage
from .checkout import Edit, checkout, edits, git, named, own_place, version
from .doctor import lacking, short
from .hypr import hyprctl, in_hyprland
from .lock import session_locked
from .proc import single_instance
from .session import and_list

from common import binds

# Every module that is still needed after the files have changed is imported above: a later import
# would read the new version's.

HOME_OF_ALL = "https://github.com/ctitus1/digitalis"
FETCH_S = 300
MOST_NEWS = 12          # lines of the changelog to print
# A change in these reaches the desktop only with the next login: what Hyprland starts, and with
# which environment.
AT_LOGIN = ("config/hypr/hyprland.conf", "config/systemd/", "config/xdg-desktop-portal/", "templates/hypr-env.conf",
            "lib/digitalis/session.py", "lib/digitalis/services.py", "lib/digitalis/gpu.py", "widgets/kbd/")
BINDS = "config/hypr/binds.conf"
COLOURS = ("templates/", "palette/")
BOOT = ("boot/", "install/boot.sh")
UNDER_WAY = {"MERGE_HEAD": "merge", "rebase-merge": "rebase", "rebase-apply": "rebase", "CHERRY_PICK_HEAD": "cherry-pick",
             "REVERT_HEAD": "revert", "BISECT_LOG": "bisect"}


class Plan(NamedTuple):
    """What an update would do. Nothing of it has happened."""
    tree: Path
    branch: str
    head: str           # the commit now
    new: str            # the newest version
    ahead: int          # commits of the user's own
    behind: int         # new ones
    edited: list[Edit]
    saved: str          # a commit with the user's edits on top of head, or ""
    commit: str         # head and the new version together, or ""
    files: str          # the tree the checkout will have, or ""
    clash: list[str]    # changed on both sides
    blocked: list[str]  # files that Git doesn't know, where new ones go


def ask(tree: Path, *args: str, env: dict | None = None) -> str:
    """Return what git says, or raise Fail with its complaint."""
    done = git(tree, *args, env=env)
    if done.returncode:
        raise Fail(f"Git couldn't do its part, so the update stopped.\n  git {' '.join(args[:2])}: {last_line(done.stderr)}")
    return done.stdout.strip("\n")


def last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return next((ln for ln in lines if ln.startswith(("fatal:", "error:"))), lines[-1] if lines else "it gave no reason").removeprefix("fatal: ").removeprefix("error: ")


def names(text: str) -> list[str]:
    return [f for f in text.split("\0") if f]


# ── where the update comes from
def source(tree: Path) -> tuple[str, str, str]:
    """Return (branch, remote, the remote's branch as a ref). Raise Fail if there is no way to tell."""
    at = short(tree)
    if not shutil.which("git"):
        raise Fail("Git isn't installed.\n  sudo apt install git")
    if git(tree, "rev-parse", "--git-dir").returncode or Path(ask(tree, "rev-parse", "--show-toplevel")).resolve() != tree.resolve():
        raise Fail(f"{at} isn't a Git checkout, so there's nothing to compare it with.\n"
                   f"  Move it away, then: git clone {HOME_OF_ALL} {at} && {at}/install/install.sh")
    folder = git_dir(tree)
    if doing := next((word for file, word in UNDER_WAY.items() if (folder / file).exists()), ""):
        raise Fail(f"A {doing} is under way in {at}. Finish it or call it off first.\n  git -C {at} status")
    remotes = ask(tree, "remote").split()
    branch = git(tree, "symbolic-ref", "--quiet", "--short", "HEAD").stdout.strip()
    follows = lambda name: git(tree, "config", "--get", f"branch.{branch}.{name}").stdout.strip()
    if not remotes:
        raise Fail(f"{at} doesn't know where new versions come from.\n"
                   f"  git -C {at} remote add origin {HOME_OF_ALL}\n  Then run this again.")
    remote = follows("remote") if branch and follows("remote") in remotes else "origin" if "origin" in remotes else remotes[0]
    main = git(tree, "symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD").stdout.strip().removeprefix(f"{remote}/") or "main"
    if not branch:
        raise Fail(f"{at} stands on one version, not on a branch, so it stays there.\n"
                   f"  git -C {at} switch {main}\n  Then run this again.")
    merge = follows("merge")
    if merge and follows("remote") == remote:
        return branch, remote, f"refs/remotes/{remote}/{merge.removeprefix('refs/heads/')}"
    if branch == main:
        return branch, remote, f"refs/remotes/{remote}/{main}"
    raise Fail(f"{at} is on the branch {branch}, which doesn't follow a version of Digitalis. Nothing changed.\n"
               f"  git -C {at} switch {main}   goes back to the usual one, and leaves {branch} as it is\n"
               f"  git -C {at} branch --set-upstream-to={remote}/{main}   has updates come to {branch}\n  Then run this again.")


def git_dir(tree: Path) -> Path:
    return Path(ask(tree, "rev-parse", "--absolute-git-dir"))


def fetch(tree: Path, remote: str, ref: str) -> None:
    """Get what is new from the remote. This changes no file and no branch of the user's."""
    where = ask(tree, "remote", "get-url", remote)
    branch = ref.removeprefix(f"refs/remotes/{remote}/")
    try:
        done = git(tree, "fetch", "--quiet", "--no-tags", remote, f"+refs/heads/{branch}:{ref}", timeout=FETCH_S)
        if not done.returncode and git(tree, "merge-base", "HEAD", ref).returncode and (git_dir(tree) / "shallow").exists():
            done = git(tree, "fetch", "--quiet", "--no-tags", "--unshallow", remote, timeout=FETCH_S)
        why = last_line(done.stderr) if done.returncode else ""
    except subprocess.TimeoutExpired:
        why = f"no answer in {FETCH_S // 60} minutes"
    if why:
        # An address can have a password in it.
        raise Fail(f"The newest version can't be reached. Nothing changed.\n  {re.sub(r'//[^/@ ]*@', '//', f'{where}: {why}')}")


# ── working it out
def identity(tree: Path) -> dict:
    """Return a name for the commits made here, for someone whose Git has none."""
    if git(tree, "config", "--get", "user.email").stdout.strip() and git(tree, "config", "--get", "user.name").stdout.strip():
        return {}
    return {f"GIT_{who}_{what}": value for who in ("AUTHOR", "COMMITTER") for what, value in (("NAME", "digitalis update"), ("EMAIL", "digitalis@localhost"))}


def merged(tree: Path, base: str, ours: str, theirs: str) -> tuple[str, list[str]]:
    """Merge two commits without a checkout. Return the tree, or "" and the files that clash."""
    done = git(tree, "merge-tree", "--write-tree", "--no-messages", "--name-only", "-z", f"--merge-base={base}", ours, theirs)
    if done.returncode not in (0, 1):
        raise Fail(f"Git couldn't merge the new version. Nothing changed.\n  {last_line(done.stderr)}")
    made, *clash = names(done.stdout)
    return ("", clash) if done.returncode else (made, [])


def work_out(tree: Path, branch: str, ref: str, aside: bool) -> Plan:
    """Return what the update would do. With `aside`, the user's changes stay out of it."""
    head, new = ask(tree, "rev-parse", "HEAD"), ask(tree, "rev-parse", ref)
    ahead, behind = map(int, ask(tree, "rev-list", "--left-right", "--count", f"{head}...{new}").split())
    edited = edits(tree)
    who = identity(tree)
    saved = ask(tree, "stash", "create", "digitalis update: edits", env=who) if edited else ""      # a commit, not an entry in the stash
    if edited and not saved:
        raise Fail(f"Git can't set the edits in {short(tree)} down. Nothing changed.\n  git -C {short(tree)} status")
    base = ask(tree, "merge-base", head, new) if behind else head
    commit, files, clash = (new, ask(tree, "rev-parse", f"{new}^{{tree}}"), []) if aside or not ahead else (head, "", [])
    if behind and ahead and not aside:
        files, clash = merged(tree, base, head, new)
        commit = ask(tree, "commit-tree", files, "-p", head, "-p", new, "-m", "Merge the newest Digitalis", env=who) if files else ""
    if behind and saved and not aside:
        # Look at both, so that one answer names every file.
        files, more = merged(tree, head, commit, saved) if commit else ("", merged(tree, base, new, saved)[1])
        clash = sorted({*clash, *more})
    blocked = []
    if files:
        added = names(ask(tree, "diff", "--name-only", "--no-renames", "--diff-filter=A", "-z", saved or head, files))
        blocked = [f for f in added if os.path.lexists(tree / f)]
    return Plan(tree, branch, head, new, ahead, behind, edited, saved, commit, files, clash, blocked)


def places(p: Plan, files: list[str]) -> list[str]:
    """Return where the user's changes in these files belong, and for shortcuts the lines to put there."""
    out = [f"  {ln}" for ln in named([Edit(f, own_place(f)) for f in files])]
    if BINDS in files:
        text = lambda commit: git(p.tree, "show", f"{commit}:{BINDS}").stdout
        if ready := binds.moved(text(ask(p.tree, "merge-base", p.head, p.new)), text(p.saved or p.head), text(p.new)):
            out += [f"  Your shortcuts, ready for {own_place(BINDS)}:", *(f"    {ln}" for ln in ready)]
    return out


def mine(p: Plan) -> list[str]:
    """Return the files that the user has changed, in edits and in commits."""
    return names(ask(p.tree, "diff", "--name-only", "--no-renames", "-z", ask(p.tree, "merge-base", p.head, p.new), p.saved or p.head))


def stopped(p: Plan) -> str:
    """Return why this can't go on, and the ways out, or ""."""
    at = short(p.tree)
    if p.blocked:
        return "\n".join([f"{'A file' if len(p.blocked) == 1 else 'Files'} of yours {'is' if len(p.blocked) == 1 else 'are'} where the new version has "
                          "one of its own. Nothing changed.", *(f"    {f}" for f in p.blocked), f"  Move {'it' if len(p.blocked) == 1 else 'them'} out of {at}, then run this again."])
    if not p.clash:
        return ""
    files = p.clash
    look = f"{p.new[:9]}...HEAD" if not p.edited else "HEAD"
    return "\n".join([f"You and the new version changed the same lines{' in ' + str(len(files)) + ' files' if len(files) > 1 else ''}. Nothing changed.",
                      *(f"  {ln}" for ln in places(p, files)), "  To see yours:",
                      f"    git -C {at} diff {look} -- FILE",
                      "  Put what you want to keep into your own file, if there is one for it. This tries it in a session apart:",
                      f"    {short(p.tree / 'tools/dev')} try", "  Then update without your changes. A branch keeps them:", "    digitalis update --set-aside"])


# ── what is new
def version_at(tree: Path, commit: str) -> str:
    return version(git(tree, "show", f"{commit}:CHANGELOG.md").stdout)


def bullets(text: str) -> list[tuple[str, str]]:
    """Return the changelog's entries as (heading, first sentence), without Markdown's marks."""
    found, heading, entry = [], "", None
    for ln in [*text.splitlines(), ""]:
        if entry is not None and re.match(r"  +[^ *-]", ln):
            entry += " " + ln.strip()
            continue
        if entry is not None:
            plain = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", entry).replace("**", "").replace("`", "")
            found.append((heading, re.split(r"(?<=[\w)”\"][.!?:]) (?=[A-Z*])", plain, maxsplit=1)[0]))
            entry = None
        if ln.startswith("- "):
            entry = ln[2:].strip()
        elif ln.startswith("### "):
            heading = ln[4:].strip()
    return found


def news(tree: Path, old: str, new: str) -> list[str]:
    """Return what the changelog has gained, in a few lines."""
    before, after = (bullets(git(tree, "show", f"{c}:CHANGELOG.md").stdout) for c in (old, new))
    known = {text for _heading, text in before}
    gained = [(heading, text) for heading, text in after if text not in known]
    # A few of each kind, when there are too many for all.
    kinds = list(dict.fromkeys(heading for heading, _text in gained))
    each = max(1, MOST_NEWS // len(kinds)) if kinds else 0
    out = []
    for kind in kinds:
        some = [text for heading, text in gained if heading == kind]
        shown = some if len(gained) <= MOST_NEWS else some[:each]
        out += [f"  {kind}", *(f"    {t if len(t) <= 110 else t[:109].rstrip() + '…'}" for t in shown)]
    if (left := len(gained) - sum(ln.startswith("    ") for ln in out)) > 0:
        out.append(f"  and {left} more, in {short(tree / 'CHANGELOG.md')}")
    return out


def about_edits(p: Plan) -> list[str]:
    """Return what to say of the files that the user has edited."""
    if not p.edited:
        return []
    return [f"You have edited {'a file' if len(p.edited) == 1 else f'{len(p.edited)} files'} of Digitalis itself:", *(f"  {ln}" for ln in named(p.edited)),
            *(["  A change in a file of your own can't stop an update."] if any(e.own for e in p.edited) else [])]


def commits(n: int) -> str:
    return f"{n} commit{'' if n == 1 else 's'}"


def step(p: Plan) -> str:
    """Return "Digitalis 0.2.1 to 0.3.0, 34 commits"."""
    old, new = version_at(p.tree, p.head), version_at(p.tree, p.new)
    return f"Digitalis {old} to {new}, {commits(p.behind)}" if old != new else f"Digitalis {new or p.new[:9]}, {commits(p.behind)} newer"


# ── doing it
def can_ask() -> bool:
    """Return whether sudo works here: without a password, or with a terminal to type it in."""
    with suppress(OSError, subprocess.TimeoutExpired):
        if subprocess.run(["sudo", "-n", "true"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10).returncode == 0:
            return True
    try:
        os.close(os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY))
        return True
    except OSError:
        return False


def may_install() -> bool:
    """Return whether this account may use sudo at all, as install/install.sh sees it."""
    try:
        if {"sudo", "admin", "wheel"} & {grp.getgrgid(g).gr_name for g in os.getgroups()}:
            return True
        return subprocess.run(["sudo", "-n", "-l"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10).returncode == 0
    except (OSError, KeyError, subprocess.TimeoutExpired):
        return True                              # the installer says it, if not


def keep(p: Plan) -> str:
    """Make a branch that holds the user's version, edits included. Return its name."""
    name = first = f"my-changes-{time.strftime('%Y-%m-%d')}"
    n = 1
    while git(p.tree, "show-ref", "--verify", "--quiet", f"refs/heads/{name}").returncode == 0:
        n += 1
        name = f"{first}-{n}"
    ask(p.tree, "branch", "--no-track", name, p.saved or p.head)
    return name


class Untouched(Fail):
    """The files couldn't be changed, and none was."""


def half(p: Plan, was: str) -> bool:
    """Return whether git wrote some of the new files before it stopped, as on a full disk."""
    for f in names(ask(p.tree, "diff", "--name-only", "--no-renames", "--diff-filter=AM", "-z", was, p.files)):
        blob = git(p.tree, "hash-object", "--", f).stdout.strip()
        if blob and blob == git(p.tree, "rev-parse", f"{p.files}:{f}").stdout.strip():
            return True
    return False


def put(p: Plan) -> None:
    """Change the checkout's files, its branch and its index to the plan's. Untouched changes nothing.

    Git compares every file with what the plan was made from before it writes the first, so an edit
    that was saved a moment ago stops it.
    """
    index = git_dir(p.tree) / "digitalis-update.index"
    beside = {"GIT_INDEX_FILE": str(index)}
    was = p.saved or p.head
    again = signal.signal(signal.SIGINT, signal.SIG_IGN)     # not between two files. Git inherits it
    try:
        ask(p.tree, "read-tree", was, env=beside)
        git(p.tree, "update-index", "-q", "--refresh", env=beside)
        done = git(p.tree, "read-tree", "-m", "-u", was, p.files, env=beside, timeout=None)
        if done.returncode:
            if half(p, was):
                raise Fail(f"A file in {short(p.tree)} couldn't be written, and others are new already.\n  {last_line(done.stderr)}\n"
                           f"  To go back to what you had: git -C {short(p.tree)} restore --source={was[:12]} -- .")
            raise Untouched(f"A file in {short(p.tree)} changed at this moment. Nothing else did. Run this again.\n  {last_line(done.stderr)}")
        ask(p.tree, "update-ref", "-m", "digitalis update", f"refs/heads/{p.branch}", p.commit, p.head)
        ask(p.tree, "read-tree", p.commit)
        git(p.tree, "update-index", "-q", "--refresh")
    finally:
        signal.signal(signal.SIGINT, again)
        for f in (index, index.with_name(index.name + ".lock")):
            f.unlink(missing_ok=True)


def begun(tree: Path, mark: Path, head: str) -> str:
    """Return the commit that an unfinished update started from, else head. A power cut can leave the mark empty or full of zeros."""
    old = mark.read_bytes().decode("ascii", "replace").strip() if mark.exists() else ""
    return old if re.fullmatch("[0-9a-f]{40,64}", old) and git(tree, "cat-file", "-e", f"{old}^{{commit}}").returncode == 0 else head


def finish(tree: Path, changed: list[str], mark: Path) -> None:
    """Run the new version's installer, load what changed, and say what is left to do."""
    env = {k: v for k, v in os.environ.items() if k != "DIGITALIS_REPO"}
    again = f"The new files are in {short(tree)}, but the installer didn't finish. To go on from there:\n  digitalis update"
    sys.stdout.flush()
    try:
        done = subprocess.run([str(tree / "install/install.sh"), "--update"], env=env, cwd=Path.home()).returncode
    except KeyboardInterrupt:
        raise Fail(again) from None
    if done:
        raise Fail(again)
    mark.unlink(missing_ok=True)
    print()
    touched = lambda *places: any(f.startswith(places) for f in changed)
    if touched(*BOOT) and any(Path(f).exists() for f in ("/usr/share/plymouth/themes/digitalis", "/boot/grub/themes/digitalis")):
        print(f"The boot and login screens have changed too. To see what that would do: {short(tree / 'install/boot.sh')} --dry-run")
    if not in_hyprland():
        print("The Digitalis desktop isn't running here, so there was nothing to restart.")
    elif session_locked() is not False:
        print(f"The screen is locked, so nothing was restarted. Log out and in again, or run {short(tree / 'tools/dev')} reload once it's open.")
    else:
        if touched(*COLOURS):
            hyprctl("dispatch", "exec", "~/.local/bin/digitalis theme reload")
        try:
            well = subprocess.run([str(tree / "tools/dev"), "reload"], env=env, cwd=Path.home(), timeout=120).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            well = False
        if not well:
            print("Not all of the desktop has come back with the new version. To see what is missing:\n  digitalis doctor")
            return
        print("Log out and in again when it suits you: a part of what's new starts with the session." if touched(*AT_LOGIN) else
              "It's all in use now. There's no need to log out.")


def cmd_update(args: list[str]) -> None:
    """Handle `digitalis update`: get the newest version and install it, or --check what that would do."""
    if args not in ([], ["--check"], ["--set-aside"]):
        usage("update")
    check, aside = args == ["--check"], args == ["--set-aside"]
    tree = checkout()
    if os.geteuid() == 0:
        raise Fail("Run it as yourself, without sudo. It asks for your password if it needs it.")
    branch, remote, ref = source(tree)
    if not check and not single_instance("update"):
        raise Fail("An update is running already.")
    fetch(tree, remote, ref)
    p = work_out(tree, branch, ref, aside)
    mark = git_dir(tree) / "digitalis-update"                # an update whose installer hasn't finished
    if not p.behind and not (aside and (p.edited or p.ahead)):
        print(f"Digitalis is up to date: {' · '.join(filter(None, (version_at(tree, p.head), p.head[:9])))}."
              + (f" It has {commits(p.ahead)} of your own." if p.ahead else ""))
        print(*about_edits(p), sep="\n", end="\n" if p.edited else "")
        if mark.exists():
            if check:
                print("The last update isn't finished. To go on with it:\n  digitalis update")
            else:
                old = begun(tree, mark, p.head)
                print("The last update isn't finished. Going on with it.")
                finish(tree, names(git(tree, "diff", "--name-only", "--no-renames", "-z", old, "HEAD").stdout), mark)
        return
    if why := stopped(p):
        raise Fail(why)
    missing = lacking(git(tree, "show", f"{p.new}:install/packages.txt").stdout)
    if check:
        print(f"{step(p)}. This is only a look: nothing has changed.", *news(tree, p.head, p.new), sep="\n")
        if p.ahead:
            print(f"Your own {commits(p.ahead)} would be merged with it.")
        print(*about_edits(p), *(["  They would keep your changes."] if p.edited else []), sep="\n", end="\n" if p.edited else "")
        if missing:
            print(f"It would install {and_list(missing)}, and ask for your password.")
        return
    if missing and not may_install():
        raise Fail(f"The new version needs {and_list(missing)}, and your account may not install packages. Nothing changed.\n"
                   f"  Ask someone who administers this computer to run: sudo apt install --no-install-recommends {' '.join(missing)}\n  Then run this again.")
    if missing and not can_ask():
        raise Fail(f"The new version needs {and_list(missing)}, and there's no terminal to type your password in. Nothing changed.\n"
                   "  Run this in a terminal: digitalis update")
    own = mine(p) if aside else []                           # while HEAD is still the user's
    kept = keep(p) if p.saved or aside and p.ahead else ""
    old = begun(tree, mark, p.head)
    changed = names(ask(tree, "diff", "--name-only", "--no-renames", "-z", old, p.commit))
    mark.write_text(f"{old}\n")
    try:
        put(p)
    except Untouched:                                        # take back what was made for it
        if old == p.head:
            mark.unlink()
        if kept:
            git(tree, "branch", "-D", kept)
        raise
    print(f"{step(p)}." if p.behind else "Your changes are set aside.", *news(tree, p.head, p.new), sep="\n")
    if aside:
        print(f"Your changes are on the branch {kept}. To see them: git -C {short(tree)} diff {p.new[:9]}...{kept}" if kept else "There were no changes of yours to set aside.")
    elif p.edited:
        print(*about_edits(p), f"  They have your changes and the new ones. As they were before: the branch {kept}.", sep="\n")
    if p.ahead and not aside:
        print(f"Your own {commits(p.ahead)} {'is' if p.ahead == 1 else 'are'} merged with it.")
    print()
    finish(tree, changed, mark)
    if aside and kept:
        print(f"\nYour changes are out of the way, on the branch {kept}. What you still want belongs here, where no update stops for it:",
              *places(p, own), f"  To try it before you log in with it: {short(tree / 'tools/dev')} try", sep="\n")
