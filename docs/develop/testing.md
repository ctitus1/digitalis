# Testing

Which test fits which change, how to run it, and what no test here can show.

There is no CI service. `tools/check.sh` is the whole of it, and it has to pass before a merge.

```sh
python3 tests/core/test_state.py     # one file. Exit 0 is a pass
tools/check.sh core docs             # the linters, the docs, and the tests of some areas
tools/check.sh                       # everything
```

- Every test runs the code of the checkout it's in. Unset `DIGITALIS_REPO` first, which the session points at the running one.
- A missing tool skips what needs it, and the check says so. Read those lines: a skipped test proves nothing.
  `pipx install ruff` and `sudo apt install shellcheck` add the two linters.
- Beyond the tests, the whole check builds the palette again, asks Hyprland whether it accepts the installed configuration, and compiles every wallpaper shader.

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

A test is a script named `test_WHAT.py` that exits 0. `tools/check.sh` finds it by its name.

- **Build the world first.** Call `sandbox()` or `world()` before anything imports `digitalis` or `gi`.
  A module keeps the paths it was imported with, and a test that imported too early once wrote over somebody's settings. The rigs now refuse.
- **Wait for the state, never for a time.** `until(lambda: …, seconds)` returns as soon as it's true. A `sleep` is too long on a fast machine and too short on a busy one.
- **Share nothing.** Several tests run at once, so no fixed path, port or socket.
- **Touch nobody.** No sound, no notification, no key of the real session. `tools/check.sh` gives the tests a session bus that isn't there. A test that needs one starts its own.
- **See it fail.** Take your change out once, and check that the test notices.
- **Say what was wanted.** Give an assertion that compares values the values: `assert got == want, (got, want)`.

A file has 180 seconds. After 170, a test with the core rig prints where it stands. Session tests run last, three at a time, and one that fails gets a second try alone,
because another desktop starting beside it can make it late. A test that passes only alone still needs a look.

## The sealed session

`tests/session/` logs in to Digitalis inside a container: the real Hyprland with the installed configuration, the bar, the widgets, hypridle, PAM and the lock screen.
The only device in it is the integrated GPU. Nothing in there can reach your session, lock it or put the computer to sleep.
[Its page](../../tests/session/README.md) says what is real, what is made up and how to write a test.

`tools/dev shot` uses the same session to take pictures, with made-up readings:

```sh
tools/dev shot bar menu quick:power --mode sodium --screen 1366x768
tools/dev shot quick:display --set gaps=false
tools/dev shot effect:halftone
```

`--set` starts the session with a setting. An effect needs no session: it's drawn on a model and on a video.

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
