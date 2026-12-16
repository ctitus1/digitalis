# Digitalis · reference

Everything in detail: how each part works, why, and every command. The front page is the [README](../README.md).

A Hyprland desktop for Ubuntu 26.04 in the style of NVIDIA's developer tools and the Foxglove robotics app:
graphite panels, one accent colour, slanted accent tabs. Its modes are named for elements known by their light,
and it never mixes them:

- **SODIUM** (`orange`, the default): Flipper orange (`#ff8200`) on warm graphite. Warnings turn yellow and errors redder here, so neither reads as the accent.
- **RADIUM** (`green`): NVIDIA green (`#76b900`) on graphite.
- **ARGON** (`purple`): Foxglove purple (`#9480ed`) on a cool violet-grey.
- **NEON** (`blue`): neon-sign blue (`#00b6e3`) on a cool graphite.
- **LITHIUM** (`pink`): lithium-flame pink (`#fe68a2`) on graphite. Errors turn red-orange here.
- **IRIDIUM** (`rainbow`, after Iris, the rainbow): the accent glides round the spectrum without a pause, one
  accent at a time, a full turn every 2 minutes (3° a second). `digitalis drift` drives it the way the custom
  slider drives a hue while it is dragged: borders and title bars, the bar and its panels, the wallpaper and the
  keyboard take every degree (about five times a second), the terminals, Neovim and notifications follow once a
  second, GTK apps step every 15° (one cached theme per step, since rewriting the theme an app uses doesn't
  restyle it), and every 30 seconds a full re-theme, Hyprland's reload with it, puts the title bars' buttons and
  every file in step. It keeps going on battery, in games and under fullscreen windows, and waits only while
  the screen is locked or off. It costs about 15% of one CPU core across the desktop's processes, and the
  iGPU work of redrawing the bar and the blur behind every window five times a second. Its mouse cursor stays
  in fixed greys and its lock screen pictures are drawn when the screen locks (both are large and slow to make).

Commands take either the id or the name (`digitalis theme argon`).

- **Custom**: any hue. In the bar's display panel pick **CUSTOM** and drag the hue slider: the whole desktop follows
  while you drag, before you let go (borders and title bars, the bar and its panels, the wallpaper, the keyboard
  and the cursor within a frame or two of the slider; terminals, Neovim and notifications ten times a second).
  Letting go applies the rest (the GTK and icon themes, the title-bar buttons). Type a name and **SAVE** to keep it as a mode of its own (it joins `Super+T`); its **×**, clicked
  twice, removes it. From a shell: `digitalis theme hue 200`, `theme save NAME [HUE]`, `theme remove NAME`,
  `theme list`. Saved colours live in `~/.config/digitalis/themes.json`. Custom modes come from the same OKLCH
  builder and pass the same contrast checks at every hue; when the accent lands on red or amber, errors and
  warnings move to the nearest free hue.

`Super+T` cycles the modes (SODIUM → RADIUM → ARGON → NEON → LITHIUM → IRIDIUM, then saved ones), everywhere at once: the GTK
apps, the folder icons and the mouse cursor included. So does a click on the bar's mode tab, and a right click goes back one
(`digitalis theme prev`); a click never drops the tab's panel, but resting on the tab the usual moment after the last click
does, so clicking through the modes keeps it shut, and with the panel already down it stays, the mode changing in it. A middle
click opens the Digitalis menu.

Style sheet: `docs/style/index.html` (colour scales, contrast scores, type, components, motion).

## What's in it

Each part has its own section below: [Palette](#palette) · [Live wallpaper](#live-wallpaper) · [System console](#system-console) · [Title bars](#title-bars) · [Windows](#windows) · [Drag zones](#drag-zones) · [Overview](#overview) · [Menus](#menus) · [Cheat sheet](#cheat-sheet) · [Keyboard](#keyboard) · [Bar, menus, notifications](#bar-menus-notifications) · [Lock, boot and login](#lock-boot-and-login) · [Screenshots and recording](#screenshots-and-recording) · [Terminal](#terminal) · [GTK apps, icons and cursor](#gtk-apps-icons-and-cursor) · [Performance mode](#performance-mode)

### Palette

`palette/`

Each mode is one 12-step accent scale plus one 12-step neutral scale, generated in OKLCH from `spec.toml`. Status colours and terminal colours are rotated toward the accent and matched in lightness. Every text pair the templates use (listed in `spec.toml`, `[contrast]`) is scored with APCA and WCAG 2, and so is every hue the custom slider can give (all 360); the build exits 1 on any failure and writes the scores to `palette/report.md`.

### Live wallpaper

`widgets/wall` (`Super+W`, `Super+Shift+W`)

**LiDAR** (default): a simulated 64-beam LiDAR on a car driving through a procedural city, ray-cast on the GPU (115,200 rays per frame) and drawn like a robotics 3D panel. Points are coloured by return intensity, so lane paint and crossings glow, window glass drops returns and oncoming traffic passes. **Highway**: the same sensor at 30-48 m/s on a six-lane motorway, overtaking traffic on both sides (trucks in the slow lane, oncoming beyond a grass median). Every 520 m the surroundings change between sound walls, woods, warehouses and a twin-bore tunnel entered through a cutting, with sign gantries, overpasses and light masts. **Rain**: code rain played by the music, bass at the left edge to treble at the right (both channels, one continuous spectrum). Each band is measured against its own recent loudest, so the treble side moves as much as the bass. A louder band falls faster, trails longer and fills in with more streams (they fade in, never pop), and each band's onsets (kicks on the left, hi-hats on the right) brighten the glyphs already falling there in soft patches that drift with the rain and re-form on every kick. **Soundbar**: the calm code rain with a glyph equaliser rising from the bottom. **Powder** (`widgets/wall/powder.py`): a snowboarder carving down a mountain at the theme's own 20° slant, under a low sun in the accent cut by slanted bars, with three ranges of mountains (pines on the nearest), snowfall in four depths and the snow drawn as rows of returns like the LiDAR's. He is a dark silhouette lit along the edge that faces the sun, his board's base in the accent, and he is tracked the way a robotics panel tracks an object: a box with a tag follows him, dots show the path ahead, and in the air a ballistic arc runs to a crosshair where he will land. His carve glows in the snow behind him, broken where he flew. The music plays him: its loudness sets his speed (9 to 16 m/s), every kick throws snow off his tail and bends his knees, a strong one (no more than one in about six seconds) pops him into the air, and a big one there is a backflip, spun about his middle, with a grab. The slope's own kickers launch him too, music or none, and each landing sends a ring out through the snow. The farthest range is the equaliser, bass at the left to treble at the right, its ridgeline brightening with each band. The simulation keeps the world in doubles and hands the GPU small numbers (the terrain as samples on a grid fixed in the world), so nothing drifts after hours of riding; the ranges are worked out once per column of pixels, not per pixel (about 4 ms a frame at 2560×1600 on the iGPU). All five play the music on 40 stereo bins (the system console draws its own 48-bar spectrum). In LiDAR and Highway every return on the road rises with the spectrum at its compass position (bass ahead, each channel down its side), so the rings become ridgelines that roll outward from the car, coloured by level. Only returns carry it (ground hidden behind a truck has no points and stays still), and far rings average over the time between them so they don't alias. Kicks flash out with the wave and the music drives the speed. Soundbar's equaliser is quick up and slow down, with peak caps, and its trails glow with their column's band. Every scene carries the mode's hue, so a mode switch recolours it (IRIDIUM's glide too: the wallpaper eases into each new hue). 60 fps while music plays on AC and the wallpaper is in open view, otherwise 30 (15 on battery): once windows cover three quarters of the screen it keeps to 30, because Hyprland blurs the whole screen again for every wallpaper frame seen through glass. Idle behind fullscreen windows, but not behind a fullscreen terminal, which is glass the wallpaper shows through (it keeps the rate it has under any window), nor the start-up sequence, whose glass is all wallpaper (30 there, on battery too). Paused in perf mode.

### System console

`widgets/hud` (`Super+D`)

Resident and hidden until you ask, so it opens in a frame; while hidden it reads and draws nothing. Per-core CPU heat on the colormap, memory, the RTX 5090's power state (read from sysfs, so it never wakes the GPU), Ollama models, battery, network, now playing with cover art and a live spectrum (bass to treble, eased at the display's frame rate), and audio output. Every reading happens off the UI thread, so the spectrum never skips a frame. Every panel is clickable: CPU and memory open btop, graphics opens nvidia-smi (only if the GPU is already awake), Ollama opens a model menu, and the rows set the power profile, open network settings, copy your IP, or open the mixer. Media buttons, a volume slider and mute toggles work in place. While it is up the screen behind it dims, and a click outside it closes it.

