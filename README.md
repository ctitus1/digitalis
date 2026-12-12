<p align="center">
  <img src="docs/images/banner.png" alt="Digitalis" width="880">
</p>

<p align="center">
  <b>UBUNTU 26.04</b> &nbsp;·&nbsp; <b>HYPRLAND 0.53</b> &nbsp;·&nbsp; <b>GPL-3.0</b> &nbsp;·&nbsp; <b>v0.1.0</b>
</p>

<p align="center">
  <img src="docs/images/modes.webp" alt="One desktop switching through SODIUM, RADIUM, ARGON, NEON and LITHIUM: the bar, the window borders, Neovim, btop, the prompt and the LiDAR wallpaper all change colour together" width="100%">
</p>

**Digitalis is a whole desktop with one accent colour, and you can change that colour while everything is running.** The clip above is real time. Each switch recolours the bar, the borders, Neovim, btop and the text the shell has already printed, in about a third of a second. The wallpaper eases after them.

It is a Hyprland desktop for Ubuntu 26.04, drawn like the tools robotics engineers look at all day: NVIDIA's SDK Manager and Foxglove. Graphite panels, 1-pixel borders, tabs cut at 20°. Under the look there is a lot of engineering that most desktop setups never attempt:

- **A wallpaper that is a LiDAR simulation.** 115,200 rays are traced every frame through a city that builds itself, and your music moves the point cloud.
- **A hue slider for the entire desktop.** Drag it and every surface follows before you let go. All 360 hues pass two contrast tests.
- **A bar that replaces the settings app.** Ten panels drop from its readouts and follow the pointer along it.
- **Windows that dock like Foxglove panels.** Drag one over another to split it. Splits nest.
- **One picture from the power button to the desktop.** GRUB, the boot splash, the login screen and the lock screen share one frame of rain.
- **Its own driver for a keyboard that Linux had no driver for**, and a discrete GPU that stays asleep until a game needs it.

It installs beside GNOME with one script, and one script takes it out again.

