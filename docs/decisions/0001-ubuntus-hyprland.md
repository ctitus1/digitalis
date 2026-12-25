# 0001 Ubuntu's Hyprland, as it is packaged

Digitalis runs on the Hyprland of the Ubuntu release it is made for, without patches and without a build of its own.
What that version gets wrong is worked around from outside, and marked.

_Decided 2026-12-10. Seen on Hyprland 0.53.3 in Ubuntu 26.04._

## Context

Hyprland changes its configuration and its dispatchers between minor versions, and a plugin runs only in the exact build it was compiled for.
[Upgrading](../develop/upgrading.md#what-later-versions-change) lists what 0.54 to 0.57 change.

Ubuntu packages Hyprland together with its plugins, such as hyprbars for title bars, and `apt` keeps them in step.
A newer Hyprland from elsewhere would repair several faults that Digitalis works around. In return, the plugins would have to be compiled again for every update of it, on the user's computer.
If that fails, there are no title bars until it's repaired.

## Decision

- `install/packages.txt` takes `hyprland` from Ubuntu, and `install/plugins.sh` takes Ubuntu's plugins. Nothing is compiled.
- `HYPRLAND_TESTED` in `lib/digitalis/session.py` names the series. `check_hyprland` warns at login about another one, and goes on.
- A fault of Hyprland is worked around in Digitalis, under a comment that starts with `WORKAROUND`.

## Consequences

- Repairs reach the user with Ubuntu's updates only. A fault of 0.53 can stay for the life of the release.
- A workaround has to switch itself off, or be taken out, on a newer Hyprland. `thaw` and `common/recursor.py` ask for the version.
- 0.57 reads no `.conf` files. All of `config/hypr/` has to be written again before then.
