# Decisions

Why Digitalis is built the way it is, one page for each choice that someone would otherwise undo.
How it works today is in [Architecture](../develop/architecture.md) and the pages beside it.

Write a record when the reason took work to find, when the obvious way was tried and failed, or when another program forces the choice.
Don't write one for a reason that fits in a three-line comment.

## The form

````md
# 0099 What it is about

The decision in one or two sentences. They become its row in the list below.

_Decided 2026-12-23. Seen on Hyprland 0.53.3._

## Context

What forces a choice: how the other program behaves, and what the user saw go wrong.
What was tried and didn't work, with the numbers and how they were measured.

## Decision

What Digitalis does now, and the names in the code that do it.

## Consequences

What has to stay true, which test holds it, and what still goes wrong.

## Remove when

For a workaround: the version or the change that makes it unnecessary, and how to find out.
````

- One page at most, one sentence a line.
- The file is `NNNN-two-or-three-words.md`. A number is never used twice, and gaps are fine.
- Don't rewrite a decision that changes. Write a new record, and put `Replaced by` with a link under the title of the old one. Facts found later about the same decision may be added.
- A comment links to a record by its path from the root of the repository, as in `docs/decisions/NNNN-two-or-three-words.md`.
- Name no person, no network and no path of the machine that measured.

After adding one, run `python3 tools/docs write`, which fills the list.

<!-- facts: index -->
## The records

