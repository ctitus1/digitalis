# Changelog

All notable changes to Digitalis. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.3.1] - 2026-12-26

**Updating from 0.3.0**

Run `digitalis update`. In GNOME that puts the buttons right at once, and in Hyprland when you log out.

### Security

- A window's title could run a command when you closed the window with `Super+Q`. An app that is shut in, as a Flatpak is, could get out that way.

### Fixed

- GNOME's windows keep their minimise and maximise buttons. The installer took them away, `install/plugins.sh` the close button too, and the uninstaller
  didn't put them all back. If you've uninstalled Digitalis already, this does: `gsettings reset org.gnome.desktop.wm.preferences button-layout`

## [0.3.0] - 2026-12-24

**Updating from 0.2.1**

Run `git pull` in your Digitalis folder and then `install/install.sh`. It asks for your password. Log out and back in to start the updated desktop. From
then on, `digitalis update` does all of that. If your `local.conf` unbinds a digit or the drop-down's key, see **Changed** and **Fixed** below.

Digitalis was installed on new Ubuntu computers, in virtual machines, and most of this comes from there.

### Added

- `digitalis update` gets the newest version, installs it, and says what is new and whether to log out. `--check` only looks. Your own edits are merged
  in, and a branch keeps them as they were.
- A colour theme of your own can have a background of its own: `digitalis theme save lagoon 182 --ground 250`, with `--strength` for how much of it.
- Your own wallpaper can be one GLSL file, with a tile, sliders, layers and a place in playlists: `//! role scene`. `digitalis wall check` names a mistake
  in it by file and line, and `digitalis wall bench` says how heavy it is.
- Colour any app from your own files: a template and an entry in `~/.config/digitalis/templates`. A copy of a built-in template there replaces it.
- Choose where notifications appear and how long they stay, in `~/.config/mako/local`.
- Give the bar's clock seconds or another format, add readings of your own, and move or hide the bar's parts, in `~/.config/digitalis/bar.local.json`.
  `only` there names the parts to keep, and hides the rest.
- Rows of your own in the Power menu, with a question first and a clean end of the session. The guide has "Restart into Windows", which
  `digitalis session end reboot --into Windows` does by the system's name.
- Skills for coding agents, in `.agents/skills`: make a wish come true in your own files, change the code, make a wallpaper, and find a fault.
- `tools/dev try` tries your own shortcuts and files in a session of its own, and says what each key did, which line can't be read and which key does two
  things. `tools/dev box` runs any command or script there.
- `tools/dev shot` also takes a panel under the pointer, the bar at several widths, notifications, and a scene at several moments and in
  several modes on one sheet.
- `Super+Shift+E` opens emoji and `Super+Ctrl+E` evens out the tiles, for keyboards where `.` or `=` needs Shift.
- `Super+F1` opens the cheat sheet too. On a German keyboard, among others, `Super+/` never comes.
- `tools/check --vm` installs Digitalis on a new Ubuntu in a virtual machine and tries it, from the installer to the uninstaller.

### Changed

- `Super+1` to `Super+0` are bound by their place on the keyboard. If your `local.conf` has `unbind = SUPER, 1`, write `SUPER, code:10`, and so on to
  `code:19` for `0`. `digitalis doctor` names each line.
- The cheat sheet shows only the keys that your keyboard can type.
- The system console offers the modes you've saved.
- If a command before a restart fails, the notification says why in its own words.
- `digitalis doctor` names a key that is bound twice and the line that is missing, mistakes in your own files, and files of Digitalis that you've edited.
- `digitalis wall` refuses a setting it can't read and names what it takes. It was silently reset.
- The installer shows one line of progress in place of a thousand lines of apt's. Those go to `~/.local/state/digitalis/install.log`.
- `tools/check` is quick after an edit, `--changed` adds the long tests for what you changed, and `--full` runs everything. It was `tools/check.sh`.
- `install/plugins.sh` gets the title bars alone. The hyprexpo plugin came along with them, without a key.

### Fixed

