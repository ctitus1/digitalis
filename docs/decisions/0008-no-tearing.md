# 0008 No tearing

Tearing stays off in Hyprland, also for games: here it never showed a frame earlier, and it slowed the whole desktop until logout.

_Decided 2026-12-10. Seen on Hyprland 0.53.3 with aquamarine 0.10.0, on an Intel GPU._

## Context

With `general:allow_tearing` on and the rule `immediate` on games, Hyprland asks for an asynchronous page flip for each frame of a fullscreen game.
On this laptop, the kernel refused each of them with `EINVAL`. The likely reason is the buffer's layout: it was compressed, and the plane lists no such format for asynchronous flips.

aquamarine then repeats the frame as a blocking mode set. That shows it at the next refresh, like any other frame, so nothing ever tore.
Each repeat also makes a DRM blob for the mode, which is never freed, because the mode hasn't changed.

Measured with a stand-in for a game: an opaque fullscreen X11 window that repaints 120 times a second, shown for 4.6 s.

| `allow_tearing` | Failed commits | Blobs left |
|---|---|---|
| on | 268 | 308, or 67 a second |
| off | 0 | 1 |

An evening of games had left 259,000 blobs. Hyprland walked that list in the kernel for each frame that it drew afterwards: half a core in ordinary use, and 8 to 10 ms a frame.

## Decision

`allow_tearing = false` in `config/hypr/hyprland.conf`, and no rule `immediate` for games in `config/hypr/rules.conf`.

## Consequences

- Games look as before, with one failed commit less for each frame.
- Blobs stay until the session ends. `digitalis status` counts them (`display_blobs` in `lib/digitalis/status.py`). A reload of Hyprland's config leaves three.

## Remove when

The kernel accepts Hyprland's asynchronous flips on this GPU, or aquamarine frees the blob of a failed one.
To find out, turn `allow_tearing` on, give one game the rule `immediate`, and compare the count in `digitalis status` before and after a minute of play.
