# Saved settings

What Digitalis remembers between logins, what a new installation starts with, and the options of the screen recorder.

## Settings

They're in `~/.config/digitalis/state.json`. You don't edit this file while the desktop runs. The menus, the panels and the [commands](commands.md)
write it, and what they write takes effect at once. It's here for scripts that read it, and for the day you
[repair it](../guides/troubleshooting.md#a-settings-file-is-damaged).

<!-- facts: settings -->
| Setting | What it is | Default | Choices | Set by |
|---|---|---|---|---|
| `mode` | The mode: a built-in one, `custom`, or one you saved | `"orange"` | a name | `digitalis theme` |
| `fx` | The screen effect | `"off"` | `off`, `crt`, `phosphor`, `chroma`, `glitch` | `digitalis fx` |
| `wall` | The wallpaper: a scene, also one of your own, or `feed` for a video, `mesh` for a model, `reel` for a playlist | `"rain"` | `rain`, `soundbar`, `lidar`, `highway`, `sound-city`, `sound-highway`, `descent`, `signal`, `field`, `feed`, `mesh`, `reel` | `digitalis wall` |
| `wall_scene` | The scene to go back to from a video, a model or a playlist | `"rain"` | `rain`, `soundbar`, `lidar`, `highway`, `sound-city`, `sound-highway`, `descent`, `signal`, `field` | `digitalis wall` |
| `wall_on` | Whether there's a wallpaper | `true` | `true`, `false` | `digitalis wall` |
| `night` | Night light. `auto` is between its two times | `"off"` | `off`, `on`, `auto` | `digitalis night` |
| `night_warmth` | The colour of white under it, in kelvin | `4000` | 2500 to 6000 | `digitalis night warmth` |
| `night_hours` | When it comes and goes | `"20:00-07:00"` | a name | `digitalis night auto` |
| `night_turned` | Until when `night toggle` has turned those times round, in seconds since 1970 | `0` |  | `digitalis night` |
| `night_except` | The screens that keep their own white | none | a list, or an object | `digitalis night screen` |
| `perf` | Performance mode | `false` | `true`, `false` | `digitalis perf` |
| `perf_game` | Whether a game turned performance mode on. Its end then turns it off | `false` | `true`, `false` | `digitalis perf` |
| `bootseq` | The start-up check at login | `true` | `true`, `false` | hand |
| `gpus` | Which GPUs the desktop opens at login | `"both"` | `igpu`, `both` | `digitalis gpus` |
| `kbd` | The layers of the keyboard's lighting, joined by `+` | `"flow"` | a name | `digitalis kbd` |
| `kbd_on` | Whether Digitalis drives the keyboard's lighting | `false` | `true`, `false` | `digitalis kbd` |
| `kbd_brightness` | The brightness of the keyboard's lighting | `100` | 0 to 100 | `digitalis kbd brightness` |
| `kbd_speed` | The speed of the keyboard's lighting | `50` | 0 to 100 | `digitalis kbd speed` |
| `gaps` | The space between windows | `true` | `true`, `false` | `digitalis gaps` |
| `bar` | The bar | `true` | `true`, `false` | `digitalis bar` |
| `zones` | Drag zones | `true` | `true`, `false` | `digitalis zones` |
| `claude_usage` | Claude usage on the bar | `false` | `true`, `false` | `digitalis claude-usage` |
| `idle` | When it locks and sleeps by itself | none | an object | `digitalis idle` |
| `stay_awake` | Whether it stays awake for now, whatever those times say. A login ends it | `false` | `true`, `false` | `digitalis idle awake` |
| `display` | What a second screen shows, its resolution and its scale | none | an object | `digitalis display` |
| `wall_feed` | The last video, with its effect | none | an object | `digitalis wall video` |
| `wall_mesh` | The last model, with its effect and its camera | none | an object | `digitalis wall model` |
| `wall_reel` | The last playlist | none | an object | `digitalis wall playlist` |
| `wall_layers` | The layers over the scenes | none | a list, or an object | `digitalis wall layers` |
| `wall_scenes` | The settings of your own scenes | none | an object | `digitalis wall` |
<!-- /facts -->

A value that isn't one of the choices is read as the default, and a number outside its range as the nearest one in it. `mode` is the first of a mode's
[names in commands](colours.md#the-modes), and `fx` that of a [screen effect](../guides/colour.md#put-an-effect-over-the-screen). A setting whose
default is *none* is only written once you've chosen something, such as a
[lock or sleep time](../guides/lock-and-sleep.md#choose-when-it-locks-and-sleeps) or a [second screen](../guides/second-screen.md).

Only `bootseq` is set by hand, [while you're logged out](menus.md#start-up-check).

Hues are in a file of their own, `themes.json`: the custom one, where IRIDIUM stands, and the modes you saved, with
[their backgrounds](colours.md#the-modes).

## Recording

In `~/.config/digitalis/snap.json`, which is yours to edit. The capture toolbar reads it as it opens, and keeps its choice of sound and of CPU or GPU there too.
[An example](../guides/capture.md#record-on-the-graphics-card)

| Setting | Default | Or |
|---|---|---|
| `encoder` | `"cpu"` | `"gpu"`, to try hardware first |
| `codec` | `"h264"` | `"hevc"` or `"av1"`, for hardware only |
| `fps` | `60` | 1 to 240 |
| `audio` | `"off"` | `"computer"`, what it plays, or `"microphone"` |
| `backend` | `"auto"` | One recorder of the table below, and no other |

A name it doesn't know means the default. So does a frame rate it can't read.

### Which recorder

On the CPU, that is x264 in `wf-recorder`, or else the CPU encoder of `gpu-screen-recorder`. On the GPU the first of these that is there:

| `backend` | Recorder |
|---|---|
| `"gsr"` | `gpu-screen-recorder`, in hardware |
| `"vaapi"` | `wf-recorder` with VA-API, on the Intel or AMD GPU that drives the screens |
| `"nvenc"` | `wf-recorder` with NVIDIA's NVENC. It can wake the second graphics card (the discrete GPU) |
| `"x264"` | `wf-recorder` with x264, on the CPU |

If a recorder gives up within its first 6 seconds, the next one starts afresh and the piece is thrown away. Naming one `backend` turns that off, and
the toolbar's GPU switch with it.

[All pages](../README.md)
