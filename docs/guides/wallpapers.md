# Use your own video or 3D model as the wallpaper

Press `Super+Alt+W` for the wallpaper manager, and drop the file on it. When it's ready, it's your wallpaper.

<img src="../images/carry.avif" alt="A video is dragged out of Files, through the overview to workspace 2, and dropped on the wallpaper manager. The desktop becomes that video, then an effect draws its outlines" width="100%">

## Add a file

Drop it on the manager, or click **+ ADD** under **VIDEOS** or **MODELS**. If the manager is on another workspace, press `Super+Tab` while you drag,
and rest on that workspace to go there. The tile says how far it is: copying, reading, converting a video or preparing a model, drawing its previews.
A file that you add alone is picked, and goes on the wallpaper once it's ready. It doesn't if you pick something else or go to another tab meanwhile.
Nor does it if you add several at once, or close the manager: the import goes on without it. To stop it, [remove the entry](#remove-something).

Rest the pointer on a tile to see 12 pictures from it, and click to have it as wallpaper. Hold `P` and the manager turns transparent, so that you can
see the wallpaper. There's nothing to save: a click is remembered at once, and so is the picture you stop at with the arrow keys.

Nearly any video works, and models as OBJ, PLY, STL or glTF. [What can and can't be read](../reference/wallpapers.md#videos)

Files up to 1 GiB are copied into the library, so you can delete yours. Larger videos, `.gltf` files and whatever is in a
[drop folder](../reference/wallpapers.md#library-files) are read where they are. A model over 1 GiB can't be added.

To try it without a file of your own, there are **Knot**, **Teapot** and **Terrain** under **MODELS**.

From a terminal:

```sh
digitalis wall add ~/Videos/night-drive.mp4
digitalis wall list videos
digitalis wall video night-drive
```

## Draw it another way

An effect draws your video or model as falling code, as ink, as contour lines. The middle of the manager shows every effect on your own picture. Click
one, and its settings are on the right. **Music** says how much it moves with the [sound](music.md#see-the-music). Search for *music* to see all that
can.

Layers go over the picture and its effect: a HUD frame, film grain, code rain. Up to 4 at a time. The scenes can have them too.
[All effects and layers](../reference/effects.md)

For a model, pick a camera as well: **Still**, **Orbit**, **Drift** or **Cinema**. [What each one does](../reference/wallpapers.md#cameras)

If a video loses its edges because it hasn't your screen's shape, **WHOLE VIDEO** [shows all of it](../reference/wallpapers.md#fit).

What you've set stays when you go to the next video or model. `Ctrl+Z` or **UNDO** takes you back to the wallpaper, effect, layers or camera you had
before. Sliders aren't part of that: **RESET** puts an effect's or a layer's back to where they started.

## Make a playlist

1. Under **PLAYLISTS**, type a name and click **+ NEW**.
2. On another tab, set up a wallpaper as you want it. **ADD TO PLAYLIST ▾** puts it in the list with its effect, layers and camera. Go on with the next.
3. Back under **PLAYLISTS**, drag the items into order, click a duration to change it, and click **PLAY**.

It plays **IN ORDER** or as **SHUFFLE**, which needs three items or more, and begins again at the end. With **Change on the beat**, which is on to begin
with, a change waits up to 2 seconds for a kick drum if music plays.
[How long an item lasts, and the transitions](../reference/wallpapers.md#playlists)

## Change it without the manager

`Super+Shift+W` goes through the [scenes](../reference/wallpapers.md#scenes), then your last video, model and playlist. `Super+W` turns the wallpaper
off and on. The bar's **DISPLAY** panel has the scenes as pictures, and your videos, models and playlists by name, with a few effects or the cameras
for the one that's on. **MORE ›** has the other effects, and **ALL WALLPAPERS ›** is the manager. *Wallpaper* in the Digitalis menu and the arrows in
the [system console](../reference/menus.md#system-console) change it too.

## Remove something

Select it and click **REMOVE** or **DELETE**, or right-click it. **You have 8 seconds to take it back**, with **UNDO** at the foot or `Ctrl+Z`. After that it's final, and
it's final sooner if you remove a second one or close the manager. In a terminal there's no undo at all.

- **A video or model**: its previews and its converted copy go. The library's copy goes only if nothing else needs it and Digitalis is sure that it's
  its own. Your original stays, and so does what you put in a [drop folder](../reference/wallpapers.md#library-files) yourself. A scan won't bring
  such a file back, but **+ ADD** will.
- **A playlist**: only the list. The wallpapers in it stay.
- **An item**, with the **×** beside it: only out of that list.

If it was your wallpaper, the last scene takes over. After an undo, click it again.

If a tile says **MISSING** or **FAILED**, or the wallpaper doesn't come, see [Troubleshooting](troubleshooting.md#a-wallpaper-doesnt-work).

[All pages](../README.md)
