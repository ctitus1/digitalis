# MSI MysticLight keyboard

How the lighting controller (USB `0db0:1605`) is spoken to, which lights sit under which keys, and how both were measured.

To light your own, start with [the guide](../guides/keyboard-lights.md). This page is for whoever changes the driver or has a similar board.

<a id="safety-read-first"></a>
## Safety

**Never send `0xA0` (save to flash).**
**Never probe unknown packet IDs on this controller.**
A bad write to the embedded controller can leave the keyboard dark until a firmware reflash.

The [driver](../../widgets/kbd/kbd.py) and the measuring tools send only **select** and **colour**, and neither lasts: after a power cycle the keyboard has
the settings from Windows or its firmware again.

All of this was measured in December 2026 on one computer, with an MS-1824 board and an MS-1605 controller.

<a id="protocol-hid-feature-reports-on-the-hidraw-node"></a>
## Protocol

The driver sends 64-byte HID feature reports to the controller's `hidraw` node with `HIDIOCSFEATURE(64)`. A payload starts at byte 0 with the report ID
`02` and is filled up with zeros. The node's number may belong to another device after a reconnection, so the driver looks for the MS-1605 link in
`/dev/input/by-id/` each time, and then in sysfs for the USB ID.

| Operation | Payload in hexadecimal |
|---|---|
| Select zones | `02 01 <32-byte zone bitmask, LSB-first>` |
| Set steady colour | `02 02 01 DD DD 00 00 0A 01 00 00 R G B 64 R G B` |
| Switch off (mode 0) | `02 02 00 00 00 00 00 0A 01` |

Bit `z` of the little-endian mask is zone `z`. Each colour that the changed zones need takes two reports, one to select its zones and one with the colour.
After a reload of the settings or a reconnection, the whole board is sent again.

Bytes 3–4 (`DD DD`) encode a little-endian cycle duration in hundredths of a second.
**Use 0 for immediate updates.**
Any other duration fades each frame into the next.

Both `R G B` triples hold the same colour, 0–255 for each channel. Steady black still glows faintly, and only mode 0 switches the LEDs off.

**`W` has no bit of its own.** It takes its colour only from a mask of all ones (`ff` 32 times), which changes every zone at once. So when `W` needs a new
colour, the driver sends that to the whole board first and then puts right every zone that should differ.

## Zones

There are 26 zones with one LED each: 0–11 under the function, number and QWERTY rows, 12–25 under the three rows below. A zone's place is the centre of
its light, in key widths from the left edge (`x`) and down from the function row (`y`), as in the [measured layout](layout.json).

