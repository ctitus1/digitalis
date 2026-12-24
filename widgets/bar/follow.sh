#!/bin/sh
# DIGITALIS · what a bar module that shows one line of a file runs (templates/waybar-config.jsonc).
#
#   follow.sh NAME   the lines of ws/<this bar's screen>/NAME, as they are replaced. Waybar starts its
#                    modules' commands with the screen's name in WAYBAR_OUTPUT_NAME.
#
# The file is made first where it isn't there yet. `tail -F` on one it can't open looks again every few
# seconds for as long as it runs, and never goes back to waiting on inotify: after a login, or on a screen
# just plugged in, the media buttons and the tabs answered up to 5 s late until the bar was restarted.
# GNU tail where there is one (`gnutail` on Ubuntu 26.04): the default uutils tail wakes once a second.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
f="$run/ws/${WAYBAR_OUTPUT_NAME:-none}/${1:?}"
mkdir -p "${f%/*}"
[ -e "$f" ] || : >> "$f"
exec "$(command -v gnutail || echo tail)" -n 1 -F "$f" 2>/dev/null
