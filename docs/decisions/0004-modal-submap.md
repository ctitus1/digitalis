# 0004 The modal submap and giving the keyboard back

While a Digitalis layer holds the keyboard, Hyprland uses a submap without the shortcuts that act on windows.
The layer gives the keyboard back in two steps before it unmaps, so that neither keys nor the view go to another window or workspace.

_Decided 2026-12-11, completed by 2026-12-22. Seen on Hyprland 0.53.3 and GTK 4.22._

Two terms: a layer *holds the keyboard* while it is mapped with the keyboard mode `EXCLUSIVE`.
A window *has focus* while it is Hyprland's active window, which it can remain under such a layer.

## Context

Menus, the launcher, the overview, the console, the capture overlay, the password prompt and pinned panels are layers that hold the keyboard.
Hyprland's rules around them:

1. It runs its own shortcuts first. `Super+Q` closed the window behind a menu, and `Super+3` switched the workspace under it. Gestures aren't shortcuts, so no submap stops a swipe.
2. While a layer holds the keyboard, it refuses every change of focus, including the one that belongs to a workspace switch. Focus stays on the window of the old workspace.
3. When a layer goes from `EXCLUSIVE` to `NONE`, it looks under the pointer (`refocusLastWindow`). A surface there that takes the pointer but not the keyboard makes it focus its previous window and show that window's workspace. It passes over a surface that was `ON_DEMAND`.
4. When a layer unmaps, it moves the pointer in place. With `follow_mouse`, the window under the pointer then gets focus if the pointer moved within the last 0.5 s.
5. It clears focus only with no surface under the pointer. The bar is a surface, so with the pointer there, focus stays on a window of a hidden scratchpad.
6. After a screen is unplugged (`CMonitor::onDisconnect`), its workspaces move behind what another screen shows, and focus stays on the window there.
7. After an unlock, it gives the keyboard only to what is under the pointer. A panel opened from the bar, with the pointer still on the bar, stayed up and heard no key.
8. Focusing a window on a hidden workspace shows that workspace, and the request can take up to a second.

GTK adds one: it commits nothing for a window that it doesn't draw, so a new input region doesn't reach Hyprland while the window is invisible.

What this caused, before each part was handled:

| Seen | How often |
|---|---|
| An emoji picked with a click was typed into the window under the menu's card (4) | when the pointer had just moved |
| A swipe to an empty workspace under a menu snapped back when the menu closed (2, 3) | 10 of 12 |
| The same with the next menu, closed with Esc while the pointer was on the bar (2, 3, 5) | 8 of 8 |
| Keys reached nothing after the scratchpad was put away on another workspace (5) | 2 of 2 |
| A switch straight back while a menu closed was undone (8) | 6 of 6 |
| A process killed after it took the keyboard and before its layer was up left the shortcuts off | 2 of 3 |

Tried and dropped:

- A Hyprland plugin that hooked its focus code. It depended on internals and needed a compiler on every machine.
- Emptying the input region first and setting `NONE` a frame later. The region never arrives (see GTK above): still 6 of 6 wrong.
- Leaving a closing window at an opacity of 1/255 while it lets go. Each step went out in a frame of its own, and the window under the pointer got focus in 8 of 18.
- Counting every motion event as a move of the pointer. GTK repeats the position when something changes under a resting pointer, and Hyprland sends one when a surface maps. The console then stayed mapped for up to 0.6 s more, at random.

## Decision

`widgets/common/modal.py` is the only module that sets the keyboard mode of a layer that can be `EXCLUSIVE`.

- **Submaps.** `sync()` chooses `modal`, `void` or the default from the records in `modal.d` and Hyprland's state. A lock on the folder orders the processes.
  The shortcuts of `void` are copied from the live ones each time. Written out in `binds.conf`, a shortcut of someone's own was dead there.
