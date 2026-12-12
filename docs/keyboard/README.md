# MSI MysticLight keyboard (USB 0db0:1605, board MS-1824): reference

What we found out about this laptop's RGB keyboard, measured on this machine (December 2026).
`widgets/kbd/kbd.py` drives it from this; the tools here re-measure it if the firmware changes.

## Safety (read first)

- Only two commands are ever sent: **select** and **colour** (below). Both are volatile; a power
  cycle restores what Windows / the firmware saved.
- **Never send `0xA0` (save to flash).** Never probe unknown packet IDs on this controller: a bad
  write to an embedded controller can leave the keyboard dark until a firmware reflash.

## Protocol (HID feature reports on the hidraw node)

```
02 01 <32-byte zone bitmask, LSB-first>           select zones
02 02 01 DD DD 00 00 0A 01 00 00 R G B 64 R G B    selected zones -> steady colour
02 02 00 00 00 00 00 0A 01                         selected zones -> off (mode 0)
```

- `DD DD` (bytes 3-4): a cycle duration in 1/100 s, little-endian. **Use 0**: anything else turns
  every frame into a slow fade.
- A steady black (`R G B` = 0) still glows faintly; mode 0 is truly off.
- About 0.22 ms per transfer; a select + colour pair per distinct colour, 86 fps worst case.
- **W has no bit of its own.** It only takes a colour sent with the all-ones mask (`ff` x 32), so it
  follows whole-board colours and otherwise holds the last one.

## Zones

26 zones, one LED each: 0-11 light the top three key rows (F-keys, numbers, QWERTY), 12-25 the
bottom three. Position: the middle of the keys the zone lights most, in key widths from the left edge
(x) and from the F-key row (y). Keys listed are the ones the LED clearly lights; light bleeds into
neighbours.

| Zone | Row | x, y | Keys |
|---:|---|---|---|
| 0 | top | 0.1, 1.3 | `` ` ``, Tab |
| 1 | top | 1.3, 0.6 | Esc, F1, F2, 1, 2, Q |
| 2 | top | 3.7, 0.7 | F3, F4, 3, 4, E |
| 3 | top | 5.7, 0.9 | F5, F6, 5, 6, R, T |
| 4 | top | 7.9, 0.9 | F7, F8, 7, 8, Y, U |
| 5 | top | 10.0, 0.9 | F9, F10, 9, 0, I, O |
| 6 | top | 12.2, 0.8 | F11, F12, ScrLk, -, =, P, [ |
| 7 | top | 14.5, 0.9 | Ins, Del, Backspace, ], \ |
| 8 | top | 16.1, 1.3 | NumLk, KP7 |
| 9 | top | 16.9, 0.7 | PrtSc, Home, KP/, KP8 |
| 10 | top | 18.2, 1.3 | KP*, KP9 |
| 11 | top | 18.9, 1.1 | End, KP-, KP+ |
| 12 | bottom | 0.3, 3.4 | Caps Lock, L Shift |
| 13 | bottom | 1.7, 2.9 | A |
| 14 | bottom | 2.7, 4.2 | S, Z, Win, LAlt |
| 15 | bottom | 3.7, 3.4 | D, X |
| 16 | bottom | 5.2, 3.9 | F, C, V, space bar strip (left) |
| 17 | bottom | 7.3, 3.9 | G, H, B, N, space bar strip (middle), space bar strip (right) |
| 18 | bottom | 9.5, 3.7 | J, K, M, ,, AltGr |
| 19 | bottom | 11.6, 3.9 | L, ;, ., /, ISO \ (prints < without the fix), Copilot |
| 20 | bottom | 13.4, 4.2 | ', R Shift, Fn, Left |
| 21 | bottom | 15.0, 3.9 | Enter, Up, Down |
| 22 | bottom | 16.6, 4.2 | KP4, KP1, Right, KP0 |
| 23 | bottom | 17.3, 3.4 | KP5, KP2 |
| 24 | bottom | 18.4, 3.4 | KP6, KP3 |
| 25 | bottom | 19.0, 4.7 | KP., KP Enter |

Not assigned by the measurement: W (no bit, see above), Power, Left Ctrl (it glowed with zone 12 by eye,
but too faintly to score) and Space itself (its strip is lit by 16 and 17). Data: `layout.json`.

## How it was measured

1. `tools/kbdsweep.py` loops: the whole board green for 2 s (a sync mark), then each zone 0-25 in
   turn red on a blue board for 1.2 s. Filmed with a phone from above (`IMG_3684.MOV`, 1920x1080).
2. Frames were extracted with GStreamer (`uridecodebin`, `pixel-aspect-ratio=1/1`, or they come
   out stretched). `tools/key-centres.py` holds each key's centre in that frame. For each zone's slot
   (t0 = 1.2 + 1.2 x zone seconds after the green mark), the redness at every key centre was scored
   against the all-blue frames. The keys that turned red are the zone's members.
3. Spot checks by eye with `tools/kbdtest.py pick ZONE ON OTHERS` (one zone in one colour, the rest
   in the opposite colour; bleed made single-zone tests ambiguous otherwise).

Re-run: `python3 tools/kbdsweep.py` (Ctrl+C stops; then restart the daemon with `digitalis kbd ...`),
film it, and compare against this table.

## Keys that need fixing elsewhere

- **The key labelled `\ |` left of the Copilot key** (bottom row, beside AltGr) is the ISO key (keycode 94,
  xkb `<LSGT>`). With a US layout it types `<`. Digitalis remaps it in `config/hypr/digitalis.xkb`
  (`key <LSGT> { [ backslash, bar ] }`), loaded by Hyprland's `kb_file`. Outside Hyprland (TTY,
  GDM, another desktop) it still types `<`.
- **F8 (keyboard backlight)** is handled by the embedded controller in 20 % steps and is invisible
  to the OS. The kernel's `msi-ec` driver, which would expose it, refuses this firmware: `Firmware
  version is not supported: '1824EMS1.108'`. Digitalis treats its own brightness as a multiplier on
  the hardware level. Adding this firmware to msi-ec would need its EC register map (not attempted:
  that means probing the EC).
- **No Linux RGB tool supports this controller** (OpenRGB included, as of this writing). The
  protocol and zone table above are what a driver would need.
