# Install Digitalis

One script puts Digitalis beside GNOME. You look at its list first, let it run, and pick Hyprland the next time you log in.

## What you need

- **Ubuntu <!--n:ubuntu-->26.04<!--/n--> on a 64-bit PC**, with the Hyprland <!--n:hyprland-->0.53<!--/n--> that Ubuntu ships. Newer ones change
  things that Digitalis depends on: [supported versions](../reference/hardware.md#supported-versions).
- **An account that may use `sudo`**, for the first installation on a computer, and a network for the packages and fonts.
- **Any graphics card.** One is enough, and a desktop PC will do as well as a laptop.

Steam, Ollama, Claude Code and [a keyboard that can be lit](../guides/keyboard-lights.md) are optional. What you don't have doesn't show up.

GNOME stays installed, but the two share some settings, so it will look a little different too. [What it changes](what-it-changes.md) has the rest, and
[how to take it off again](undo.md) is one script as well.

## Install

Run every script as yourself, without `sudo`. Each one asks for your password when it needs it.

1. Get Git, which a new Ubuntu doesn't have, download Digitalis, and list what the installer would do.

   ```sh
   sudo apt install git
   git clone https://github.com/ctitus1/digitalis ~/digitalis
   ~/digitalis/install/install.sh --dry-run
   ```

2. If you're happy with the list, run the installer with the same options, less `--dry-run`.

   ```sh
   ~/digitalis/install/install.sh
   ```

3. Log out, click your name, pick **Hyprland** from the gear menu and log in. A login screen other than Ubuntu's has a list of sessions in its place,
   and a computer without one starts it at a text console with `start-hyprland`.

[Your first day](first-day.md) takes it from there. If it stops on the way,
[a package or font is missing](../guides/troubleshooting.md#a-package-or-font-is-missing) is the usual reason.

<!-- facts: options script="install" -->
| Option | What it does |
|---|---|
| `--dry-run` | List everything it would do, and do none of it. |
| `--with-boot` | The boot and login screens too, for every account. It lists those changes and asks before it makes them. |
| `--no-boot` | Leave the boot and login screens alone (the default). |
| `--no-extras` | Leave out the optional packages, such as gamescope, gh and vainfo. |
| `--update` | What an update needs, and no more: it asks for your password only if a package or a system file is missing, and leaves out the optional packages. digitalis update runs it. |
| `--yes` | Answer yes to its questions: another Ubuntu release or another system, Ubuntu's "universe" packages if they're off, and the changes of --with-boot. sudo may still want your password. |
<!-- /facts -->

With an Intel GPU, the installer also asks for `intel-media-va-driver-non-free`, with or without the extras, because it lets the integrated GPU encode
your recordings.

**Leave the folder where it is.** The desktop runs from `~/digitalis`: it's a checkout, not a package. If you do move it, run `install/install.sh` from
the new place, which repairs the links and the Claude Code status line. A path with spaces or symbols is refused, and so is an
`XDG_CONFIG_HOME` that points anywhere other than `~/.config`. Folders inside `~/.config` may be symbolic links.

## A second account

Each account that wants Digitalis downloads it into its own home folder and runs the installer there. Once one that may use `sudo` has installed it,
the others need no password. Don't share one folder: whoever updates it would change everybody's running desktop.

## Add the optional parts

Each is a script of its own, for now or later.

| For | Run | |
|---|---|---|
| Title bars with buttons on every window | `~/digitalis/install/plugins.sh` | [Title bars](../guides/windows.md#get-title-bars) |
| The same look from the boot menu to the login | `~/digitalis/install/boot.sh --dry-run` | [Read this first](../guides/boot-screens.md) |
| Keyboard lighting on an MSI laptop | `~/digitalis/install/keyboard.sh` | [Keyboard lighting](../guides/keyboard-lights.md) |
| Less work for the GPU with a video as wallpaper | `digitalis wall setup --dry-run` | [Faster video](../reference/wallpapers.md#faster-video) |

## Update

```sh
digitalis update
```

It gets the newest version, installs it, and says what is new and whether to log out. It asks for your password only if a package or a system file is
missing. `digitalis update --check` says what would come and changes nothing. [What's new](../../CHANGELOG.md).

If you've edited files of Digitalis itself, your changes are merged with the new version, and a branch keeps them as they were. If the two don't go
together, [it stops and says so](../guides/troubleshooting.md#an-update-stops), with everything as it was. You can also
[go back a version](../guides/troubleshooting.md#go-back-a-version).

With Git alone, or from a version before this command: `cd ~/digitalis && git pull --rebase --autostash && install/install.sh`, then log out and in.

If `~/.config/digitalis/current/env.conf` is missing, the installer takes the account for a new one and sets GNOME's dark style, icons, pointer and
fonts again.

[All pages](../README.md)
