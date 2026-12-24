# Add a reading, a panel or a menu row of your own

A script of yours can put a reading on the bar, twenty lines of Python give it a panel, and a JSON file adds rows to the Digitalis menu. Each lives in
your own configuration, so an update leaves it alone.

## A reading on the bar

Have a program of yours write one line of JSON to `$XDG_RUNTIME_DIR/digitalis/local.json` whenever its value changes. The line starts with `{` and
ends with a newline.

```json
{"alt": "HOME", "text": "42 GiB free", "class": "idle"}
```

The bar shows `alt` and then `text`, after what is playing. Remove the file and the reading goes. `class` is optional: `idle` and `off` are dim,
`warn` and `crit` take the warning and error colours.

This script does it once a minute. Save it as `~/.local/bin/home-free` and make it executable with `chmod +x ~/.local/bin/home-free`:

```sh
#!/bin/sh
mkdir -p "$XDG_RUNTIME_DIR/digitalis"
while :; do
    free=$(df -h --output=avail "$HOME" | tail -n 1 | tr -d ' ')
    echo "{\"alt\": \"HOME\", \"text\": \"$free free\", \"class\": \"idle\"}" > "$XDG_RUNTIME_DIR/digitalis/local.json"
    sleep 60
done
```

Logging out empties the folder, so it has to run in every session. This line in `~/.config/hypr/local.conf` starts it at login:

```ini
exec-once = ~/.local/bin/home-free
```

## A panel behind it

Define `Local` in `~/.config/digitalis/quick.local.py`. The panels run that file as they start, with every name of the modules in
`widgets/quick/panels` at hand. It runs as you, so put only code you trust there.

```python
class Local(Panel):
    title = "Home folder"
    word = "HOME"

    def build(self):
        self.space = lbl("")
        self.body.append(self.space)
        self.reader = Reader(lambda: shutil.disk_usage(HOME), self.show)

    def refresh(self):
        self.reader()

    def show(self, usage):
        if isinstance(usage, Exception):
            self.fail(usage)
            return
        self.space.set_text(f"{usage.free / 2**30:.1f} GiB free")
```

- `word` is the first word of `alt`, in the same case. Take one that no [other reading](../reference/panels.md#the-panels) starts with, or you'll catch
  its pointer.
- `title` stands in the header, in capitals. Without one it's **LOCAL**.
- `width` is the least width in pixels, 400 unless you say.
- `refresh()` runs when the panel opens. Set `interval` in milliseconds to run it again and again while it's open.

To load a change, restart the panels through Hyprland, so that they get the session's environment and not your shell's:

```sh
hyprctl dispatch exec "~/.local/bin/digitalis quick restart"
```

Then click the reading or run `digitalis quick local`. If the file fails, the other panels still work, and `$XDG_RUNTIME_DIR/digitalis/quick.log` says
why. The arrow keys follow the order on the bar. Where that isn't known, yours comes after **MEDIA**.

## Your music player in Media

`MediaLocal` in the same file adds a section below the players. Append widgets to `self.box` in `build()`. A `Gtk.ScrolledWindow` with the CSS class
`quick-list` fades out at its ends. Media calls `opened()` and `closed()` as it opens and closes, and `refresh()` every second in between.

```python
class MediaLocal(Part):
    player = "rhythmbox"
    player_name = "Rhythmbox"
```

`player` is the command that starts your music player, and `player_name` what to call it. With nothing playing, a click on **Nothing playing** in the
panel, or on **NOT PLAYING** on the bar, starts it. The bar reads `player` without running the file, so write it as a plain string. It is split at
spaces: for an argument with a space in it, name a script instead.

## A row in the Digitalis menu

`~/.config/digitalis/menu.local.json` adds rows to the end of the Digitalis menu, under **LOCAL**. Open the menu again to see them.

```json
[
  {"label": "Open Ghostty", "do": [["spawn", "ghostty"]]},
  {"label": "Capture toolbar", "do": [["digitalis", "shot"]]}
]
```

| Field | Is |
|---|---|
| `label` | The row's text. It needs one |
| `do` | What it does: a list of steps, each a list of strings. It needs one |
| `section` | A heading of its own, in place of `Local` |
| `hint` | A word at the right |
| `glyph` | A character as icon |
| `caps` | Names of keys, only to be shown |

A step is `spawn` and a program, or `digitalis` and a command, and then each argument as a string of its own. The steps start one after another when
the menu has closed, without waiting for each other to finish. A row without a label or with a step that isn't right is left out. If none appear, look
for a comma too many.

## A menu that a program opens

A program of yours can also show a menu of its own and be told what was picked, through [`menu.sock`](../develop/messages.md#json-requests).

[All pages](../README.md)
