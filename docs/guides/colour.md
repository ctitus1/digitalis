# Change the colour of everything

`Super+T` goes to the next mode: bar, windows, terminals, icons and wallpaper, all in about a third of a second.

The mode is in the **DISPLAY** panel, which opens from its name at the right end of the bar. The lights in the keys are something else, with
[a panel of their own](keyboard-lights.md) behind **KBD**.

## Pick a mode

`Super+T`, or a click on the mode at the right end of the bar, goes one on, and a right-click one back. The round starts with the
[built-in modes](../reference/colours.md#the-modes) and goes on with the ones you saved.

To pick one by name, press `Super+Shift+T` and type `argon`, or run `digitalis theme argon`.

## Mix a colour of your own

Rest the pointer on the mode in the bar, click **CUSTOM** in the **DISPLAY** panel and drag the slider. The bar, the title bars, the terminals and the
wallpaper keep up with your hand. The slow parts, such as folder icons, catch up as you go or when you let go.

Type a name beside the slider and press **SAVE**, and the hue joins the others on `Super+T`. The same name again replaces it. To delete one, click **×**
beside it and then **DELETE** within 3 seconds. If you were in it, its hue stays on as **CUSTOM**.

A terminal does all of this too:

```sh
digitalis theme hue 200          # 0 to 359 degrees
digitalis theme save night-blue
digitalis theme list
digitalis theme remove night-blue
```

### Give it a background of its own

The greys lean to the accent unless you give the background a hue too. A teal accent on a slightly bluish dark background, called lagoon and switched on at
once:

```sh
digitalis theme save lagoon 182 --ground 250
```

`--strength` makes the background more or less colourful, from 0 for pure grey to 100. It's 40 if you don't say, and 20 is what the greys usually have:

```sh
digitalis theme save lagoon 182 --ground 250 --strength 70
```

LAGOON is now a mode like the others: on `Super+T`, in the menus, on the lock screen and in your apps. For the boot and login screens, run
[`install/boot.sh --mode lagoon`](boot-screens.md#have-them-in-your-colour). It's kept in `~/.config/digitalis/themes.json`, which updates leave alone.

If you drag the slider from there, the background stays, and the card says which it is. **×** beside it lets the greys follow the accent again.

### Which hues there are

Any hue will do: text and edges are worked out afresh for each, and all 360 pass [the same contrast checks](../../palette/report.md).
[What a name can be](../reference/colours.md#names-of-your-modes)

## Let it change by itself

**IRIDIUM** goes once round the spectrum every 2 minutes, on battery and in games as well. It pauses while the screen is locked or off, and goes on from
where it was. [What keeps up with it, and what follows later](../reference/colours.md#what-follows-a-moving-colour)

## Put an effect over the screen

A screen effect is a shader over the whole desktop, windows and all. `Super+X` goes to the next one and `Super+Shift+X` takes it off.
**SCREEN EFFECT** in the **DISPLAY** panel has them all.

<!-- facts: screen_effects -->
| Effect | What you see | Name in commands |
|---|---|---|
| **Off** |  | `off` |
| **CRT** | Curved glass, scanlines and a shadow mask. | `crt` |
| **Bloom** | Bright things glow. The gentlest of the four. | `phosphor` |
| **Chromatic** | Colours part towards the edges, with film grain. | `chroma` |
| **Glitch** | Slips and flickers now and then. Heavy on battery. | `glitch` |
<!-- /facts -->

[Performance mode](games.md#give-the-game-everything) keeps effects off. One that you pick meanwhile comes on when it ends.

## If an app keeps its old colour

- **Files, Text Editor and other GNOME apps** accept only ten accents. With a colour of your own, one that was open may differ a little. Start it again and
  it has yours.
- **GTK or icon themes you picked yourself** stay as they are. [Which ones Digitalis replaces](../reference/colours.md#gtk-apps)
- **Text already printed in Terminator** stays as it was, and so does any text that a program printed in fixed 24-bit colours.
- **A Qt app** may have to be opened again to show new folder icons.
- **Anything else**: *Repaint everything* in the Digitalis menu (`Super+Shift+T`, then type it) paints an app that missed the last change.

An app that Digitalis doesn't know can [be taught](theme-an-app.md).

## A calibrated screen

This version of Hyprland can't use an ICC profile, not even one that GNOME uses. Choose the screen's own sRGB setting, and give the profile to the
programs that take one, such as a picture editor.

[All pages](../README.md)
