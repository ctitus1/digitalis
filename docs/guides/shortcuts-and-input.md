# Change a shortcut, the touchpad or the keyboard layout

All of it goes in one file, `~/.config/hypr/local.conf`. Hyprland reads it after its own settings, it takes effect when you save it, and no update
writes over it. The installer has created it for you.

## Change a shortcut

This gives `Super+B` to Firefox in place of the default browser, and adds a new one. Take the old one off first, or both will run.

```ini
unbind = SUPER, B
bindd = SUPER, B, open Firefox, exec, firefox
bindd = SUPER CTRL, N, open Text Editor, exec, gnome-text-editor
```

The words after the key are what the cheat sheet (`Super+/`) says, under **MORE**. A comma would end them. With the same words as a built-in shortcut,
yours joins that one's row. [What is taken already](../reference/keys.md)

- **`bindd` or `binddu`?** A `bindd` shortcut is off while a menu or a panel has the keyboard, as most built-in ones are. With `binddu` it works there
  too. Both work on an empty workspace and with every window out of sight.
- **Names for programs.** `$term` is the terminal, `$files` the file manager and `$browser` your default web browser. They and the others at the top of
  [`hyprland.conf`](../../config/hypr/hyprland.conf) work in your file.

- **`unbind` needs the key just as the built-in line spells it** in [`binds.conf`](../../config/hypr/binds.conf): `T`, not `t`, `code:49` for the
  key left of `1`, and `code:10` to `code:19` for the digits `1` to `0`. `digitalis doctor` finds a key that is bound twice and an `unbind` that misses,
  and prints the right line.

This one works while a menu is open too, and uses the terminal's name:

```ini
binddu = SUPER CTRL, T, system monitor in a terminal, exec, $term -e btop
```

To open a certain file, give `xdg-open` its name, or an app and then the name. `~` is your home folder here:

```ini
bindd = SUPER CTRL, J, open my journal, exec, gnome-text-editor ~/Documents/journal.md
```

Text Editor starts an empty page if the file isn't there yet, and makes it when you save. `xdg-open` picks the app that Files would, and does nothing if
the file isn't there.

What a built-in key did, you can still have: put its action on another key, or run the [command that does the same](../reference/keys.md#without-the-key).

## Have an app always float

```ini
windowrule {
    name = floating-text-editor
    match:class = ^org\.gnome\.TextEditor$
    float = on
}
```

`hyprctl clients` tells you the class of an open window. These float already: Calculator, the sound mixer, the Bluetooth and network settings that open
from the panels, previews in Files, and dialogs that open or save a file.

## Have an app always open on one workspace

```ini
windowrule {
    name = mail-on-3
    match:class = ^(thunderbird.*|org\.mozilla\.Thunderbird)$
    workspace = 3 silent
}
```

With `silent` you stay where you are. Without it, you go along to workspace 3.

## Turn the scrolling round, or speed up the pointer

Hyprland doesn't know GNOME's mouse and touchpad settings. The touchpad scrolls as on a phone, with the page following your fingers. This turns that
round, scrolls faster and makes the pointer faster:

```ini
input {
    sensitivity = 0.3
    touchpad {
        natural_scroll = false
        scroll_factor = 1.0
    }
}
```

If the touchpad scrolls too slowly or too fast, `scroll_factor` is the one to change. Digitalis has 0.6, and 1.0 is Hyprland's own speed. `sensitivity`
is the pointer's speed, from −1 to 1, and 0 is normal. It counts for a mouse as well as for the touchpad.

## Change the keyboard layout

Digitalis takes the layout you set in GNOME, then the one in `/etc/default/keyboard`, then US. To set another here:

```ini
input {
    kb_layout = de
}
```

Where `/`, `.`, `=`, `[` or `]` needs `Shift` or `AltGr`, as `/` does on German, Swiss and French keyboards, its shortcut can't work. Each has a second
key that every keyboard has: `Super+F1` for the cheat sheet, `Super+Shift+E` for emoji, `Super+Ctrl+E` to even out the tiles, and `Super+PgUp` and
`Super+PgDn` for the workspaces. The cheat sheet shows only those that work on yours.

One layout file comes with Digitalis. It's a US layout for keyboards with an extra key beside `AltGr`, such as the MSI one: that key (keycode 94) types
`\` and `|` instead of `<` and `>`.

```ini
input {
    kb_file = ~/.config/hypr/digitalis.xkb
}
```

## If a line doesn't work

`hyprctl configerrors` lists what Hyprland doesn't like. To take a change back, delete its lines and save.

To try your file away from your desktop, run `~/digitalis/tools/dev try --keys super+b`. It presses the keys in a session of its own, and says what
opened, which line can't be read and which key does two things.

Without the desktop, as from GNOME or a text console, Hyprland can read the files and only say what it thinks of them:

```sh
Hyprland --verify-config -c ~/.config/hypr/hyprland.conf
```

If the desktop doesn't come up after an edit, [take the line out from a text console](troubleshooting.md#digitalis-doesnt-start).

[All pages](../README.md)
