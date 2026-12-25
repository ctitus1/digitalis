# Modes and colours

Which modes there are, what follows a change and how fast, and the names a template can use.

To change the colour or mix your own, start with [the guide](../guides/colour.md).

## The modes

<!-- facts: modes -->
| Mode | What it looks like | Accent | Names in commands |
|---|---|---|---|
| **SODIUM** | The orange of old street lamps. | `#f17b00` | `orange`, `sodium`, `flipper` |
| **RADIUM** | The green of a luminous watch dial. | `#74b600` | `green`, `radium`, `nvidia` |
| **ARGON** | The violet of an argon tube. | `#a08cfa` | `purple`, `argon`, `foxglove`, `violet` |
| **NEON** | Neon-sign blue. Neon itself glows red-orange. | `#00b1dc` | `blue`, `neon` |
| **LITHIUM** | The pink of lithium in a flame. | `#f9639d` | `pink`, `lithium` |
| **IRIDIUM** | The whole spectrum, once round every 2 minutes. | changes | `rainbow`, `iridium` |
<!-- /facts -->

The accent here is `primary`, the one on lines and borders. The colour a mode's whole scale is built from is its `anchor` in
[`spec.toml`](../../palette/spec.toml). The greys lean the same way, most in ARGON and hardly at all in RADIUM.

**CUSTOM** is the hue you mix yourself, and it stands outside the round: from there `Super+T` takes you to SODIUM, and a step back to the last mode.
It starts at 200° until you move it.

