# Testing

Which test fits which change, how to run it, and what no test here can show.

There is no CI service. `tools/check` is the whole of it.

```sh
tools/check                          # after an edit: the linters, the docs and every short test. Under a minute
tools/check core docs                # the tests of some areas, long ones too
python3 tests/core/test_state.py     # one file. Exit 0 is a pass
tools/check --changed                # before a commit: also the long tests that cover what you changed
tools/check --full                   # before a merge: everything this computer can show
tools/check --vm                     # before a release: new Ubuntu machines, from the installer to the uninstaller
```

- A failure ends with the command that runs it alone. `--json` gives the result to a program.
- The last line says `All passed` or how many failed. Without one of them the run didn't finish, and proves nothing.
- `--list` names what would run and about how long it takes, by earlier runs here. Nothing runs.
- A test that takes more than about 8 seconds starts with `# long, covers: PATH…`, the files and folders whose change it is for. `tools/check` leaves it
  out and names it when you've changed one of those.
- Every test runs the code of the checkout it's in. Unset `DIGITALIS_REPO` first, which the session points at the running one.
- A missing tool skips what needs it, and the check says so. Read those lines: a skipped test proves nothing.
  Tests that lack the same thing share a line, and the last one is the command that gets all of it.
  Ubuntu has no package for ruff: `sudo apt install pipx && pipx install ruff`.
- It runs as many tests at once as the processors, the free memory and the kernel's inotify instances allow. A memory limit of a container or a `systemd-run` counts too, and `--jobs N` sets a lower number. Ubuntu gives a user 128 of those for all programs,
  which is enough for one sealed session beside your own. `sudo sysctl fs.inotify.max_user_instances=1024` allows three, until the next start.
- Beyond the tests, the full check builds the palette again, asks Hyprland whether it accepts the installed configuration, and compiles every wallpaper shader.

## Choose a rig

A rig is the made-up world a test runs in. Take the smallest one that has what you changed.

