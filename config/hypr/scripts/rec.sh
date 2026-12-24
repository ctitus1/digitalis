#!/bin/bash
# The bar's recording indicator (custom/rec in the waybar config). While a recording runs, widgets/snap
# keeps $XDG_RUNTIME_DIR/digitalis/recording: "rec EPOCH", or "stopping EPOCH" while the file is
# finished. EPOCH is in seconds, to the millisecond. It sends the bar signal 10 at the start, just
# after each whole second of the recording, and at the end. The bar runs this only then. Without the
# file there is no text, and waybar hides the module.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then f="$XDG_RUNTIME_DIR/digitalis/recording"; else f="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run/recording"; fi
if ! read -r state t0 2>/dev/null < "$f" || [[ ! "$t0" =~ ^([0-9]+)(\.([0-9]{1,6}))?$ ]]; then
    echo '{"text":"","class":"off"}'
    exit 0
fi
# Count milliseconds from the start's own fraction, because snap signals its whole seconds and not
# the clock's. EPOCHREALTIME has the locale's decimal point (a comma in German). Its digits alone
# are the microseconds.
ms0="${BASH_REMATCH[3]}000"
now="${EPOCHREALTIME//[!0-9]/}"
s=$(( (now / 1000 - BASH_REMATCH[1] * 1000 - 10#${ms0:0:3}) / 1000 )); (( s < 0 )) && s=0
if (( s >= 3600 )); then printf -v t '%d:%02d:%02d' $((s / 3600)) $((s % 3600 / 60)) $((s % 60))
else printf -v t '%d:%02d' $((s / 60)) $((s % 60)); fi
[[ "$state" == stopping ]] || state=rec
# The dot's red comes from the bar's colours, which follow a mode switch: that sends signal 10 too.
dot='●'
while read -r a b c; do
    [[ "$a" == @define-color && "$b" == record && "$c" =~ ^(#[0-9a-fA-F]{6})\;$ ]] && dot="<span foreground='${BASH_REMATCH[1]}'>●</span>"
done 2>/dev/null < "${XDG_CONFIG_HOME:-$HOME/.config}/digitalis/current/waybar.css"
printf '{"text":"%s  %s","class":"%s"}\n' "$dot" "$t" "$state"