A colour of your own has two parts, which [`digitalis theme save`](commands.md#look) takes and `themes.json` keeps:

| Part | What it colours | Values |
|---|---|---|
| Hue | The accent | 0 to 359 degrees |
| `--ground` | The background and every grey: panels, borders and text | 0 to 359 degrees. Without it, the greys lean to the accent |
| `--strength` | How much colour the background has | 0 is pure grey, 20 is usual, 40 is the default with `--ground`, and 100 is the most |

At 100, all text still passes [the contrast checks](../../palette/report.md): only the colour of a grey changes, never its lightness. The
background is always dark. Both hues are read in OKLCH, where 25 is red, 55 orange, 90 yellow,
140 green, 180 teal, 250 blue, 300 violet and 350 pink.

If you edit `themes.json` by hand, an entry without a usable hue is skipped, and one without a usable `ground` gets greys that lean to its accent.
[`digitalis theme reload`](commands.md#look) shows the change.

Warnings and errors have colours that are never the accent. In SODIUM a warning is yellow and an error a deeper red, in LITHIUM an error is
red-orange, and with a custom hue both move out of its way.

### Names of your modes

A name is lower case, at most 14 characters, from `a` to `z`, digits and hyphens. Other characters become a hyphen. The names of the built-in modes
are taken, and so are the words that `digitalis theme` knows, such as `list`, and anything that starts with `custom-` or `rainbow-`.
[The commands](commands.md#look)

## What follows a moving colour

Not everything can be repainted 3 times a second. What is cheap follows every step, and the rest comes along when it can:

| What changes | While you drag the hue slider | In IRIDIUM |
|---|---|---|
| Borders, title bars, bar, panels, wallpaper, keyboard | Up to every 25 ms | Every degree |
| Ghostty, kitty, Neovim, btop, cava, Claude Code | Up to 10 times a second | Once a second |
| Files, Text Editor and other libadwaita apps | At most every 300 ms | Looked at once a second |
| Notifications in view | Every 5 seconds, and when you let go | Every 5 seconds |
| GTK theme | After a pause of 150 ms, and 10° and 800 ms since the last time | Every 15° |
| Folder icons | The same | Keep their colour |
| Qt apps and the screen effect | When you let go | Every 15° |
| Pointer | Follows | Stays grey |
| Close button on title bars | When you let go | Text colour |
| Everything else | When you let go | Every 30 seconds |

Qt apps can need 3 seconds more. Behind a fullscreen window, the GTK theme, Qt, the screen effect and *everything else* wait. The lock screen's
picture is the one for the nearest 30°.

## GTK apps

GTK apps wear Yaru-dark, Ubuntu's own dark theme, recoloured: what was orange or green takes the accent, the greys follow the mode's background, and
alerts use its warning and error colours. The theme is called `Digitalis-` and the mode.

Files, Text Editor and the other libadwaita apps can't be given any colour you like, because GNOME knows only ten accents. Each built-in mode has its
own among them. A mode you saved, a custom hue and IRIDIUM take the nearest. An app that you start afterwards has exactly your colours. One that was
running may show a slightly different one until you start it again. The same goes for a switch between a colour of your own and the built-in mode nearest
to it, as both have the same accent for GNOME.

Digitalis replaces a theme only if it was the default, Adwaita, Yaru or a Digitalis one. One you picked yourself stays. The accent is different: it's
GNOME's own setting, so it changes in a GNOME session too.

GTK, libadwaita and Qt apps also get the desktop's shapes: flat controls, small corners, thin scroll bars, and an accent edge on the row you're on. An
app's own styles still come last. Text Editor and gedit get matching text colours if they were on the default ones, and show a new mode's after a
restart.

The interface font becomes Inter 11 if it was the stock one. What an app calls sans-serif or system is Inter, and monospace is JetBrainsMono Nerd
Font.

## Icons and the cursor

Folders take the Papirus-Dark colour nearest to the accent, in a theme called `Digitalis-Papirus-` and the colour. As with GTK, an icon theme of your
own choice stays. GTK apps follow at once, Qt apps may have to be opened again. The signs in dialogs use the mode's own colours.

The pointer is Bibata Modern Classic with a graphite body, an accent outline and a spinner in shades of the accent. At the edge of a window it shows
[which way you can resize](windows.md#resize-a-window). If it doesn't change with the mode, `digitalis cursor status` says whether it has been
drawn and whether Bibata is there. If it isn't, install `bibata-cursor-theme` and run `digitalis cursor`.

## Tokens

A [template](../guides/theme-an-app.md) names its colours with these. Each has a value in every mode, and the pairs that belong together
[pass the contrast checks](../../palette/report.md) in all of them.

<!-- facts: tokens -->
| Token | What it's for | Where you see it |
|---|---|---|
| `bg` | Base background | Lock screen password field, Ghostty, kitty and Neovim |
| `bg_alt` | Card background | Menu cards, notifications and system console frame |
| `surface` | Sections within cards | System console sections and lock screen avatar |
| `overlay` | Buttons and tracks | System console buttons and level tracks |
| `active` | A button or row under the pointer | Panels, menus and the prompt's folder |
| `border` | Dividers and window edges | Inactive window borders, bar dividers and menu separators |
| `border_strong` | Card edges | Menu and notification borders, btop boxes |
| `border_focus` | The ring round what has the keyboard | Fields and buttons in the panels and in GTK and Qt apps |
| `fg` | Body text | Menu rows and notification titles |
| `fg_dim` | Secondary text and placeholders | Notification bodies and menu hints |
| `muted` | Disabled text | Disabled controls and other months in the calendar |
| `faint` | Whitespace markers | Whitespace and non-text characters in Neovim |
| `primary` | Lines and progress bars | Focused window border, workspace underline and progress bars |
| `primary_fill` | Solid accent fill | Logo tab, menu tab, system console title and Starship username |
| `primary_hover` | The same under the pointer | Accent buttons |
| `primary_text` | Accent text on dark backgrounds | Current menu choice, Neovim keywords and charging battery |
| `primary_hi` | The palest accent text | Strings and numbers in Neovim, programs in a listing |
| `primary_soft` | Selected rows and workspaces | Active workspace, selected menu row and GRUB selection |
| `primary_soft_hover` | The same under the pointer | Nowhere yet: free for a template of your own |
| `primary_border` | Selected control edges | Selected buttons and key caps on the selected menu row |
| `on_primary` | Text on solid accent fills | Tab labels and text under the terminal block cursor |
| `selection` | Selected text background | Selected text background in terminals and Neovim |
| `cursor` | The block cursor | Ghostty, kitty and Terminator |
| `error` | Errors and critical alerts | Critical notifications and battery alerts |
| `error_soft` | Behind error text | Removed lines in Neovim |
| `warn` | Warnings | Performance mode badge, low battery and Caps Lock warning |
| `warn_soft` | Behind warning text | Changed lines in Neovim |
| `info` | News that is neither good nor bad | Nowhere yet, as the accent says it |
| `ok` | All is well | Nowhere yet, as the accent says it |
| `record` | The screen is being recorded. The same red in every mode | The capture button and the dot on the bar |
| `shadow` | Window shadows. Black in every mode | Windows, cards and Qt apps |
<!-- /facts -->

`c0` to `c15` are the terminal's colours, and `n1` to `n12` and `a1` to `a12` the grey and accent scales the tokens are taken from. The
[style sheet](../style/index.html) shows them all as they look.

## The palette

Each mode is two scales of 12 steps in OKLCH, one grey and one accent. The built-in modes share their lightness curve. Custom hues and IRIDIUM are
calculated from the hue as you use them.

`palette/spec.toml` holds the scales, the modes, the fonts and, under `[term]`, what the terminals share. A new pair of text and background goes under
`[contrast]` there. Then:

```sh
python3 palette/build.py
```

The build checks every pair in the built-in modes, in all 360 custom hues and with the strongest backgrounds before it replaces `palette/digitalis.toml`, the
[report](../../palette/report.md) and the [style sheet](../style/index.html). If a pair fails, it exits with 1 and leaves the files alone, unless you
add `--force`. The report has the APCA scores for text, the WCAG 2 ratios and the lightness differences for edges.

<details>
<summary>Why it's like this</summary>

**All or nothing.** Every template is rendered before the first file is written, so a mistake in one can't leave the desktop half in the old colour.

**Hyprland doesn't reload by itself.** Its automatic reload would interrupt the desktop with every step of the slider. Digitalis sends the colours
directly, and reloads only for title bar buttons, the environment and the keyboard layout. [Your own changes](files.md#your-own-files) are watched
separately.

**GTK needs a new name to look again.** A running app repaints when the theme's name changes. So the slider goes to and fro between `Digitalis-custom`
and `Digitalis-custom-b`, and IRIDIUM uses `Digitalis-rainbow-` and the hue, every 15°. GTK 3 reads your own `gtk.css` only when an app starts, so
what changes has to be in the theme. For libadwaita, keep GNOME's Settings portal running and leave `accent_bg_color` alone: that's where the app sees
which accent is on.

**The pointer's theme keeps its name.** `Digitalis-Cursor` never changes, because GTK 3 can crash the bar when it reloads pointer pictures that are in
use. Hyprland reads every file of a pointer theme on the thread that draws the screen, so it gets a folder with only the shapes it asks for.

**Folder icons stand still in IRIDIUM.** Loading new ones can make GTK apps stutter.

</details>

[All pages](../README.md)
