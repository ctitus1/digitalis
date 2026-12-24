# 0025 Apps don't wake the second graphics card

On a hybrid laptop with an NVIDIA card, the session shows its apps only Mesa's drivers, and GTK 4 draws without Vulkan.
`prime-run` gives one program the card back.

_Decided 2026-12-16, completed 2026-12-21. Seen on Hyprland 0.53.3 with aquamarine 0.10, GTK 4.22 and an RTX 5090 beside an Intel GPU._

## Context

A program that looks for a GPU loads every EGL and Vulkan driver installed. NVIDIA's wakes the sleeping card, and the program waits for it.

| App | First window | With the driver hidden |
|---|---|---|
| Files, and every GTK 4 app, through GTK's Vulkan renderer | 3.4 s, and the card stayed awake while the app was open | 0.45 s |
| Brave, and every Chromium browser and Electron app | 3.9 s | 0.66 s |

Hiding only EGL changed nothing for Brave. Both have to go.

Hyprland itself opens both cards, so that a screen on the second one's ports works without a new login. aquamarine can't add a card later.
That costs no power: with an idle EGL context, as aquamarine holds it, the card was asleep after 30 seconds.

It has a side effect. As soon as an NVIDIA card is one of several, Hyprland's automatic setting draws every screen's cursor itself, also on the Intel GPU.
aquamarine then never touches the cursor plane, so the pointer that the login screen had left there stayed in view for the whole session.

## Decision

All of this is in `lib/digitalis/gpu.py`, and only for a hybrid NVIDIA laptop:

| What | Set by | For |
|---|---|---|
| `GDK_DISABLE=vulkan` | `gpu.conf`, passed on to D-Bus and systemd | GTK 4 apps. Nothing else reads it |
| `__EGL_VENDOR_LIBRARY_DIRS`, `VK_LOADER_DRIVERS_DISABLE` | `app_gpu_env`, after Hyprland has started | Every app |
| Mesa's driver files by name | `widget_env` | The widgets, which keep GTK's Vulkan renderer |
| `cursor:no_hardware_cursors = 0` | `gpu.conf`, if both cards are open | The cursor plane |

- The two variables of `app_gpu_env` can't be `env =` lines in `gpu.conf`. Hyprland reads those before it opens the cards, and needs NVIDIA's EGL for a screen there.
- For apps, EGL is limited by folder and not by file. A snap adds its own folder to the list, but a file that it can't see would leave it without EGL.
- `widgets/common/env.py` keeps a widget's own variables from what the widget starts.

## Consequences

- A program that needs the card has to be started with `prime-run`. The entries of the game launchers start without the two variables (`install/desktop.sh`), and [Steam's games](../guides/games.md) get `prime-run`.
- A new variable has to be added in `app_gpu_env`, `bin/prime-run` and `install/desktop.sh`.
- A desktop PC, or a laptop whose screen is on the NVIDIA card, gets none of this.

## Remove when

The NVIDIA driver can be asked for its devices without waking the card.
To find out, let the card sleep, start a GTK 4 app with `env -u GDK_DISABLE`, and watch `runtime_status`.
The cursor setting goes when Hyprland decides on hardware cursors for each screen by itself.
