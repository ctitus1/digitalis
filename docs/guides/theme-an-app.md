# Make another app follow the colour

Any app that reads its colours from a file can follow the mode. You write a template, and Digitalis writes the file at each change. The file is
replaced whole, so let the app include it and keep your own settings elsewhere.

Say the app reads CSS. Create `templates/example.css` in the repository, with the word DIGITALIS in a comment within the first 400 bytes. That is how
Digitalis knows the file as its own later.

```css
/* DIGITALIS */
body { color: {{fg}}; background: {{bg}}; }
```

Then name it in `templates/manifest.toml`. `@current` is `~/.config/digitalis/current`, and `about` is the line for the
[list of files](../reference/files.md#generated-files).

```toml
[[t]]
src = "example.css"
out = "@current/example.css"
about = "Colours of my app"
```

`digitalis render` writes the file, so you can look at it and include it in the app's settings. After that `digitalis theme reload` shows whether the
app follows. If it doesn't watch its files, open it again. If it wants a signal, see
[how a mode switch works](../develop/mode-switch.md#a-mode-switch).

For a format without the `#`, write `{{primary|hex}}`. A word that isn't a token stops the render before any file is changed.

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
| Shadow | `shadow` |
| The red of a recording, the same in every mode | `record` |
| Font families, base size, letter spacing | `fonts.*` |

Under 14 px, use only `fg` or `fg_dim`, and check that the APCA score is at least 60. Solid accent belongs to one thing at a time, the active tab or
the default action. A selection gets the softer background. The [style sheet](../style/index.html) shows all of them side by side.

[Every token](../reference/colours.md#tokens), with where the desktop uses it.

## Take it out again

Remove its entry from `templates/manifest.toml` and the template, then delete the file it wrote.

While it's there, your copy of Digitalis differs from the published one. `git pull` goes on working until an update changes `templates/manifest.toml`
as well. Then it stops before it touches anything, and names the file. Take your entry out, pull, and put it back.

[All pages](../README.md)
