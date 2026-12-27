# Windows and the compositor

How Digitalis talks to Hyprland, and what it does about windows that Hyprland doesn't do itself.

## Talk to Hyprland

Widgets use `widgets/common/hypr.py`, and commands `hypr_ipc` in `lib/digitalis/hypr.py`. Both write to Hyprland's socket, so no program has to start.

| Call | For |
|---|---|
| `hypr.request("dispatch workspace 3")` | One request, its answer as text |
| `hypr.get("monitors")` | One question, its answer as JSON |
| `hypr.answered("monitors", wanted=…)` | JSON answers for what a key opens. It asks until Hyprland answers, which can take seconds on a busy GPU. On a worker only |
| `hypr.batch(…)` | Several requests in one round trip. Hyprland draws no frame between them |
| `hypr.options("general:gaps_in", …)` | The values of settings |
| `hypr.follow(saw, again)` | Every event, a line at a time. `again` is called after a lost connection, to read everything anew |

Both sockets are in `$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/`. `hypr.py` knows these limits of Hyprland 0.53, which bite whoever writes to the socket directly:

- After a request to `.socket.sock`, call `shutdown(SHUT_WR)`.
  Otherwise Hyprland waits for more when the request is an exact multiple of 1,023 bytes long.
- Begin a request that has a `/` further on, such as a path, with a `/` of its own.
  Hyprland takes the letters before the first `/` for flags, up to a space. The `r` of `setcursor` or `keyword` then reloads everything, as `hyprctl -r` does.
- Read `.socket2.sock` as fast as events come. Hyprland drops a slow reader.
- `dispatch setprop` can't be taken back for a window. Don't use it on one that isn't yours.

A shortcut can also post an event of its own with the dispatcher `event`: `digitalis:press` for a drag, `digitalis:send:3` for the overview,
and `kz:PART` for [the lighting of a key](../keyboard/README.md#key-events-and-patches). It starts no program.

## Settings and rules

- `config/hypr/` is linked into `~/.config/hypr/`. `hyprland.conf` sources the rest, then the user's `local.conf`. After it come the
  fragments in `current/` for what can be switched (`fx`, `perf`, `gaps`, `display`), which are empty while it is off, and `scripts/guard.conf`.
- `binds.conf` is also the text of the cheat sheet. A section comment is a heading, and a `bindd` description is a row.
- `rules.conf` has the window rules, in the block form of Hyprland 0.53.
- The rules that dim a border while its window is behind a menu or a scratchpad are in `templates/hyprland-colors.conf`, because they need the mode's
  colours. Write such a colour as a gradient of one colour. Hyprland 0.53 forgets where two plain colours came from (`BORDER_COLOR` in
  `WindowRuleApplicator.cpp`) and leaves them on the window.
- Hyprland's own reload is off, because a mode switch writes many files. [The watch](architecture.md#the-sessions-watch) reloads after an edit of yours, and leaves `current/` out.

## What Digitalis adds

| What | Where | How it works |
|---|---|---|
| Drag zones, splitting on a drop | `widgets/zones/zones.py` | Hyprland reports no drags. The widget looks where the focused window and the pointer are, up to 20 times a second. A window that keeps its place at the pointer is being dragged |
| Putting a window in a half | `zones/place.py` | A tiled window becomes one side of the workspace's first split. A floating one is moved and sized. `digitalis snap` uses the same code |
| Alt+Tab by last use, fullscreen that comes back | `zones/recent.py`, its list in `zones/switcher.py` | Hyprland takes a window out of fullscreen when another gets the focus. The code compares two looks: if the focus moved in between, the window gets it back later |
| Palettes above their main window | `zones/kin.py` | Hyprland raises a window over its own dialogs and doesn't say which is whose. The code goes by the process, and by which windows opened floating |
| Edges, corners and even shares | `zones/tiles.py` | Hyprland tells where windows are, not the tree of splits behind them. The code resizes each window by a few pixels, looks which line moved, and undoes it, all in one batch |
| The cursor over an edge | `zones/edges.py` | A surface over the gaps that asks for the right cursor and is marked as invisible, so that Hyprland doesn't draw it |
| A window at its smallest size | `zones/place.py` | Hyprland moves a window that is asked for less than its app allows. `settle()` and the edge drag put it back |
| The overview | `widgets/overview/` | `capture.py` asks Hyprland to draw each window into a buffer of the GPU, also a window on another workspace |
| Waking a window after a change of workspace | `widgets/thaw/thaw.py` | A window of 1 × 1 pixel opens and closes. Hyprland 0.53 then tells the window in front that it isn't suspended |
| The bar over a fullscreen window | `lib/digitalis/peek.py` | Sends `SIGUSR1` to Waybar, which changes its layer |
| Pinned windows on a screen that can go | `lib/digitalis/pins.py` | Unpins them, and takes them along to each workspace instead |
| Steam at rest while out of view | `lib/digitalis/unseen.py` | Sets the X11 state of a minimised window on Steam's windows |
| Closing a window and its program | `lib/digitalis/closing.py` | `dg.sh close` closes the window at once. The command then asks a program that stays in the tray to quit |
| The pointer in a new theme | `widgets/common/recursor.py` | Makes Hyprland draw the pointer again without a movement |

Four limits shape most of this:

- **XWayland windows report less.** They never hear that they can't be seen, and a menu of theirs is a window to Hyprland. `common/xpopup.py` tells the two apart.
- **A press can be lost.** The title bar plugin swallows the button, so the code looks at what the window does and not at the button.
- **Any map of a window moves focus or the pointer.** [Keyboard focus](keyboard-focus.md) has what follows from that.
- **An address is used again.** Hyprland gives a closed window's address to the next one, so an address alone doesn't say that it's the same window.

## Try it

`tools/dev run zones` starts one widget in a Hyprland of its own, and `tests/windows/nest.py` does the same for a test.
Neither can show a real pointer or a second screen's timing. [Testing](testing.md#what-no-rig-shows) says what is left to look at by hand.

[All pages](../README.md)
