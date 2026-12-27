# Keyboard lighting on an MSI laptop (experimental)

The keys glow, move with your music and ripple as you type. It works on one family of keyboards: MSI's with 26 MysticLight zones (USB `0db0:1605`).

It has a panel of its own, **KEYBOARD LIGHTING**, which opens from **KBD** on the bar. *Keyboard lighting* in the Digitalis menu (`Super+Shift+T`) has
the common layers. The colour of the desktop isn't set here but [with the mode](colour.md). Every layer but *Rainbow* takes its colours from there.

It's experimental, and off until you switch it on. What it can't do is harm the keyboard's memory: it sends colours for the moment and never writes to
the flash. Switch the computer off and on, and the lighting last saved in Windows or the firmware is back.

## Set it up

```sh
digitalis kbd probe
```

If `device` is a path, you have the right keyboard. If `writable` is `false`, you're not allowed to talk to it yet. This adds a udev rule that gives
whoever sits at the computer access to the lighting, without root. It asks for your password.

```sh
~/digitalis/install/keyboard.sh
```

Until then the panel's controls are grey, though what you choose in a terminal is remembered.

Then `digitalis kbd test` lights `Tab` and the key above it for 2 seconds, and after that the whole board. Rest on **KBD** in the bar, pick **FLOW**
and **MUSIC** in the panel, and play something.

To undo it all, run `digitalis kbd stop` and then `~/digitalis/install/keyboard.sh --undo`.

## Combine layers

Layers mix. Click one to add it, click it again and it fades out. **NONE** takes away the background and leaves what's on top.

Under **BACKGROUND** are the ones that fill the keyboard. Several of them blend evenly.

<!-- facts: lighting group="background" -->
| Layer | What the keys do | Names in commands |
|---|---|---|
| **Flow** | The accent, rolling slowly across the keys. | `flow`, `default`, `stock` |
| **Solid** |  | `solid`, `theme` |
| **Breathe** |  | `breathe`, `pulse` |
| **Rainbow** | The whole spectrum drifts by. | `rainbow` |
| **CPU load** | The keys warm up where the processor is working. | `heat`, `cpu` |
<!-- /facts -->

The ones under **ON TOP** go over it, in the accent, and the background dims a little for them.

<!-- facts: lighting group="on top" -->
| Layer | What the keys do | Names in commands |
|---|---|---|
| **Wave** | A band of light sweeps from left to right. | `wave` |
| **Music** | Music climbs from the bottom row. | `music`, `audio` |
| **Keys** | A ripple from every key you press. | `keys` |
<!-- /facts -->

*CPU load* goes by core if `psutil` is installed, or else by the whole. *Music* with no background is dark in silence. Movement runs at up to 30
frames a second, 60 with *Music*.

In a terminal, join the names with a plus: `digitalis kbd flow+music`. [All commands](../reference/commands.md#keyboard-lighting).

<a id="adjust-the-lights"></a>

## Set the brightness and speed

**BRIGHTNESS** is a share of what the keyboard itself allows, and **Fn+F8** sets that maximum. So the same setting can look brighter or darker than
yesterday. If the keys are dark at 100%, press `Fn+F8`. The firmware handles that key without telling Linux, which is why the slider doesn't move.

**SPEED** goes from a quarter of normal at 0 to four times at 100. It's there when a lit layer moves.

`digitalis kbd off` darkens the keys. `digitalis kbd stop` ends the program and leaves the last picture on them. Stop it before a `test` or `bench`,
or it paints over them. Each ends with the accent on the keys, and `digitalis kbd flow` starts the lighting again.

## Your keys stay private

*Keys* reacts to typing without reading the keyboard. Hyprland tells it only which patch of neighbouring keys was hit, never the key or the letter.
Some of those signals also say that `Fn` or a firmware shortcut was used, which can give away that one combination.

- It skips the ripple while Digitalis's own [password prompt](../reference/lock.md#administrator-password-prompt) has the keyboard. It can't know
  about password fields in other programs, and Hyprland still sends the signal. If you'd rather it didn't, take *Keys* off before you type something
  secret.
- With `DIGITALIS_KBD_TRACE` set, the program writes every signal to its log, also those it skips.
- The shortcuts it uses for this let your keys through to the app, and go when the layer is taken off. Tapping `Super` for the launcher makes no
  ripple.

<a id="when-the-lights-change-by-themselves"></a>

## When the lighting changes by itself

In performance mode, when the screen locks and when all screens go off, the lit layers fade to a steady accent. If Hyprland ends, the program tries to
leave the accent behind. The bar of the [start-up check](../reference/menus.md#start-up-check) fills the keyboard while the program runs, even with
every layer off.

`Fn` alone sends nothing. Its patch lights with `Fn+PgUp`, `Fn+PgDn` and `Fn+Left`. For `Fn+Esc`, `Fn+Up`, `Fn+Down` and `Fn+Right` the system needs
[a key mapping](../keyboard/README.md#function-keys).

<details>
<summary>Why some keys light together</summary>

The board has 26 zones with one LED each. For ripples, a zone that can be told by fewer than 3 keys is paired with a neighbour: `A` lights its own
zone and the one under `S`.

`W` is special. Only the command that colours the whole board reaches it. In one colour it's like the others. With several, it takes the accent once
the layers and the mode have come to rest, and in IRIDIUM it keeps the colour it had, because painting it would make the whole board flash.

[The measured zones](../keyboard/README.md#zones) · [How the controller is spoken to](../keyboard/README.md#protocol)

</details>

[All pages](../README.md)
