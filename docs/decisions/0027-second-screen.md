# 0027 A second screen by rules in a file

`Super+P` writes monitor rules for every port into `current/display.conf`. A screen that leaves **DUPLICATE** is switched off for a moment first, or it gets no bar.

_Decided 2026-12-19, changed 2026-12-26. Seen on Hyprland 0.53.3 and Waybar 0.15._

## Context

A rule set with `hyprctl keyword monitor` is gone after the next reload, and it exists only for a screen that is there.
A screen plugged in later would come up by the general rule and then change to the chosen one: two mode sets, and the picture goes twice.

With **SECOND SCREEN ONLY**, the panel of a laptop is off. If the other screen goes, somebody has to switch the panel on again, or nothing shows.

When Hyprland stops mirroring a screen, it announces that screen again without its place and size: its `xdg_output` gets a name but no `done`.
Waybar waits for those before it makes a bar. So after **DUPLICATE** the second screen had no bar until it was unplugged, and a restarted Waybar had none either.

## Decision

- `display_rules` in `lib/digitalis/display.py` writes a rule for each port that the kernel lists, plugged in or not.
- The file is sourced after `local.conf`, so that what was chosen on the card wins.
- The panel's rule says `disable` only while Hyprland drives another screen. `DisplayWatch` writes the file again when a screen comes or goes.
- `display_sync` writes the file and reloads Hyprland, in one function. A reload applies a rule to the screen it names and leaves the others as they are.
  When a render only wrote it, the watch then found nothing to do: with **SECOND SCREEN ONLY**, the panel stayed off after an unplug.
- `leave_mirror` switches the screen off and waits up to a second for that. The reload then brings it up as if it had just been plugged in.

- `display_sync` keeps what you look at in view: the workspace with the focus is shown wherever it is then. Hyprland itself moves the pointer to the screen
  that stays before it moves the workspaces, and so shows another one there.
- It also notes the workspaces of a screen that goes off or starts to mirror (`desks.json`), and gives them back. Hyprland does so after an unplug, but
  not after **DUPLICATE**. A workspace that a screen shows only while another one is off stays that other one's.
- After a cable was pulled or plugged in, `stay_with` shows the workspace that had the focus before, and gives the other screen back the one it showed
  until then. It leaves the view alone if you've gone to another workspace meanwhile. While the session is locked, it goes by the focus from before: Hyprland
  gives it to the screen with the pointer then.
- When the last screen goes, Hyprland moves its windows to a screen of its own that no request lists. `bring_in` reckons where that was, so that each
  floating window is at its old place on the next one.
- When the built-in screen goes off, the other one moves to `0,0`, and its bar and wallpaper stay beside it until the next reload. So `lay_layers` looks,
  and reloads once more. `DisplayWatch.lay` does the same after any other reload, for a screen that your own `local.conf` moves.
- While a fullscreen window fills another screen and the built-in one is on too, the notifications come up on the built-in one: `DisplayWatch.cards` switches
  mako's mode `aside`.

## Consequences

- The second screen goes dark for a moment when it leaves **DUPLICATE**.
- Hyprland drops a client that leaves 64 events unread. `DisplayWatch` connects again and then looks at the screens, because it may have missed one.
- Nothing else may write `display.conf` in a running session.

## Remove when

For `lay_layers`: in a sealed session with two screens, make it return at once and run `digitalis display external`. The bar must be at the second
screen's left edge.

For `leave_mirror`: Hyprland sends the whole `xdg_output` for a screen that stops mirroring.
To find out, make `leave_mirror` return at once and go from **DUPLICATE** to **EXTEND** with two headless screens in a sealed session. The second one must have a bar.
