# 0035 Each screen has settings of its own

A screen can show a desktop of its own, the picture of any other screen, or nothing, each with its own size, scale, place and turn.
They stand beside the choice of `Super+P`, which is for all screens alike.

_Decided 2026-12-25. Seen on Hyprland 0.53.3._

## Context

`Super+P` has four choices for "the second screen". With a TV and a monitor, one may mirror while the other extends, and each has its own resolution.
Some screens are made by a program, such as one that streams to a TV. They should be set up like any other.

After a change straight from one mirrored screen to another, Hyprland 0.53 keeps the screen in the first one's list of mirrors.
If it then stops mirroring and is unplugged, Hyprland crashes, and the session ends. Four steps on headless screens show it:
mirror `A`, mirror `B`, extend, remove. With the screen off in between, nothing happens.

## Decision

- `screens` in the `display` part of `state.json` has the settings of each screen. The key is its maker, model and serial number, so that it keeps them on
  another port. Two alike, and one that doesn't say, go by their port.
- `screen_rules` in `lib/digitalis/display.py` writes them after the rules of the mode. Hyprland takes the last rule that fits.
- Setting one screen fixes the others as they are. `Super+P` then goes back to one choice for all, and each keeps its resolution and scale.
- One screen always stays on. A screen shows a desktop of its own while the one that it mirrors isn't there, and a mirror of a mirror gets the first one's
  picture, because Hyprland can't mirror a mirror.
- `leave_mirror` switches a screen off before it changes from one source to another.
- `digitalis display apply 15` undoes a change unless it is told to keep it. It is a program of its own: if the window that asks ends, or shows on a
  screen that went dark, the old settings still come back. Until then `before` in `state.json` has them. If that program is ended as well, or the
  power goes, `trial_over` takes them from there: the watch after a few seconds, or the next login. `RUN/trial.lock` says that the program still lives.
- No answer from Hyprland isn't "no screens": `display.conf` stays as it is, and the watch tries again.
- A virtual screen that a program makes is a screen like any other, for as long as it exists. Digitalis doesn't start such programs or know of them. The
  screen names no sizes, so `VIRTUAL_MODES` are offered for it.
- `widgets/common/arrange.py` puts the screens edge to edge. With a gap the pointer can't cross, and where two overlap both show the same windows.

## Consequences

- A screen goes dark for a moment when its source changes.
- `digitalis display res` and `scale` still set all other screens, except those with a size of their own.

## Remove when

For the switch-off between two sources: Hyprland takes a screen out of the old source's list when it gets a new one. Do the four steps in a sealed session.
