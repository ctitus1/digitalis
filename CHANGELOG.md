# Changelog

All notable changes to Digitalis. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.4.0] - 2026-12-27

**Updating from 0.3.1**

Run `digitalis update`, then log out and back in. What a password manager marks as secret stays out of the clipboard history from then on. Passwords
that are in it already stay there: press `Super+V` and pick *Forget all of it…* at the end to empty it.

Programs that you once set to start at login in GNOME start here too, and a notification names them. To switch one off, press `Super+Shift+T` and type
`login`.

Some keys and clicks do something else now:

| You press | Before | Now |
|---|---|---|
| `Super` with the wheel turned down | The previous workspace | The next one, as on the bar. Up is the previous one |
| `Alt+Tab` | Went round the windows by place | Goes to the window you used last, and a second tap back |
| `Super` and the number of the workspace you're on | Went back to the last one | Stays there. `Super+Shift+Tab` goes back |
| `Super+Space`, with several keyboard layouts in GNOME | Opened the launcher | Goes to the next layout. `Super` alone opens the launcher |
| `Super+Alt+S` in the scratchpad, `` Super+Alt+` `` in the drop-down | Did nothing | Brings the window back to the workspace behind |
| `Enter` in the clipboard history, `Super+V` | Copied the entry | Pastes it into the window you came from. `Shift+Enter` only copies |
| `Ctrl+C` in Ghostty and kitty | Interrupted the program | Copies marked text. With nothing marked, it interrupts |
| `Super+Q` on a terminal in which something runs | Closed it | Asks first. At the prompt it closes at once, as before |
| A click on a playlist in the wallpaper manager | Played it | Shows what is in it. A double-click, `Enter` or **PLAY** plays it |
| A click on the notification about apps that are open as you log out | Closed them by force | Offers to show the app, to keep working, or to go on anyway |
| `digitalis fx`, `gaps`, `perf` or `zones` on its own | Switched it | Says what is on. In a shortcut or script of your own, write `fx cycle`, `gaps toggle`, `perf toggle` or `zones toggle` |

`Super+H` and `Super+K` have gone: see **Removed**.

If your `local.conf` has a shortcut on a key that is new here, both run. The new ones are `Super+I`, `Super+Ctrl+N`, `Super+Shift+Tab`,
`Super+Shift+Space`, `Super+Shift` with a digit, `PgUp` or `PgDn`, and `Super+Alt` with the wheel, `PgUp` or `PgDn`. `Super+Ctrl+N` was the guide's
own example. `digitalis doctor` names each one, and the `unbind` line that keeps only yours. It also names a shortcut or menu row of
yours that still says only `digitalis fx`, `gaps`, `perf` or `zones`.

### Security

- What a password manager marks as secret no longer goes into the clipboard history, neither text nor a picture. It was kept there, and on the disk.
- The first letters of a password typed right after locking could reach the window behind: after *Lock* or *Sleep* in a menu, after a lock key of your
  own, and after `Super+L` on a busy graphics card. None do now.
- The administrator's prompt shows all of a long command, and writes out line breaks and marks that turn the text round. A program that isn't
  installed for the whole system is named with its path, so it can't pass for another one.
- `digitalis lock` over ssh, from cron or on a text console said nothing and locked nothing. It locks your desktop now, or says that it couldn't.
- An entry picked from the clipboard history no longer stands on a command line, where another account could read it.

### Added

**Search, menus and the clipboard**

- The launcher finds everything: besides apps, what the desktop can do and its shortcuts, the files in your home, and the answer to a sum. Type
  `mirror`, `how do I take a screenshot` or `15% of 80`. It forgives a slip, accents and the wrong keyboard layout, and remembers what you picked.
- In the clipboard history, `Ctrl+S` or the pin on a row keeps an entry at the top. `Delete` or the cross forgets one, and the last row all but the
  kept ones. Copied pictures are shown small.
- `Super+I`, or a right click on the wallpaper, opens the Digitalis menu. *Apps*, *Overview*, *Screenshot or recording* and *Power* are in it now, and
  the mouse is enough for all of it: **CLOSE** is a button, and the right button goes back.
- The cheat sheet knows the words of other desktops, such as `sticky`, `kill` and `tabbed`.

**Windows and workspaces**

- Hold `Alt` after `Alt+Tab` for a list of all windows: those of this workspace first, then the other workspaces' and the scratchpad's.
- `Super+Shift+1` to `Super+Shift+0` send a window to a workspace, and you stay. `Super+Shift+PgDn` and `PgUp` take it one on or back, and you go
  along.
- `Super` and an arrow also leaves a floating window for the tile that way. `Super+Alt` and an arrow also moves a floating one, and any window on to
  the next screen.
- Drop a window on a workspace's number on the bar, and it goes there. The overview also has your other screens' workspaces and the scratchpad.
- Drag a file out of its program, press `Super+Tab`, and rest on a window or a workspace: you're there, with the file still in hand.
- `Esc` puts a window that you're dragging back. Go to another workspace meanwhile, and it comes along. The wallpaper manager and the Screens window
  can be dragged by their top.
- A click beside an open scratchpad or drop-down puts it away, and so does `Esc` when it's empty.
- Rest the pointer at the top of a fullscreen window and click **LEAVE FULLSCREEN**. Not over games.
- `Super+O` also works on a tile, which floats then. Window options also moves a window to the other screen or out of the scratchpad, and opens at the
  title bar's button.
- A program that hangs when you close it: a notification offers to force it to quit. Hyprland's own dialog about it is gone.

**Screens and comfort**

- Each screen has settings of its own: a desktop of its own, the picture of any other screen, or off, each with its resolution, scale, place and turn.
  A screen keeps them on whichever port it is plugged in.
- A screen icon on the bar. Rest on it for **SCREENS**, or click it for the Screens window: drag the screens into place, set each one up, and
  press **APPLY**. What you don't keep within 15 seconds goes back. In a terminal it's `digitalis display screen`.
- A virtual screen that a program makes, such as a TV over Wi-Fi, is set up like one on a cable.
- *Comfort* in the Digitalis menu has the size of text and of the pointer, less motion, and night light: warmer colours by hand or between two times.
  Screenshots keep the true colours. Also `digitalis text`, `pointer`, `motion` and `night`.
- `Super+Alt` with the wheel, or with `PgUp` and `PgDn`, zooms in at the pointer.
- **Stay awake for now** in **POWER**, or `digitalis idle awake on`: no dimming, locking or sleep by itself, on battery too, until you log out.

**The bar and its panels**

- With more than one keyboard layout, the bar, the lock screen and the administrator's prompt show which one is on, such as `DE`. A click there goes
  to the next one, and on the desktop so does `Super+Shift+Space`.
- **MIC** on the bar while a program listens to a microphone, *live* or *muted*. Rest on it for **SOUND**, and right-click it to mute.
- A crossed-out bell beside the time while *Do not disturb* is on. `digitalis dnd` switches it. **TIME** says how many notifications came meanwhile,
  and **SHOW** brings them back. **TODAY** leads back from another month.
- Workspaces with a name, and special ones of your own, have a tab on the bar.
- **MEDIA** and **SOUND**: drag the line under a track to go to another place in it.
- **NETWORK** lists every network in reach, the saved ones first, and your VPNs below. In a hotel, it opens the sign-in page.
- **BLUETOOTH** looks for devices by itself if none is paired, and says when it finds nothing. **AI** has a button that turns the Claude limits on.
- If somebody else is logged in, **POWER** and the Power menu say who before a restart or a shutdown.
- `digitalis bar off` takes the bar away for good, for a bar of your own. `digitalis bar on` brings it back.

**Notifications, disks and programs at login**

- `Super+Ctrl+N` lists the notifications, the ones you missed too. A middle click on one lists all that it offers, such as **Accept** and **Reject**.
- A USB stick, a disk or a phone is announced when you plug it in: click the card to open it. **EJECT** on the **SYSTEM** panel says when you can take
  it out, or which program still uses it.
- Programs that are set to start at login do so, as in GNOME: Nextcloud, a messenger, Ubuntu's notices about updates. Type `login` in the Digitalis
  menu to add one or switch one off.
- If a command fails that a shortcut, a menu or a click on the bar started, a notification says why. Another says once that the disk is nearly full,
  and the first login ends with a card that says where to begin.

**Capture and wallpapers**

- Draw arrows and boxes on a screenshot before you take it, write on it, or black something out. `Ctrl+C` copies it without saving a file, and a
  magnifier shows the pixels under the edge that you drag.
- The capture toolbar records the computer's sound or your microphone: the button that says **SILENT**. That took a line in `snap.json`.
- `Super+Shift+C` says which colour it copied.
- In the wallpaper manager, a right click opens a menu, such as to rename a video without playing it. An item in a playlist can play for 5 seconds.

**Commands and help**

- `digitalis docs` understands questions, such as `where are my screenshots`, and `digitalis help` takes a subject, as in `digitalis help wifi`.
- [Coming from another desktop](docs/start/from-another-desktop.md) says where the Start menu, minimising, the Task Manager and the like are here.
- Tab completes `digitalis` in bash too. `digitalis version` says which version, commit and folder it is.
- `digitalis doctor` names what Hyprland passes over in silence in your `local.conf`, such as a misspelt keyword or key, an old `windowrulev2` line,
  or a `$mod` that changes no built-in shortcut, and gives the line that a gesture of your own needs first. It also finds a full disk and a settings
  folder that can't be written.
- `install/plugins.sh` sets up title bars from GNOME too, before the first login, and `--undo` takes them off.
- `DIGITALIS_TERMINAL=kitty` makes kitty the terminal everywhere, also in the drop-down. [How](docs/guides/terminal.md#have-kitty-in-its-place)

### Changed

**Keys and windows**

- Some keys and clicks do something else: the table under **Updating from 0.3.1** has them.
- What you changed in GNOME's mouse, touchpad and typing settings counts in Digitalis: left-handed, scrolling, tapping, key repeat, Num Lock. The keys
  for the calculator, files, home page, search, screen, lock and the keyboard's light that some keyboards have do what is printed on them.
- A fullscreen game or film is fullscreen again when you come back to it with `Alt+Tab`, a click or the overview, or close the window over it. A
  browser stays a window.
- An app picked in the launcher that is open on another workspace or in the scratchpad is shown. Nothing seemed to happen, or a second window opened.
- A program that you start from a terminal opens beside it, not in its place.
- A bell in a terminal on another workspace colours that workspace on the bar. It brought the terminal to the front, and what you typed went into it.
- Picture and video programs aren't see-through any more while another window has the focus, so their colours are true.
- `digitalis zones off` takes only the drag zones away. The edges of windows and the shortcuts that resize them go on.

**The session**

- Log out, restart and shut down go on by themselves once the app that they wait for has saved and closed. They wait three minutes, not one. **POWER**
  names the open apps when it asks, as the Power menu does.
- The administrator's prompt is headed **PASSWORD**, and its button says **ALLOW**. Both said **AUTHENTICATE**.
- On a computer with few processors, the launcher and the wallpaper are there first after the login.
- On graphics without a driver, as in many virtual machines, the wallpaper took all of a small computer's processors. It now moves at a rate that
  leaves four fifths of them to your windows, Ghostty's cursor trail stays off, and a card says so.

**The look**

- The menus, panels, windows and notifications of Digitalis follow GNOME's text size. They always had the same. The bar and the title bars keep
  theirs.
- GNOME's setting for less motion and performance mode now stop all of Digitalis's own motion. Windows, workspaces, the overview, capture and the
  volume card went on moving. With GNOME's setting, the wallpaper and the code behind the lock screen stand still too.
- The menus, the panels, the console, the wallpaper manager and the Screens window have the same buttons, type sizes and names. **DISPLAY** and the
  system console fit a 1366x768 screen without scrolling. Title bars have the bar's text size.
- On the bar, empty workspaces and readings that are off or idle are easier to read. A fourth tray icon stands where **+1** was, and **SC** stays
  while the scratchpad holds a window.
- The apps at the top of the launcher are those you've used most lately, not those you've opened most often ever.

**Wallpapers**

- Wallpaper effects are calmer. The points of **Cloud**, **Flow**, **Scan** and **Spectra** and the boxes of **Detect** glide instead of hopping, and
  an animated model moves at 60 frames a second instead of 30.
- **Dither** on a model keeps its dots still on the screen while the model turns. *Method* set to SURFACE has them turn with it, as before.
- **React** measures a picture against its own brightness, so it grows on a dim video too, and shows the picture faintly behind.
- **Aura**, **Shafts** and **Wax** draw the model at the screen's full size, so their rings, beams and edges are smooth.

### Fixed

**Lock, sleep and typing**

- A password with an accent from a dead key, such as é or ñ, couldn't be typed on the lock screen or in the administrator's prompt.
- The lock screen says at once that Caps Lock is on, and `Enter` in its empty field opens an account that has no password.
- With the computer locked, a screen that came and went within half a second, as with a loose cable, mostly crashed Hyprland and ended the session.
  That is rare now.
- On a charger too weak for the laptop, it stayed awake and unlocked until the battery was empty. From 20% down it now dims, locks and sleeps as on
  battery. In a dark room, with the screen at 15% or less, it dims before it locks too.
- If GameMode stopped during a game, the performance mode stayed on. It now ends with the game.
- With a Russian, Greek, Hebrew or other non-Latin layout first in GNOME, no shortcut with a letter worked. While one was on, the `Ctrl` shortcuts of
  the menus and the wallpaper manager did nothing.
- Accents typed with a dead key or a Compose key work in the terminal, the launcher and other GTK 4 programs, where é came out as e.
- An emoji from `Super+.` came as an invisible character in Chromium programs such as Discord.
- What you typed right after `Super+Tab` went into the window behind the overview, and what you typed as a menu closed went into the window from
  before, not the app that had just opened.
- `Super` with a letter that has no shortcut could type the letter, or open the launcher. `Super+Up` and `Super+Down` jumped to a window at the side
  when there was none above or below.
- `Super+Shift+N` after `Super+N` brought back the oldest notification, not the last one.

**On a busy computer**

- A shortcut, as right after the login, always opens what it is for. `Super+Tab` could open nothing, `Super+M` could say that there was no window, the
  cheat sheet could be empty, and a menu could open without holding the shortcuts, which then acted on the windows behind it.
- `Super+P` straight after a screen came or went could switch the screens at once, and the one you looked at went dark. The first press only shows the
  choices.
- A menu, the overview, a panel, the console or the capture toolbar that hangs no longer takes its shortcut with it. Press the shortcut, and within
  about 7 seconds the program is started again and opens.
- A switch to another workspace under the overview or a menu, or as the scratchpad closed, could be undone at once. `Super+Ctrl+Esc` could end the
  program behind a menu, and not only close it.
- A window that you floated could stay under the bar, as large as the screen, or past the lower edge, an edge that you dragged could stop half-way, and
  Steam's window could stay frozen after you came back to it. Switching the wallpaper on could hold up the whole desktop for about a second.

**Windows and screens**

- Unplugging a TV or monitor, or **Second screen only**, ended the session if a window was pinned there, such as a film in Picture-in-Picture. Panels,
  menus or the wallpaper could crash when a screen came or went.
- Pull the second screen's cable, and the window you were working in is in view on the screen that is left. It was on a workspace out of sight.
  Floating windows stay within reach. **Second screen only** takes the workspace you're on along. It showed an empty one, with the bar beside the
  screen.
- After **Duplicate**, the second screen gets its workspaces back. After a cable with a bad contact, the wallpaper and the bar are back in about 2
  seconds. It could take a minute or more.
- With two screens and the pointer on the one you weren't working on, a notification that went or a menu that closed moved the focus to the pointer's
  screen: the next window opened there.
- Notifications no longer cover fullscreen slides or a film on the second screen while the built-in one is on.
- Windows and dialogs that opened or grew larger than the screen had their buttons out of reach, and dialogs could open exactly on top of each other.
- A borderless game slid 70 px down after a few seconds. `Super+G` in the middle of a drag left the window under the bar, as large as the screen.
- With many windows on a workspace, new tiles could be too small to see. With 40, the overview's cards lay in slivers.
- The palettes of a floating or maximised editor went behind it at the first click, and stayed behind when it went to another workspace.

**The bar and its panels**

- On a 1366x768 screen, the power button was past the edge for the first seconds, and for good at 200% or with large text.
- The date on the bar is in your language, and a Hebrew or Arabic title that is too long shows its beginning, not only ….
- A double-click on **DIGITALIS** or a reading opened its card and closed it again. A panel closed under a resting pointer when its list got shorter.
- The wheel changed the volume or the brightness while you scrolled a panel past a slider.
- With the microphone muted, a headset that connects, or another microphone picked in **SOUND**, was live without a word. It is muted now too, and a
  card says so. Without a microphone, its key muted the loudspeakers.
- Volume up ends a mute, and so does moving a slider in **SOUND** or in the console.
- Free Wi-Fi that encrypts (Enhanced Open) asked for a password that doesn't exist, and joining a network asked users without `sudo` for an
  administrator's password. A connection that fails after you left the panel now says so.
- **BLUETOOTH** didn't show a device that was switched on after ten others were found.
- *Do not disturb* was off again after the notification program restarted. It also hid Digitalis's own warnings, as at 5% of battery.
- In **DISPLAY**, **SAVE** replaced a mode of the same name without a word. It says **REPLACE** now. A video that you click stays in its place.
- A loose plug no longer brings a notification each time that it comes and goes.
- Ubuntu's update notifier put three icons on the bar at every login, with nothing to say and no way to be rid of them. An icon that its app marks as
  idle is left out now, and the menu of every tray icon can quit its app.
- The menu of Ollama's models, `digitalis llm`, said that Ollama isn't answering in a session with an `http_proxy`.

**Copying and capture**

- What you copied is still there to paste after you close the program you copied it from.
- A screenshot and the colour picker show the true colours while a screen effect such as CRT is on. The effect goes off for that moment.
- A recording ends while there is still room to finish its file, not when the disk is full, and says so. With no sound server or no microphone it is
  saved without sound, where there was no film at all. A screenshot that can't be saved is still copied.
- If the capture tool hangs while it records, `Print` or the red dot on the bar ends the recording, and a card says where the film is.
- `Esc` right after `Print` calls the capture off. The toolbar opened anyway, and also over the password prompt.
- The card about the last screenshot, or a menu that you just closed, is no longer in the picture.

**Wallpapers**

- The wallpaper manager kept the pictures of the whole library in memory: 4.4 GB for 2800 videos, now 0.3 GB. An import of a damaged model could fill
  the memory too. It says what is wrong at once.
- A transition in a playlist started from a black screen. It starts from the picture that was there.
- Dragging an effect's **Speed** changes the pace. The picture used to jump. **Fluid**, **Swarm** and **Tunnel** keep theirs on battery.
- **Thermal** and **Topo** no longer tremble with a video's noise, **Glitch** no longer doubles the text between its slips, and **Tube** has no wavy
  bands on a small screen. **Ink coverage**, **Contrast** and **Edge density** no longer spoil the picture at their ends.
- `Super+Shift+W` passes a video that is gone and an empty playlist if there is another to play. A wrong value in a playlist written by hand no longer
  stops the wallpaper, and `2m` there is two minutes, not one.
- A name that you type in the wallpaper manager is saved by a click outside it, another tab or closing the window. It was lost. A second playlist
  whose long name began like another's couldn't be made, and a video with such a name could drop out of the library. With many
  playlists, **ADD TO PLAYLIST** didn't open.
- The search of the wallpaper manager finds *Café* for `cafe`, and several words in any order.

**Colours**

- The pointer has the size set in GNOME, and follows it at once. It was always 24 pixels.
- Text Editor and gedit change colour with the mode while they are open, and what you type in zsh keeps to the mode's accent.
- Disabled buttons, words for success, warning and error, and the hint in an empty field can be read in GTK and Qt apps. Tooltips of GTK 3 programs
  look like the others.
- The screen no longer flashes bright between two cards, such as the Power menu and the console.

**Your own files**

- A `source` line in `local.conf` that leads back to the file itself ended the session as you saved it. It's no longer read, and a notification names
  it.
- `unbind = all` in `local.conf` took away what keeps your keys from the window behind an open menu, and a `submap` without its end took most built-in
  shortcuts away at the next reload. A submap of your own stays on when a menu has been open over it.
- Your own gaps and corners come back when *Window gaps* are on again, and performance mode wins over your own blur, shadows and animations.
- `digitalis bar restart` ended a Waybar of your own.
- One very long line of a reading of your own pushed the clock off the bar. It shows 40 characters at most. `digitalis doctor` says if its command
  isn't there or its interval is 0.
- A mistake in `quick.local.py`, such as `sys.exit()` or an endless loop, kept every panel from opening. Now only your own panel fails, and says why.
- A `state.json` that is a link into a folder of dotfiles stays one. One that holds something other than settings is kept as `state.json.broken`.
- A menu row of your own whose program isn't installed says so, and so does a `menu.local.json` that links to nowhere.
- A template of yours whose `reload` runs `digitalis theme` no longer starts itself without end, and a character that can't be written stops no mode
  switch.

**Commands, installing and screen readers**

- Commands over ssh, from cron or on a text console said that they had worked, and changed half of the desktop. Now they reach the desktop you're
  logged in to.
- `digitalis update` works again after a power cut during an update.
- Digitalis runs on Ubuntu's Python. With a virtual environment, conda or a `python3` of your own in front, its programs ended at once.
- An account without `sudo` can uninstall Digitalis. What all accounts share stays, also while another account uses it: `--everyone` takes it out.
- The installer names a settings folder that is a link to nowhere before it changes anything. Bookmarks in Files that it can't write no longer stop
  it, and a last one without a line's end stays whole.
- After `killall python3`, the wallpaper and the volume card stayed away until the next login. The next shortcut brings them back.
- `digitalis display scale 1,25` is taken as 1.25, `digitalis brightness set 50%` works, and 300 is refused.
- Screen readers called every part of Digitalis python3. Each has its own name, and they read the menus, the overview and the bar's workspaces. A
  critical notification says so in words, not by its colour alone.
- **SURE?** on a button of the **POWER** panel was light grey on yellow, and nearly impossible to read. It's dark now.
- While nobody touches anything, the drag zones and the bar's panels do no work, and nothing is read for **SYSTEM** while the screen is off.
- After 50 screenshots, the program for notifications held up to 800 MB: it kept the whole picture behind each card. Now it's a small one.
- The clipboard history could take gigabytes on the disk after many screenshots. It keeps the newest 250 MB of pictures, and all text as before.
- After a change of the time zone, night light, the names of new screenshots and the times on the **AI** panel follow at once, not at the next login.
- When the computer started with a clock that was hours ahead, the bar's panels didn't open under the pointer until that time had passed.
- With two screens, going to a workspace from the cheat sheet could bring you back at once, if the workspace was empty and in sight on the other screen.

### Removed

- The Power menu and **POWER** no longer list the open apps before you log out, restart or shut down. They only ask.
- `Super+H` and `Super+K` no longer move the focus: without `J` and `L`, which do other things, they were half a set.
  [All four in your own file](docs/guides/shortcuts-and-input.md#move-the-focus-with-h-j-k-l)
- `wtype` isn't installed any more. Nothing in Digitalis uses it now, so `sudo apt remove wtype` takes it off if you don't.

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
