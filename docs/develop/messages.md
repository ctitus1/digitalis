# State and messages

How a setting is saved, and every word, request and signal that the programs of Digitalis send each other.

A message says what to do now. What must still be true after a restart is in a file.

## State

`~/.config/digitalis/state.json` has [every setting](../reference/settings.md), and `themes.json` the modes you saved.
`SETTINGS` in [`common/settings.py`](../../widgets/common/settings.py) has a line for each: its default, what it can be, what it's for and which command sets it.

- `clean()` there gives the default for a setting that is missing or malformed. Every reader goes through it: a widget with `read()`,
  a command with `load_state()` in `state.py`, which also asks `themes.json` for the saved modes.
  Before a damaged file is written over, `keep_broken` keeps a copy with `.broken` at the end of its name.
- Read with `load_state(sure=True)` where the answer decides something that lasts. An error of the disk then raises `Unread` instead of looking like a default.
- `write_atomic` writes a file under another name and renames it, so a reader sees the old one or the new one. If a write fails, the old one stays.

### Change a setting

Three locks are always taken in this order, so no two programs wait for each other:

1. `theme_lock` (`theme.lock`), for a change of mode and for `themes.json`.
2. `state_change()` (`state.lock`). Write with `with state_change() as st:`, which reads the file again and saves it at the end.
   Keep slow work outside. An exception inside the block means that nothing is written.
3. `fragment_lock` (`fragments.lock`), for the small files that Hyprland and Ghostty source: `gaps.conf`, `perf.conf`, `fx.conf`, `display.conf`, `gpu.conf`
   and `ghostty-smear`. Release `state.lock` before, and read the state again inside, so that the last writer writes the latest settings.

Whoever wrote a fragment reloads the program after releasing the lock, because a later writer may find nothing changed.
In a running session, `display.conf` is written by `display_sync()` alone.

## Runtime files

