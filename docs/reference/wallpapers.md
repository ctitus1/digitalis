# Wallpapers

The scenes and cameras there are, which files can be read, how often it all draws, and where the library is.

To put your own video or model there, start with [the guide](../guides/wallpapers.md). The [effects and layers](effects.md) have a page of their own.

## Scenes

<!-- facts: scenes -->
| Scene | What you see | Names in commands |
|---|---|---|
| **Rain · Spectrum** | Code rain, bass on the left and treble on the right. | `rain`, `spectrum` |
| **Rain · Equaliser** | An equaliser made of letters, standing in the rain. | `soundbar`, `equaliser`, `equalizer`, `eq` |
| **LiDAR · City** | A city as laser points, lifted by the music. | `lidar`, `city` |
| **LiDAR · Highway** | The open road as laser points, lifted by the music. | `highway`, `hwy` |
| **Sound · City** | Sound waves roll down a lit street. | `sound-city` |
| **Sound · Highway** | Sound waves roll over a night drive. | `sound-highway` |
| **LiDAR · Descent** | A snowboarder on a mountain drawn in contour lines. | `descent`, `mountain` |
| **Circuit · Signal** | An endless circuit board, with music in its wires. | `signal`, `circuit`, `board` |
| **Field · Solar Wind** | The solar wind parts round a planet's magnetic field. | `field`, `solarwind` |
<!-- /facts -->

A new installation starts with Rain · Spectrum. Music, and to a lesser degree the load on the CPU, sets the pace of the driving and the riding.

The city and the highway come in two versions.

**LiDAR** shows only what the laser scanner on the car measures: 64 beams, 115,200 points a frame. A car, a post or a wall
catches the beam and leaves a gap behind it. Music lifts the points on the ground: each ring rises with the spectrum, bass ahead and treble behind,
the left channel on the left and the right one on the right. The wave rolls outwards at 12 m/s and lies down again before it fades.

**Sound** shows the whole street or road, with lit windows, traffic and signs. Music leaves the car as lines of sound,
about four a second. Each line is the spectrum of one moment and keeps its shape as it rolls away.
Cars, people and paint light up as it passes, and every building shows the level of its own band. Nothing else moves with the music.

## Cameras

They're for models.

| Camera | What it does |
|---|---|
| **Still** | Stands where you put it, with **Angle** and **Elevation** |
| **Orbit** | Goes round the model once in 40 seconds, faster with music. The one you start with |
| **Drift** | Circles too, but changes its height, its distance and where it looks |
| **Cinema** | Seven shots, among them a crane shot, a dolly zoom and a change of focus. **CUT** or **GLIDE** between them, and **Focus blur** |

All have **Field of view**, and the moving ones **Speed** and **Music**. If the model has animations, take **ALL**, **OFF** or one of the first 4.
**Floor** is a **GRID** or **NONE**.

## Playlists

A check marks the item that's on now. *missing* means that its file or its effect is gone.

| An item lasts | |
|---|---|
| **5 s**, **30 s**, **1 min**, **2 min**, **5 min** | Anything. 1 minute is the default |
| **1 play**, **2 plays** | A video, by its own length. One play is the default from 20 seconds up |
| **1 round** | A model with the camera Orbit (one turn) or Cinema (all seven shots) |

| Transition | |
|---|---|
| **CUT** | At once. The default |
| **FADE** | One dissolves into the other, 0.6 s |
| **SLANT** | A slanted edge sweeps across from the left, 0.7 s |
| **GLITCH** | Strips jump sideways, 0.4 s |

## Fit

A video that doesn't have your screen's shape fills it and loses its edges (**FILL THE SCREEN**), or is shown whole in the middle, within 88% of the
width and height (**WHOLE VIDEO**). It's never stretched.

From one video to the next, and from one model to the next, the settings stay. From a video to a model they do as far as they fit, and otherwise you get
the effect you last had with that kind.

## Videos

Nearly any video works. What can't be played as it is gets converted once, without sound, to an MP4 with at most 60 fps. That goes for VP9, AV1, GIF
and HDR, and for the odd pixels of DVDs and TV recordings. It's done in HEVC on the GPU that draws the desktop, or else in H.264 on the CPU.

It's played as it is if it's 8-bit 4:2:0 H.264 or HEVC in MP4 or MOV, with square pixels, not rotated, and a constant rate of up to 60 fps. More
pixels than your largest screen has only cost power.

The file must say how large and how long it is. Up to 512 MiB, it's also checked for missing frames. A video that was converted by an older version
stays as it is until you run `digitalis wall retry ID`.

## Models

| Format | Works if it has |
|---|---|
| OBJ | Faces. Materials and textures are ignored |
| PLY | Faces, as text or binary. A bare point cloud doesn't work |
| STL | Text or binary triangles |
| glTF 2.0, `.glb` or `.gltf` | Triangles, without Draco, meshopt or sparse accessors |

Above 300,000 triangles a mesh is simplified, and then loses the animation of its skeleton. OBJ, PLY and binary STL may have up to 20 million faces.

From glTF you also get animations, read at 30 fps, with one skin of up to 64 joints. Its buffers must be in the model's folder or below, at most 1 GiB
each, or inside the file as base64, at most 256 MiB each. If one is missing, export a `.glb`, which has everything in it.