- `Super+1` to `Super+0` work on French keyboards.
- Switching the workspace with a menu, the overview, the console or a panel of the bar open could go back to the one before.
- Esc right after a menu, the overview, the console or a panel opens closes it. It was lost until the card had the keyboard.
- `Super+Ctrl+Esc` and a newly opened menu close the overview again.
- `Super+Ctrl+Esc` no longer stops a program that is only slow to let go of the keyboard.
- A key pressed while a widget restarts after a crash still opens its panel.
- A mode you saved keeps its colour when an update brings a built-in one of the same name: `red` becomes `red-2`.
- The battery no longer vanishes from the bar when many programs watch files. Ubuntu allows few of these watches, and the installer now raises that.
- The bar has its own look at the very first login on every computer.
- A floating window that's resized to its smallest size stays where it is. It moved to the left, most visibly the wallpaper manager.
- A change in your own notification or bar settings counts from the next login. Without `digitalis theme reload`, it took two.
- Logging out after an X11 app has run, such as Steam, no longer leaves a crash report of Xwayland.
- A layer that covers a scene let the white desktop show through, and soft layers over a scene showed bands.
- The bar no longer flips between two sets of readings on a narrow screen while a title plays.
- Only the mode that's on is lit in the console and in DISPLAY, also if it's one of your own.
- Shortcuts from your `local.conf` work on an empty workspace and with every window out of sight.
- Hints on the desktop name the key that you have set, not the built-in one.
- A command before a restart that waits for a password no longer leaves the session half ended.
- A scene or effect in a playlist keeps the settings you gave it.
- Files and other GNOME apps start in your own colour, also if it's near a built-in mode's.
- A Digitalis in another home no longer signals the programs of the desktop beside it when it changes colour.
- The installer goes on where it stopped or fell silent: while Ubuntu updates itself, after an interrupted update, with a package on hold or broken, with
  Ubuntu's universe packages switched off, without a network or enough room on the disk. It repairs that, asks, or names the command that does.
- It works with a sudo that needs no password and without a terminal, and for a second account that may not use sudo.
- Logging out no longer leaves a crash report of Hyprland, which GNOME showed at the next login.
- Uninstalling in GNOME's terminal no longer makes that terminal unreadable, and GNOME shows no crash window afterwards.
- `install/boot.sh` finishes what an interrupted run began. It said that all was done, and GRUB could stop with an error at every start.
- Recordings play in GNOME's video player on a new Ubuntu. A codec was missing.
- The drop-down opens with the key left of `1` on every keyboard. If your `local.conf` unbinds `SUPER, grave`, write `SUPER, code:49` there.
- `sudo` accepts the password in Ghostty on a new Ubuntu, and the prompt has its colours.
- `digitalis doctor` names fonts that are missing, and leaves a `~/.zshrc` alone that links to dotfiles of yours.
- **DGPU** on the bar shows the load of a model that Ollama runs, and SYSTEM and the console name the program.
  They showed only that the card was on, because Ollama's service runs as another user.

## [0.2.1] - 2026-12-24

**Updating from 0.2.0**

Run `git pull` in your Digitalis folder and then `install/install.sh`. Log out and back in to start the updated desktop.

### Changed

- The panel behind **KBD** is called **KEYBOARD LIGHTING**, as its row in the Digitalis menu is. It was **LIGHTING**.
- The cheat sheet calls `Super+M` *Window options*, and the card of `Super+P` is headed **SCREENS**, because **DISPLAY** is a panel.
- The README and the docs use the desktop's own names, and `tools/docs check` finds a name that isn't on the screen.
- The city and the highway come in two versions, four scenes in all.
  **LiDAR · City** and **LiDAR · Highway** show only what the car's laser scanner measures, with a shadow behind everything, as in 0.1.0.
  **Sound · City** and **Sound · Highway** show the whole scene, and music rolls away from the car as lines of the spectrum.
- The highway's hills are smooth, without trees, and their dots no longer shimmer. Its background is as dark as the city's. Everything on the road fades in out of the haze, at one level of detail.
- Tail lights and headlights on the highway leave trails that follow the bends, with a steady length.
- Plugged in, the wallpaper runs at 60 fps behind windows and a fullscreen terminal too. It dropped to 30 there.
- The effects for videos have the look of the new wallpapers: a dark ground, one accent and fine detail.
  - **Glyph** and the **Code rain** layer use the letters and the rain of **Rain · Spectrum**, near and far.
  - 19 more are redrawn, among them **Paint**, **Mosh**, **Blocks**, **Cells** and **Kaleido**. Your settings stay as they are.
  - **Dither**, **Halftone**, **Thermal**, **Slit** and **Detect** now answer to music, unless you set **Music** yourself.
