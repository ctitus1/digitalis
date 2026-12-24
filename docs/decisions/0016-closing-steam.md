# 0016 Closing Steam's windows

A Steam window that is asked to close goes to a hidden workspace with the same request, because Steam shows it empty for up to 2 seconds.

_Decided 2026-12-17. Seen on Hyprland 0.53.3 with Steam's client under XWayland._

## Context

Steam clears a window within 50 ms of the request to close it, and destroys it later.
Hyprland's title bar and border then framed an empty, see-through window.

| Way to close the Friends List | Until it's destroyed |
|---|---|
| `closewindow`, which `Super+Q` and the title bar's button use, 7 closes | 0.2 to 2.1 s, median 1.0 s |
| Steam's own × | 0.17 to 0.36 s |

Hyprland unmaps the window within 17 ms of that, so the wait is Steam's. Its log, `webhelper.txt`, says "Applying safe browser shutdown workaround".

Steam can also refuse to close a window, or ask something first. A window that is only hidden would then be lost to the user.

## Decision

- For the classes in `CLOSE_HIDE`, `closewindow` and a move to `special:digitalis-closing` go to Hyprland in one batch. The window leaves the screen with the next frame, and focus moves on.
- `hidden_gone` in `lib/digitalis/closing.py` follows the window. If it is still there after `CLOSE_HIDE_BACK` seconds, it returns to its workspace and gets focus.
- It asks until it has seen the window there or gone. Hyprland can be too busy to answer, and a window that is given up on stays out of sight.

`Super+Q` runs `config/hypr/scripts/dg.sh`, which has a copy of the list and of the workspace's name, because starting Python takes longer than the request.

## Consequences

- A new class goes into both lists.
- Steam's own × doesn't come through here, so its short empty frame stays.
- `tests/core/test_ending.py` has a window that comes back and one that is followed without an answer.

## Remove when

Steam destroys a window as soon as it has cleared it.
To find out, empty `CLOSE_HIDE` and the case in `dg.sh`, and close the Friends List a few times with `Super+Q`.
