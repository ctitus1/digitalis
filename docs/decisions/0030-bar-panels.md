# 0030 How the bar's panels follow the pointer

A thread compares Hyprland's pointer position with the bar's layout, because Waybar reports no hover.
All panels hang in one layer that covers the screen, and only the card takes the pointer until a panel is pinned.

_Decided 2026-12-09, completed by 2026-12-22. Seen on Hyprland 0.53.3, Waybar 0.15.0, GTK 4.22 and PyGObject 3.56._

A panel is *peeking* while it is open because of the pointer, and *pinned* once it holds the keyboard.

## Context

A panel should drop under the reading the pointer rests on, follow it along the bar and close when it leaves. What stands in the way:

1. Waybar has no hover events. Its accessibility tree has each label with its place, but one reading is about 115 calls and 8 to 25 ms, or up to 400 ms for each call while the bar is busy.
2. libatspi isn't thread-safe. Its D-Bus connection is served by GTK's main loop, so a scan on another thread deadlocked both when the bar restarted. No panel opened again.
3. Panels are 352 to 476 px wide under readings of 55 to 150 px. The way down to a far corner of the card crosses the next reading.
4. Hyprland sends `closelayer` as a layer unmaps, but keeps it in `hyprctl layers` until it has faded (`CCompositor::cleanupFadingOut`). The list read at the event still had the layer in 6 of 10 closes.
5. GTK sends no event when a widget moves under a pointer at rest, and a card that slides in reports only the part shown so far.
6. A pinned panel holds the keyboard. Hyprland then sends it every click, also those on the bar, with `y` below 0.
7. GTK drops a drag if the surface's keyboard mode or input region changes during the press.
8. Hyprland moves a window that goes fullscreen under a pointer at rest, but doesn't send the app the new position. Brave got it 4.7 s later, and YouTube showed its controls again.
9. PyGObject passes `None` for the event of a `Gtk.EventControllerLegacy`, for every kind of event.
10. On this layer, a GTK tooltip appears beside the card, sometimes as an empty box with a shadow.

What was tried:

| Tried | What happened |
|---|---|
| Scan the bar on the thread that reads the pointer | The pointer went unread meanwhile, and a panel that followed it stuttered |
| Aim: any move down holds the open panel for 150 ms | A hand drifts a pixel or two in a sweep along the bar, so the panel stuttered behind it |
| Aim: take the heading from the oldest reading of the last 100 ms | A stroke along the bar and then down lost its panel, 4 of 6. With the last 16 px of travel, 177 of 177 simulated strokes kept it (58 before) |
| Start the rest at the reading that finds the pointer on a module | Panels dropped after 700 to 730 ms instead of 650, and after 840 to 875 over a fullscreen window |
| Start a panel's own reading when it opens | The drop waited up to 100 ms more |
| Take a failed pointer reading for "off the bar" | The panel closed under a pointer at rest and dropped again 650 ms later |
| Pin a peeking panel at a click in it | A slider had to be clicked once and then dragged (7) |
| Update the input region every 120 ms | A pointer that moved straight down reached the window below, and the panel closed |
| Keep the layer mapped while hidden, to save the 31 to 42 ms of mapping | Not done: it would add a layer of the screen's size to every frame |

## Decision

- **Three threads** in `Hover`: `loop()` reads the pointer, `scanner()` the bar and `events()` Hyprland's events. The tree is read over GDBus, which is thread-safe, and only Waybar is asked, with a timeout for each call.
- **The rate follows the pointer:** 12 ms on the bar, 35 ms near it, 150 ms elsewhere or at rest, and one look a second if no bar can be seen.
- **The rest** of `DWELL_MS` counts from where the line between two readings enters the module (`arrived()`). After `AHEAD_MS` the panel's reading starts, and the drop waits for it by `DROP_WAIT_MS` at most.
- **Aim** (`aiming()`) is the safe triangle of menus: a move of `AIM_DY` or more, steeper than 20 degrees and towards the card, over the last `AIM_REACH` px. Then the next module waits for `AIM_MS`.
- **Covered bars:** a layer whose last event was `closelayer` covers nothing, whatever the list says. Each layer of `COVERS` has one surface at a time (Snap one a screen, all together), so its own close is the last word until it opens again.
- **The card's place** is computed (`card_rect()`), not measured. The input region is set on every frame that the layer draws.
- **After the card, the pointer's next reading decides.** `hurry()` asks for it at once, and the close waits for it.
- **Pinning** happens on a click on the module, a key or a focused text field, never on a press in the panel.
- **A fullscreen window** gets the pointer's position again after its animation (`nudge_pointer()`). Games don't.

What the process kept in memory:

| What | Cost | Now |
|---|---|---|
| Buffers of the hidden layer | about 65 MB | Released after `RELEASE_S`. The next open takes about 20 ms more |
| glibc's malloc arenas, one for each reading thread | 48 MB in 22 arenas, after 10 hours | Two arenas (`few_arenas()`) |
| Covers decoded on a thread each | 20 to 60 MB, after some dozens of songs | One thread for all, under 4 MB |

## Consequences

- A bar module is known by the first word of its label (`readouts` in `widgets/common/panels.py`). A new reading needs a word there.
- A layer of Digitalis that covers the bar has to be in `COVERS`, or panels drop on top of it. One that also closes an open panel is in `CLOSES` too.
- A pinned panel releases the keyboard as [0004](0004-modal-submap.md) says.
- `tests/quick/test_app.py` holds that a panel closes with the pointer, and `tests/quick/test_panels.py` that a bar isn't left covered. No test has the aim, the rest or the drop.
- The numbers for the aim come from simulated strokes read every 12 ms. A slow stroke of less than 20 degrees still changes the panel.

## Remove when

Waybar sends hover events with the module's place, or Digitalis draws the bar itself. Then `loop()`, `scan()` and `aiming()` can go.
For 4, 8 and 9, remove the part marked `WORKAROUND` and try the case by hand.
