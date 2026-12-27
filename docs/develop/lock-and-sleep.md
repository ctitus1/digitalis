# Lock and sleep

How the screen gets locked whatever fails, who may unlock it, and why the computer never sleeps while it's open.

Never try a change here on the desktop you're using: a mistake can lock you out or leave it open.
`tests/session/` locks, unlocks and sleeps in a [sealed session](testing.md#the-sealed-session), and `lock.py --preview` shows the screen without locking.

## Whether it's locked

Only Hyprland knows. `session_locked()` in `lib/digitalis/lock.py` asks it for `locked`, and the answer is yes, no, or `None` when none came.
Treat `None` as neither. A running lock screen proves nothing, and nor does logind's `LockedHint`, which stays set when a lock screen dies.

## Who owns the lock

`digitalis lock` starts a lock screen and stays until the session is open again. `lock.lock` makes it the only one: a second `digitalis lock` returns
once it sees that the session is locked and that no password is just opening it.

Nothing that isn't the lock may hold it up. If the log can't be written, the pictures aren't drawn yet, or the GPU can't be chosen, it locks without.
A recording is told to stop, and nobody waits for the answer.

The lock screens are tried in this order:

1. `widgets/lock/lock.py`, with the pictures of the mode on the screen, or the newest there are while those are being drawn.
2. The same with `--plain`: only the field, drawn without the GPU (`GSK_RENDERER=cairo`), for when it was the pictures or the driver that failed.
3. hyprlock with `~/.config/hypr/hyprlock-safe.conf`, which needs neither GTK nor Python.

The first two lock through `Gtk4SessionLock` (`gir1.2-gtk4sessionlock-1.0`). If all three fail and Hyprland says that the session is open, a
notification says so. If Hyprland says it's locked, or nothing at all, they're tried again, after 2 seconds and then twice as long each time, up to 30.

`misc:allow_session_lock_restore` has to stay on. Without it, Hyprland lets nobody take over the lock of a program that died.

Hyprland reports `locked` as soon as a client asks for the lock, before that client has drawn or can take a key.
Until it draws, Hyprland shows the desktop for up to `misc:lockdead_screen_delay`.
That is right for a session that is just being locked and wrong for one that already was, so `lock_round` sets the delay to 0 before each start on a
locked session. It's back at 1000 ms when `digitalis lock` ends.

## When to replace a lock screen

Ours reports through a pipe (`--ready`): first when Hyprland has given it the lock, then once a second from GTK's main loop, where the password is
typed. If it isn't up in 10 seconds, the next one has its turn. Once it's up, it gets two silences of 15 seconds. Both count only while Hyprland
answers, because a Hyprland that hangs is what every lock screen would wait for.

A screen that can't be built is tried again as a plain one. If screens are connected and none has a window, the widget stops reporting, so that it's
replaced.

| The widget exits with | `digitalis lock` |
|---|---|
| `0` | Is done: a password was right |
| `1`, or by a signal | Tries the next one |
| `2` | Tries the next one: it couldn't be set up, or couldn't ask for the lock |
| `3` | Leaves the lock to its owner, if Hyprland confirms it and it isn't the lock of one of ours that died |

Hyprlock reports nothing, so there is only Hyprland's word. If that went from open to locked while hyprlock was starting, it works, and
`digitalis lock` waits for it even if it hangs later. If the session was locked before, nobody can tell, and hyprlock gets a minute, enough to type a
password. It can also exit with 0 without having unlocked, so Hyprland is asked twice after that.

As soon as ours is up, any other lock screen is ended: one whose `digitalis lock` was killed would stay, unseen, and `watch.keep_lock` would take it for
one that works. That check, in the session's watch, starts `digitalis lock` again when the session is locked and no lock screen is there.

## Authentication

The installer writes `/etc/pam.d/digitalis-lock` with `common-auth` and `common-account`, unless there's one that it hadn't written.
`pam_service()` takes `digitalis-lock`, then `hyprlock`, then `login`. `pam_acct_mgmt` is left out, because the session exists already.

A thread calls `pam_authenticate`, and only `PAM_SUCCESS` for the `Talk` that is current and hasn't expired unlocks. Cancelling first makes the attempt
invalid and then withdraws its questions, because an optional PAM module can still report success afterwards.

- All screens share one `Gtk.PasswordEntryBuffer`, which keeps what is typed out of swap and wipes it. Copies in Python can't be wiped for certain.
- The inspector, the context menu, showing the text, the emoji picker and pasting with the middle button are blocked.
- GTK's own input method (`GTK_IM_MODULE=simple`) reads the keys. The one for Wayland leaves dead keys to an input method that isn't there, so the é of
  a password arrived as e.
- `common/which_layout.py` names the keyboard layout, because the dots wouldn't show the wrong one.
- `common/paste.py` lets a paste in only if the field still hides what is typed and the question is the one it was meant for.

The widget sets `LockedHint` once it has the lock and clears it as it unlocks. `digitalis lock` clears it as well, for a lock screen that died.
The administrator's prompt puts its request back in the queue while the hint is set and a lock screen runs.

## The sleep guard

The computer must not be sent to sleep on the word that it's locked while a password is just opening it. `common/sleeping.py` has the one file lock that
prevents it, `opening.lock`. The lock screen takes it for itself before it unlocks. Whoever sees the computer to sleep takes it shared, looks whether
the session is locked, and keeps it until the computer is on its way. The lock screen needs it only to unlock, so a replacement can always start.

There are two who see it to sleep:

- **`digitalis sleep`** holds it through `systemctl suspend`, and asks for a lock first if there is none. If the file can't be had, it doesn't sleep. If
  `systemctl` doesn't answer in time, nobody knows, and the computer sleeps when it can.
- **The guard**, `guard.py`, is there for every other way: the lid, another program, hypridle dead or just being restarted. It's a thread of the
  session's watch with a delay lock from logind. On `PrepareForSleep(true)` it takes `opening.lock`, asks for a lock if there is none, lets go of
  logind's delay once Hyprland confirms, and keeps `opening.lock` until the computer has slept or stays up after all.

After `InhibitDelayMaxSec`, 5 seconds unless the system says otherwise, logind sleeps without anyone's word. A closed laptop that stays awake in a bag
would be worse.

Hypridle runs `digitalis lock` when the time is up, before sleep, and when another program asks logind for a lock. Keep its `inhibit_sleep = 3`, and
turn the screens on with `dpms on` after waking.

The widget subscribes to logind's signal before it reads `PreparingForSleep`, so that no change falls in between. An announced sleep empties the field
and calls off the check under way, and so does one that is noticed only afterwards, by `CLOCK_BOOTTIME` having run ahead of `CLOCK_MONOTONIC`.
A password that was already accepted waits until it's certain that the computer stayed awake, or doesn't count.

If the file can't be opened, the guard goes by Hyprland alone and the widget unlocks without it. [Hyprlock](../reference/lock.md#sleep) knows nothing of
all this.

### When one of them is stopped

A stopped process (`SIGSTOP`, a debugger) keeps its file lock, and with it would keep you out. `sleeping.retire` ends such a one: only if it's yours, is
exactly the command expected, and was found stopped at two looks in a row, through a pidfd so that the number can't have gone to another process.
The lock screen does this to a stopped `digitalis sleep` or `digitalis idle watch`, which it finds in `/proc/locks`. The watch does it to a stopped
`digitalis lock` with no lock screen left, a new `digitalis lock` does it to one that is in its way, and its main loop takes `opening.lock` back from a guard that hangs after the sleep is over.

`idle.py` applies new times under `idle-apply.lock`. It restarts hypridle first, while the watch still guards the sleep, and then tells the watch to
read the settings again. `digitalis idle apply` puts a new watch in place, and so does a watch that couldn't be told.

[All pages](../README.md)
