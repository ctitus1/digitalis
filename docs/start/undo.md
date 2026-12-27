# Take Digitalis off again

One script removes it and puts back what it had moved aside.

If you only want GNOME for today, there's nothing to undo: log out and pick **Ubuntu** from the gear menu.

## Remove it

1. **If you have Steam games on a computer with two graphics cards**, [take `prime-run` out](../guides/games.md#keep-a-game-off-the-nvidia-card) of
   their launch options first. The uninstaller doesn't touch Steam's settings.
2. Save your work, log out and pick **Ubuntu** from the gear menu. A text console works too.
3. Look at the list, then run it.

   ```sh
   ~/digitalis/install/uninstall.sh --dry-run
   ```

   ```sh
   ~/digitalis/install/uninstall.sh
   ```

4. Log out and back in to **Ubuntu**.

If the boot or login screens are installed, it asks about them separately, at the start. If it stops at something, fix what it names and run it again.

**Deleted `~/digitalis` already?** Then Hyprland comes up black and without shortcuts. Log in to **Ubuntu**, download it again as in
[Install](install.md#install), and run its `install/uninstall.sh`.

<!-- facts: options script="uninstall" -->
| Option | What it does |
|---|---|
| `--dry-run` | List everything it would do, and do none of it. |
| `--yes` | Don't ask, not even inside Hyprland. The boot and login screens go back to the system's too. sudo may still want your password. |
| `--everyone` | Take out what all accounts share, even if another one uses Digitalis. |
<!-- /facts -->

## What goes

| What | What the uninstaller does |
|---|---|
| Links and generated settings | Removes them, and puts back [the backups](../guides/troubleshooting.md#a-setting-you-had-before-is-gone) that belong in their place, the newest first |
| Themes, icons, pointer, fonts, cache | Removes them, with all of `~/.local/share/fonts/digitalis/`. If a program is using the fonts, they go when you log out |
| Launcher entries, default apps, bookmarks in Files | Removes its own |
| GNOME's settings | Sets back those that still have the value Digitalis gave them, to what `install.state` says or else to GNOME's default. Dark style stays unless the record says it was something else |
| btop and Claude Code | Gives btop its default theme, and Claude Code the status line it had before the [usage reading](../guides/claude.md) |
| The system | Lets the services it stopped start by themselves again, except those of packages the installer added, and removes the lock screen's password check and the keyboard rule. That's for every account, so it all stays if another one uses Digitalis too or yours may not use `sudo`. `--everyone` takes it out even so |

## What stays

- The repository, `~/.config/hypr/local.conf` and [your other own files](../reference/files.md#your-own-files), your saved modes and the wallpaper library.
- Ubuntu's packages, since other programs may need them by now. The uninstaller prints an `apt remove` command for those it added; read apt's list
  before you agree to it. If zsh is your login shell, the command leaves it out, because without it you couldn't log in at a text console.
- `~/.local/bin/prime-run`, as long as a game's launch options name it, so that the game still starts. Delete it once none does.
- **Use system title bar and borders** in Brave and Chrome, if it's on, under **Settings** > **Appearance**.

If `~/.local/state/digitalis/install.state` is missing, read the list of services in the dry run. Without that record, the uninstaller turns on any of
the five [services](what-it-changes.md#system-wide) that are off for all accounts, whoever turned them off.

## Only the boot and login screens

They can go on their own, now or later:

```sh
~/digitalis/install/boot.sh --undo --dry-run     # look first
~/digitalis/install/boot.sh --undo
```

[All pages](../README.md)
