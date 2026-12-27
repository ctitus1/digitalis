---
name: change-digitalis
description: Change the code of Digitalis itself - a command, panel, bar reading, menu, switch, setting, service, built-in colour mode, template, lock screen or a bug - and prove that it works. Use when a wish has no place in the person's own files, or when the change is meant for everybody. Covers finding the code, the recipe, pictures, tests, docs and the commit.
---

# Change Digitalis

First ask whether it needs code at all: a personal wish usually has a place in the person's own files (skill `customize-digitalis`).

## 1. Work beside the running desktop

If Digitalis runs from this checkout (`digitalis status` answers, or `$DIGITALIS_REPO` is this folder), make a second one:

```sh
git worktree add ../digitalis-work -b my-change && cd ../digitalis-work && unset DIGITALIS_REPO
```

If nothing runs from it, edit it in place, on a branch.

## 2. Find the place

- `docs/develop/recipes.md`: a command, shortcut, reading, panel, switch, menu row, effect, scene, template, setting or service. A test builds each one, so
  the diffs are right. Follow it to the end, with every file that it names.
- `python3 tools/docs json` lists what can be asked from the code. `python3 tools/docs json modules NAME` says who imports a module.
- `docs/develop/README.md` ends with a table of pages by subject. Read the one for yours: keyboard focus, lock, wallpaper engine, messages.

A built-in colour mode is a table in `palette/spec.toml`, a line of `MODES` in `widgets/common/labels.py` and a name in `config/zsh/.zshrc`; then
`python3 palette/build.py`.

## 3. Edit, look, check, in short rounds

```sh
tools/dev shot quick:audio --mode neon       # a picture of what you changed, in seconds. Open it
tools/dev shot quick:audio --against main    # how much of the picture your change moved, and where
tools/dev box 'COMMAND'                      # anything else, in a sealed session. --own takes the person's files along
python3 tests/AREA/test_NAME.py              # the test beside your change
tools/check                                  # lint, docs and every short test
```

Look in two modes and on a small screen (`--screen 1366x768`). A new reading on the bar pushes others off: `tools/dev shot bar --widths 1920,1536,1366`
says which, and the person should know.

## 4. Cover it

Add a test that fails without your change, short if it can be (`docs/develop/testing.md`). Update the page that describes the thing, then
`python3 tools/docs write`. A change that people notice gets a line under Unreleased in `CHANGELOG.md`, unless it's for one person's desktop.

## 5. Finish

1. `tools/check --changed` ends with "All passed". A run without that last line didn't finish.
2. Commit: `area: what changes`, the reason and what was tested in the body.
3. A merge into the running checkout, and `tools/dev reload` after it, changes somebody's desktop at once. Do it if they asked for the change to be live.
4. Before a merge that everybody gets: `tools/check --full`. For the installer or a login: `tools/check --vm` (`tests/vm/README.md`).

Say what you didn't try: another graphics card, sleep, a real second screen.
