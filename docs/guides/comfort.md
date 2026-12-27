# Make it easier on the eyes

Warmer colours in the evening, larger text, a larger pointer, and less motion. All four are under **Comfort** in the Digitalis menu, `Super+Shift+T`,
and the launcher finds them: type `night light`, `text size` or `reduce motion`.

## Night light

Rest on **BRT** and choose **ON**, **OFF** or **AT NIGHT** beside **Night light**. The slider under it is the warmth.

**AT NIGHT** is from 20:00 to 7:00. For other times:

```sh
digitalis night auto 21:30 6:30
```

It fades in and out over a minute. `digitalis night toggle` switches it off for the rest of the night, or on before its time. The next change by the
clock then comes as usual. To have that on a key, put it in [`local.conf`](extend.md).

Screenshots, recordings and the colour picker keep the true colours. To judge a photo on the screen itself, switch night light off. To leave
one screen out, such as a TV for films, open **Comfort** while night light is on and choose the screen, or:

```sh
digitalis night screen HDMI-A-1 off
```

If nothing changes, another program may have the colours of the screens, such as `hyprsunset`. End that one. The log says so:
`grep "night light" "$XDG_RUNTIME_DIR/digitalis/idle.log"`.

## Larger text

Choose a size under **Comfort**, or say `digitalis text 125`. The menus, the panels, the windows of Digitalis, GTK programs and most browsers follow at
once, and so do notifications. Qt programs take it when they start. The bar and the title bars keep their size.

To make everything larger, the bar too, change the [scale of the screen](second-screen.md).

## A larger pointer

Choose a size under **Comfort**, or say `digitalis pointer 48`. X11 programs such as Steam take it when they start. The largest is 96. With a screen
at 125 to 200% it's 48, as there are no larger pictures of the pointer.

## Less motion

**Less motion** under **Comfort**, or `digitalis motion off`: windows, panels and menus are there at once, and the wallpaper stands still. It's GNOME's own
setting, so other programs follow.

[Performance mode](games.md#give-the-game-everything) stops motion too, and takes blur, shadows and the screen effect away as well.
