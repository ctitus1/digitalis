# 0005 Seeing a drag that nobody reports

`widgets/zones` finds a drag by comparing the place of the focused window with the pointer's, and reads no input device.
Where nothing tells that the button came up, it moves the pointer 3 px and back in one request, and looks whether the window followed.

_Decided 2026-12-09, completed by 2026-12-17. Seen on Hyprland 0.53.3 and its title bar plugin, hyprbars._

## Context

The zones have to show while a window is dragged, and the drop has to land where the button came up. What stands in the way:

1. Hyprland sends no event for a drag. A bind can report the left button, but the plugin keeps the press and the release on a title bar to itself.
2. The plugin ignores a release while the pointer is over a layer in `top` or `overlay`. With the bar there, a window let go over it stayed on the pointer until the next click (8 of 8). A [fix for the plugin](https://github.com/hyprwm/hyprland-plugins/pull/704) was proposed and closed.
3. Hyprland moves a dragged window as it handles each move of the pointer, but only once the pointer is a whole pixel from where it last moved the window. `cursorpos` is rounded down.
4. Its edge snapping (`general:snap`) holds a window still at an edge, which looks like a release. A reload of the config turns snapping on again, and a mode switch can bring one in the middle of a drag.
5. A key that moves a window carries the pointer along, which looks like a drag.
6. A tiled window that is picked up starts to float. So does one that a key or a rule floats a moment before it is dragged, but that one doesn't return to the layout on release.
7. Hyprland lists `_NET_WM_MOVERESIZE` as supported and ignores it. An app that moves itself, such as a picture-in-picture video, stays where it is.

Tried and dropped:

| Tried | What happened |
|---|---|
| Pointer, window and monitors in three requests | 13 to 27 ms a look, and a moving pointer had left the window by the last one. Fast drags were seen after up to 455 ms, or never. One request: 130 to 210 ms |
| A thread that keeps the pointer below the bar, every 3 ms | 1 of 5 releases still stuck, and all flicks |
| The nudge and the way back in two requests | The held window shook by 3 px, three times a second |
| A nudge of 2 px | Rounded down, it could be less than the pixel of 3. Every other window held for a split counted as released |
| A split after 0.3 s of holding still | It caught ordinary pauses |

## Decision

- **A look** (`Zones.look`) asks for the pointer and the focused window in one request, every 50 ms at rest and every 16 ms in a drag. It slows down when nothing moves, under a fullscreen window and while the screen is dark or locked.
- **A drag** is a window that keeps its place at the pointer over 8 px of the pointer's travel (`step`).
- **The release** comes from the first of these: the binds (`digitalis:release`, for a drag with Super), a tiled window that returns to the layout, a window that stops following the pointer, or the nudge.
- **The nudge** (`nudge`) moves the pointer 3 px towards the middle of the screen, asks for the window, and moves the pointer back. Hyprland draws nothing until it has done the whole request, so nothing is seen to move.
- **During a hold for a split** there is no nudge. One comes at its end, so that a window released meanwhile doesn't split anything.
- **The zone** is the one where the button came up (`release_point`), worked out from the window's place. The pointer may have moved on.
- **Snapping** is off during a drag. `on_config` turns it off again after a reload. `RUN/zones.snap` lets the next run restore it if this one is killed.
- **A window that has no title bar** and whose app wants to move itself is moved by `grip()`.

## Consequences

- Waybar has to stay on the layer `bottom`. There, 32 of 32 pushes and flicks into the bar ended with the release.
- `misc:animate_mouse_windowdragging` has to stay off, or the window doesn't follow within the request.
- `binds.conf` sends `digitalis:press`, `release` and `modpress`. A widget or script that moves the pointer with a window sends `digitalis:snap` first.
- `RUN/dragging` keeps the bar's panels closed during a drag, and for `MARK_TAIL` after it.
- `tests/windows/test_zones.py` has the screens and the drop, with made-up answers. No test has a real button, so try a drag by the title bar, one with Super, a flick into the bar and a hold by hand.

## Remove when

Hyprland reports the start and the end of a drag, or the plugin passes on its presses and releases. Then `watch`, `nudge` and the looks can go.
