# Arrange your windows

Windows tile themselves, and you can rearrange them with the mouse: drag one onto another and the tile splits where you drop it. The keys do all of it
too.

<img src="../images/zones.avif" alt="A window is dragged over another, half of which lights up and makes room for it. Then it's dropped on the layout strip under the bar" width="100%">

## Put two windows side by side

Hold `Super`, drag one window over the other with the left button, and let go when the half you want lights up. The halves can be split again. It works
on tiles and on floating windows, from anywhere inside the window or by its title bar.

From the keyboard, `Super+Shift+Left` puts the window on the left half and the other tiles share what's left. The same arrow again fills the screen.

## Pick a layout while you drag

Drag towards **LAYOUTS**, below the middle of the bar, and let go on the cell you want. It says beforehand whether the window will join the
other tiles or lie over them. [Every layout and drag zone](../reference/windows.md#drag-zones)

## Make them the same size again

After a few splits, tiles are rarely the same size. `Super+=`, or a double-click on a gap between them, gives each column and row its fair part: three
windows side by side get a third each. If nothing happens, [see what it needs](../reference/windows.md#even-tiles).

To change one boundary, drag the edge or the gap. A corner moves both. `Super+right drag` resizes from anywhere inside the window.

## Let a window float

`Super+G` lifts a tile out over the others, and puts it back. `Super+O` keeps a window with you on every workspace, and `Super+C` centres it.

`Super+Alt` and an arrow moves it a step. `Super+M` lists everything else you can do with the window in front.

## Find a window and move it elsewhere

`Super+Tab`, or three fingers up on the touchpad, lays out every window of the workspace side by side. Click one to go there. Start typing and it
searches the titles and apps on all workspaces.

<img src="../images/workspaces.avif" alt="A window goes to workspace 2. In the overview, the windows line up above small pictures of the workspaces, and the window is dragged back onto workspace 1" width="100%">

The strip below has your workspaces, and **+** for an empty one. Drag a window onto one and it goes there while you stay. Drag it onto another window
and the two change places. [Everything the overview does](../reference/windows.md#overview)

Without the overview, `Super+Alt+1` to `Super+Alt+0` take the window in front to a workspace, and you with it.
You can also drag a window onto a workspace's number on the bar.

`Alt+Tab` goes to the window you used last on this workspace, and a second tap back. Hold `Alt`, and a list shows where `Tab` goes next: the windows
here, then those on other workspaces and on the scratchpad. Let go of `Alt` to go there, or press `Esc` to stay. `Super+Shift+Tab` goes back to the
workspace you came from.

## Put several windows in one tile

That's a tab group. `Super+Ctrl+G` starts one with the window in front. What you open next joins it as a tab, and so does a tile that you drag onto
its tab bar. `Super+Alt+Tab` or a click goes from tab to tab.

*Leave the tab group* in Window options (`Super+M`) takes out one window. `Super+Ctrl+G` again takes the whole group apart. Neither closes anything.

## Fill the screen

`Super+Shift+F` maximises: the bar and the gaps stay. `Super+F` covers the bar as well, and `Super+Z` brings it back for a while. The same key again
undoes either. With the mouse, rest at the top edge and click **LEAVE FULLSCREEN**.

## Keep music playing without its window

`Super+Q` closes a window, and an app that would live on in the tray is asked to quit as well. Closing the last window of a music player therefore stops
the music. Put it on the scratchpad with `Super+Alt+S` instead, and it goes on out of sight. `Super+S`, `Alt+Tab` or its name in the
launcher shows it again.

## Get title bars

Run this, and every window gets a title bar with buttons to close, maximise, float and more:

```sh
~/digitalis/install/plugins.sh
```

It uses Ubuntu's prebuilt hyprbars plugin, so apt keeps it in step with Hyprland. `install/plugins.sh --undo` takes
the title bars off again. [Apps that bring a title bar of their own](../reference/windows.md#title-bars).

## Have it your way

- **No gaps**: `Super+Alt+G` takes them away, and the round corners with them, or brings both back, your own if you have [set some](shortcuts-and-input.md).
- **No drag zones**: *Drag zones* in the Digitalis menu, or `digitalis zones off`. The edges and the shortcuts work as before.
- **An app that should always float**, or open on one workspace: [a window rule](shortcuts-and-input.md#have-an-app-always-float).

Gaps and drag zones are remembered.

[All pages](../README.md)
