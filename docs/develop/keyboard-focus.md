# Keyboard focus and submaps

Hyprland runs a shortcut before a menu sees the key, so `Super+Q` with a menu open would close the window behind it.
`widgets/common/modal.py` changes Hyprland's set of shortcuts (the submap) while a layer has the keyboard, and gives the keyboard back afterwards.
[Decision 0004](../decisions/0004-modal-submap.md) has the reasons, and what was tried before.

## Take the keyboard in a widget

1. Call `modal.keyboard(win, mode, close=…)` instead of GTK's `set_keyboard_mode`.
   `close` closes the window when a newer holder comes or the workspace changes. Without it, the window never gives way.
   With `front=False` you handle a change of workspace yourself.
2. Ask `modal.refused()` before you open. It's true while a system prompt has the keyboard.
3. To close, make the layer invisible, call `modal.let_go(win, done)` and unmap it in `done`.
   Draw one frame at `resident.UNSEEN` first and set the opacity to 0 after it.
   GTK sends no frame at 0, so the last picture would stay on the screen until the layer unmaps.

`digitalis modal status` names the holders, and `Super+Ctrl+Esc` (`digitalis modal release`) makes all of them let go.

## The four submaps

| Submap | When it applies | What works |
|---|---|---|
| `modal` | A Digitalis layer holds the keyboard | Shortcuts with the flag `u` in `binds.conf`, and what the layer takes itself |
| `void` | There is no holder, and focus is on a window that is out of sight | The same, and every shortcut that acts on no window, from `binds.conf` and `local.conf` |
| `locking` | From a key that locks until the lock screen has the keyboard | Shortcuts with the flag `u` |
| `default` | Otherwise | Normal shortcuts |

In `scripts/guard.conf`, `modal` has a catch-all that swallows every other combination with `Super`, which GTK would type as a letter.
The events `digitalis:send:N` for the overview have to stand before it.
The submap also keeps the mouse from dragging windows and scrolling through workspaces.
That file is read after `local.conf`, because `unbind = all` there clears every submap read before it. It lies in `scripts/`, which is linked
as a folder: a new file is there as soon as an update has pulled it.

An empty scratchpad can leave focus behind when the pointer rests on the bar.
With `input:special_fallthrough` off, focus is stale if the active, unpinned window lies outside its screen's frontmost workspace.
In `void`, the catch-all absorbs remaining keys and posts `digitalis:modal-sync` to recheck focus.

Hyprland has no shortcut in two submaps, so `sync()` copies them into `void` before it enters it, and again after a reload.
It reads them from Hyprland, so a person's own shortcut works there too, and one that was replaced or unbound doesn't come back.
Left out is what acts on the window with the focus: any dispatcher that isn't in `FREE`, `digitalis close`, `snap` and `equalize`, and a `hyprctl dispatch`
of such a dispatcher. A script that closes the window in front by itself can't be told apart, and is copied.

A submap that someone made in `local.conf` is left alone while nothing here needs `modal` or `void`,
and comes back when the menu over it closes.

## Locking and unlocking

The `Super+L` shortcuts enter `locking` themselves, so no key reaches the window behind while the lock starts.
The menus enter it before they let go of the keyboard for a row that locks (`modal.before_lock()`).
For any other key that runs `scripts/lock.sh`, `digitalis lock`, `digitalis sleep` or `loginctl lock-session`, `modal.py watch` adds the same two shortcuts after each reload.
The command enters it as well, for a lock that no key started, but later: when Hyprland has stood still, it reads all waiting keys before it hears of that.
`modal.sync()` leaves that submap alone.
`digitalis lock` ends it when its lock screen is ready or none could start.
`scripts/lockkeys.sh`, which Hyprland starts with the same key press, ends it after 2 seconds if the supervisor died or hangs.
Time in which Hyprland stands still doesn't count.

After an unlock, Hyprland gives the keyboard only to what is under the pointer, which may be another window, the bar or the wallpaper.
`digitalis lock` therefore returns it: a mapped holder takes it back on the `modal.d/.opened` notice.
Otherwise the window that had it at the lock is focused, or the front window used last if that one is no longer in front.

## How holders are followed

A process holds the keyboard while one of its layers is mapped in `EXCLUSIVE` mode. `modal.keyboard()` then writes a record for it,
`modal.d/PID.START_TIME`, with when it took the keyboard, what kind of holder it is and whether it covers the screens. From these records, `sync()` works
out the submap and two window tags, one process at a time under `modal.d/.lock`:

- `digitalis-under` dims the windows behind an open scratchpad or drop-down, except pinned ones. Leave `dim_special` at 0: it would dim the bar as well,
  which lies below the windows so that it doesn't swallow the end of a drag.
- `digitalis-behind` gives the window in front the border of one without focus, since the keys don't go there. A layer that hides every screen behind
  still pictures passes `covers=True` and is left out of this, or the border would be seen fading back afterwards.

When a layer goes, Hyprland gives the keyboard to the window under the pointer if the pointer has just moved. So `let_go()` first stops taking the
pointer and gives the focus back in two steps, `ON_DEMAND` and `NONE`. It calls `done` once the layer can go without that happening.

Hyprland gives no focus to a window that opens while a layer has the keyboard or is giving it back, and doesn't make up for it.
The `modal` watcher does, once the layer has closed, unless another window got the focus meanwhile.

When any layer closes, a notification or the bar as well, Hyprland acts as if the mouse had moved, and focuses the screen with the pointer. The window on
the other screen keeps the keys, but the next shortcut and the next window go astray. The `modal` watcher puts that right. It goes by the pointer: a
person who goes to an empty screen leaves the same events, but the pointer has moved since the focus was last right, by hand or because Hyprland takes it
along. The order of the events doesn't tell, as a busy computer sets the submap late. The pointer can also rest where Hyprland would take it, or stay put with
`cursor:no_warps`. So the focus only goes back within 1.5 seconds of a layer's end. The cheat sheet runs its shortcuts within that time, so for one that can
lead to another screen it first says so, with the custom event `digitalis:goes`.

A holder that dies leaves its record behind. The `modal` watcher clears it away, and puts the focus right after a special workspace or a screen has gone.
For that, the wallpaper must take no input at all, or Hyprland wouldn't let go of the focus over the bare desktop.

`digitalis modal release` touches `modal.d/.release`, which every holder watches, password prompts included. Those that stay are stopped, but only if the
record is still the same one: a menu that you opened a moment ago isn't meant.

[All pages](../README.md)