| You changed | Rig | What it is | How long a test takes |
|---|---|---|---|
| A command, state, rendering, a parser | `sandbox()` and `digitalis()` in `tests/core/_sandbox.py` | A home of its own. Programs it would start are noted, not started | Under a second |
| A panel of the bar | `world()` and `panels()` in `tests/quick/_rig.py` | The panels on GTK's off-screen display, with no Hyprland | 1 to 5 s |
| A menu, the console, the volume card, a prompt | `sandbox()`, `keys()` and `click()` in `tests/surfaces/_rig.py` | The same, with keys and clicks | 1 to 10 s |
| Windows, focus, Hyprland's answers | `Nest()` in `tests/windows/nest.py` | A real Hyprland on made-up screens | 2 to 20 s |
| Login, logout, the lock, sleep, what restarts what | `enter()` and `Session()` in `tests/session/_rig.py` | [A sealed session](#the-sealed-session) | 10 to 60 s |
| An effect's header, the library, the pace | `tests/wall/_sandbox.py` | Plain Python | Under a second |
| The engine's clock, rates and changes | `tests/wall/_engine.py` | The engine with OpenGL and without a window | 5 to 30 s |

| Folder in `tests/` | Covers |
|---|---|
| `core` | Commands, state, rendering, processes, locking, the shell and the end of a session |
| `quick` | The bar's readings and panels |
| `surfaces` | Menus, system console, volume card, prompts, the lock screen's window, keyboard lighting and the installers |
| `windows` | Overview, drag zones, capture, idle rules, focus and `thaw` |
| [`session`](../../tests/session/README.md) | Whole logins, sleep, logout, screens, recovery and random keys |
| `wall`, `wall-manager` | Wallpaper playback, the library and its manager |
| `docs` | Links, filled tables, commands on a page, the recipes, the site |
| `colour`, `games`, `install`, `rhythmbox` | Cursors and accents, Steam's launch options, installing twice and removing, the player's plugin |

## Write a test

A test is a script named `test_WHAT.py` that exits 0. `tools/check` finds it by its name.

- **Build the world first.** Call `sandbox()` or `world()` before anything imports `digitalis` or `gi`.
  A module keeps the paths it was imported with, and a test that imported too early once wrote over somebody's settings. The rigs now refuse.
- **Wait for the state, never for a time.** `until(lambda: …, seconds)` returns as soon as it's true. A `sleep` is too long on a fast machine and too short on a busy one.
- **Share nothing.** Several tests run at once, so no fixed path, port or socket.
- **Touch nobody.** No sound, no notification, no key of the real session. `tools/check` gives the tests a session bus that isn't there. A test that needs one starts its own.
- **See it fail.** Take your change out once, and check that the test notices.
- **Any input is a kind of input.** `tests/core/test_any_*.py` spoil what a person or another program writes, and its reader must answer: `file` has the settings,
  the library and the playlists, `media` the models and ffprobe's answers, `message` the wallpaper's socket and the volume card's FIFO, `command` odd arguments.
  If you add such a file or message, add it there. A failure prints the smallest input and the command that repeats it. `test_any_file.py 7 20` takes other
  mistakes, by the seed 7, and 20 times as many. Add an input that failed to the ones that come first. `tests/session/test_monkey.py` does the same with keys.
- **Say what was wanted.** Give an assertion that compares values the values: `assert got == want, (got, want)`.

A file has 180 seconds, one of `tests/session` 300. There, 90 seconds without a new check end it sooner. After 170, a test with the core rig prints where it stands. Session tests run last, up to three at a time, and one that fails gets a second try alone,
because another desktop starting beside it can make it late. A test that passes only alone still needs a look.

## The sealed session

`tests/session/` logs in to Digitalis inside a container: the real Hyprland with the installed configuration, the bar, the widgets, hypridle, PAM and the lock screen.
The only device in it is the GPU: the integrated one, or a virtual machine's. Nothing in there can reach your session, lock it or put the computer to sleep.
[Its page](../../tests/session/README.md) says what is real, what is made up and how to write a test.

`tools/dev` uses the same session to show a change, in 3 to 10 seconds:

| To see | Run |
|---|---|
| Your own `local.conf` and other own files, with shortcuts pressed | `tools/dev try --keys super+t,super+shift+n` |
| A widget, with made-up readings | `tools/dev shot menu quick:power --mode neon --screen 1366x768 --set gaps=false` |
| The panel under the pointer | `tools/dev shot bar --hover TEMP` |
| What a narrower bar leaves out | `tools/dev shot bar --widths 1920,1680,1536,1366` |
| A card one level down in a menu | `tools/dev shot power --keys reboot,Return` |
| Your shortcut on the cheat sheet, which is longer than the screen | `tools/dev shot keys --own --keys notes` |
| Notifications | `tools/dev shot notify notify:critical` |
| How long a notification stays, by your settings | `tools/dev shot notify --own --time 15` |
| Your own layer over a scene | `tools/dev shot scene:rain+snow --own` |
| An effect or a layer | `tools/dev shot effect:halftone --set cell=6` |
| A scene at a moment | `tools/dev shot scene:rain+rings --time 30 --set rings.react=1` |
| A scene over time, in two modes, on one sheet | `tools/dev shot scene:rain --time 1,10,30 --mode sodium,neon` |
| What your change did to a picture | `tools/dev shot menu quick:audio bar --against main` |
| Windows of X11 programs, another language | `tools/dev box --x11 --lang de_DE.UTF-8 probe.py` |
| Anything else | `tools/dev box 'digitalis theme neon; grim $OUT/neon.png'`, or `tools/dev box probe.py` |

- `try` starts in the mode you use. It says what a key you took did before, which row of a menu is lit and where each of your templates was written.
  It takes `~/.config/APP` along for an `app` in your templates' manifest, or says why not.
- `try` ends with 1 if a line can't be read, a key does two things or a program failed. Its picture shows your own readings, so don't commit it.
- `box` runs in the folder you're in, which it can only read. What it writes to `$OUT` is in `~/.cache/digitalis/box` afterwards, or in the folder of `-o`.
  A script can lie anywhere and use the rig: [Without a test](../../tests/session/README.md#without-a-test).
- `--own` gives `shot` and `box` your own files too, such as a menu row, a panel or an effect, and starts them in the mode you use.
- A scene or an effect whose picture isn't opaque fails, because the desktop would show white or a window behind it there.
- `--against main` takes each picture from that branch as well, and says how much differs and where. `NAME-against.png` has the earlier one, the present one and
  the difference below each other. The clock, the live figures of the console and the caret of a text field always differ. No
  picture is kept in the repository for this: one from another GPU or another font would differ everywhere.
- Pictures are `NAME-MODE.png`, so two modes don't replace each other.

Look at each picture at its full size, in two modes and on a small screen, before you call a change of the interface right.
`tools/dev run hud` shows your own readings and networks, so never commit a picture from there.

## What no rig shows

| Not covered | Why | What to do |
|---|---|---|
| A real suspend, and waking | The container's logind only notes that it was asked | Ask someone at the machine to try it |
| The discrete GPU: games, waking, power | The container doesn't have it | Read `power/runtime_status` under its PCI device while you try the change |
| A real screen: timing, colours, a TV | Screens are made up | `digitalis wall bench` for the pace, and your eyes |
| The keyboard's lights | A wrong report could stay in its memory | `tests/surfaces/test_kbd.py` checks the bytes that would be sent |
| How something feels | A test says when a picture came, not whether it looks right | Use it for a day |

[All pages](../README.md)
