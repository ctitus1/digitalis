# Debugging

Where a program says what went wrong, how to look into a running desktop without disturbing it, and traps that cost others an evening.

## Look first

Begin with the doctor. It finds a program that has stopped, is frozen or runs older code than its files, and prints the command that repairs it:

```sh
digitalis doctor
```

`--json` adds every program with its state and its PID. If the doctor finds nothing:

| Question | Ask |
|---|---|
| What is switched on? | `digitalis status` |
| What was started again, and when? | `tail ~/.local/state/digitalis/events.jsonl` |
| What did one widget log? | `tail -50 "$XDG_RUNTIME_DIR/digitalis/menu.log"`. The name is the widget's |
| Who has the keyboard? | `digitalis modal status` |
| What does the bar get for a reading? | `digitalis waybar net` prints the same JSON |
| Which files belong to a mode? | `python3 tools/docs json templates` |
| What events does Hyprland send? | `nc -U "$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket2.sock"` |

The runtime folder is emptied at logout, and the logs with it. Copy a log before you log out.

Then make it happen again away from your desktop: `tools/dev run menu` starts one widget in a Hyprland of its own, with its log in your terminal.
It prints an `export` line. Paste that into a second terminal, and `hyprctl` and `digitalis` there talk to the small one.
Only this widget runs in it, so `digitalis doctor` there misses all the others.

If something doesn't start or doesn't open, log in to a sealed session with your checkout. It takes 10 seconds, and 30 if a program is missing:

```sh
python3 tests/session/test_start.py
```

It names what is missing and prints the last lines of every log that says something. A program without any is one that nobody started, or that ended
without a word: `tools/dev run` shows which.

## More words from a program

Set one of these for a program that you start with `tools/dev run`:

| Variable | What it writes or does |
|---|---|
| `DIGITALIS_MENU_TRACE=1` | How long each opening of a menu took: filled, presented, first two frames |
| `DIGITALIS_OSD_TRACE=1` | When each line for the volume card came, and when its frame was drawn |
| `DIGITALIS_THAW_TRACE=1` | Every pulse of `thaw`, and how long it took |
| `DIGITALIS_ZONES_DEBUG=1`, `DIGITALIS_EDGES_DEBUG=1` | What a drag was taken for, and which edge's cursor was asked for |
| `DIGITALIS_WALL_PROFILE=1` | The time of each pass of a wallpaper effect, every 5 seconds |
| `DIGITALIS_WALL_VIDEO=ffmpeg` | Decodes video without GStreamer. `ffmpeg-sw` also without the GPU |
| `DIGITALIS_WALL_GSK=vulkan` | Another renderer of GTK for the wallpaper |
| `DIGITALIS_NO_HOVER=1` | The bar's panels don't follow the pointer |
| `DIGITALIS_FAKE_CURSOR=FILE` | The panels take the pointer's place from a file with `X Y` in it |

## Traps

**A widget that you restarted hands the wrong environment to every app.** Restart with `tools/dev reload menu`, which goes through Hyprland.

**The change isn't there.** The program still runs the old code, which `tools/dev reload` mends, or `DIGITALIS_REPO` points at the other checkout. `digitalis` warns about that.
`tr '\0' ' ' < /proc/PID/cmdline` says which file a widget was started from.

**A widget opens as an ordinary window, or not at all.** Its log says `no layer surfaces` and the reason. `gtk4-layer-shell` has to be loaded before
GTK, by `env.preload_layer_shell()`, and its bindings come from `env.layer_shell()`.

**`pkill -f NAME` ended your own shell.** The pattern also matches the command line you typed it in. Use the number in `NAME.pid`, or `digitalis NAME stop`.

**A panel doesn't open under the pointer.** The bar's layout is read over the accessibility bus. If `ls /run/user/$UID/at-spi` shows no `bus_0`,
`systemctl --user restart at-spi-dbus-bus.service` brings it back. A test with a session bus but without a runtime folder of its own can take that socket away.

**The discrete GPU never sleeps.** Something holds it open, or probes it. `cat /sys/bus/pci/devices/ADDRESS/power/runtime_status` reads its state without waking it.
Don't use `nvidia-smi` to find out: it wakes the card. [How the GPU sleeps](../reference/hardware.md#how-the-gpu-sleeps) has more.

**A key does nothing.** Look at the submap with `hyprctl submap`. In `modal`, only shortcuts with the flag `u` work. `Super+Ctrl+Esc` ends whatever holds the keyboard.

**A simulated key does something else.** `wtype -M logo -k Escape` can send `Super` alone, which opens the launcher. The sealed session's `s.keys.press("super+Tab")` presses real keys.

**A PID from the sealed session means another process outside.** The container counts its own.

**Two runs of a measurement don't agree.** Another job is running, the laptop is on battery, or the GPU has clocked down. [Performance](performance.md#measure) says how to compare.

## Find the change that broke it

Nothing has to be built, and every merge on `main` has passed the check, so `git bisect` is quick:

```sh
git bisect start --first-parent BAD GOOD
git bisect run python3 tests/quick/test_levels.py
```

The reason for a strange line is in its commit: `git log -S 'the words of the line' -- FILE`. A choice that several places depend on has a [decision record](../decisions/README.md).

[All pages](../README.md)
