# Find an app, a window or a shortcut

Nearly everything here is a search field: open it, type a few letters of what you want, press `Enter`.

## Open an app

Tap `Super` and type. An exact name wins, but initials, keywords, program names and descriptions count too. Accents don't matter, letters may be missing
(`frfx` finds Firefox), and a slip such as `fierfox` is forgiven. If the wrong keyboard layout is on, the same keys still find it. Until you type, the
programs you've used most lately are at the top, and what you picked for a search comes first the next time you type it.

## Do anything else from there

The same field also finds:

- **What the desktop can do:** a mode, a wallpaper, a panel of the bar, a power action, or any shortcut with its keys beside it. Ask in your own words:
  `mirror`, `text size`, `dnd`, `how do I take a screenshot`.
- **Pages of these guides**, for what is set in a file: `touchpad`, `keyboard layout`.
- **Files and folders** in your home, from the third letter on. `Enter` opens one. Hidden folders and Digitalis's own files are left out.
- **Sums:** `12*7`, `15% of 80`, `sqrt(2)`. `Enter` copies the answer.

The launcher has two more tabs:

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

`Super+Shift+T` opens the Digitalis menu, with the mode, the wallpaper, the screen effect, the keyboard lighting and the switches. Each
row says what it's set to now. You needn't go down a level to pick something from it: type `argon`, `rain` or `bloom` on the first card and it's there. So are the
bar's panels: `wifi`, `volume`, `brightness`.

Sound, networks, Bluetooth, power and brightness are [on the bar](settings.md).

`settings` in the launcher opens GNOME Settings. Its **Displays** and **Keyboard** pages have no effect under Hyprland:
[the second screen](second-screen.md) and the [keyboard layout](shortcuts-and-input.md#change-the-keyboard-layout) are set elsewhere.

## Paste something you copied earlier

`Super+V` lists the last 200 things you copied, text and pictures, newest first. Pick one with `Enter` or a click, and it's
pasted where you write. `Shift+Enter` only copies it, and so does `Enter` where Digitalis knows no way to paste, which a card then says. They're still
there after a restart, because `cliphist` has up to 500 of them on disk, with the newest 250 MB of pictures. `Delete`, or the cross at the end of the
row, forgets the entry you're on, such as a password, and *Forget all of it…* at the end of the list empties the history.

`Ctrl+S`, or the pin at the end of the row, keeps an entry: it stays at the top, however much you copy, until you press it again or forget the entry.
*Forget all of it…* leaves it there.

What you copied also stays on the clipboard when you close the program you copied it from. More than 5 MB at once isn't put in the history, and more
than 64 MB goes with its program.

What a password manager marks as secret, as KeePassXC does, is never kept. A browser extension can't set that mark, so what you copy from one is kept
like any other text, and so is a password that you copy from a note.

`Super+.` finds an emoji by its name, and starts with the ones you used last. `Enter` copies it and pastes it where
you were, as in the clipboard history, and `Shift+Enter` only copies it.

## Keep a terminal or a window at hand

Two places slide over whatever workspace you're on.

The **drop-down** keeps a shell within reach. `` Super+` `` shows and hides it, and starts Ghostty if there's nothing in it. `` Super+Alt+` `` puts
another window in it.

The **scratchpad** is for a window you want out of the way but not closed, such as a music player. `Super+Alt+S` sends it there, and `Super+S` shows and
hides it, and so does a click beside it. `Alt+Tab` and the launcher show it as well. To get a window out again, press `Super+Alt+S` once more
while it's in front: it lands on the workspace behind. `` Super+Alt+` `` does the same in the drop-down, with its own terminal too.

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
