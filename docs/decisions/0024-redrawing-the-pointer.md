# 0024 Having the pointer drawn in a new theme

After a mode switch, `widgets/common/recursor.py` puts a transparent surface of 3 x 3 px under the pointer for a moment and asks for two cursor shapes in a row.
That makes Hyprland draw the pointer from the new theme.

_Decided 2026-12-10, completed by 2026-12-22. Seen on Hyprland 0.53.3._

## Context

`hyprctl setcursor` loads a theme and leaves the picture on the screen as it is.
Hyprland looks a shape up only when an app asks for one, and ignores an app that asks for the shape it has already (`setCursorFromName` in `Renderer.cpp`).
A pointer at rest on a window kept the old mode's colours until it met something with another shape. Moving it within the window changed nothing, and no command of Hyprland redraws it.

So a client has to ask, and only the client that the pointer is in can. A surface that opens under the pointer has effects of its own:

1. Hyprland looks for the surface under the pointer when one maps, but a new layer starts fully transparent and is passed over. It doesn't look again while the pointer rests. A warp to the same place makes it look.
2. Each warp is a motion for the app below. It also pulls a moving pointer back to where it was read: by 15 px in 7 of 8 sweeps at 1,500 px/s.
3. If a layer releases the keyboard while the surface is there, Hyprland focuses the window it had last (rule 3 of [0004](0004-modal-submap.md)). That brought a hidden drop-down terminal back out when the console was closed 0.57 s after `Super+T`, in 4 of 10.

## Decision

- **Two shapes in one message,** a crosshair and then the arrow, and the surface goes in the same write. Hyprland handles all of it between two frames. The pointer returns to the app, which asks for its own shape as after any enter. A hand or a text cursor can show as an arrow for one frame.
- **The warp** comes after the first frame of the surface, `WARPS` times at most. Before each one the pointer is read again. If it moved, the surface goes there first (0 of 8 sweeps pulled back, and the shape was still asked for in 8 of 8).
- **Waiting:** while a layer holds the keyboard and the focused window is hidden (`_unsafe`), `kick()` waits up to `HOLD_MAX` and then gives up (0 of 10 terminals came back).
- **Not at all** on Hyprland 0.57 and later (`needed`), under a fullscreen window, or with the pointer on another screen than the focused one. A held button keeps the pointer in its app, so nothing happens then either.
- **Plain Python on the Wayland socket.** There are no bindings to install and nothing to compile.

## Consequences

- With the pointer on a bar panel, `widgets/quick/panels/app.py` asks from there and doesn't need the surface.
- The hue slider does this up to 30 times a second. `Client.close` drops its handlers, or each connection would stay in memory (9 KB) until Python's collector ran.
- `lib/digitalis/brightness.py` and the tests use `Client` too.
- `tests/quick/test_recursor.py` holds that no connection stays behind. The picture of the pointer has to be looked at by hand.

## Remove when

Hyprland is 0.57 or newer, which draws a new theme at once ([hyprwm/Hyprland#16036](https://github.com/hyprwm/Hyprland/pull/16036)).
Keep `Client`, which the idle dim needs.