- The [effects](docs/reference/effects.md) on 3D models are redrawn after the new wallpapers: dark, with crisp lines and points and one accent.
  **Scan** looks like LiDAR · City and **Circuit** like Circuit · Signal. The model stands on a scanner's rings, and the music runs out over them.
  Your sliders keep their settings.
- The **Equaliser**, **Pulse rings** and **HUD frame** layers are drawn in cells and dots.
  The equaliser darkens the picture behind it a little, so that it shows on a bright video.
- The README shows all nine scenes. Its animated pictures run at 30 frames a second, and there is a new film.

### Fixed

- `Super+Shift+arrow` and a drop on a zone put the wallpaper manager exactly on its half. It sat a title bar's height too low, and so did its resize edges.
- **IGPU** on the bar and in SYSTEM shows how much of the integrated GPU is used. It showed how long the GPU was awake, which read 60 % with 7 % in use.
- **MEDIA** opens under the pointer while the title says **PAUSED** too. It opened only while something played.
- **MEDIA** and **SOUND** have a card for every player, as for Rhythmbox, a browser and Spotify together. They had one for music and one for video,
  and a web page with an album hid the song in the music player.
- The bar's buttons and the media keys act on the player that the title shows. With two open, they could act on the other one.
- A 60 fps video plays at 60 with **Grade**, **Glass** and **Thermal** too. They played it at 30.
- The wallpaper follows an effect's slider in every frame while you drag it. It followed in every second one.

## [0.2.0] - 2026-12-24

**Updating from 0.1.0**

