# 0023 Screens that come back

Every widget keeps what it has of each screen (`wl_output`) for as long as it runs, also after the screen is gone.
Before the wallpaper opens a window on a screen, it asks Hyprland whether that screen is still there.

_Decided 2026-12-22. Seen on Hyprland 0.53.3 and GTK 4.22._

## Context

A TV that loses its signal for a moment comes back under the same name. So does one that goes from **DUPLICATE** to another arrangement.
Hyprland then drops the objects that programs hold of the old screen.
A program that names such an object, even only to release it, gets the protocol error `invalid object`, and that ends it.

GTK releases a `wl_output` when it hears that the screen is gone, or when the last reference to the `GdkMonitor` is dropped. So two things went wrong:

- A TV that was back within a moment ended the wallpaper, the panels, the console, the menus, the overview, the capture toolbar, the volume card, the drag zones and the password prompt. The session's watch needed up to 30 s to start them again.
- A panel last opened on the TV ended the next time it opened, on the laptop's screen.

## Decision

- `hold_screens()` in `widgets/common/env.py` keeps every `GdkMonitor` and the list itself. `ours()` calls it, so each widget has it.
- `still_there()` makes a round trip and then asks whether the monitor is valid. The wallpaper calls it just before it opens a window on a screen: one that went and came back meanwhile is another one to Hyprland.

## Consequences

- Each screen that comes costs a few hundred bytes until the widget ends.
- `widgets/zones/edges.py` has a Wayland connection of its own and does release the screen. If Hyprland ends that connection, it connects again.
- `tests/session/test_screen_back.py` takes a screen away and brings it back while the widgets are up, and while they are too busy to notice.

## Remove when

Hyprland accepts the release of a screen that is gone. To find out, return at once from `hold_screens()` and run that test.