## Faster video

`gstreamer1.0-plugins-extra` lets the GPU decode a video and draw it without a copy in between. **DETAILS** in the manager says how yours is decoded
and, if the package is missing, has **INSTALL**. `digitalis wall setup` does the same. Either asks for your password.

On a hybrid laptop it can happen that looking at this plugin wakes the second graphics card (the discrete GPU). The setup checks that, if the card is
asleep. If it wasn't, run `digitalis wall setup --check` [when it is](hardware.md#how-the-gpu-sleeps). If the plugin does wake it, take it off again:

```sh
sudo apt remove gstreamer1.0-plugins-extra
```

Without it, FFmpeg decodes on the GPU through VA-API and copies the frames back, or else on the CPU. After two crashes within 30 seconds, that video
goes to the next of the three.

## Frame rate and power

Plugged in, it always runs at 60 where you can see it: in the open, behind windows and behind a fullscreen terminal (Ghostty, kitty, Terminator). Each
screen counts for itself:

| The screen is | Frames a second |
|---|---|
| In view, plugged in | 60 |
| In view, on battery | 30 |
| In view, on graphics without a driver | 30, 15, 10 or 5: what a fifth of the processors can draw |
| Behind another fullscreen window, which hides it | 2 |
| Off, or locked | 0 |
| In performance mode | A dimmed still |
| Any, with the system's animations off | A still |

The last one follows GNOME's own setting: `gsettings set org.gnome.desktop.interface enable-animations false`.

A model that stands still, with nothing moving over it, isn't drawn again. A video is decoded at up to 60 fps, or 30 on battery.
Videos, cameras and playlists stop while no screen gets 10. When you lock or the screens go off, listening to the sound stops as
well, and after 60 seconds the decoder is closed.

`digitalis wall bench` measures 20 seconds: frame rate, GPU time, memory, processor. To compare two, keep the resolution, the windows, the music and
the power supply the same.

## Library files

| Folder | Holds |
|---|---|
| `~/.local/share/digitalis/wall/media/videos/` | Copies of your videos. Also a drop folder: what you put in it is found |
| `~/.local/share/digitalis/wall/media/models/` | The same for models |
| `~/.local/share/digitalis/wall/library.json` | The index of both |
| `~/.config/digitalis/wall/reels/` | One JSON file per playlist |
| `~/.config/digitalis/wall/looks/` | Your own [scenes, effects and layers](../guides/write-an-effect.md) |
| `~/.cache/digitalis/wall/` | What was converted and drawn. It can all be made again |

The manager looks through the drop folders when it opens, and converts again what you've cleared out of `~/.cache`. **SCAN FOLDERS**, which is there
while nothing is selected, or `digitalis wall scan` does it at once.

A drop folder can be a link to another disk. The first folder below it names a collection, which you can search for. Hidden files are skipped. As
videos count `.mp4`, `.m4v`, `.mov`, `.mkv`, `.webm`, `.avi`, `.gif`, `.mpg`, `.mpeg`, `.ts`, `.m2ts`, `.ogv`, `.wmv`, `.flv` and `.3gp`.

If the index can't be read, nothing in the library can be changed. If it can be read but makes no sense, it's kept beside the new one as
`library.json.broken-YYYYMMDD-HHMMSS`.

## Names for scripts

In commands, the scenes have the IDs in [their table](#scenes). For the rest, more than one word will do:

| | Word | Also |
|---|---|---|
| Video | `feed` | `video`, `clip` |
| Model | `mesh` | `model`, `3d` |
| Playlist | `reel` | `playlist` |
| Effect | `look` | `effect`, `fx` |
| Camera | `rig` | `camera` |

So a teapot in ink with a HUD frame over it is `digitalis wall model teapot effect ink+hud camera orbit`. `digitalis wall list --json` has every ID,
setting and limit. Some effects have one version for videos and another for models: `source` tells them apart. [All commands](commands.md#wallpaper).

In [`state.json`](settings.md), `wall_layers` are the layers of the scenes, and `wall_scenes` the settings of your own scenes. Those of a video or a model are inside `wall_feed` and `wall_mesh`.

<details>
<summary>Why it's like this</summary>

**Slower under windows.** With each new picture of the wallpaper, Hyprland has to work out the blur behind every translucent window again. Fewer
pictures mean less of that work, and 30 a second still look like movement through a terminal.

**In step with the screen.** At 60 fps on a 240 Hz screen, each picture stays for exactly 4 refreshes (`widgets/wall/pace.py`). After a change of
wallpaper that can take a few seconds to settle. At 144 Hz there's no whole number, so the clock decides. A picture goes straight into the window's
own buffer, because GTK would copy it over the whole screen once more, and that's why the word in the corner has a small window of its own.

**Files are read in a box.** With Bubblewrap installed, whatever inspects a video or prepares a model sees no graphics card at all, because opening
them all would wake the discrete one. The conversion sees only the GPU that draws the desktop. Reading a video may take 20 seconds, preparing a model
180 seconds of processor time and 4 GiB of address space. A model that needs more has to be simplified first.

</details>

[All pages](../README.md)
