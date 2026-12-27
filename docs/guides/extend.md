# Add a reading, a panel or a menu row of your own

A script of yours can put a reading on the bar, twenty lines of Python give it a panel, and a JSON file adds rows to the menus. Each lives in
your own configuration, so an update leaves it alone.

## A reading on the bar

Name a command in `~/.config/digitalis/bar.local.json`, then run `digitalis bar restart`:

```json
{
  "custom/home": {
    "label": "HOME",
    "exec": "df -h --output=avail ~ | tail -n 1 | tr -d ' '",
    "interval": 60,
    "after": "custom/system"
  }
}
```

The bar shows **HOME** and what the command prints, after the system's readings, and asks again every 60 seconds. You can have as many as you like. Each
is called `custom/` and a name of your choice.

| Key | Is |
|---|---|
| `exec` | The command. It needs one |
| `interval` | Seconds between two runs, above 0. Without it the command stays, and each line it prints is the new value |
| `label` | The word before the value, in capitals like the others |
| `after`, `before` | The part it stands beside, by its name in [`waybar-config.jsonc`](../../templates/waybar-config.jsonc). Without either it comes after what is playing |
| `on-click` | A command for a click |

It also takes the other options of [Waybar's custom module](https://github.com/Alexays/Waybar/wiki/Module:-Custom). A long script is better in a file of
its own, with its path as `exec`.

For a colour, print JSON and add `"return-type": "json"`: `{"text": "3 GiB", "class": "warn"}`. The classes `idle` and `off` are dim, `warn` and `crit`
take the warning and error colours. The text is Pango markup then: write `&amp;` for `&` and `&lt;` for `<`. Print an empty line, or nothing, and the reading goes until there is something to say.

A value shows 40 characters at most, then **…**. If a reading stays away, `digitalis doctor` names a command that isn't there.

On a narrow bar your readings give way together, after the built-in ones and before the song's title. A command that stays goes on running meanwhile.
Each screen has its own bar, which runs the command for itself.

If a program of yours already runs, it can also write its value to `$XDG_RUNTIME_DIR/digitalis/local.json`, one line that ends with a newline, whenever
it changes. That takes nothing in `bar.local.json`, and there is one such reading, called `custom/local`. `alt` is the label. Remove the file and the
reading goes:

```json
{"alt": "HOME", "text": "42 GiB free", "class": "idle"}
```

The clock's format, and hiding or moving a part, are [settings](settings.md#give-the-clock-seconds).

## A panel behind it

A panel opens from a reading. Here both ask one script, so nothing is written twice. This one counts glasses of water. Save it as `~/.local/bin/water`
and run `chmod +x ~/.local/bin/water`:

```sh
#!/bin/sh
# water: today's glasses. water add: one more.
file="$HOME/.cache/water-$(date +%F)"
[ "$1" = add ] && echo >> "$file"
cat "$file" 2>/dev/null | wc -l
```

The reading, in `bar.local.json`:

```json
{
  "custom/water": {"label": "WATER", "exec": "~/.local/bin/water", "interval": 5}
}
```

The panel is `Local` in `~/.config/digitalis/quick.local.py`. The panels run that file as they start, with every name of the modules in
`widgets/quick/panels` at hand. It runs as you, so put only code you trust there.

```python
WATER = str(HOME / ".local/bin/water")

class Local(Panel):
    title = "Water"
    word = "WATER"

    def build(self):
        self.glasses = lbl("")
        self.body.append(self.glasses)
        self.body.append(button("ONE MORE", "quick-btn", lambda: bg(lambda: run(WATER, "add"), self.show)))
        self.reader = Reader(lambda: run(WATER), self.show)

    def refresh(self):
        self.reader()

    def show(self, result):
        well, said = result
        self.glasses.set_text(f"{said} glasses today" if well else f"water failed: {said}")
```

- `run()` returns whether a command went well, and what it printed. `bg()` does it on a thread, so that the panel never waits.
- `word` is the first word of the `label` or `alt`, in the same case. Take one that no [other reading](../reference/panels.md#the-panels) starts with, or you'll catch
  its pointer.
- `title` stands in the header, in capitals. Without one it's **LOCAL**.
- `width` is the least width in pixels, 400 unless you say.
- `refresh()` runs when the panel opens. Set `interval` in milliseconds to run it again and again while it's open.

To load a change, restart the panels through Hyprland, so that they get the session's environment and not your shell's:

```sh
hyprctl dispatch exec "~/.local/bin/digitalis quick restart"
```

Then rest the pointer on the reading or run `digitalis quick local`. For a click too, give the reading
`"on-click": "~/.local/bin/digitalis quick local"`. If the file fails, the other panels still work, and yours says what is wrong and in which line, as `digitalis
doctor` does. `$XDG_RUNTIME_DIR/digitalis/quick.log` has every error. The file has 5 seconds to run. The arrow keys follow the order on the bar. Where that isn't known, yours comes after **MEDIA**.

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

`~/.config/digitalis/menu.local.json` adds rows to the end of the Digitalis menu, under **LOCAL**, and to the Power menu. Lines can have `//` comments. Open the menu again to see
them.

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
| `menu` | `"power"` for the Power menu. Without it, the row is in the Digitalis menu |
| `ask` | `true` asks before it runs, and `"Back up now?"` asks that. A row that ends the session asks by itself, unless you write `false` |
| `about` | A line at the menu's foot while the row is lit |
| `words` | Other words that find it when you type |
| `section` | A heading of its own, in place of `Local` |
| `hint` | A word at the right |
| `glyph` | A character as icon |
| `caps` | Names of keys, only to be shown |

A step is `spawn` and a program, or `digitalis` and a command, and then each argument as a string of its own. The steps start one after another when
the menu has closed, without waiting for each other to finish. A program in `~/.local/bin` is found by its name, and `~/` at the start of a string is
your home folder. Nothing else is filled in, no `$HOME` and no `*`: for that, write `"spawn", "sh", "-c"` and then the whole line as one string.

If a row has a mistake, the others still work. The menu has a row that names the line, and `digitalis doctor` says what to change.

## A row in the Power menu

This one restarts into Windows, on a computer that has both:

```json
[
  {"label": "Restart into Windows", "menu": "power", "glyph": "󰖳", "words": "dual boot",
   "do": [["digitalis", "session", "end", "reboot", "--into", "Windows"]]}
]
```

It looks for `Windows` in the names that `efibootmgr` lists, asks for your password, and closes your apps properly before it restarts, as the rows
above it do. The next start goes to Windows, and the one after it to Ubuntu as before. If there's no such system, or no password within 60 seconds,
nothing closes, and a notification says why. That needs a computer that starts with UEFI, as nearly all do that came with Windows 10 or later. If two
have the name, it tells you their numbers: write `0003`, say, in place of `Windows`. `sudo efibootmgr --delete-bootnext` takes the choice back, if you
called the restart off after the password.

A command of your own can run before the end too, as in `"do": [["digitalis", "session", "end", "poweroff", "--", "~/.local/bin/last-thing"]]`.
`session end` takes `logout`, `reboot`, `firmware` or `poweroff`. What stands after `--` runs while everything is still open, and is ended after 60
seconds. If it fails, nothing closes, and the notification shows the last line that it wrote to its error output. Don't write
`["spawn", "systemctl", "reboot"]`: your apps would get no time to save.

## From a script, cron or another computer

A script can run any [command](../reference/commands.md) of `digitalis`. Over ssh, from cron, a systemd timer or a text console, the command reaches
the desktop that you're logged in to, and what it says and its exit status come back. Give cron the whole path. This goes to Neon at eight in the evening:

```text
0 20 * * * ~/.local/bin/digitalis theme neon
```

If no desktop of yours runs, a setting is saved for the next login, and a command that would show something ends with 1 and says so. The exit status is
0 if it worked, 1 if it didn't and 2 if the command makes no sense. `digitalis help --json` lists every form, with what each one changes.

A command that a shortcut, a menu row or a click on the bar starts has no terminal to print to, so if it fails, a notification says why.

## A menu that a program opens

A program of yours can also show a menu of its own and be told what was picked, through [`menu.sock`](../develop/messages.md#json-requests).

[All pages](../README.md)
