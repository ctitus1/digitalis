---
name: fix-digitalis
description: Find out why something on a Digitalis desktop doesn't work, looks wrong or is slow, repair it, and update or reinstall Digitalis. Use for a missing bar, a dead shortcut, wrong colours, a wallpaper that stays black, notifications that don't come, a login that fails, git pull that stops, or an installer that stopped.
---

# Fix Digitalis

## 1. Ask it

```sh
digitalis doctor          # what is wrong, each with the command that repairs it. Changes nothing
digitalis status          # what the desktop does now
```

If the doctor names it, do what it says and run it again.

## 2. Narrow it down

- `docs/guides/troubleshooting.md` goes by what the person sees. Look there first.
- `docs/develop/debugging.md` says where each program logs. Most are in `$XDG_RUNTIME_DIR/digitalis/`.
- A shortcut that does two things or nothing: the doctor names a key that is bound twice, with the `unbind` line.
- Is it the person's own files? `tools/dev try --keys …` runs a sealed session with them, `tools/dev shot bar` one without. If only the first is
  wrong, it's in their files, and `try` names the line.
- Did it work before? `git log --oneline -20`, and `CHANGELOG.md`.
- A program may still run older code after an update: the doctor lists it, `tools/dev reload` restarts it.

Look, don't poke: never lock, log out or restart their session to see what happens, never start a widget by hand, and stop programs by process ID.

## 3. Repair the cause

- In their files: fix the line, keep the rest.
- In the code: a test that fails first, then the skill `change-digitalis`.
- Say what the cause was, not only that it works now. If you couldn't show the fault, say that.

## An update

```sh
digitalis update --check      # what would come, and whether it goes through
digitalis update              # gets it, installs it, says what is new and whether to log out
```

It runs the installer's part too, and asks for a password only if a package or system file is missing. The person's edits and commits are merged in.
If that can't be done, nothing has changed. Then, in this order:

1. Put what they still want into their own files. The message says which, and prints the lines for a shortcut.
2. Try it: `tools/dev try --keys …`.
3. `digitalis update --set-aside` updates without the edits and keeps them on a branch.

A version without this command takes one `git pull` first.

## The installer

It can be run again at any time and goes on where it stopped. What apt said is in `~/.local/state/digitalis/install.log`. `--dry-run` lists what it
would do. `docs/start/undo.md` takes Digitalis off again.
