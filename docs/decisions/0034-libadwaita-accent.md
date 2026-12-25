# 0034 libadwaita apps take the mode from GNOME's accent colour

A mode reaches Files and other libadwaita apps as one of GNOME's ten accent names.
Their GTK 4 user sheet computes every colour from it, so that a running app follows a mode switch.

_Decided 2026-12-16, changed 2026-12-17 and 2026-12-24. Seen on libadwaita 1.9 and GTK 4.22._

## Context

libadwaita loads no GTK theme. An app reads `~/.config/gtk-4.0/gtk.css` once, at its start, so with the colours written there, a running Files kept the mode that it had started in.
What libadwaita does follow while it runs is GNOME's `accent-color`: one of ten names. It moves any other colour to the nearest name (`adw_accent_color_nearest_from_rgba`), and writes that name's colour into `@accent_bg_color`.
When that changes, GTK computes the named colours made from it again.

`calc()` in GTK 4.22 has faults that no message reports:

- A product whose right side holds a channel keyword (`r`, `g`, `b`) reads it as 0.
- `*` and `/` chain from right to left.
- `sign()`, `round()`, `mod()` and `pow()` end the app. `abs()` gives NaN.

## Decision

- **One name for each mode** (`adw_slot` in `palette/gtktheme.py`). The built-in modes have their own. A custom hue, a saved one or a step of IRIDIUM gets the nearest of all ten.
- **A table in the user sheet** (`adw_table_css`, `templates/gtk4-vars.css`). Each `@digitalis_*` colour is the present mode's colour plus the difference to each name's, times a term that is 1 only for that name.
  The names are told apart by the red of their colour, which differs by 5 or more. Only `+`, `-`, `*`, `min()` and `max()` are used, with the keyword on the left of a product.
- **The same way for plain GTK 4 apps.** The mode's GTK 4 theme sets `@accent_bg_color`, and they use the same table.

At first, custom hues used only the five names between the built-in modes. A running Files was then up to 42 degrees off the hue, and 43 in IRIDIUM for 25 s at a time. With all ten it is 23.5 degrees at most.

The table has the present mode under its own name, also where that is a built-in mode's. Before, an app that started in a custom hue near a built-in one got the built-in mode's colours: 179 of the 360 hues never reached a libadwaita app.
A saved mode, which can have a background of its own, would have lost that too. IRIDIUM is the exception: its hue has moved on by the time somebody picks the built-in mode.
A name between the built-in modes has the nearest saved mode, so a running app shows that one exactly.

## Consequences

- An app that started in a hue of your own near a built-in mode keeps those colours when you switch to that built-in mode, up to 23.5 degrees off, because the accent's name stays the same. The other way round it's the same. A restart of the app puts it right.
- With a saved mode in a gap, a running app can be further off for another custom hue or for IRIDIUM in that gap: 47 degrees at most.
- All ten names gave the exact colours within 150 ms, on a private broadway display. A full restyle of a window with 2,100 widgets takes about 33 ms, not 26.
- A new version of libadwaita can change the ten colours. `ADW_ACCENTS` must then follow, or every app falls back to the colours of the mode in which the sheet was written.
- Ubuntu's libadwaita uses other colours with a `Yaru-*` theme, so the GTK theme must be a Digitalis one.

`tests/colour/test_adw_slot.py` holds the distance for every fifth hue.

## Remove when

libadwaita accepts any accent colour.