**[One accent](#-one-accent)** · **[Wallpaper](#-live-wallpaper)** · **[Bar](#-the-bar)** · **[Windows](#-windows)** · **[Menus](#-menus)** · **[Capture](#-capture)** · **[Boot to lock](#-boot-to-lock)** · **[Terminal](#-terminal)** · **[Hardware](#-hardware)** · **[Install](#-install)** · **[Keys](#-keys)**

## ◢ ONE ACCENT

A mode is one accent colour on graphite. Digitalis never shows two accents at once, so colour always means something: the accent marks what is active, yellow and red are warnings, and everything else is grey.

<p align="center">
  <img src="docs/images/hue.webp" alt="The display panel's hue slider is dragged from pink through purple, blue, green and yellow to orange, and the whole desktop changes colour with it" width="100%">
</p>

Pick **CUSTOM** in the display panel and drag. Borders, title bars, the bar, the wallpaper, the keyboard lights and the mouse pointer follow within a frame or two. Terminals, Neovim and notifications follow ten times a second. Type a name, press **SAVE**, and the colour becomes a mode of its own.

| Mode | Accent | |
|---|---|---|
| **SODIUM** | Orange | The default |
| **RADIUM** | Green | NVIDIA green |
| **ARGON** | Purple | Foxglove purple |
| **NEON** | Blue | Neon-sign blue |
| **LITHIUM** | Pink | Lithium-flame pink |
| **IRIDIUM** | All of them | The accent glides round the spectrum, one turn every 2 minutes, and the desktop glides with it |
| **Custom** | Any hue | Yours, saved under your own name |

**Super+T** is the next mode. What a switch reaches:

- **Hyprland:** borders, title bars, shadows, the bar and every panel, menu and notification.
- **Terminals:** Ghostty and kitty, the prompt, btop, Neovim, fastfetch, cava and Claude Code. Text that is already on screen changes too, because the shell's colours are palette slots and not fixed values.
- **Apps:** a GTK theme for each mode (built from Ubuntu's Yaru on your machine), folder icons in the nearest colour, and a mouse pointer redrawn with an accent edge.
- **Everything else:** the wallpaper, the lock screen, the keyboard lights.

The colours are not picked by hand. Each mode is a 12-step accent scale and a 12-step grey scale, generated in OKLCH from one anchor colour. The build scores all 49 colour pairs that the desktop draws (text on its background, borders on theirs) with APCA and WCAG 2, for every mode and for all 360 hues the slider can give. One failure stops the build. The scores are in [`palette/report.md`](palette/report.md), and the full style sheet is in [`docs/style/`](docs/style/).

## ◢ LIVE WALLPAPER

<p align="center">
  <img src="docs/images/lidar.webp" alt="The LiDAR wallpaper: a car drives through a city drawn as rings of laser returns, and the rings rise and fall with the music" width="100%">
</p>

**LiDAR** is the default. A car with a 64-beam laser scanner drives through a procedural city, and a shader traces all 115,200 rays every frame. Points are coloured by how strongly the surface reflects, so lane paint and crossings glow, window glass drops returns, and oncoming traffic passes. The music is in the road: each ring of returns rises with the spectrum at its compass position, so the rings become ridgelines that roll outward from the car, and a kick drum flashes out with the wave.

<table>
<tr>
<td width="50%"><img src="docs/images/highway.webp" alt="The Highway scene: the scanner on a motorway with traffic"><br><b>HIGHWAY</b><br>The same scanner at 30 to 48 m/s on a six-lane motorway. Trucks keep to the slow lane. The road runs through sound walls, woods, warehouses and a twin tunnel.</td>
<td width="50%"><img src="docs/images/powder.webp" alt="The Powder scene: a snowboarder rides down a slope under a low sun, with a tracking box round him"><br><b>POWDER</b><br>A snowboarder, tracked the way a robotics tool tracks an object. Loudness sets his speed. A hard kick sends him into the air, and a big one is a backflip.</td>
</tr>
<tr>
<td width="50%"><img src="docs/images/rain.webp" alt="The Rain scene: columns of falling glyphs"><br><b>RAIN</b><br>Code rain as a spectrum: bass at the left edge, treble at the right. A louder band falls faster, trails longer and fills with more streams.</td>
<td width="50%"><img src="docs/images/soundbar.webp" alt="The Soundbar scene: calm glyph rain with an equaliser of glyphs along the bottom"><br><b>SOUNDBAR</b><br>Calm rain, with an equaliser of glyphs that rises from the bottom edge. It is quick on the way up and slow on the way down.</td>
</tr>
</table>

Every scene is in the mode's colour and listens to what the computer plays, never to the microphone. The wallpaper runs at 60 frames a second while music plays and the charger is in, and at 30 or 15 otherwise. It stops when nobody can see it: behind a fullscreen window, on a locked or dark screen, and in performance mode. **Super+W** turns it on or off, and **Super+Shift+W** is the next scene.

## ◢ THE BAR

The bar is one row of plain readouts: `CPU 2%`, `TEMP 56°`, `BAT 100%`. Click one, or rest the pointer on it, and its panel drops below it. Move along the bar and the panel follows, changing size and place as it goes.

<p align="center">
  <img src="docs/images/bar.webp" alt="The pointer moves along the bar and the display, power, lighting and time panels drop under it one after the other" width="100%">
</p>

The panels are the settings. There is no separate settings app to open for any of this:

<p align="center">
  <img src="docs/images/panels.webp" alt="Five panels: sound, system, AI, time and keyboard lighting" width="100%">
</p>

| Panel | What it does |
|---|---|
| **Sound** | Now playing, volume for each output, input and app, and the choice of speakers or headphones |
| **Display** | Brightness, mode, the hue slider, wallpaper scene, screen effects (CRT, Bloom, Chromatic, Glitch) |
| **Network** · **Bluetooth** | Wi-Fi networks with a password field, pairing, each device's battery |
| **Power** | Battery, power profile, the dim, lock and sleep times, and lock, sleep, log out, restart, shut down |
| **System** | CPU, memory, disk, both graphics cards and the network, with history graphs |
| **Time** | A calendar with week numbers and a do-not-disturb switch |
| **Lighting** | The keyboard's light effects (see [Hardware](#-hardware)) |
| **AI** | The weekly limit of your Claude plan and the models in Ollama. Only shown if you use them. |
| **Media** | Rest the pointer on the song title: play, pause, skip, and a click goes to the window that plays it |

More that the bar does:

- **Workspace tabs show their windows.** Each tab has a small icon for each window. A terminal that runs Claude Code shows ✳ while it waits for you and ◐ while it works, from any workspace.
- **It only shows what your computer has.** A desktop PC gets no battery readout. A machine with one graphics card gets no DGPU readout.
- **It never runs off the screen.** When space runs out, the song title gives way first, then the tabs shrink step by step.
- **It comes forward over a game.** **Super+Z** brings the same bar in front of a fullscreen window, about 50 ms after the key, and puts it away again.

**Super+D** opens the system console. It shows the heat of each CPU core, memory, both graphics cards, the battery, the network and the song that is playing with a live spectrum. Every part is a button: click the CPU for the task manager, click the song to go to its window.

<p align="center">
  <img src="docs/images/console.webp" alt="The system console over a dimmed desktop: CPU, memory, graphics, Ollama, power, now playing with cover art and spectrum, audio, and the mode and wallpaper controls" width="88%">
</p>

## ◢ WINDOWS

Windows tile: they share the screen and never overlap. Drag one, by its title bar or with Super held, and an overlay shows where it can land.

<p align="center">
  <img src="docs/images/zones.webp" alt="A terminal is dragged over two other windows, which show the half it would take, then onto the layout strip under the bar, and it is dropped into a two-thirds column" width="100%">
</p>

- **Split and nest, like Foxglove's panels.** Hold a window over another one and the target shows the half it will give up (`LEFT ½`). Drop it there, and do it again inside the new half.
- **A layout strip under the bar.** Eight layouts: halves, ⅓ + ⅔, three columns, quarters, a centred column and more. Drop the window on a cell and the layout rearranges around it.
- **Edges and corners.** A side of the screen gives a half, a corner gives a quarter, the top fills the screen.
- **Resize where you grab.** Drag any edge, corner or gap between windows and only that edge moves. Double-click a gap and the windows share the space evenly.

Hyprland has no drag events and shows no layout tree. Digitalis finds a drag by watching the focused window 20 times a second (about 0.03 ms a look), and works the layout out from where the windows are.

**Super+Tab**, or three fingers up, opens the overview. The windows fly from their places into a grid, with every workspace as a live miniature below them.

<p align="center">
  <img src="docs/images/overview.webp" alt="The overview opens: three windows fly into a grid over the dimmed desktop, the pointer moves across them, and they fly back" width="100%">
</p>

Click a window to go to it. Drag it onto a workspace to move it there, or onto another window to swap the two. Type, and the search covers the windows of every workspace.

## ◢ MENUS

Every menu is the same card with the same keys: type to filter, arrows to move, **Enter** to choose, **Esc** to close. The menus stay loaded in the background, and a key press only writes one word to a pipe. So a menu is on screen a few milliseconds after its key, and nothing is started to show it.

<p align="center">
  <img src="docs/images/menus.webp" alt="The launcher with a search typed in, the power menu, the cheat sheet of every key, the Digitalis control menu and the emoji picker" width="100%">
</p>

| Key | Menu |
|---|---|
| **Super** | The launcher: apps, commands and open windows. `frfx` finds Firefox. |
| **Super+/** | Every keyboard shortcut, read live from Hyprland. Pick one and press Enter to run it. |
| **Super+Shift+T** | The Digitalis menu: mode, wallpaper, effects |
| **Super+M** | Options for the focused window |
| **Super+V** · **Super+.** | Clipboard history · emoji |
| **Super+Escape** | Power: lock, sleep, log out, restart, shut down |

The volume and brightness keys get the same care. Their card, a meter of 20 slanted segments, is drawn about 15 ms after a volume key and 7 ms after a brightness key.

## ◢ CAPTURE

Press **Print Screen**. The screen freezes, pixel for pixel, under a toolbar.

<p align="center">
  <img src="docs/images/capture.webp" alt="The capture tool: the frozen screen is dimmed, a selection is drawn with its size in pixels, and a toolbar offers selection, screen, window, and screenshot or video" width="88%">
</p>

Choose **Selection**, **Screen** or **Window** and press **Enter**. The picture goes to your Pictures folder and to the clipboard. Press **V** first to record a video, and **Print Screen** again to stop it. The bar shows a red dot and the time while a recording runs.

## ◢ BOOT TO LOCK

Most themes stop at the desktop. This one starts at the boot menu.

<p align="center">
  <img src="docs/images/boot.webp" alt="Four screens in one style, each a glass panel over the same orange code rain: the GRUB boot menu, the boot splash with a progress meter and a journal, the login screen and the lock screen" width="100%">
</p>

GRUB, the boot splash and the login screen are drawn from one picture: the first frame of the rain. The splash starts to move from the exact frame that GRUB shows, and the login screen carries on from there. A check rebuilds that frame from the splash's own files and compares it with the other two screens, pixel by pixel. The pictures above are Digitalis's own previews of these screens.

The lock screen (**Super+L**) is the login screen with the rain still falling, in the mode you are in. It is a real session lock: the compositor keeps the session locked even if the lock screen itself crashes, and a spare lock screen takes over. The administrator password prompt is a card in the same style.

After you log in, a start-up sequence checks the system, in the manner of NVIDIA's SDK Manager:

<p align="center">
  <img src="docs/images/startup.webp" alt="The start-up sequence: a system check lists the kernel, the display, both graphics cards, Ollama, memory, battery and theme, each marked OK, over the LiDAR wallpaper" width="72%">
</p>

The boot screens are optional. See [Install](#-install).

## ◢ TERMINAL

Digitalis styles Ghostty and kitty. Their background is glass: 60% graphite over a soft blur, so the wallpaper reads through behind the text. The prompt is made of slanted segments. btop, Neovim, fastfetch, cava and Claude Code each get the mode's colours, and syntax colours come from the accent and grey scales, so no mode ever shows another mode's hue.

Both use Terminator's keys: **Ctrl+Shift+E** splits side by side, **Ctrl+Shift+O** splits top and bottom, **Alt+arrows** move between splits. **Super+`** drops a terminal down from the top of the screen.

## ◢ HARDWARE

- **Keyboard lighting.** No Linux tool supports MSI's 26-zone MysticLight keyboard (USB `0db0:1605`), so Digitalis has its own driver. The zone map was measured by lighting each zone and filming it. Effects are layers that you combine: a background (flow, solid, breathe, rainbow, CPU heat) and, on top, a wave, the music, or a ripple from each key you press. The ripple never reads what you type: it is told only which patch of the keyboard was hit. The driver never writes to the keyboard's memory, so nothing it does is permanent. Experimental. The protocol and the measurements are in [`docs/keyboard/`](docs/keyboard/).
- **The discrete GPU sleeps.** On a laptop with two graphics cards, the desktop runs on the built-in one and the other stays powered off until a game or an app asks for it. Even the bar is careful: it reads the card's state without waking it. Most games find the card by themselves. For another app, type `prime-run` before its name.
- **Performance mode.** **Super+Shift+G** removes blur, shadows, animations and effects, and pauses the wallpaper. Games that use GameMode switch it on by themselves, and everything comes back when the game exits.
- **Nothing is written for one machine.** Digitalis finds your graphics cards, sensors, backlight, battery and keyboard layout when it starts. The optional parts (Claude Code, Ollama, the MSI keyboard, Steam) show up only when they are present.

## ◢ HOW IT IS BUILT

- **About 33,000 lines of Python and a few shaders.** Nothing to compile when you install, and `git pull` is the update.
- **One palette, 38 templates.** `digitalis theme` renders every app's config from the same tokens. All of them are rendered before any is written, so a broken template leaves the desktop as it was. To theme another app, add a template and one line to `templates/manifest.toml`.
- **Parts that are already there.** The menus, the panels, the console, the overview and the capture tool stay loaded, so they open within a frame or two. The console reads and draws nothing while it is hidden.
- **Stock Hyprland.** The version Ubuntu ships, driven through its public interfaces. Where Hyprland 0.53 falls short, the reference says how Digitalis works round it.
- **Checks before every commit.** [`tools/check.sh`](tools/check.sh) runs the linter, the shell linter, the contrast checks and Hyprland's own config check.

How each part works, and why, is in [docs/reference.md](docs/reference.md).

## ◢ REQUIREMENTS

| | |
|---|---|
| **System** | Ubuntu 26.04 LTS on a 64-bit PC |
| **Hyprland** | Version 0.53. The installer installs it from Ubuntu. Newer versions use a different settings format and do not work yet. |
| **Graphics** | Any |

## ◢ INSTALL

Open a terminal (press Ctrl+Alt+T) and run these commands. If `git` is missing, run `sudo apt install git` first.

```sh
git clone https://github.com/ctitus1/digitalis ~/digitalis
~/digitalis/install/install.sh --dry-run
~/digitalis/install/install.sh
```

1. The first command downloads Digitalis.
2. The second shows what the installer will do, and changes nothing.
3. The third installs Digitalis. It asks for your password one time.

Then log out. On the login screen, click the gear icon, choose **Hyprland** and log in.

Digitalis does not replace GNOME, Ubuntu's normal desktop. You can choose it again at the login screen at any time. The installer keeps a copy of each settings file that it replaces. It also sets the dark style, the fonts, the icons and the pointer for GNOME, because GNOME and Digitalis share these settings.

- **Boot and login screens:** run `~/digitalis/install/install.sh --with-boot` instead of the third command.
- **Title bars** with close, maximize and float buttons: run `~/digitalis/install/plugins.sh` from a terminal in Digitalis.
- **Keyboard lighting:** run `~/digitalis/install/keyboard.sh` once to give your user access to the lights.

Keep the `~/digitalis` folder: Digitalis runs from it. To update, run `cd ~/digitalis && git pull`.

## ◢ UNINSTALL

```sh
~/digitalis/install/uninstall.sh --dry-run
~/digitalis/install/uninstall.sh
```

The first command shows what the uninstaller will remove. The second removes Digitalis and puts your old settings back. It asks before it removes the boot and login screen styles. It does not remove the apps that the installer added, Hyprland included. Then log out and choose **Ubuntu** on the login screen.

## ◢ KEYS

Super is the key with the Windows logo. **Super+/** lists every shortcut.

| Keys | Action |
|---|---|
| **Super** · **Super+Space** | Launcher |
| **Super+Return** · **Super+`** | Terminal · drop-down terminal |
| **Super+E** · **Super+B** | Files · web browser |
| **Super+Q** | Close the window |
| **Super+arrows** · **Alt+Tab** | Move between windows |
| **Super+Shift+arrows** | Put the window in that half. Press again to fill the screen. |
| **Super+1…0** · **Super+Shift+1…0** | Go to a workspace · move the window there |
| **Super+Tab** | Overview |
| **Super+T** · **Super+Shift+T** | Next mode · Digitalis menu |
| **Super+W** · **Super+Shift+W** | Wallpaper on or off · next scene |
| **Super+D** | System console |
| **Super+X** | Next screen effect |
| **Super+Shift+G** | Performance mode |
| **Super+L** · **Super+Escape** | Lock · power menu |
| **Print Screen** | Screenshot or recording |

## ◢ YOUR OWN SETTINGS

Put your own settings in these files. Digitalis never changes them. (`~` is your home folder.)

| File | For |
|---|---|
| `~/.config/hypr/local.conf` | Hyprland: screens, keyboard, keys and window rules |
| `~/.config/ghostty/local` | Ghostty |
| `~/.config/kitty/kitty.local.conf` | kitty |
| `~/.zshrc.local` | zsh |

## ◢ HELP

- **A key does nothing:** a menu or panel may still hold the keyboard. Press **Super+Ctrl+Escape** to release it.
- **Logs:** each part writes a log to `/run/user/$UID/digitalis/`.
- **Status:** run `digitalis status`. Run `digitalis help` for every command.

## ◢ LICENCE

GPL-3.0-or-later. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
