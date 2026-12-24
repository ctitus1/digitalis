# 0017 Three lock screens in a row

`digitalis lock` stays with the lock until the session is open again. It tries the Digitalis lock screen, the same one without anything that can fail, and then hyprlock.

_Decided 2026-12-12, changed 2026-12-22. Seen on Hyprland 0.53.3 and hyprlock from Ubuntu 26.04._

## Context

Under `ext-session-lock-v1`, the compositor keeps a session locked when the lock screen dies. Nobody sees the desktop then, but nobody can type a password either: only a login on a TTY helped.
And a lock screen that can't start leaves the desktop open.

What went wrong with simpler supervisors:

- **A process or a hint was taken for the lock.** logind's `LockedHint` stays set when a lock screen dies, and the computer then slept open. Only Hyprland's `locked` says what a wake-up shows.
- **No answer was taken for an answer.** A silent Hyprland ended the supervisor, with the session locked and no field.
- **A lock screen hung** after it had locked. Its process was there, so nobody replaced it.
- **"Taken by another lock screen" was believed** when it was the lock of one that had died, or when nothing was locked.
- **A log line on a full disk** failed, so the lock screen wasn't started and the desktop stayed open.
- **The desktop showed** for 3 to 6 frames at each change of lock screens, and for 0.6 s after the supervisor was killed.
  Hyprland gives a new lock a second to draw (`misc:lockdead_screen_delay`) and shows the desktop meanwhile, also if the session was locked before.
- **A lock screen without its supervisor** stayed after the unlock, unseen. For the watch it was a lock screen, so a later lock that lost its own wasn't repaired.

## Decision

All of it is in `lib/digitalis/lock.py`, and [Lock and sleep](../develop/lock-and-sleep.md) describes how it runs.

- `cmd_lock` ends only when a lock screen reports a right password, when Hyprland says that nothing is locked, or when Hyprland itself has ended. A missing answer is none of these.
- The Digitalis lock screen reports itself, once a second, from the main loop where the password is typed. It is replaced after 30 s of silence, but only while Hyprland answers.
- hyprlock comes last because it needs neither GTK nor Python. Over a lock that was there before, nobody can tell whether it works.
  There it gets a minute, enough to type a password, and then the first one gets another turn.
- `cover_handover` sets the delay to 0 while the lock changes hands.

## Consequences

- hyprlock knows nothing of a sleep, so a password typed before it can open the session after it. That is accepted, because both others must have failed first.
  Ending it before each sleep was tried. It could leave the session open, or without any lock screen.
- Everything else on the way to a lock is optional: its pictures, the graphics settings and the log.
- The session's watch starts `digitalis lock` again if both the supervisor and its lock screen were killed (`lock_orphaned`).

`tests/core/test_lock_model.py` tries every order in which the three can fail. The tests in `tests/session` lock a sealed session.
