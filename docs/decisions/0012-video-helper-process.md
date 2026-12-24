# 0012 Videos are decoded in another process

A wallpaper video is decoded by a child process that sees only the graphics card of the screens.
GStreamer hands the frames over without a copy. Where that can't work, FFmpeg decodes and sends small frames through a pipe.

_Decided 2026-12-17, completed 2026-12-22. Seen on GStreamer 1.28 and FFmpeg with Intel's VA-API driver, on a laptop with a second, NVIDIA card._

## Context

A wallpaper runs all day, so decoding must be cheap and must not wake the NVIDIA card.

- **GStreamer in the wallpaper's own process** was the first idea. Its VA plugin opens every graphics card when it loads (`plugin_init` walks udev's `renderD*`; seen with strace), and no setting stops it.
- **A decoder can crash or hang.** Intel's driver crashed FFmpeg at up to 9 % of a clip's seams when it was read at full speed. In a process of its own that costs a frame, not the wallpaper.
- **A decoder must not outlive the wallpaper.** Entering the user namespace of `bwrap` clears the parent-death signal that it is given, and a helper that missed its closed socket kept the GPU open.

## Decision

`VideoSource` in `widgets/wall/video.py` takes the first of these that works:

| Backend | How | Cost, for a 1080p clip at 60 fps |
|---|---|---|
| `gst-va` | A helper (`video.py --gst-helper`) sends each frame as a dma-buf over a socket, and the wallpaper imports its two NV12 planes as textures | 2.4 % of a core, 1.6 % at 30 fps |
| `ffmpeg-vaapi` | A child decodes and scales on the GPU, and sends only the size the effect draws from | 6 % at 640 × 360 and 30 fps |
| `ffmpeg-sw` | The same on the CPU | not measured |

- **The sandbox** (`sandboxed`) is `bwrap` with one render node in `/dev/dri` and a process namespace of its own, which the kernel ends with it. Without `bwrap` there is no `gst-va`.
- **The helper's GStreamer** sees four plugins in a folder made for it, and a registry built once by the same sandboxed helper.
- **A frame goes back to the decoder** when a fence after the pass that read it has signalled. Nothing waits for the GPU.
- **The clock** (`VideoSource.clock`) runs only while a screen shows the video at 10 fps or more, so a clip behind a game waits instead of playing unseen.
- **FFmpeg's frames carry no timestamps.** Its `fps` filter makes the rate constant, also across laps, so frame *k* of a stream started at T0 is for T0 + *k*/fps.
- **Previews and snapshots use FFmpeg.** The seek in GStreamer drops a frame or two at random, so a picture of a given time came out different 1 time in 8.

What took work to find in the loops:

- `-ss T` together with `-stream_loop` goes back to T, not to the start. A stream that starts inside a clip is therefore two children: the rest of the clip, and the whole clip looped.
- `-stream_loop` ends the decoder's VA context while frames of it are still being copied, and Intel's driver crashes. 3 of 3 died within 40 laps. A list of the same file for FFmpeg's `concat` demuxer keeps one decoder: 2,000 laps without a crash.
- That list counts time from the start of the sound, about 20 ms before the picture. Without `setpts=PTS-STARTPTS`, every frame came one late.
- GStreamer reports the end of a lap (`SEGMENT_DONE`) while its demuxer is still pushing frames into a full queue. A seek made on the thread that empties the queue waits for itself, four frames before the end, so it has a thread of its own.
- An MP4 without an edit list starts at 0.033 s in GStreamer and at 0 in FFmpeg. The helper counts from the first frame, and after the conversion both backends give the same bytes.
- Dropping a pipeline that is still `PAUSED` crashed GStreamer at the exit.

What happens on a failure:

- A decoder that dies is started again once. A second death within 30 s gives up on the clip, unless another backend is left and zero copy or the driver was at fault.
- A clip that the GPU can't decode (4:4:4, some 10 bit) goes to the CPU alone. Only VA-API itself missing is remembered for all clips, in `wall-media.json`.
- A replacement decoder that dies waits 1 s, then 30 s. Tried again on every frame, a damaged clip started 15 decoders a second.
- What a child says on stderr is read with every frame. A damaged clip says about 14 KB a lap, which filled the pipe and stopped FFmpeg for good.

## Consequences

- `gst-va` needs `gstreamer1.0-plugins-extra`, which `digitalis wall setup` installs, and plays H.264 and HEVC in MP4 or MOV.
- A held video costs nothing: the helper gives out at most `GST_HELD` frames and then blocks, and FFmpeg blocks on its full pipe.
- The decoder of a video that nobody sees ends after a minute, and at once in performance mode. The last frame stays.
- `DIGITALIS_WALL_VIDEO=ffmpeg` turns zero copy off, for the tests and to compare.

| Test | Holds |
|---|---|
| `tests/wall/test_backends.py` | Both backends give the same picture. Skipped without its test clip and a display |
| `tests/wall/test_video.py` | The seams, the clock, damaged clips, crashes, a missing file |

## Remove when

If GStreamer's VA plugin gets a way to open one card only, the helper can lose its sandbox, but the process is still worth keeping for the crashes.
If Intel's driver survives `-stream_loop`, `Stream._laps` can go: loop a short clip 100 times at full speed to find out.
