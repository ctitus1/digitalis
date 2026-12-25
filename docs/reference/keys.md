# Shortcuts

Every shortcut, in the order of the [cheat sheet](menus.md#cheat-sheet), which `Super+/` opens and which can run them too.

You can [change any of them](../guides/shortcuts-and-input.md). A key that opens a menu, a panel or the overview closes it as well. Several work while a
menu or a panel has the keyboard; the ones that move windows about don't.

Further down are the [mouse and touchpad](#mouse-and-touchpad), and the keys that work only inside something: [a menu](#in-a-menu),
[a panel](#in-a-panel), [the overview](#in-the-overview), [the capture toolbar](#in-the-capture-toolbar),
[the wallpaper manager](#in-the-wallpaper-manager), [a terminal](#in-a-terminal).

## Open

<!-- facts: keys section="Open" -->
| Shortcut | Action |
|---|---|
| `Super` or `Super+Space` | Launcher |
| `Super+Enter` or `Ctrl+Alt+T` | Terminal |
| `Super+Shift+Enter` | Second terminal (kitty) |
| `` Super+` `` | Drop-down terminal |
| `Super+E` | Files |
| `Super+B` | Web browser |
| `Super+Tab` | Overview: every window on this workspace |
| `Super+V` | Clipboard history |
| `Super+.` or `Super+Shift+E` | Emoji |
| `Super+A` | Sound panel |
| `Super+D` | System console |
| `Super+M` | Window options |
| `Super+Z` | Bar over a fullscreen window |
| `Ctrl+Shift+Esc` | Task manager (btop) |
| `Super+/` or `Super+F1` | This cheat sheet |
| `Super+N` | Clear all notifications |
| `Super+Shift+N` | Bring back the last notification |
<!-- /facts -->

`Super` alone means a tap: pressed and let go with nothing else. `Ctrl+Shift+Esc` brings btop's window here if it's open somewhere else.

## Look

<!-- facts: keys section="Look" -->
| Shortcut | Action |
|---|---|
| `Super+T` | Next mode |
| `Super+Shift+T` | Digitalis menu |
| `Super+W` | Wallpaper on or off |
| `Super+Shift+W` | Next wallpaper |
| `Super+Alt+W` | Wallpaper manager |
| `Super+X` | Next screen effect |
| `Super+Shift+X` | Screen effect off |
| `Super+Alt+G` | Window gaps |
| `Super+Shift+G` | Performance mode |
<!-- /facts -->

`Super+T` goes through the [modes](colours.md#the-modes) and then the ones you saved. `Super+Shift+W` goes through the [scenes](wallpapers.md#scenes),
then your last video, model and playlist. `Super+X` goes through the [screen effects](../guides/colour.md#put-an-effect-over-the-screen) and off. In
performance mode the effect waits until that ends.

## Windows

<!-- facts: keys section="Windows" -->
| Shortcut | Action |
|---|---|
| `Super+Q` or `Alt+F4` | Close the window and its tray icon |
| `Super+F` | Fullscreen |
| `Super+Shift+F` | Maximise |
| `Super+G` | Float or tile |
| `Super+Left`, `Right`, `Up`, `Down` or `Super+H`, `K` | Go to the window that way |
| `Super+Shift+Left`, `Right`, `Up`, `Down` | Snap to a half: same arrow again to maximise |
| `Super+Alt+Left`, `Right`, `Up`, `Down` | Swap with the window that way |
| `Super+Ctrl+Left`, `Right`, `Up`, `Down` | Resize the window |
| `Super+=` or `Super+Ctrl+E` | Even out the tiles |
| `Super+J` | Flip the split: side by side or stacked |
| `Alt+Tab` | Next window |
| `Alt+Shift+Tab` | Previous window |
| `Super+Ctrl+G` | Tab group |
| `Super+Alt+Tab` | Next tab in the group |
| `Super+C` | Centre a floating window |
| `Super+O` | Keep a floating window on every workspace |
| `Super+Alt+P` | Keep its own size inside the tile |
| `Super+left drag` | Move a window |
| `Super+right drag` or `Super+Shift+left drag` | Resize a window |
<!-- /facts -->

- `Super+Q` also asks a tray app or a music player to [quit](windows.md#closing), if that was its last window.
- `Super+Shift+F` fills the space under the bar and keeps the gaps. `Super+F` covers the bar too.
- `Super+Ctrl+G` starts a [tab group](../guides/windows.md#put-several-windows-in-one-tile), or breaks up the one you're in.
- `Super+Alt+P` leaves the window its own size in the middle of its tile. Hyprland calls this pseudotiling.
- `Alt+Tab` stays on this workspace. Hold `Alt` and press `Tab` again to go on.

## Workspaces and screens

<!-- facts: keys section="Workspaces and screens" -->
| Shortcut | Action |
|---|---|
| `Super+1` … `Super+0` | Go to a workspace |
| `Super+Alt+1` … `Super+Alt+0` | Take the window to a workspace |
| `Super+scroll down` or `Super+]` or `Super+PgDn` | Next workspace |
| `Super+scroll up` or `Super+[` or `Super+PgUp` | Previous workspace |
| `Super+S` | Scratchpad |
| `Super+Alt+S` | Send the window to the scratchpad |
| `` Super+Alt+` `` | Put the window in the drop-down |
| `Super+P` | What the second screen shows |
<!-- /facts -->

`0` is workspace 10. Next and previous go through the workspaces that exist. The number of the workspace you're on takes you back to the one before.

You go along with a window that you take to a workspace. The scratchpad and the drop-down take the window and leave you where you are. `Super+P` shows
how the [second screen](../guides/second-screen.md) is used, and each further press picks the next way.

## Capture

<!-- facts: keys section="Capture" -->
| Shortcut | Action |
|---|---|
| `Print Screen` | Screenshot or recording |
| `Super+Shift+S` or `Super+Shift+P` | Screenshot of a selection |
| `Super+Print Screen` or `Alt+Print Screen` | Screenshot of the window |
| `Shift+Print Screen` | Screenshot of the whole screen |
| `Ctrl+Alt+Shift+R` | Record the screen |
| `Super+Shift+C` | Pick a colour off the screen |
<!-- /facts -->

The first two and the recording stop a recording that is running. The whole screen is the one the pointer is on. The colour is copied as a hex value.

## Session

<!-- facts: keys section="Session" -->
| Shortcut | Action |
|---|---|
| `Super+L` or `Super+Shift+L` | Lock |
| `Super+Esc` or `Ctrl+Alt+Del` or `Power` | Power menu |
| `Super+Ctrl+Esc` | Keyboard stuck? Take it back |
| `Super+Shift+R` | Reload Hyprland's settings |
| `Super+Ctrl+B` | Replay the start-up check |
<!-- /facts -->

`Super+L` works even when a virtual machine or a remote desktop has taken over the shortcuts. Hold the power key down for some seconds and the power is
cut, as on any computer.

## Media keys

These work on the lock screen too, and show their state on [a small card](panels.md#the-volume-card). Volume up stops at 100%, and the brightness keys
are for the built-in screen.

<!-- facts: keys section="Media keys" -->
| Shortcut | Action |
|---|---|
| `Volume up`, `Volume down` | Volume |
| `Mute` | Mute |
| `Microphone mute` | Mute the microphone |
| `Brightness up`, `Brightness down` | Screen brightness |
| `Play` or `Pause` | Play or pause |
| `Next` | Next track |
| `Previous` | Previous track |
| `Stop` | Stop playback |
<!-- /facts -->

## Without the key

Every shortcut has a command that does the same, for a menu row, a script or another key. In `~/digitalis`, this names it, with the line that takes the
key off and the other keys for the same thing:

```sh
python3 tools/docs json keys super+t
```

Most are commands of [`digitalis`](commands.md). The two for notifications are `makoctl dismiss --all`, which clears them, and `makoctl restore`, which
brings the last one back. Only dragging windows about needs the mouse.

## Mouse and touchpad

`Super` and a mouse button work anywhere in a window, so you don't need to aim for an edge or a title bar.

| Gesture | What it does |
|---|---|
| `Super+left drag` | Moves the window, or drops it in a [drag zone](windows.md#drag-zones) |
| `Super+right drag` or `Super+Shift+left drag` | Resizes the window |
| Drag an edge or the gap between tiles | Moves that edge alone |
| Drag a corner | Resizes both ways |
| Double-click the gap between tiles | Evens out the tiles on this workspace |
| Drag a [title bar](windows.md#title-bars) | Moves the window |
| Double-click a title bar | Maximises the window, or restores its size |
| Swipe up with 3 fingers | Opens the [overview](windows.md#overview). Down closes it |
| Swipe sideways with 3 fingers | Goes to the next workspace that way |

Scrolling direction and speed are set [in your own file](../guides/shortcuts-and-input.md#turn-the-scrolling-round-or-speed-up-the-pointer).

## In a menu

| Key | Does |
|---|---|
| `Down`, `Tab`, `Ctrl+N`, `Ctrl+J` | Next row, and round again at the end |
| `Up`, `Shift+Tab`, `Ctrl+P`, `Ctrl+K` | Previous row |
| `PgDn`, `PgUp` | A page |
| `Ctrl+Home`, `Ctrl+End` | First row, last row |
| `Ctrl+Tab` | The launcher's next tab, with what you typed |
| `Home`, `End`, `Ctrl+A` | In the search text: its start, its end, all of it |
| `Ctrl+V`, `Shift+Insert` | Paste into the search |
| `Ctrl+Backspace` | Delete a word |
| `Backspace` in an empty search | Back to the menu this one came from |
| `Esc` | Close |

The wheel moves the selection as well. The launcher and the cheat sheet have the same keys.

## In a panel

A panel has the keyboard once you've clicked its reading.

| Key | Does |
|---|---|
| `Tab` | The next control |
| `Left`, `Right` | The panel beside it, unless a slider or a text field is using the arrows |
| `Esc` | Close |

## In the overview

| Key | Does |
|---|---|
| Arrow keys, `Tab`, `Shift+Tab` | Another card. `Down` from the last row goes to the strip, `Up` comes back |
| `PgUp`, `PgDn` | Look into the workspace before or after |
| `Enter`, `Space` | Go there. In a search `Space` is a space |
| `Backspace`, `Ctrl+Backspace` | Take back a letter, or the whole search |
| `Delete`, `Ctrl+W`, `Ctrl+Q` | Close the window |
| `Alt+1` … `Alt+0` | Move the window to a workspace. `0` is workspace 10 |
| `Alt+S`, `` Alt+` `` | Move it to the scratchpad, or into the drop-down terminal |
| `Esc` | Let go of a drag, clear the search, or leave |

`Super` may stay held with the `Alt` keys.

## In the capture toolbar

| Key | Does |
|---|---|
| `S`, `C`, `W` | **SELECTION**, **SCREEN**, **WINDOW** |
| `V` | **SCREENSHOT** or **RECORD** |
| `P` | Show the pointer in the picture, or hide it |
| `G` | Record with the GPU or the CPU. It's remembered |
| Arrow keys | Move the selection |
| `Ctrl` + arrows | Change its size |
| `Shift` as well | 10 times as far |
| `Enter` or `Space` | Take it, or start recording |
| `Esc` | Cancel |

With nothing drawn yet, `Enter` or an arrow puts a rectangle in the middle to start from.

## In the wallpaper manager

Type to search, or on **PLAYLISTS** to name a new one.

| Key | Does |
|---|---|
| Arrow keys, `Home`, `End` | Go through the pictures or the effects |
| `Tab`, `Shift+Tab` | Next pane or control, and back |
| `Ctrl+Tab`, `Ctrl+Shift+Tab` | Next tab, and back. `Ctrl+PgDn` and `Ctrl+PgUp` too |
| `Enter`, `Space` | Take the picture. On a playlist `Enter` plays it, on an effect it saves at once |
| Hold `P` | See the wallpaper through the manager. Tapped, it's a letter |
| `Ctrl+F` | To the search, or the playlist's name |
| `Ctrl+O` | Add files |
| `F2` | Rename |
| `R` | Add to a playlist |
| `Alt+Up`, `Alt+Down` | Move the item in its playlist |
| `Delete` | Remove what is selected. In a playlist the next item is selected then, so twice removes two |
| `Ctrl+Z` | Undo |
| `Esc` | Cancel the renaming, clear the search, leave the field, close |

A drag at the header moves the window, and a wider one shows more pictures. The wheel scrolls past a slider without moving it.

## In a terminal

Ghostty and kitty share these with Terminator.

| Shortcut | Does |
|---|---|
| `Ctrl+Shift+C`, `Ctrl+Shift+V` | Copy, paste |
| Middle-click | Paste what is selected, without copying it first |
| `Ctrl+Shift+T` | New tab |
| `Ctrl+Shift+O`, `Ctrl+Shift+E` | Split one above the other, side by side |
| `Alt` + arrow | Go to the pane that way |
| `Ctrl+Shift+W` | Close the pane |
| `Ctrl+Shift+X` | Zoom the pane, and back |
| `Ctrl+Shift+F` | Search what was printed |

If there's no pane that way, Ghostty passes `Alt` and the arrow on to the program. What you copy also goes into the
[clipboard history](../guides/find-things.md#paste-something-you-copied-earlier) on disk. What you only select doesn't.

Only in Ghostty:

| Shortcut | Does |
|---|---|
| `Ctrl+Shift+Enter` | Split where there's more room |
| `Ctrl+Shift+H`, `J`, `K`, `L` | Go to the pane left, below, above, right |
| `Ctrl+Shift+R` | Read Ghostty's settings again |

[All pages](../README.md)
