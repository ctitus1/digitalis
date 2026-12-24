# Versions, hardware and graphics cards

Which system Digitalis is made for, how it finds out what is in your computer, and what it does so that a second graphics card can sleep.

## Supported versions

Ubuntu <!--n:ubuntu-->26.04<!--/n--> LTS on `x86_64`, with the Hyprland <!--n:hyprland-->0.53<!--/n--> that Ubuntu ships.
Steam, Ollama, Claude Code and the MSI keyboard are optional.

Stay with Ubuntu's Hyprland. Version 0.54 changed some commands and options, and 0.57 no longer reads the `.conf` files Digitalis uses. If you log in
with another series, a notification says so.

## What it detects

Digitalis works out by itself what is in your computer, from files the system keeps, so it doesn't wake the second graphics card (the discrete GPU) to
ask.

| Part | What Digitalis uses |
|---|---|
| GPU that draws the desktop | The one connected to the built-in screen, then the firmware's boot GPU, then one with a connected screen |
| Screens | Their preferred resolution and refresh rate, with position and scale chosen by Hyprland |
| Power | What the power supply or battery says. Without a battery it counts as plugged in |
| CPU temperature | Intel's `coretemp`, AMD's `k10temp` or `zenpower`, then thermal or ACPI sensors |
| Backlight | A firmware one first, then platform, then raw |
| Keyboard layout | GNOME's XKB input sources, then `/etc/default/keyboard`, then US |

Where something isn't detected as it should be, `~/.config/hypr/local.conf` has the last word. A [screen arrangement](../guides/second-screen.md)
you've saved still comes after it.

To see what was detected, as JSON:

```sh
python3 ~/digitalis/widgets/common/hw.py
```

Digitalis sets `AQ_DRM_DEVICES` only if it can prepare a link to both cards, `igpu` and `dgpu`, in `~/.config/hypr/cards/`. Each full render makes them
again.

## Example for one laptop

This `local.conf` runs a 2560 × 1600 built-in screen at 240 Hz and 125%. The keymap is a US one that makes the ISO key beside `AltGr` type `\` and
`|`. Put your own screen and device names in.

```ini
monitor = eDP-1, 2560x1600@240, 0x0, 1.25
monitor = , preferred, auto-right, 1
device {
    name = at-translated-set-2-keyboard
    kb_file = ~/.config/hypr/digitalis.xkb
}
```

## How the GPU sleeps

A hybrid laptop draws its desktop on the integrated GPU and lets the discrete one sleep, which saves the battery. Linux does that by itself, even
while Hyprland has both cards open. A screen on its port, a game or a model in its memory wakes it.

If it stays awake, [find out what holds it](../guides/battery.md#let-the-fast-graphics-card-sleep).

Digitalis reads the card's state from `runtime_status`, which doesn't wake it. `suspended` there is **ASLEEP** here. In `D3cold` the card has no power
at all.

## Scale of Steam, Java and other X11 apps

X11 apps draw at the screen's full resolution and scale themselves, so their text is sharp. They're told by how much at login, as `Xft.dpi`: 120 at a
scale of 1.25. It's the scale of the built-in screen or, without one, the largest in use.

Java programs such as MATLAB would open as grey windows, so `_JAVA_AWT_WM_NONREPARENTING=1` is set.

<details>
<summary>Why it's like this</summary>

**Asking keeps it awake.** Every call of `nvidia-smi` starts the driver's idle countdown again. So the bar, the SYSTEM panel and the console share one
reading, and ask only while the card is active and something holds it open. When it's idle and the same programs hold it, a reading serves for up to
30 seconds. Under load it's asked more often.

**Ordinary apps don't see the NVIDIA card.** Chromium browsers and Electron apps look at every driver as they start, which woke the card and held up
their first window. On hybrid NVIDIA systems they get Mesa's EGL driver, NVIDIA's Vulkan driver is hidden, and GTK 4 does without Vulkan
(`GDK_DISABLE=vulkan`). Digitalis's own widgets still use it, through Mesa. This starts only after Hyprland has opened its cards, because Hyprland
needs NVIDIA's driver for screens on that card. `prime-run` lifts all of it for one program.

**The pointer.** With an NVIDIA card open, Hyprland can give up hardware cursors on every screen, and the login screen's pointer would stay in view
beside the desktop's. So on these systems `cursor:no_hardware_cursors` is 0. Where a screen can't do it, Hyprland draws the pointer itself.
`cursor:use_cpu_buffer` stays automatic.

</details>

[All pages](../README.md)
