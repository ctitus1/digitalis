# Lock, sleep and password prompts

What the lock screen, sleep, the end of a session and the password prompt do, step by step and to the second.

To lock the screen or change the times, start with [the guide](../guides/lock-and-sleep.md).

**If the desktop is still there after `Super+L`, the session may still be open.** Press it again and see the lock screen before you leave.

## Lock

After either shortcut, keys go nowhere until the lock screen is up, normally in less than a second. If that takes more than 2 seconds, or fails, they
go to your window again. Locking from the Power menu or a terminal doesn't hold keys back.

The lock screen says **LOCKED** beside the mode, with code falling behind it, the clock, the battery, your name and your picture. The picture is the
one from your account settings, or else `~/.face`, or an initial. If its artwork is still being drawn, you may see another mode's, or a plain screen
without the tab. If animations are off in GNOME's accessibility settings, the code stands still.

If the lock screen itself crashes, the session stays locked, because Hyprland holds the lock. Digitalis then starts a replacement. For a moment you
may see a message from Hyprland, but never your desktop.

### Unlock

The field takes your login password. It also takes follow-up questions, such as a one-time code. It hides what you type unless the question says
otherwise, and there's no button to reveal a password. `Ctrl+V` and `Shift+Insert` paste while it hides. A paste that arrives after the question has
changed is dropped.

With more than one keyboard layout, the name of the one that is on stands under the field. Click it or press `Super+Space` for the next one. The
administrator's prompt has it too, for a click.

A wrong password shakes the field, and **Password not accepted. Try again.** stands under it. If Caps Lock is on, a line says so.
If your account has no password, `Enter` in the empty field opens the screen.

- `Esc` clears the field, or cancels a follow-up question. A question nobody answers expires after 2 minutes.
- A check that hangs can be called off with `Esc` after 3 seconds. Once called off or expired, it can't unlock the session later.
- If the check doesn't answer, the field comes back after 30 seconds. Each time that happens the wait doubles, up to 10 minutes. An answer that takes
  10 minutes or more is refused in any case.

## Sleep

The screen locks first. Only when Hyprland confirms the lock does Digitalis ask the system to sleep.

If the lock can't be confirmed within 25 seconds, the computer doesn't sleep, and a notification says **The computer is still awake**. Press `Super+L`
and see the lock screen before you leave. If it locked but the system refused to sleep, unlock and try again. If you were unlocking at that moment,
the request may lapse without a word.

**Closing the lid can put the laptop to sleep unlocked.** The system does that by itself, and gives everyone 5 seconds. Two parts of Digitalis ask for
the lock in that time, but if both fail, it sleeps anyway.

When the lock screen sees sleep coming, it clears the field and drops pastes and checks under way. If you type the right password in that moment, it
waits to see whether the computer stays awake, and may ask you again after 40 seconds.

**One fallback is weaker.** If nothing else can start, hyprlock takes over: a clock and a password field, without your name. It can unlock while the
computer is going to sleep, and it keeps what was typed before. With that one on the screen, wait until the computer is awake before you type.

## Idle timing

