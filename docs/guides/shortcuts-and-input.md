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

The words after the key are what the cheat sheet (`Super+/`) says, under **MORE**. A comma would end them. [What is taken already](../reference/keys.md)

## Have an app always float

```ini
windowrule {
    name = floating-text-editor
    match:class = ^org\.gnome\.TextEditor$
    float = on
}
```

`hyprctl clients` tells you the class of an open window.

## Turn the scrolling round, or speed up the pointer

Hyprland doesn't know GNOME's mouse and touchpad settings. The touchpad scrolls as on a phone, with the page following your fingers. This turns that
round and makes the pointer faster:

```ini
input {
    sensitivity = 0.3
    touchpad {
        natural_scroll = false
    }
}
```

`sensitivity` goes from −1 to 1, and 0 is normal.

## Change the keyboard layout

Digitalis takes the layout you set in GNOME, then the one in `/etc/default/keyboard`, then US. To set another here:

```ini
input {
    kb_layout = de
}
```

One layout file comes with Digitalis. It's a US layout for keyboards with an extra key beside `AltGr`, such as the MSI one: that key (keycode 94) types
`\` and `|` instead of `<` and `>`.

```ini
input {
    kb_file = ~/.config/hypr/digitalis.xkb
}
```

## If a line doesn't work

`hyprctl configerrors` lists what Hyprland doesn't like. To take a change back, delete its lines and save.

If the desktop doesn't come up after an edit, [take the line out from a text console](troubleshooting.md#digitalis-doesnt-start).

[All pages](../README.md)
