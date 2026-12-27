# 0038 Night light through Hyprland's colour matrix

The session's watch gives Hyprland a colour matrix for each screen, and the graphics card applies it to the finished picture.

_Decided 2026-12-26. Tried on Hyprland 0.53.3._

## Context

GNOME, Windows and macOS warm the screen in the evening, and people look for it. There are four ways to do it on Hyprland:

- **A screen shader.** Hyprland takes one, and the screen effects need it. It also redraws the whole screen, and screenshots come out warm.
- **`hyprsunset`**, Hyprland's own program, isn't in Ubuntu's archive.
- **`wlsunset` or `gammastep`** are in it. They set gamma ramps, need a place on Earth or their own times, and would be one more program to install, start and
  keep alive.
- **`hyprland_ctm_control_manager_v1`**, the protocol that `hyprsunset` uses. A matrix for each screen, in some 100 lines of Python.

## Decision

`NightWatch` in `lib/digitalis/night.py` speaks the protocol. It is part of the session's watch, which runs all the time anyway.

- The matrix lives as long as the connection. If the watch is started again, it sets it again within a second.
- Hyprland takes one program at a time. Without any warmth the watch lets go, so that `hyprsunset` can have the screens.
- It has two fixed times and doesn't ask where you are.
- White is Tanner Helland's fit of the black body, which redshift and `hyprsunset` use too, so that a number of kelvin means the same.

## Consequences

- It goes with every screen effect and costs no frame. Screenshots, recordings, the screens that mirror through a program and the colour picker have
  the true colours.
- A headless screen has no such matrix. The tests see what Hyprland was told, and not the colour.
