# 0036 Pinned windows on a screen that can go

On every screen but the built-in one, a pinned window isn't pinned as Hyprland does it. The session's watch takes it along to each workspace.

_Decided 2026-12-26. Seen on Hyprland 0.53.3._

## Context

Hyprland 0.53 crashes when the screen of a pinned window is unplugged or switched off, and every open program ends with it.
A film in Picture-in-Picture on the TV and a pulled cable are enough, because `rules.conf` pins each of those.

As a screen goes, Hyprland moves its workspaces to another one. For the one that shows, it first makes a new workspace on the screen that is going, and
switches there (`moveWorkspaceToMonitor`). Pinned windows come along to that one, and nothing moves it. The next frame that such a window
draws is then for a screen that doesn't exist.

The crash comes within a frame, and no program is told beforehand. So unpinning when the screen has gone is too late.

## Decision

- `lib/digitalis/pins.py` unpins a window on such a screen at once and gives it the tag `pinned`. After each switch of the workspace there, it moves the
  windows with the tag to the new one.
- The built-in screen only goes when Digitalis switches it off. A window there is pinned as before. `display_sync` writes `display.conf` first, and `settle`
  reads there which screens go off. The watch reads the same file, so it doesn't pin the window again.
- `Super+O` on a window with the tag pins it, and the watch takes that for the wish to unpin it.
- `pin` switches between the two, so a lock keeps the watch and `digitalis display` from doing it both at once.

## Consequences

- On the second screen, a pinned window slides in with the new workspace instead of standing still.
- `hyprctl clients` says `pinned: false` for it. Code that asks has to look at the tag as well (`pins.tagged`).
- Without the watch, a window stays pinned as Hyprland does it, and the crash is back.

## Remove when

Hyprland survives it. To find out, pin a floating window on the second screen in a sealed session with the watch stopped, and remove that screen.
