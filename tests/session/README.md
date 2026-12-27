# A whole session in a box

Each `test_*.py` here logs in to Digitalis: Hyprland with the installed config, everything
`digitalis session` starts, hypridle, PAM and the lock screen, in a sandbox (`bwrap`) that ends with the test.
`tools/check` runs them; without Hyprland, `bwrap` or a GPU that isn't NVIDIA's they say so and are skipped.

```sh
python3 tests/session/test_lock.py                       # one of them, on this checkout
BOX_BRANCH=some-branch python3 tests/session/test_lock.py    # on another branch, as committed
BOX_KEEP=~/box python3 tests/session/test_lock.py        # leaves the box there: home, and in say/run every log
BOX_SOFT=1 tools/dev box COMMAND                         # the widgets draw as without a graphics driver, with the processor
python3 tests/session/test_monkey.py 7 90                # another seed, more steps
```

A test that fails, or isn't done in time, prints the last lines of every log that says something.
`test_start.py` is the one to begin with if a program doesn't start.

To clear a change of the lock or of sleep: `test_lock.py`, `test_sleep.py`, `test_sleep_guard.py` and `test_sleep_broken.py`, about
15 to 20 s each.

## Without a test

`tools/dev box COMMAND` logs in and runs a command there, or a script from any folder. Its output and its exit code come back, and what it writes to
`$OUT`. In a script, `Session()` is that session:

```python
from _rig import OUT, Session, until

s = Session()
s.open("super+Escape")                      # a key, and what it opens has the keyboard
s.enter_keys(["reboot", "Return"])          # types and presses, each once the last one is done
print(s.card()["rows"], s.troubles())       # what the menu shows, and what was logged
```

The session is up before the script starts, so its settings go to `box`: `--own` for your own files, `--mode` and `--set`. `enter()` with
`writable`, `binds` or `lang` needs a session that the script starts itself. As at a real login, the templates are rendered before Hyprland starts.

`tools/dev try` tries your own files, and `tools/dev shot` takes pictures. [Which to use](../../docs/develop/testing.md#the-sealed-session)

## What is real

Hyprland, the widgets, the bar, mako, hypridle, hyprlock, `loginctl`, `busctl`, `systemd-inhibit` and
libpam. The password is `right`.

## What isn't

- **The screen.** Hyprland is given a parent display (`_parent.py`) that shows nothing and names the
  integrated GPU's render node, the only device in the box. Its monitors are headless ones: `eDP-1` stands for
  the panel, `HDMI-A-9` for a TV. There is no socket of your session in there, no NVIDIA node, no HID device.
- **What Hyprland says of a real screen.** With headless ones it never sends new dmabuf formats. `_relay.py` does so in its place (`test_new_tables.py`).
- **logind and polkit** (`_logind.py`), on a system bus of the box's own. Asked to sleep, logind waits for the
  delay locks as the real one does, then writes down whether the session was locked: `asleep locked` or
  `asleep open`. Nothing is suspended, so `_sleep.py` adds the time to the lock screen's clock.
- **`systemctl`, `notify-send`, `udevadm`, `lspci` and `nvidia-smi`** (`STUBS` in `_rig.py`). The first two
  note what they were asked (`said("systemctl")`).
- PipeWire, NetworkManager and BlueZ aren't there, as on a machine without them (`test_volume.py` starts a PipeWire of its own).
- **A sandbox in the sandbox.** `bwrap` can't start a second one, so Files shows no thumbnails and no wallpaper can be imported.
- GNOME's settings portal isn't there: GNOME's own apps start dark and don't follow a switch.

So it can't show what a real suspend, a real monitor or the NVIDIA card does, nor how anything looks.

## Pictures of many states

`tools/dev shot` is the quick way to one picture. These three take a whole set, for a change of the look.

`BOX_KEEP=~/box python3 tests/session/bar_shots.py 2560x1600@1.25 usual charging` photographs the bar with made-up readings into
`~/box/say`. Its scenes and screens are at the top of the file; use one run for each screen. `_bar.py` and `_reads.py` supply the readings.

`BOX_KEEP=~/box python3 tests/session/menu_shots.py -m neon menu keys` does the same for the menus; `-s 1366x768@1` is a small screen.

`BOX_KEEP=~/box python3 tests/session/quick_shots.py orange 1366x768@1 display power` does the same for the panels that drop from the
bar, in the mode you name, with `heights.jsonl` for how tall each came out. `_quick_stand.py` is the real program with made-up networks,
devices, limits and models; without a scene it takes them all.

## Writing one

Try it as a script of `tools/dev box` first. A test then begins with `enter(__file__)`: what follows runs in the box.
`Session()` returns once the login is up; `s.keys.press("super+Tab")` and `s.type("text")` go through Hyprland's binds;
`until(...)` waits for a state, so nothing sleeps for a fixed time; `s.look()` has the session's watch look round now, not at
the end of its 30 s. The keys are those of `Keyboard.ROWS`, by their usual other names too.

`Session(screen="1366x768@1")` is a small screen, `Session(x11=True)` has XWayland and `enter(..., lang="de_DE.UTF-8")` a language: the locale is made if
the computer lacks it. `s.unplug()` fails if the screen stays: Hyprland can't take away one that mirrors.

`enter(..., writable=("lib/…",))` gives the test a copy of a file to change, and `enter(..., own=True)` the person's own files.