Beside the [PID files](architecture.md#one-of-each) and [sockets](#the-messages), the runtime folder holds what lasts until the logout.
[Cache and runtime files](../reference/files.md#cache-and-runtime-files) lists it, with the program that writes each file.
`templates/manifest.toml` has a `[[file]]` record for every file that is written without a template, and a test logs in and looks for others.

Each resident has a log there, `NAME.log`. `proc.open_log` cuts a large one and adds the time of each start.
The menus and Waybar begin a new log when they start.

## The messages

Sockets, FIFOs and other runtime files are in `$XDG_RUNTIME_DIR/digitalis/`.
Without a runtime folder, `base.py` and `common/env.py` use `$XDG_CACHE_HOME/digitalis/run/`, normally `~/.cache/digitalis/run/`.

The scripts in `config/hypr/scripts/` send one message per FIFO line or plain socket connection.
Each message below is a word and its arguments.
`common/protocol.py` lists them, and `tests/core/test_protocol.py` fails when a script, a command or a widget uses another.

<!-- facts: diagram name="messages" -->
```mermaid
flowchart LR
  accTitle: Keys and the bar reach the widgets through small scripts and the digitalis command
  n0["<b>Hyprland and Waybar</b><br>binds.conf<br>waybar-config.jsonc"]
  n1["<b>menu.sh</b>"]
  n2["<b>digitalis</b>"]
  n3["<b>dg.sh</b>"]
  n4["<b>hwkeys.sh</b>"]
  n5["<b>wall/manage</b>"]
  n6["<b>menu</b><br>menu.fifo, menu.sock"]
  n7["<b>osd</b><br>osd.fifo"]
  n8["<b>overview</b><br>overview.sock"]
  n9["<b>quick</b><br>quick.sock"]
  n10["<b>snap</b><br>snap.sock"]
  n11["<b>wall</b><br>wall.sock"]
  n12["<b>zones</b><br>zones.sock"]
  n0 --> n1
  n0 --> n2
  n0 --> n3
  n0 --> n4
  n1 --> n6
  n2 --> n6
  n3 --> n7
  n4 --> n7
  n2 --> n7
  n3 --> n8
  n2 --> n8
  n3 --> n9
  n2 --> n9
  n3 --> n10
  n2 --> n10
  n2 --> n11
  n5 --> n11
  n3 --> n12
  n2 --> n12
```
<!-- /facts -->

One server, `common/words.py`, reads every socket in the table below.
It never waits for a client: one that says nothing is dropped after a second, and the others are served meanwhile.
It closes the connection before the word is handled, so nothing tells the sender how that went.
Only `ping` and an unknown word get an answer, a line of JSON.
A `ping` that isn't answered in 2 seconds means that the widget runs but is stuck.

The kernel takes a word for a widget that hangs, so the sender can't tell. `dg.sh`, `menu.sh` and `digitalis` therefore send a `ping` after the word of a key.
If no answer comes, `heard()` in `lib/digitalis/residents.py` looks closer. A widget whose main thread did nothing for 3 seconds, or was busy for 10,
is ended, and a new one does what the key asked for. Time in which Hyprland stands still doesn't count.
The word is never sent again to the same widget: one that was only busy still reads the first.

<!-- facts: messages -->
| Endpoint | Message | What it does |
|---|---|---|
| `menu.fifo` | `launcher` | Open the launcher, or close it if it's open |
| `menu.fifo` | `apps` | The same as `launcher` |
| `menu.fifo` | `run` | Open the launcher at its commands |
| `menu.fifo` | `windows` | Open the launcher at the open windows |
| `menu.fifo` | `emoji` | Open or close the emoji picker |
| `menu.fifo` | `keys` | Open or close the cheat sheet |
| `menu.fifo` | `win` | Open or close the options of the focused window |
| `menu.fifo` | `titlebar` | The same, at the pointer, which is on the title bar's button |
| `menu.fifo` | `menu` | Open or close the Digitalis menu |
| `menu.fifo` | `power` | Open or close the power menu |
| `menu.fifo` | `clip` | Open or close the clipboard history |
| `menu.fifo` | `close` | Close whichever menu is open |
| `overview.sock` | `toggle` | Open or close the overview |
| `overview.sock` | `open` | Open it |
| `overview.sock` | `close` | Close it |
| `overview.sock` | `ping` | Answer `{"ok": true}` once the main loop has a moment |
| `quick.sock` | `toggle PANEL` | Open a panel until it's closed. Told again, close it |
| `quick.sock` | `peek PANEL` | Open a panel as resting the pointer on the bar does |
| `quick.sock` | `hush KEY` | Wait for the pointer to rest again before this module's panel opens |
| `quick.sock` | `close` | Close the panel, and keep it closed until the pointer leaves its module |
| `quick.sock` | `ping` | Answer `{"ok": true}` once the main loop has a moment |
| `snap.sock` | `toggle [shot\|rec] [area\|screen\|window]` | Open or close the capture toolbar, or stop a recording |
| `snap.sock` | `open [shot\|rec] [area\|screen\|window]` | Open the toolbar and leave it open, or stop a recording |
| `snap.sock` | `screen` | Capture the screen under the pointer |
| `snap.sock` | `window` | Capture the focused window |
| `snap.sock` | `stop` | Stop a recording |
| `snap.sock` | `quit` | Finish a recording and exit |
| `snap.sock` | `ping` | Answer `{"ok": true}` once the main loop has a moment |
| `zones.sock` | `snap l\|r\|u\|d` | Put the focused window on that half. Told again, maximise it |
| `zones.sock` | `equalize` | Even out the tiles |
| `zones.sock` | `zones` | Read again whether drag zones are on |
| `zones.sock` | `ping` | Answer `{"ok": true}` once the main loop has a moment |
| `hud.sock` | `ping` | Answer `{"ok": true}` once the main loop has a moment |
| `osd.fifo` | `vol PCT MUTED\|none` | Show the volume. MUTED is 0 or 1. `none`: there is no output |
| `osd.fifo` | `mic MUTED\|none` | Show whether the microphone is muted. `none`: there is none |
| `osd.fifo` | `light PCT` | Show the level of the keyboard's light |
| `osd.fifo` | `brt up\|down\|show` | Step the brightness and show it, or only show it |
| `osd.fifo` | `caps` | Show Caps Lock, read from Hyprland a moment later |
| `osd.fifo` | `layout` | Go to the next keyboard layout and show its name |
| `osd.fifo` | `dnd 0\|1` | Show whether Do not disturb is on |
| `osd.fifo` | `disp [show]` | Show the screen arrangements, or step to the next one |
| `osd.fifo` | `scratch [away]` | Say that the scratchpad is empty, or stop saying it |
| `osd.fifo` | `quit` | Exit |
<!-- /facts -->

The menu process takes `menu.only` and opens the FIFO before publishing its PID so early requests can wait there.
In `snap.py`, repeating `toggle` for the same capture mode closes the tool, while `open` keeps it visible.

## JSON requests

Two sockets take a line of JSON and answer with one. Keep the connection open for the answer.

<!-- facts: requests -->
| Endpoint | Request | What it does |
|---|---|---|
| `menu.sock` | `{"op": "show", "name": "demo", "tag": "PICK ONE", "rows": [{"label": "First"}, {"label": "Second"}]}` | Show these rows. The answer comes with the pick: `{"pick": 0}`, or `{"pick": null}` if the menu was closed |
| `menu.sock` | `{"op": "open", "what": "launcher"}` | Take a word of `menu.fifo` |
| `menu.sock` | `{"op": "close"}` | Close the menu |
| `menu.sock` | `{"op": "state"}` | Tell what is open, searched for and selected |
| `menu.sock` | `{"op": "ping"}` | Answer `{"ok": true}` |
| `wall.sock` | `{"preview": {"kind": "scene", "scene": "lidar"}}` | Show a wallpaper without saving it |
| `wall.sock` | `{"preview": null}` | End the preview |
| `wall.sock` | `{"reel": "next"}` | Play the next item of the playlist |
| `wall.sock` | `{"reel": "prev"}` | Play the previous one |
| `wall.sock` | `{"status": true}` | Tell what is playing, and how fast it's drawn |
| `wall.sock` | `{"bench": {"secs": 20, "offscreen": false}}` | Time each screen's frames, then answer |
<!-- /facts -->

The menu closes its connection after replying.
Disconnecting cancels a pending choice.
A second `show` with the same non-empty name closes the card.

The wallpaper accepts multiple requests per connection.
Preview kinds are `scene`, `feed`, `mesh` and `reel`.
The preview ends on disconnection or after about 2 minutes of silence from that client.

## Signals

`proc.tell` sends user signals only to processes that catch or ignore them, protecting widgets during start-up.
Take one with `resident.on_signal(sig, handler, stay=True)`. A plain GLib callback is gone after its first exception.

<!-- facts: signals -->
| Signal | To | What it does |
|---|---|---|
| `SIGUSR2` | `hud`, `quick`, `zones`, `auth`, `overview`, `menu`, `keys`, `snap`, `osd` | Read the colours again |
| `SIGUSR2` | `wall`, `kbd` | Read the colours and the settings again |
| `SIGUSR2` | `ghostty`, `btop`, `cava` | Read the configuration again. btop does from 1.3 on |
| `SIGUSR1` | `kitty`, `nvim` | Read the configuration again |
| `SIGUSR1` | `hud` | Open or close the system console |
| `SIGUSR1` | `quick` | Have the pointer drawn in the new cursor theme |
| `SIGUSR1` | `wall` | Hold the wallpaper still |
| `SIGUSR1` | `kbd`, `idle` | Read the settings again |
| `SIGUSR1` | `peek` | Bring the bar over a fullscreen window, or put it back |
| `SIGUSR1` | `waybar` | Change between the bar's two layers. Only `peek` sends it |
| `SIGRTMIN+1` | `waybar` | Read **CLAUDE** again |
| `SIGRTMIN+2` | `waybar` | Run the user's own readings again |
| `SIGRTMIN+7` | `waybar` | Read **KBD** again |
| `SIGRTMIN+11` | `waybar` | Count the screens again |
| `SIGRTMIN+8` | `waybar` | Read **PERF** again |
| `SIGRTMIN+9` | `waybar` | Read the mode tab again |
| `SIGRTMIN+10` | `waybar` | Read the recording's time again |
<!-- /facts -->

`SIGTERM` ends a resident. `snap` finishes a recording first.

When performance mode ends, `SIGUSR2` also restores wallpaper and lighting behaviour from state.
The volume card watches `palette.json` instead, so a switch sends it nothing.
Only the cava in your terminal gets a signal. It would make the widgets' own cava processes start their analysis again.

[All pages](../README.md)
