# Performance

What a key, a frame and an idle minute may cost, how to measure each, and the rules that keep it so.

## Budgets

A change that goes over one of these needs a reason in its commit. The figures on the right are what was measured on 22 December 2026, on a laptop with a
2560 × 1600 screen at 240 Hz whose picture comes from an integrated Intel GPU. Yours will differ, so compare before and after on one machine.

| What | Budget | Measured |
|---|---|---|
| From a key to the first picture of a menu, a panel or the overview | 50 ms | 9 to 45 ms |
| Until it's complete, with its animation | 260 ms | 44 to 258 ms |
| From `Esc` until it's gone | 150 ms | 38 to 145 ms |
| One start of `digitalis` for a key or the bar | 40 ms | 26 to 40 ms |
| Motion, on battery too | 60 frames a second. The wallpaper may drop to 30 on battery | About 120 for the widgets |
| Longest time without a frame while something opens, closes or changes its colour | 25 ms | 9 to 22 ms, medians |
| All residents together, at rest, without the wallpaper | 1% of one processor core | About 0.5% |
| The wallpaper's processor time | 7% of one core at 60 frames a second | 4 to 7% |
| GPU time for a frame of the wallpaper, at full clock | 2.5 ms | 0.5 to 2.4 ms, one 3D effect up to 3.6 |
| The discrete GPU | Asleep, unless a game or a program of yours uses it | Asleep |

## Rules

- **Words before Python.** A key for something that is already running goes through `dg.sh` or `menu.sh`: 1 ms instead of a start of Python.
- **Imports are part of the time to a key.** `cli.py` imports only the module that a command needs. `tests/core/test_package.py` lists what common keys may load.
  `typing` costs 1.5 ms and `dataclasses` 6 ms, so the shared modules do without them where a key passes.
- **The main loop draws and nothing else.** A program, a socket, a big file or the network goes to a thread, and its result comes back with `GLib.idle_add`.
- **Wait for events.** Hyprland, udev, inotify, D-Bus and the sound server all say when something changes. Ask again and again only where nothing says so, as for a drag,
  and slow down when nothing moves.
- **Hidden means still.** A hidden widget has no timer that draws, and it reads its new colours when it's opened next.
- **Draw what changed.** Hyprland blurs the screen again for every frame of a surface that lies under glass.
- **Slow things first, then everything at once.** [A mode switch](mode-switch.md#a-mode-switch) prepares its files before the first surface changes.
- **Never wake the discrete GPU to look at it.** Use `common/dgpu.py`.

## Measure

| What | How |
|---|---|
| What a command loads as it starts | `python3 -X importtime bin/digitalis quick close` |
| How long a menu takes to open | `DIGITALIS_MENU_TRACE=1 tools/dev run menu`, then open it as [Debugging](debugging.md) shows |
| The wallpaper | `digitalis wall bench rain model:knot:ink --secs 10`, and `--json` to keep the figures |
| One pass of a wallpaper effect | `DIGITALIS_WALL_PROFILE=1` |
| A program at rest | `top -b -d 20 -n 2 -p "$(cat "$XDG_RUNTIME_DIR/digitalis/quick.pid")"`. Read the second table |
| What wakes a program at rest | `grep ^voluntary /proc/PID/task/*/status`, twice, a minute apart. A busy computer changes these counts much less than times. `tests/session/test_rest.py` counts the two that follow the pointer |

Nothing in the repository measures Hyprland's own frames. The figures above came from a program that counted the screen's updates in a session at rest.

To get a figure that means something:

1. Measure the version without your change in the same quarter of an hour, and take turns: before, after, before, after.
2. Five runs or more. Give the median and the range, not the best one.
3. Leave the first opening after a start out, or give it by itself. It pays for fonts, icons and the GPU's driver.
4. Same windows, same music, same power supply. A GPU that isn't busy lowers its clock, and milliseconds then say little.
5. Measure with nothing else running. A test run beside it can double a time.
6. Write the figures into the commit. A rounded one may stay in a comment if it's the reason for a constant.

[All pages](../README.md)
