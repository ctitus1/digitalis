# 0011 GL for the wallpaper

The wallpaper's window uses GTK's GL renderer, while the other widgets keep the Vulkan one.
It draws into its own textures or straight into the window's buffer, never through a `GtkGLArea`.

_Decided 2026-12-17, completed 2026-12-22. Seen on GTK 4.22 and Mesa, on an Intel laptop GPU that drives a 2560 × 1600 screen._

## Context

Every frame, the first full-screen pass took 5 to 8 ms of the Intel GPU, whatever it drew: 5.2 ms for Rain, 7.4 for LiDAR, 5.5 to 7 for any effect on a video or model.
At 60 fps that kept the GPU 35 to 50 % busy.
The cost was the kind of memory that was drawn into. GTK exports some buffers as dma-bufs so that others can read them, and this GPU fills those far more slowly.

| The same trivial pass into | Size | Time |
|---|---|---:|
| The buffer of a `GtkGLArea` | 4096 × 2560 | 5.53 ms |
| An ordinary texture | 4096 × 2560 | 0.68 ms |
| A texture handed to GTK, Vulkan renderer | 2560 × 1600 | 2.18 ms |
| The same, GL renderer | 2560 × 1600 | 0.34 ms |

Measured live with a small probe window under each renderer.
The buffer of a `GtkGLArea` is always a dma-buf. A texture of the wallpaper's own becomes one only under the Vulkan renderer.

A `GtkGLArea` also sizes its buffer by GTK's whole-number scale: at 1.25 it draws this screen at 4096 × 2560 and shrinks it. `NativePixels` in `area.py` corrects that.

What was left after that was GTK's own copy: it drew each finished frame over the whole screen once more, 0.45 ms.

## Decision

- `wall.py` sets `GSK_RENDERER=gl` before its first window. Until GTK 4.18 the same renderer was called `ngl`, and `gl` was an older one. `DIGITALIS_WALL_GSK=vulkan` compares.
- `WallArea` in `area.py` is a plain widget with a GL context of its own. It keeps the method names of a `GtkGLArea`, so the rest of the code calls it the same way.
- A frame goes into the window's own buffer (`WallArea._paint`). That buffer has no depth, so scenes that test depth are drawn into a texture and copied.
- GTK still draws a window's first frames, its own repaints, the fade when the wallpaper is turned off, and a plain window (`--window`, `--snapshot`). For those the frame is handed over as a `GdkGLTexture`.
- Nothing of GTK's may lie over the wallpaper, so the status tag in the corner has a small window of its own.
- The context is desktop OpenGL. GTK prefers OpenGL ES here if both are allowed, and PyOpenGL's desktop functions then refuse every texture upload with `GL_INVALID_ENUM`. ES is only used if desktop GL can't be had.
- PyOpenGL's error check after each call is off, and it returns ctypes arrays. By default it imports numpy for that: 23 threads, 10 MB and 77 ms at the start, for nothing else.

## Consequences

- Drawing straight into the window, three rounds of 3 s each in turns:

  | | Rain | LiDAR | A video |
  |---|---:|---:|---:|
  | CPU, ms a second, before and after | 52, 41 | 56, 48 | 64, 59 |
  | Intel GPU awake, before and after | 39, 30 % | 61, 47 % | 42, 33 % |

- With frames in the window, the wallpaper keeps no full-screen texture, or one for effects with depth. It had two and a depth buffer, 16 MB each.
- With its error check off, PyOpenGL raises nothing. Setup code has to check for errors itself (`gl_check`).
- The rows of the window's buffer run the other way from a texture's. Scenes that take derivatives have lines a shade different: 0.75 % of the pixels in Clay, by 3 levels of 255 on average.
- `digitalis wall bench` times each pass on the live screen, which is how to check all of this again.

No test holds the speed. The tests in `tests/wall` draw off the screen, where none of these buffers exist.

## Remove when

On a new GTK, start the wallpaper with `DIGITALIS_WALL_GSK=vulkan` and run `digitalis wall bench` with both.
If the last pass costs the same, drop the setting. The drawing past GTK's copy is worth keeping either way.
