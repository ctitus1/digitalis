# Concepts

The words that the code and these pages use, and what happens between a key press and the picture on the screen.

## How a key press becomes a picture

Press `Super+Tab`, and the overview's first picture is on the screen about 27 ms later.

1. Hyprland finds the shortcut in `config/hypr/binds.conf` and runs `scripts/dg.sh overview`.
2. `dg.sh` has a line for the words that a running widget only has to hear. It sends `toggle` to `overview.sock` with `nc`, which takes 1 ms.
   Starting Python for the same word takes 26 ms.
3. In the overview, `common/words.py` reads the word on the main loop and closes the connection. Then it calls `command(["toggle"])`.
4. The overview asks Hyprland for the windows over its socket and has them drawn on a worker thread.
   `modal.keyboard()` takes the keyboard, and Hyprland changes to a [submap](keyboard-focus.md) without the shortcuts that act on windows.
5. GTK draws a frame into a layer surface, and Hyprland puts it on the screen with everything else.

If the overview isn't running, step 2 fails and `dg.sh` starts `digitalis overview`, which starts it and opens it.

A key reaches the code in one of five ways:

| Way | Example | Used for |
|---|---|---|
| A word on a socket | `Super+Tab`, `toggle` to `overview.sock` | A widget that runs all the time |
| A line in a FIFO | `Super`, `launcher` to `menu.fifo` | The menus and the volume card. A shell writes it without starting any program |
| A signal | `Super+D`, `SIGUSR1` to the console | One action without an argument |
| An event of Hyprland | The left button with `Super`, `digitalis:press` | A widget that listens to Hyprland's events anyway |
| The command itself | `Super+T`, `digitalis theme toggle` | Everything else. Python starts, acts and exits |

[The messages](messages.md#the-messages) are all in one table.

## The words

### Programs

| Word | What it means | In the code |
|---|---|---|
| command | One run of `digitalis`. It acts and exits | `lib/digitalis/`, a `cmd_NAME` for each |
| widget | A program with a picture: the console, the menus, the bar's panels | A folder in `widgets/` |
| resident | A widget or service that stays running and hidden, so that it opens at once | A record in `services.py`; `residents.py`, `common/resident.py` |
| supervisor | A program that starts another one again when it ends | `digitalis bar`, `digitalis lock`, `digitalis auth watch` |
| the watch | The one supervisor of the residents. It also follows power and screens | `watch.py`, `digitalis idle watch` |
| the session | From login to logout, and the command that starts everything | `session.py` |

### On the screen

| Word | What it means | In the code |
|---|---|---|
| reading | One name with a value on the bar, such as `VOL 42%` | `bar_modules.py`, and a `custom/NAME` module of Waybar |
| panel | What drops from a reading | `widgets/quick/panels/` |
| layer | A surface that belongs to no workspace, such as the bar or a menu | The layer shell, through `gtk4-layer-shell` |
| holder | A layer that has the keyboard to itself | `common/modal.py` |
| submap | A set of Hyprland's shortcuts. Exactly one is active | `binds.conf` |
| the scratchpad, the drop-down | Workspaces that lie over the others | `special:scratch`, `special:dropdown` |

### Colour

| Word | What it means | In the code |
|---|---|---|
| mode | A complete set of colours: a built-in one, a hue of your own, or IRIDIUM, whose hue drifts | `palette/spec.toml`, `themes.json` |
| token | One colour by its job: `fg`, `primary`, `warn` | [The table of tokens](../reference/colours.md) |
| template | A configuration file with tokens in it | `templates/`, `manifest.toml` |
| `current/` | The files rendered for the mode in use, which other files include | `~/.config/digitalis/current/` |
| fragment | A small file for one setting, sourced by Hyprland: gaps, a screen effect, performance mode | `effects.py`, under `fragment_lock` |

### Wallpaper

| Word | What it means | In the code |
|---|---|---|
| scene | A world drawn by code: rain, LiDAR, highway | `scenes.py`, `shaders.py`, `city.py`, `highway.py`, `scan.py`, `descent.py`, `board.py`, `field.py` |
| feed, mesh | A video and a 3D model of yours. Both are *sources* | `video.py`, `mesh.py` |
| effect | How a source is redrawn. The code says *look* | `looks/image/`, `looks/mesh/` |
| layer | An effect drawn over a scene or over another effect | `looks/layer/` |
| item | What is playing: a scene or a source, with its effect, layers and settings | `library.py` |
| playlist | Items in an order. The code says *reel* | `~/.config/digitalis/wall/reels/` |

### Tests

| Word | What it means | In the code |
|---|---|---|
| sandbox | A home and a runtime folder made up for one test | `tests/core/_sandbox.py` |
| nest | A Hyprland inside the test, with made-up screens | `tests/windows/nest.py` |
| sealed session | A whole login in a container that can't reach the machine | `tests/session/_rig.py` |

[All pages](../README.md)
