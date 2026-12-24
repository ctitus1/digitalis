# 0006 Waking windows that stay suspended

After a switch to a GTK 4 window, `widgets/thaw` opens and closes an invisible X11 window on its workspace.
That makes Hyprland tell the GTK 4 window again that it is visible.

_Decided 2026-12-10, completed by 2026-12-21. Seen on Hyprland 0.53.3, Ghostty 1.4.0 and XWayland._

## Context

A compositor tells a window on a hidden workspace that it is `suspended`, and takes that back when the workspace is shown.
Hyprland up to 0.54 sends the whole state of a window for every single change.
A switch changes two things for the window it focuses, so one burst holds `focused, suspended` and then `focused`.
GTK 4 adds the states of a burst together, and the window goes on believing that it is suspended.
Ghostty 1.4 doesn't draw while suspended, so its terminal stayed frozen until a focus change or a closing window made Hyprland send the state again.
Ghostty, GTK and Hyprland 0.53 have no setting for this.

Hyprland sends every window of a workspace its state when any window there closes. A window that opens and closes is therefore enough, but it has effects of its own:

1. **It can be lost.** Hyprland (`xwayland/XWM.cpp`) shows an unmanaged X11 window at the first commit after it has matched the window to its surface. XWayland sends both at once. If Hyprland reads the commit first, the window never shows: about 1 in 130, and 1 in 55 in one night. Of 9 lost windows left up for a second, none came. A redraw didn't bring one either. Unmapped and mapped again, 10 of 10 came up in 1 to 17 ms.
2. **It takes the pointer off the bar.** When Hyprland maps any window, it hands the pointer to the focused window (`CWindow::mapWindow` calls `sendMotionEventsToFocused`). An empty input shape or a place far from the pointer changes nothing (8 of 8). After a switch from the bar, the next click or scroll went to the terminal (24 of 24).
3. **It opens on the workspace in front.** On a drop-down terminal that is still starting, it was the only window. When it left, Hyprland closed the special workspace as empty, and the first ``Super+` `` of a session showed nothing.
4. **It can't be sent to a hidden workspace.** Hyprland hides a 1 x 1 X11 window and then finds no window by its address.

The bar also loses the pointer without this window. When the scratchpad or the drop-down is put away over an empty workspace, Hyprland moves the pointer onto the bar without a `wl_pointer.frame`.
GTK 3 holds such a motion back and drops the next scroll: the first wheel notch was lost in 10 of 10 after a held click, and in 5 of 10 after a tap.

Tried and dropped:

- `hyprctl dispatch movecursor` to give the pointer back. Its motion has no frame either, and the first notch was lost (6 of 6).
- A Wayland window. It would need rules to stay out of the layout and away from the keyboard. Only X11 windows can be unmanaged.

## Decision

- **The pulse.** `Pulse` is a transparent, unmanaged tooltip window of 1 x 1 px, mapped for about 10 ms. `thaw()` maps it after a switch, sends it to the focused window's workspace if it opened elsewhere, and unmaps it.
- **A lost map** is made again after `MAP_TRY`, for up to `MAP_WAIT` in all.
- **No pulse** if the focused window isn't on the special workspace in front, or isn't visible at all. Neither has anything to wake.
- **The pointer.** `Hand` is a virtual pointer that moves 1 px and back in one message, with a frame for each move (24 of 24). It does so only for a switch or a put-away that a click or a scroll asked for, with the pointer on a layer. After a key it would show a pointer that `cursor:hide_on_key_press` had hidden.

A terminal on a workspace draws 44 to 63 ms after the switch, on a special workspace after 64 to 69 ms. The helper's part is 4 to 35 ms.
It sleeps on Hyprland's event socket and doesn't load GTK.

## Consequences

- Everything that lists or watches windows has to leave out the class `digitalis-thaw`: the bar's tabs, the menus, the overview, the capture tool, the drag zones and `modal.py`.
- `config/hypr/binds.conf` and `widgets/bar/ws.sh` send the custom events in `BY_POINTER` before they switch.
- Without XWayland or libX11 the terminal stays frozen, and `thaw.log` says so.
- After a put-away by key, the first wheel notch over the bar can still be lost if the pointer rests there and hasn't moved.
- `tests/windows/test_thaw.py` holds that the last of several quick switches is woken. No test covers a real Ghostty, a lost map or the pointer. Those were measured in a live session.

## Remove when

Hyprland is 0.55 or newer, which sends one state for each burst ([hyprwm/Hyprland#14227](https://github.com/hyprwm/Hyprland/issues/14227)).
`thaw.py` exits at once there (`FIXED_IN`), and the session's watch doesn't start it again (`THAW_FIXED` in `lib/digitalis/watch.py`).
The scroll lost after a put-away is a fault of its own: check it before `Hand` goes.
