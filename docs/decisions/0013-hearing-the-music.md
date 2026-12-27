# 0013 Hearing the music without keeping the sound card awake

The widgets listen to the speakers through cava as a passive capture, and replace a cava that repeats itself with a fresh one.
A cava that ends by itself is started again after a growing pause, or at once when a player starts.

_Decided 2026-12-10, completed 2026-12-12. Seen on cava 0.10.7 and PipeWire._

## Context

The wallpaper, the keyboard lighting and the console move with the music. Each runs its own cava on the monitor of the speakers' sink.

An ordinary capture holds that sink open:

- With nothing playing, the sound card never suspended while the desktop was up.
- PipeWire, its pulse server and each cava woke 175 to 190 times a second over silence: 730 wakeups a second and 2 % of a core in all.

A cava that has heard sound once doesn't go back to sleep either.
It writes 60 frames of zeros a second for good, whatever `sleep_timer` says.

A passive capture (`node.passive=true`) lets the sink suspend, and brings two problems of its own:

- It gets no more samples from the moment the last player stops. cava then repeats its last frame, so the picture stays up as if the note went on.
- A fresh cava over a suspended card doesn't wait. After 30 s its pulse input gives up ("Could not open pulseaudio source ... Timeout") and cava exits. Started again 3 s later, that was a new cava every 33 s, all day, at 0.34 s of a core each.

## Decision

These are the names in `Audio` (`widgets/wall/music.py`).
The keyboard daemon has the same rules with its own times. The console's cava is passive too and takes a still frame for silence.

- `widgets/common/cava.py` sets the stream property through `PULSE_PROP`, which libpulse reads from cava's environment.
- Frames that don't change for `STILL` count as silence. Music never repeats a frame.
- After `QUIET` seconds of that, a fresh cava takes over. It sleeps until there is sound. `QUIET` is longer than cava's own `sleep_timer`, so a fresh one over a silent but open stream is asleep before it could be replaced.
- A cava that exits without having heard anything is started again after `RETRY`: 3 s, doubling to 2 min.
- A player that starts (MPRIS) starts one at once, so nobody waits out the pause.
- While the wallpaper rests (performance mode, locked, screen off) there is no cava at all.

## Consequences

Measured on a null sink made for the test:

| Capture | Sink over silence | cava |
|---|---|---|
| ordinary | running | 175 wakeups a second |
| passive | suspended | 1 wakeup a second |

- The spectrum is the same while a tone plays. It is live within a second of the first sound and at zero within a second of the last.
- After a long silence, a player without MPRIS can go unheard for up to 2 min, until the next retry.
- cava's last complaint is in `wall-cava.err` in the runtime folder, and in the log once for each new reason.
- cava can hang on its audio thread and then ignores `SIGTERM`. It is started with `setpriv --pdeathsig KILL` and stopped with `SIGKILL`.

## Remove when

cava sleeps again after sound has ended, and waits for a suspended source.
To find out, play something, stop it, and watch whether a passive cava still writes frames after `sleep_timer`.
