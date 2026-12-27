# Menus and console

What is in each menu, what the system console shows, and which of them has the keyboard when.

To find an app, a window or a shortcut with them, see [the guide](../guides/find-things.md).

## The menus

| Menu | Is for | Opens with |
|---|---|---|
| [Digitalis menu](#digitalis-menu) | Mode, wallpaper, screen effect, keyboard lighting, windows | `Super+Shift+T`, or click **DIGITALIS** on the bar |
| [Launcher](../guides/find-things.md#open-an-app) | Apps, files, anything the desktop does, commands and open windows | `Super` |
| [Window options](#window-options) | The window in front | `Super+M`, or the menu button on its title bar, where it opens at the button |
| [Power menu](#power-menu) | Lock, sleep, log out, restart, shut down | `Super+Esc`, or right-click the power button |
| [Clipboard history](../guides/find-things.md#paste-something-you-copied-earlier) | What you copied before | `Super+V` |
| [Emoji](../guides/find-things.md#paste-something-you-copied-earlier) | A character by its name | `Super+.` |
| [Cheat sheet](#cheat-sheet) | Every shortcut | `Super+/` |
| Ollama models | Chat with one, or unload it | `digitalis llm` |

[Each has a command too](commands.md#panels-and-menus).

The foot of the card says what the row you're on means, where its name doesn't. A chevron leads to another menu on the same card, and `Backspace` in an
empty search field, a click on **BACK** at the foot, or the right mouse button, returns from it. `Esc`, a click outside, or the menu's own shortcut again closes it.
[All keys](keys.md#in-a-menu)

The pointer picks a row only when it moves, so one that happens to lie there doesn't get in the way. To call off a click, slide off the row before you
let go.

### Digitalis menu

*Mode*, *Wallpaper*, *Screen effect* and *Keyboard lighting* say what they're set to and lead one level down. *Apps*, *Overview*, *Screenshot or
recording*, *System console*, *Cheat sheet* and *Power* open those. *Window gaps*, *Drag zones* and *Performance mode* are switches. A row for something your
computer can't do isn't there.

[Typing on the first card](../guides/find-things.md#find-a-setting) searches the levels below as well, and some rows are found only this way: the
bar's panels, *Do not disturb*, *Screens*, *Check for problems*, *Update Digitalis*, *Guides*, *Replay the start-up check*, and *Repaint everything*,
for an app that missed the last colour change. What isn't here, it offers to look for in the launcher.

Under *Mode*, *Custom colour…* opens the slider. Under *Wallpaper* are the scenes, your last videos and models, your playlists, and *All wallpapers…*
for the manager. *Keyboard lighting* ticks the layers that are lit. Picking one there leaves only that one, and *All lighting…* opens the panel, where
layers combine.

### Window options

What's listed depends on the window: *Restore size* takes the place of *Maximise*, and *Leave the tab group* that of *Start a tab group*.
[Windows and workspaces](windows.md) explains them.

- *Move to workspace…* asks which of the ten, and takes you along. *Move to the scratchpad* puts the window out of sight and leaves you here.
  There, *Bring back from the scratchpad* puts it on the workspace behind, and so does *Take out of the drop-down*.
- *Even out the tiles* shares the space out again. Floating windows keep their size.
- *Move to the other screen* is there while you have one.
- *Force quit* ends the app now, without asking. **Anything unsaved in it is lost.**

### Power menu

*Lock* and *Sleep* act at once. The others name the apps you have open and ask first, with **Cancel** selected.
[What happens to those apps](lock.md#log-out-restart-or-shut-down). *Restart to UEFI setup* goes to the firmware's settings, better known as the BIOS.
[A row of your own](../guides/extend.md#a-row-in-the-power-menu), such as a restart into Windows, stands below *Shut down*.
*Lock and sleep times…* opens the [POWER panel](../guides/lock-and-sleep.md#choose-when-it-locks-and-sleeps), and its foot says what they are now.

### Cheat sheet

One row for each thing, with all its shortcuts. A row for a whole family of keys, such as the ten workspaces, opens its members first, and
`workspace 7` or `super+7` finds the one directly.

The list is made from Hyprland's own, so [shortcuts you add](../guides/shortcuts-and-input.md) are in it, under **MORE**, if you give them a
description. If the menus aren't running, `digitalis keys` opens the sheet by itself and starts them again.

## System console

`Super+D`, or a right-click on **DIGITALIS** on the bar, puts the whole computer on one card. `Tab` goes from control to control. Boxes with a chevron
open the program behind them.

| Box | Shows | And does |
|---|---|---|
| **CPU**, **MEMORY** | Load per core and over the last while, temperature. Used, available, cache, swap | Open btop |
| **GPU · DISCRETE** | Asleep or awake, and which of your programs hold it | Opens `nvidia-smi`, unless the card is asleep |
| **OLLAMA** | The model in memory and what it takes, or how many are on disk | Opens the model menu |
| **POWER · NETWORK** | Charge, draw, profile, traffic, address | Click the profile for the next one, the rate for the network settings, the address to copy it |
| **NOW PLAYING** | Cover, title, position, and a spectrum of 48 bars | Previous, pause, next |
| **SOUND** | Volume, and the output in use | Mute, mute the microphone. Click the output for the mixer |
| Below | Mode, wallpaper, screen effect, performance mode | Sets them. **‹** and **›** go through the wallpapers of one kind |

On a low, wide screen the boxes stand in four columns, on a narrow one in two. What still doesn't fit scrolls.

A row that has nothing to say isn't there. Looking at the second graphics card (the discrete GPU) doesn't [wake it](hardware.md#how-the-gpu-sleeps).

If you pick **VIDEO**, **MODEL** or **PLAYLIST** and have none that is ready, the wallpaper manager opens instead.

`Super+D`, `Esc` or a click outside closes the console, and so does locking. While it's closed it checks nothing.

## Start-up check

After login a card goes through the kernel, the screen, graphics, memory and the battery, while the bar fills up, on a
[lit keyboard](../guides/keyboard-lights.md) as well. It ends with **Ready.**, or with what you should look at, such as a battery that is low and not
charging. The first three times it also names three keys to begin with.

Any key skips it. To see it again, press `Super+Ctrl+B` or run `digitalis bootseq`. To be rid of it for good, set `bootseq` to `false` in
[`~/.config/digitalis/state.json`](settings.md) while you're logged out.

## Who has the keyboard

If typing goes nowhere, [press `Super+Ctrl+Esc`](../guides/troubleshooting.md#the-keyboard-seems-stuck).

Menus, the overview, the system console, the capture toolbar and a panel you've clicked all take the keyboard, one at a time. Opening another closes
the first, and so does swiping to another workspace or opening the scratchpad or the drop-down. When the last one closes, the window you were in has
the keyboard again, if it's still in view. None of Digitalis's menus open over the administrator's password prompt.

While a menu is open, the shortcuts that move, close or resize windows or change workspace are off, because they'd act on a window you aren't looking
at. A `Super` combination that has no use there types nothing. Volume and brightness still work, and so do the shortcuts for menus, lock, power,
capture, notifications, modes, wallpapers and screen effects.

Two places have rules of their own:

- In the [overview](windows.md#overview), `Super+Alt` with a number moves the window you've picked, and you stay where you are.
- In an empty drop-down or scratchpad, what you type doesn't reach the window underneath. You can still start a program or change workspace.

How this works in Hyprland is under [Keyboard focus and submaps](../develop/keyboard-focus.md).

Your own rows for the Digitalis menu and the Power menu, and menus that a program opens, are in [Add a reading, a panel or a menu row](../guides/extend.md).

[All pages](../README.md)
