# What it changes

Everything the installer touches on your computer, and why. Its dry run has the list for yours.

```sh
~/digitalis/install/install.sh --dry-run
```

[Undo](undo.md) says what becomes of each part when you leave.

## Your files

The installer puts links to its own files into `~/.config` and `~/.local/bin`, and writes the settings of the apps it colours. Whatever is in the way
is moved, not deleted: [it's beside its old place](../guides/troubleshooting.md#a-setting-you-had-before-is-gone) as `NAME.pre-digitalis`. A `~/.zshrc`
of your own stays as it is.

The one thing replaced without a copy is a link named `hyprland-mimeapps.list` in `~/.local/share/applications/`.

The files it generates are written again at every change of mode, so keep your own settings in
[the files meant for them](../reference/files.md#your-own-files). [Every file](../reference/files.md) is listed, with what writes it.

## Settings you share with GNOME

Fonts, font rendering, dark style, accent colour, GTK theme, icons and pointer belong to your account, not to one desktop, so GNOME
shows the change too. The layout of the window buttons is shared as well, but GNOME gets its own back when you log out of Hyprland. The installer
writes the old values down before it touches them, and keeps the first value it finds. They're in `~/.local/state/digitalis/install.state`.

It also bookmarks the screenshot and recording folders in Files, and has GNOME's default apps open your files under Hyprland as well. Apps you've
chosen yourself come before those.

## System-wide

These affect every account on the computer.

- **Packages** from Ubuntu's archive, <!--n:packages-->97<!--/n--> with the optional ones. You'll have many of them already.
- **A password check for the lock screen**, `/etc/pam.d/digitalis-lock`.
- **More file watches for each user**, `/etc/sysctl.d/60-digitalis-inotify.conf`, unless there are enough. Ubuntu's 128 can run out, and then programs
  fail as they start.
- **Five services no longer start by themselves in every session**: hypridle, Waybar, mako, hyprpolkitagent and Ghostty. Ubuntu turns them on for all of
  them, GNOME's and the login screen's included, where some crash and others double what GNOME already does. Digitalis starts the ones it needs in its
  own session.

The boot menu, the boot splash and the login screen change only [if you ask for it](../guides/boot-screens.md).

<details>
<summary><a id="the-packages"></a>All the packages</summary>

[`packages.txt`](../../install/packages.txt) says what each is for. The optional ones are for games, toys for the terminal, and these pages as a site
(`digitalis docs`).

<!-- facts: packages -->
| When | Packages |
|---|---|
| Always | `hyprland`, `xwayland`, `hyprlock`, `gir1.2-gtk4sessionlock-1.0`, `hypridle`, `hyprpicker`, `hyprpolkitagent`, `hyprland-qtutils`, `xdg-desktop-portal-hyprland`, `xdg-desktop-portal-gtk`, `xdg-desktop-portal-gnome`, `waybar`, `gcc`, `libc6-dev`, `mako-notifier`, `libnotify-bin`, `ghostty`, `kitty`, `terminator`, `zsh`, `zsh-autosuggestions`, `zsh-syntax-highlighting`, `starship`, `fastfetch`, `eza`, `bat`, `fd-find`, `ripgrep`, `fzf`, `zoxide`, `btop`, `cava`, `neovim`, `grim`, `wl-clipboard`, `cliphist`, `playerctl`, `pavucontrol`, `network-manager-gnome`, `blueman`, `wf-recorder`, `showtime`, `gstreamer1.0-libav`, `wtype`, `gir1.2-gtk-4.0`, `gir1.2-gtk4layershell-1.0`, `libgtk4-layer-shell0`, `gir1.2-polkit-1.0`, `python3-gi`, `python3-gi-cairo`, `python3-opengl`, `python3-numpy`, `python3-psutil`, `python3-pil`, `python3-cairo`, `ffmpeg`, `bubblewrap`, `yaru-theme-gtk`, `libglib2.0-bin`, `dconf-cli`, `papirus-icon-theme`, `bibata-cursor-theme`, `qt6ct`, `qt6-svg-plugins`, `fonts-inter`, `fonts-noto-cjk`, `fonts-jetbrains-mono`, `curl`, `xz-utils`, `fontconfig`, `network-manager`, `bluez`, `rfkill`, `wireplumber`, `pipewire-pulse`, `x11-xserver-utils`, `netcat-openbsd`, `libgtk-3-bin`, `pkexec`, `nautilus`, `gnome-keyring`, `at-spi2-core`, `xdg-user-dirs`, `desktop-file-utils`, `git` |
| Unless you say `--no-extras` | `gamemode`, `mangohud`, `gamescope`, `gh`, `pipes-sh`, `tty-clock`, `cbonsai`, `chafa`, `vainfo`, `python3-markdown-it`, `python3-pygments` |
| With an Intel GPU | `intel-media-va-driver-non-free` |
<!-- /facts -->

</details>

## Steam's launch options

On a computer with an integrated GPU and an NVIDIA card, Digitalis adds `prime-run` to the launch options of your installed games while Steam is
closed, so that they run on the fast card. You can [see the changes first or keep a game out](../guides/games.md#keep-a-game-off-the-nvidia-card).

[All pages](../README.md)
