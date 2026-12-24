# Use a second screen

Plug it in and press `Super+P` until the card says what you want. It's remembered: unplug the screen, come back tomorrow, plug it in, and it's as you
left it.

## Say what it shows

The card has the screen's name and four choices. Each press goes one on, and the one you stop at is applied after a moment (800 ms), so that you can
skip past one without the screens switching each time.

| | You get | Command |
|---|---|---|
| **EXTEND** | One desktop across both. The way it starts | `digitalis display extend` |
| **DUPLICATE** | The same picture on both | `digitalis display mirror` |
| **LAPTOP ONLY** | The second screen off | `digitalis display panel` |
| **SECOND SCREEN ONLY** | The built-in screen off, as long as there is another | `digitalis display external` |

If you unplug the last one with **SECOND SCREEN ONLY** on, the built-in screen comes back. `digitalis display next` goes one on at once, and so does
`Super+P` if the card can't be shown.

## Set the resolution and scale

A screen gets the resolution and rate it asks for, and Hyprland picks a scale. If you want something else:

```sh
digitalis display modes               # what it offers
digitalis display res 2560x1440@60    # a size it doesn't list is tried as well
digitalis display scale 1.5
```

`digitalis display res default` and `digitalis display scale default` undo that. [All values](../reference/commands.md#system).

You can also write your own `monitor` line in [`~/.config/hypr/local.conf`](../reference/files.md#your-own-files), as in
[this example](../reference/hardware.md#example-for-one-laptop). It counts with **EXTEND** and **SECOND SCREEN ONLY**, once both the resolution and the
scale are on `default`. **DUPLICATE** has a rule of its own. When you leave it, the second screen may go dark for a moment while Hyprland tells the bar
its new size.

## If it stays dark

On many laptops the HDMI or DisplayPort socket is wired to the second graphics card (the discrete GPU). If Hyprland was told not to open that card, the
socket is dead.

```sh
digitalis display       # lists the screens, and the ports it can't reach
digitalis gpus both     # opens both cards, from your next login
```

Both is the default. It can't be sooner, because Hyprland picks its cards once, as it starts. `digitalis gpus igpu` is the opposite: only the card that
drives the built-in screen.

[All pages](../README.md)
