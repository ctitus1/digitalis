# Change a shortcut, the touchpad or the keyboard layout

All of it goes in one file, `~/.config/hypr/local.conf`. Hyprland reads it after its own settings, it takes effect when you save it, and no update
writes over it. The installer has created it for you.

## Change a shortcut

This gives `Super+B` to Firefox in place of the default browser, and adds a new one. Take the old one off first, or both will run.

```ini
unbind = SUPER, B
bindd = SUPER, B, open Firefox, exec, firefox
bindd = SUPER CTRL, Y, open Text Editor, exec, gnome-text-editor
```

The words after the key are what the cheat sheet (`Super+/`) says, under **MORE**. A comma would end them. With the same words as a built-in shortcut,
yours joins that one's row. [What is taken already](../reference/keys.md)

- **`bindd` or `binddu`?** A `bindd` shortcut is off while a menu or a panel has the keyboard, as most built-in ones are. With `binddu` it works there
  too. Both work on an empty workspace and with every window out of sight.
- **Names for programs.** `$term` is the terminal, `$files` the file manager and `$browser` your default web browser. They and the others at the top of
  [`hyprland.conf`](../../config/hypr/hyprland.conf) work in your file. Setting one of them there changes your own lines below it, and no built-in
  shortcut: those have been read by then. Another terminal for all of them [is one line elsewhere](terminal.md).
- **The lock** is `$lock`. On a key of yours it is as safe as on `Super+L`: nothing that you type while the lock screen comes reaches a window.
- **`unbind` needs the key just as the built-in line spells it** in [`binds.conf`](../../config/hypr/binds.conf): `T`, not `t`, `code:49` for the
  key left of `1`, and `code:10` to `code:19` for the digits `1` to `0`. `digitalis doctor` finds a key that is bound twice and an `unbind` that misses,
  and prints the right line.

This one works while a menu is open too, and uses the terminal's name:

```ini
binddu = SUPER CTRL, T, system monitor in a terminal, exec, $term -e btop
```

To open a certain file, give `xdg-open` its name, or an app and then the name. `~` is your home folder here:

```ini
bindd = SUPER CTRL, D, open my diary, exec, gnome-text-editor ~/Documents/diary.md
```

Text Editor starts an empty page if the file isn't there yet, and makes it when you save. `xdg-open` picks the app that Files would, and does nothing if
the file isn't there.

What a built-in key did, you can still have: put its action on another key, or run the [command that does the same](../reference/keys.md#without-the-key).

## Begin with no built-in shortcuts

With this at the top, only your own lines below it count:

```ini
unbind = all
bindd = SUPER, Return, terminal, exec, $term
binddu = SUPER, Space, launcher, exec, $launcher
binddu = SUPER, L, lock, exec, $lock
bindd = SUPER, Q, close the window, exec, $dg close
bindd = SUPER, Up, go to the window that way, movefocus, u
```

`Super` with a drag still moves and resizes nothing then: take those lines from [`binds.conf`](../../config/hypr/binds.conf) too, with `SUPER` for `$mod`.
What keeps your keys from the window behind an open menu stays, and so does `Super+Ctrl+Esc` in a menu that is stuck. To move everything to `Alt`,
start here as well.

## Change a gesture of the touchpad

Take the built-in one off first, or Hyprland refuses yours:

```ini
gesture = 3, up, unset
gesture = 3, up, dispatcher, exec, $term
```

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

## Start a command when you log in

An app is easier to [switch on in the menu](settings.md#start-a-program-when-you-log-in). For a command, or a window that belongs in a certain place:

```ini
exec-once = thunderbird
exec-once = [workspace 2 silent] firefox
```

The second line puts the window on workspace 2 and leaves you where you are. Both count from the next login. A program
that is started here isn't started a second time from the list of the menu.

## Turn the scrolling round, or speed up the pointer

What you changed in GNOME's settings counts here too: the main mouse button, the scrolling direction, tapping and typing on the touchpad, Num Lock, and
how fast a held key repeats. Digitalis reads them at login and with `digitalis render`. The speeds it doesn't take over, because Hyprland has other ones.

The touchpad scrolls as on a phone, with the page following your fingers. This turns that round, scrolls faster and makes the pointer faster:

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

## Make the pointer larger

```sh
digitalis pointer 48
```

It's GNOME's setting `cursor-size`. The pointer changes at once, over the desktop and in apps. 24 is the usual size,
and [a larger one](comfort.md#a-larger-pointer) goes up to 96, or 48 with a screen at 125 to 200%. X11 programs such as Steam take it when they start.

## Change the keyboard layout

Digitalis takes the layout you set in GNOME, then the one in `/etc/default/keyboard`, then US. To set another here:

```ini
input {
    kb_layout = de
}
```

**Several layouts** go in one line, such as `kb_layout = us,ru`. `Super+Shift+Space` goes to the next one and names it, also in a menu and while you type.
The bar shows which one is on, such as `RU`, and a click there goes to the next one too.
If they come from GNOME, `Super+Space` does too, and `Super` alone opens the launcher. For your own line, these two do that:

```ini
unbind = SUPER, Space
binddu = SUPER, Space, next keyboard layout, exec, ~/.config/hypr/scripts/hwkeys.sh layout
```

Put one with Latin letters first. Hyprland finds a shortcut by what the key types in the first layout, so with a Russian or Greek one there,
`Super+T` does nothing. For the layouts from GNOME, Digitalis sees to that.

**Accents** work with dead keys, and with a Compose key: `kb_options = compose:ralt`.

**Chinese, Japanese and Korean** need an input method program, which Digitalis doesn't start by itself. Ubuntu comes with IBus. With these lines it runs from
the next login:

```ini
env = GTK_IM_MODULE,ibus
env = QT_IM_MODULE,ibus
env = XMODIFIERS,@im=ibus
exec-once = ibus-daemon --daemonize --replace --xim
```

`ibus list-engine` lists the ones that are installed, and `ibus engine NAME` turns one on. IBus shows a notice that it wants to be started another way. It
works all the same.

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

## Move the focus with H J K L

`Super+L` locks the screen, and `Super+J` turns a split. This gives the four to the focus, and moves those two to the same letters with `Ctrl`:

```ini
unbind = SUPER, J
unbind = SUPER, L
bindd = SUPER, H, go to the window that way, movefocus, l
bindd = SUPER, J, go to the window that way, movefocus, d
bindd = SUPER, K, go to the window that way, movefocus, u
bindd = SUPER, L, go to the window that way, movefocus, r
bindd = SUPER CTRL, J, flip the split: side by side or stacked, layoutmsg, togglesplit
binddu = SUPER CTRL, L, lock, exec, $lock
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