### Title bars

(optional, `install/plugins.sh`)

Every window gets a graphite title bar. Drag it to move, double-click to maximize, and use the buttons for close (its × in the accent), maximize, float/tile and a window-options menu (also on `Super+M`). The drop-down terminal only loses its bar while it drops down. Apps with a title bar of their own never show two: Brave and Chrome are switched to their own "Use system title bar and borders" setting (at login, while the browser isn't running, and only if you never set it yourself), so they wear this bar and drop their own buttons; picture-in-picture windows keep theirs and get none of ours, and since Hyprland 0.53 ignores their own request to be moved, `widgets/zones` starts the move when a press anywhere on the video travels 6 px. Steam has no such setting and keeps both bars: ours is the one that drags it, for the same reason. Steam's dialogs (Friends List, Settings, a game's properties) float; XWayland apps are told the screen's scale (`Xft.dpi`, 120 at 1.25), so Steam draws at the size of everything else. (hyprexpo, the workspace grid, is installed with them but left unbound: `hyprctl dispatch hyprexpo:expo toggle`.)

### Windows

Tiling, with the arrows: `Super` moves focus, `Super+Shift` puts the window in that half of the screen, `Super+Alt` swaps it with its neighbour, `Super+Ctrl` resizes (and `Super`+right-drag or `Super+Shift`+drag with the mouse; resizes follow the pointer, unanimated). **Edges and corners:** drag a window's edge, or the gap between two tiled windows, and that edge alone moves (left and right change the width, top and bottom the height); drag a corner, or the spot where gaps meet, for both. A corner is easy to catch: it reaches a quarter of each side from its end (at least 40 px, at most 96, never more than a third of a short side), and the middle of the side is the edge. There is room to grab between windows that sit close: besides the 12 px outside it (gap and border), a band inside every window is edge too, 5 px (a third of a scrollbar: the rest of it still scrolls), 8 px of a terminal (half the padding its text keeps, from `[term]` in `palette/spec.toml`, so never on text) and the top 4 px of a title bar (its buttons and its drag sit lower), which makes 22 px between two tiled windows and 28 between two terminals. Hyprland's own border resize only knows corners (a press anywhere on a border takes the corner of the quarter it is in, so the side of a floating window changed its height too, and the line between two tiled windows dragged the split across it along), so `widgets/zones` moves the edges itself; the strip just above a title bar resizes from the top the same way. The cursor shows what a press will do, before it and for the whole drag, in one family of shapes: Bibata's fan and bar on an edge, fan and bracket on a corner (its corner fans come in four colours of their own; `palette/cursor.py` draws them body and outline like the rest), on the line between two tiled windows the fan of the window whose half of the gap the pointer is in, and the plain arrow on the outer gaps, where nothing moves. Hyprland only shows a resize cursor on what it counts as a border, and never while a button is down unless the resize is its own, so `widgets/zones/edges.py` keeps one transparent layer surface per monitor whose input region is exactly the strips where a press is zones' (worked out by the rule that decides the press, `tiles.Scene`), and asks for the cursor there; a drag begun on it keeps the pointer, and so the cursor, until the button comes up. A menu hanging over a gap still gets its clicks: the strips step aside while a menu holds the pointer. **Even out:** double-click the gap between two tiled windows, or press `Super+=` (`digitalis equalize`, also in the window menu), and the workspace's tiled windows are shared out evenly, as a double-click on a splitter does in Terminator: three in a row get a third each, and a pane that is split the other way counts as one. Hyprland's IPC shows no layout tree, so `widgets/zones/tiles.py` works the rows and columns out from where the windows are and finds which window's resize moves which split by trying each one, a few pixels there and back in a single batch that never reaches the screen. Floating windows, tab groups and pseudotiled windows keep their sizes; a workspace with a fullscreen or maximized window is left alone. `Super+Shift`+arrow gives that half (left, right, top, bottom); the same arrow again fills the screen (maximized: the bar and gaps stay, not fullscreen), and from there an arrow goes to a half. With other tiled windows on the workspace the half goes through the layout and they share the other half (two of them stacked beside a left or right half, side by side under a top or bottom one); a window alone floats into it. A pointer that was on the window goes with it, so it keeps the focus. New windows always open in front: a tiled window would open under a floating one, so a window that was snapped to a half while alone joins the layout in its half when another opens beside it, and a new window that would still be mostly hidden floats, centred, in front (a second one a step down and right of the first). A window opened on a workspace you aren't looking at gets the same care when you go there. **Closing** is instant: the window is gone at once and its neighbours glide into its place. `Super+Alt+G` turns the gaps between windows off and on (remembered). Fullscreen is instant: variable refresh is off, because switching it on re-initialised the panel for a second. A window that goes fullscreen under a still pointer has the pointer's position resent once it settles: Hyprland doesn't send it, and when the app learnt it seconds later YouTube took that for a mouse move and brought its controls back. (Brave's "press Esc" bubble sometimes staying until the mouse moves is Brave's own bug.)

### Drag zones

`widgets/zones`

Drag a window (by its title bar, or `Super`+drag) and an overlay shows where it can land. A side edge gives that half (it catches the pointer 28 px out and holds it until it is 64 px away, so a drop that wobbles still lands), a corner gives a quarter and the top edge (the bar) fills the screen. Just under the bar sits a layout strip: halves, ⅓ + ⅔, ⅔ + ⅓, three columns, quarters, top/bottom, a centred ⅔ column and fill. Hover a tile (anywhere over it, or just under the strip, picks its nearest cell) and let go. With other tiled windows there, the window, floating or not, reshapes the layout (moved to the root split, turned and swapped as needed, ratio set) and the preview says `SPLIT`. Cells a split can't make, or a window alone, float the window there (`FLOAT`). The bar's hover panels stay shut while you drag across it. A floating window snapped this way gets its own size back when you drag it out again. **Split and nest, like Foxglove's panels:** a window dragged over another (tiled) window splits it on the side the pointer is nearest, so splits nest, and the window underneath says what a drop would do right now. A tiled window goes back into the layout wherever it is let go, so its preview is there at once: the target outlined, the half it gives up lit and named (`LEFT ½`, `SPLIT · GHOSTTY`), following the pointer from side to side. A floating window stays floating unless you hold it still over the target for 0.45 s. Until then the target shows a fainter hint (its outline, the nearest half tinted, a `HOLD TO SPLIT` chip whose rail fills as the hold runs), and letting go leaves the window floating where it is; held, the hint becomes the full preview and a drop splits. The hold stays because letting a floating window go on top of tiled ones is how you put it somewhere, and that must never rearrange them. A window flicked across others on its way to an edge or the strip (over 800 px/s) shows nothing on them. Hyprland has no drag events, so the daemon watches the focused window (20 Hz, ~0.03 ms a look): a drag is a window keeping its place relative to the moving pointer, so a window a key moved never shows the overlay. A `Super`+drag ends the moment the button comes up (two binds that consume nothing report the left button). The title-bar plugin swallows its own button, so while you hold a title-bar drag still the daemon nudges the pointer 3 px to learn whether the button is still down. Push into the bar to fill the screen; a drag let go anywhere, the bar included, ends there, however fast. (The bar sits on the layer under windows, waybar's default: the title-bar plugin ignores a button released over a layer above windows, and a window flicked into a bar up there stayed stuck to the pointer.) The zone taken is the one where the button came up, and a floating window let go with its title bar in the bar's band is moved back out. `digitalis zones off` turns it off.

### Overview

`widgets/overview` (`Super+Tab`, three fingers up)

Like Task View: this workspace's windows fly from their places into a grid over a dimmed screen, each with its app icon and title, and along the bottom every workspace with windows is a live miniature (this one underlined) next to a + for a new one. Rest the pointer on a workspace and the grid shows its windows; click it to go there (or Down past the last row, Left / Right, Enter). Click a window (or arrows / Tab and Enter) to go to it: the keyboard is handed back first, the window focused and the pointer put on it where it was on the card. Middle-click, its ✕ or Delete closes it; typing searches the windows of every workspace; Esc or a click on the backdrop goes back, and the windows fly home. A workspace switch underneath closes it. **Rearranging, as in GNOME's overview:** drag a window onto a workspace to move it there (onto the + for a new one; the card shrinks to a tile above the pointer so the target stays readable), or onto another window of its workspace to swap the two (tiled windows trade places in the layout, floating ones trade places and sizes); let go anywhere else and it goes back. `Shift+1…0` sends the lit window to that workspace, scrolling or `PageUp`/`PageDown` looks through the workspaces, and cards cast soft shadows, the lit one lifting toward you. Pictures come from Hyprland's toplevel export protocol (the one window sharing uses), through a small Wayland client in plain Python, all windows in one batch (~30 ms). Resident, so it opens at once. More keys: Space does what Enter does, `Ctrl+W` (or `Ctrl+Q`) closes the lit window and `Ctrl+Backspace` clears the search; while a search is being typed, `Shift+1…0` type their characters instead of sending the window. Tiled windows swap only on the workspace that is on screen, and a workspace's label in the strip shortens to its number when the tiles get narrow.

### Menus

`widgets/menu`

Every menu is the same card, the bar's panels made into a list: the mode's slanted tab and a short status in the head, a search line, rows under small-caps headings with their key caps on the right, and a foot that says where you are and which keys work. The launcher (`Super`, `Super+Space`: **APPS**, **RUN** and **WINDOWS**, `Ctrl+Tab` between them), window options (`Super+M`), the control menu (`Super+Shift+T`), the power menu (`Super+Escape`), clipboard history (`Super+V`), the emoji picker (`Super+.`), Ollama's models and the cheat sheet all use it. It is resident, so a menu is on screen within a few milliseconds of its key (the key writes one word to a FIFO; nothing is started), and it is idle otherwise. The same keys everywhere: type to filter, `↑` `↓` (they wrap), `PgUp` / `PgDn`, `Ctrl+Home` / `Ctrl+End`, `Tab`, `Enter`, `Esc`; the key that opened a menu closes it, and so does a click outside it. The search field is a real text field (`Ctrl+A`, `Ctrl+V`, `Ctrl+Backspace`, `Home` / `End`). The selection follows the pointer once the pointer moves, so a menu that opens under a resting pointer keeps the row the keyboard would pick. What is on now (the mode, the wallpaper scene, a loaded model) is marked with a check; a row that leads to another menu has a chevron and the card stays up for it. The emoji picker reads GTK's own emoji table, lists the ones you used last first, and copies the emoji (it also types it when `wtype` is installed). The rows of the window, control, power and clipboard menus are written in `bin/digitalis` (`MENUS`); other programs can show a menu of their own through `RUN/menu.sock`. Rows of your own go at the end of the control menu: `~/.config/digitalis/menu.local.json` (not in the repo) is a list of rows, each a `label` with `do`, its steps (`["spawn", "command", "arg", …]` or `["digitalis", "subcommand", …]`), and optionally a `section` (else **Local**), `hint`, `glyph` and `caps`; a row that isn't that is left out.

### Cheat sheet

`widgets/keys` (`Super+/`)

Every bind, live from Hyprland, grouped as in `binds.conf`: the action on the left, its key caps on the right. Type to filter (a key, an action or a section), arrows to move (the list glides), Enter or a click runs it; a second `Super+/` closes it. It is one of the menus, so it opens at once; while they aren't running, `digitalis keys` opens the same sheet on its own.

### Keyboard

`widgets/kbd`

Driver for the MSI MysticLight 26-zone keyboard (USB `0db0:1605`), which no Linux tool supports yet. Effects are layers you can combine: backgrounds (flow, solid accent, breathe, rainbow, CPU heat) and, on top, wave, music and key presses, with brightness and speed. It sends only volatile commands and never writes the keyboard's flash. Experimental: see below.

### Bar, menus, notifications

Waybar is a flat app bar: an accent tab for the logo, an underline on the active workspace, what's playing on the left, and on the right every readout in one shape, a dim small-caps label and its value (`CPU 6%`, `WED 09 DEC 05:49`), in groups split by a hairline: AI, system, links, devices, date and time. Colour only ever means state: dim for off or idle, the theme's warn and error for attention, the accent only while charging. It holds a steady 30 px (no reload on a mode switch, no emoji in titles to stretch it), and everything clickable lifts the same way on hover (the mode tab and ⏻, which are accent fills, brighten instead). It never runs off the screen: when it fills up (many windows, tray icons), the media title gives way first, then the workspace tabs, so the mode tab and ⏻ always stay visible. Each workspace tab shows its number and a small icon per window; a terminal whose title starts with a symbol shows that symbol instead, so a Claude Code session reads ✳ while it waits for you and ◐ while it works (steady, since Claude only animates its spinner while focused), live from any workspace. The tabs are our own (Waybar's workspaces module has no limit, and enough windows pushed the clock off the screen): a tab steps down as room runs out, the quiet ones first and the one you are on last. Up to five windows show one icon each; then one icon per app with a small count (`01 ▣³ ◍`, four apps, then `+N`); then just the number and how many windows (`01 ⁷`); last, the empty tabs go. Rest the pointer on a tab for the list of its windows; click goes there, scrolling steps through the workspaces. Workspaces on show on another monitor get a grey underline, the special ones (`SH` the drop-down terminal, `SC` the scratchpad) appear while they are open, and any workspace past 10 shares one last tab. Every icon is as tall as the digits (13 device pixels at 1.25×) and centred on them, with the same gap between any two: Font Awesome's and Material Design's icons are drawn to different heights, so each has its own size and rise, measured on the live bar (`widgets/common/tabs.py`). One thread of the bar's supervisor (`digitalis bar`) follows Hyprland's event socket and writes each tab's line; the bar's modules only follow those files (with GNU tail, which waits on inotify), so nothing polls but the re-measure of the bar while its tabs are short of room. Over a fullscreen window the bar is covered: `Super+Z` brings it forward, and `Super+Z` again puts it away. It is the same bar, not a copy: waybar's SIGUSR1 toggles it between its two modes, and the config makes the second one the overlay layer (the one layer Hyprland draws above a fullscreen window) with everything else the same, so waybar moves the surface it has, in about 3 ms (50 ms from the key), with no fade (the bar's layer rule has `no_anim`), and nothing under it moves. It goes back down by itself the moment it is in view anyway (the window closed or left fullscreen, another workspace), so it is never left on the overlay layer, where the title-bar plugin drops drags over it. Put away while the window is still fullscreen, the bar goes back behind it, blurred behind a terminal's glass as before, at once. Hyprland sets a layer that moves under a fullscreen window to invisible and never shows it again there, but shows one that is newly mapped; so for that step a small shim loaded into waybar (`widgets/bar/waybar-remap.c`, built by `digitalis bar` with the system's C compiler into `~/.cache/digitalis`) has gtk-layer-shell map the same window afresh instead of moving it: the same bar, nothing reloaded. Without a compiler the bar runs without it, and stays hidden behind the fullscreen window until that ends. With nothing fullscreen the key only makes sure the bar is in its place. What's playing sits on the left behind previous / play-pause / next buttons; click the title to go to the window playing it. A title too long for its space glides through it and back, a pixel at a time with soft edges, holding still while a fullscreen window hides the bar. The bar works like a menu bar, with panels instead of tooltips (`widgets/quick`, resident, so they open in a frame). Click a readout, or rest the pointer on it a moment (0.65 s), and its panel drops under it; slide along the bar and the panel follows, the card gliding to its new size and place while the contents cross-fade; move away and it is gone in a sixth of a second. Every panel is built ahead and reads on worker threads (even the battery, whose first read wakes the embedded controller for ~100 ms), so nothing waits on a panel. A peeking panel leaves the rest of the screen alone (no keyboard grab, clicks around it reach your windows). Click the readout and it takes the keyboard too (Tab, arrows, Esc). Using a peeking panel leaves it peeking, so a slider drags from the first press (taking the keyboard in the middle of a press used to drop the drag: a slider had to be clicked, then dragged); a text field takes the keyboard the moment it has the focus (the Wi-Fi password, a colour's name). Either way it closes as soon as the pointer is on neither the panel nor the bar's readouts; clicking the readout again, Esc or a click elsewhere close it as well. Three things keep it open without the pointer: a panel opened with a key (`Super+A` and the like) until the pointer has been on it, which it shows with an accent edge; a text field you are typing in (a Wi-Fi password, a colour's name); and a button still held, so a slider can be dragged past the panel's edge. Closing a panel never changes what is in front: with the dropdown workspace up (`` Super+` ``) it stays up, and after a workspace switch the focus is on the workspace you see. In a pinned panel Tab moves through its controls and Left / Right open the neighbouring panel:

  - **CLAUDE** (opt-in: `digitalis claude-usage on`): your plan's weekly limit in %, as Claude Code's own status line reports it. `on` makes `bin/claude-statusline` Claude Code's status line command (a status line of your own is kept and still shown, and `off` puts it back): Claude Code hands it the limits whenever a session refreshes its status line, and it keeps them for the bar, which updates at once. No credentials are read and nothing is asked of anyone; with no Claude Code session since login there is no reading, and an old one says how old it is. The **AI** panel shows the weekly limit and the 5-hour window while it applies, each with its reset time and which one will stop you first, plus the local models in Ollama with an unload button. Click: Claude Code in a terminal.
  - **LLM**: the loaded Ollama model. Click: opencode in a terminal (focused if it is already open).
  - **CPU, MEM, TEMP, GPU**: one module, so it's one target: the **System** panel (CPU history, load and temperature, memory and swap, disk, the dGPU's state and clients read without waking it, network throughput). Each value takes its own warn or error colour; GPU reads `off` asleep, `on` awake and unused, or its load. The load is nvidia-smi's, and any question to the driver starts its 5 s countdown to sleep over, so the readouts ask while the card is busy, when the processes holding it change, and otherwise once every 30 s (`widgets/common/dgpu.py`). Hyprland holds it open for good (its EGL lists NVIDIA's card too), and asking every few seconds kept it awake from the first moment anything woke it. Click: btop, brought here and focused if it's already open.
  - **NET**: the download and upload rates on the default route (`NET ↓340K ↑12K`, or `off`). Panel: Wi-Fi on/off and networks. Connect with a password field; the password goes in on stdin, never on a command line. A connection that fails says why, and a saved network whose password no longer works asks for it again.
  - **BT**: always shown (`on`, `off` or how many devices are connected). Panel: power, paired devices with battery, and scan and pair. Both replace the tray applets.
  - **VOL**: now playing, then output and input sliders with mute, the devices, and per-app volume. Music and video get a slot each (Spotify and music sites in one, YouTube and other video in the other), each showing the most recently started player. Click the title to go back to its window (the browser switches to the tab when it can), or use the buttons to play, pause and skip. Hovering the media title shows the same slots. A slot only appears while something of its kind is playing or paused.
  - **BRT** and the mode tab: brightness, mode, wallpaper scene, screen FX, gaps and performance mode.
  - **BAT** and **⏻**: battery and draw, power profile, and lock, sleep, log out, reboot and shut down. The ones that end the session ask twice: the first click arms the button (it reads SURE? for 3 s) and the second does it, a double-click included. From the keyboard the second press counts only after a short pause, so Enter held down (it repeats) never arms and confirms in one go. The power menu (`Super+Escape`) asks once more too, with Cancel first. The power key opens that menu: by itself logind powers the machine off on a short press, open work and all, so the session holds it off the key (as GNOME does). A warning comes at 20, 10 and 5% of battery (the last two stay until dismissed or the charger is in); UPower puts the laptop into hybrid sleep at 2%.
  - **KBD**: keyboard lighting: effect, brightness and speed.
  - **Your own** (optional): a readout and a panel for something of yours, on the left in the group of what's playing, right after the title. A program of yours writes one line of JSON to `$XDG_RUNTIME_DIR/digitalis/local.json` whenever its reading changes (`{"alt": "LABEL", "text": "value", "class": "idle"}`: `idle` and `off` are dim, `warn` and `crit` take the theme's colours) and the bar draws it like every other readout, following the file as it follows the workspace tabs: nothing written, nothing shown. Its panel is `~/.config/digitalis/quick.local.py` (not in the repo), Python run with the panels' own names that defines `Local`: a `Panel` with a `title`, the `word` its readout starts with, and a `width` if not 400. It is built from the same pieces as the panels here, steps with Left / Right after **MEDIA**'s, and is read when the panels start; one that fails to load is left out and says why in `quick.log`.
  - **Clock**: the **TIME** panel, a calendar with week numbers and a do-not-disturb switch for notifications.

Waybar has no hover events, so a thread follows Hyprland's cursor position against the bar's layout, read from its accessibility tree over plain D-Bus (each call with a timeout; only waybar is asked, so no stuck app can stall it). It does nothing over a fullscreen window, and once every screen is off or under one it stops asking for the pointer until that changes. The audio, network, Bluetooth, system, time (with gnome-clocks installed) and AI panels keep a link to the full app for the rare case; display, power and lighting are complete as they are. Brightness goes through logind (`digitalis brightness up|down|set`, and `dim`/`restore` for hypridle's dimming), so it needs no root or `video` group. Idle timing lives in the POWER panel (`digitalis idle`): on battery the screen dims a minute before the lock (5 min by default), goes off a minute after it, and the laptop sleeps after 30 min. Plugged in, by default nothing dims, locks, blanks or sleeps by itself: a watcher holds a systemd idle inhibitor while the charger is in, and on unplug the battery timings start counting. Closing the lid still sleeps (logind). The menus are one card ([Menus](#menus)) and mako shows cards. The volume, brightness, microphone and caps-lock keys show a small card of our own (`widgets/osd`): the mode's slanted tab, the figure, and a meter of twenty slanted segments (one per 5 %; dimmed while muted, the figure in the warning colour above 100 %). It is resident and warmed up at login, so a press only has to draw: the card is drawn about 15 ms after a volume key and 7 ms after a brightness key (10 ms or so more when it has to appear first), the first press after login or a mode switch included. The volume keys do their own work (`config/hypr/scripts/hwkeys.sh`: `wpctl`) and tell the card what to show; the brightness keys hand the step to the card, which already holds a logind connection, and fall back to `digitalis brightness` when it isn't running. So the keys work either way, and the card is started again for the next press. It reads its colours from the palette file and watches it, so it follows a mode switch and the hue slider live and is never restarted. The volume keys stop at 100 %; above that (set in an app), volume-up leaves the level alone rather than pulling it down. Text smaller than 14 px always uses `fg_dim` or `fg` (APCA Lc ≥ 60); `muted` is for disabled controls and other-month days only.

### Lock, boot and login

The lock screen is the login screen, with its rain falling (`widgets/lock`, `digitalis lock`; hypridle runs it for every `loginctl lock-session`: Super+L, the idle timeout, before sleep). The same backdrop, glyph strips and rules of the rain as the greeter's extension (`boot/gdm/rain/sim.js`, ported), stepped 25 times a second from the frame clock, so it stops costing anything while the screen is off; the same glass panel as the login prompt, its title row carrying a slanted LOCKED tab and the mode as the bar names it, the avatar (yours, from AccountsService or `~/.face`, else the login's own), your name, the password field, the login's "Sorry, that didn't work. Please try again." with its wiggle after a wrong password, and the caps-lock warning; a desktop window's shadow round the panel and not under it; the date and time at the top and the DIGITALIS plate at the foot, where the login screen has them. It locks through ext-session-lock (GTK 4's session-lock library from gtk4-layer-shell, `gir1.2-gtk4sessionlock-1.0`): a window on every monitor, and the compositor keeps the session locked whatever happens to the process. Locking comes first: it never waits for its pictures (the newest drawn stand in while the mode's are drawn), and should it fail to lock or die while locked, `digitalis lock` starts hyprlock in its place (with its pictures, else the spare `hyprlock-safe.conf`, which needs nothing), which Hyprland allows (`misc:allow_session_lock_restore`). Super+L goes straight to it when hypridle isn't running. The password goes to PAM on a thread of its own, in a conversation the screen takes part in: what PAM says shows as it comes, and a second question (a one-time code) is asked in the same field; only PAM_SUCCESS unlocks, and a check that never answers gives the field back after 30 s. The service is `/etc/pam.d/digitalis-lock` (installed by `install.sh`: the system's common-auth, without `login`'s nologin check and failure delay), else hyprlock's. GTK keeps what is typed in memory that is never swapped out, and the bytes handed to PAM are zeroed afterwards (Python's own copies can't be). Unlike the boot screens it follows the desktop's mode: `boot/lock.py` draws its pieces with the boot screens' own functions (backdrop, strips, the rain's first frame, title row, plate, colours) into `~/.config/digitalis/current/lock/<colours>/` on every mode switch, in the background in under a second (kept for the last six; the hue slider draws only where it settles), and a lock that finds them missing draws them first. `python3 widgets/lock/lock.py --preview --art DIR` shows it in an ordinary window, without locking and without PAM. The boot splash plays dense code rain (one to three streams per column, a slow synthetic pulse, no spectrum) behind a graphite card with a slanted SYSTEM START tab and a segmented progress bar. Shutting down or restarting, the bar runs the other way: it starts full and drains from its right end like a charge running out (quick, then slower). Booting or shutting down, nothing else moves on the bar: no light runs over its empty part. While booting, a small unfocused terminal under the card (JOURNAL) scrolls the units systemd has just started, the newest brightest: systemd tells plymouth each one as it comes up, and sends nothing while stopping them, so a shutdown has no log. It is set in the system's JetBrains Mono (`fonts-jetbrains-mono`; plymouth runs as root and sees no one's own fonts, and the theme names the font so the initramfs carries it from the first line). GRUB and the GDM login screen show one picture, the splash's first frame, at the same brightness: the generator writes every stream's starting state into the Plymouth script, so the rain behind the GRUB menu is the frame the splash starts to move from (`boot/generate.py verify` rebuilds that frame from the files Plymouth gets and checks that both pictures match it everywhere outside their panels). All of them, and the lock screen, use one panel: a focused desktop window, measured off a real Ghostty (the terminals' graphite at their 60% opacity, the active border, the corner and shadow, and a title bar: the opaque strip every window has, carrying a slanted tab that says what the panel is and the mode as the bar names it). The loading bar is the desktop's meter, slanted segments with a gap between them. In the wordmark the slanted mark stands exactly as tall as the capitals and on the same lines, and the login and lock plates centre its ink. GRUB and the greeter cannot blur, so the light blur behind the glass is baked into their pictures (in GRUB the whole panel is: it draws only the entries, the countdown and the bar, a slanted strip that shows through a mask of segment-shaped holes); the splash's card has moving rain behind it, so it is the same graphite a little denser (72%) with no blur. The art is drawn for the panel's own mode (`install/boot.sh --size WxH` to choose another; without a mode it can read, GRUB keeps its own look). On a hybrid laptop (Intel or AMD driving the panel, NVIDIA beside it), so that the splash starts once, `install/boot.sh` sets `UseSimpledrm=0` in `/etc/plymouth/plymouthd.conf`: the initramfs then carries the panel's display driver and plymouth waits for it while GRUB's picture stays up, instead of starting on the firmware's framebuffer and going black when the driver takes over (a dracut drop-in keeps the NVIDIA driver out of the initramfs); on other machines both are left as Ubuntu has them. GRUB's settings go in `/etc/default/grub.d/99-digitalis.cfg`, never in `/etc/default/grub`. Behind the login screen the rain keeps falling, for as long as it is up: a greeter-only GNOME Shell extension (`boot/gdm/rain`, installed with the login screen) steps the splash's sprites from the same first frame. The same extension gives the sign-in panel the desktop's window shadow (`boot/gdm/rain/shadow.js`): St's own box-shadow is a gaussian painted under the box as well, so through the panel's glass it darkened everything behind it into a black block with a halo; cairo draws Hyprland's curve instead (range 18, power 3, offset 6, round the panel and not under it), following the panel as it grows and hiding with it. Shell drops an extension that fails, and the still is what shows then (a failing shadow leaves the rain, and the other way round). The rain steps on a timer just above Shell's redraws: at idle priority it stood still for 200-490 ms whenever a modifier key was pressed (Shell's caps-lock warning animates on every modifier change, and at 240 Hz its redraws left an idle timer no turn). Before Linux starts, every boot entry clears GRUB's screen to the plain first frame (`boot/grub/05_digitalis`): the menu's last frame, its countdown at 0, used to stay in the framebuffer Linux takes over and flash up as the login screen took the display. GRUB's terminal box is set in pixels and its picture is the first frame cut to that box, so the cleared screen is the first frame exactly. The login screen is layered over Yaru rather than replacing it. The password prompt (polkit, for pkexec and anything else that asks for an administrator) is our own agent, `widgets/auth`: the screen dims under a console card with an AUTHENTICATE tab, what is asking, and one password field (Enter, Esc; a wrong password shakes and asks again). `digitalis auth stock` goes back to hyprpolkitagent. The boot screens follow SODIUM by default; `install/boot.sh --mode current` follows the desktop. A start-up sequence in the style of NVIDIA's SDK Manager runs a system check at login.

### Screenshots and recording

`widgets/snap` (`Print`)

Press Print and the screen freezes under a GNOME-style toolbar: Selection (drag, use the handles, arrow keys nudge), Screen or Window (hover, click), with a show-pointer toggle. Enter captures, Esc cancels. Screenshots go to `Screenshots` in your Pictures folder (wherever `xdg-user-dirs` puts it, localised) and the clipboard; click the notification to open one. The frozen frame is your screen pixel for pixel. Press V (or Record) to record an MP4 to `Screencasts` in your Videos folder, encoded on the CPU (x264) so it starts at once; the GPU toggle (G, remembered) switches to hardware encoding (gpu-screen-recorder if installed, else wf-recorder on the VA-API of the GPU that drives the screens (Intel or AMD), else NVENC, which may take a moment to wake the RTX); the bar shows a red dot and the time while it runs, and Print or a click on that stops it. Resident from login, so it opens in about 90 ms. Options in `~/.config/digitalis/snap.json` (encoder, codec, fps, audio, backend).

### Terminal

Ghostty and kitty (and Terminator, themed too), with Terminator's keys in all three: `Ctrl+Shift+C`/`V` copy and paste, `Ctrl+Shift+T` a tab, `Ctrl+Shift+O` / `E` split top/bottom / side by side, `Alt+arrows` between splits, `Ctrl+Shift+W` closes a split, `Ctrl+Shift+X` zooms it, `Ctrl+Shift+F` finds; middle-click pastes the selection (a selection goes to the primary selection only; Ctrl+Shift+C puts it on the clipboard, whose history Super+V keeps on disk), and Ghostty has a right-click menu. Your own settings go in files the mode switch never rewrites, read last: `~/.config/ghostty/local`, `~/.config/kitty/kitty.local.conf`, and `~/.zshrc.local` (or `~/.zshrc.d/*.zsh`). Your login shell; with zsh (`chsh -s /usr/bin/zsh`), a Starship prompt of slanted segments, fastfetch (its swatches are the mode's own colours, not the terminal's sixteen: the accent's steps, the greys, warning and error, in slanted ribbons joined like the prompt's segments), btop, cava, MangoHud and a Neovim colour scheme, each in the mode's colours. Ghostty, kitty and Terminator share one opacity (60%, over a one-pass blur: the wallpaper reads through behind the text, softened) and padding (`[term]` in `palette/spec.toml`). Use Ghostty 1.4 or newer: 1.3, which Ubuntu 26.04 ships, draws at twice the size on a fractionally scaled screen and shrinks it, a third more GPU on every frame ([mkasberg/ghostty-ubuntu](https://github.com/mkasberg/ghostty-ubuntu) packages 1.4 for 26.04). Ghostty 1.4 stops drawing while the compositor says its window is suspended, and Hyprland before 0.55 leaves the window it focuses on a workspace switch believing it still is: the terminal you came back to stayed frozen until its focus changed. `digitalis thaw` (`widgets/thaw`, started with the session) has Hyprland send that window its state again, a few hundredths of a second after the switch and with nothing to see, and exits at once on a Hyprland that has the fix. When the cursor jumps (3 or more cells, or 2 or more lines) Ghostty draws a short smear in the accent from where it was, which shrinks into the cursor in 160 ms (`templates/ghostty-trail.glsl`). It has a cost: with any custom shader Ghostty redraws the focused window 125 times a second, moving or not, and each redraw has Hyprland composite the glass and its blur again (a focused terminal keeps the iGPU about 100% busy with it, 47% without). So it runs only while the charger is in, and performance mode turns it off as well; kitty's own trail costs only while the cursor moves. btop is pointed at its theme by two lines in `~/.config/btop/btop.conf` (`color_theme`, `theme_background`; your other settings stay, and a theme you picked yourself is left alone), and Neovim loads `digitalis` from `~/.config/nvim/plugin/digitalis.lua` unless your own config already chose a colorscheme. Syntax colours come from the accent and graphite scales, so no mode shows another mode's hue. Claude Code gets a theme too (`~/.claude/themes/digitalis.json`, picked with `/theme` as **Digitalis**): its thinking spinner, permission prompts and suggestions wear the accent and follow every mode switch live. In Ghostty and kitty what is already on screen changes with the mode as well: the prompt, the shell's highlighting, `eza` listings and the greeting name their colours by palette slot (the accent in 17-21 and 23, the greeting's greys in 7, 238 and 244, which the terminal configs set to the mode's colours; `templates/ghostty`), and a terminal recolours what it has printed in a slot when the slot changes. The greeting there names no mode, since printed text can't change (the bar names it); in other terminals it still does. Text an app printed in a 24-bit colour keeps that colour, as does everything in a terminal that can't set those slots (Terminator, where the prompt uses 24-bit colours). A running Neovim reloads its colour scheme.

### GTK apps, icons and cursor

GTK 3 and 4 apps get `Digitalis-<mode>` (rewriting the theme an app is using doesn't restyle it, so a custom hue alternates between `Digitalis-custom` and `Digitalis-custom-b`, and IRIDIUM has one theme per hue, `Digitalis-rainbow-<hue>`: each new hue is a theme to switch to), Ubuntu's Yaru-dark with its hard-coded Ubuntu orange (checks, switches, selection, progress) and green (suggested buttons, level bars) moved onto the mode's accent, its reds and yellows onto the mode's error and warn, and its greys onto the mode's graphite (`palette/gtktheme.py`; it only replaces Yaru-dark, never a theme you picked). Window close buttons light in the accent. libadwaita apps take the accent from `~/.config/gtk-4.0/gtk.css`. GTK's interface font is the palette's (Inter 11; GNOME's default, Adwaita Sans, isn't installed and every GTK app fell back to Noto Sans), and what an app gets when it asks for `sans-serif`, `system-ui` or `monospace` (web pages, toolkit defaults) is Inter and JetBrainsMono too (`templates/fontconfig.conf`). While the title bars are on, apps that draw their own header bar (Calculator, Files, Settings) leave their close button out: there is one in the title bar already (GNOME's `button-layout`; only changed from a stock value, and put back when the title bars are off). Folders wear the accent too: Papirus draws its folders in two dozen colours and links the plain names to the blue ones, so each mode gets `Digitalis-Papirus-<colour>`, a small icon theme that inherits Papirus-Dark and links only the folder and place icons to the Papirus colour nearest the accent (`palette/icons.py`; orange, green, violet, cyan and pink for the five fixed modes, the nearest of the rest for IRIDIUM's hue of the moment or a custom one). GTK apps follow it live; Qt apps and the launcher read it when they start. It only replaces Papirus-Dark, never an icon theme you picked. The cursor is Bibata Modern Classic recoloured per mode: a graphite body with an accent edge, anti-aliasing kept, the busy spinner in shades of the accent (`palette/cursor.py`, pure Python, ~0.3 s the first time a mode is used, cached after; `digitalis cursor status`). It changes at once, under the pointer too, even on the custom slider while you drag it, at its full size (Hyprland draws a new theme only when an app asks for another shape, so the shape is asked for again: by the panel under the pointer, or by a one-frame invisible surface, `widgets/common/recursor.py`). Over a window's border it shows which way a drag there resizes: Bibata's four edge arrows and four corner brackets, one each. Apps read one fixed theme name, `Digitalis-Cursor`, a link to the current one, so they never reload their cursors on a switch (GTK 3 reloading them is what crashed the bar). Without Bibata the cursor stays as it was.

### Performance mode

(`Super+Shift+G`, or automatic with `gamemoderun`)

Turns off blur, shadows, animations, screen effects and Ghostty's cursor smear, pauses the wallpaper and freezes the keyboard on a steady colour. Everything comes back when the game exits.


## Install

```sh
git clone https://github.com/ctitus1/digitalis ~/digitalis
~/digitalis/install/install.sh --dry-run   # what it would do, changing nothing
~/digitalis/install/install.sh             # asks for sudo once
```
It checks it is on Ubuntu 26.04, installs the packages (`install/packages.txt`: the core, then the
optional ones, which `--no-extras` leaves out), the fonts (pinned releases, checked against their
SHA-256), links the configs (anything of yours at a target is kept as `*.pre-digitalis.<time>`; a
`~/.zshrc` of your own is left alone), renders the mode, and installs the lock screen's PAM service
(`/etc/pam.d/digitalis-lock`). The boot and login screens (GRUB, Plymouth, GDM) are themed only with
`--with-boot`, which shows `install/boot.sh --dry-run` first. What it changed is recorded in
`~/.local/state/digitalis/install.state`, which `install/uninstall.sh` reads.
Then log out, choose **Hyprland** from the gear on the login screen, and log in. GNOME stays as a fallback session.
Optional, from inside Hyprland: `install/plugins.sh` (window title bars; hyprexpo's workspace grid is installed with them, unbound; Ubuntu's prebuilt plugins, nothing to compile).

### Supported

| | |
|---|---|
| OS | Ubuntu 26.04 LTS (x86_64). Package names, the GDM login screen and dracut are Ubuntu's. |
| Hyprland | 0.53.x, the version 26.04 ships. The config is Hyprland's `.conf` format: 0.54 renamed a few options and dispatchers, 0.55 added Lua, 0.57 reads no `.conf` at all. The session says once per login when it runs on another version, and `hyprctl configerrors` lists what that version rejects. |
| GPUs | Any. Hybrid laptops (Intel or AMD drawing the desktop, NVIDIA beside it) keep the NVIDIA card asleep until something asks for it. |
| Optional | Claude Code, Ollama, an MSI MysticLight keyboard, Steam: their readouts and panels show only when they are there. |

### Hardware

Nothing in the repository names a machine. What depends on the hardware is found when the templates
are rendered (at install, at every login and mode switch), from sysfs, without waking a sleeping GPU
(`widgets/common/hw.py`; `python3 widgets/common/hw.py` prints what it found):

- **GPUs**: the one wired to the built-in panel (else the one the firmware booted on) draws the desktop;
  a second one sits beside it. `~/.config/hypr/cards/igpu` and `dgpu` point at them, and
  `AQ_DRM_DEVICES` is set only on a machine with two (`digitalis gpus igpu|both`). The bar's GPU
  readout, the console and the start-up check name them as the driver does ("RTX 5090").
- **Power**: a desktop without a battery counts as plugged in; laptops read their adapter.
- **Sensors and backlight**: the CPU's package sensor (Intel coretemp, AMD k10temp), the panel's
  backlight (firmware, then platform, then raw).
- **Keyboard layout**: the system's (GNOME's input sources, else `/etc/default/keyboard`), written to
  `~/.config/digitalis/current/input.conf`.
- **Monitors**: each at its preferred mode, at the scale Hyprland judges from its size.

A machine's own lines go in `~/.config/hypr/local.conf`, which is untracked and sourced last. The
laptop this was built on (an MSI with a 2560×1600 240 Hz panel and an ISO key labelled `\ |`) has:

```ini
monitor = eDP-1, 2560x1600@240, 0x0, 1.25
monitor = , preferred, auto-right, 1
device {
    name = at-translated-set-2-keyboard
    kb_file = ~/.config/hypr/digitalis.xkb   # the ISO key beside AltGr types \ |, as printed
}
```

The keyboard's protocol, zone-to-key map and how it was measured are in `docs/keyboard/` (with tools to re-measure it).

One-time setup for keyboard lighting (MSI MysticLight laptops), from a terminal:

```sh
~/digitalis/install/keyboard.sh         # asks for your password once (sudo, or a polkit dialog without a terminal)
```
It adds a udev rule so your user can talk to the keyboard's lighting controller; nothing else needs root
afterwards. Until then the KBD panel keeps your choice of effect and says it isn't set up. See
[Keyboard lighting](#keyboard-lighting-experimental) for the first test.

## Keys

`Super+/` lists every bind live; pick one and press Enter to run it. The keys you know from Ubuntu and
Windows work too. The essentials:

| Keys | Action |
|---|---|
| `Super` (tap) · `Super+Space` | launcher: apps, `Ctrl+Tab` for a command or a window (press again to close it) |
| `Super+Return` · `Ctrl+Alt+T` · `Super+Shift+Return` | terminal (Ghostty) · the same · kitty |
| `Super+E` · `Super+B` | files · browser |
| `Alt+Tab` · `Alt+Shift+Tab` | next · previous window on this workspace (hold Alt and keep tapping Tab) |
| `Super+M` · `Super+Tab` (or three fingers up) | window options · the overview: this workspace's windows, every workspace below |
| `Super+`` ` | drop-down terminal |
| `Super+T` · `Super+Shift+T` | next mode (SODIUM → RADIUM → ARGON → NEON → LITHIUM → IRIDIUM, then saved ones) · Digitalis menu |
| `Super+W` · `Super+Shift+W` | wallpaper on/off · next wallpaper scene |
| `Super+D` · `Super+A` | system console · quick settings (the sound panel; the bar has the others) |
| `Super+Z` | show / hide the bar over a fullscreen window (a game, a film) |
| `Super+X` · `Super+Shift+X` | next screen FX (Off, CRT, Bloom, Chromatic, Glitch) · screen FX off |
| `Super+Shift+G` · `Super+Ctrl+B` | performance mode · replay the start-up sequence |
| `Super+Q` or `Alt+F4` · `Super+F` · `Super+Shift+F` · `Super+G` | close · fullscreen · maximize · float / tile |
| `Super+C` · `Super+O` · `Super+P` · `Super+J` | centre a floating window · pin it on every workspace · pseudotile · flip the split |
| `Super+Ctrl+G` · `Super+Alt+Tab` · `Super+Alt+G` | group windows as tabs · next tab in the group · gaps on / off |
| `Super+=` (or double-click the gap between two windows) | even out the tiled windows |
| `Super+←↑→↓` (also `Super+H` left, `Super+K` up) · `Super+Ctrl+←↑→↓` | move focus · resize |
| `Super+Shift+←↑→↓` · `Super+Alt+←↑→↓` | the window to that half (same arrow again: fill the screen) · swap |
| `Super+1…0` · `Super+Shift+1…0` · `Super+PgUp`/`PgDn` (or `Super+[` / `]`, `Super`+scroll) | workspace · send to workspace · previous / next workspace |
| `Super+S` · `Super+Alt+S` | scratchpad · send to scratchpad |
| `Super+V` · `Super+.` | clipboard history · emoji (copied; also typed when `wtype` is installed) |
| `Print` · `Super+Shift+S` (or `Super+Shift+P`) · `Shift+Print` · `Super+Print` (or `Alt+Print`) · `Ctrl+Alt+Shift+R` | capture overlay (stops a recording) · the overlay, straight to a selection · whole screen · focused window · open in record mode |
| `Super+Shift+C` | colour picker (the hex goes to the clipboard) |
| `Ctrl+Shift+Esc` | task manager (btop) |
| `Super+L` · `Super+Escape`, `Ctrl+Alt+Del` or the power key · `Super+Shift+R` | lock · power menu (log out, reboot and shut down ask once more) · reload Hyprland |
| `Super+N` · `Super+Shift+N` | dismiss every notification · bring the last one back |

The launcher's search field works like any text field: `Ctrl+A` selects it all (typing then replaces
it), `Ctrl+V` and `Shift+Insert` paste, `Ctrl+Backspace` deletes a word, `Home`/`End` move, `Esc`
closes. With nothing typed the apps you open most come first. Typing ranks the best match first (the
name, then a word in it, then keywords, the program and the description; `frfx` finds Firefox), and in
**RUN** `Shift+Enter` runs the command in a terminal. The search finds what GNOME's
would: `files` → Files, `terminal` → Ghostty, `settings` → GNOME Settings (outside GNOME its Displays
and Keyboard pages don't apply: that's the bar and `binds.conf`), `screenshot`, `downloads` and the other
folders, `shutdown`. Files open in GNOME's default apps (Text Editor, Image Viewer, Papers…) unless you
pick another. These entries, the default apps and Files bookmarks for Screenshots and Screencasts come
from `install/desktop.sh` (run by the installer; run it again after installing an app, e.g. a video player).

The keyboard belongs to what is in front. The drop-down (`Super+``) and the scratchpad (`Super+S`) are
layers over the desktop: opened, the keys go to a window on them or, while they have none (the
drop-down's terminal still starting, its last window closed), to nothing, never to the window
underneath; each stays up when its last window goes, until its key closes it. What is behind them
dims (the windows, their title bars and borders, and the live wallpaper), but the bar doesn't: it
stays in front, usable, with its panels, over an open scratchpad or drop-down as over the desktop;
`Super+Z` is only for a fullscreen window, on the desktop or on the scratchpad or drop-down. A
menu, the launcher, the overview, the console, the capture overlay, the password prompt or a pinned
bar panel owns the keyboard while it is up: only the binds marked `u` in `binds.conf` work (the
menus' own keys, the hardware keys, lock and power, screenshots, notifications, the mode and effect
keys), every other key goes to it, a Super combo that gets there types nothing, and the window
behind it shows as it is, without the keyboard (its border goes out). So `Super+Q`, `Super+F`,
`Super+drag` or a workspace key never reaches a window behind a layer.

How, with Hyprland's public interfaces only (`widgets/common/modal.py`): the wallpaper takes no
pointer input, so Hyprland lets go of the keyboard when a layer opens with nothing to focus. A
layer of ours taking the keyboard puts Hyprland's binds in the `modal` submap. A window that still
has the keyboard while something else is in front (an empty scratchpad opened with the pointer
resting on the bar, where Hyprland's refocus stops) puts them in `void`: keys reach nothing, and
only what acts on no window works (the scratchpad and drop-down keys, desktops, starting apps, the
universal binds). Windows behind an open scratchpad or drop-down are tagged `digitalis-under` and
dim by window rules, instead of Hyprland's `dim_special`, which dimmed the bar with them (the bar
stays on the bottom layer, where the title-bar plugin ends a drag let go over it); the window behind
a layer holding the keyboard is tagged `digitalis-behind`. The widgets keep the submap in step
themselves; `digitalis modal` runs the watcher that keeps it and the tags current on Hyprland's
events and drops what a widget that died left behind, `digitalis modal status` says who holds the
keyboard, and `Super+Ctrl+Escape` leaves either submap by hand should anything ever keep it.

The layout is US with one change (`config/hypr/digitalis.xkb`): the `\ |` key beside AltGr types `\`.
It's the ISO key (keycode 94), which xkb's US layout types as `<`.

## Keyboard lighting (experimental)

```sh
~/digitalis/install/keyboard.sh     # the one-time setup step (see Install)
digitalis kbd test                  # zone 0 lights in the accent for 2 s, then all zones go accent
digitalis kbd bench                 # measures the real frame rate
digitalis kbd flow+music           # layers joined by +: flow solid breathe rainbow heat | wave music keys
digitalis kbd toggle keys           # one layer on or off; `off` for none, `stop` ends the daemon
digitalis kbd brightness 70         # and speed 0-100 (50 is normal)
```

Or use the **KBD** panel on the bar, which toggles each layer. Backgrounds mix evenly with each other; the
layers on top add light in the accent, and while they are busy the
background ducks under them, coming back when they go quiet. Toggled layers fade in and out.
MSI's own lighting can't be handed back (these commands override it until the next power cycle), so
there is no "stock" choice: `stop` ends the daemon and the last frame stays.
The keyboard-light key (F8) dims the board in the embedded controller, in 20% steps, without telling
Linux: no key event, no report from the RGB controller, and `msi-ec` doesn't support this board's EC
(`1824EMS1.108`). It scales whatever Digitalis sends, so the panel's brightness can't follow it; the
two multiply.
The zone layout was measured on this board (each zone lit in turn and filmed): 12 LEDs across the top
three key rows and 14 across the bottom three, with A, S and D on their own. W has no zone of its own:
it only takes a colour sent to the whole board, which every key shows for a moment too, so it follows
the board while the board is one colour and otherwise holds its colour (the accent, after a mode
switch; IRIDIUM's glide never moves it, which flashed the board). Colours land instantly, so the
effects animate at up to 30 fps.
`keys` reacts to typing without reading the keyboard device: while it runs, it adds non-consuming
Hyprland binds that post only the patch of the keyboard that was hit (two key rows by about two
keys, three to nine keys each), never the key itself, and removes them when it stops. The ripple
starts from the middle of that patch, placed with the measured key centres (so numpad + ripples from
between 9 and 6), and is drawn on the keys: each LED shows the keys it lights.
The protocol comes from sibling MSI controllers (OpenRGB issue #4852 tracks this one), so the first run is a test.
Changes are lost at power-off. The keyboard then boots into whatever was last saved in Windows or firmware.

## Games, sims, GPUs

- The desktop runs on the Intel iGPU, so the RTX 5090 sleeps until something asks for it (`GPU off` in the bar).
- Proton/DXVK games pick the 5090 automatically. For native OpenGL games and sim tools, use the Steam launch option `prime-run gamemoderun %command%`. For anything else, use `prime-run <app>`.
- External monitors hang off the 5090's ports. Run `digitalis gpus both`, then log out and back in. `digitalis gpus igpu` goes back to battery mode.
- Java GUIs (MATLAB, many sim tools) get `_JAVA_AWT_WM_NONREPARENTING=1` so they don't render grey.
- MangoHud in game: `Shift_R+F12`.

## How theming works

1. `palette/spec.toml` defines the five built-in modes in OKLCH (IRIDIUM and custom ones come from one hue) (custom ones come from one hue at run time), the fonts and what the terminals share.
2. `python3 palette/build.py` writes `palette/digitalis.toml` and a contrast report, checks all 360 custom hues, rebuilds the style sheet and exits 1 if any check fails.
3. `digitalis theme <mode>` renders every file in `templates/` (listed in `templates/manifest.toml`), using `{{token|filter}}` substitution. All of them are rendered before any is written, so a broken template stops the switch with the desktop as it was; an unknown token or filter is an error, not a silent leftover.
4. It writes them to `~/.config/digitalis/current/` or straight into app config dirs, each swapped in whole. A file of yours that was there first is kept once as `<name>.pre-digitalis`. One switch runs at a time (a lock), so two in a row never interleave.
5. It hot-reloads Hyprland, Waybar, mako, kitty, Ghostty, Claude Code, the wallpaper, the console and the keyboard, and switches the GTK theme, the icon theme and the cursor to the mode's. A cava you run in a terminal reloads its colours; the visualisers' own audio is never interrupted.

To theme a new app, add a template and a manifest line. Templates name tokens (`primary`, `surface`, `fg_dim`…), never hex: even the black of window shadows is a token (`shadow`). The rules the tokens follow are written at the top of `palette/spec.toml`:

- **Text**: `fg` for body, `fg_dim` for secondary text, `primary_text` for accent text. `muted` is for placeholders and disabled text only.
- **Solid accent**: `primary_fill` under an `on_primary` label (`primary_hover` under the pointer). `primary` is for lines, borders and the cursor.
- **Selection**: selected text is `fg` on `selection`; the selected row of a list is `fg` on `primary_soft` with an accent bar. A solid fill marks the one active tab or the default action, never a selection.
- **Type**: families, the base size and the letter-spacing of small-caps tags are `fonts.*` tokens; sizes that are part of one design (a menu row's 13.5 px label) stay in its template.

`digitalis render` re-renders the files for the current mode and nothing else; `digitalis apply` sets the cursor and the GTK, icon and btop themes.
Personal Hyprland tweaks go in `~/.config/hypr/local.conf`, which is untracked and sourced last.

## Undo

```sh
~/digitalis/install/uninstall.sh --dry-run    # what it would take out
~/digitalis/install/uninstall.sh              # asks before it starts; --yes doesn't
```
It takes out what the installer and the session put in, and only that: the links into the repo
(the newest `*.pre-digitalis*` backup goes back in each one's place), the generated GTK, icon and
cursor themes, the GNOME settings it changed (back to what they were before the first install),
the launcher entries, default apps and Files bookmarks, the user units it disabled, the keyboard's
udev rule, the lock screen's PAM service, and (asked separately) the boot and login screens
(`install/boot.sh --undo`; backups in `/var/backups/digitalis/`). Packages stay installed. GNOME
stays selectable at login throughout. If the login screen ever fails to appear, switch to a text
console with Ctrl+Alt+F3, sign in, and run `~/digitalis/install/boot.sh --undo login`.

## Troubleshooting

- **Logs:** each resident widget logs to `$XDG_RUNTIME_DIR/digitalis/<name>.log` (appended, with a
  line at each start, so the end of a run that crashed stays readable); `digitalis status` prints the
  state as JSON; `python3 ~/digitalis/widgets/common/hw.py` prints the hardware it found.
- **Hyprland:** `hyprctl configerrors` lists what Hyprland rejected (on a version other than 0.53,
  see Supported). Hyprland 0.53 sometimes crashes on its way out at a log out or reboot; it leaves
  a report in `/var/crash` and costs nothing else.
- **A key does nothing:** a menu or panel holds the keyboard (`digitalis modal status`);
  `Super+Ctrl+Escape` hands it back.
- **The screen won't lock:** `$XDG_RUNTIME_DIR/digitalis/lock.log` says why; hyprlock takes over when
  the lock screen can't lock.

## Commands

`digitalis help` prints this list; `digitalis COMMAND --help` prints one command's lines. Wrong arguments print a usage line and exit 2 without changing anything.

| Command | What it does |
|---|---|
| `theme [orange\|green\|purple\|blue\|pink\|rainbow\|custom\|NAME\|toggle\|reload]` | render every template and hot-reload the apps (`toggle`: the next mode; SODIUM, RADIUM, ARGON, NEON, LITHIUM and IRIDIUM work as names) |
| `theme hue 0-359` · `theme save NAME [HUE]` · `theme remove NAME` · `theme list` | a custom accent from one hue; keep it as a named mode |
| `fx [off\|crt\|phosphor\|chroma\|glitch\|cycle]` | full-screen shader (`phosphor` shows as Bloom, `chroma` as Chromatic) |
| `wall [lidar\|highway\|rain\|soundbar\|on\|off\|toggle\|cycle\|restart]` | the live wallpaper and its scene |
| `kbd LAYER[+LAYER..]` · `kbd off` · `kbd toggle LAYER` · `kbd stop` · `kbd brightness\|speed 0-100` · `kbd status\|test\|bench\|probe` | keyboard lighting |
| `cursor [status]` · `lock` · `lockart [build]` · `render [MODE]` · `apply` | build and show the mode's cursor · lock the screen · whether the lock screen has its pictures for the mode (build: draw them now) · re-render the templates for the current mode, files only · set the cursor and the GTK, icon and btop themes |
| `overview [toggle\|open\|close\|restart]` · `snap l\|r\|u\|d` · `equalize` · `zones [on\|off\|toggle\|restart]` · `gaps [on\|off\|toggle]` | the overview · a window to a half · even out the tiled windows · drag zones · gaps |
| `launcher [apps\|run\|windows]` · `win` · `keys` · `menu` · `power` · `clip` · `emoji` · `llm` | the launcher · window options · cheat sheet · control menu · power menu · clipboard history · emoji picker · Ollama models |
| `quick PANEL` · `quick close` · `hud` | a bar panel (`audio display network bluetooth power calendar lighting system ai media`) · the system console |
| `shot [region\|screen\|window\|record\|stop]` | the capture overlay |
| `btop` · `agent opencode\|claude` · `media focus` | one terminal tool each, opened or brought here · the window playing the bar's media |
| `perf [on\|off\|toggle]` | performance mode |
| `brightness [up\|down\|set PCT\|get\|dim PCT\|restore]` | panel brightness through logind |
| `idle [lock 2m\|5m\|10m\|30m\|never]` · `idle sleep 15m\|30m\|1h\|2h\|never` · `idle ac awake\|same` · `idle apply` | idle timing. `idle apply` also starts the session's watch (`idle watch`, log in `$XDG_RUNTIME_DIR/digitalis/idle.log`): it holds the charger's stay-awake and the power key, warns on a low battery, and within 30 s starts again a wallpaper, bar, hypridle, drag zones or other resident part that has died (not one you stopped: `wall off`, `zones off`, `osd stop`) |
| `gpus [igpu\|both]` · `status` · `bootseq` | which GPUs the desktop opens · the current state as JSON · the start-up sequence |
| `peek` | the bar over a fullscreen window: show it, or put it away (`Super+Z`) |
| `session` · `bar` · `osd [restart\|stop]` · `thaw [restart\|stop]` · `menus [start\|restart\|stop]` · `auth [start\|restart\|stock]` · `waybar MODULE` · `claude-usage [on\|off]` | what the session itself runs: the login start-up, the waybar supervisor, the volume / brightness indicator, the resident menus, the password prompt, the bar's modules |

State lives in `~/.config/digitalis/state.json` and `themes.json`. Both are checked when read: a value of the wrong type or outside its choices falls back to its default, so a damaged file can't stop the session. The resident widgets and the supervisors are single-instance (a lock each under `$XDG_RUNTIME_DIR/digitalis/`), so pressing a key twice or logging in while one starts never gives two.

## Docs

- `docs/style/`: the style sheet. Rebuild it with `python3 docs/style/build.py`.

## Licence

GPL-3.0-or-later (`LICENSE`). Digitalis ships no third-party files; the cursors, icons and GTK
themes it recolours on your machine, the fonts it installs and the methods it follows are credited
in `THIRD_PARTY.md`.
