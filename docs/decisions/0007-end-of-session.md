# 0007 How a session ends

Digitalis closes every window before Hyprland exits, and Hyprland exits before the computer restarts.
Either one the other way round crashed.

_Decided 2026-12-10, completed 2026-12-21. Seen on Hyprland 0.53.3 with hyprbars, systemd-logind and apport._

## Context

**Exit with a window open.** `CCompositor::cleanup` unloads the plugins first and destroys the windows after.
A plugin that is unloaded only queues the removal of its title bars, for the next update of each window, and there is none.
So a window destroys a title bar whose code is no longer in memory, and Hyprland crashes, at each logout with a window open.
The core dump kept the screen frozen for about 6 seconds. Then the Hyprland portal crashed on the lost connection and started again five times against a dead socket.

**Restart while Hyprland runs.** logind ends the session's scope with `SIGTERM` and `SIGHUP` together.
`start-hyprland`, Hyprland's watchdog, got one on each of its two threads. Both handlers joined the watcher thread, and the one that was that thread threw "Resource deadlock avoided".
That was a `SIGABRT` and a crash report at every restart. apport's upload then failed 30 seconds into the next boot.

**After a logout.** logind doesn't end the processes of a session.
Those of Digitalis stayed, and kept their locks and PID files into the next login. The systemd user manager kept `WAYLAND_DISPLAY`, and started the portal against the old socket.

What was tried and wasn't enough:

| Tried | Result |
|---|---|
| End what is still open after 5 seconds | An app that asked "Save changes?" lost the work |
| `systemctl reboot --when=+1s`, then exit | On a busy computer the second passed before Hyprland had gone, and the crash was back |
| Take no answer from Hyprland as "no windows" | A stall of 2 seconds ended the session over an open question about unsaved work |

## Decision

`session_end` in `lib/digitalis/session.py` has [the order](../develop/architecture.md#the-end-of-the-session). These parts of it are easy to undo by mistake:

- It runs as a process of its own, because the terminal or menu it was started from is about to close.
- Animations go off first, so that Hyprland destroys a closed window at once and not after its fade.
- Only a click on the notification ends an app that still has a window. No answer means no.
- A restart is scheduled `SESSION_END_MARGIN` seconds ahead, so that a refusal comes before anything has ended. Once Hyprland has exited, the same command runs again without a delay and replaces the schedule.
- `systemctl reboot --firmware-setup` sets the firmware's flag before it asks for the restart. After a refusal, the flag is cleared.
- Supervisors stop before what they supervise. The keyboard lighting is left alone, because ending it writes to the keyboard, and it ends by itself when Hyprland has gone.

## Consequences

- `hyprctl dispatch exit` still crashes with a window open. So whatever offers a way out has to call `digitalis session end`.
- An app that never closes its window holds the session until someone answers.
- `None` from `windows_now()` is never an empty list. `tests/core/test_ending.py` holds that, and `tests/session/test_logout.py` logs out of a sealed session.
- The restart itself is tried by hand only. `systemctl reboot --firmware-setup --dry-run` sets the firmware's flag for real.

## Remove when

Hyprland destroys its windows before it unloads plugins, and `start-hyprland` survives both signals.
To find out, log out of a spare session with a window open, using `hyprctl dispatch exit`, and look in `/var/crash`.
The question about unsaved work stays either way.
