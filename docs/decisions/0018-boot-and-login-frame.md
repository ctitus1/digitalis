# 0018 One frame from the boot menu to the login screen

GRUB, the boot splash and the login screen show the same first frame of the rain, and each draws only what it can on top of it.
At login, a GNOME Shell extension lets the rain fall over a still that needs no extension.

_Decided 2026-12-10, completed by 2026-12-22. Seen on GRUB 2.14, plymouth in Ubuntu 26.04 and GNOME Shell 50._

## Context

Three programs draw the way from power-on to login, and each had its own picture, so the rain jumped at each change.
None of them can do all that the design needs:

- **GRUB** can't blur, and its text is 1-bit. It paints a theme's components in reverse order of the file (`gui_canvas.c` adds each at the head of its list), and never draws a progress bar less than 28 px tall.
  When an entry starts, the menu goes and the terminal shows: a dark box on black for the seconds that the kernel takes to load. With a theme set, `00_header` ignores `GRUB_BACKGROUND`.
  With `gfxpayload=keep`, Linux takes over the framebuffer, and the menu's last frame ("STARTING IN 0 S") flashed up when the login screen took the display.
- **Plymouth** started on the firmware's framebuffer at 0.8 s. The Intel driver loaded at 3.1 s and set a mode at 4.2 s, so the splash went black and came back.
  Its own gradient has another curve than the picture, and `Image.Crop` makes text thinner.
- **GDM's greeter** runs GNOME Shell as another user, which reads no home folder. St can't blur what is behind a panel.

What was tried and didn't work on the login screen:

| Tried | Result |
|---|---|
| St's `box-shadow` for the panel | It is a gaussian under the whole box, so the 60% glass showed a black block with a halo |
| St's `border-image` for the shadow | It samples its slices at the wrong size at a scale of 1.25 |
| A GLSL effect for the shadow | Its texture is larger than the actor, so the curve came out 2 px too far |
| The rain's timer at idle priority | The rain stood still for 200 to 490 ms at each Shift, Ctrl, Alt or Super. Shell eases its caps-lock warning then, even while hidden, and at 240 Hz its redraws left the timer no turn |
| Stepping without looking at frames | The rain ran all night behind screens that were off |
| `letter-spacing` on the user's name | Shell sizes the label without it, so every name became "..." |
| Two quoted names in `font-family` | St rejects the whole list |
| GNOME's own pointer | It changed at sign-in, or stayed on the panel beside Hyprland's |

## Decision

`boot/generate.py` runs the rain for `FRAME0_TICKS` ticks from a fixed seed. It writes the state of every stream into plymouth's script and the greeter's `rain.json`, and the drawn frame into the backgrounds of GRUB and the login screen.

- **GRUB.** All that never changes is baked into the background at the screen's own mode (`GRUB_GFXMODE`), so it shows unscaled. The bar's segments are holes in a mask over GRUB's bar.
  `boot/grub/05_digitalis` puts the frame behind the terminal and wraps `load_video`, which every Linux entry calls first, so that it repaints the clean frame. The terminal's box is in pixels: in percent, its picture was out of line with the background.
- **Plymouth.** `UseSimpledrm=0` puts the display driver into the initramfs, and plymouth waits for it while GRUB's frame stays. `hybrid_panel` in `install/boot.sh` says where that is done. Without the NVIDIA driver the initramfs has 55 MB instead of 236.
- **Login.** The still comes from Ubuntu's own setting for the greeter. The extension in `boot/gdm/rain` covers it with the splash's sprites, in one layer for each monitor. `shadow.js` draws the shadow with cairo, on its own.
  The timer runs above the redraw (the longest gap was then 47 ms at 40 key events a second), and stops if nothing was painted for a second.

## Consequences

- The rain's rules exist three times: the class `Rain`, `boot/plymouth/digitalis.script` and `boot/gdm/rain/sim.js`. Change them together. `generate.py simcheck` compares the first and the third.
- `generate.py verify` compares the first frame of all three, pixel for pixel.
- A picture for one resolution only fits that one. `install/boot.sh` leaves GRUB alone if it can't read the screen's mode.
- An error in the extension, or a Shell version that it doesn't list, leaves the still and the stock login.
- The screens keep the mode they were installed in, because they can't follow a mode switch without root.
