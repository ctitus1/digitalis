#!/bin/bash
# The bar's recording indicator (custom/rec in the waybar config). widgets/snap writes
# $XDG_RUNTIME_DIR/digitalis/recording ("rec EPOCH", or "stopping EPOCH" while the file is finished)
# for as long as a recording runs, and sends the bar signal 10 when it starts, once a second, and when
# it ends; the bar runs this only then. No file: no text, and waybar hides the module.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then f="$XDG_RUNTIME_DIR/digitalis/recording"; else f="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run/recording"; fi
if ! read -r state t0 2>/dev/null < "$f" || [[ ! "$t0" =~ ^[0-9]+$ ]]; then
    echo '{"text":"","class":"off"}'
    exit 0
fi
s=$(( EPOCHSECONDS - t0 )); (( s < 0 )) && s=0
if (( s >= 3600 )); then printf -v t '%d:%02d:%02d' $((s / 3600)) $((s % 3600 / 60)) $((s % 60))
else printf -v t '%d:%02d' $((s / 60)) $((s % 60)); fi
[[ "$state" == stopping ]] || state=rec
printf '{"text":"%s","class":"%s"}\n' "$t" "$state"
