# Upgrading Hyprland

What a new Hyprland breaks here, what it makes unnecessary, and the order to go through it.

Digitalis is written for Hyprland 0.53, the version of Ubuntu 26.04. `HYPRLAND_TESTED` in `lib/digitalis/session.py` says so, and the login warns about another one.
[Supported versions](../reference/hardware.md#supported-versions) tells the user.

## What later versions change

Read the release notes of each version in between. These changes are known:

| From | Change | What it touches |
|---|---|---|
| 0.54 | Some dispatchers and options have other names, or are gone | `config/hypr/`, and every `dispatch` and `keyword` in `lib/` and `widgets/` |
| 0.55 | [The configuration can be written in Lua](https://hypr.land/news/26_lua/). With one, `keyword` doesn't work and `dispatch` takes a call in Lua | The fragments in `current/`, and `hypr.py` in `widgets/common` and `lib/digitalis` |
| 0.55 | A window gets one state in each burst | `thaw` has nothing left to do, and ends by itself |
| 0.57 | Files in `.conf` aren't read any more | All of `config/hypr/`, the templates that Hyprland sources, and the user's `local.conf` |
| 0.57 | A new cursor theme is drawn at once | `common/recursor.py` has nothing left to do, and does nothing by itself |

## The order

1. Start the new Hyprland away from your session: `python3 tests/windows/nest.py` runs whatever `Hyprland` is in the `PATH`, with the configuration of this checkout.
   Then `hyprctl configerrors` in there lists the options it doesn't know.
2. Run `tools/check windows`, then `tools/check session`. The first failures are usually renamed dispatchers.
3. Go through [what is worked around](#what-is-worked-around). Take one out, run the tests that its record names, and try it by hand. Keep it out if nothing fails.
4. Check the title bars. A plugin works only with the exact Hyprland it was built for. Ubuntu's packages of the two match, and `install/plugins.sh` installs them.
   With a Hyprland from elsewhere there are no title bars until someone builds the plugin for it.
5. Look at a mode switch, a drag, the overview, the lock and the logout by hand. [What no rig shows](testing.md#what-no-rig-shows) applies most here.
6. Set `HYPRLAND_TESTED`, and correct the version in the comments of the workarounds that stay.

A new GTK, Waybar or Ghostty goes the same way. The first column below says whose limit each one is.

## What is worked around

This table comes from the `WORKAROUND` comments in the code. [Writing](writing.md#workarounds) has their form.

<!-- facts: workarounds -->
| What the other program does | Seen on | Worked around in | Why |
|---|---|---|---|
| Waybar ends its modules' commands on a reload or a normal exit, but not when it crashes. | waybar 0.15 | [`lib/digitalis/bar.py`](../../lib/digitalis/bar.py) | [0026](../decisions/0026-when-waybar-hangs.md) |
| Waybar can lock up for good when a screen comes or goes, and then no screen gets a bar. | waybar 0.15 | [`lib/digitalis/bar.py`](../../lib/digitalis/bar.py) | [0026](../decisions/0026-when-waybar-hangs.md) |
| Waybar leaves some 20 files open each time a screen goes, and ends at 1024, the limit of a login. | waybar 0.15 | [`lib/digitalis/bar.py`](../../lib/digitalis/bar.py) | [0026](../decisions/0026-when-waybar-hangs.md) |
| A window that is asked to close shows empty for up to 2 s. | steam | [`lib/digitalis/closing.py`](../../lib/digitalis/closing.py) | [0016](../decisions/0016-closing-steam.md) |
| Hyprland announces a screen that stops mirroring without place and size. | hyprland 0.53 | [`lib/digitalis/display.py`](../../lib/digitalis/display.py) | [0027](../decisions/0027-second-screen.md) |
| When a reload moves a screen, as when the one beside it is switched off, its layers stay where they were until the next reload. | hyprland 0.53 | [`lib/digitalis/display.py`](../../lib/digitalis/display.py) | [0027](../decisions/0027-second-screen.md) |
| It follows such a line until it crashes, and all open work goes with it. | hyprland 0.53 | [`lib/digitalis/local_conf.py`](../../lib/digitalis/local_conf.py) | [troubleshooting](../guides/troubleshooting.md#digitalis-doesnt-start) |
| A new theme is drawn only when an app asks for another shape, so a resting pointer would keep the old colours. | hyprland&lt;0.57 | [`lib/digitalis/looks.py`](../../lib/digitalis/looks.py) | [hyprwm/Hyprland#16036](https://github.com/hyprwm/Hyprland/issues/16036) |
| A layer that moves under a fullscreen window becomes invisible, and stays so behind a translucent one. | hyprland 0.53 | [`lib/digitalis/peek.py`](../../lib/digitalis/peek.py) | [0014](../decisions/0014-bar-over-fullscreen.md) |
| It crashes when the screen of a pinned window goes. | hyprland 0.53 | [`lib/digitalis/pins.py`](../../lib/digitalis/pins.py) | [0036](../decisions/0036-pinned-windows.md) |
| If logind ends the session while Hyprland runs, start-hyprland crashes. | hyprland 0.53 | [`lib/digitalis/session.py`](../../lib/digitalis/session.py) | [0007](../decisions/0007-end-of-session.md) |
| Hyprland crashes in its own exit handlers, and Ubuntu reports an "internal error" at the next login. | aquamarine 0.10 | [`lib/digitalis/session.py`](../../lib/digitalis/session.py) | [0007](../decisions/0007-end-of-session.md) |
| An XWayland app never hears that its window is out of view, so Steam goes on drawing it. | hyprland 0.53 | [`lib/digitalis/unseen.py`](../../lib/digitalis/unseen.py) | [windows](windows.md#what-digitalis-adds) |
| Hyprland's display backend fills the log in memory, even with logging off. | hyprland 0.53 | [`lib/digitalis/watch.py`](../../lib/digitalis/watch.py) | [architecture](architecture.md#the-sessions-watch) |
| It would crash, with all open work. | hyprland 0.53 | [`lib/digitalis/watch.py`](../../lib/digitalis/watch.py) | &lt;lib/digitalis/local_conf.py> |
| In calc(), a colour channel (r, g, b) on the right of a product reads as 0. | gtk 4.22 | [`palette/gtktheme.py`](../../palette/gtktheme.py) | [0034](../decisions/0034-libadwaita-accent.md) |
| A border rule with two plain colours (focused, unfocused) isn't recorded, so its colour stays after the tag is gone. | hyprland 0.53 | [`templates/hyprland-colors.conf`](../../templates/hyprland-colors.conf) | [windows](windows.md#settings-and-rules) |
| The async callback of PolkitAgent.Listener loses its user_data on the way through Python, and libpolkit-agent crashes when a request ends. | PyGObject 3.56 | [`widgets/auth/auth.py`](../../widgets/auth/auth.py) | [security](security.md#the-password-prompt) |
| When a screen comes back under its name, Hyprland drops what programs hold of its first object. | hyprland 0.53 | [`widgets/common/env.py`](../../widgets/common/env.py) | [0023](../decisions/0023-screens-that-come-back.md) |
| For each table, GTK unmaps the memory page of another object of its own if that lies at the start of one. | gtk&lt;4.23.3 | [`widgets/common/env.py`](../../widgets/common/env.py) | [0037](../decisions/0037-new-format-tables.md) |
| A hidden window that has drawn with Vulkan keeps a file open for each new format table. | mesa 26.2 | [`widgets/common/env.py`](../../widgets/common/env.py) | [0037](../decisions/0037-new-format-tables.md) |
| Hyprland takes letters before the first "/" for flags, also in "setcursor NAME/hyprland" (HyprCtl.cpp, getReply). | hyprland 0.53 | [`widgets/common/hypr.py`](../../widgets/common/hypr.py) | [windows](windows.md#talk-to-hyprland) |
| Hyprland waits for more after a request of exactly 1,023 or 2,046 bytes, and the desktop stands still. | hyprland 0.53 | [`widgets/common/hypr.py`](../../widgets/common/hypr.py) | [windows](windows.md#talk-to-hyprland) |
| When a layer unmaps, the window under the pointer gets focus if the pointer moved within the last 0.5 s. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [0004](../decisions/0004-modal-submap.md) |
| After an unlock, only a layer under the pointer gets the keyboard back. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [0004](../decisions/0004-modal-submap.md) |
| On a change from EXCLUSIVE to NONE, Hyprland can focus its previous window and show that window's workspace. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [0004](../decisions/0004-modal-submap.md) |
| When a special workspace is put away or a screen goes, focus can stay on a window that is out of sight. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [0004](../decisions/0004-modal-submap.md) |
| A window that opens while a layer has the keyboard, or is just giving it back, gets no focus, and nothing gives it any later. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [0004](../decisions/0004-modal-submap.md) |
| When a layer closes or lets go of the keyboard, Hyprland acts as if the mouse had moved (LayerSurface.cpp, onUnmap), and focuses the screen with the pointer. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [keyboard-focus](keyboard-focus.md) |
| Hyprland opens a window on the workspace that was in front at the launch, even if that has been hidden since. | hyprland 0.53 | [`widgets/common/modal.py`](../../widgets/common/modal.py) | [0022](../decisions/0022-late-windows.md) |
| `setcursor` doesn't redraw the pointer. | hyprland&lt;0.57 | [`widgets/common/recursor.py`](../../widgets/common/recursor.py) | [hyprwm/Hyprland#16036](https://github.com/hyprwm/Hyprland/issues/16036) |
| Once it has heard sound, it never sleeps again. | cava 0.10.7 | [`widgets/kbd/kbd.py`](../../widgets/kbd/kbd.py) | [0013](../decisions/0013-hearing-the-music.md) |
| A label that can shorten miscounts letter-spaced capitals and cuts names that fit (ARG… for ARGON). | gtk 4.22 | [`widgets/menu/card.py`](../../widgets/menu/card.py) | [architecture](architecture.md#larger-widgets) |
| `remove_all()` also removes the placeholder, and "No app matches" would be a blank card from the second search on. | gtk 4.22 | [`widgets/menu/card.py`](../../widgets/menu/card.py) | [architecture](architecture.md#larger-widgets) |
| Hyprland leaves the rotation of a screen out of a GPU buffer. | hyprland 0.53 | [`widgets/overview/overview.py`](../../widgets/overview/overview.py) | [0029](../decisions/0029-window-pictures.md) |
| A new cursor theme is drawn only when an app asks for another shape. | hyprland&lt;0.57 | [`widgets/quick/panels/app.py`](../../widgets/quick/panels/app.py) | [hyprwm/Hyprland#16036](https://github.com/hyprwm/Hyprland/issues/16036) |
| The list still has a layer for a moment after its closelayer event, and nothing follows to correct that. | hyprland 0.53 | [`widgets/quick/panels/hover.py`](../../widgets/quick/panels/hover.py) | [0030](../decisions/0030-bar-panels.md) |
| The app gets no new position after the window moved. | hyprland 0.53 | [`widgets/quick/panels/hover.py`](../../widgets/quick/panels/hover.py) | [0030](../decisions/0030-bar-panels.md) |
| The signal's own argument is always None. | PyGObject 3.56 | [`widgets/quick/panels/ui.py`](../../widgets/quick/panels/ui.py) | [0030](../decisions/0030-bar-panels.md) |
| Older versions send several states in a burst. | hyprland&lt;0.55 | [`widgets/thaw/thaw.py`](../../widgets/thaw/thaw.py) | [hyprwm/Hyprland#14227](https://github.com/hyprwm/Hyprland/issues/14227) |
| The map of any window hands the pointer to the focused one, wherever it is. | hyprland 0.53 | [`widgets/thaw/thaw.py`](../../widgets/thaw/thaw.py) | [0006](../decisions/0006-waking-suspended-windows.md) |
| About 1 map in 130 never shows, however long one waits. | hyprland 0.53 | [`widgets/thaw/thaw.py`](../../widgets/thaw/thaw.py) | [0006](../decisions/0006-waking-suspended-windows.md) |
| A text field that goes with the keyboard in it can end the program, as GTK still tells its input method about it. | gtk 4.22 | [`widgets/wall/manage/settings.py`](../../widgets/wall/manage/settings.py) | [architecture](architecture.md#larger-widgets) |
| Once it has heard sound, cava never sleeps again. | cava 0.10.7 | [`widgets/wall/music.py`](../../widgets/wall/music.py) | [0013](../decisions/0013-hearing-the-music.md) |
| The time shown is sometimes whole seconds off. | hyprland 0.53 | [`widgets/wall/pace.py`](../../widgets/wall/pace.py) | [0032](../decisions/0032-drawing-past-gtk.md) |
| Under the Vulkan renderer a full-screen pass takes the Intel GPU six times as long. | gtk 4.22 | [`widgets/wall/wall.py`](../../widgets/wall/wall.py) | [0011](../decisions/0011-gl-for-the-wallpaper.md) |
| Hyprland resizes only by a corner, and shows the cursor for that. | hyprland 0.53 | [`widgets/zones/edges.py`](../../widgets/zones/edges.py) | [0015](../decisions/0015-edge-cursors.md) |
| A border fades from the colour that was set last, not from the one on the screen. | hyprland 0.53 | [`widgets/zones/place.py`](../../widgets/zones/place.py) | [0028](../decisions/0028-moving-one-line.md) |
| Asked for less than an app's smallest size, Hyprland takes it, and a frame later enlarges the window again and moves it by half of that. | hyprland 0.53 | [`widgets/zones/place.py`](../../widgets/zones/place.py) | [windows](windows.md#what-digitalis-adds) |
| Hyprland reports no drag, and its title bar plugin keeps the release of the button to itself. | hyprland 0.53 | [`widgets/zones/zones.py`](../../widgets/zones/zones.py) | [0005](../decisions/0005-seeing-a-drag.md) |
| Hyprland lists _NET_WM_MOVERESIZE as supported and ignores it, so an app's own move does nothing. | hyprland 0.53 | [`widgets/zones/zones.py`](../../widgets/zones/zones.py) | [0005](../decisions/0005-seeing-a-drag.md) |
<!-- /facts -->

## When a decision can go

<!-- facts: removals -->
| Decision | Remove when |
|---|---|
| [0004 The modal submap and giving the keyboard back](../decisions/0004-modal-submap.md) | Rule 1 is how layers work, so the submap stays. The rest works round Hyprland 0.53. On a new version, set `NONE` directly in `let_go()`, return 0 from `rest_s()` and empty `LEFT_BEHIND`, one at a time. Run the tests above, then try the cases of the table by hand. |
| [0005 Seeing a drag that nobody reports](../decisions/0005-seeing-a-drag.md) | Hyprland reports the start and the end of a drag, or the plugin passes on its presses and releases. Then `watch`, `nudge` and the looks can go. |
| [0006 Waking windows that stay suspended](../decisions/0006-waking-suspended-windows.md) | Hyprland is 0.55 or newer, which sends one state for each burst ([hyprwm/Hyprland#14227](https://github.com/hyprwm/Hyprland/issues/14227)). `thaw.py` exits at once there (`FIXED_IN`), and the session's watch doesn't start it again (`THAW_FIXED` in `lib/digitalis/watch.py`). The scroll lost after a put-away is a fault of its own: check it before `Hand` goes. |
| [0007 How a session ends](../decisions/0007-end-of-session.md) | Hyprland destroys its windows before it unloads plugins and exits without a crash on a real screen, and `start-hyprland` survives both signals. To find out, log out of a spare session with a window open, using `hyprctl dispatch exit`, and look in `/var/crash`. The question about unsaved work stays either way. |
| [0008 No tearing](../decisions/0008-no-tearing.md) | The kernel accepts Hyprland's asynchronous flips on this GPU, or aquamarine frees the blob of a failed one. To find out, turn `allow_tearing` on, give one game the rule `immediate`, and compare the count in `digitalis status` before and after a minute of play. |
| [0010 The order of a mode switch](../decisions/0010-mode-switch-order.md) | A Hyprland that can replace `hyprbars-button` by a keyword needs no reload in a switch: then `hypr_settle` only has the environment and the keyboard to look at. |
| [0011 GL for the wallpaper](../decisions/0011-gl-for-the-wallpaper.md) | On a new GTK, start the wallpaper with `DIGITALIS_WALL_GSK=vulkan` and run `digitalis wall bench` with both. If the last pass costs the same, drop the setting. The drawing past GTK's copy is worth keeping either way. |
| [0012 Videos are decoded in another process](../decisions/0012-video-helper-process.md) | If GStreamer's VA plugin gets a way to open one card only, the helper can lose its sandbox, but the process is still worth keeping for the crashes. If Intel's driver survives `-stream_loop`, `Stream._laps` can go: loop a short clip 100 times at full speed to find out. |
| [0013 Hearing the music without keeping the sound card awake](../decisions/0013-hearing-the-music.md) | cava sleeps again after sound has ended, and waits for a suspended source. To find out, play something, stop it, and watch whether a passive cava still writes frames after `sleep_timer`. |
| [0014 The bar over a fullscreen window](../decisions/0014-bar-over-fullscreen.md) | Hyprland gives a layer that leaves the overlay under a fullscreen window its opacity back. To find out, rename `waybar-remap.so`, press `Super+Z` twice over a translucent fullscreen terminal, and look for the blurred bar. Without the library, Waybar also loses what else is in it: the header of `waybar-remap.c` lists that. |
| [0015 The cursor over an edge, and who takes the press](../decisions/0015-edge-cursors.md) | Hyprland can resize by one edge, and shows that edge's cursor during the drag. |
| [0016 Closing Steam's windows](../decisions/0016-closing-steam.md) | Steam destroys a window as soon as it has cleared it. To find out, empty `CLOSE_HIDE` and the case in `dg.sh`, and close the Friends List a few times with `Super+Q`. |
| [0022 A window that opens after its scratchpad was put away](../decisions/0022-late-windows.md) | Hyprland opens such a window on the visible workspace by itself. |
| [0023 Screens that come back](../decisions/0023-screens-that-come-back.md) | Hyprland accepts the release of a screen that is gone. To find out, return at once from `hold_screens()` and run that test. |
| [0024 Having the pointer drawn in a new theme](../decisions/0024-redrawing-the-pointer.md) | Hyprland is 0.57 or newer, which draws a new theme at once ([hyprwm/Hyprland#16036](https://github.com/hyprwm/Hyprland/pull/16036)). Keep `Client`, which the idle dim needs. |
| [0025 Apps don't wake the second graphics card](../decisions/0025-sleeping-graphics-card.md) | The NVIDIA driver can be asked for its devices without waking the card. To find out, let the card sleep, start a GTK 4 app with `env -u GDK_DISABLE`, and watch `runtime_status`. The cursor setting goes when Hyprland decides on hardware cursors for each screen by itself. |
| [0026 When Waybar hangs or leaks](../decisions/0026-when-waybar-hangs.md) | A newer Waybar survives this: in a sealed session, plug a screen in for 50 ms, 20 times. If the bar comes back each time without `waybar has locked up` in the output, drop `end_stuck()`. Count the entries of `/proc/PID/fd` before and after to decide on `end_full()`. |
| [0027 A second screen by rules in a file](../decisions/0027-second-screen.md) | For `lay_layers`: in a sealed session with two screens, make it return at once and run `digitalis display external`. The bar must be at the second screen's left edge. For `leave_mirror`: Hyprland sends the whole `xdg_output` for a screen that stops mirroring. To find out, make `leave_mirror` return at once and go from **DUPLICATE** to **EXTEND** with two headless screens in a sealed session. The second one must have a bar. |
| [0028 Moving one line between tiles](../decisions/0028-moving-one-line.md) | Hyprland tells the tree of splits, or can move a split by itself. |
| [0030 How the bar's panels follow the pointer](../decisions/0030-bar-panels.md) | Waybar sends hover events with the module's place, or Digitalis draws the bar itself. Then `loop()`, `scan()` and `aiming()` can go. For 4, 8 and 9, remove the part marked `WORKAROUND` and try the case by hand. |
| [0034 libadwaita apps take the mode from GNOME's accent colour](../decisions/0034-libadwaita-accent.md) | libadwaita accepts any accent colour. |
| [0035 Each screen has settings of its own](../decisions/0035-each-screen.md) | For the switch-off between two sources: Hyprland takes a screen out of the old source's list when it gets a new one. Do the four steps in a sealed session. |
| [0036 Pinned windows on a screen that can go](../decisions/0036-pinned-windows.md) | Hyprland survives it. To find out, pin a floating window on the second screen in a sealed session with the watch stopped, and remove that screen. |
| [0037 New format tables when a screen comes or goes](../decisions/0037-new-format-tables.md) | - `no_format_tables()`: Ubuntu has GTK 4.23.3 or newer, which unmaps the right pointer (GTK's merge request 10166). It does nothing there. - `free_hidden_windows()`: Mesa closes the tables of a window that doesn't draw. To find out, return at once from it and run that test. |
<!-- /facts -->

[All pages](../README.md)