The table names the keys that are clearly lit, though some light spills over to their neighbours. *Patch* is what the driver is told when one of them is
[pressed](#key-events-and-patches). KP is the numeric keypad, and Home and End are the keys that also carry `PgUp` and `PgDn`.

| Zone | Patch | Rows | x, y | Keys and strips |
|---:|---|---|---|---|
| 0 | `p0` | Top | 0.1, 1.3 | Grave, Tab |
| 1 | `p1` | Top | 1.3, 0.6 | Esc, F1, F2, 1, 2, Q |
| 2 | `p2` | Top | 3.7, 0.7 | F3, F4, 3, 4, E |
| 3 | `p3` | Top | 5.7, 0.9 | F5, F6, 5, 6, R, T |
| 4 | `p4` | Top | 7.9, 0.9 | F7, F8, 7, 8, Y, U |
| 5 | `p5` | Top | 10.0, 0.9 | F9, F10, 9, 0, I, O |
| 6 | `p6` | Top | 12.2, 0.8 | F11, F12, Scroll Lock, Minus, Equals, P, Left bracket |
| 7 | `p7` | Top | 14.5, 0.9 | Insert, Delete, Backspace, Right bracket, Backslash |
| 8 | `p8` | Top | 16.1, 1.3 | Num Lock, KP7 |
| 9 | `p8` | Top | 16.9, 0.7 | Print Screen, Home, KP/, KP8 |
| 10 | `p9` | Top | 18.2, 1.3 | KP*, KP9 |
| 11 | `p9` | Top | 18.9, 1.1 | End, KP−, KP+ |
| 12 | `p0` | Bottom | 0.3, 3.4 | Caps Lock, Left Shift |
| 13 | `p10` | Bottom | 1.7, 2.9 | A |
| 14 | `p10` | Bottom | 2.7, 4.2 | S, Z, Super, Left Alt |
| 15 | `p11` | Bottom | 3.7, 3.4 | D, X |
| 16 | `p11` | Bottom | 5.2, 3.9 | F, C, V, Space bar strip (left) |
| 17 | `p12` | Bottom | 7.3, 3.9 | G, H, B, N, Space bar strip (middle), Space bar strip (right) |
| 18 | `p13` | Bottom | 9.5, 3.7 | J, K, M, Comma, AltGr |
| 19 | `p14` | Bottom | 11.6, 3.9 | L, Semicolon, Full stop, Slash, ISO backslash, Copilot |
| 20 | `p15` | Bottom | 13.4, 4.2 | Apostrophe, Right Shift, Fn, Left |
| 21 | `p16` | Bottom | 15.0, 3.9 | Enter, Up, Down |
| 22 | `p17` | Bottom | 16.6, 4.2 | KP4, KP1, Right, KP0 |
| 23 | `p17` | Bottom | 17.3, 3.4 | KP5, KP2 |
| 24 | `p18` | Bottom | 18.4, 3.4 | KP6, KP3 |
| 25 | `p18` | Bottom | 19.0, 4.7 | KP., KP Enter |

`W`, `Power`, `Left Ctrl` and the space bar itself have no zone. `Left Ctrl` glows faintly with zone 12, and zones 16 and 17 light the strip under the
space bar.

<a id="what-the-keys-send-the-keys-effect"></a>
## Key events and patches

The driver isn't told which key you press, only the patch it's in. For ordinary typing, Hyprland posts `custom>>kz:PATCH`, with a patch such as `p10`, and
the ripple starts across all of that patch and spreads from its edge.

So that a patch never gives a key away, a zone with fewer than 3 keys that report shares one with its neighbour. That makes 19 patches of 3 to 7 keys.
`A`, for example, lights zones 13 and 14 together (`p10`). The keycodes are in `KEY_CODES` and, for the function keys, `FN_CODES`: evdev's number plus 8.

Keys without a measured zone use a nearby zone to select a patch.

| Key | Nearby zone | Report |
|---|---:|---|
| `W` | 2 | `p2` |
| `Space` | 17 | `p12` |
| `Left Ctrl` | 12 | `p0` |
| `Power` (ACPI `KEY_POWER`) | 11 | `p9` |

`Super` reports nothing, because a tap on it opens the launcher. Copilot sends `Super+Left Shift+F23` or, with another firmware setting, `Right Ctrl`.
`F23` and `F24` report `p14+chord` and `p2+chord`, and the driver then drops the ripples that `p0` began in the 80 ms before, since those are from the
modifier that came along.

[What is reported and shown, and what never is](../guides/keyboard-lights.md#your-keys-stay-private)

### Function keys

`Fn` alone sends nothing, and nor does `Fn+F8`: the embedded controller sets the brightness by itself. No device on the tested laptop offers `KEY_FN`.

`Fn+Esc` turns Quick FN Launch on and off. With it on, `F2` alone lowers the volume and `Fn+F2` sends `F2`, and Linux can't tell from a volume event which
of the two it was. That's why a function key alone doesn't light the `Fn` patch.

The events below come from the MSI keymap, ACPI video and the MSI Vector A18 HX, and some aren't confirmed on the MS-1824.

| Key with Quick FN Launch off | Linux event | Evdev code |
|---|---|---:|
| `Fn+F1` | `KEY_MUTE` | 113 |
| `Fn+F2` | `KEY_VOLUMEDOWN` | 114 |
| `Fn+F3` | `KEY_VOLUMEUP` | 115 |
| `Fn+F4` | `KEY_TOUCHPAD_TOGGLE` | 530 |
| `Fn+F4` (firmware chord) | `Super+Ctrl+F24` | 194 |
| `Fn+F5` | `KEY_MICMUTE` | 248 |
| `Fn+F6` | `KEY_BLUETOOTH` | 237 |
| `Fn+F6` (alternative) | `KEY_RFKILL` | 247 |
| `Fn+F7` | `KEY_CONFIG` | 171 |
| `Fn+F9` | `KEY_BRIGHTNESSDOWN` | 224 |
| `Fn+F10` | `KEY_BRIGHTNESSUP` | 225 |
| `Fn+F11` | `KEY_SWITCHVIDEOMODE` | 227 |

Combinations that need `Fn` in either setting report `+fn`, which lights the `Fn` patch (`p15`) too. Pause reports `fn` alone, because it's on another key
from one MSI board to the next. `Fn+Left` is in the same patch as `Fn`, which lights once.

| Combination | Linux event | Evdev code |
|---|---|---:|
| `Fn+PgUp` | `KEY_HOME` | 102 |
| `Fn+PgDn` | `KEY_END` | 107 |
| `Fn+Left` | `KEY_PLAYPAUSE` | 164 |
| `Fn+B` or `Fn+P` | `KEY_PAUSE` | 119 |

The four below do the same once their scancodes are known to udev. Until then the kernel reports an unknown scancode and Hyprland hears nothing. To add
them, write `/etc/udev/hwdb.d/61-msi-ms1824.hwdb` as root.

| Combination | Scancode | Linux event | Evdev code |
|---|---|---|---:|
| `Fn+Esc` (Quick FN Launch) | `e075` | `KEY_FN_ESC` | 465 |
| `Fn+Down` (crosshair) | `e073` | `KEY_MACRO1` | 656 |
| `Fn+Right` (screen off) | `e026` | `KEY_DISPLAY_OFF` | 245 |
| `Fn+Up` (probable fan control) | `e03d` | `KEY_PERFORMANCE` | 701 |

<a id="keys-that-need-fixing-elsewhere"></a>
### Layout and hardware brightness

The ISO key between `AltGr` and Copilot is evdev 86, XKB keycode 94 (`<LSGT>`), and gives `<` and `>` in the standard US layout. The
[Hyprland example](../reference/hardware.md#example-for-one-laptop) loads a [US keymap](../../config/hypr/digitalis.xkb) with
`key <LSGT> { [ backslash, bar ] }` instead. Text consoles, GDM and other desktops keep their own layout.

With firmware `1824EMS1.108`, `Fn+F8` changes the brightness in steps of 20%, and Digitalis scales its colours below that. It can't set the step itself:
`msi-ec` doesn't support this firmware, and would need the controller's register map.

<a id="how-it-was-measured"></a>
## Repeat the measurements

The tools light the keyboard itself, so they need [write access](../guides/keyboard-lights.md#set-it-up). Look which layers are lit with `digitalis kbd`,
then stop the driver with `digitalis kbd stop`, or the two paint over each other. The commands run from `docs/keyboard/`.

1. Run `python3 tools/kbdsweep.py` and film the keyboard from above. Each round starts with 2 seconds of green, and then zones 0–25 are red against blue
   for 1.2 seconds each. `Ctrl+C` ends it.
2. Without moving the camera, film an all-blue board as well, with the `all` command below.
3. Take the frames out with GStreamer's `uridecodebin`, and `pixel-aspect-ratio=1/1` so that nothing is stretched. Zone `z` starts about `2.0 + 1.2 × z`
   seconds after the green.
4. Compare how red each key's centre is with the same point in the blue picture. The [key centres](tools/key-centres.py) are pixels of the original
   1920 × 1080 film, so measure them again for yours.
5. Where a boundary isn't clear, light the two zones in contrasting colours, and compare with the [zone table](#zones).

| Command | Test |
|---|---|
| `python3 tools/kbdtest.py all 0000ff --dur 0` | All-blue reference |
| `python3 tools/kbdtest.py pick 13 ff0000 0000ff --dur 0` | Zone 13 in red against blue |
| `python3 tools/kbdtest.py show "0:ff0000 1:ffc800" --dur 0` | Two colours after blanking the keyboard |

Without `--dur`, a steady colour fades in over 4 seconds (`--dur 400`). `show` blanks the board with `02 02 00 64 00 00 00 0A 01` before it sets its
colours.

How fast the board is, `digitalis kbd bench` says: for 3 seconds it sends 26 different colours at a time, which takes 52 transfers a frame. The tested
board managed about 86 frames a second, or 0.22 ms a transfer.

Afterwards, `digitalis kbd flow` or the layers you had put the lighting back.

[All pages](../README.md)
