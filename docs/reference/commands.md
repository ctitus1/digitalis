# Commands

Everything the desktop does, `digitalis` does from a terminal or a script. The keys, the bar and the menus call the same commands.

`digitalis help` shows ten to start with, `digitalis help all` this whole list, and `digitalis help wall` or `digitalis wall --help` one command. If
you mistype a name, or call something what the desktop calls it (`digitalis mode`), you get a suggestion. It's never run for you.

Each part starts with a table of its commands. Below it are the ones that there is more to say about.

What stands in [brackets] can be left out. Of words separated by `|`, use one. What stands before `…` can be given more than once. Capitals are yours
to fill in, in quotes if there's a space in them.

[Look](#look) · [Wallpaper](#wallpaper) · [Keyboard lighting](#keyboard-lighting) · [Windows](#windows) · [Panels and menus](#panels-and-menus) ·
[System](#system) · [Session maintenance](#session-maintenance) · [For scripts](#for-scripts)

<a id="modes"></a><a id="screen-effects"></a>
## Look

What these change is in [Modes and colours](colours.md).

<!-- facts: commands group="Look" -->
| Command | What it does |
|---|---|
| `digitalis theme [MODE\|toggle\|next\|prev\|reload]` | Switch to a mode, by either of its names. |
| `digitalis theme list` | Every mode with its hue. |
| `digitalis theme hue HUE [--ground HUE] [--strength PERCENT]` | Mix the custom colour, from 0 to 359 degrees, and switch to it. |
| `digitalis theme save NAME [HUE] [--ground HUE] [--strength PERCENT]` | Keep the custom colour, or HUE, as a mode of its own, and switch to it. |
| `digitalis theme remove NAME` | Delete a saved mode. |
| `digitalis fx [off\|crt\|phosphor\|chroma\|glitch\|cycle]` | The screen effect: crt, phosphor (Bloom), chroma (Chromatic) or glitch. |
| `digitalis night` | How night light is set, and whether it is on now. |
| `digitalis night on\|off\|toggle` | Night light: warmer colours on every screen. |
| `digitalis night auto [FROM TO]` | Night light by itself between two times, fading in and out over a minute. |
| `digitalis night warmth KELVIN` | How warm it is, from 2500, the warmest, to 6000. |
| `digitalis night screen NAME on\|off` | Whether a screen has night light too. Leave a TV out for films. |
| `digitalis text [PERCENT\|larger\|smaller\|default]` | How large text is, in Digitalis and in other programs, from 80 to 200%. |
| `digitalis pointer [PIXELS\|larger\|smaller\|default]` | How large the pointer is, from 16. 24 is the usual size. 96 is the largest, and 48 with a screen at 125 to 200%. |
| `digitalis motion [on\|off\|toggle]` | Whether things slide and fade. Off, the wallpaper stands still too. |

**`digitalis theme [MODE|toggle|next|prev|reload]`**

Switch to a mode, by either of its names.

```text
SODIUM orange    RADIUM green     ARGON purple
NEON blue        LITHIUM pink     IRIDIUM rainbow
```

custom is the hue you mix yourself, and a mode you saved goes by the name you gave it.

toggle and next go one mode on, prev goes one back. On its own, or with reload, it applies the current mode again, for an app that missed the last
change.

Older names still work: flipper for orange, nvidia for green, foxglove and violet for purple.

**`digitalis theme list`**

Every mode with its hue. The asterisk is the one you're in.

**`digitalis theme hue HUE [--ground HUE] [--strength PERCENT]`**

Mix the custom colour, from 0 to 359 degrees, and switch to it. --ground gives the background a hue of its own. Without it, the greys lean to the
accent.

--strength says how much colour the background has: 0 is pure grey, 20 is usual, 40 is what --ground takes if you don't say, and 100 is the most that
keeps text easy to read.

**`digitalis theme save NAME [HUE] [--ground HUE] [--strength PERCENT]`**

Keep the custom colour, or HUE, as a mode of its own, and switch to it. --ground and --strength give it a background, as for theme hue. If you name no
HUE and no background, it takes both from the custom colour.

digitalis theme next goes through it too, as its key does. Saving under a name of yours again replaces it. Names are lower case and at most 14
characters. A longer one is cut, unless that would land it on another mode of yours.

**`digitalis theme remove NAME`**

Delete a saved mode. If you're in it, its hue stays on as the custom colour.

**`digitalis fx [off|crt|phosphor|chroma|glitch|cycle]`**

The screen effect: crt, phosphor (Bloom), chroma (Chromatic) or glitch. On its own, it says which one is on, and cycle goes to the next. Performance
mode keeps effects off, so a choice made there waits until it ends.

**`digitalis night on|off|toggle`**

Night light: warmer colours on every screen. Screenshots and the colour picker keep the true colours, and screen effects go with it. Between two
times, toggle turns it round until the next of them.

**`digitalis night auto [FROM TO]`**

Night light by itself between two times, fading in and out over a minute. They are 20:00 and 7:00 until you give others.

Example: `digitalis night auto 21:30 6:30`

**`digitalis night screen NAME on|off`**

Whether a screen has night light too. Leave a TV out for films. NAME is its port, such as HDMI-A-1, or its name.

**`digitalis text [PERCENT|larger|smaller|default]`**

How large text is, in Digitalis and in other programs, from 80 to 200%. On its own it says so. It's GNOME's setting. The bar and the title bars keep
theirs. To make everything larger, use digitalis display scale.

Example: `digitalis text 125`

**`digitalis motion [on|off|toggle]`**

Whether things slide and fade. Off, the wallpaper stands still too. It's GNOME's setting, so other programs follow. Blur and shadows stay, unlike in
performance mode.
<!-- /facts -->

## Wallpaper

The [scenes, videos, models and playlists](wallpapers.md) themselves have their own page, and so does [every effect](effects.md). Showing a wallpaper,
an effect or a layer also turns a wallpaper on that was off.

<!-- facts: commands group="Wallpaper" -->
| Command | What it does |
|---|---|
| `digitalis wall [on\|off\|toggle\|cycle\|restart]` | On its own, or with toggle, switch the wallpaper on or off. |
| `digitalis wall list [CATEGORY] [--json]` | What there is, all of it or one category. |
| `digitalis wall manage [scenes\|videos\|models\|playlists] [--add]` | The wallpaper manager (Super+Alt+W), on that tab. |
| `digitalis wall add FILE… [--name NAME] [--up y\|z\|-z\|x] [--json]` | Add videos or 3D models to the library. |
| `digitalis wall scan` | Add whatever is new in the drop folders, videos and models, in ~/.local/share/digitalis/wall/media |
| `digitalis wall retry ID [FILE]` | Import one again that failed. |
| `digitalis wall thumbs` | Draw the model previews that are missing. |
| `digitalis wall rename ID NAME` | Give a video or model another name. |
| `digitalis wall remove ID` | Take a video or model out of the library. |
| `digitalis wall scene [SCENE]` | Show a scene, by either of its names, or go back to the last one. |
| `digitalis wall SCENE [KEY=VALUE…] [layers LAYER[+LAYER…]\|none] [LAYER.KEY=VALUE…]` | Show a scene, with layers over it if you like. |
| `digitalis wall video [ID\|NAME\|FILE] [effect EFFECT[+LAYER…]] [fit fill\|panel] [overlay on\|off] [layers LAYER[+LAYER…]\|none] [KEY=VALUE…]` | Play a video. |
| `digitalis wall model [ID\|NAME\|FILE] [effect EFFECT[+LAYER…]] [camera still\|orbit\|drift\|cinema] [floor grid\|none] [layers LAYER[+LAYER…]\|none] [KEY=VALUE…]` | Show a 3D model, found or added the same way as a video. |
| `digitalis wall effect EFFECT[+LAYER…] [KEY=VALUE…]` | Draw the current video or model another way. |
| `digitalis wall layers LAYER[+LAYER…]\|none [LAYER.KEY=VALUE…]` | Put these layers over what is showing, in place of the ones there. |
| `digitalis wall playlist [NAME\|next\|prev]` | Play a playlist, by its name or ID. |
| `digitalis wall playlist list [--json]` | Your playlists. |
| `digitalis wall playlist new NAME [ITEM…]` | Make a playlist, empty or with these items. |
| `digitalis wall playlist add NAME [ITEM…]` | Add items to the end or, if you name none, what is showing now. |
| `digitalis wall playlist set NAME KEY VALUE [KEY VALUE]…` | Change how a playlist runs, one pair or several. |
| `digitalis wall playlist rm NAME` | Delete a playlist. |
| `digitalis wall status [--json]` | What the wallpaper is and, while it runs, its frame rate, its video decoder and the playlist item on screen. |
| `digitalis wall check [--json]` | Compile your own effects, layers and scenes, and name the mistakes. |
| `digitalis wall setup [--dry-run] [--yes] [--check]` | Install gstreamer1.0-plugins-extra, so that videos are decoded on the graphics chip and stay there. |
| `digitalis wall bench [ITEM…] [--secs SECONDS] [--json]` | What the wallpaper costs: frame rate, GPU time, CPU load and memory. |

**`digitalis wall [on|off|toggle|cycle|restart]`**

On its own, or with toggle, switch the wallpaper on or off. cycle goes through the scenes, your own ones too, then your last video, model and playlist
if you have them. restart starts it again.

start means on and stop means off.

**`digitalis wall list [CATEGORY] [--json]`**

What there is, all of it or one category. The asterisk is what's showing.

```text
scenes  videos  models  effects  layers  cameras  playlists
```

The first word on each line is the ID that the commands take. An effect's settings are in digitalis wall list effects --json.

One of your own that has a mistake in it is called broken, with the file, the line and what is wrong there.

The older words work too: feeds or clips, meshes, looks, rigs and reels.

**`digitalis wall manage [scenes|videos|models|playlists] [--add]`**

The wallpaper manager (Super+Alt+W), on that tab. If it's open already, it comes to the front. --add opens the file chooser.

**`digitalis wall add FILE… [--name NAME] [--up y|z|-z|x] [--json]`**

Add videos or 3D models to the library. It doesn't show them yet. --name goes with one file only. --up says which axis points up in an OBJ, PLY, STL
or glTF 2.0 model that comes in lying down. --json prints progress and results, one JSON object a line.

Example: `digitalis wall add "Night drive.mp4" --name Night`

**`digitalis wall retry ID [FILE]`**

Import one again that failed. If the file has moved, say where it is now.

**`digitalis wall rename ID NAME`**

Give a video or model another name. Its ID stays.

**`digitalis wall remove ID`**

Take a video or model out of the library. There's no undo, and a copy that Digitalis made goes with it. Your original stays, and so does a file you
put in a drop folder yourself. The built-in models can't be removed. rm is short for remove.

If a video and a model share an ID, write video:ID or model:ID. The same goes for retry and rename.

**`digitalis wall scene [SCENE]`**

Show a scene, by either of its names, or go back to the last one.

```text
Rain · Spectrum    rain|spectrum
Rain · Equaliser   soundbar|equaliser|equalizer|eq
LiDAR · City       lidar|city
LiDAR · Highway    highway|hwy
Sound · City       sound-city
Sound · Highway    sound-highway
LiDAR · Descent    descent|mountain
Circuit · Signal   signal|circuit|board
Field · Solar Wind field|solarwind
```

A scene of your own goes by the ID in its file.

**`digitalis wall SCENE [KEY=VALUE…] [layers LAYER[+LAYER…]|none] [LAYER.KEY=VALUE…]`**

Show a scene, with layers over it if you like. The scenes share their layers, so they stay on when you go to the next one.

A scene of your own can have settings, which KEY=VALUE sets. The built-in ones have none.

Example: `digitalis wall rain layers rings+hud rings.react=1`

**`digitalis wall video [ID|NAME|FILE] [effect EFFECT[+LAYER…]] [fit fill|panel] [overlay on|off] [layers LAYER[+LAYER…]|none] [KEY=VALUE…]`**

Play a video. A file that isn't in the library is added first. On its own, it plays the last one or, if that's gone, the most recent one still there.

fill covers the screen, panel shows the whole picture. overlay is the layer called Detect boxes.

feed and clip mean video.

**`digitalis wall model [ID|NAME|FILE] [effect EFFECT[+LAYER…]] [camera still|orbit|drift|cinema] [floor grid|none] [layers LAYER[+LAYER…]|none] [KEY=VALUE…]`**

Show a 3D model, found or added the same way as a video. mesh and 3d mean model, and rig means camera.

Example: `digitalis wall model knot effect ink camera orbit`

**`digitalis wall effect EFFECT[+LAYER…] [KEY=VALUE…]`**

Draw the current video or model another way. cycle and shuffle keep changing the effect by themselves.

KEY=VALUE sets something of the effect, LAYER.KEY=VALUE of a layer and camera.KEY=VALUE of a model's camera. react, for those that have it, is how
much the music moves them, from 0 to 1.

A value that can't be read or is out of range changes nothing, and the message says what the setting takes.

This works after video and model too. look and fx mean effect, rig.KEY means camera.KEY, and EFFECT.KEY=VALUE is fine as well.

Example: `digitalis wall effect ink camera.speed=2`

**`digitalis wall layers LAYER[+LAYER…]|none [LAYER.KEY=VALUE…]`**

Put these layers over what is showing, in place of the ones there. none and off take them all away.

**`digitalis wall playlist [NAME|next|prev]`**

Play a playlist, by its name or ID. On its own, it plays the last one, or the first if that's gone. An empty one can't play.

next and prev skip within the one that's playing.

reel means playlist.

**`digitalis wall playlist new NAME [ITEM…]`**

Make a playlist, empty or with these items.

Example: `digitalis wall playlist new Night rain@2m model:knot:ink`

**`digitalis wall playlist add NAME [ITEM…]`**

Add items to the end or, if you name none, what is showing now. A playlist that doesn't exist yet is made.

An ITEM is a scene, video:ID[:EFFECT], model:ID[:EFFECT[:CAMERA]] or current. A name does in place of an ID. model:ID::CAMERA leaves the effect out,
and layers follow the effect with a +, as in model:knot:ink+hud. digitalis wall bench takes the same items.

A scene brings the layers that are on over the scenes. An effect, its layers and a camera that you name bring the settings you gave them last.

An item stays for 60 seconds unless you say how long after an @. @90 and @90s are seconds and @2m is minutes, from 1 second to a day. @clip is once
through a video, @2x is twice, and @rig is once round for a model's camera.

A playlist can't hold another playlist.

**`digitalis wall playlist set NAME KEY VALUE [KEY VALUE]…`**

Change how a playlist runs, one pair or several.

```text
name NEW                         What it's called.
order loop|shuffle               In order, or shuffled.
transition cut|fade|slant|glitch How one gives way to the next.
kick on|off                      Change on the beat.
```

With kick on and music playing, a change waits up to 2 seconds for a kick drum. on_kick means kick.

Example: `digitalis wall playlist set Night order shuffle kick on`

**`digitalis wall playlist rm NAME`**

Delete a playlist. Its videos and models stay in the library. remove does the same.

**`digitalis wall check [--json]`**

Compile your own effects, layers and scenes, and name the mistakes. It gives the file, the line and what is wrong there, and ends with 1 if something
is. The GLSL can only be tried inside a session. Elsewhere it reads the headers, and says so.

**`digitalis wall setup [--dry-run] [--yes] [--check]`**

Install gstreamer1.0-plugins-extra, so that videos are decoded on the graphics chip and stay there. It asks first, and then for your password.
--dry-run shows what it would do, --yes skips its own question.

It then checks once that this doesn't wake the discrete GPU, since other apps would do the same. --check does only that again.

**`digitalis wall bench [ITEM…] [--secs SECONDS] [--json]`**

What the wallpaper costs: frame rate, GPU time, CPU load and memory. On its own, it measures what is showing now, otherwise it shows and measures each
ITEM in turn.

light, medium or heavy is the GPU time of a frame at 1920 × 1080: under 1 ms, under 3 ms, or more. That's what an effect's file says after //! cost.

It takes 20 seconds each. SECONDS can be 2–600, though measuring stops at 120.

Example: `digitalis wall bench rain model:knot:ink --secs 10`
<!-- /facts -->

<a id="effect-and-camera-settings"></a>
### Settings of an effect, a layer and the camera

`digitalis wall list effects --json` and `digitalis wall list layers --json` have each one's settings under `params`, with range and default. A number
outside the range is brought back into it. A switch is `on` or `off`. A choice goes by its name or by its place in the list, counted from 0. Where the
names are numbers themselves, use the place: `rings=1` for the 64 beams of the model effect Scan.

The camera has these, all with `camera.` in front:

| Setting | Is | From, to | Default |
|---|---|---|---|
| `speed` | How fast it moves | 0.2 to 3 | 1 |
| `react` | How much music moves it | 0 to 1 | 0.5 |
| `fov` | Field of view over the shorter side | 20° to 60° | 35° |
| `azimuth` | Still: where it stands around the model | −180° to 180° | 35° |
| `elevation` | Still: how high it stands | −5° to 60° | 18° |
| `dof` | Cinema: how soft the background gets | 0 to 1 | 1 |
| `between` | Cinema: how one shot follows another | `cut`, `glide` | `cut` |
| `anim` | Which of a model's own animations | `cycle`, `off`, 1 to 4 | `cycle` |

<a id="videos-models-and-layers"></a><a id="scenes"></a><a id="list-available-wallpapers-and-settings"></a><a id="import-and-recover-files"></a>
<a id="playlists"></a><a id="video-setup-and-measurement"></a>

## Keyboard lighting

Needs a [keyboard Digitalis can light](../guides/keyboard-lights.md), and is off to begin with. Choosing a layer turns it on, and it comes back at the next
login.

<!-- facts: commands group="Keyboard lighting" -->
| Command | What it does |
|---|---|
| `digitalis kbd [status]` | What the keyboard lighting is doing, as JSON. |
| `digitalis kbd LAYER[+LAYER…]` | Light the keys of an MSI MysticLight keyboard (USB 0db0:1605). |
| `digitalis kbd toggle LAYER` | Add a layer, or take it off if it's on. |
| `digitalis kbd off` | Darken the keys. |
| `digitalis kbd stop` | Stop driving the keyboard. |
| `digitalis kbd brightness N` | From 0 to 100% of the maximum that Fn+F8 sets. |
| `digitalis kbd speed N` | How fast the lights move, from 0 to 100. |
| `digitalis kbd test [--dry-run]` | Light one zone for 2 seconds, then the whole board in the accent. |
| `digitalis kbd bench [--dry-run]` | Count how many full updates the board takes in 3 seconds. |
| `digitalis kbd probe` | Which device it is, and whether you may write to it, as JSON. |

**`digitalis kbd LAYER[+LAYER…]`**

Light the keys of an MSI MysticLight keyboard (USB 0db0:1605). flow, solid, breathe, rainbow and heat (CPU load) fill the board. wave, music and keys
go over them, as in digitalis kbd flow+music. The older words work too: theme for solid, pulse for breathe, cpu for heat, audio for music, default and
stock for flow.

**`digitalis kbd stop`**

Stop driving the keyboard. The keys hold the last frame.

**`digitalis kbd speed N`**

How fast the lights move, from 0 to 100. 50 is normal.

**`digitalis kbd bench [--dry-run]`**

Count how many full updates the board takes in 3 seconds. With --dry-run, neither of the two sends anything to it.
<!-- /facts -->

## Windows

What they do is in [Windows and workspaces](windows.md). `snap` needs the overview closed.

<!-- facts: commands group="Windows" -->
| Command | What it does |
|---|---|
| `digitalis overview [toggle\|open\|close]` | Every window on this workspace, side by side (Super+Tab). |
| `digitalis snap l\|r\|u\|d` | Put the window in the left, right, top or bottom half. |
| `digitalis equalize` | Even out the tiles on this workspace (Super+=). |
| `digitalis zones [on\|off\|toggle]` | Drag zones: the places that light up while you drag a window, and the layout strip. |
| `digitalis gaps [on\|off\|toggle]` | The space between windows. |
| `digitalis close [ADDRESS]` | Ask the window in front, or the one at ADDRESS, to close. |
| `digitalis win` | Window options for the window in front (Super+M). |
| `digitalis keys` | The cheat sheet: every shortcut (Super+/). |
| `digitalis docs [WORD…]` | These pages in your browser or, with words, what they say about them. |

**`digitalis snap l|r|u|d`**

Put the window in the left, right, top or bottom half. The same direction again fills the screen.

**`digitalis zones [on|off|toggle]`**

Drag zones: the places that light up while you drag a window, and the layout strip. On its own, it says whether they're on.

**`digitalis gaps [on|off|toggle]`**

The space between windows. On its own, it says whether it's on.

**`digitalis close [ADDRESS]`**

Ask the window in front, or the one at ADDRESS, to close. If that was the app's last one and it would stay behind in the tray, or play on unseen, it's
asked to quit as well.

**`digitalis docs [WORD…]`**

These pages in your browser or, with words, what they say about them. It works offline. The first time takes a second or two.

Example: `digitalis docs second screen`
<!-- /facts -->

<a id="menus-and-panels"></a><a id="bar-panels"></a><a id="capture"></a><a id="terminal-tools-and-media"></a>
## Panels and menus

A second time, each of these closes what it opened. The pages behind them: [bar and panels](panels.md), [menus and console](menus.md),
[capture](../guides/capture.md).

<!-- facts: commands group="Panels and menus" -->
| Command | What it does |
|---|---|
| `digitalis quick [PANEL]` | Open or close one of the bar's panels. |
| `digitalis quick local` | Your own panel, if quick.local.py defines one. |
| `digitalis quick close` | Close the panel. |
| `digitalis hud` | The system console (Super+D). |
| `digitalis peek` | The bar, over a fullscreen window (Super+Z). |
| `digitalis launcher [apps\|run\|windows]` | The launcher, on that tab. |
| `digitalis menu` | The Digitalis menu (Super+Shift+T). |
| `digitalis power` | The Power menu (Super+Esc). |
| `digitalis clip` | Clipboard history (Super+V). |
| `digitalis notifications [ID]` | Notifications: what each one offers, and the earlier ones (Super+Ctrl+N). |
| `digitalis notifications clear` | Dismiss every notification (Super+N). |
| `digitalis llm` | Your Ollama models: chat with one, or unload it. |
| `digitalis emoji` | The emoji picker (Super+.). |
| `digitalis shot [ui\|region\|record]` | The capture toolbar (Print Screen), ready for a selection with region or for a recording with record. |
| `digitalis shot screen\|window` | Take a screenshot now, of the screen the pointer is on or of the window in front. |
| `digitalis shot stop` | Stop recording. |
| `digitalis btop` | The task manager. |
| `digitalis agent [opencode\|claude]` | OpenCode or Claude Code in a terminal. |
| `digitalis media [focus [--dry-run]]` | Go to the window that is playing. |

**`digitalis quick [PANEL]`**

Open or close one of the bar's panels. It's the sound panel unless you name another: audio, display, network, bluetooth, power, lighting for the
keyboard, screens, system, ai, media, or calendar for the time.

A panel that dropped because the pointer rests there stays open.

**`digitalis quick close`**

Close the panel. It won't drop again until the pointer has moved away.

**`digitalis launcher [apps|run|windows]`**

The launcher, on that tab. If it's open, it closes.

**`digitalis notifications [ID]`**

Notifications: what each one offers, and the earlier ones (Super+Ctrl+N). Picking an earlier one copies its text. ID is the number that makoctl list
gives one on the screen. It ends when you've picked or closed it.

**`digitalis shot [ui|region|record]`**

The capture toolbar (Print Screen), ready for a selection with region or for a recording with record. The same again closes it, and stops a recording
that is running.

area means region, rec means record.

**`digitalis shot screen|window`**

Take a screenshot now, of the screen the pointer is on or of the window in front. full means screen.

**`digitalis btop`**

The task manager. If its window is open elsewhere, it comes here.

**`digitalis agent [opencode|claude]`**

OpenCode or Claude Code in a terminal. It's OpenCode unless you say. If its window is open elsewhere, it comes here.

**`digitalis media [focus [--dry-run]]`**

Go to the window that is playing. If nothing is, it starts the player you named in quick.local.py. focus says the same.

--dry-run prints where it would go.
<!-- /facts -->

<a id="idle-timers"></a><a id="screens"></a><a id="brightness"></a><a id="performance-mode"></a><a id="gpus-and-games"></a><a id="claude-usage"></a>
## System

More about these: [locking and sleep](lock.md), [screens, graphics cards and games](../guides/second-screen.md), [Claude usage](../guides/claude.md).

<!-- facts: commands group="System" -->
| Command | What it does |
|---|---|
| `digitalis dnd [on\|off\|toggle]` | Do not disturb: notifications stay out of sight. |
| `digitalis dnd get` | Whether Do not disturb is on. |
| `digitalis doctor [--json]` | What is wrong with the desktop, and the command that repairs it. |
| `digitalis update [--check]` | Get the newest version of Digitalis and install it. |
| `digitalis update --set-aside` | Update without your own changes to the files of Digitalis itself. |
| `digitalis status` | The settings and readings of the desktop, as JSON. |
| `digitalis version` | Which version this is: its number, its commit and its folder. |
| `digitalis perf [on\|off\|toggle]` | Performance mode: no blur, shadows, motion or screen effect, and the wallpaper holds a dimmed still. |
| `digitalis brightness [get]` | How bright the built-in screen is, in percent. |
| `digitalis brightness up\|down` | One step brighter or darker. |
| `digitalis brightness set PCT` | From 1 to 100%. |
| `digitalis brightness dim [PCT]` | Dim to 15%, or to PCT, until you touch a key or the pointer. |
| `digitalis brightness restore` | Bring back the brightness from before a dim. |
| `digitalis display [status]` | How the screens are set up, and the ones that are there. |
| `digitalis display panel\|mirror\|extend\|external\|next` | What the second screen shows (Super+P). |
| `digitalis display modes` | The resolutions and refresh rates the second screen offers. |
| `digitalis display res WIDTHxHEIGHT[@HZ]\|preferred\|highres\|highrr\|default` | The second screen's resolution. |
| `digitalis display scale N\|auto\|default` | How large things are on the second screen, from 0.25 to 4. |
| `digitalis display screen NAME WORD [VALUE]…` | One screen's own settings, as many as you like at once. |
| `digitalis display open [NAME]` | The Screens window: arrange them, and set each one up. |
| `digitalis display json` | All screens with their modes and settings, for programs. |
| `digitalis display apply [SECONDS]` | Set several screens at once, from a line of JSON on standard input, for programs. |
| `digitalis gpus [igpu\|both]` | Which GPUs the desktop opens at login. |
| `digitalis games [list]` | Your installed Steam games, and which GPU each one is set to use. |
| `digitalis games gpu [--dry-run]` | Have Steam start its games on the discrete GPU, by putting prime-run in their launch options. |
| `digitalis games gpu on\|off GAME… [--dry-run]` | Let a game have the discrete GPU, or keep it off. |
| `digitalis claude-usage [on\|off\|refresh]` | Your Claude plan's limits, as JSON. |
| `digitalis cursor [status]` | Put on the pointer in the mode's colours, made first if need be. |
| `digitalis lock` | Lock the screen (Super+L). |
| `digitalis sleep` | Lock the screen, then sleep. |
| `digitalis idle` | When the screen locks and the computer sleeps by itself. |
| `digitalis idle lock 2m\|5m\|10m\|30m\|never` | Lock after this long without a key or the pointer. |
| `digitalis idle sleep 15m\|30m\|1h\|2h\|never` | Sleep after this long. |
| `digitalis idle ac awake\|same` | When plugged in, stay awake, which is the default, or use the same times as on battery. |
| `digitalis idle awake on\|off` | Stay awake for now: no dimming, locking or sleep by itself, on battery too. |
| `digitalis autostart` | The programs that start at login, and why one doesn't. |
| `digitalis autostart on\|off\|toggle NAME` | Have a program start at login, or no longer. |
| `digitalis bootseq` | Play the start-up check again, in this terminal. |
| `digitalis bar on\|off` | The bar at the top. |

**`digitalis dnd [on|off|toggle]`**

Do not disturb: notifications stay out of sight. On its own, it switches it.

**`digitalis dnd get`**

Whether Do not disturb is on. It's none if no notification service answers.

**`digitalis doctor [--json]`**

What is wrong with the desktop, and the command that repairs it. It looks at the programs, your settings, shortcuts and menu rows, the installed links
and packages, the colours, Hyprland and the sound server, and repairs nothing itself. It also names files of Digitalis itself that are edited, which
is no fault but can stop an update.

The exit status is 1 if something is wrong. --json is for scripts, with every program in it.

**`digitalis update [--check]`**

Get the newest version of Digitalis and install it. It says what is new and whether to log out, and restarts what still runs the old version. Your
settings and own files stay. If you've edited files of Digitalis itself, your changes are merged with the new version, and a branch keeps them as they
were. If the two don't go together, or there's no network, everything stays as it was.

It runs the installer's part too: links, settings files and launcher entries. That asks for your password only if a package that Digitalis needs or a
system file of its own is missing. It says which packages first, and without a terminal it stops there.

--check says what would come, and whether it would go through, and changes nothing.

**`digitalis update --set-aside`**

Update without your own changes to the files of Digitalis itself. For when an update stops because of them. They move to a branch. At the end it says
which of your own files each belongs in, and for a shortcut the lines to put there. The rest is as with digitalis update.

**`digitalis version`**

Which version this is: its number, its commit and its folder. It says so if files of Digitalis itself are edited. --version does the same.

**`digitalis perf [on|off|toggle]`**

Performance mode: no blur, shadows, motion or screen effect, and the wallpaper holds a dimmed still. On its own, it says whether it's on.

**`digitalis brightness [get]`**

How bright the built-in screen is, in percent. It's none on a computer without a backlight.

**`digitalis brightness dim [PCT]`**

Dim to 15%, or to PCT, until you touch a key or the pointer. A screen that is nearly that dark already dims to a third of what it is.

**`digitalis display panel|mirror|extend|external|next`**

What the second screen shows (Super+P). next goes to the next one.

```text
panel     Laptop only          laptop and pc mean the same
mirror    Duplicate            duplicate and same
extend    Extend
external  Second screen only   second, tv and other
```

**`digitalis display res WIDTHxHEIGHT[@HZ]|preferred|highres|highrr|default`**

The second screen's resolution. preferred is the one it asks for, highres the largest, highrr the fastest. default goes back to your own settings
file, local.conf. A screen with settings of its own keeps them: for one, use digitalis display screen.

Example: `digitalis display res 1920x1080@60`

**`digitalis display scale N|auto|default`**

How large things are on the second screen, from 0.25 to 4. auto leaves it to Hyprland, default to local.conf.

**`digitalis display screen NAME WORD [VALUE]…`**

One screen's own settings, as many as you like at once. NAME is its port, such as HDMI-A-1, or its name in `digitalis display json`.

```text
extend        a desktop of its own
mirror OTHER  the picture of any other screen
off           nothing
res, scale    as above, for this screen
at XxY        where its top left corner is on the desktop
turn 90       turned by 0, 90, 180 or 270 degrees
```

A screen keeps them on whichever port it's plugged in. Super+P goes back to one choice for all.

Example: `digitalis display screen HDMI-A-1 res 3840x2160@60 scale 1.5 at 2048x0`

**`digitalis display apply [SECONDS]`**

Set several screens at once, from a line of JSON on standard input, for programs. The line has {"KEY": SETTINGS}, both as `digitalis display json` has
them. With SECONDS, it all goes back unless a line that says keep follows in time.

**`digitalis gpus [igpu|both]`**

Which GPUs the desktop opens at login. igpu is only the one that drives the built-in screen, and leaves the ports on the discrete GPU dark. both is
the default. The discrete GPU still sleeps while no screen is on it.

On its own, it prints the choice. A change waits for your next login.

**`digitalis games gpu [--dry-run]`**

Have Steam start its games on the discrete GPU, by putting prime-run in their launch options. It's for an NVIDIA card beside an integrated GPU, and
Digitalis does it by itself for a new game once Steam is closed. Quit Steam first. --dry-run only lists the changes.

**`digitalis games gpu on|off GAME… [--dry-run]`**

Let a game have the discrete GPU, or keep it off. GAME is its ID or a part of its name that no other game has.

Taking prime-run out in Steam keeps a game off as well.

Example: `digitalis games gpu off "Night drive" --dry-run`

**`digitalis claude-usage [on|off|refresh]`**

Your Claude plan's limits, as JSON. refresh asks Claude Code for a new reading first.

on puts them in the bar and the AI panel. For that, Digitalis adds itself to Claude Code's status line. off takes it out again.

**`digitalis cursor [status]`**

Put on the pointer in the mode's colours, made first if need be. status says which one that is and whether it's made.

**`digitalis lock`**

Lock the screen (Super+L). Over ssh, from cron or on a text console, it locks the desktop that runs, and ends with 1 if it couldn't.

**`digitalis sleep`**

Lock the screen, then sleep. If the lock can't be confirmed, the computer stays awake and says so.

**`digitalis idle lock 2m|5m|10m|30m|never`**

Lock after this long without a key or the pointer. The screen dims a minute before, and goes off a minute after.

**`digitalis idle sleep 15m|30m|1h|2h|never`**

Sleep after this long. It never comes before the screen is off.

**`digitalis idle awake on|off`**

Stay awake for now: no dimming, locking or sleep by itself, on battery too. It ends when you switch it off or log out. Locking the screen yourself
still lets it sleep.

**`digitalis autostart on|off|toggle NAME`**

Have a program start at login, or no longer. on takes any installed app. It's the same list as in GNOME, so it counts there too.

What Digitalis does itself, such as a second applet for the network, stays out.

Example: `digitalis autostart on Thunderbird`

**`digitalis bar on|off`**

The bar at the top. off is for a bar of your own. A Waybar that you start with files of its own is left alone in any case.
<!-- /facts -->

<a id="desktop-processes"></a><a id="run-by-the-session"></a><a id="start-and-maintain-desktop-processes"></a><a id="mode-and-window-helpers"></a>
<a id="end-a-session"></a><a id="recover-keyboard-control"></a><a id="waybar-readouts"></a>
## Session maintenance

The session runs these itself. You need them to restart a part of the desktop, or while you [change its code](../develop/README.md#load-a-change). A
restart stops the running one first.

**`digitalis session end` doesn't ask.** The [Power menu's question](lock.md#log-out-restart-or-shut-down) is part of the menu, not of the command.
Save your work first.

<!-- facts: commands group="Session maintenance" -->
| Command | What it does |
|---|---|
| `digitalis session` | What Hyprland runs at login: write the settings out and start everything that belongs to the desktop. |
| `digitalis session end reboot --into NAME` | Restart into another system, just this once. |
| `digitalis session end logout\|reboot\|firmware\|poweroff [-- COMMAND ARG…]` | Log out, restart, restart to UEFI setup or shut down. |
| `digitalis render [MODE]` | Write the current mode's files again without telling any app. |
| `digitalis apply` | Set the pointer, the GTK, icon and btop themes and the fonts to the current mode's. |
| `digitalis theme preview HUE` | Show and keep a custom hue without the slow parts, for scripts. |
| `digitalis theme live` | What the slider talks to: one hue a line on standard input, then settle HUE for the full change. |
| `digitalis drift` | IRIDIUM's motion: once round the spectrum every 2 minutes, while the screen is on and unlocked. |
| `digitalis cursor --build BODY EDGE LO HI` | Make a pointer from four quoted colours, such as "#ff8800". |
| `digitalis lockart [build]` | Whether the lock screen's pictures for this mode are drawn. |
| `digitalis idle apply` | Write the lock and sleep times out again and restart what keeps them. |
| `digitalis idle watch` | The session's watch: it starts again what has died, and follows the charger, the battery, the screens and your config files. |
| `digitalis text follow` | Give the notifications and Qt programs the text size of GNOME's setting. The panels run it when that changes. |
| `digitalis motion follow` | Have Hyprland do what GNOME's setting says. The panels run it when that changes. |
| `digitalis perf game-start\|game-end` | Performance mode for the length of a game. |
| `digitalis close --after ADDRESS PID [CLASS [WORKSPACE]]` | The second half of close, for a window that has been asked already: see whether its app stays behind. |
| `digitalis close --tray NAME` | Quit the app with that name on the session bus. It is the Quit that the bar adds to a tray icon's menu. |
| `digitalis overview start\|restart\|stop` | Start the overview out of sight, or stop it. |
| `digitalis zones start\|restart\|stop` | Start or stop the program behind drag zones, the edges of windows and the shortcuts that move them. |
| `digitalis quick start\|restart\|stop` | Start the bar's panels with none open, or stop them. |
| `digitalis quick hush KEY` | Tell the panels that a reading of the bar was clicked for something else, such as mode: its panel waits its usual time again. |
| `digitalis hud start\|restart\|stop` | Start the system console out of sight, or stop it. |
| `digitalis shot start\|restart\|quit` | Start the capture toolbar out of sight, or stop it. |
| `digitalis modal [start\|restart\|stop]` | The watcher that gives the shortcuts back if a menu dies while it has the keyboard. |
| `digitalis modal status\|sync` | Put the shortcuts in step, and say what has the keyboard. |
| `digitalis modal release` | Take the keyboard back from a menu that is stuck (Super+Ctrl+Esc). |
| `digitalis bar` | Run the bar, and start it again when it stops. |
| `digitalis bar restart` | Start the bar afresh, and what keeps it running. |
| `digitalis osd [start\|restart\|stop]` | The card that shows volume, brightness and Caps Lock changing. |
| `digitalis clip start\|restart\|stop` | What puts your copies into the history, and keeps them when their program ends. |
| `digitalis thaw [start\|restart\|stop]` | A helper for terminals that stay frozen after a change of workspace, which Hyprland 0.55 has fixed. |
| `digitalis menus [start\|restart\|stop]` | The program behind the launcher, the cheat sheet and the menus. |
| `digitalis auth [start\|restart\|stock\|watch]` | The administrator's password prompt. |
| `digitalis waybar MODULE` | What the bar asks for its readings. |

**`digitalis session end reboot --into NAME`**

Restart into another system, just this once. NAME is a part of its name in the list that efibootmgr prints, such as Windows, or its number there. It
asks for a password. Without one, or if there's no such system, nothing closes, and a notification says why.

Example: `digitalis session end reboot --into Windows`

**`digitalis session end logout|reboot|firmware|poweroff [-- COMMAND ARG…]`**

Log out, restart, restart to UEFI setup or shut down. Every window is asked to close first. Save your work: not every app reminds you.

COMMAND runs before anything closes, for example to choose what starts next. If it fails, or a password it asks for doesn't come within 60 seconds,
the session stays as it is.

**`digitalis render [MODE]`**

Write the current mode's files again without telling any app. MODE can only be the mode you're in. digitalis theme MODE switches.

**`digitalis theme preview HUE`**

Show and keep a custom hue without the slow parts, for scripts. It gives way to a switch that is under way.

**`digitalis theme live`**

What the slider talks to: one hue a line on standard input, then settle HUE for the full change. It ends with its input.

**`digitalis drift`**

IRIDIUM's motion: once round the spectrum every 2 minutes, while the screen is on and unlocked. That mode starts it by itself.

**`digitalis cursor --build BODY EDGE LO HI`**

Make a pointer from four quoted colours, such as "#ff8800". It's put on only if they are still the mode's when it's done.

**`digitalis lockart [build]`**

Whether the lock screen's pictures for this mode are drawn. build draws them if not. Neither locks the screen.

**`digitalis perf game-start|game-end`**

Performance mode for the length of a game. It ends with the game only if the game began it.

**`digitalis overview start|restart|stop`**

Start the overview out of sight, or stop it. After stop it stays away until you open it or log in again.

**`digitalis quick start|restart|stop`**

Start the bar's panels with none open, or stop them. After stop, resting the pointer on the bar opens nothing. A click starts them again.

**`digitalis hud start|restart|stop`**

Start the system console out of sight, or stop it. After stop it stays away until you open it or log in again.

**`digitalis shot start|restart|quit`**

Start the capture toolbar out of sight, or stop it. restart and quit finish a recording first. stop only ends the recording.

**`digitalis modal release`**

Take the keyboard back from a menu that is stuck (Super+Ctrl+Esc). One that doesn't let go is stopped.

**`digitalis clip start|restart|stop`**

What puts your copies into the history, and keeps them when their program ends. After stop, nothing more is kept until the next login.

**`digitalis thaw [start|restart|stop]`**

A helper for terminals that stay frozen after a change of workspace, which Hyprland 0.55 has fixed. There it ends by itself.

**`digitalis auth [start|restart|stock|watch]`**

The administrator's password prompt. stock goes back to hyprpolkitagent, watch is what keeps ours running.

**`digitalis waybar MODULE`**

What the bar asks for its readings. Some go on printing.

```text
mode  gpu  ollama  perf  claude  kbd  screens  media  net  system
transport  tray
```
<!-- /facts -->

<a id="aliases"></a>
## For scripts

Results are bare, so that a script can read them: `theme`, `fx`, `perf` and `gaps` print what is now on, `kbd`, `status` and `claude-usage` print
JSON. Errors go to standard error.

`digitalis help --json` prints this page as data, and `digitalis help --json theme` one command: a record for each form, with its `summary`, its
`detail` and what it `changes`.

<!-- facts: changes -->
| `changes` | What the form does |
|---|---|
| `nothing` | It only reads and prints. |
| `screen` | Something opens, closes, moves or lights up. Nothing is saved. |
| `state` | Settings or files change, and stay changed. |
| `session` | It starts, stops or restarts a program. |
| `power` | It locks, sleeps, logs out or shuts down. |
<!-- /facts -->

<a id="exit-codes"></a>

| Exit status | Means |
|---|---|
| `0` | It worked, or was help. Also when the reader of a pipe went away |
| `1` | It didn't |
| `2` | The command or its arguments make no sense |
| `130` | Stopped with `Ctrl+C` |

Some commands only start something and return before it has happened. `session end` is one. For the wallpaper, ask `digitalis wall status` afterwards.

- **`wall list --json`** gives a list for one category. For all of them it gives an object with the older names as keys: `scenes`, `feeds`, `meshes`,
  `looks`, `layers`, `rigs`, `reels`. The commands take the same older words, so a script from before still runs.
- **`wall retry`, `rename`, `remove` and `playlist rm`** take `@TOKEN` after the ID, the entry's 16 hexadecimal digits. If another entry has got that
  ID by now, nothing happens. `@-` stands for an entry without a token.
- **`wall add` and `wall scan`** keep what they could import and exit with 1 if anything failed.
- **`wall bench`** reports, for the first screen, frames a second and drawing time in milliseconds, per pass where the GPU says. Processor use
  includes decoding, and memory is in MiB.
- **`brightness`** prints the level it asked for, rounded. A step is 5 points, and 1 below 10%. Setting it by hand cancels what `restore` would bring
  back.
- **`games gpu on` and `off`** bring all your games up to date, and report only the ones you named.
- **`claude-usage`** marks a reading older than an hour, or from before the weekly reset, with `stale`. `refresh` asks at most once a minute.
- **`theme live`** also ends after 2 minutes without a hue.
- **`waybar`** prints one object for `mode`, `gpu`, `perf`, `claude` and `kbd`. The others go on with a line for each change: `transport` is the state
  of playback, `tray` how many icons don't fit.
- **`lockart`** and **`cursor status`** say what is drawn and where, and change nothing.

[All pages](../README.md)
