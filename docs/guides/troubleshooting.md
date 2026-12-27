# When something is wrong

Find what you see in this list. The first four are the ones you may need from another computer or your phone.

| What you see | |
|---|---|
| A black screen after login, or the desktop comes and goes | [Digitalis doesn't start](#digitalis-doesnt-start) |
| No login screen | [The login screen doesn't appear](#the-login-screen-doesnt-appear) |
| The desktop is still there after `Super+L` | [The screen won't lock](#the-screen-wont-lock) |
| Typing goes nowhere | [The keyboard seems stuck](#the-keyboard-seems-stuck) |
| One key does nothing | [A shortcut does nothing](#a-shortcut-does-nothing) |
| One key does two things | [A shortcut does two things](#a-shortcut-does-two-things) |
| The bar looks as it did before you changed it | [The bar is the default again](#the-bar-is-the-default-again) |
| No bar, no wallpaper, a menu that stays away | [Part of the desktop stops working](#part-of-the-desktop-stops-working) |
| **MISSING** or **FAILED** in the wallpaper manager, or a word in the corner of the screen | [A wallpaper doesn't work](#a-wallpaper-doesnt-work) |
| A dark second screen | [If it stays dark](second-screen.md#if-it-stays-dark) |
| **NO RECORDER**, or a recording that ends at once | [If recording won't start](capture.md#if-recording-wont-start) |
| Everything is slow | [The desktop is slow](#the-desktop-is-slow) |
| An app in the old colour | [If an app keeps its old colour](colour.md#if-an-app-keeps-its-old-colour) |
| A setting of yours that Digitalis replaced | [A setting you had before is gone](#a-setting-you-had-before-is-gone) |
| Digitalis has forgotten its settings | [A settings file is damaged](#a-settings-file-is-damaged) |
| Text in place of the boot splash | [The boot menu or splash is missing](#the-boot-menu-or-splash-is-missing) |
| `digitalis update` or `git pull` stops | [An update stops](#an-update-stops) |
| Something is worse since an update | [Go back a version](#go-back-a-version) |
| The installer stops | [A package or font is missing](#a-package-or-font-is-missing) |

## Digitalis doesn't start

GNOME is still there, so you can work in it while you look into this.

1. If the screen stays blank, press `Ctrl+Alt+F3` and log in at the text console.
2. If you've just edited `~/.config/hypr/local.conf`, take the change out again. A `source` line that leads back to `local.conf` itself crashes
   Hyprland. `digitalis doctor` names it, at a text console too.
3. `systemctl reboot` restarts the computer. At the login screen, pick **Ubuntu** from the gear menu for GNOME, or **Hyprland** to try again.

If it fails again, run the installer from GNOME and read what it says:

```sh
~/digitalis/install/install.sh
```

If it began with an update, [go back a version](#go-back-a-version).

## The login screen doesn't appear

1. Press `Ctrl+Alt+F3` and log in at the text console.
2. Run `~/digitalis/install/boot.sh --undo login`. It takes the Digitalis login screen and its GDM settings out.
3. Save any open work, then restart. At the login screen, pick **Ubuntu** from the gear menu.

## The screen won't lock

**Your session may still be open, so don't leave the computer.** Press `Super+L` again and see the lock screen before you go. If it still won't lock,
save your work and log out.

`tail "$XDG_RUNTIME_DIR/digitalis/lock.log"` shows why. If the installer found an `/etc/pam.d/digitalis-lock` that it hadn't written, it left it
alone, and the lock screen checks passwords by what that file says.

## The keyboard seems stuck

**Press `Super+Ctrl+Esc`.** It closes the menu that has the keyboard, or cancels an administrator's password prompt, and stops the program if it hasn't
let go after 500 ms. `digitalis modal status` names the one that has it.

This is normally no fault: something that is open has taken the keyboard for itself. [What takes it, and when](../reference/menus.md#who-has-the-keyboard)

## A shortcut does nothing

If only one is dead, a line of your own settings may be wrong. `digitalis doctor` shows that line and the command that opens it. Hyprland itself shows a
red bar for some mistakes, but none for a misspelt `bnidd`, `SUPR` or name of a key, and neither does `hyprctl configerrors`.

While a menu is open, [some are off](../reference/menus.md#who-has-the-keyboard). In a virtual machine or a remote desktop, only `Super+L` is sure to
arrive.

If the typing works and the characters are wrong, [change the keyboard layout](shortcuts-and-input.md#change-the-keyboard-layout).

## A shortcut does two things

Yours was added to the built-in one. `digitalis doctor` names the key, and the `unbind` line that belongs above yours in `~/.config/hypr/local.conf`.
Save the file, and it's right at once.

## The bar is the default again

One mistake in `~/.config/digitalis/bar.local.json` leaves out the whole file. `digitalis doctor` names the line. Often the comma is missing at the end of
the line before it. After you've repaired it:

```sh
digitalis bar restart
```

## Part of the desktop stops working

A part that crashes is back after about a second. If something is still missing or doesn't react, ask what is wrong:

```sh
digitalis doctor
```

It finds a program that has stopped, is frozen or still runs the code from before an update, settings it can't read, missing links and packages,
lines that Hyprland rejects or passes over in silence, keys that are bound twice, a full disk or a folder that can't be written, missing colours and a sound server that isn't running. For each it prints the command that repairs it. It repairs nothing
by itself, so you can always run it.

If it finds nothing, read the logs before you log out, because the folder goes with the session. There is one for each part, so this is the
wallpaper's:

```sh
ls "$XDG_RUNTIME_DIR/digitalis/"
tail "$XDG_RUNTIME_DIR/digitalis/wall.log"
```

After a crash at logout or restart, look in `/var/crash`. Logging out and in starts everything afresh.

If it keeps happening, [report it](https://github.com/ctitus1/digitalis/issues) with the steps, what `digitalis doctor` says, the
lines from the log and the output of `digitalis version`. Take private details out first.

## A wallpaper doesn't work

The old picture stays until the new one is ready. If that never happens, you get Rain · Spectrum, a word in the corner and, for a video, one
notification. `digitalis wall status` has the reason.

An effect that fails is replaced, and layers that fail together are left out. Once you've put it right, pick the wallpaper again.

In the manager:

- **MISSING**: the file isn't where it was. Put it back, or click **LOCATE…** and show where it's gone. Its name, effect and playlists stay.
- **FAILED**: the entry says why. Mend the library's file and click **RETRY**. If you mended your original, use `digitalis wall retry ID FILE`.
- **"its sandbox (bwrap) failed"**: that says nothing about the file. The system refused to start the closed box in which Digitalis reads files.
- **No preview**: `digitalis wall thumbs` draws those of models again, and **RETRY** beside the count those of effects. You can use such an effect all
  the same.

If the wallpaper doesn't move with your music, look in the **SOUND** panel whether the right output is the default.

## The desktop is slow

`digitalis doctor` says if the graphics have no driver. The processor then draws the whole desktop. In a virtual machine, switch on 3D acceleration in
the program that runs it. On a computer, look for one with `ubuntu-drivers devices`. Until there is one, the wallpaper moves at a lower rate by itself,
and Ghostty's cursor leaves no trail.

To make it lighter on any computer, begin at the top:

1. `Super+W` turns the wallpaper off. It stays off after a login.
2. `Super+Shift+G` is performance mode, without blur, shadows and motion. It lasts until you log out.
3. To be without them for good, write this in `~/.config/hypr/local.conf`:

   ```ini
   decoration:blur:enabled = false
   decoration:shadow:enabled = false
   animations:enabled = false
   ```

## A setting you had before is gone

Whatever was in the way of the installation was moved, not deleted. It's beside its old place as `NAME.pre-digitalis`, or
`NAME.pre-digitalis.TIMESTAMP` if the installer made way for a link.

**If you only want one setting back**, copy it from there into [your own file](../reference/files.md#your-own-files) for that app. Don't put the old
file back while Digitalis is installed: the next change of mode writes over it.

**If you're removing Digitalis**, the [uninstaller](../start/undo.md) puts the backups back itself, the newest first. To do one by hand, close the
app, log out of Hyprland, move away what stands in its place, and copy the backup there. For kitty:

```sh
cp -anT -- ~/.config/kitty/kitty.conf.pre-digitalis ~/.config/kitty/kitty.conf
```

`-n` leaves a file alone that is there already, and `-a` keeps a link a link. Open the app and look before you delete either copy.

## A settings file is damaged

If `state.json`, `themes.json` or `games.json` isn't valid JSON any more, Digitalis goes on with the defaults. Until the next change, `digitalis
doctor` shows the line in the first two. Before Digitalis writes the file again, it keeps the damaged one as `state.json.broken`, and if that copy
fails, it doesn't write. There's only one such copy, so put it somewhere safe.

1. Log out of Hyprland, and log in at a text console or in GNOME, so that nothing writes to the file.
2. In `~/.config/digitalis/`, copy `state.json.broken` to `state.json.repaired` and correct it. `python3 -m json.tool state.json.repaired` tells you
   where it's wrong.
3. Carry over what you've changed since from the present `state.json`, then put the repaired file in its place.
4. Log in and run `digitalis status`.

It's the same for the others: `digitalis theme list` shows your saved modes from `themes.json`, `digitalis games` the choices of `games.json`. A value
that makes no sense is ignored, even where the JSON is right.

If a file is there but can't be read, Digitalis tries for a second and then refuses the change that needed it. Look at its permissions and the free
space. Until the lock and sleep times can be read, being plugged in doesn't keep the computer awake.

## The boot menu or splash is missing

- The boot menu needs to know the screen's resolution. If it wasn't detected, give one the screen supports, at least 1024 × 640:
  `~/digitalis/install/boot.sh grub --size 1920x1080`.
- If you see text in place of the splash, look for `splash` in `GRUB_CMDLINE_LINUX_DEFAULT`, in `/etc/default/grub` and the files in
  `/etc/default/grub.d/`. Add it if it's missing, keep the other arguments and run `sudo update-grub`.
- If the script can't write the theme, the disk may be full: `df -h /boot /` shows both. Run the same step again afterwards.

## An update stops

`digitalis update` never leaves half an update behind. If it can't go on, everything is as it was, and it says why.

If you and the new version have changed the same lines of a file of Digitalis itself, it lists those files, and beside each the file of your own where
such a change belongs, if there is one. Then:

1. Put what you want to keep into [your own files](../reference/files.md#your-own-files). No update touches those. For a changed shortcut, the message has
   the lines ready for `local.conf`.
2. `~/digitalis/tools/dev try` tries your files in a session apart, and says what each does. `--keys super+return` presses a shortcut there.
3. `digitalis update --set-aside` updates without your changes to the files of Digitalis. It moves them to a branch, and prints its name and once more
   where each belongs.

If the files are new but the installer stopped, run `digitalis update` again. It goes on from there.

If `git pull` stops because your local changes would be overwritten, use `digitalis update` in its place. If a pull has left you in the middle of a
rebase or a merge, go back to where you were first, with `git -C ~/digitalis rebase --abort` or `git -C ~/digitalis merge --abort`.

`digitalis doctor` names the files that you've edited, before an update does.

## Go back a version

This takes you to the version from before the last update. It works from GNOME and at a text console too.

```sh
git -C ~/digitalis switch --detach main@{1}
~/digitalis/install/install.sh --update
```

Log out and in again. For a release, put its tag, such as `v0.3.0`, in place of `main@{1}`. If Git refuses because of files you've edited,
`git -C ~/digitalis stash` puts your edits aside first.

`digitalis update` leaves you there until you say otherwise. To have the newest again, `git -C ~/digitalis switch main`, then the same installer line,
and from then on `digitalis update` as before.

## A package or font is missing

Without a core package the installation stops. A missing extra is named and left out, and running the installer later picks it up.

If a font didn't download or its checksum was wrong, run this again when you're online:

```sh
~/digitalis/install/fonts.sh
```

The desktop falls back to other fonts, but the boot screens can't be drawn without theirs. If the checksum is wrong every time,
[report it](https://github.com/ctitus1/digitalis/issues).

[All pages](../README.md)
