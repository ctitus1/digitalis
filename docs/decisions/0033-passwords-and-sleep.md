# 0033 A password counts for one waking period

What is typed, pasted, asked or checked on the lock screen is void once the computer sleeps or is about to.
A right password that comes in between waits until logind says that the computer stays awake.

_Decided 2026-12-21. Seen on Hyprland 0.53.3, GTK 4.22, Linux-PAM and systemd-logind._

## Context

Whoever opens the lid must not get into a session with something that its owner did before the sleep.
The owner must always get in, though a second try is acceptable.
Each of these opened the session for the wrong person, or kept the right one out:

- GLib's timers stand still during a sleep. A check that PAM was slow over went on after waking, and a right password from before unlocked the session.
- Up to 30 seconds can pass between logind's announcement and the sleep. A right password in that time unlocked a computer that then slept unlocked.
- logind can report the end of a sleep seconds after waking. A lock made because of the sleep has missed the announcement.
- PAM can hang on a network service. Its field came back after 30 seconds, but a late success still unlocked the session, minutes later, with nobody there.
- When a question after the password is withdrawn, an optional PAM module fails and PAM can still report success.
- A paste can arrive many seconds after it was asked for, in a field that meanwhile shows an answer as typed. Anyone at the screen could read the clipboard.
- GTK's password field has a menu with **Show Text**. A lock surface shows no popover, but the menu opened and took the keys.
- GTK's inspector opens a modal dialog that can't be seen there. Every key went to it until the process ended.
- A log line that couldn't be written to a full disk stopped a check with the field off. Kept in Python's buffer, it also changed the exit status of an unlock to 120, and the next lock screen came up over an open session.

Earlier versions had a separate check for each case. Each new check left a gap between two others.

## Decision

`widgets/lock/lock.py` keeps three rules.

1. **One waking period.** `awake()` runs first in every handler. It compares how long the computer has slept in all (`CLOCK_BOOTTIME` minus `CLOCK_MONOTONIC`) with the value at the start of the period. If that grew, `void()` empties the field and ends the attempt. logind's announcement does the same before the sleep.
2. **One attempt.** A `Talk` is one password and PAM's conversation about it. Only the one in `Lock.talk` can unlock. It is dropped before PAM hears that its question is withdrawn.
3. **The field is off only while a timer runs.** So it always comes back: after PAM's silence, a question without an answer, or a sleep that doesn't come.

A right password waits while a sleep is announced. It unlocks only if logind says that the computer stays awake and the clocks agree.
Without such word within `SLEEP_WAIT_S`, the password is asked for again, and the next one unlocks.

To unlock, the lock screen needs `opening.lock` for itself (`widgets/common/sleeping.py`).
`digitalis sleep` and the session's guard share it from before they check that the screen is locked, so no password can open the session in between.

Each silence of PAM doubles the time of the next attempt, from 30 seconds to 10 minutes.
A slow network login gets through in the end, and a dead one doesn't collect a stuck thread every half minute.

## Consequences

- An owner who types while the computer goes to sleep may have to type again.
- `Esc` ends a check only after 3 seconds. A wrong password costs 2, and `Esc` must not be a way round that.
- The account's rules (`pam_acct_mgmt`) aren't checked. They say who may open a session, and this one is open.
- A stopped process keeps its share of `opening.lock`, and would keep the owner out. `sleeping.retire()` ends one that is stopped at two looks in a row, never one that runs.
- Python's own copies of a password can't be wiped. They stay in memory until it is used again.
- hyprlock, the last fallback, knows nothing of all this. It can unlock during the announcement, and it keeps a half-typed password through a sleep. Ending it before each sleep was tried, and could leave the session without any lock screen.
- A new way for text or an answer to reach the field has to call `awake()` first.

| Test | Holds |
|---|---|
| `tests/surfaces/test_lock_model.py` | Every order of typing, PAM, logind, sleep and timers, up to a depth: never open for the person who wakes the computer, never closed to the owner |
| `tests/surfaces/test_lock.py` | Attempts with a PAM that is slow, stuck or broken |
| `tests/surfaces/test_lock_field.py` | No menu, Show Text, emoji picker or inspector |
| `tests/session/test_sleep.py`, `test_sleep_guard.py` | A real session lock through a made-up sleep |