Run `git pull` in your Digitalis folder, then run `install/install.sh --dry-run`.
Check the preview and run `install/install.sh` to add the new packages and links.
[Log out and back in](docs/start/install.md#update) to start the updated desktop.

If you skipped optional packages, add `--no-extras` to both installer commands.
The installer now stops if `XDG_CONFIG_HOME` points anywhere other than `~/.config`.

### Added

- Three new wallpapers, which makes seven:
  - **LiDAR · Descent**: a snowboarder on a mountain drawn in contour lines.
  - **Circuit · Signal**: an endless circuit board, with the music running down its wires and through its chips.
  - **Field · Solar Wind**: the Earth's magnetic field in a wind of particles.
- Press `Super+Alt+W` to open the [wallpaper manager](docs/reference/wallpapers.md).
  Drop in videos or 3D models, then hold `P` on a tile to see the wallpaper.
  A file you add alone becomes the wallpaper once it's ready, if you stay on it.
- Apply [effects](docs/reference/effects.md) to videos and models and adjust how strongly each effect responds to music.
- Choose from 4 [cameras](docs/reference/wallpapers.md#cameras) for 3D models, including animated glTF files.
  **Cinema** moves between 7 shots.
- Stack up to 4 [layers](docs/reference/effects.md#layers) over scenes, videos or models.
- Mix scenes, videos and models in a playlist.
  With **Change on the beat** enabled, each scheduled change can wait up to 2 seconds for a kick drum.
- Choose **UNDO** within 8 seconds to restore a library entry removed in the manager.
  Closing the manager or removing another entry makes the removal permanent.
- Use the [wallpaper commands](docs/reference/commands.md#wallpaper) to import files, run playlists and measure playback performance.
- Press `Super+P` to choose what a [second screen](docs/guides/second-screen.md) shows.
  Digitalis remembers the arrangement when you reconnect.
- Set the second screen's resolution, refresh rate and scale with [`digitalis display`](docs/reference/commands.md#screens).
- Move a window into the drop-down terminal with `` Super+Alt+` ``.
- Add [your own reading and panel](docs/guides/extend.md) to the bar or extra controls to **MEDIA**.
- Add [your own actions](docs/guides/extend.md#a-row-in-the-digitalis-menu) to the Digitalis menu.
- `digitalis docs` opens these pages in your browser, in any mode's colour, with a search, and works offline.
  Add words to search for them, as in `digitalis docs second screen`.
- [`digitalis doctor`](docs/guides/troubleshooting.md#part-of-the-desktop-stops-working) says what is wrong with the desktop and which command repairs it.
- In zsh, `Tab` completes `digitalis`: commands, modes, effects, layers, and your own videos, models and playlists.
- `digitalis help --json` prints the commands for scripts, with what each one changes.
- [Your first day](docs/start/first-day.md) has six things to try after the first login, and [At a glance](docs/start/features.md) lists everything else.
- A [guide](docs/README.md) for each thing people ask for, from joining a network to playing on the fast graphics card, and
  [one page for when something is wrong](docs/guides/troubleshooting.md).
- `digitalis bar restart` starts the bar afresh, and `quick`, `hud`, `overview` and `zones` take `start`, `restart` and `stop` alike.
- Rhythmbox follows the desktop mode and gains a volume slider beside the playback controls with [Alternative Toolbar](docs/guides/music.md#volume-slider).

### Changed

- **LiDAR · Descent** takes the place of Track · Powder. Where a setting or a playlist names the old one, the new one shows.
- **Rain · Spectrum** is the wallpaper a new installation starts with, and the first in every list.
  A wallpaper you have already chosen stays.
- **LiDAR · City** is a new city: buildings with floors and lit windows, trees, signs, crossings, traffic and people, all of laser points.
  They go up as the scan reaches them, its lines run across the walls, and the car is drawn in lines.
- **LiDAR · Highway** is a new night drive: hills in scan lines, bends, bridges and tunnels, traffic with trails of light, and signs in the rain's letters.
  Music lifts the land and lights the road, and the car drives faster.
- **Rain · Equaliser** has 20 bars of letters, bass on the left. They stand on a wet floor that mirrors them, and their peaks fall as drops.
  Without music, a slow swell passes along them.
- **Rain · Spectrum** has a second, distant layer of rain, and sharper letters.
- The falling text is in the colour of the mode all the way down, as it already was on the boot, login and lock screens. Its trails were grey.
- `digitalis help` shows ten commands to start with, `digitalis help all` the rest and `digitalis help WORD` one of them.
- A command, mode, scene, effect or game that is nearly right gets a suggestion.
  So does what the desktop calls it: `digitalis mode` names `theme`.
- The start-up check ends with what needs a look, such as the battery, and says that any key skips it.
  The first three starts also name three shortcuts.
- Notifications from Digitalis are headed by what they are about.
- The Digitalis menu is nine rows that say what each thing is set to.
  The choices are one level down, and typing still finds them from the first; Backspace goes back.
- The cheat sheet has one row for each thing you can do, with all its keys: 72 rows for 120 shortcuts.
  A row for several keys opens them by name, such as *Go to workspace 7* or *Swap with the window above*.
- The System panel leaves out rows that have nothing to say, such as who uses a graphics card that is asleep.
- The [reference](docs/README.md) is one page for each part, with what there is and its numbers, and why it's built that way at the end.
  Its tables of shortcuts, commands, effects, settings and files come from the code.
- Before you log out, restart or shut down, the Power menu names the apps that are open.
- The Display panel shows the wallpaper scenes as pictures, in the mode's colour.
- The Power panel starts with the battery and the time left, and keeps the lock and sleep times in one group.
- `install.sh --dry-run` prints one complete list of what the installer would do.
- The capture toolbar finds a newly installed `grim` or `wf-recorder` without a restart.
- **BAT** shows a bolt while charging and a plug when plugged in and full or held at a charge limit.
  The Power panel, the system console and the lock screen use the same marks.
- [**CLAUDE**](docs/guides/claude.md) shows its last reading at login, asks Claude Code for a new one, then keeps it up to date.
  Older readings show their age.
- Readings on the bar are evenly spaced, and small changes in their figures no longer move their neighbours.
- Move a window to a numbered workspace with `Super+Alt+1` through `Super+Alt+0` (previously `Super+Shift+1` through `Super+Shift+0`).
  `0` selects workspace 10.
- Use `Super+Alt+P` to keep a window's own size in its tile or fill the tile.
  This action moved from `Super+P`.
- New installations open both graphics cards by default.
  A saved `igpu` setting still disables ports on the second graphics card (the discrete GPU).
  To use those ports, run `digitalis gpus both`, then log out and back in.
- When Mesa draws the desktop and the discrete GPU is NVIDIA, Digitalis edits installed games' launch options while Steam is closed.
  It adds `prime-run` before `%command%` and keeps existing arguments.
  To [opt out per game](docs/guides/games.md#keep-a-game-off-the-nvidia-card), run `digitalis games gpu off GAME`.
- If a tray app or player stays open after `Super+Q` or `Alt+F4` closes its last window, Digitalis asks it to quit.
  Use the [scratchpad](docs/guides/find-things.md#keep-a-terminal-or-a-window-at-hand) to keep playback going.
- Scenes now have family names such as **LiDAR · City** and **Rain · Equaliser**.
  Existing scene commands and saved choices still work.
- `Super+Shift+W` cycles through the 5 scenes, then the last available video, model and playlist.
- In full view, scenes target 60 fps when plugged in and 30 fps on battery, even in silence.
- Files, Text Editor and Calculator now follow mode switches while open.
  Custom hues use the nearest GNOME accent.
- Press `Super+L` to lock the screen even when a virtual machine or remote desktop handles other shortcuts.
- **Sleep** and the idle timer now wait for Hyprland to confirm the lock before requesting sleep.
  [Closing the lid](docs/reference/lock.md#sleep) can still put the computer to sleep unlocked.
- Locking stops a recording and drops a screenshot that isn't saved yet, but doesn't wait for either.
- The bar asks for confirmation before disconnecting Wi-Fi, disconnecting a Bluetooth device or unloading an Ollama model.

### Fixed

- In the overview, a terminal that got bigger on another workspace is no longer half black.
- The Digitalis lock screen discards unfinished password checks across sleep, so an earlier answer can't unlock the computer on waking.
- If the lock screen stops responding, Digitalis tries a plain password screen before falling back to hyprlock.
- GameMode leaves performance mode on if you turned it on yourself.
- After you move the Digitalis folder, installing again repairs the links and keeps your backups intact.
  The uninstaller also works when you start it through a symbolic link.
- `Super+Q` quits a Flatpak app that stays in the tray without a window.
- `digitalis wall layers` and `wall effect` refuse a layer that doesn't exist or doesn't fit a video or model, where they used to leave it out without a word.
- An app folder that Digitalis can't write to no longer stops the installation or a mode switch.
- A damaged `games.json` no longer returns games to the discrete GPU without warning.
- The uninstaller restores your Claude Code status line and keeps a copy of `prime-run` while Steam games name it.
- Steam's menus open without resize edges, so the pointer keeps its normal shape around them.
- A program that connects to a widget and says nothing no longer holds up the shortcuts for the overview, tiling and capture.
- If the menus fail to start, `menu.log` keeps the reason.
- A part of the desktop that crashes is back after a second. It took up to half a minute.
- A shortcut pressed while its program is still starting is no longer lost.
- Every cursor name that apps, web pages and toolkits ask for has its own shape in the Digitalis theme, old X11 names included.
- Steam stops drawing while its window is on another workspace or behind a fullscreen game.

### Removed

- The overview no longer uses `Shift+1` through `Shift+0` to move windows, so you can type those characters in a search.
  Use `Alt+1` through `Alt+0` to move the highlighted window without following it.
  Use `Alt+S` to send it to the scratchpad.

## [0.1.0] - 2026-12-12

First public release, for Ubuntu 26.04 LTS and its Hyprland 0.53.

### Added

- Modes: SODIUM, RADIUM, ARGON, NEON, LITHIUM, IRIDIUM and custom hues, each one accent on graphite,
  built in OKLCH with every text pair checked for contrast (`palette/`).
- Live wallpapers (LiDAR, Highway, Rain, Soundbar, Powder), played by the music.
- A bar with panels for every readout, a system console, an overview, menus and a launcher, a cheat
  sheet, a capture overlay for screenshots and recordings, a volume and brightness card, drag zones and edge resizing.
- Lock screen and administrator password prompt in the desktop's style, with hyprlock as the fallback.
- Boot splash, GRUB and login screen themes (opt-in: `install/install.sh --with-boot`).
- Keyboard lighting for MSI MysticLight laptops (experimental).
- `install/install.sh` (with `--dry-run`) and `install/uninstall.sh`, which takes out what the
  install recorded.
