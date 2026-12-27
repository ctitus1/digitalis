# Architecture

Where each part of the code is, what starts it at login, what brings it back when it ends, and in which order the session closes.

Digitalis is a configuration for Hyprland, a command that runs and exits, and about a dozen programs that stay.
Hyprland draws the windows and reads the shortcuts. Waybar draws the bar. Everything else on the screen is a GTK 4 widget in Python.
[Concepts](concepts.md) has the words this page uses.

## The code

`~/.local/bin/digitalis` links to `bin/dg`, which loads `bin/digitalis` through Python's bytecode cache.
The other entry points in `bin/` are `prime-run` and `claude-statusline`.

| Directory | Where to make changes |
|---|---|
| `lib/digitalis/` | Commands and supervisors |
| `widgets/` | Widget directories and shared modules in `common/` |
| `config/` | Shortcuts, window rules and scripts of Hyprland; GameMode, portals, systemd and zsh |
| `templates/` | Generated configuration and output paths in `manifest.toml` |
| `palette/` | Colours, cursor, icons and GTK themes |
| `boot/` | [Boot and login artwork](../reference/lock.md#the-boot-screens), and the pictures of the lock screen |
| `install/` | Installation and removal |
| `docs/` | These pages. `docs.toml` lists them, and the areas of the code |
| `tests/` | [Tests](testing.md), one folder for each part of the desktop |
| `tools/` | `check`, `dev`, `docs` and `comments.py`, for whoever changes the code |

### `lib/digitalis`

`COMMANDS` in `cli.py` names the function for each command. A key press starts Python afresh, so only the module of that one command is imported.

The menus and the tests load `bin/digitalis` by its path instead. For them `whole.py` shows the package as one module, and a name that a test replaces
in it is replaced in every module.

A module may import from its own area and from those below it.
The areas are in [`docs.toml`](../docs.toml), and the check fails for an import that goes up.

<!-- facts: diagram name="areas" -->
```mermaid
flowchart TD
  accTitle: The areas of lib/digitalis. Each imports only from areas further down
  n0["<b>Entry</b><br>cli, whole"]
  n1["<b>Session</b><br>session, bootseq, watch, unseen, idle, closing, local_conf, doctor, update"]
  n2["<b>Menus</b><br>autostart, notes, menus, windows, status, games, docs"]
  n3["<b>Bar</b><br>bar, bar_text, bar_media, bar_modules, peek"]
  n4["<b>Wallpaper</b><br>wall, wall_core, wall_tools"]
  n5["<b>Modes</b><br>comfort, theme, switch, live, iridium, render, own, own_parts, looks, effects"]
  n6["<b>Lock</b><br>lock, guard"]
  n7["<b>Devices</b><br>night, display, pins, brightness, kbd, media, claude, ollama"]
  n8["<b>Residents</b><br>residents"]
  n9["<b>Core</b><br>base, checkout, commands, services, proc, hypr, relay, state, gpu, palette"]
  n0 --> n9
  n1 --> n2
  n1 --> n3
  n2 --> n4
  n2 --> n5
  n3 --> n5
  n4 --> n8
  n5 --> n6
  n5 --> n7
  n6 --> n9
  n7 --> n9
  n8 --> n9
```
<!-- /facts -->

<details>
<summary>Every module</summary>

<!-- facts: modules -->
| Area | Module | What it does |
|---|---|---|
| Entry | [`cli`](../../lib/digitalis/cli.py) | The command line: which function answers a command, its help, and the exit status |
|  | [`whole`](../../lib/digitalis/whole.py) | The package as one module, for the menus and the tests, which load bin/digitalis by its path |
| Session | [`session`](../../lib/digitalis/session.py) | The start of a session, and its end: log out, restart and shut down |
|  | [`bootseq`](../../lib/digitalis/bootseq.py) | The start-up check in a terminal (`digitalis bootseq`) |
|  | [`watch`](../../lib/digitalis/watch.py) | The session's watch: it restarts what has ended, and follows power, screens and edits |
|  | [`unseen`](../../lib/digitalis/unseen.py) | Let Steam stop drawing while its window can't be seen |
|  | [`idle`](../../lib/digitalis/idle.py) | Idle times: `digitalis idle`, and hypridle's configuration from the settings |
|  | [`closing`](../../lib/digitalis/closing.py) | Close a window (Super+Q), and quit the program that would stay on without one |
|  | [`local_conf`](../../lib/digitalis/local_conf.py) | Mistakes in the user's own Hyprland settings (~/.config/hypr/local.conf) that Hyprland keeps to itself |
|  | [`doctor`](../../lib/digitalis/doctor.py) | What is wrong with the desktop, and the command that repairs it (`digitalis doctor`) |
|  | [`update`](../../lib/digitalis/update.py) | Get the newest version of Digitalis into the checkout and install it (`digitalis update`) |
| Menus | [`autostart`](../../lib/digitalis/autostart.py) | The programs that start at login (`digitalis autostart`), as you, an app or Ubuntu set them to |
|  | [`notes`](../../lib/digitalis/notes.py) | Notifications: what they offer, what you missed, and Do not disturb (`digitalis notifications`, `digitalis dnd`) |
|  | [`menus`](../../lib/digitalis/menus.py) | The menus' rows, and the commands that open them |
|  | [`windows`](../../lib/digitalis/windows.py) | Commands that place windows (halves, equal shares), and those that keep one window per tool |
|  | [`status`](../../lib/digitalis/status.py) | `digitalis status`: the settings and what runs, as JSON |
|  | [`games`](../../lib/digitalis/games.py) | Steam's games on the discrete GPU: `prime-run` in each game's launch options |
|  | [`docs`](../../lib/digitalis/docs.py) | `digitalis docs`: open the documentation in the browser, and build it first if it is outdated |
| Bar | [`bar`](../../lib/digitalis/bar.py) | Keep Waybar running (`digitalis bar`) |
|  | [`bar_text`](../../lib/digitalis/bar_text.py) | What the bar's modules share: labels in Pango markup, colours, files to follow, the bar's end |
|  | [`bar_media`](../../lib/digitalis/bar_media.py) | The bar's now-playing module: a title that scrolls in the room it has (`digitalis waybar media`) |
|  | [`bar_modules`](../../lib/digitalis/bar_modules.py) | `digitalis waybar MODULE`: the bar's readings, as a stream or as one answer |
|  | [`peek`](../../lib/digitalis/peek.py) | Show the bar over a fullscreen window for a while (Super+Z), and find the layer it is on |
| Wallpaper | [`wall`](../../lib/digitalis/wall.py) | `digitalis wall`: scenes, videos, models, playlists and the library |
|  | [`wall_core`](../../lib/digitalis/wall_core.py) | The wallpaper's state, library and socket, which every `digitalis wall` command uses |
|  | [`wall_tools`](../../lib/digitalis/wall_tools.py) | `digitalis wall setup` and `wall bench`: faster video, and what the wallpaper costs |
| Modes | [`comfort`](../../lib/digitalis/comfort.py) | The size of text and of the pointer, and whether things move (`digitalis text`, `pointer`, `motion`) |
|  | [`theme`](../../lib/digitalis/theme.py) | `digitalis theme`: pick a mode or a hue, and keep saved modes |
|  | [`switch`](../../lib/digitalis/switch.py) | A mode switch: prepare everything slow, then recolour every surface in the same moment |
|  | [`live`](../../lib/digitalis/live.py) | The hue slider while it moves (`digitalis theme live`), and the steps of IRIDIUM's glide |
|  | [`iridium`](../../lib/digitalis/iridium.py) | IRIDIUM's glide round the spectrum (`digitalis drift`) |
|  | [`render`](../../lib/digitalis/render.py) | Fill the templates for a mode, and write every file that comes from them |
|  | [`own`](../../lib/digitalis/own.py) | The manifest of templates, the user's own ones included, and how each running app learns of a change |
|  | [`own_parts`](../../lib/digitalis/own_parts.py) | What the user adds to a file that Digitalis writes: notifications and the bar |
|  | [`looks`](../../lib/digitalis/looks.py) | What a mode sets besides rendered files: cursor, GTK theme, icons, fonts, X resources, btop |
|  | [`effects`](../../lib/digitalis/effects.py) | Screen effects, performance mode and window gaps: a setting and a Hyprland fragment for each |
| Lock | [`lock`](../../lib/digitalis/lock.py) | Lock the screen whatever fails, sleep only behind a lock, and draw the lock screen's pictures |
|  | [`guard`](../../lib/digitalis/guard.py) | The session's guard: the screen is locked before any sleep, however that comes about |
| Devices | [`night`](../../lib/digitalis/night.py) | Night light: warmer colours on the screens, by hand or between two times (`digitalis night`) |
|  | [`display`](../../lib/digitalis/display.py) | The screens: the panel, a second one beside it, and what Super+P picks (`digitalis display`) |
|  | [`pins`](../../lib/digitalis/pins.py) | Keep a pinned window from ending the session when its screen goes |
|  | [`brightness`](../../lib/digitalis/brightness.py) | The panel's brightness (`digitalis brightness`): steps, the idle dim and the way back |
|  | [`kbd`](../../lib/digitalis/kbd.py) | The keyboard's lighting (`digitalis kbd`): its layers and its daemon, widgets/kbd/kbd.py |
|  | [`media`](../../lib/digitalis/media.py) | What the bar shows as playing (`digitalis media`): its window, and the user's own player |
|  | [`claude`](../../lib/digitalis/claude.py) | The limits of the Claude plan (`digitalis claude-usage`): read, refresh, and Claude Code's hook |
|  | [`ollama`](../../lib/digitalis/ollama.py) | Local models: what Ollama holds in memory |
| Residents | [`residents`](../../lib/digitalis/residents.py) | Start, stop and restart the programs that stay, and the messages that show or hide a widget |
| Core | [`base`](../../lib/digitalis/base.py) | The paths, and what most modules need: failures, usage errors, files written whole |
|  | [`checkout`](../../lib/digitalis/checkout.py) | The Git checkout that the desktop runs from: which files in it are edited, and where such a change belongs |
|  | [`commands`](../../lib/digitalis/commands.py) | What `digitalis` can do: one record for each form of a command, in the order the help lists them |
|  | [`services`](../../lib/digitalis/services.py) | What runs while someone is logged in: one record for each program, in the order they start |
|  | [`proc`](../../lib/digitalis/proc.py) | Other programs: run them, start and stop the ones that stay, signal them, show notifications |
|  | [`hypr`](../../lib/digitalis/hypr.py) | Requests to Hyprland for the commands, over widgets/common/hypr.py |
|  | [`relay`](../../lib/digitalis/relay.py) | Commands from outside the desktop: over ssh, from cron, a timer or a text console |
|  | [`state`](../../lib/digitalis/state.py) | The settings, in state.json and themes.json: checked when read, with one writer at a time |
|  | [`gpu`](../../lib/digitalis/gpu.py) | Which GPU does what: what Hyprland opens, what apps and widgets see, and whether it sleeps |
|  | [`palette`](../../lib/digitalis/palette.py) | The colours of the modes: the built-in ones, and those that are built from a hue |
<!-- /facts -->

</details>

### `widgets/common`

What several widgets share. Look here before you write a helper.

<!-- facts: common -->
| Module | What it does |
|---|---|
| [`apps`](../../widgets/common/apps.py) | The name of an app from its window's class: "com.mitchellh.ghostty" is Ghostty |
| [`arrange`](../../widgets/common/arrange.py) | Where the screens lie on the desktop: their rectangles, and how one is put against the others |
| [`binds`](../../widgets/common/binds.py) | Shortcuts as people read them: from binds.conf, with the names of keys, grouped into rows |
| [`cards`](../../widgets/common/cards.py) | How long a notification stays, in milliseconds |
| [`cava`](../../widgets/common/cava.py) | The speakers' sound as a spectrum: each widget that shows it runs a cava of its own |
| [`charge`](../../widgets/common/charge.py) | The mark for the charger: a bolt while it charges, a plug when it's full or held at a limit |
| [`claudeuse`](../../widgets/common/claudeuse.py) | The limits of the Claude plan as last read, kept in one file for everything that shows them |
| [`current`](../../widgets/common/current.py) | The settings and the colours as they are now, for what a widget draws: state.json and palette.json |
| [`dark`](../../widgets/common/dark.py) | Says which screens are off, so that what draws on them can stop |
| [`dgpu`](../../widgets/common/dgpu.py) | The state and load of the discrete GPU, read without keeping the card awake |
| [`dimmed`](../../widgets/common/dimmed.py) | What the brightness keys, the idle dim and the way back from it share, in the runtime folder |
| [`env`](../../widgets/common/env.py) | The environment of a resident widget |
| [`find`](../../widgets/common/find.py) | What a typed word finds, for every search field: accents, mistyped words and whole questions |
| [`hw`](../../widgets/common/hw.py) | What the machine has: GPUs and which one drives the screens, power, backlight, sensors, network |
| [`hypr`](../../widgets/common/hypr.py) | Requests to Hyprland, and its events: the socket that `hyprctl` uses and the event socket |
| [`igpu`](../../widgets/common/igpu.py) | How hard the integrated GPU works, and for which programs |
| [`jobs`](../../widgets/common/jobs.py) | Programs and slow work beside the main loop, which must never wait for either |
| [`keep`](../../widgets/common/keep.py) | GLib callbacks that stay after an error in them |
| [`labels`](../../widgets/common/labels.py) | The names of modes, wallpapers and effects, and how readings are written, the same everywhere |
| [`layout`](../../widgets/common/layout.py) | What the keys type on the user's keyboard layout, for the shortcuts that name one |
| [`mediawin`](../../widgets/common/mediawin.py) | Which window is playing, for the bar's title (`digitalis media focus`) and the media panel |
| [`modal`](../../widgets/common/modal.py) | Keep the keys and the shortcuts with what is in front |
| [`motion`](../../widgets/common/motion.py) | Whether things may move: one answer for GNOME's setting for less motion and for performance mode |
| [`notify`](../../widgets/common/notify.py) | Notifications with buttons that wait for a click, sent over D-Bus |
| [`ollama`](../../widgets/common/ollama.py) | Ollama, for the command, the AI panel and the console: where it listens, and questions to it |
| [`paint`](../../widgets/common/paint.py) | Colours and rectangles in the form that GTK and cairo take them |
| [`panels`](../../widgets/common/panels.py) | The panels of the bar: their names, titles and widths, and which reading opens each one |
| [`paste`](../../widgets/common/paste.py) | Pasting into a password field, only while it is the field that the paste was meant for |
| [`pixels`](../../widgets/common/pixels.py) | Layouts that put cards on whole device pixels, for sharp 1 px borders at a fractional scale |
| [`procs`](../../widgets/common/procs.py) | One process, as /proc has it: its name, its command line, its parent and when it began |
| [`protocol`](../../widgets/common/protocol.py) | What can be sent to a widget: the words of the sockets and FIFOs, JSON requests and signals |
| [`recursor`](../../widgets/common/recursor.py) | Has Hyprland draw the pointer again after a mode switch, in the new cursor theme |
| [`resident`](../../widgets/common/resident.py) | What each resident widget needs: signals, its PID file, new colours in one frame, spoken names |
| [`runfiles`](../../widgets/common/runfiles.py) | The files that say a resident runs and how to reach it: RUN/&lt;name>.pid and RUN/&lt;name>.sock |
| [`scrim`](../../widgets/common/scrim.py) | The dimming behind a menu or the console: a layer of its own, which fades while the card has long gone |
| [`settings`](../../widgets/common/settings.py) | state.json: each setting with its default, what it can be, what it is for and what sets it |
| [`sheets`](../../widgets/common/sheets.py) | Loads a widget's style sheet with its text as large as GNOME's setting asks (`digitalis text`) |
| [`sleeping`](../../widgets/common/sleeping.py) | The lock that keeps the machine from going to sleep while a password opens the session |
| [`sound`](../../widgets/common/sound.py) | Tells when a program starts to play, on any output, by listening to the sound server |
| [`steamgpu`](../../widgets/common/steamgpu.py) | Steam's launch options, edited so that every game runs on the discrete GPU by `prime-run` |
| [`still`](../../widgets/common/still.py) | Hears the next input, so that what asks where the pointer is can stop asking while nobody is there |
| [`tabs`](../../widgets/common/tabs.py) | The bar's workspace tabs: what each one shows, and how they share the room there is |
| [`wayland`](../../widgets/common/wayland.py) | A small Wayland client in plain Python, for what GTK has no call for |
| [`which_layout`](../../widgets/common/which_layout.py) | The keyboard layout, named beside a password field: a password typed in the wrong one is refused |
| [`words`](../../widgets/common/words.py) | The one server for the sockets of the widgets: overview, quick, snap, zones and the console |
| [`x11`](../../widgets/common/x11.py) | Questions to the X server, for what Hyprland doesn't tell about XWayland's windows |
| [`xpopup`](../../widgets/common/xpopup.py) | Whether an X11 window is a menu, a tooltip or a hover card, which the user can't move or resize |
<!-- /facts -->

Anything that looks at the second graphics card (the discrete GPU) goes through `dgpu`, because looking the usual way
[wakes it](../reference/hardware.md#how-the-gpu-sleeps).

### Larger widgets

- In `quick/panels/`, start with `registry` for panel definitions, `app` for the shared window and `hover` for pointer behaviour.
  Build a panel from `base`, `ui` and `values`, as [the recipe](recipes.md#add-a-panel) does.
  Take warning levels from `common/labels.py`, which the bar and fastfetch templates must match.
- In `overview/`, `overview` handles interaction, `cards` lays out windows, `capture` takes their pictures and `view` draws them.
- In `snap/`, `snap` controls the capture toolbar, `frames` freezes screens, `marks` draws on them, `record` runs recorders and `files` saves captures.
- In `zones/`, `zones` tracks drags, `edges` controls resizing and `overlay` draws the targets.
  `tiles` finds splits and `place` also serves `digitalis snap`.
- In `menu/`, `menu` holds the launcher and the lists, and `card` draws every menu. Two faults of GTK 4.22 show there: a label that may shorten
  cuts capitals with letter spacing although they fit, and `Gtk.ListBox.remove_all()` takes the placeholder away with the rows.
- `wall/` has [a page of its own](wallpaper-engine.md).
  The wallpaper manager is an ordinary window in `wall/manager.py` and `wall/manage/`.
  A text field that is removed while it has the keyboard can end a GTK 4.22 program on Wayland. Take the keyboard from it first, with `set_focus(None)`.

## The processes

Hyprland starts the first programs, from the `exec-once` lines in `config/hypr/hyprland.conf`. `digitalis session` is one of them and starts the rest.

<!-- facts: diagram name="login" -->
```mermaid
flowchart LR
  accTitle: Hyprland starts the first programs. One of them, digitalis session, takes the numbered steps in order
  n0["<b>Hyprland</b><br>hyprland.conf"]
  n1["<b>dbus-update-activation-environment</b>"]
  n2["<b>digitalis session</b>"]
  n3["<b>digitalis bar</b>"]
  n4["<b>mako</b>"]
  n5["<b>playerctld</b>"]
  n6["<b>digitalis idle apply</b>"]
  n7["<b>At every login</b><br> 1 afresh<br> 2 render_all<br> 3 tell_started<br> 4 drop_lost_plugins<br> 5 check_hyprland<br> 6 apply_font_rendering<br> 9 thaw start<br>10 modal start<br>11 clip start<br>12 menus start<br>14 quick start<br>15 zones start<br>16 overview start<br>17 shot start<br>18 hud start<br>19 osd start<br>21 auth start<br>22 autostart"]
  n8["<b>If its setting is on</b><br> 7 drift_start<br> 8 bootseq<br>13 wall on<br>20 kbd"]
  n0 --> n1
  n0 --> n2
  n0 --> n3
  n0 --> n4
  n0 --> n5
  n0 --> n6
  n2 --> n7
  n2 --> n8
```
<!-- /facts -->

These programs run from then on. A supervisor and the program that it starts have a row each.

<!-- facts: services at="login" -->
| Program | What it is | Command |
|---|---|---|
| `hypridle` | Dims, locks and sleeps after a time without input | `digitalis idle apply` |
| `mako` | Notifications |  |
| `bar` | Runs Waybar, and starts it or the watch again when one ends | `digitalis bar` |
| `waybar` | The bar | `digitalis bar` |
| `idle` | The session's watch: starts again what has died, and follows the charger, the battery and the screens | `digitalis idle apply` |
<!-- /facts -->

In `session.py`, `cmd_session` ends performance mode, renders the saved mode under `theme_lock`, sets which graphics card apps see, and reloads Hyprland.
It starts `modal` before the menus, so that the keyboard is guarded when the first one opens.

Then it starts these in order, the ones with a setting only if that is on:

<!-- facts: services at="session" -->
| Program | What it is | Command | Setting |
|---|---|---|---|
| `thaw` | Wakes terminals that stay frozen after a change of workspace. Hyprland 0.55 has no need of it | `digitalis thaw start` |  |
| `modal` | Gives the shortcuts back when a menu dies while it has the keyboard | `digitalis modal start` |  |
| `clip` | Puts what is copied into the history, and keeps it when its program ends | `digitalis clip start` |  |
| `menu` | The launcher, the cheat sheet and every menu | `digitalis menus start` |  |
| `wall` | The wallpaper | `digitalis wall on` | `wall_on` |
| `quick` | The panels that open from the bar | `digitalis quick start` |  |
| `zones` | Drag zones, the edges of windows, and the shortcuts that move or resize one | `digitalis zones start` |  |
| `overview` | The window overview, hidden until Super+Tab | `digitalis overview start` |  |
| `snap` | Screenshots and recordings, hidden until Print Screen | `digitalis shot start` |  |
| `hud` | The system console, hidden until Super+D | `digitalis hud start` |  |
| `osd` | The card for volume, brightness, the microphone and Caps Lock | `digitalis osd start` |  |
| `kbd` | The keyboard's lighting | `digitalis kbd` | `kbd_on` |
| `auth` | The administrator's password prompt | `digitalis auth start` |  |
<!-- /facts -->

On a computer with few processors they take turns: no more start at a time than there are processors, so the launcher and the wallpaper are there first.
With enough of them, all start at once. The start-up check comes before them, if it's on. The [programs at login](../guides/settings.md#start-a-program-when-you-log-in) come last, once the bar has a place for
their icons. systemd makes a service of each file, and `autostart.py` picks the ones to start and gives them the environment that an app gets from a key.
Each step goes through `begin`, which reports an exception and goes on, so a broken widget doesn't keep the others from starting.

These start only when something asks for them, and so does the wallpaper manager, an ordinary window:

<!-- facts: services at="demand" -->
| Program | What it is | Command |
|---|---|---|
| `peek` | Holds the bar over a fullscreen window, from Super+Z on | `digitalis peek` |
| `auth-watch` | Starts the password prompt again when it crashes | `digitalis auth start` |
| `drift` | Moves IRIDIUM's hue, while that is the mode | `digitalis drift` |
| `keys` | The cheat sheet, when the menus aren't running | `digitalis keys` |
| `lock` | Keeps a lock screen up until the password is right | `digitalis lock` |
<!-- /facts -->

The tables are filled from [`services.py`](../../lib/digitalis/services.py), one record for each program. `residents.service()` starts, restarts and stops by it,
and the watch, a mode switch and the doctor read it too. Their order in the file is the one at login.

### The session's watch

`digitalis idle watch` in `watch.py` looks at the session every few seconds, and at once when the kernel reports a change of power.
It starts again what has ended, the bar's supervisor included.
In return, `bar.py` starts the watch again if that has ended.

The kernel tells the watch at once when a resident ends, through a pidfd for each.
The watch looks again a second later, so that one which is only being restarted is left alone, and writes what it starts to `events.jsonl`.
A resident gets time to start, and after repeated failures the tries come further apart.

It keeps the programs that have `watched` in their record.
A service that you turned off stays off: `resident_wanted` reads the saved settings and the `NAME.off` markers that commands such as `digitalis zones off` leave.

Waybar and the administrator password prompt have their own supervisors.
The bar supervisor gives up after repeated quick exits.
After a screen change, it also ends and restarts a Waybar that has locked up: one that stands still, or keeps a core busy while a screen has no bar.
Before handing over to hyprpolkitagent, `residents.auth_watch` checks that the same systemd invocation stays active.

The watch inhibits logind's handling of the power key so a short press can open the Power menu.
It manages [idle inhibition](../reference/lock.md#idle-timing), runs the [sleep guard](lock-and-sleep.md#the-sleep-guard) and checks for [abandoned locks](lock-and-sleep.md#when-to-replace-a-lock-screen).
Each check runs by itself, so a battery that can't be read doesn't stop a restart.

XWayland apps never hear that their window can't be seen, so Steam would keep drawing on a hidden workspace.
`pins.py` runs in the watch and keeps a window that is pinned to a TV from ending the session when that is unplugged
([0036](../decisions/0036-pinned-windows.md)).

`unseen.py` runs in the watch and gives Steam's windows the X11 state of a minimised window, `_NET_WM_STATE_HIDDEN`, while they are out of view.
It takes the state back as soon as a window returns.

It has a few smaller jobs, because it's the one program that is always there:

- When the charger comes or goes, Ghostty's cursor trail is switched and the battery is looked at for a warning.
- `HyprConfigWatch` reloads Hyprland when you save `hyprland.conf` or a file it names, once for several saves in a row. The generated files under
  `current/` don't count, or every change of colour would be a reload.
- `DisplayWatch` writes `display.conf` when a screen comes or goes, and the watch empties it once Hyprland has gone.
- `games_watch` adds `prime-run` to the [games](../guides/games.md) that need it, while Steam is closed.
- `trim_hypr_log` keeps Hyprland's log small. The log is in memory, and the display backend (aquamarine) adds about 40 MB a day
  even with `debug:disable_logs` on. Once it takes up 4 MB, all but the last megabyte is freed: `ls` still shows the full
  length, `du` what is left. With logging on, the log is left alone.

### The doctor

`digitalis doctor` compares the running session with the tables that started it, and changes nothing.

- **Programs**: `services.py` says which should run and which folders their code comes from. One with a socket has 2 seconds to answer `ping`.
  A program is old if a file in those folders was saved after it started.
- **Files**: `settings.py` has the keys and what they can be, `[[file]]` in `templates/manifest.toml` where each link leads, and `packages.txt` the packages.
- **Commands**: every finding names the one that repairs it, and `tests/core/test_doctor.py` checks that it exists.

`tests/session/test_doctor.py` makes eleven faults in a sealed session, one at a time, and repairs each with the command it was given.

### One of each

A PID file can outlive its process, and the kernel uses a number again. So call `proc.running_pid` before you signal a widget: it compares the script
and its arguments in `/proc`.

Two calls at the same moment, such as a key pressed twice, mustn't start two of a kind. `start_daemon` in `proc.py` takes `NAME.lock` and hands it to
the new process, which has it for as long as it lives. `NAME.start` makes the callers take turns meanwhile. A supervisor takes its own lock, with
`single_instance`, and the password prompt gets one from its supervisor.

The lock says what runs, and the PID file only how to reach it quickly. If the lock is held and the PID file names no such process:

- Under 10 seconds, the program is still starting.
- After that, `found_again` looks in `/proc` for the process that runs this program and has the lock, and writes its PID file again. The session's watch
  does this at its next look, and so does a second start.
- If there is no such process, a child of a dead one has the lock, and the file is replaced.

`copies` finds every process that has the lock, also one whose lock file was replaced or removed. A stop or restart ends them all, a start ends those left
over, and the doctor reports two of one. A render by the same script, a test with its own `XDG_RUNTIME_DIR` and a sealed session have another lock or none.

A widget writes its PID with `common/runfiles.py` before it calls `listen`. `write_pid` ends the process if another live one has the lock, so a widget that
was started by hand can't take over the files of the real one. A widget also exits if it can't have its socket. Only the wallpaper goes on without.
At the end, `drop_pid` looks under `pids.lock` whether the PID file and the socket are still its own before it removes them. Otherwise a widget that ends
late would cut off the one that replaced it.

### The end of the session

Told to exit with windows open, Hyprland 0.53 crashes: it unloads the title bar plugin first, and the windows still refer to it. So
`digitalis session end HOW` closes them before it lets Hyprland go. `session_end` in `session.py` does it in a process of its own, because the terminal or
menu it was asked from is about to close.

0. If it was given a command (`session end reboot -- COMMAND`), that runs. If it fails or has no answer after 60 seconds, nothing else happens.
1. Animations go off, so that a closed window is gone at once. If Hyprland doesn't say which windows are open, nothing is closed and the session stays.
2. Every window is asked to close. If some are left, it goes on once they have closed, or ends them if that is
   [chosen](../reference/lock.md#log-out-restart-or-shut-down). `common/notify.py` compares the notification's ID and the server's owner on D-Bus, because a restarted server counts from the start again.
3. A restart or shutdown is scheduled a few seconds ahead, before anything is stopped. If the system refuses, the firmware flag is taken back and the
   session stays.
4. The programs that started at login are ended. The supervisors stop, then the widgets, so that nobody starts them again, and Waybar, hypridle and mako. The keyboard lighting notices the end by
   itself.
5. The desktop portals stop, and `WAYLAND_DISPLAY` and `HYPRLAND_INSTANCE_SIGNATURE` leave systemd's user environment, or the next login would inherit
   them. Then `start-hyprland` and Hyprland are killed, because Hyprland crashes when it exits by itself ([why](../decisions/0007-end-of-session.md)).
6. Once Hyprland and `start-hyprland` have gone, the restart is asked for again, and now at once. Done earlier, logind would end the session under a
   Hyprland that still runs, and `start-hyprland` would crash. The schedule from step 3 is there in case Hyprland doesn't go.

[All pages](../README.md)
