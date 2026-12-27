# Change Digitalis

The desktop runs from its Git checkout with nothing to build. A change is an edit, a picture, a test and a restart.

## Make a change

1. Make a second checkout. `~/digitalis` is the desktop you're using, and saving a file there can change it at once.

   ```sh
   git -C ~/digitalis worktree add ~/digitalis-work -b my-change
   cd ~/digitalis-work
   unset DIGITALIS_REPO
   ```

   The session sets `DIGITALIS_REPO` to the running checkout. With it set, a command from the second one would run the first one's code.

2. Find the place. `python3 tools/docs json` answers from the code, and [Architecture](architecture.md#the-code) says what each folder is for.
   For a new reading, panel, command, effect or setting, start from its [recipe](recipes.md).
3. Look at it. `tools/dev shot quick:audio --mode neon` takes a picture in a sealed session, away from your desktop,
   and `--against main` says where it differs from the one before your change.
4. Prove it. `tools/check` runs the linters and the short tests in under a minute. [Testing](testing.md) says which test fits a change.
5. Say it. Commit [one subject at a time](writing.md#commits), and update the page that describes what you changed.
   `python3 tools/docs write` fills in what the pages take from the code.
6. Run `tools/check --changed` before a commit and `tools/check --full` before a merge.
7. Merge it into `~/digitalis`, then [load it](#load-a-change).

## Load a change

A program reads its code once, as it starts. After the merge, this restarts the ones that still run the code from before it:

```sh
~/digitalis/tools/dev reload
```

It asks [`digitalis doctor`](debugging.md#look-first) which programs are older than their files, and which should run and don't. If templates have
changed, it renders them again. Then it waits until everything answers. `tools/dev reload hud menu` restarts these two in any case.

It goes through Hyprland. Started from a terminal, a widget would hand that terminal's environment to every app you open from it.

A menu that is open, a recording and the lock screen are left alone, and while the screen is locked, it does nothing.
What it can't do for you:

| What you changed | How to load it |
|---|---|
| `config/hypr/` | Hyprland reloads when the file is saved |
| `palette/spec.toml` | `python3 palette/build.py`, then `tools/dev reload` |
| A command in `lib/digitalis/`, or the rows of a menu | Nothing: the next `digitalis` and the next menu read it |
| The wallpaper manager | Close it and open it again |
| `widgets/kbd/` (keyboard lighting) | `digitalis kbd stop`, then choose the layers again |
| `widgets/lock/` (lock screen) | The next lock reads it. Try the [preview](mode-switch.md#lock-screen-pictures) first |

If something is wrong, read its log, as in `tail "$XDG_RUNTIME_DIR/digitalis/menu.log"`, and see [Debugging](debugging.md).

## Find your way

| You want to | Read |
|---|---|
| Know what the words mean, and what happens after a key press | [Concepts](concepts.md) |
| Add a command, a shortcut, a reading, a panel, a menu row, an effect, a scene, a template, a setting or a service | [Recipes](recipes.md) |
| Find the code behind a feature, or what starts a program | [Architecture](architecture.md) |
| Save a setting, or send a word or a signal to a widget | [State and messages](messages.md) |
| Change a colour, or how a mode reaches an app | [Colours and a mode switch](mode-switch.md) |
| Change what the wallpaper draws or costs | [The wallpaper engine](wallpaper-engine.md) |
| Move windows, or listen to Hyprland | [Windows and the compositor](windows.md) |
| Open anything that takes the keyboard | [Keyboard focus and submaps](keyboard-focus.md) |
| Touch the lock screen or sleep | [Lock and sleep](lock-and-sleep.md) |
| Find a cause | [Debugging](debugging.md) |
| Know what a frame or a key may cost | [Performance](performance.md) |
| Run a program as root, or read a file that isn't yours | [Security](security.md) |
| Move to a new Hyprland, or make a release | [Upgrading](upgrading.md), [Release](release.md) |
| Write a comment, a commit or a page | [Writing](writing.md), [The docs](docs.md) |
| Know why something is the way it is | [Decisions](../decisions/README.md) |

[All pages](../README.md)
