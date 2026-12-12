<p align="center">
  <img src="docs/images/banner.png" alt="Digitalis" width="880">
</p>

<p align="center">
  <b>UBUNTU 26.04</b> &nbsp;·&nbsp; <b>HYPRLAND 0.53</b> &nbsp;·&nbsp; <b>GPL-3.0</b> &nbsp;·&nbsp; <b>v0.1.0</b>
</p>

Digitalis is a desktop for Ubuntu 26.04. It uses Hyprland, which puts windows side by side instead of on top of each other. Its look comes from NVIDIA's developer tools and the Foxglove robotics app. Think graphite panels, 1-pixel borders, tabs cut at 20°, and one accent colour at a time.

Digitalis replaces the look and the daily tools of the desktop. It keeps GNOME (Ubuntu's normal desktop) installed, so you can choose GNOME again at the login screen at any time. It does not delete your files.

<p align="center">
  <img src="docs/images/desktop.jpg" alt="The desktop: the bar, three tiled terminals and the LiDAR wallpaper, in SODIUM" width="880">
</p>

**[Modes](#-modes)** · **[Wallpaper](#-live-wallpaper)** · **[Bar](#-the-bar)** · **[Menus](#-menus)** · **[Windows](#-windows)** · **[Capture](#-screenshots-and-recording)** · **[Lock](#-lock-screen)** · **[Terminal](#-terminal)** · **[Install](#-install)** · **[Keys](#-keys)**

## ◢ MODES

A mode is one accent colour for the whole desktop. Each one is named for an element that is known by the colour of its light, and Digitalis never shows two of them at once. When you change the mode, every part of the desktop changes with it. This includes the bar, the windows, the wallpaper, the terminals, the apps, the icons and the mouse pointer.

<p align="center">
  <img src="docs/images/modes.jpg" alt="The same desktop in SODIUM, RADIUM, ARGON, NEON and LITHIUM" width="880">
</p>

| Mode | Accent | |
|---|---|---|
| **SODIUM** | Orange | The default |
| **RADIUM** | Green | NVIDIA green |
| **ARGON** | Purple | Foxglove purple |
| **NEON** | Blue | Neon-sign blue |
| **LITHIUM** | Pink | Lithium-flame pink |
| **IRIDIUM** | Every colour | The accent moves slowly through the spectrum, one full turn every 2 minutes |
| **Custom** | Any colour | Choose a hue with a slider. Save it as a mode with its own name. |

Press **Super+T** for the next mode. (Super is the key with the Windows logo.) Every mode passes two standard text-contrast tests, at every hue, so text stays easy to read in all of them.

## ◢ LIVE WALLPAPER

The wallpaper is an animation that moves with your music, in the mode's colour.

<p align="center">
  <img src="docs/images/scenes.jpg" alt="The five wallpaper scenes" width="880">
</p>

| Scene | What it shows |
|---|---|
| **LiDAR** | A car with a laser scanner drives through a city. The scanner draws the streets as points of light: 115,200 laser rays a frame, traced on the graphics card. |
| **Highway** | The same scanner on a six-lane motorway, with traffic, tunnels and bridges. |
| **Rain** | Falling code, as in the film *The Matrix*. Loud sounds make it fall faster and brighter. Bass is at the left, treble at the right. |
| **Soundbar** | Calm code rain with bars along the bottom that jump with the sound. |
| **Powder** | A snowboarder rides down a mountain. The music sets his speed, and a strong beat sends him into the air. |

Press **Super+W** to show or hide the wallpaper, and **Super+Shift+W** for the next scene. The wallpaper listens to the sound that your computer plays, not to the microphone. It stops when nobody can see it: under a window that fills the screen, while the screen is locked or off, and in performance mode. On battery, it runs slower to save power.

## ◢ THE BAR

The bar is the strip at the top of the screen.

- **Left:** the workspaces. A workspace is a separate set of windows, and each one shows a small icon for each of its windows. Press Super+1 to Super+0 to go to one. Next to them: the song that is playing, with play and skip buttons.
- **Right:** short readouts, for example `CPU 6%` or `BAT 80%`. Colour only ever means state: dim when off, yellow or red when something needs attention.

Click a readout, or rest the pointer on it, and a panel drops below it. Move along the bar and the panel follows. The panels let you control the computer without a separate settings app:

<p align="center">
  <img src="docs/images/panels.png" alt="The display, power and time panels, and the Digitalis menu" width="880">
</p>

| Panel | What you can do |
|---|---|
| **Sound** | Volume for each output, input and app. Choose the speakers or headphones. |
| **Display** | Brightness, mode, wallpaper scene and screen effects (CRT, Bloom, Chromatic, Glitch). |
| **Network** | Wi-Fi on or off, and connect to a network. |
| **Bluetooth** | Pair, connect and see the battery of each device. |
| **Power** | Battery, power profile (saver, balanced or performance), how long until the screen dims, locks or sleeps, and lock, sleep, log out, restart or shut down. |
| **Time** | A calendar with week numbers, and a do-not-disturb switch for notifications. |
| **System** | CPU, memory, disk, graphics card and network use, with short history graphs. |
| **Lighting** | Effects for the keyboard lights (MSI laptops only). |
| **AI** | The usage limits of your Claude plan (Anthropic's AI assistant) and AI models that run on your computer. It shows only if you use them. |

The bar shows only readouts for parts your computer has. A desktop computer, for example, has no battery readout. When a game or film fills the screen, the bar steps behind it. Press **Super+Z** to bring it in front, and **Super+Z** again to put it away.

Press **Super+D** for the system console. It shows each CPU core, memory, the graphics cards, the battery, the network, the song that is playing and the sound output. Click a part to open the app for it, for example the task manager.

## ◢ MENUS

Every menu is the same panel, with the same keys. They always run in the background, so a menu is on screen a few milliseconds after its key.

<p align="center">
  <img src="docs/images/menus.png" alt="The cheat sheet, the emoji picker, the power menu and the lighting panel" width="880">
</p>

| Key | Menu |
|---|---|
| **Super** | The launcher: apps, commands and open windows. Type to search. |
| **Super+M** | Options for the current window |
| **Super+Shift+T** | The Digitalis menu: mode, wallpaper, effects and more |
| **Super+Escape** | Power: lock, sleep, log out, restart, shut down |
| **Super+V** | Clipboard history |
| **Super+.** | Emoji |
| **Super+/** | Every keyboard shortcut. Pick one and press Enter to use it. |

In every menu, you type to filter, use the arrow keys to move, press **Enter** to choose and press **Esc** to close.

## ◢ WINDOWS

Windows tile: they share the screen and do not overlap. A window can also float above the others.

- **Move between windows:** Super+arrow keys, or **Alt+Tab**.
- **Put a window in one half of the screen:** Super+Shift+arrow key. Press it again to fill the screen.
- **Close a window:** Super+Q or Alt+F4.
- **Move a window to another workspace:** Super+Shift+1 to Super+Shift+0.
- **Resize:** drag any edge, corner or gap between windows. Only the edge that you drag moves.
- **Even out:** double-click the gap between two windows, or press Super+=, and the tiled windows share the space equally.
- **Drag zones:** hold Super and drag a window, or drag its title bar. An overlay shows where it can land: a half, a quarter, or a layout from a strip just below the bar. Drop it on another window to split that window, as in Foxglove.
- **Title bars:** optional, with close, maximize and float buttons. To add them, run `~/digitalis/install/plugins.sh` from a terminal in Digitalis.

Press **Super+Tab**, or swipe up with three fingers, for the overview. It shows the windows of this workspace and every workspace below them. Click a window to go to it, drag a window to another workspace, or type to search every window.

<p align="center">
  <img src="docs/images/overview.jpg" alt="The overview: this workspace's windows, every workspace below" width="880">
</p>

## ◢ SCREENSHOTS AND RECORDING

Press **Print Screen** (PrtSc). The screen freezes and a toolbar opens.

1. Choose **Selection**, **Screen** or **Window**.
2. Press **Enter** to take the screenshot. It goes to your Pictures folder and to the clipboard.
3. To record a video instead, press **V** before step 2. Press **Print Screen** again to stop.

Videos go to your Videos folder. The bar shows a red dot and the time while a recording runs.

## ◢ LOCK SCREEN

Press **Super+L** to lock the screen. The lock screen shows code rain behind a glass panel, in the mode's colour. When an app asks for your administrator password, a panel in the same style asks for it.

Digitalis can also style the screens that you see when the computer starts: the start menu (GRUB), the loading screen and the login screen. All three start from the same frame of rain, so they follow on from each other as one picture. This is optional (see [Install](#-install)).

## ◢ TERMINAL

Digitalis installs and styles two terminal apps, Ghostty and kitty. Their background is glass: the wallpaper shows behind the text. Ctrl+Shift+C copies and Ctrl+Shift+V pastes. Ctrl+Shift+E splits the terminal side by side, and Ctrl+Shift+O splits it top and bottom.

The terminals start your usual shell. If you use zsh (run `chsh -s /usr/bin/zsh` to switch to it), you also get a prompt (the line where you type) made of slanted segments. Terminal programs such as btop, Neovim and Claude Code get the mode's colours too. When you change the mode, text that is already in the terminal changes colour.

## ◢ AND THE REST

- **Apps, icons and pointer:** apps made with GTK (most Ubuntu apps) use the mode's colours. Folder icons and the mouse pointer take the accent too. The fonts are Inter for menus and text, and JetBrains Mono for terminals and code.
- **Notifications and keys:** notifications are cards in the same style. The volume, brightness, microphone and Caps Lock keys show a small card. For volume and brightness, it holds a meter of 20 slanted segments.
- **Performance mode:** press **Super+Shift+G** before you play a game. It removes blur, shadows, animations and effects, and stops the wallpaper. Games that use GameMode (for example through a Steam launch option) start it automatically. Everything comes back when the game stops.
- **Power:** on battery, the screen dims, locks and turns off after the times that you choose in the Power panel, and then the computer sleeps. Plugged in, a laptop stays awake and does not lock by itself. Press Super+L to lock it. You get a warning at 20%, 10% and 5% battery. The power key opens the power menu and does not switch the computer off at once.
- **Graphics cards:** on a laptop with built-in graphics and a separate card (for example NVIDIA), the desktop uses the built-in graphics. The separate card sleeps until a game or an app needs it, which saves battery. Most games use it automatically. For another app, type `prime-run` before its name, for example `prime-run blender`.
- **Keyboard lighting** (experimental, MSI laptops with a MysticLight keyboard): choose a background effect, from flow, solid, breathe, rainbow and CPU heat. On top, add a wave, the music, or a ripple from each key that you press. Run `~/digitalis/install/keyboard.sh` once to give your user access. Digitalis never changes the keyboard's saved settings, so the effects stop when the computer powers off.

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

The installer keeps a copy of each of your settings files that it replaces. It also sets the dark style, the fonts, the icons and the pointer for GNOME, because GNOME and Digitalis share these settings. To also style the start and login screens, run `~/digitalis/install/install.sh --with-boot` instead of the third command.

Keep the `~/digitalis` folder: Digitalis runs from it. To update, run `cd ~/digitalis && git pull`.

## ◢ UNINSTALL

```sh
~/digitalis/install/uninstall.sh --dry-run
~/digitalis/install/uninstall.sh
```

The first command shows what the uninstaller will remove. The second removes Digitalis and puts your old settings back. It asks before it removes the start and login screen styles. It does not remove the apps that the installer added, Hyprland included. Then log out and choose **Ubuntu** on the login screen.

## ◢ KEYS

| Keys | Action |
|---|---|
| **Super** · **Super+Space** | Launcher |
| **Super+Return** | Terminal |
| **Super+E** · **Super+B** | Files · web browser |
| **Super+Q** | Close the window |
| **Super+1…0** · **Super+Shift+1…0** | Go to a workspace · move the window there |
| **Super+Tab** | Overview |
| **Super+T** · **Super+Shift+T** | Next mode · Digitalis menu |
| **Super+W** · **Super+Shift+W** | Wallpaper on or off · next scene |
| **Super+D** | System console |
| **Super+L** · **Super+Escape** | Lock · power menu |
| **Print Screen** | Screenshot or recording |
| **Super+/** | Every shortcut |

## ◢ YOUR OWN SETTINGS

Put your own settings in these files. Digitalis never changes them. (`~` is your home folder. To see folders whose names start with a dot, press Ctrl+H in Files.)

| File | For |
|---|---|
| `~/.config/hypr/local.conf` | Hyprland: screens, keyboard, keys and window rules |
| `~/.config/ghostty/local` | Ghostty |
| `~/.config/kitty/kitty.local.conf` | kitty |
| `~/.zshrc.local` | zsh |

For developers: to give another app the mode's colours, add a template to `templates/` and a line to `templates/manifest.toml`.

## ◢ HELP

- **A key does nothing:** a menu or panel may still catch your key presses. Press **Super+Ctrl+Escape** to release the keyboard.
- **Logs:** each part writes a log to `/run/user/$UID/digitalis/`.
- **Status:** run `digitalis status`.

The full reference, with all details and commands, is in [docs/reference.md](docs/reference.md).

## ◢ LICENCE

GPL-3.0-or-later. See [LICENSE](LICENSE) and [THIRD_PARTY.md](THIRD_PARTY.md).
