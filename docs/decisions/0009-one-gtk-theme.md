# 0009 One GTK theme for the bar and the panels

The bar and the panels keep one GTK theme, `Digitalis-panels`, whose colours their own sheets define. All other GTK apps get a theme of their own for each mode.

_Decided 2026-12-17. Seen on GTK 4.22, GTK 3.24 and Waybar 0.15._

## Context

A running GTK app follows a new theme only when the theme's name changes. Rewriting the files of the theme it uses does nothing.
So each mode has a theme of its own name, the custom hue alternates between two names, and IRIDIUM has one for every 15 degrees.

GTK then parses the whole theme on the app's main loop and restyles every window, hidden ones too:

| Who | Size of the theme | Main loop stopped for |
|---|---|---|
| The bar (GTK 3) | 296 KB | 19 to 24 ms, 11 times a minute in IRIDIUM |
| A panel (GTK 4) | 170 KB | 21 to 35 ms |
| Any GTK 4 app, for a new icon theme | GTK loads Papirus again | 140 to 190 ms |

What was tried for the bar and the panels:

- **`GTK_THEME`** only replaces the name. GTK 3 still loads that theme again at each change of the setting.
- **`settings.ini`** loses to the desktop's settings.
- **Keeping the theme of the start** leaves checks, switches, popovers and scrollbars in the colours of that mode.

An application setting (`Gtk.Settings`) does win over the desktop's.

## Decision

- `write_panels` in `palette/gtktheme.py` writes `Digitalis-panels`: Yaru-dark, with every colour that a mode moves written as a name.
  `hud.css`, `menu.css`, `snap.css` and `waybar.css` define those names for the mode, so one reload of a small sheet changes both.
- `panel_theme()` in `widgets/common/env.py` sets it for the panels, `bar_theme()` in `lib/digitalis/bar.py` and the remap shim for the bar.
- With a theme that the user has picked, the bar follows that one.
- IRIDIUM keeps the folder icons that it finds (`mode_icons` in `lib/digitalis/looks.py`), so its glide never loads an icon theme.
- Under the hue slider, other GTK apps get a new theme only when the slider rests (`gtk_live_due` in `lib/digitalis/live.py`).
  The slider is itself in a GTK app. With steps while it moved, its longest still frame went from 72 to 86 ms at 40 degrees a second.

## Consequences

- The bar and the panels draw as they would under the mode's own theme, compared pixel by pixel in five modes. A full restyle costs 1.5% more.
- GTK apps in IRIDIUM are up to 7.5 degrees off the bar, and keep their folders' colour until another mode is picked.
- The first theme of a hue takes about 10 ms to write. `prune` removes the ones that no mode can select: 57 of them, 27 MB, had once piled up.

libadwaita apps load no theme at all. [0034](0034-libadwaita-accent.md) is about them.
