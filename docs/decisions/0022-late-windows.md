# 0022 A window that opens after its scratchpad was put away

If an app was started from the scratchpad or the drop-down terminal, and its window opens after that was put away, the window goes to the workspace in front and gets focus.

_Decided 2026-12-17. Seen on Hyprland 0.53.3._

## Context

Hyprland opens an app's first window on the workspace that was in front at the launch (`misc:initial_workspace_tracking = 1`, the default).
It does so silently, and also if that workspace is a scratchpad that has been put away since.
A terminal takes about 0.35 s to open. Put the scratchpad away in that time, and the app seemed never to start (3 of 3).

A window can also be on a hidden scratchpad on purpose: sent there with `Super+Alt+S` or from the overview, placed by a window rule, or the drop-down's own terminal.
So the watcher needs to know whether the launch placed it.

- Hyprland sets `HL_INITIAL_WORKSPACE_TOKEN` in the environment of what it launches. Child processes inherit it, so the first process of the chain with the same token started with the launch.
- The token places only the first window. A window that the app opens later appears in front anyway.
- A window's address can't tell a first opening from a later one. Hyprland gives the address of a closed window to the next one (10 of 10), and a list of known addresses hid every late window but the first.
- The window and the put-away arrive in one burst of events, in either order. Asking Hyprland afterwards gives the state after both.

## Decision

`_Late` in `widgets/common/modal.py` follows from the events when each scratchpad was visible.
At the end of a burst it moves a window to the front if one of these is true:

- It opened on a visible scratchpad that was put away within `LATE_GRACE_S`.
- It opened on a hidden scratchpad, and its launch falls in a time when that one was visible. `LATE_BEFORE_S` and `LATE_AFTER_S` widen that time: a wrapper can start the app a moment after the launch, and the watcher can hear of the scratchpad a moment late.

The window gets focus with `cursor:no_warps` on, because `focuswindow` otherwise moves the pointer to the middle of the window and shows a pointer that a key press had hidden.

## Consequences

- A window without a token stays where it is. So does one whose launch came while the scratchpad was hidden, such as `exec [workspace special:scratch]`.
- The watcher reads `/proc/PID/environ` of the new window's process and its parents, for this token only.
- The times come from `CLOCK_BOOTTIME`, the clock of a process's start time in `/proc`.
- No test covers this. It was checked in the live session.

## Remove when

Hyprland opens such a window on the visible workspace by itself.
