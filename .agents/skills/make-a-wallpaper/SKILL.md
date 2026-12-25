---
name: make-a-wallpaper
description: Make or change an animated wallpaper, video effect or overlay layer for Digitalis, with settings that show as sliders. Use for wishes such as falling snow, stars, a visualiser, another look for a video or 3D model, or a change to one of the built-in scenes.
---

# Make a wallpaper

## Which kind

| Wanted | Kind | Its file |
|---|---|---|
| A wallpaper of something: snow, stars, a visualiser | scene | `//! role scene` |
| Something over whatever wallpaper is on: a frame, mist, grain | layer | `//! role layer` |
| A video or a 3D model drawn another way | effect | no `//! role` line |

"Make me a wallpaper of X" is a scene. It gets its own tile, so don't make a layer of it.

All three are one `.glsl` file in `~/.config/digitalis/wall/looks/`, the person's own, and no code of Digitalis changes. Only a change to a built-in scene,
or a new one for everybody, is a Python module: follow "Add a scene" in `docs/develop/recipes.md`, then the skill `change-digitalis`.

## Make it

1. Read `docs/guides/write-an-effect.md`. It has a whole example of each kind, and the lines at the top.
2. For more, start from the built-in one that is closest: `python3 tools/docs json effects` lists them, `widgets/wall/looks/` has them.
3. Compile: `tools/dev box --own 'digitalis wall check'` names the file, line and mistake. Outside a session, it can only read the header.
4. Look, with `--own` because the file is the person's: `tools/dev shot scene:NAME --own --time 1,10,30 --mode green,neon,orange` makes one sheet, `--set KEY=VALUE` sets a slider. For a layer or an effect it's
   `effect:NAME`, and `scene:rain+NAME` for a layer over a scene. Three modes, two moments, and every setting at both of its ends.
5. Say what it costs after `//! cost`: `tools/dev box --own 'digitalis wall NAME; sleep 3; digitalis wall bench'`. Frames a second mean little there, the milliseconds count.

## The last look

See the whole desktop once, with every setting at its default, as the person will:
`tools/dev box --own 'digitalis wall NAME; sleep 3; grim $OUT/desk.png; digitalis wall manage; sleep 5; grim $OUT/manager.png'`.
For a layer, it's `digitalis wall layers NAME`. Is it calm behind the bar and a window, is it plainly what was asked for, and is its tile there with its sliders?

Then tell the person the command that shows it. Don't change their wallpaper unless they asked for that.

## What makes it good here

- A dark ground, one accent, fine detail. Windows sit on top of it all day.
- It uses the mode's colours, never its own, so that it follows a switch.
- What answers to music rests without it. What moves by nature, such as snow, falls all the same, and music may add to it.
- Motion depends on time, not on frames: the same picture for the same `--time`.
- Whatever moves with `uTime` fades with `uShow`, clouds and haze too, or it jumps when the clock starts again. Compare `--time 16383` and `--time 0`.
- It has to hold 60 fps on an integrated GPU at the screen's size: few texture reads and short loops.
