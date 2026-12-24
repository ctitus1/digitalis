# 0027 A second screen by rules in a file

`Super+P` writes monitor rules for every port into `current/display.conf`. A screen that leaves **DUPLICATE** is switched off for a moment first, or it gets no bar.

_Decided 2026-12-19, changed 2026-12-21. Seen on Hyprland 0.53.3 and Waybar 0.15._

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

## Consequences

- The second screen goes dark for a moment when it leaves **DUPLICATE**.
- Hyprland drops a client that leaves 64 events unread. `DisplayWatch` connects again and then looks at the screens, because it may have missed one.
- Nothing else may write `display.conf` in a running session.

## Remove when

For `leave_mirror`: Hyprland sends the whole `xdg_output` for a screen that stops mirroring.
To find out, make `leave_mirror` return at once and go from **DUPLICATE** to **EXTEND** with two headless screens in a sealed session. The second one must have a bar.