- **One layer in front.** A layer closes, as with Esc, when another takes the keyboard after it, when its screen shows another workspace, and on `Super+Ctrl+Esc`. Only the last closes the password prompt, and nothing opens over it: a password typed into a launcher that came up over the prompt would be a search.
- **An early Escape.** Hyprland gives a layer the keys with its first frame: 0.01 to 0.5 s after the submap on a laptop, up to 1 s on a virtual graphics card. An `Esc` before that went to the window behind, and the layer stayed (12 of 12). A bind in `modal` that doesn't consume the key now tells the holder, which closes. The window behind still gets that `Esc`, and other keys typed that early.
- **Giving the keyboard back.** `let_go()` sets `ON_DEMAND`, waits for a frame, then sets `NONE` (right in 24 of 24). If the view changed under the layer, it first focuses the window that Hyprland would have chosen on the switch, and waits up to `SEEN_S` until Hyprland has shown a frame with `ON_DEMAND`. A limit of 0.1 s was too short for a virtual graphics card: 9 of 32 switches were undone, 0 of 96 since. The window unmaps once a pointer that moved over it has rested for `FOLLOW_S`.
- **Changing nothing else.** `focus_in_front()` reads what the screens show before and after the focus in the same request, and restores what the focus changed.
- **A window that opened meanwhile.** Hyprland gives no focus to one that opens under a layer with a keyboard mode, `ON_DEMAND` included, and an app started from the launcher can be that quick. Its keys went to the window before (15 of 15 on a busy GPU). The watcher focuses it once the layer has closed (11 of 11).
- **A Hyprland that stands still,** as on a busy GPU, answers nothing for up to 3 s. A hand-over that gave up at the first missing answer brought the old workspace back. It now goes on once Hyprland does, and the overview stays mapped until then.
- **The watcher** removes the records of dead processes and moves focus off a hidden window. It follows each holder by a pidfd, because a process that dies before its layer is up causes no event.
- **After an unlock,** the holder goes to `ON_DEMAND` for a frame and back to `EXCLUSIVE`, which makes Hyprland give it the keyboard again.

## Consequences

- A widget that sets the mode itself leaves the shortcuts of the window behind active.
- The capture overlay sets `covers=True`: the border behind it stays lit, because Hyprland takes 300 ms to light it again and the first frames of a recording would show that.
- Every workspace of a screen with an open scratchpad is tagged for dimming, not only the visible one. Tagged at the switch, windows came in bright and dimmed over about 250 ms.
- Without inotify (a user has 128 instances by default, for all programs), layers open as usual but don't close for each other.
- Two workspace switches within about 50 ms under the overview could still end on the first one (1 of 16, before `focus_in_front()`; not measured since).
- Window rules depend on the tags: `digitalis-under` dims a window in `config/hypr/rules.conf`, `digitalis-behind` puts its border out in `templates/hyprland-colors.conf`.

| Test | Holds |
|---|---|
| `tests/windows/test_modal.py` | Dropped connections, unanswered requests, a holder that dies early, `focus_in_front()` |
| `tests/windows/test_nest.py` | An unplugged screen, a holder that is killed |
| `tests/session/test_residents.py` | An `Esc` before the layer has the keys, for each widget as it starts |
| `tests/session/test_switch_back.py`, `test_overview_switch.py` | A workspace switch under a menu, a panel, the console or the overview, and straight back |
| `tests/session/test_own_keys.py` | `void`, reached with the pointer on the bar, and the shortcuts of `local.conf` in it |
| `tests/session/test_stall.py` | All of it while Hyprland stands still, and a window that opens under a menu |
| `tests/session/test_lock_keys.py` | The keyboard after an unlock |
| `tests/surfaces/test_no_inotify.py` | Layers without inotify |

No test has a touchpad or a real cable.

## Remove when

Rule 1 is how layers work, so the submap stays. The rest works round Hyprland 0.53.
On a new version, set `NONE` directly in `let_go()`, return 0 from `rest_s()` and empty `LEFT_BEHIND`, one at a time. Run the tests above, then try the cases of the table by hand.
