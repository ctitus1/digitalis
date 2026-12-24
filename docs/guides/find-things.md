# Find an app, a window or a shortcut

Nearly everything here is a search field: open it, type a few letters of what you want, press `Enter`.

## Open an app

Tap `Super` and type. An exact name wins, but initials, keywords, program names and descriptions count too, and letters may be missing: `frfx` finds
Firefox. Until you type, the programs you open most are at the top.

Folders and a few actions are in the same list, so `downloads`, `screenshot` and `shutdown` work.

- **To run a command**, press `Ctrl+Tab` for **RUN**. It takes any program on your `PATH`, with its arguments. `Shift+Enter` runs it in a terminal that
  stays open, for when you want to read the output.
- **To go to a window**, press `Ctrl+Tab` again for **WINDOWS**. It has those of all workspaces, the most recent first, and opens on the second one,
  since the first is where you already are.

What you've typed stays when you change the tab.

## Find a shortcut

`Super+/` opens the cheat sheet. Search it by what you want to do (`fullscreen`) or by the keys (`super+shift+s`). `Enter` does what the row says, so
you don't have to remember a shortcut to use it. For one that needs the mouse, it tells you what to hold and drag.

[The same list as a page](../reference/keys.md) · [Change a shortcut](shortcuts-and-input.md)

## Find a setting

`Super+Shift+T` opens the Digitalis menu, with the mode, the wallpaper, the screen effect, the keyboard lighting and the window switches. Each
row says what it's set to now. You needn't go down a level to pick something from it: type `argon`, `rain` or `bloom` on the first card and it's there.

Sound, networks, Bluetooth, power and brightness are [on the bar](settings.md).

`settings` in the launcher opens GNOME Settings. Its **Displays** and **Keyboard** pages have no effect under Hyprland:
[the second screen](second-screen.md) and the [keyboard layout](shortcuts-and-input.md#change-the-keyboard-layout) are set elsewhere.

## Paste something you copied earlier

`Super+V` lists the last 200 things you copied, text and pictures, newest first. Pick one and it's on the clipboard again, ready to paste. They're still
there after a restart, because `cliphist` keeps up to 500 of them on disk.

`Super+.` finds an emoji by its name, and starts with the ones you used last. Picking one copies it and, if `wtype` is installed, types it where you
were.

## Keep a terminal or a window at hand

Two places slide over whatever workspace you're on.

The **drop-down** keeps a shell within reach. `` Super+` `` shows and hides it, and starts Ghostty if there's nothing in it. `` Super+Alt+` `` puts
another window in it.

The **scratchpad** is for a window you want out of the way but not closed, such as a music player. `Super+Alt+S` sends it there, and `Super+S` shows and
hides it. To get a window out again, click it and send it to a workspace, for instance with `Super+Alt+1`.

While either is open, the windows behind it are dim, apart from those you've pinned, and the bar still works. Both stay open when you close their last
window, and an empty scratchpad says how to fill it. A program you start there normally opens there. If you hide the place while the program is still
starting, its window normally comes to the front where you are; only the drop-down's own terminal stays behind.

## Choose which app opens a file

It's the same one as in GNOME, unless you've chosen another for that kind of file. After installing an app that should open a kind of file by default,
run this to pick it up:

```sh
~/digitalis/install/desktop.sh
```

[All pages](../README.md)
