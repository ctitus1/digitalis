# Windows and workspaces

How big, how far and under which conditions: what windows do when you drag, snap, resize, group or close them.

To arrange them, start with [the guide](../guides/windows.md).

## Halves

`Super+Shift` and an arrow puts a window on that half, from maximised and fullscreen too. A pointer that rests on the window moves with it. If there's
no other tile, or you use another layout than `dwindle`, the window floats in its half instead.

## Even tiles

Evening out gives each column and row its fair part. A stack counts as one column and a tab group as one tile. Floating windows stay as they are.

It needs `dwindle`, and nothing on the workspace may be maximised or fullscreen. With a window that keeps its own size in its tile (`Super+Alt+P`), the
tile changes around it, and at least one ordinary tile is needed to move a split. `Super+J` needs `dwindle` too, and does nothing in another layout.

## Floating windows

A window that would float larger than the space there is gets smaller and goes to the centre. One that its app makes larger or moves off the screen,
such as a launcher after its splash, comes back inside. You can still drag one half off the screen. Dialogs that open at the same place
step down and to the right, so that each one shows.

`Super+Alt` and an arrow moves one by 40 px, up to the edge. From there the next press takes it to the screen beside it. `Super+Ctrl` and an arrow makes
it larger until it reaches the edge.

The palettes and dialogs of a program stay above its main window, and go with it to another workspace.

### When a new window opens under one

A new tile doesn't stay hidden behind a floating window that isn't pinned.

- A floating window that fills a half joins the tiles on that side (in `dwindle`).
- If one still covers more than 40% of the new window, the new one floats in front, in the centre, or a little lower and to the right if something
  floats there already.

On a workspace you aren't looking at, that happens when you go there.

### When there are many tiles

A new window halves the one with the focus. If it would get less than 280 × 160 px, it halves the largest one instead.

## When a window wants you

A program may bring its own window to the front, as a click on a link or on its notification does. A bell in a terminal doesn't: its workspace takes the
warning colour on the bar, and you stay where you are.

## Resize a window

Drag an edge, or the gap between two tiles, to move that one boundary. Drag a corner, or the point where gaps meet, to move both. The pointer shows
which it will be: a fan with a bar for an edge, with a bracket for a corner. A plain arrow at the outside means there's no split to move.

`Super` with a right drag, or `Super+Shift` with a left drag, resizes from anywhere inside the window.

You can grab an edge from 12 px outside to 5 px inside, and at the top the first 4 px of the title bar. In a terminal it's half the padding, at most 8
px. A corner reaches a quarter of the way along each side, from 40 to 96 px, and never more than a third of a short one. Menus over a gap still get
their clicks.

## Drag zones

While you drag a window, the places light up where it can go:

| Drop it on | And it gets |
|---|---|
| A workspace's number on the bar | That workspace. You stay where you are |
| The left or right edge, in the middle | That half |
| A corner | That quarter |
| The top edge, away from the corners | All of it: maximised |
| The layout strip | The cell that is lit |
| Another tile | The side of it that is lit |

An edge catches the pointer from 28 px and holds it to 64 px, so a shaky hand doesn't lose it. A floating window whose title bar ends up over the bar
at the top is moved down again. The keyboard never shows a preview.

`Esc` gives up: the window goes back to where it was. A tile among four or more may land beside another one. If you go to another workspace while you
hold a window, it comes along and is dropped there. Hyprland ends a drag at any other key too.

### Layout strip

**LAYOUTS**, below the middle of the bar, offers halves beside or above each other, a third and two thirds either way round, three
thirds, quarters, a column of two thirds in the centre, and **FILL**. Point at a cell or a little below it.

**SPLIT** tiles the window there and gives the rest to the others. **FLOAT** lays it over them. Quarters, middle columns and a window that's alone
always float. Drag a floating one away and drop it outside the zones, and it has its old size again, unless you've changed it since.

### Split a tile

Drag over a tile, towards the side you want. The halves can be split again.

A window that was a tile can be dropped as soon as the right half is lit. One that was floating has to hold still for a moment (450 ms), until
**HOLD TO SPLIT** turns into **SPLIT**. Let go earlier and it stays floating. If you sweep across fast, more than 120 px in 150 ms, no split is
offered. Splitting needs `dwindle`.

## Overview

A click on a window goes there, right to the point you clicked. The search takes titles and apps on all workspaces, the
words in any order and without their accents.

The strip below has your workspaces on this screen, and **+** for an empty one. Named ones come after the numbers. Then comes the scratchpad, if it holds
a window, and the workspaces of your other screens under their names. Rest on one to look into it, or scroll anywhere to step through them. The name or
number of a workspace finds it too.

