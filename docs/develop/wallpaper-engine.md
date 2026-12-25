# The wallpaper engine

One process draws the wallpaper of every screen with OpenGL, in a layer below all windows. This page is for changing what it draws or what it costs.

## The parts

| File in `widgets/wall/` | What it does |
|---|---|
| `wall.py` | `WallApp`: the settings, the clock and the world. Decides when a frame is due |
| `area.py` | `WallArea`: one screen's window, and the buffers that a frame is drawn into |
| `pace.py` | When to begin a frame, in step with the screen's refreshes |
| `desktop.py` | What each screen shows over the wallpaper, power, the lock and the players |
| `scenes.py` | `Scenes`: the programs and textures of one screen, and a frame of any scene |
| `shaders.py`, `city.py`, `highway.py`, `scan.py`, `descent.py`, `board.py`, `field.py` | The scenes' worlds and their GLSL |
| `gl.py` | What all of them need of OpenGL: a program from its source, and arrays for uniforms |
| `citycar.py` | The shape of the car in the city and highway scenes, from a few cross-sections |
| `music.py` | The sound as numbers, from `cava` |
| `media.py` | Videos and models: a source, drawn through an effect |
| `video.py`, `mesh.py`, `rigs.py` | A video decoded on the GPU, a model, and its camera |
| `lookmeta.py` | Reads the header of an effect, for the wallpaper, the manager and the command |
| `library.py` | Your videos, models and playlists on the disk |
| `meshbake.py` | Turns a model into the wallpaper's own format, once, in a process of its own |
| `control.py` | `wall.sock`: previews, playlists, status and the bench |
| `own.py` | Whether the user's own files compile, and the pictures of their scenes |
| `headless.py` | Pictures without a window, for thumbnails, tests and `--compile-looks` |

The rule behind the split: what belongs to the process and what belongs to a screen are never in one class.
Time, sound and decoding happen once. GL objects exist once for each screen, because each window has a context of its own.

## A frame

1. `WallApp._tick` runs when a frame is due. `fps()` is the highest rate that some screen wants, and [what a screen wants](../reference/wallpapers.md#frame-rate-and-power)
   depends on what covers it.
2. `_advance(dt)` moves the world on: the sound, the car, the camera. A model or a video advances its own clock.
3. Each screen that is due draws. `WallArea` makes its context current, and `Scenes.draw` runs the scene, or `MediaGL` the effect.
4. The picture goes straight into the window's own buffer. If GTK has to draw something with it, such as a fade, it goes into a texture instead, which costs one more copy.
5. Hyprland says when the frame was on the screen. `Pace` uses that to begin the next one at a good moment between two refreshes.

With `digitalis perf on`, or a still model and no music, nothing is due and nothing is drawn.

## A video or a model

```text
one for the process                                 one for each screen
item -> Source (VideoSource, MeshSource)  ------->  SourceGL.prepare() -> Frame
        clock, hold, advance, status                LookRunner.run(effect, Frame) -> the picture
```

A `Frame` is a working image and, for a model, its normals, depth and camera. An effect sees nothing else, so most effects run on both.
The uniforms an effect can read are in `looks/lib/uniforms.glsl`, and the functions in `looks/lib/common.glsl`.
An effect asks for more with `//! use`: `rain` and `letters` have the code rain, which the Rain scenes read too, and `tone` has two dark colour ramps.
An effect on models that says `//! use stage` also gets the ground, the outline and the ink of the built-in ones, from `looks/lib/stage.glsl`.
Change `Frame`, `mesh.py` and `uniforms.glsl` together.

An effect is one GLSL file. A layer is one too, and is compiled into the effect it lies over, with its names changed so that two layers can't collide.
A scene of the user's own (`//! role scene`) is drawn by the same `LookRunner`, straight to the screen and with no source. `labels.py` finds its ID,
`wall_scenes` in `state.json` has its settings, and `own.py` compiles it and draws its picture for the manager.
[Add an effect](recipes.md#add-a-wallpaper-effect) shows the smallest one.

## Rules

- **Nothing slow on the main loop.** A model is uploaded a few megabytes a frame. `prepare()` returns `None` until the first picture is ready, and the wallpaper that was there stays.
- **No numpy and no slow parser here.** They would hold up a frame. `meshbake.py` uses numpy in a process of its own, and the wallpaper maps the result.
- **Never open the discrete GPU.** Decoding and drawing stay on the GPU that drives the screens. A file from outside is read in a [sandbox](security.md#files-from-outside) that can't see the other one.
- **Every colour is a uniform.** `uBg`, `uFg` and `uAcc` change with the mode, and in IRIDIUM they change all the time.
- **GL and GLES.** Every shader has to compile for both. `python3 widgets/wall/wall.py --compile-looks` tries all of them, and the whole check runs it.
- **A shader that fails doesn't take the wallpaper down.** `Scenes` leaves that scene out, says so in `wall.log` and shows another.
- **A finished frame is opaque.** Where its alpha is under 1, the desktop's white ground shows through the window. A pass to the screen gets an alpha of 1,
  blending keeps it, and `headless.py` refuses a picture without it.
- **A scene is built when it's first shown**, in 15 to 40 ms. `Scenes.made` does it, so seven scenes start as fast as one.

## See and measure it

```sh
tools/dev shot scene:rain+rings --time 30       # a scene with a layer, at its 30th second. --set rings.react=1 sets the layer
tools/dev shot effect:halftone --set cell=6     # an effect or a layer, on a model and on a video
tools/dev shot wall:rain                        # a scene as the wallpaper of a whole session
python3 widgets/wall/wall.py --compile-looks    # every built-in scene, effect, pass and transition, for GL and GLES
digitalis wall check                            # the files of the user's own, each mistake with its line
digitalis wall bench rain --secs 10             # what a scene costs on the running desktop
```

- `bench` gives the time per pass where the GPU can say it. Compare two runs only with the same windows, music and power supply.
- `tests/wall/_engine.py` runs the engine without a window, for tests of the clock, the rates and a change of item.
- After a change to a scene, `tools/dev box -o widgets/wall/stills 'python3 tools/scene-stills.py $OUT'` makes the pictures again that the manager shows.
- `DIGITALIS_WALL_PROFILE=1` writes how long each pass of an effect takes to `wall.log`, every 5 seconds.
  `DIGITALIS_WALL_VIDEO=ffmpeg` decodes without GStreamer, and `ffmpeg-sw` without the GPU.

[All pages](../README.md)
