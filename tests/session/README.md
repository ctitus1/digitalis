# A whole session in a box

Each `test_*.py` here logs in to Digitalis: Hyprland with the installed config, everything
`digitalis session` starts, hypridle, PAM and the lock screen, in a sandbox (`bwrap`) that ends with the test.
`tools/check.sh` runs them; without Hyprland, `bwrap` or an integrated GPU they say so and are skipped.

```sh
python3 tests/session/test_lock.py                       # one of them, on this checkout
BOX_BRANCH=some-branch python3 tests/session/test_lock.py    # on another branch, as committed
BOX_KEEP=~/box python3 tests/session/test_lock.py        # leaves the box there: home, and in say/run every log
python3 tests/session/test_monkey.py 7 90                # another seed, more steps
```

A test that fails, or isn't done in time, prints the last lines of every log that says something.
`test_start.py` is the one to begin with if a program doesn't start.

To clear a change of the lock or of sleep: `test_lock.py`, `test_sleep.py`, `test_sleep_guard.py` and `test_sleep_broken.py`, about
15 to 20 s each.

## What is real

Hyprland, the widgets, the bar, mako, hypridle, hyprlock, `loginctl`, `busctl`, `systemd-inhibit` and
libpam. The password is `right`.

## What isn't

- **The screen.** Hyprland is given a parent display (`_parent.py`) that shows nothing and names the
  integrated GPU's render node, the only device in the box. Its monitors are headless ones: `eDP-1` stands for
  the panel, `HDMI-A-9` for a TV. There is no socket of your session in there, no NVIDIA node, no HID device.
- **logind and polkit** (`_logind.py`), on a system bus of the box's own. Asked to sleep, logind waits for the
  delay locks as the real one does, then writes down whether the session was locked: `asleep locked` or
  `asleep open`. Nothing is suspended, so `_sleep.py` adds the time to the lock screen's clock.
- **`systemctl`, `notify-send`, `udevadm`, `lspci` and `nvidia-smi`** (`STUBS` in `_rig.py`). The first two
  note what they were asked (`said("systemctl")`).
- PipeWire, NetworkManager and BlueZ aren't there, as on a machine without them (`test_volume.py` starts a PipeWire of its own).

So it can't show what a real suspend, a real monitor or the NVIDIA card does, nor how anything looks.

## Pictures of the bar and the menus

`BOX_KEEP=~/box python3 tests/session/bar_shots.py 2560x1600@1.25 usual charging` photographs the bar with made-up readings into
`~/box/say`. Its scenes and screens are at the top of the file; use one run for each screen. `_bar.py` supplies the readings.

`BOX_KEEP=~/box python3 tests/session/menu_shots.py -m neon menu keys` does the same for the menus; `-s 1366x768@1` is a small screen.

## Pictures of the panels

`BOX_KEEP=~/box python3 tests/session/quick_shots.py orange 1366x768@1 display power` does the same for the panels that drop from the
bar, in the mode you name, with `heights.jsonl` for how tall each came out. `_quick_stand.py` is the real program with made-up networks,
devices, limits and models; without a scene it takes them all.

## Writing one

`enter(__file__)` first: what follows runs in the box. `Session()` returns once the login is up;
`s.keys.press("super+Tab")` and `s.type("text")` go through Hyprland's binds; `until(...)` waits for a state,
so nothing sleeps for a fixed time; `s.look()` has the session's watch look round now, not at the end of its
30 s. `enter(..., writable=("lib/…",))` gives the test a copy of a file to change.