**Drag to rearrange.** Onto a workspace in the strip, the window goes there and you stay, also if that is on another screen. Onto **+**, it
gets an empty one. Onto another window, the two change places: floating windows also swap sizes, tiles only on the workspace that is on the screen now,
and a tab group may refuse. Anywhere else, nothing happens. A middle-click or the × on a card [closes the window](#closing).

**Carry a file to another workspace.** Drag it out of its program, press `Super+Tab`, and rest on a window or a workspace for half a second: you're
there, with the file still in hand.

[Its keys](keys.md#in-the-overview). A click on the background, or three fingers down, leaves the overview. So does anything that changes what you're
looking at: another workspace, the scratchpad, the drop-down, a screen unplugged. The start-up check isn't shown, nor is the drop-down's own terminal while it's in there.

## Fullscreen

Going to another window on the same workspace takes the first one out of fullscreen. It's fullscreen again when you come back with `Alt+Tab`, a click
into it or the overview, or when the window in between closes. If you or the app ended fullscreen, it stays that way. Browsers stay windows too, because
they end a video's fullscreen for good.

Rest the pointer at the top edge, and **LEAVE FULLSCREEN** appears there. Not over a game.

Variable refresh is off, because turning it on as a window goes
fullscreen can blank the screen for a moment.

## Closing

However you close a window, with `Super+Q`, the × on a title bar, the overview or Window options, an app that would live on in the tray is asked to quit
as well. That ends the music of a player too, unless you [put it out of sight instead](../guides/windows.md#keep-music-playing-without-its-window). If
the app still has another window, such as a question whether to save, it isn't asked to quit.

- Players are asked through MPRIS, where they know it.
- Other tray apps get their own **Quit** or **Exit**, and `SIGTERM` if they stay without a window.
- If the menu of a tray icon has no **Quit**, Digitalis adds one. It closes the app's windows first, so the app can still ask whether to save.
- Steam's window is hidden while it closes, and comes back if it's still there after 4 seconds. Steam isn't asked to quit while a game runs, or when
  the list of windows can't be read.

A terminal asks first while something runs in it. Then `Enter` or a click on **Close** ends that too.

If a program hangs, a notification says so after 5 seconds, and a click on it forces the program to quit.

Parts of the desktop, and work in the background such as Files copying something, are left alone.

*Force quit* is different: it ends the app now. **Anything unsaved is lost.**

## Title bars

They're [optional](../guides/windows.md#get-title-bars). A double-click maximises or restores. The buttons close, maximise, float or tile, and open
Window options.

Some apps bring a title bar of their own, so that there would be two:

- **Brave, Chrome, Chromium, Edge, Vivaldi**: Digitalis turns on **Use system title bar and borders** if you've never chosen it yourself. It does that
  while the browser is closed, at login and after a change of mode.
- **Files, Calculator, Settings** hide their buttons, as long as GNOME has its usual button layout. If you do without title bars, their close button
  comes back.
- **Steam** keeps both. Drag the upper one to move it. Its main window tiles and its dialogs float.
- **Picture-in-picture** has none. Drag the video itself, at least 6 px.
- **The wallpaper manager** and the Screens window are dragged by the top of their card. They have one size, so no zones light up.
- The start-up check and the drop-down terminal while it floats have none either.
- **Without title bars**, drag GNOME's apps by the header they draw themselves.

<details>
<summary>Why it's like this</summary>

**Edges.** To Hyprland, a drag at a border is a drag at a corner, so two boundaries move. Digitalis handles edges itself. The pointer and the drag
have to agree where an edge begins, which is why both ask `Scene` in `widgets/zones/tiles.py`.

**Splits.** Hyprland says where windows are, not how the layout was split. Rows and columns are worked out from the gaps. To find the split that
moves, Digitalis tries a small resize and takes it back before the next frame is drawn.

**Drags.** Hyprland doesn't say when one starts. Digitalis sees that a window follows the pointer, without reading any input device. The title bar
plugin can swallow the moment you let go, so a pointer that stands still is nudged a little to check. The bar lies below the windows for the same
reason: the plugin must get the release over the bar as well, or the window would stick to the pointer.

**Pictures in the overview** come from Hyprland's window sharing, so covered windows are shown too. They stay on the GPU, except on a rotated screen
or with a driver that can't, where they go through shared memory.

**Video controls that come back.** After a window goes fullscreen, the app may not know where the pointer is, and its controls appear again late. Once
the window has settled, Digitalis tells it. Not in games.

</details>

[All pages](../README.md)
