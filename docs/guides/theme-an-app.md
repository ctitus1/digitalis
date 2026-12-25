# Make another app follow the colour

Any app that reads its colours from a file can follow the mode. You write a template and one entry, both in your own configuration, and Digitalis
writes the file at each change. An update leaves them alone.

This makes Alacritty follow. Save the colours as `~/.config/digitalis/templates/alacritty.toml`:

```toml
# DIGITALIS
[colors]
# The accent in slots of its own: what is already printed changes colour with the mode
indexed_colors = [
  { index = 17, color = "{{primary_fill}}" },
  { index = 18, color = "{{primary_text}}" },
  { index = 19, color = "{{warn}}" },
  { index = 20, color = "{{error}}" },
  { index = 21, color = "{{primary_hi}}" },
  { index = 23, color = "{{primary}}" },
  { index = 233, color = "{{on_primary}}" },
  { index = 235, color = "{{surface}}" },
  { index = 236, color = "{{active}}" },
  { index = 237, color = "{{border}}" },
  { index = 238, color = "{{border_strong}}" },
  { index = 244, color = "{{muted}}" },
]

[colors.primary]
background = "{{bg}}"
foreground = "{{fg}}"

[colors.cursor]
text = "{{on_primary}}"
cursor = "{{cursor}}"

[colors.selection]
text = "{{fg}}"
background = "{{selection}}"

[colors.normal]
black = "{{c0}}"
red = "{{c1}}"
green = "{{c2}}"
yellow = "{{c3}}"
blue = "{{c4}}"
magenta = "{{c5}}"
cyan = "{{c6}}"
white = "{{c7}}"

[colors.bright]
black = "{{c8}}"
red = "{{c9}}"
green = "{{c10}}"
yellow = "{{c11}}"
blue = "{{c12}}"
magenta = "{{c13}}"
cyan = "{{c14}}"
white = "{{c15}}"
```

And name it in `~/.config/digitalis/templates/manifest.toml`:

```toml
[[t]]
src = "alacritty.toml"
out = "@current/alacritty.toml"
app = "alacritty"
reload = "watches"
```

`digitalis theme reload` writes the file, and says so if something is wrong with either. Now have the app include it, here in
`~/.config/alacritty/alacritty.toml`:

```toml
general.import = ["~/.config/digitalis/current/alacritty.toml"]
```

Restart Alacritty if it was open before you added that line. From then on it follows while it runs. If the app has no configuration file yet, make one
with only that line. The generated file is replaced whole each time, so keep your own settings in the app's file.

An app that isn't a terminal needs far less: often a background, a text colour and an accent.

## What an entry says

| Key | Is |
|---|---|
| `src` | The template, or a list of them that are joined. It's looked for in your folder first and then among the [built-in ones](../../templates) |
| `out` | The file to write, starting with `~/`, or with `@current/` for `~/.config/digitalis/current/` |
| `app` | The name of the app's process, as `ps -e` shows it |
| `reload` | How the app learns of a change while it runs. See below |
| `with` | Tokens for this one file: `with = { edge = "{{primary}}" }` |
| `about` | A note for yourself |

| `reload` | For an app that |
|---|---|
| `"watches"` | reads its file again by itself when it changes |
| `"SIGUSR1"`, `"SIGUSR2"` or `"SIGHUP"` | reads it again on that signal. It needs `app`, and only a process that handles the signal gets it |
| `["program", "word"]` | has a command for it |
| nothing | reads it when it starts |

With `app` and one of the first two, the app also follows the hue slider and IRIDIUM as they move. A command runs once they rest, and about twice a
minute in IRIDIUM.

A command is a list, the program first. No shell reads it, so `$HOME`, `|` and `*` mean nothing special. `~/` at the start of a word is your home folder. For more
than that, name a script. It has 5 seconds, and if you name `app` too it runs only while that is open. No change of colour waits for it.

An `out` under `~/` needs the word DIGITALIS within its first 400 characters, in a comment for example. By that, the uninstaller tells the file from one
you wrote. A file of yours that's in the way is kept beside it as `NAME.pre-digitalis`.

For a format without the `#`, write `{{primary|hex}}`.

If there's a mistake, that entry is left out and everything else changes colour as usual. `digitalis theme reload` and `digitalis doctor` name the file
and the line, in the template or in the manifest. The doctor also remembers a command that failed, and says so when nothing in `~/.config/APP` names
the file made for that `app`.

## Have the prompt follow in another terminal

Ghostty and kitty change what is already printed, because the prompt, the highlighting and the greeting use the numbers 17 to 21, 23, 233, 235 to 238
and 244 of their palette. A terminal whose template sets these, like the one above, can do the same. Name it in `~/.zshenv`, as `echo $TERM` in it says:

```sh
DIGITALIS_SLOT_TERMS="alacritty"
```

Several names stand with a space between them. Open a new window to see it. If `$TERM` is `xterm-256color` there, give the terminal a name of its own
first, or every other one of that name is meant too.

## Change a built-in one

Put a copy of a [built-in template](../../templates) in `~/.config/digitalis/templates` under the same name, and it's used instead:

```sh
mkdir -p ~/.config/digitalis/templates
cp ~/digitalis/templates/waybar-style.css ~/.config/digitalis/templates/
```

Change the copy, then run `digitalis theme reload`. It takes no entry in a manifest. An entry with the same `out` as a built-in one replaces that one
too, with how its app is told.

From then on it's yours: updates to the built-in one don't reach it. `digitalis doctor` and `digitalis render` list what you've replaced. Delete the
copy to go back. So look for something smaller first: [your own files](../reference/files.md#your-own-files) for Ghostty, kitty, notifications and the
bar are added to what Digitalis has, and don't go out of date.

If a copy can't be used, the built-in one is. And if Waybar ends twice with yours, the bar comes back without it.

## Pick the colours

A template names colours by what they're for, never by a value. These do for most apps:

| For | Token |
|---|---|
| Background, background of a panel | `bg`, `surface` |
| Text, secondary text and placeholders | `fg`, `fg_dim` |
| Disabled text | `muted` |
| Text in the accent, a value that stands out | `primary_text`, `primary_hi` |
| Lines and borders | `primary` |
| The active tab or the default action | `on_primary` on `primary_fill`, and on `primary_hover` under the pointer |
| Selected text | `fg` on `selection` |
| A selected row | `fg` on `primary_soft`, with an accent bar |
| A terminal's block cursor | `on_primary` on `cursor` |
| A terminal's 16 colours | `c0` to `c15`: black, red, green, yellow, blue, magenta, cyan and white, then the same bright |
| Shadow | `shadow` |
| The red of a recording, the same in every mode | `record` |
| Font families, base size, letter spacing | `fonts.*` |

Under 14 px, use only `fg` or `fg_dim`, and check that the APCA score is at least 60. Solid accent belongs to one thing at a time, the active tab or
the default action. A selection gets the softer background. The [style sheet](../style/index.html) shows all of them side by side.

[Every token](../reference/colours.md#tokens), with where the desktop uses it.

## Take it out again

Delete the entry and the template, then the file it wrote.

To give an app to everybody who uses Digitalis, add it [to the repository](../develop/recipes.md#add-a-template).

[All pages](../README.md)
