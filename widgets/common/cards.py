"""How long a notification stays, in milliseconds. templates/mako and whoever sends one take it from here.

A critical one stays until it's dismissed. The user's own `default-timeout` in ~/.config/mako/local
counts for all the others, Digitalis's too (lib/digitalis/own_parts.py).
"""
APPS = 6000              # one from an app that doesn't say
OURS = 2400              # one of Digitalis's
CLICK = 8000             # one of Digitalis's that a click opens
LONGEST = 12000
STAYS = 0                # until it's clicked: the welcome


def reading_time(text: str) -> int:
    """Return the time to read a sentence or two: 60 ms a character."""
    return min(LONGEST, max(OURS, 60 * len(text)))