The guide has [the times, and how to change them](../guides/lock-and-sleep.md#choose-when-it-locks-and-sleeps), and
[what keeps the computer awake](../guides/lock-and-sleep.md#keep-it-awake-for-a-film).

## Log out, restart or shut down

`Super+Esc` or `Ctrl+Alt+Del` opens the Power menu, and so does the power key, if you tap it. Held down, that key cuts the power.

The menu asks once more, with **Cancel** selected, and the **POWER** panel's buttons ask **SURE?** Save your work before you say yes: not every app
reminds you. **LOCK** and **SLEEP** never ask. If somebody else is logged in, both say who, because restarting or shutting down ends that person's
programs too.

Each window is then asked to close, as if you had clicked its ×. If some are left after 5 seconds, a notification names their apps.

- Save, or close them yourself, and it goes on without another word.
- Click the notification for the choices: see the app that is waiting, keep working, or go on anyway. **Go on anyway, and anything unsaved is lost.**
- Right-click it, press `Super+N`, or leave it for three minutes, and the session stays. Apps that have closed by then stay closed.

If Hyprland won't say which windows are open, nothing is closed. If the system refuses to restart or shut down, the session stays open, though apps
may have closed already.

## Administrator password prompt

When an app wants administrator rights, the **PASSWORD** card says what for and as whom. Read that before you type. With several accounts, pick
one. `Enter` or **ALLOW** confirms, `Esc` or **CANCEL** refuses. If several requests come at once, it asks them one by one and counts: **1 of 2**.

The corner names the app that asks. One that isn't installed for the whole system stands there with its path. A long command scrolls, also with
`Page Down`, and signs that can't be seen are written out: `⏎` for a line break, `\u202e` for a mark that turns the text round.

If the field is grey, the check couldn't start: cancel, and do again what brought it up. After a lock you may be asked a second time.

If this prompt stops working, the standard one (hyprpolkitagent) takes over until your next login. `digitalis auth stock` switches to it by hand. If
neither can start, Digitalis tries again after 30 seconds, then waits twice as long each time, up to 10 minutes. `$XDG_RUNTIME_DIR/digitalis/auth.log`
has the details.

## Boot and login screens

These are [optional](../guides/boot-screens.md). They stay in [the mode they were installed with](../guides/boot-screens.md#have-them-in-your-colour).

| When | What you see |
|---|---|
| Boot menu (GRUB) | Your systems, over the first picture of the rain, with the countdown if there is one |
| Boot splash (Plymouth) | The rain begins to fall. **SYSTEM START**, a bar, and under **JOURNAL** each service as it starts |
| Login screen (GDM) | The same rain, still falling, behind the login |
| Offline update | **UPDATING**, and how far it is if the updater says so |
| Shutdown, restart | **SHUTTING DOWN** or **RESTARTING**, with the bar running out from the right |

A question, such as the password of an encrypted disk, hides the journal.

The boot menu is made for one resolution: the first that the built-in screen lists, or else that of the first screen connected. If none can be read,
it's left as it was, unless you [name one yourself](../guides/troubleshooting.md#the-boot-menu-or-splash-is-missing).

<details>
<summary>Why it's like this</summary>

**Nothing unlocks on the way to sleep.** Between the check that the screen is locked and the sleep itself, a password could open the session again.
The two lock screens of Digitalis hold an unlock back for that moment. [How they agree on it](../develop/lock-and-sleep.md#the-sleep-guard), and what happens if
they can't share the file.

### The boot screens

**One picture, three programs.** The splash begins with exactly the picture that GDM shows at rest, and that GRUB shows outside its card. Built at one
size, they can be compared: `python3 boot/generate.py verify`, with `--size` if you gave one. The generator needs at least 1024 × 640.

**GRUB.** Its resolution is fixed so that the panel, the mask of the progress bar and its text console line up, and clearing the menu leaves the first
picture standing. The settings go to `/etc/default/grub.d/99-digitalis.cfg`. Lines that older versions changed in `/etc/default/grub` can be put back.

**Plymouth.** GRUB's card is blurred glass over a still picture. Over moving rain the blur would stand still, so the splash has a denser panel. Its
theme names the system's JetBrains Mono, which is how that font gets into the initramfs.

**Hybrid laptops.** A change of graphics driver in the middle of the splash can interrupt it. With an NVIDIA card beside an `i915`, `xe` or `amdgpu`
that drives the built-in screen, the installer sets `UseSimpledrm=0` in `/etc/plymouth/plymouthd.conf`, and dracut leaves the NVIDIA drivers out of
the initramfs.

**GDM.** The rain is an extension over Yaru, so a still picture is left if it fails. It's scheduled ahead of GNOME Shell's own redraws, or it would
stutter when the Caps Lock warning moves. The shadow is a layer of its own, so the rain runs without it if need be. GDM is another account, which is
why the pointer is in `/usr/share/icons/Digitalis-Cursor-Login`.

</details>

[All pages](../README.md)
