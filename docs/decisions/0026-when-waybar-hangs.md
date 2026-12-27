# 0026 When Waybar hangs or leaks

`digitalis bar` watches Waybar after every change of the screens. It kills one that has locked up, and restarts one that holds too many files.

_Decided 2026-12-22. Seen on Waybar 0.15 with Hyprland 0.53.3._

## Context

Restarting a Waybar that crashes isn't enough. A screen that comes or goes can leave it running without a bar, in two ways:

- **It stands still.** When it takes a bar away, it signals each module's command and waits for that to end, and for the thread that reads it.
  A command that was started that very moment misses the signal. The main thread then waits for good, in the kernel's `futex` or `do_wait`.
- **It spins.** When a screen goes and comes straight back, it asks Hyprland again and again about a surface that is gone, and uses a whole core.
  With a screen that was there for 50 ms, 22 of 50 tries ended so.

In both cases no screen gets a bar from then on. The frozen bar of another screen can stay for about 25 s before it goes too.
So "no bar at all" came too late as a sign: 4 of 78 drop-outs took more than 26 s to recover, or didn't.

It also leaks. Each time a screen goes, about 20 files stay open, most of them pipes of modules' commands. At 1024, a login's limit, Waybar ends as the next screen comes.
A limit of 8192 was tried. But a user who holds about 1,000 pipes gets 8 KB for each new one instead of 64, in every app, so that made the whole session pay.

A Waybar that dies also leaves its modules' commands behind. After a day with 16 crashes there were 68 of them, and each track change woke all of them.

## Decision

All of this is in `lib/digitalis/bar.py`.

- `end_stuck()` looks at Waybar for 12 s after a change of the screens. It kills one whose main thread waits in `futex` or `do_wait` for 3 s without any progress.
  It also kills one whose main thread works for 3 s without a rest while a screen has no bar.
- Busy alone is no sign, and neither is Hyprland not answering. The 3 s are processor time, so a slow start on a busy machine isn't mistaken: a start takes 0.2 s.
- `end_full()` restarts a Waybar with more than 600 open files, 12 s after a change of the screens. It has 49 at the start and 620 after 27 screens.
- `bar_strays()` finds the commands left behind before each start.

## Consequences

- In a sealed session, 90 of 90 drop-outs had a bar on every screen within 4.5 s. On a busy machine it took up to 9 s.
- After about 25 screens the bar is away for half a second.
- These ends don't count towards the 5 quick deaths after which the supervisor gives up.

## Remove when

A newer Waybar survives this: in a sealed session, plug a screen in for 50 ms, 20 times. If the bar comes back each time without `waybar has locked up` in the output, drop `end_stuck()`.
Count the entries of `/proc/PID/fd` before and after to decide on `end_full()`.
