# Put the rain on the boot and login screens

The code rain can begin at the boot menu and still be falling at the login screen. It's optional, because these screens come before the desktop: a
mistake there is one you fix from a text console.

## Before you start

Keep these three steps where you can see them without this computer. They're for the day [the login screen doesn't
appear](troubleshooting.md#the-login-screen-doesnt-appear).

1. Press `Ctrl+Alt+F3` and log in at the text console.
2. Run `~/digitalis/install/boot.sh --undo login`.
3. `systemctl reboot` restarts the computer.

## Install them

```sh
~/digitalis/install/boot.sh --dry-run     # look first
~/digitalis/install/boot.sh
```

You see them at the next restart. `install.sh --with-boot` does the same while it installs the rest.

To have only some of them, name them in both commands, as in `~/digitalis/install/boot.sh grub login`.

| Step | What it sets up |
|---|---|
| `grub` | The boot menu, drawn for your screen's resolution. If the timeout is zero or invalid, the menu stays for 4 seconds |
| `plymouth` | The boot splash. It rebuilds the initial RAM disk of each installed kernel if needed |
| `login` | GDM's login screen, with a GNOME Shell 50 extension, its settings, and the fonts and pointer if you have them |

<!-- facts: options script="boot" -->
| Option | What it does |
|---|---|
| `--dry-run` | List what it would change, and change nothing. |
| `--mode` | A mode by its name, such as neon, or one you saved. current takes the mode the desktop is in. Without this, it's sodium. |
| `--size` | The resolution to draw the boot menu for, such as 1920x1080. It takes the screen's own if you leave this out. At least 1024x640. |
| `--undo` | Give those screens back to the system. |
<!-- /facts -->

## Have them in your colour

They're SODIUM unless you say otherwise. `--mode current` takes the mode the desktop is in now, and `--mode argon` or another name that one, also a mode you saved. Later
changes of mode reach the lock screen but not these, so run it again when you've settled on another.

## What it does to the system

The script copies every system file it changes to `/var/backups/digitalis/` and keeps the 5 most recent
[sets of copies](../reference/files.md#system-files-and-backups). Undo takes the Digitalis settings out and doesn't need those copies; they're there for
you.

On a hybrid NVIDIA laptop with dracut, the `plymouth` step also looks at which driver controls the built-in screen. For `i915`, `xe` or `amdgpu` it sets
`UseSimpledrm=0`, so that Plymouth waits for that driver, and leaves the NVIDIA drivers out of the initial RAM disk.

## Take them off

```sh
~/digitalis/install/boot.sh --undo --dry-run     # look first
~/digitalis/install/boot.sh --undo
```

Name a screen to give back only that one, as in `~/digitalis/install/boot.sh --undo grub`.

[What each screen shows](../reference/lock.md#boot-and-login-screens) · [If the boot menu or splash is
missing](troubleshooting.md#the-boot-menu-or-splash-is-missing)

[All pages](../README.md)