| Page | What's in it |
|---|---|
| [0001 Ubuntu's Hyprland, as it is packaged](0001-ubuntus-hyprland.md) | Digitalis runs on the Hyprland of the Ubuntu release it is made for, without patches and without a build of its own. What that version gets wrong is worked around from outside, and marked. |
| [0003 Python from the checkout](0003-python-from-the-checkout.md) | Digitalis runs straight from its folder, with Ubuntu's Python and Ubuntu's Python packages. There is no build, no wheel and no `pip`. |
| [0004 The modal submap and giving the keyboard back](0004-modal-submap.md) | While a Digitalis layer holds the keyboard, Hyprland uses a submap without the shortcuts that act on windows. |
| [0005 Seeing a drag that nobody reports](0005-seeing-a-drag.md) | `widgets/zones` finds a drag by comparing the place of the focused window with the pointer's, and reads no input device. |
| [0006 Waking windows that stay suspended](0006-waking-suspended-windows.md) | After a switch to a GTK 4 window, `widgets/thaw` opens and closes an invisible X11 window on its workspace. That makes Hyprland tell the GTK 4 window again that it is visible. |
| [0007 How a session ends](0007-end-of-session.md) | Digitalis closes every window before Hyprland exits, and Hyprland exits before the computer restarts. Either one the other way round crashed. |
| [0008 No tearing](0008-no-tearing.md) | Tearing stays off in Hyprland, also for games: here it never showed a frame earlier, and it slowed the whole desktop until logout. |
| [0009 One GTK theme for the bar and the panels](0009-one-gtk-theme.md) | The bar and the panels keep one GTK theme, `Digitalis-panels`, whose colours their own sheets define. All other GTK apps get a theme of their own for each mode. |
| [0010 The order of a mode switch](0010-mode-switch-order.md) | Everything slow comes first and shows nothing. Then every surface gets its colours within a few milliseconds, except those that repaint faster than the bar: they wait 50 ms. |
| [0011 GL for the wallpaper](0011-gl-for-the-wallpaper.md) | The wallpaper's window uses GTK's GL renderer, while the other widgets keep the Vulkan one. It draws into its own textures or straight into the window's buffer, never through a `GtkGLArea`. |
| [0012 Videos are decoded in another process](0012-video-helper-process.md) | A wallpaper video is decoded by a child process that sees only the graphics card of the screens. GStreamer hands the frames over without a copy. |
| [0013 Hearing the music without keeping the sound card awake](0013-hearing-the-music.md) | The widgets listen to the speakers through cava as a passive capture, and replace a cava that repeats itself with a fresh one. |
| [0014 The bar over a fullscreen window](0014-bar-over-fullscreen.md) | `Super+Z` moves the running bar to the overlay layer and back. A small library loaded into Waybar makes it visible again behind a translucent fullscreen window. |
| [0015 The cursor over an edge, and who takes the press](0015-edge-cursors.md) | `widgets/zones/edges.py` keeps a transparent layer surface over the edges of the windows. It asks for the cursor there and takes the press. |
| [0016 Closing Steam's windows](0016-closing-steam.md) | A Steam window that is asked to close goes to a hidden workspace with the same request, because Steam shows it empty for up to 2 seconds. |
| [0017 Three lock screens in a row](0017-three-lock-screens.md) | `digitalis lock` stays with the lock until the session is open again. It tries the Digitalis lock screen, the same one without anything that can fail, and then hyprlock. |
| [0018 One frame from the boot menu to the login screen](0018-boot-and-login-frame.md) | GRUB, the boot splash and the login screen show the same first frame of the rain, and each draws only what it can on top of it. |
| [0022 A window that opens after its scratchpad was put away](0022-late-windows.md) | If an app was started from the scratchpad or the drop-down terminal, and its window opens after that was put away, the window goes to the workspace in front and gets focus. |
| [0023 Screens that come back](0023-screens-that-come-back.md) | Every widget keeps what it has of each screen (`wl_output`) for as long as it runs, also after the screen is gone. |
| [0024 Having the pointer drawn in a new theme](0024-redrawing-the-pointer.md) | After a mode switch, `widgets/common/recursor.py` puts a transparent surface of 3 x 3 px under the pointer for a moment and asks for two cursor shapes in a row. |
| [0025 Apps don't wake the second graphics card](0025-sleeping-graphics-card.md) | On a hybrid laptop with an NVIDIA card, the session shows its apps only Mesa's drivers, and GTK 4 draws without Vulkan. `prime-run` gives one program the card back. |
| [0026 When Waybar hangs or leaks](0026-when-waybar-hangs.md) | `digitalis bar` watches Waybar after every change of the screens. It kills one that has locked up, and restarts one that holds too many files. |
| [0027 A second screen by rules in a file](0027-second-screen.md) | `Super+P` writes monitor rules for every port into `current/display.conf`. A screen that leaves **DUPLICATE** is switched off for a moment first, or it gets no bar. |
| [0028 Moving one line between tiles](0028-moving-one-line.md) | `widgets/zones/tiles.py` finds out which window moves a line by resizing each window by 8 px and back, in one request that Hyprland answers without drawing. |
| [0029 Pictures of windows for the overview](0029-window-pictures.md) | The overview has Hyprland draw each window into a buffer on the GPU, and GTK draws from that same memory. Shared memory is only the fallback, one window at a time. |
| [0030 How the bar's panels follow the pointer](0030-bar-panels.md) | A thread compares Hyprland's pointer position with the bar's layout, because Waybar reports no hover. |
| [0032 The wallpaper draws past GTK, in step with the screen](0032-drawing-past-gtk.md) | A frame of the wallpaper goes straight into its window's buffer, at the screen's own size, and starts at the same place between two refreshes every time. GTK draws it only where it must. |
| [0033 A password counts for one waking period](0033-passwords-and-sleep.md) | What is typed, pasted, asked or checked on the lock screen is void once the computer sleeps or is about to. |
| [0034 libadwaita apps take the mode from GNOME's accent colour](0034-libadwaita-accent.md) | A mode reaches Files and other libadwaita apps as one of GNOME's ten accent names. Their GTK 4 user sheet computes every colour from it, so that a running app follows a mode switch. |
| [0035 Each screen has settings of its own](0035-each-screen.md) | A screen can show a desktop of its own, the picture of any other screen, or nothing, each with its own size, scale, place and turn. |
| [0036 Pinned windows on a screen that can go](0036-pinned-windows.md) | On every screen but the built-in one, a pinned window isn't pinned as Hyprland does it. The session's watch takes it along to each workspace. |
| [0037 New format tables when a screen comes or goes](0037-new-format-tables.md) | Every widget ends GTK's subscription to Hyprland's dmabuf formats as it starts, and frees its hidden windows once it has many files open. |
| [0038 Night light through Hyprland's colour matrix](0038-night-light.md) | The session's watch gives Hyprland a colour matrix for each screen, and the graphics card applies it to the finished picture. |
<!-- /facts -->
