# Working on Digitalis

Digitalis is a desktop for Ubuntu 26.04: Hyprland's configuration, a set of GTK 4 widgets and a command, `digitalis`, that ties them together.
It runs from its Git checkout. Nothing is built or installed with pip, and the code uses Ubuntu's Python and packages only.

## Whose change is it?

- **For one person's desktop**, such as a shortcut, a colour, the clock, notifications, a menu row or an app that should follow the mode: it goes in
  their own files, never in a tracked one, or their next update stops. `docs/reference/files.md` lists the files. Skill: `customize-digitalis`.
- **For everybody**, or if there's no such place: change the code. Skill: `change-digitalis`.
- Something is broken, or an update is due: `fix-digitalis`. A wallpaper, an effect or a layer: `make-a-wallpaper`.

The skills are in `.agents/skills/`, each a page of steps in `SKILL.md`. Read the one that fits, if your program doesn't load them by itself.

## The checkout may be the running desktop

- `~/digitalis` is normally the desktop someone is using. Saving a file there can change it at once. Work in a second checkout or a worktree.
- The session sets `DIGITALIS_REPO` to the running checkout. Start everything from another one with `env -u DIGITALIS_REPO`.
  Without that, `bin/digitalis` mixes the code of both, and says so.

## Never

- Lock, log out, suspend or restart a real session. Never test one of these live.
- Run `widgets/kbd/kbd.py` or send anything to the keyboard's lighting controller.
- Start a widget by hand in the real session. It takes your shell's environment to every app it opens. Use `tools/dev`.
- `pkill -f PATTERN`. The pattern matches your own shell. Stop what you started by its process ID.
- `hyprctl dispatch setprop` on a window that isn't yours. Hyprland 0.53 can't take a property back.
- Play a sound, or show a notification to the person at the desk. Tests bring a session bus of their own.

## Ask before you search

```sh
python3 tools/docs json                  # what can be asked
python3 tools/docs json keys Windows     # the shortcuts of one section
python3 tools/docs json effects blocks   # one wallpaper effect with its settings
python3 tools/docs json modules lock     # one module and who imports it
python3 tools/docs site                  # the pages as a site, in build/docs. Look at a page you changed
digitalis help --json theme              # one command: its forms, and what each changes. `nothing` is safe to run
digitalis status                         # what the running desktop does, without changing it
digitalis doctor --json                  # what is wrong with it, each with the command that repairs it. Changes nothing
```

## See it, prove it

```sh
tools/dev shot quick:audio --mode neon   # a picture of a panel, from a sealed session with made-up readings
tools/dev shot bar --hover TEMP          # menus, notifications, effects, scenes, the bar at several widths: tools/dev --help
tools/dev shot menu --against main       # what your change did to a picture: how much differs, and where
tools/dev try --keys super+t             # a person's own files in a sealed session: what each key did, what can't be read
tools/dev box 'COMMAND'                  # any command or script there. Don't write a rig
tools/check                              # after each edit: lint, docs and every short test, in under a minute
tools/check --changed                    # before a commit: also the long tests that cover what you changed
tools/check --full                       # before a merge: everything. --vm: a new Ubuntu, from the installer to the uninstaller
tools/dev reload                         # after a merge, from the running checkout: restart what still runs older code
```

- Look at the pictures at full size, in two modes, before you call a change of the interface right.
- A picture from `tools/dev run` or from the desktop itself shows real names and networks. Never commit one.
- A test is a plain script that exits 0. It waits for a signal, never for a fixed time, and shares no path, port or socket with another.

## Facts have one source

- Text between `<!-- facts: … -->` and `<!-- /facts -->` is filled. Change the source that `tools/docs json` names, then run `python3 tools/docs write`.
- For a conflict inside such a region, take either side and run `write`.
- A new fact goes in the table that the desktop runs from. A table for the docs alone is a second copy.
- `docs/docs.toml` lists every page, and every module of `lib/digitalis` with its area. Imports go down the areas, never up.
- A key press starts `digitalis` afresh. Don't add an import on its way: `tests/core/test_package.py` counts them.

## Style

- A comment says what the code can't: a reason, a contract, a hazard, a unit, a bug elsewhere. The story of a bug belongs in the commit.
- Write short sentences in the present tense, with British spelling. Name who acts. `tools/comments.py FILE` finds the rest.
- For a limit of another program, write `# WORKAROUND(hyprland<0.55, LINK): effect`.
- If you only change comments, prove it: `tools/same_code.py main`.
- A commit has one subject: `area: what changes`, at most 72 characters. The body gives the reason and what was tested.

## Read on

- [Change Digitalis](docs/develop/README.md): the way from an edit to a merge, how to load each part, and a page for each subject
- [Recipes](docs/develop/recipes.md): a command, shortcut, reading, panel, menu row, effect, scene, template, setting or service, each tried by a test
- [Architecture](docs/develop/architecture.md): where the code is, and what starts what
- [State and messages](docs/develop/messages.md): settings, files, sockets and signals
- [Keyboard focus](docs/develop/keyboard-focus.md): before you touch anything that takes the keyboard
- [Lock and sleep](docs/develop/lock-and-sleep.md): before you touch either
- [Testing](docs/develop/testing.md): which rig for what. [The sealed session](tests/session/README.md): how the tests log in, and what they can't show
- [Debugging](docs/develop/debugging.md): where each program says what it did
- [Files](docs/reference/files.md): what is written where
