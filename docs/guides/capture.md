# Take a screenshot or record the screen

`Print Screen` freezes the picture and opens the capture toolbar: draw what you want, press `Enter`, and it's a file and on the clipboard.

## Take a screenshot

Drag across the screen to draw a selection. Drag inside it to move it, and an edge or a corner to change its size. `Enter` takes the picture.

For a window or a whole screen, click **WINDOW** or **SCREEN** on the toolbar and then the one you mean. A double-click takes it at once, and so
does a double-click inside a selection. Right-click or `Esc` calls it off.

There are [shortcuts](../reference/keys.md#capture) for the window in front and for the whole screen that take the picture without any toolbar.

`Ctrl+C` instead of `Enter` puts the picture on the clipboard only, with no file.

While you drag an edge, a magnifier shows the pixels under it.

### Point something out, or black it out

Once something is selected, pick a tool on the toolbar and drag on the picture: an arrow (`A`), a box (`B`) or a black bar (`H`). For words (`T`), click
where they go, type, and press `Enter`. `Ctrl+Z` takes the last one back. `Esc` or a right-click puts the tool away.

The black bar is solid in the saved picture, so nothing under it can be read again.

A window that hangs over two screens is taken from the one that shows more of it. The shortcut for the window in front uses the screen that Hyprland
counts it to instead.

## Record the screen

Mark the area the same way, press `V` for **RECORD**, then `Enter`. A red dot and a timer appear on the bar. Press `Print Screen` again to stop, or
click the dot.

The recorder films a place on the screen, not a window. If the window moves, the picture doesn't follow it, and whatever covers the window is in the
film.

The film is silent at first. **SILENT** on the toolbar, or `M`, changes that to **SOUND**, what the computer plays, or to **MIC**, your microphone. It's
remembered. If that can't be recorded, you get the film without sound, and the notification says so.

Locking the screen stops a recording and closes the frozen picture. A screenshot is saved only if the session is still unlocked. If you disconnect the
screen that is being recorded, or the disk has less than 200 MB left, the film ends there and is kept.

A [screen effect](colour.md) goes off for the moment of a screenshot, so the picture has the true colours. A film has the effect in it.

## Where the files go

Click the notification to open the file. Otherwise:

| | Folder | Usually |
|---|---|---|
| Screenshots, PNG | `Screenshots` in your pictures folder | `~/Pictures/Screenshots` |
| Recordings, MP4 | `Screencasts` in your videos folder | `~/Videos/Screencasts` |

A screenshot is copied to the clipboard too, through `wl-clipboard`. If it couldn't be, the notification says **Screenshot saved, not copied** and
why.

## Do it all from the keyboard

`S`, `C` and `W` pick a selection, a screen or a window, `V` changes between screenshot and recording, and the arrow keys move the selection, or put
one in the middle to begin with.
[Every key of the toolbar](../reference/keys.md#in-the-capture-toolbar)

At its end the toolbar says what `Enter` will do.

## Record on the graphics card

Recordings are H.264 at 60 fps, encoded on the CPU. `G` on the toolbar changes between GPU and CPU, and it's remembered. For another codec or frame rate,
edit `~/.config/digitalis/snap.json` and open the toolbar again:

```json
{"encoder": "gpu", "fps": 30}
```

[All recording options](../reference/settings.md#recording)

## If recording won't start

- **NO RECORDER** on the toolbar: install `wf-recorder` (`sudo apt install wf-recorder`) and open the toolbar again. If you have one, take the
  `backend` line out of `snap.json`. `gpu-screen-recorder`, also as the system-wide Flatpak `com.dec05eba.gpu_screen_recorder`, is only found after
  `digitalis shot restart`.
- **The notification names a folder**: check the disk's free space and that you may write there.
- **Anything else**: `$XDG_RUNTIME_DIR/digitalis/snap-rec.log` has each recorder's command and what it said. Copy it first, because the next recording
  starts it afresh. Then try with `"encoder": "cpu"` and no `backend`.

<details>
<summary>Why it's like this</summary>

**The pointer.** A screenshot hides it at first, a recording shows it. In a recording only `gpu-screen-recorder` can hide it, so if `wf-recorder` does
the work, or takes over, the pointer is in the film.

**The short wait.** While a window is still sliding, Hyprland already names the place where it will end up. The toolbar waits up to 500 ms, so that
the outline fits the picture.

</details>

[All pages](../README.md)
