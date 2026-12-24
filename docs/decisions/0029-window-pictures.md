# 0029 Pictures of windows for the overview

The overview has Hyprland draw each window into a buffer on the GPU, and GTK draws from that same memory.
Shared memory is only the fallback, one window at a time.

_Decided 2026-12-09 (the protocol) and 2026-12-22 (buffers on the GPU). Seen on Hyprland 0.53.3 and GTK 4.22._

## Context

The overview needs a picture of every window, also of covered ones and of those on other workspaces.
Hyprland's `hyprland_toplevel_export_v1`, the protocol of window sharing, gives them: the client hands over a buffer, and Hyprland draws the window into it.

The first version used shared memory for all windows in one batch.
Hyprland then reads each picture back from the GPU on the thread that draws the screen: 16 MB for a window that fills a 2560 × 1600 screen.
Nothing moved meanwhile, and GTK uploaded each picture to the GPU again.

| Measured | Shared memory | On the GPU |
|---|---|---|
| Longest time without a frame while the overview opens (desktop, 4 windows, two runs of 4 openings) | 36.6 and 30.9 ms | 12.6 and 9.1 ms |
| Hyprland silent during a batch (nested, 4 windows, 8 batches) | 13.9 ms, one window at a time | 0.4 ms |
| From the request to the overview on the screen (nested, 6 openings) | 127 ms | 37 ms |

The open overview was the same to the last pixel either way, with GTK's Vulkan renderer and with its GL one.

## Decision

`widgets/overview/capture.py` is a small Wayland client in plain Python.
It speaks the wire format itself, so Digitalis needs no bindings and no compiler for it.

- **The buffer** is a linear dmabuf from Mesa's `libgbm`, on the device that Hyprland names in its dmabuf feedback. Every Mesa driver can draw into a linear buffer, and every other one can read it.
- **`create`, not `create_immed`.** If Hyprland can't take a buffer, the first answers with `failed`. The second ends the connection.
- **The fence.** Hyprland can say `ready` while the GPU still draws. The picture is handed on once the file descriptor of the buffer is readable.
- **Shared memory** stays for a rotated screen, because Hyprland leaves the rotation out of a GPU buffer, for an NVIDIA card, whose driver can't draw into a linear buffer, and for a buffer that Hyprland or GTK refuses. Each window waits for the one before, so that the screen gets frames in between.

## Consequences

- One batch can't cost more than its pictures: a window that never answers gets none, and the connection stays.
- A size of 0 × 0, or a negative one read as unsigned, must never reach the compositor. That is a protocol error and ends the connection, and with it every picture of the batch. A window can have such a size while it maps, or among 13 tiles and more.
- A picture shows a window as it last drew itself, and Hyprland's formats have no transparency. Ghostty doesn't draw on a hidden workspace: if its window gets bigger there, the picture has the old text in a corner and black beside it. `ground()` finds that, and `view.py` puts the terminal's background there. Of seven other apps tried (kitty, Terminator, mpv, Files, Text Editor, Brave and a plain GTK window), each drew itself anew.
- The memory of a picture goes with its texture. It didn't grow over 9 openings.
- `tests/windows/test_pictures.py` compares the pictures from both ways in a compositor of its own, and checks that a refused buffer costs no picture and that none outlives its batch.
- `python3 widgets/overview/capture.py` times two batches by hand.
