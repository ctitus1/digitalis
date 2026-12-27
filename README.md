<p align="center">
  <img src="docs/images/banner.png" alt="Digitalis, a Hyprland desktop for Ubuntu 26.04" width="880">
</p>

**A Hyprland desktop for Ubuntu 26.04, with live wallpapers and one accent colour across the desktop.**

Digitalis sets up Hyprland with a bar, menus, a window overview, a lock screen and themes for the apps you already use. It installs beside GNOME, and
you choose between the two when you log in.

[Install](#-install) · [Requirements](#-requirements) · [Your first day](docs/start/first-day.md) · [All features](docs/start/features.md) ·
[Docs](docs/README.md) · [v0.4.0](CHANGELOG.md)

<p align="center">
  <a href="https://github.com/ctitus1/digitalis/releases/download/v0.2.1/digitalis-film-1080p.mp4"><img src="docs/images/film.webp" alt="Watch the film: a laptop with an orange keyboard, its own wireframe turning on the screen" width="100%"></a>
</p>

## ◢ ONE COLOUR

<p align="center">
  <img src="docs/images/modes.avif" alt="The bar, window borders, wallpaper, Neovim, btop and the text already printed in a terminal turn from orange to green, violet, blue, pink and back" width="100%">
</p>

**Super+T** goes to the next mode: the bar, window borders, wallpaper, icons, terminals, Neovim and btop take its colour. Text already in the terminal
changes too, unless a program printed it in a fixed 24-bit colour.

There are <!--n:modes-->6<!--/n--> built-in modes: <!--n:mode_colours-->SODIUM is orange, RADIUM green, ARGON purple, NEON blue and LITHIUM pink<!--/n-->. IRIDIUM cycles through the whole spectrum every 2 minutes.
You can [mix your own](docs/guides/colour.md#mix-a-colour-of-your-own) from an accent and a background.

<p align="center">
  <img src="docs/images/hue.avif" alt="The pointer drags a hue slider in the DISPLAY panel. The bar, an editor and a terminal take each colour it passes" width="100%">
</p>

For any other colour, hover over the mode's name at the right end of the bar to open the **DISPLAY** panel. Click **CUSTOM** and drag the hue
slider. If you save the colour under a name, **Super+T** includes it. Text stays readable at all 360 hues: each one passes
[the same contrast checks](palette/report.md).

GNOME's own apps accept only ten accent colours, so Files and Text Editor use the nearest one.

## ◢ LIVE WALLPAPERS

<p align="center">
  <img src="docs/images/rain.avif" alt="Columns of orange characters fall down the screen. The busiest part moves from left to right and back as the music climbs and falls" width="100%">
</p>

This is Rain · Spectrum, the default wallpaper. It follows the sound your computer is playing, with bass on the left and treble on the right. The
louder the sound, the faster and denser the rain. It never uses the microphone.

There are <!--n:scenes-->9<!--/n--> scenes, and all of them move with music. **Super+Shift+W** switches to the next one.
The city and the highway come in two versions. **LiDAR** shows only what a car's laser scanner would see, and **Sound** shows the whole street.

<table>
<tr>
<td width="50%"><img src="docs/images/lidar.avif" alt="A street of laser points seen from behind a car. The points jump with the music, and buildings and traffic show only where the laser reaches them"><br><b>LiDAR · City</b></td>
<td width="50%"><img src="docs/images/sound-city.avif" alt="The same street in full, with houses, lamps and traffic. The music rolls away from the car as lines across the road"><br><b>Sound · City</b></td>
</tr>
<tr>
<td><img src="docs/images/highway.avif" alt="A highway at night in laser points, with other cars and hills on both sides"><br><b>LiDAR · Highway</b></td>
<td><img src="docs/images/sound-highway.avif" alt="The same highway in full: a tunnel between dotted hills, tail lights that leave trails, and the music as lines across the road"><br><b>Sound · Highway</b></td>
</tr>
<tr>
<td><img src="docs/images/field.avif" alt="Dotted field lines bend round a small planet, and particles stream past it"><br><b>Field · Solar Wind</b></td>
<td><img src="docs/images/signal.avif" alt="Light runs along the wires of a circuit board, past a chip"><br><b>Circuit · Signal</b></td>
</tr>
<tr>
<td><img src="docs/images/descent.avif" alt="A snowboarder rides down a mountain drawn in contour lines"><br><b>LiDAR · Descent</b></td>
<td><img src="docs/images/soundbar.avif" alt="The bars of an equaliser, built from characters, stand in the falling rain"><br><b>Rain · Equaliser</b></td>
</tr>
</table>

### Your own videos and 3D models

<p align="center">
  <img src="docs/images/carry.avif" alt="A video is dragged out of Files, through the overview to workspace 2, and dropped on the wallpaper manager. The desktop becomes that video, then an effect draws its outlines" width="100%">
</p>

**Super+Alt+W** opens the wallpaper manager. Drop a video or a 3D model on it and it becomes your wallpaper as soon as it's ready. Then pick an effect
and adjust its sliders. If the file is on another workspace, drag it out of Files, press **Super+Tab**, and rest on the workspace you want: you go there
with the file still in hand.

<p align="center">
  <img src="docs/images/effects.avif" alt="Nine moving pictures: one video of sea nettles drawn in six effects, among them falling characters, cells and contour lines, and a teapot in three" width="100%">
</p>

The picture above shows one video in six effects and one model in three. Digitalis has <!--n:effects-->54<!--/n-->
[effects and layers](docs/reference/effects.md), and most of them can move with music. You can add up to four layers on top of an effect, such as film
grain or a HUD frame. You can also [write your own](docs/guides/write-an-effect.md) in GLSL.

Wallpapers run at 60 frames a second, or 30 on battery. Behind a fullscreen game they drop to 2,
and they stop while the screen is locked.

## ◢ WINDOWS AND WORKSPACES

<p align="center">
  <img src="docs/images/zones.avif" alt="A window is dragged over another, half of which lights up and makes room for it. Then it's dropped on the layout strip under the bar" width="100%">
</p>

Windows tile themselves, and you can rearrange them with the mouse. Hold **Super** and drag one window onto another. The half it will take
lights up before you let go. To fill a half, third or quarter of the screen, drop the window on **LAYOUTS**, the strip that appears under the bar.

<p align="center">
  <img src="docs/images/workspaces.avif" alt="A window is moved to workspace 2. The overview opens, the window is dragged back to workspace 1, and a terminal slides over the work and away again" width="100%">
</p>

**Super+Alt+2** moves a window to workspace 2 and takes you there. **Super+Tab** opens the overview, where you can drag windows to another workspace,
to another screen or to the scratchpad, or type to search them all. **Super+S** shows and hides the scratchpad, for windows you want within reach on
every workspace.

## ◢ THE LAUNCHER

<p align="center">
  <img src="docs/images/launcher.avif" alt="In the launcher, “15% of 80” gives 12, “how do i take a screenshot” lists the shortcuts for it, and “circuit” changes the wallpaper" width="100%">
</p>

Tap **Super** and type. Besides apps, the launcher finds files, settings, wallpapers and every shortcut, and it works out sums. You can ask in your own
words: `how do I take a screenshot` lists the keys for it. **Enter** does what the row says.

## ◢ THE BAR

<p align="center">
  <img src="docs/images/bar.avif" alt="While a sentence is being typed, the pointer turns the sound down in a panel under the bar, then moves along and the panel changes with it" width="100%">
</p>

Hover over a reading to open its panel, and move along the bar to switch between panels. The keyboard stays with the window you're typing in, so you
can turn the sound down without losing your place.

<p align="center">
  <img src="docs/images/panels.webp" alt="Four panels: Bluetooth devices, power profile and lock times, sound with a slider for each app, and Wi-Fi networks" width="80%">
</p>

The <!--n:panels-->11<!--/n--> [panels](docs/reference/panels.md#the-panels) hold the everyday settings: sound for each app, Wi-Fi, Bluetooth, power,
brightness, night light, mode, wallpaper, screens and keyboard lighting. **Super+Z** shows the bar over a fullscreen game.

If you use Claude Code, the bar can show how much of your weekly limit you have used, and a workspace's tab shows when Claude is waiting for you.

## ◢ FROM BOOT TO LOCK

<p align="center">
  <img src="docs/images/boot.avif" alt="Code rain behind the boot menu, the boot splash and the login screen in orange, then the lock screen in blue" width="100%">
</p>

The rain also runs behind the boot splash, the login screen and the lock screen. In the boot menu it stands still, because GRUB can't animate. The lock
screen uses your current colour. The others use the colour you choose when you install them, SODIUM unless you say otherwise.

You [install the boot and login screens separately](docs/guides/boot-screens.md), because if something goes wrong at start-up, you have to repair it
from a text console. They need GRUB, Plymouth and GDM, which Ubuntu uses by default.

<a id="-keyboard-lights"></a>

## ◢ KEYBOARD LIGHTING

<p align="center">
  <img src="docs/images/keyboard.avif" alt="Drawing of a keyboard in orange. Light climbs from the bottom row with the music, and rings spread from the keys that are typed" width="100%">
</p>

On MSI laptops with a 26-zone keyboard (USB `0db0:1605`), Digitalis can also light the keys. The lighting has its own panel,
**KEYBOARD LIGHTING**, which opens from **KBD** on the bar. Pick a background, such as **FLOW** or **RAINBOW**, and add **WAVE**, **MUSIC** or **KEYS**
on top. **KEYS** sends out a ripple from every key you press. Every layer uses the mode's colour except **RAINBOW**.

This feature is experimental and [off until you set it up](docs/guides/keyboard-lights.md). Other keyboards aren't supported. Digitalis never writes to
the keyboard's flash memory. The picture is a drawing that uses the colours the driver sends.

## ◢ ALSO

<table>
<tr>
<td width="50%"><img src="docs/images/screens.webp" alt="The Screens window: a laptop's screen, a wide one beside it and one that stands on end, with the settings of the wide one below"><br>The screen icon on the bar opens <b>Screens</b>. Drag your screens into place, and set the scale and rotation of each.</td>
<td width="50%"><img src="docs/images/capture.webp" alt="A frozen screen with an area selected. A line in it is boxed, an arrow points there from the words “now 2.1 m”, and a password is blacked out"><br><b>Print Screen</b> takes screenshots, with arrows, words and black bars, and records the screen.</td>
</tr>
<tr>
<td><img src="docs/images/clipboard.webp" alt="The clipboard history: one entry kept at the top, then copied text and pictures"><br><b>Super+V</b> pastes what you copied earlier, text or pictures. Pin what you need often.</td>
<td><img src="docs/images/console.webp" alt="The system console: processor load by core, and the song with its spectrum"><br><b>Super+D</b> shows processor, memory, graphics and sound.</td>
</tr>
</table>

**Super+/** searches every shortcut, and **Enter** runs the one you pick. [All features](docs/start/features.md), one line each, with their keys.

## ◢ REQUIREMENTS

- **System:** Ubuntu <!--n:ubuntu-->26.04<!--/n--> on a 64-bit PC, with Ubuntu's own Hyprland <!--n:hyprland-->0.53<!--/n--> package. Newer versions of
  Hyprland change things that Digitalis depends on.
- **Graphics:** Any graphics card. On a laptop with a second one from NVIDIA, Steam games run on that card, and it can sleep the rest of the time.
- **Keyboard lighting:** An MSI laptop with the 26-zone keyboard above. Everything else works with any keyboard.
- **Optional:** Steam, Ollama and Claude Code. If you don't have them, their readings and menus don't appear.

## ◢ INSTALL

This gets Git, which a new Ubuntu doesn't have, downloads Digitalis, and lists every change the installer would make, without making any.

```sh
sudo apt install git
git clone https://github.com/ctitus1/digitalis ~/digitalis
~/digitalis/install/install.sh --dry-run
```

If you're happy with the list, run the installer. Don't use `sudo`: the script asks for your password when it needs it.

```sh
~/digitalis/install/install.sh
```

Then log out, click your name, pick **Hyprland** from the gear menu and log in. Tap **Super** to open an app, and press **Super+/** for the shortcuts. To
go back to GNOME, log out and pick **Ubuntu**.

Good to know before you install:

- **The desktop runs from `~/digitalis`.** Leave the folder where it is.
- **GNOME will look different too.** It shares the dark style, accent, fonts, icons, pointer and title bar buttons with Digitalis.
- **Any of your files that are in the way are renamed** to `NAME.pre-digitalis`.
- **Some services no longer start by themselves, for every account**: hypridle, Waybar, mako, hyprpolkitagent and Ghostty. Digitalis starts the ones it
  needs.
- **Steam's launch options are edited** if you have both NVIDIA and integrated graphics. You can
  [see the changes first, or leave a game out](docs/guides/games.md#keep-a-game-off-the-nvidia-card).

[Everything it changes](docs/start/what-it-changes.md) · [Optional parts](docs/start/install.md#add-the-optional-parts) ·
[Updating](docs/start/install.md#update)

<a id="-uninstall"></a>

### Remove it

Log out, log in to **Ubuntu**, and run the uninstaller. It has a dry run too.

```sh
~/digitalis/install/uninstall.sh --dry-run
~/digitalis/install/uninstall.sh
```

It removes the links and themes, puts your renamed files back and restores the GNOME settings you haven't changed since. The packages stay
installed, and it prints the command to remove them. [What it removes and what it keeps](docs/start/undo.md)

<a id="-keys"></a><a id="-help"></a>

## ◢ DOCUMENTATION

- [Your first day](docs/start/first-day.md): six things to try, and how to undo each.
- [Guides and reference](docs/README.md). After installing, `digitalis docs` opens them offline, with a search.
- [Shortcuts](docs/reference/keys.md), and [how to change them](docs/guides/shortcuts-and-input.md).
- [Troubleshooting](docs/guides/troubleshooting.md). `digitalis doctor` checks the running desktop and names the command that repairs what it finds.
- [Changing the code](docs/develop/README.md), and [notes for coding agents](AGENTS.md).
- [Report a problem](https://github.com/ctitus1/digitalis/issues) with the steps to reproduce it and the output of
  `git -C ~/digitalis rev-parse --short HEAD`. Remove private details from logs first.

## ◢ LICENCE

GPL-3.0-or-later: [LICENSE](LICENSE). Fonts and themes by others: [THIRD_PARTY.md](THIRD_PARTY.md).
