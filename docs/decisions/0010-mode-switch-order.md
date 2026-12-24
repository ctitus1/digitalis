# 0010 The order of a mode switch

Everything slow comes first and shows nothing. Then every surface gets its colours within a few milliseconds, except those that repaint faster than the bar: they wait 50 ms.

_Decided 2026-12-16, changed 2026-12-17. Seen on Hyprland 0.53.3 and Waybar 0.15._

## Context

Programs take different times to show new colours: Hyprland a frame, Waybar 55 to 60 ms, a terminal longer.
When each file was written as it was rendered, the bar changed about 100 ms before the terminals, and GTK apps came last.

Three things made it worse:

- **Hyprland's autoreload** took each renamed colour file for an edit. A switch reloaded twice and froze the screen for about 130 ms, with the borders changed and nothing else.
  IRIDIUM reloaded 2.5 times a second, for 54 to 71 ms each, and the hue slider fell to 17 frames a second.
- **GNOME's settings one at a time.** Theme and icons came 12 ms apart, so every app restyled twice, with a frame of old folders in the new colours.
- **The borders at once.** Sent together with the bar's file, they were 54 to 75 ms ahead of the bar in nine switches. The panels were about 50 ms ahead, and the mode tab's name about 29 ms.

## Decision

[A mode switch](../develop/mode-switch.md#a-mode-switch) has the steps. What someone might undo:

- **No autoreload** (`config/hypr/hyprland.conf`). Hyprland gets its colours as `keyword` commands (`hypr_colour_keywords`), and `HyprConfigWatch` reloads for the user's own edits.
- **One reload, at the end, and only if needed** (`hypr_settle`). A keyword can't replace the title bars' buttons: it adds one. It comes after 0.35 s, over a screen that has settled.
  A reload also drops what was set at run time, so IRIDIUM never does it.
- **`BORDERS_AFTER_S`**: borders, pointer, widgets and the mode tab wait 50 ms for the bar. With 30 ms the tab's name still came first in 16 of 32 switches.
- **One `dconf load`** for GTK theme, icons and accent. `interface_confirm` reads them back, because one that failed left GTK apps in the old mode until the next switch.
- **No fades meanwhile.** The bar's hover fade and Hyprland's border fade are off during the switch. Otherwise a part of the bar fades while its gradients jump.
- **mako isn't timed.** It makes a card on the screen again and fades it in over 0.1 s. Reloaded at once, it was 30 ms before the bar. Reloaded with the borders, it was 30 ms after it. With 25 ms it was either.

While the hue slider moves, `LiveHue.fast` sends only the keywords that changed.
Each costs Hyprland's main thread about 0.2 ms, and all 26 at 40 steps a second took a fifth of it: 43 frames a second instead of 50.

## Consequences

- A new surface belongs in the group that matches how fast it repaints. Look at it with the bar in one recording, frame by frame.
- A failure halfway still gives back the fades (`finally` in `apply_mode`).
- IRIDIUM's title bars have a close button in the plain text colour, because an accent there would need the reload.

## Remove when

A Hyprland that can replace `hyprbars-button` by a keyword needs no reload in a switch: then `hypr_settle` only has the environment and the keyboard to look at.
