# Lock the screen, and choose when it sleeps

`Super+L` locks the screen. Look for the lock screen before you walk away: it's the only proof that nobody else can use the session.

## Lock it

`Super+L` works even while a virtual machine or a remote desktop has taken over the other shortcuts. `Super+Shift+L` does the same, and so does
`digitalis lock`. Wait for the password field before you type.

**If the desktop is still there, the session may still be open.** Press `Super+L` again. If it still won't lock, save your work, log out, and
[find out why](troubleshooting.md#the-screen-wont-lock).

A recording is told to stop, but the lock doesn't wait for it. If it matters, [stop it yourself](capture.md#record-the-screen) first.

To unlock, type your login password and press `Enter`. You can begin on one screen and finish on another. If a screen shows no field, try the other one.
[Codes, wrong passwords and checks that hang](../reference/lock.md#unlock)

## Put it to sleep

Pick *Sleep* in the Power menu (`Super+Esc`), or run `digitalis sleep`. The screen locks first, and without a certain
lock the computer doesn't sleep: a notification says **The computer is still awake**. Press `Super+L` then, and see the lock screen before you leave.

**Closing the lid can put the laptop to sleep unlocked**, because the system doesn't wait for long. To be certain, lock it before you close it.
[How sleep goes](../reference/lock.md#sleep)

## Choose when it locks and sleeps

Leave the laptop alone on battery, and this happens:

| After | What |
|---|---|
| <!--n:idle_dim-->4<!--/n--> min | The built-in screen dims to 15%, or to a third if that's less |
| <!--n:idle_lock-->5<!--/n--> min | The screen locks |
| <!--n:idle_off-->6<!--/n--> min | The screens go off |
| <!--n:idle_sleep-->30<!--/n--> min | It locks if it hasn't, and sleeps |

Plugged in, a laptop does none of it, unless its charger is too weak and the battery runs down past 20%. A computer without a battery always does.

To change that, rest on **BAT** in the bar and look under **WHEN IDLE**, or go to *Lock and sleep times…* in the Power menu.

- *Lock after* moves the first three together: the screen dims a minute before, and goes off a minute after. **NEVER** switches off all three.
- *Sleep after* stands on its own, and still locks first. It never comes less than a minute after the screens have gone off.
- *Plugged in* is **STAY AWAKE**, or **SAME TIMES** to do as on battery. The row is there only if the computer has a battery.
- *Stay awake for now* holds all of it off, on battery too, until you switch it off or log out. The times stay as they are.

In a terminal, this locks after 10 minutes and never sleeps by itself:

```sh
digitalis idle lock 10m
digitalis idle sleep never
digitalis idle awake on       # for now: off ends it, and so does logging out
```

A key or the pointer brings a dimmed screen back, and so does plugging in with **STAY AWAKE** on. If you pull the plug, the times start to count again.
They also count, even plugged in, once the lock screen is up.

## Keep it awake for a film

You needn't do anything. **A fullscreen window keeps the laptop awake and unlocked, on battery too**, even if the video in it is paused. Leave
fullscreen or press `Super+L` before you go.

Fullscreen terminals and a paused `mpv` don't count. A game that Digitalis recognises counts in a window as well. And any app can ask for it, as `mpv`
does while a film runs.

## Leave for the day

`Super+Esc` has *Log out*, *Restart* and *Shut down*. Each asks once more before it closes anything. Save first, because not every app
reminds you. [What happens to open apps](../reference/lock.md#log-out-restart-or-shut-down)

[All pages](../README.md)
