# Use a second screen

Plug it in and press `Super+P` until the card says what you want. It's remembered: unplug the screen, come back tomorrow, plug it in, and it's as you
left it.

## Say what it shows

The card has the screen's name and four choices. Each press goes one on, and the one you stop at is applied after a moment (800 ms), so that you can
skip past one without the screens switching each time.

| | You get | Command |
|---|---|---|
| **Extend** | One desktop across both. The way it starts | `digitalis display extend` |
| **Duplicate** | The same picture on both | `digitalis display mirror` |
| **Laptop only** | The second screen off | `digitalis display panel` |
| **Second screen only** | The built-in screen off, as long as there is another | `digitalis display external` |

The workspace you're on stays in view, whichever screen is left, also if you pull the cable. A screen that comes back has its own workspaces again. While slides or a film fill the
second screen, notifications come up on the built-in one.

If you unplug the last one with **Second screen only** on, the built-in screen comes back. `digitalis display next` goes one on at once, and so does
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
[this example](../reference/hardware.md#example-for-one-laptop). It counts with **Extend** and **Second screen only**, once both the resolution and the
scale are on `default`. **DUPLICATE** has a rule of its own. When you leave it, the second screen may go dark for a moment while Hyprland tells the bar
its new size.

## Set up each screen for itself

Rest on the screen icon on the bar for **SCREENS**: how they are arranged, what each one shows, and the four choices from above. Click the icon for the Screens
window, or run `digitalis display open`.

1. Drag the screens to where they stand. They snap edge to edge, so that the pointer can always cross. `Shift` with an arrow key puts the picked one on
   the other side of its neighbour.
2. Pick a screen, and choose **EXTEND** for a desktop of its own, **DUPLICATE** for the picture of any other screen, or **OFF**. Set its resolution, refresh
   rate, scale and rotation.
3. Press **APPLY**, then **KEEP** if you like it. After 15 seconds without an answer it all goes back, so a size that your TV can't show is no trouble.
   It also goes back at the next login if you switch the computer off in that time.

One screen can mirror while another extends. Each keeps its settings, on whichever port you plug it in. `Super+P` sets all of them alike again.

The same from a terminal:

```sh
digitalis display screen HDMI-A-1 mirror eDP-1
digitalis display screen DP-1 res 2560x1440@144 scale 1.25 at 2048x0
digitalis display screen DP-1 turn 90
```

## A screen that a program makes

A TV over Wi-Fi, or a tablet beside the laptop: a program can make a virtual screen in Hyprland and stream it. Digitalis has nothing to set up for that.
While the program runs, its screen is on the map like one on a cable, and it keeps its settings for the next time. To see how that looks:

```sh
hyprctl output create headless TABLET
digitalis display screen TABLET res 1920x1080@60 extend
hyprctl output remove TABLET
```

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
