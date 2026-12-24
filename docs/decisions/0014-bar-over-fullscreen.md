# 0014 The bar over a fullscreen window

`Super+Z` moves the running bar to the overlay layer and back. A small library loaded into Waybar makes it visible again behind a translucent fullscreen window.

_Decided 2026-12-10. Seen on Hyprland 0.53.3 with Waybar 0.15._

## Context

Hyprland draws only the overlay layer above a fullscreen window. The bar can't live there, nor on the top layer.
There, the title-bar plugin loses the button's release over the bar, and a window dragged to it sticks to the pointer.

What was tried for a short look at the bar:

| Way | Why not |
|---|---|
| A second Waybar on the overlay layer | 125 ms until it shows, and a second tray that Waybar warns about |
| Moving the bar with Waybar's `SIGUSR1`, both ways | Up in 3 ms, but once back it is invisible |
| Reloading Waybar to put it back (`SIGUSR2`) | It is visible again, after a split second in which the bar loads |

The second way fails because of Hyprland.
When a layer changes while its screen shows a fullscreen window, `LayerSurface` sets its opacity to 1 on the overlay layer and to 0 on any other.
Only layers of the top level get it back when fullscreen ends. So the bar was gone behind the glass of a fullscreen terminal, where it had shown blurred before, and it stayed gone afterwards.
A surface that is newly mapped is always visible.

gtk-layer-shell maps the same window afresh, without a reload, if the compositor is too old for `set_layer`. It tells that by the version of the layer surface's protocol.

## Decision

- `templates/waybar-config.jsonc` redefines Waybar's second mode, `invisible`, as the overlay layer with everything else the same. Nothing under the bar moves.
- `lib/digitalis/peek.py` sends `SIGUSR1`, and only if `hyprctl layers` has the bar on the other layer. The signal is a toggle, and a reload in between would reverse it.
- `digitalis bar` compiles `widgets/bar/waybar-remap.c` and preloads it into Waybar alone.
  While `RUN/bar-remap` exists, the library reports version 1 for a layer surface, so gtk-layer-shell maps the bar afresh. `peek` makes that file for the step back only.
- The first press stays as a process. It puts the bar back once nothing covers it, so that the bar never stays over the title bars.

## Consequences

- The bar is up about 50 ms after the key and back after 54 ms. Most of that is the start of `digitalis`.
- Without a C compiler, the bar stays hidden until the window leaves fullscreen. `peek` then sends it up and back, which shows it.
- The rule for `waybar` in `config/hypr/rules.conf` has `no_anim`, because a fade would lag behind the key.
- The hover panels ask which layer the bar is on, so they work during a peek ([0030](0030-bar-panels.md)).
- A process that is slow to catch the second press would lose it. `peek` sets its handlers before it writes its PID, and `tests/core/test_small.py` holds that.

## Remove when

Hyprland gives a layer that leaves the overlay under a fullscreen window its opacity back.
To find out, rename `waybar-remap.so`, press `Super+Z` twice over a translucent fullscreen terminal, and look for the blurred bar.
Without the library, Waybar also loses what else is in it: the header of `waybar-remap.c` lists that.
