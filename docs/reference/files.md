# Files

Every file that Digitalis reads or writes, starting with the ones that are yours: it reads those last and never writes over them, so they survive every
update and every change of mode.

## Your own files

| File | Is for | Takes effect |
|---|---|---|
| `~/.config/hypr/local.conf` | Screens, keyboard layout, touchpad, shortcuts, window rules | When you save it |
| `~/.config/ghostty/local` | Ghostty | `Ctrl+Shift+R` in Ghostty, or its next start |
| `~/.config/kitty/kitty.local.conf` | kitty | Its next reload or start |
| `~/.config/mako/local` | [Notifications](../guides/settings.md#move-the-notifications-or-keep-them-longer): where, how long, and every other option of mako | `digitalis theme reload` |
| `~/.config/digitalis/bar.local.json` | [The bar](../guides/settings.md#give-the-clock-seconds): the clock's format, [readings of your own](../guides/extend.md#a-reading-on-the-bar), and a place, options or `false` (hidden) for its parts, or `only` those to keep | `digitalis bar restart` |
| `~/.config/digitalis/templates/` | [Colours for more apps](../guides/theme-an-app.md), and your own versions of the built-in templates | `digitalis theme reload` |
| `~/.zshrc.d/*.zsh`, then `~/.zshrc.local` | zsh, in the order of their names | In every new shell |
| `~/.config/digitalis/menu.local.json` | Rows for the [Digitalis menu](../guides/extend.md#a-row-in-the-digitalis-menu) and the [Power menu](../guides/extend.md#a-row-in-the-power-menu) | When you open the menu |
| `$XDG_RUNTIME_DIR/digitalis/local.json` | [A reading on the bar](../guides/extend.md) | With every line your program writes |
| `~/.config/digitalis/quick.local.py` | [A panel, or a part of one](../guides/extend.md) | When the panels start, as at login. It's Python that runs as you: only code you trust |
| `~/.config/digitalis/wall/looks/*.glsl` | [Wallpapers, effects and layers](../guides/write-an-effect.md) | When you open the wallpaper manager |
| `~/.config/digitalis/snap.json` | [Recording options](settings.md#recording). The capture toolbar keeps its choices here too | When you open the toolbar |

The installer creates `local.conf` if there is none. The others are yours to create. `digitalis doctor` names a mistake in the ones for notifications,
the bar, templates, menus and wallpapers. If you kept a `~/.zshrc` of your own, the two zsh places work once that file
[loads the one from Digitalis](../guides/terminal.md#set-up-zsh-and-the-prompt).

Hyprland reads `local.conf` after its other files, and then what is switched on: performance mode, a screen effect, no gaps, and what you chose for the
[second screen](../guides/second-screen.md#set-the-resolution-and-scale). So a switch counts while it's on, and your own gaps, corners, blur and
animations are back when it's off.

Any of these can be a link into a folder of dotfiles, and so can `state.json` and `themes.json`: a change goes through the link. What a template writes
(its `out`) can't: the link is set aside, and a file takes its place.

`~/.config` has to be your configuration folder: if `XDG_CONFIG_HOME` points elsewhere, unset it before you install.

[Shortcuts, window rules, the touchpad and the keyboard layout](../guides/shortcuts-and-input.md) all go in `local.conf`, in the format of Hyprland
<!--n:hyprland-->0.53<!--/n-->. The keys are written there as in [`binds.conf`](../../config/hypr/binds.conf), with `SUPER` for `$mod`.

What was in the way when you installed Digitalis is [beside its old place](../guides/troubleshooting.md#a-setting-you-had-before-is-gone).

## What Digitalis remembers

To move to another computer, take `~/.config/digitalis/` with you, the wallpaper library, and any originals that the library only points to. While the
desktop runs, change these through the menus or the [commands](commands.md), not in the file. [Saved settings](settings.md) lists what is in
`state.json`, and [Library files](wallpapers.md#library-files) what is in the library.

<!-- facts: files place="kept" -->
| File | What it is |
|---|---|
| `~/.config/digitalis/state.json` | The settings: mode, wallpaper, effects, gaps, keyboard lighting, idle times, screens, GPUs |
| `~/.config/digitalis/themes.json` | The custom hue, IRIDIUM's hue and your saved modes |
| `~/.config/digitalis/games.json` | Steam games kept off the discrete GPU, and those already dealt with on each account |
| `~/.config/digitalis/boots` | How many start-up checks have named the first keys, up to three. Without this file, the next one ends with the welcome card |
| `~/.config/digitalis/claude-statusline.json` | The status line Claude Code had before, while its usage is on the bar |
| `~/.config/digitalis/wall/reels/*.json` | One playlist each |
| `~/.config/digitalis/wall/manager.json` | Whether you've waved away the offer of a faster video decoder |
| `~/.local/share/digitalis/wall/library.json` | The wallpaper library's index, with the files it's to ignore |
| `~/.local/share/digitalis/wall/media/*` | The library's copies, in `videos` and `models`, and what you put there yourself |
| `~/.local/state/digitalis/install.state` | What the installation changed: GNOME's settings before, packages, services, bookmarks. The uninstaller reads it |
| `~/.local/state/digitalis/window-buttons` | GNOME's layout of the window buttons, while a Hyprland session has set another |
| `~/.local/state/digitalis/menu.json` | Which apps you use, what you picked for a search, and your last emoji |
| `~/.local/state/digitalis/claude-usage.json` | The last reading of your Claude limits |
| `~/.local/state/digitalis/claude-refresh-off` | The version of Claude Code that can't report them by itself |
| `~/.local/state/digitalis/no-graphics-driver` | What draws in place of a graphics driver, while there is none |
| `~/.local/state/digitalis/events.jsonl` | When a part of the desktop stopped and was started again. `digitalis doctor` reads it |
| `~/.local/state/digitalis/autostart.json` | The programs at login that you've been told of |
| `~/.local/state/digitalis/clipboard/*` | The entries of the clipboard history that you keep |
| `~/.zsh_history` | Commands, shared between shells |
<!-- /facts -->

The clipboard history is on disk too: up to 500 entries, and of pictures the newest 250 MB, kept by `cliphist`.

## Generated files

Digitalis writes these from [templates](../../templates/manifest.toml) and replaces them at a change of mode, so what you change in them is lost. Use
your own files above, or [write a template](../guides/theme-an-app.md).

### Inside `~/.config/digitalis/current/`

<!-- facts: files place="current" -->
| File | What it is | Made from |
|---|---|---|
| `hyprland.conf` | Colours and borders of Hyprland | [`hyprland-colors.conf`](../../templates/hyprland-colors.conf) |
| `waybar.css` | Colours of the bar | [`waybar-colors.css`](../../templates/waybar-colors.css) |
| `ghostty-trail.glsl` | The trail behind Ghostty's cursor | [`ghostty-trail.glsl`](../../templates/ghostty-trail.glsl) |
| `ghostty-pace.css` | How often the terminal in front is drawn while the trail is on | [`ghostty-pace.css`](../../templates/ghostty-pace.css) |
| `hud.css` | The system console and the bar's panels | [`cards.css`](../../templates/cards.css), [`hud.css`](../../templates/hud.css) |
| `menu.css` | The menus and the cheat sheet | [`cards.css`](../../templates/cards.css), [`menu.css`](../../templates/menu.css) |
| `wall-manager.css` | The wallpaper manager and the Screens window | [`cards.css`](../../templates/cards.css), [`wall-manager.css`](../../templates/wall-manager.css) |
| `fzf.sh` | Colours for fzf, bat, eza and what zsh highlights as you type | [`fzf.sh`](../../templates/fzf.sh) |
| `shaders/crt.frag` | The screen effect CRT | [`shaders/crt.frag`](../../templates/shaders/crt.frag) |
| `shaders/phosphor.frag` | The screen effect Bloom | [`shaders/phosphor.frag`](../../templates/shaders/phosphor.frag) |
| `shaders/chroma.frag` | The screen effect Chromatic | [`shaders/chroma.frag`](../../templates/shaders/chroma.frag) |
| `shaders/glitch.frag` | The screen effect Glitch | [`shaders/glitch.frag`](../../templates/shaders/glitch.frag) |
| `starship-slots.toml` | The prompt for Ghostty and kitty, in colours by number, so that printed ones follow the mode | [`starship.toml`](../../templates/starship.toml) |
| `fastfetch-slots.jsonc` | The greeting for Ghostty and kitty, in colours by number. It leaves the mode's name out, because printed words can't change | [`fastfetch.jsonc`](../../templates/fastfetch.jsonc) |
| `env.conf` | The session's environment | [`hypr-env.conf`](../../templates/hypr-env.conf) |
| `plugins.conf` | The title bars | [`hypr-plugins.conf`](../../templates/hypr-plugins.conf) |
| `snap.css` | The capture toolbar | [`cards.css`](../../templates/cards.css), [`snap.css`](../../templates/snap.css) |
| `rhythmbox.css` | Rhythmbox, over its GTK theme | [`rhythmbox.css`](../../templates/rhythmbox.css) |
| `palette.json` | The colours and fonts of every mode, for the widgets | [`render.py`](../../lib/digitalis/render.py) |
| `bar-mode.json` | The mode's name on the bar | [`palette.py`](../../lib/digitalis/palette.py) |
| `fx.conf` | The screen effect that is on | [`effects.py`](../../lib/digitalis/effects.py) |
| `perf.conf` | Performance mode | [`effects.py`](../../lib/digitalis/effects.py) |
| `gaps.conf` | Window gaps | [`effects.py`](../../lib/digitalis/effects.py) |
| `ghostty-smear` | Whether Ghostty's cursor leaves its trail | [`effects.py`](../../lib/digitalis/effects.py) |
| `display.conf` | What the second screen shows, its resolution and scale | [`display.py`](../../lib/digitalis/display.py) |
| `input.conf` | The keyboard layouts, and what you changed in GNOME's mouse, touchpad and typing settings | [`render.py`](../../lib/digitalis/render.py) |
| `gpu.conf` | Which graphics cards Hyprland opens | [`gpu.py`](../../lib/digitalis/gpu.py) |
| `egl/*` | On hybrid NVIDIA systems, the link to Mesa's driver | [`gpu.py`](../../lib/digitalis/gpu.py) |
| `lock/*` | The lock screen's pictures | [`lock.py`](../../lib/digitalis/lock.py) |
<!-- /facts -->

### In the apps' own folders

<!-- facts: files place="config" -->
| File | What it is | Made from |
|---|---|---|
| `~/.config/ghostty/config` | Ghostty: colours, font, padding and keys | [`ghostty`](../../templates/ghostty) |
| `~/.config/kitty/kitty.conf` | kitty: colours, font, padding and keys | [`kitty.conf`](../../templates/kitty.conf) |
| `~/.config/mako/config` | Notifications | [`mako`](../../templates/mako) |
| `~/.config/starship.toml` | The shell's prompt | [`starship.toml`](../../templates/starship.toml) |
| `~/.config/btop/themes/digitalis.theme` | btop's colours | [`btop.theme`](../../templates/btop.theme) |
| `~/.config/cava/config` | cava, the visualiser in a terminal | [`cava`](../../templates/cava) |
| `~/.config/MangoHud/MangoHud.conf` | The readings over a game | [`mangohud.conf`](../../templates/mangohud.conf) |
| `~/.config/gtk-3.0/gtk.css` | What GTK 3 apps add to their theme | [`gtk.css`](../../templates/gtk.css) |
| `~/.config/gtk-4.0/gtk.css` | GTK 4 and libadwaita apps | [`gtk.css`](../../templates/gtk.css), [`gtk4-vars.css`](../../templates/gtk4-vars.css), [`gtk4-apps.css`](../../templates/gtk4-apps.css) |
| `~/.config/gtk-4.0/settings.ini` | Letters on whole pixels in GTK 4 apps, so that thin strokes stay visible at a scale such as 1.25 | [`gtk4-settings.ini`](../../templates/gtk4-settings.ini) |
| `~/.config/qt6ct/qss/digitalis.qss` | The shapes of Qt apps | [`qt.qss`](../../templates/qt.qss) |
| `~/.config/qt6ct/qss/digitalis-up.xpm` | Its small arrow up | [`qt-up.xpm`](../../templates/qt-up.xpm) |
| `~/.config/qt6ct/qss/digitalis-down.xpm` | Its small arrow down | [`qt-down.xpm`](../../templates/qt-down.xpm) |
| `~/.config/qt6ct/qss/digitalis-check.xpm` | Its tick | [`qt-check.xpm`](../../templates/qt-check.xpm) |
| `~/.config/qt6ct/qss/digitalis-dash.xpm` | Its dash, for a box that is half ticked | [`qt-dash.xpm`](../../templates/qt-dash.xpm) |
| `~/.config/qt6ct/qss/digitalis-dot.xpm` | Its dot, for the one picked of several | [`qt-dot.xpm`](../../templates/qt-dot.xpm) |
| `~/.config/qt6ct/colors/digitalis.conf` | The colours of Qt apps | [`qt6ct-colors.conf`](../../templates/qt6ct-colors.conf) |
| `~/.config/fastfetch/config.jsonc` | The greeting in a new terminal | [`fastfetch.jsonc`](../../templates/fastfetch.jsonc) |
| `~/.config/nvim/colors/digitalis.lua` | Neovim's colours | [`nvim-digitalis.lua`](../../templates/nvim-digitalis.lua) |
| `~/.config/nvim/plugin/digitalis.lua` | Puts them on when Neovim starts, unless your own settings picked others | [`nvim-plugin.lua`](../../templates/nvim-plugin.lua) |
| `~/.config/waybar/style.css` | The bar's shapes and spacing | [`waybar-style.css`](../../templates/waybar-style.css) |
| `~/.config/waybar/config.jsonc` | What stands on the bar, and what a click does | [`waybar-config.jsonc`](../../templates/waybar-config.jsonc) |
| `~/.config/qt6ct/qt6ct.conf` | Qt's style, icons and fonts | [`qt6ct.conf`](../../templates/qt6ct.conf) |
| `~/.config/terminator/config` | Terminator's colours. Its keys stay its own | [`terminator`](../../templates/terminator) |
| `~/.config/fontconfig/conf.d/50-digitalis.conf` | What sans-serif, system-ui and monospace mean, in web pages too | [`fontconfig.conf`](../../templates/fontconfig.conf) |
| `~/.config/hypr/hypridle.conf` | When the screen dims, locks and goes off, from your idle times | [`idle.py`](../../lib/digitalis/idle.py) |
| `~/.config/hypr/plugins.conf` | The plugin for title bars, if you have them | [`plugins.sh`](../../install/plugins.sh) |
| `~/.config/hypr/cards/*` | Links to the graphics cards by name, `igpu` and `dgpu` | [`gpu.py`](../../lib/digitalis/gpu.py) |
<!-- /facts -->

The [idle times](../guides/lock-and-sleep.md#choose-when-it-locks-and-sleeps) and the [title bars](../guides/windows.md#get-title-bars) have pages of
their own.

### Elsewhere

<!-- facts: files place="elsewhere" -->
| File | What it is | Made from |
|---|---|---|
| `~/.icons/default/index.theme` | The pointer, for apps that aren't told one by name, such as Steam | [`cursor-default.theme`](../../templates/cursor-default.theme) |
| `~/.claude/themes/digitalis.json` | Claude Code: spinner, prompts and suggestions. It picks up a change as it runs | [`claude-theme.json`](../../templates/claude-theme.json) |
| `~/.local/share/gtksourceview-5/styles/digitalis.xml` | Text colours in Text Editor | [`sourceview.xml`](../../templates/sourceview.xml) |
| `~/.local/share/gtksourceview-4/styles/digitalis.xml` | The same for editors on GTK 3 | [`sourceview.xml`](../../templates/sourceview.xml) |
| `~/.local/share/libgedit-gtksourceview-300/styles/digitalis.xml` | The same for gedit | [`sourceview.xml`](../../templates/sourceview.xml) |
| `~/.local/share/rhythmbox/plugins/digitalis/digitalis.py` | The Rhythmbox plugin that loads it and adds the volume slider | [`rhythmbox-plugin.py`](../../templates/rhythmbox-plugin.py) |
| `~/.local/share/rhythmbox/plugins/digitalis/digitalis.plugin` | The plugin's name and description | [`rhythmbox.plugin`](../../templates/rhythmbox.plugin) |
| `~/.local/share/themes/Digitalis-*` | GTK themes | [`gtktheme.py`](../../palette/gtktheme.py) |
| `~/.local/share/*gtksourceview-*/styles/digitalis-*.xml` | Text colours in Text Editor and gedit, one for each built-in mode, so that a running one follows | [`looks.py`](../../lib/digitalis/looks.py) |
| `~/.local/share/icons/Digitalis-Papirus-*` | Folder icons | [`icons.py`](../../palette/icons.py) |
| `~/.icons/Digitalis-Cursor` | A link to the present pointer, one of `~/.icons/Digitalis-Cursor-*` | [`cursor.py`](../../palette/cursor.py) |
| `~/.local/share/fonts/digitalis/*` | Fonts, downloaded | [`fonts.sh`](../../install/fonts.sh) |
| `~/.local/share/applications/digitalis-*.desktop` | Entries for the launcher | [`desktop.sh`](../../install/desktop.sh) |
| `~/.local/share/applications/org.gnome.Ptyxis.desktop` | A copy that hides the second terminal entry in Hyprland | [`desktop.sh`](../../install/desktop.sh) |
| `~/.local/share/applications/*.desktop` | On hybrid NVIDIA systems, copies of a few game launchers' entries that let them see both cards | [`desktop.sh`](../../install/desktop.sh) |
<!-- /facts -->

## Files shared with other apps

Digitalis changes a line or two in these and leaves the rest, which is yours. So don't restore a whole backup without looking at what has been added
since.

<!-- facts: files place="shared" -->
| File | What it is | From when |
|---|---|---|
| `~/.config/btop/btop.conf` | Theme and background, if you were on the default or the Digitalis ones | btop's next look at it |
| `~/.config/gtk-3.0/bookmarks` | Links to screenshots and recordings in Files | The installation |
| `~/.claude/settings.json` | `statusLine`, while Claude usage is on the bar. If this is a link, the file it leads to | Its next refresh |
| `~/.config/BROWSER/PROFILE/Preferences` | `browser.custom_chrome_frame` is `false` if you never chose, and only with title bars | The browser's next start |
| `userdata/ACCOUNT/config/localconfig.vdf` | In Steam's folder, on hybrid NVIDIA systems: `prime-run` in the games' launch options | Steam's next start |
<!-- /facts -->

The bookmarks are for [screenshots and recordings](../guides/capture.md), and Steam's file has the [launch options of your games](../guides/games.md).

Beside each `localconfig.vdf`, `.pre-digitalis` is the file as it was at first and `.digitalis-prev` the one before the last change. Quit Steam before
you put one back.

## Linked files

These are links into the repository, which is why it has to stay where it is. To edit one is to edit the checkout, and the next update will trip over
it: use [your own files](#your-own-files).

<!-- facts: files place="linked" -->
| File | What it is |
|---|---|
| `~/.config/hypr/hyprland.conf` | Hyprland's main settings |
| `~/.config/hypr/binds.conf` | The shortcuts |
| `~/.config/hypr/rules.conf` | Window rules |
| `~/.config/hypr/hyprlock.conf` | The same file, for a `hyprlock` that you start yourself |
| `~/.config/hypr/hyprlock-safe.conf` | hyprlock, for when neither of the lock screens of Digitalis starts |
| `~/.config/hypr/digitalis.xkb` | The keyboard map |
| `~/.config/hypr/scripts` | What the shortcuts call |
| `~/.config/gamemode.ini` | GameMode switches performance mode |
| `~/.config/xdg-desktop-portal/hyprland-portals.conf` | Which portal answers apps |
| `~/.config/systemd/user/xdg-desktop-portal-gnome.service` | Lets GNOME's portal start outside GNOME, for the accent colour |
| `~/.local/bin/digitalis` | The command |
| `~/.local/share/bash-completion/completions/digitalis` | What Tab offers after `digitalis` in bash |
| `~/.local/bin/prime-run` | Starts a program on the NVIDIA card |
| `~/.zshrc` | The shell settings, if you had none |
<!-- /facts -->

One leads elsewhere: `~/.local/share/applications/hyprland-mimeapps.list` points to GNOME's default apps,
`/usr/share/applications/gnome-mimeapps.list`. What you've chosen yourself in `~/.config/mimeapps.list` counts before it.

## System files and backups

Only these are outside your home folder. [The installer and the uninstaller](../start/install.md) look after them, and
[Troubleshooting](../guides/troubleshooting.md) helps if you can't log in.

<!-- facts: files place="system" -->
| File | What it is |
|---|---|
| `/etc/pam.d/digitalis-lock` | How the lock screen checks your password |
| `/etc/sysctl.d/60-digitalis-inotify.conf` | How many inotify instances each user may have, if there were few |
| `/etc/udev/rules.d/70-digitalis-mysticlight.rules` | Access to the keyboard's lighting |
| `/boot/grub/themes/digitalis/*` | The boot menu's look |
| `/etc/grub.d/05_digitalis` | Loads it |
| `/etc/default/grub.d/99-digitalis.cfg` | The boot menu's settings |
| `/usr/share/plymouth/themes/digitalis/*` | The boot splash |
| `/etc/plymouth/plymouthd.conf` | One setting, `UseSimpledrm`: the splash waits for the graphics driver, where it has to |
| `/etc/dracut.conf.d/90-digitalis-kms.conf` | Puts that driver into the start-up image, for the same reason |
| `/usr/share/gdm/dconf/95-digitalis` | The login screen's picture, accent and font |
| `/usr/share/gdm/dconf/96-digitalis-rain` | Turns its rain on |
| `/usr/share/gnome-shell/extensions/digitalis-rain@digitalis/*` | The rain behind the login screen |
| `/usr/share/icons/Digitalis-Cursor-Login/*` | Its pointer |
| `/usr/local/share/fonts/digitalis/*` | Its fonts |
| `/var/lib/digitalis/boot.state` | Which boot splash you had before |
| `/var/backups/digitalis/TIMESTAMP/` | System files from before each change to boot or login |
<!-- /facts -->

## Cache and runtime files

Everything here can be made again. The runtime folder goes when you log out, so copy a log first if you need it.

<!-- facts: files place="cache" -->
| File | What it is |
|---|---|
| `~/.cache/digitalis/waybar-remap.so` | The bar's helper, compiled here |
| `~/.cache/digitalis/atlas*.png` | Pictures of the characters that fall |
| `~/.cache/digitalis/yaru-dark-*.css` | Yaru's styles, before their new colours |
| `~/.cache/digitalis/wall/*` | Converted videos, prepared models and previews |
| `~/.cache/digitalis/wall/setup.json` | What the check of the video decoder found |
| `~/.cache/zcompdump` | zsh's completion |
<!-- /facts -->

The runtime folder is `$XDG_RUNTIME_DIR/digitalis`, or `~/.cache/digitalis/run` if the session has none.

<!-- facts: files place="runtime" -->
| File | What it is | Written by |
|---|---|---|
| `*.pid` | The process ID of each program that stays running | [`proc.py`](../../lib/digitalis/proc.py) |
| `*.lock` | Held by the program it's named after, or by whoever is changing the thing it's named after | [`proc.py`](../../lib/digitalis/proc.py) |
| `*.start` | Taken in turn by those who would start that program | [`proc.py`](../../lib/digitalis/proc.py) |
| `*.only` | Held by the one menu, or the one cheat sheet, that may be open | [`menu.py`](../../widgets/menu/menu.py) |
| `*.off` | You stopped this one, so nothing starts it again by itself | [`proc.py`](../../lib/digitalis/proc.py) |
| `*.sock` | Where a widget takes its orders | [`runfiles.py`](../../widgets/common/runfiles.py) |
| `*.fifo` | The same, for the menus and the volume card: one word a line, and no answer | [`residents.py`](../../lib/digitalis/residents.py) |
| `*.log` | What each program reports | [`residents.py`](../../lib/digitalis/residents.py) |
| `ws/*` | For each screen's bar: tabs, media buttons, brightness and hidden readings | [`tabs.py`](../../widgets/common/tabs.py) |
| `local.json` | A reading of your own on the bar | [`own.sh`](../../widgets/bar/own.sh) |
| `dragging` | There while a window is dragged, so that no panel opens | [`zones.py`](../../widgets/zones/zones.py) |
| `overview` | There while the overview is open, for the same reason | [`overview.py`](../../widgets/overview/overview.py) |
| `modal.d/*` | Which menu or panel has the keyboard | [`modal.py`](../../widgets/common/modal.py) |
| `rendered` | Its time says when the templates were last read | [`render.py`](../../lib/digitalis/render.py) |
| `own-commands.json` | Your commands that failed when the colours last changed, for `digitalis doctor` | [`own.py`](../../lib/digitalis/own.py) |
| `own-bar.held` | There while the bar runs without your changes to it, because it ended twice with them | [`own_parts.py`](../../lib/digitalis/own_parts.py) |
| `own-panel.json` | What is wrong with your `quick.local.py`, for `digitalis doctor` | [`base.py`](../../widgets/quick/panels/base.py) |
| `theme.queue` | The mode changes that wait for the one under way | [`state.py`](../../lib/digitalis/state.py) |
| `brightness.saved` | The brightness from before the screen dimmed | [`dimmed.py`](../../widgets/common/dimmed.py) |
| `brightness.woke` | When a key or the pointer last ended that | [`dimmed.py`](../../widgets/common/dimmed.py) |
| `cursor.shown` | The pointer that Hyprland was last given | [`looks.py`](../../lib/digitalis/looks.py) |
| `dgpu.json` | What is known of the discrete GPU without waking it | [`dgpu.py`](../../widgets/common/dgpu.py) |
| `lockart.*.json` | The colours of the lock screen's picture that is being drawn | [`lock.py`](../../lib/digitalis/lock.py) |
| `claude-usage.json` | The latest reading of your Claude limits | [`claudeuse.py`](../../widgets/common/claudeuse.py) |
| `claude-sessions.json` | What each Claude Code session last reported | [`claudeuse.py`](../../widgets/common/claudeuse.py) |
| `wall-media.json` | What decodes the wallpaper's video | [`video.py`](../../widgets/wall/video.py) |
| `wall-reel.json` | Where the playlist is | [`media.py`](../../widgets/wall/media.py) |
| `*-cava.conf` | Each visualiser's settings | [`cava.py`](../../widgets/common/cava.py) |
| `*-cava.err` | What cava complained of | [`music.py`](../../widgets/wall/music.py) |
<!-- /facts -->

<details>
<summary>Why it's like this</summary>

**Hyprland's own reload is off.** It would fire at every step of a hue slider. Digitalis watches `hyprland.conf` and everything it includes instead,
up to 200 files, through links and name patterns, and reloads once nothing has changed for 250 ms. It leaves out `~/.config/digitalis/current/`, which
it writes itself.

</details>

[All pages](../README.md)
