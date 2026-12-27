# 0032 The wallpaper draws past GTK, in step with the screen

A frame of the wallpaper goes straight into its window's buffer, at the screen's own size, and starts at the same place between two refreshes every time.
GTK draws it only where it must.

_Decided 2026-12-10, completed 2026-12-22. Seen on GTK 4.22 and Hyprland 0.53.3, on an Intel GPU with a 2560×1600 panel at 240 Hz and scale 1.25._

## Context

The wallpaper runs all day on the Intel GPU, so each needless pixel costs battery. GTK's usual way with a `GtkGLArea` costs three times:

1. **Too many pixels.** GTK sizes the framebuffer by its whole-number scale: 2 on a 1.25 desktop. That is 4096×2560 for a 2560×1600 screen, 2.6 times the pixels, shrunk again on every frame.
2. **A slow buffer.** GTK 4.22 keeps the area's buffer shareable (a dma-buf). To fill one took 5.5 ms at 4096×2560, whatever drew it. The same pass into an ordinary texture took 0.7 ms.
3. **A copy.** GTK draws the finished texture over the window once more: 0.45 ms a frame.

A new surface also learns its fractional scale only after its first frame, so that frame came out at 4096×2560, and the glyph scenes built their cell texture twice.

A beat kept by the clock alone doesn't match the panel, which really runs at 239.995 Hz.
A 60 fps frame should last four refreshes, but the two slide past each other by a refresh in about three and a half minutes.
Whenever frames were ready close to a refresh, some lasted three refreshes and some five, up to half of them.

## Decision

In `widgets/wall/area.py`:

- `NativePixels` lays the area out smaller and scales it up, so its framebuffer has the screen's own size. Until the surface knows its fractional scale, it takes the monitor's.
- `WallArea` is a plain widget with a GL context of its own. `_paint()` draws into the window's buffer after GTK's paint phase.
- GTK still gets frames as a `GdkGLTexture` for a window's first frames, the fade when the wallpaper is turned off, its own repaints (`WallWindow`) and a plain window (`--window`, `--snapshot`).
- The window's buffer has no depth. Scenes that test depth are drawn into a texture and copied. The corner tag has a window of its own, because GTK draws nothing over these frames.
- GTK clears the window's opaque region when such a frame begins. It is set again each time; otherwise Hyprland blends the whole window over a background.

`Pace` in `widgets/wall/pace.py` takes the times at which the compositor showed frames, works out where the refreshes are, and keeps each start at one place between them.
If some frames still come a refresh late, it moves that place by a quarter of a refresh, and then waits longer before the next move, up to a minute.

## Consequences

Measured live, before and after:

| | Before | After |
|---|---|---|
| Wallpaper's CPU, rain | 52 ms/s | 41 ms/s |
| Intel GPU awake, rain | 39 % | 30 % |
| Frames exactly four refreshes apart, 60 fps on 240 Hz | 71 and 76 % | 96 and 97 % |
| From the start of a frame to the screen | 10.1 ms | 7.2 ms |
| Hyprland's GPU time once the opaque region was set again | 366 ms/s | 338 ms/s |

- The rows of the window's buffer run the other way from a texture's, so effects that take derivatives differ by a shade: 0.75 % of Clay's pixels.
- With a variable refresh rate, without presentation times, or at a rate that isn't near a multiple of the frame rate (60 on 144 Hz), the beat is the plain clock's.
- Hyprland 0.53 sometimes reports a presentation time that is whole seconds off. `Pace.saw()` takes them out.
- `tests/wall/test_pace.py` holds the beat. `tests/session/test_wallpaper.py` draws into a real window in a nested Hyprland and looks at a playlist's transition. The frame rate there was checked live.
