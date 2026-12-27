#!/bin/sh
# DIGITALIS · the bar's two names, as Waybar's custom/logo and custom/mode run them.
#
#   name.sh logo    DIGITALIS
#   name.sh mode    the mode's mark and its name, as the last mode switch wrote them
#
# "names" in `fit` says that this bar has no room for them (widgets/common/tabs.py). Then the first is
# its initial, and the second its mark.
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
fit=
{ read -r fit < "$run/ws/${WAYBAR_OUTPUT_NAME:-none}/fit"; } 2>/dev/null
case $fit in *'"names"'*) brief=1 ;; *) brief= ;; esac

case ${1:-} in
  logo)
    if [ -n "$brief" ]; then echo '{"text": "D", "class": "brief"}'; else echo '{"text": "DIGITALIS"}'; fi ;;
  mode)
    line=
    { read -r line < "${XDG_CONFIG_HOME:-$HOME/.config}/digitalis/current/bar-mode.json"; } 2>/dev/null
    [ -n "$line" ] || line=$("$HOME/.local/bin/digitalis" waybar mode)
    if [ -n "$brief" ]; then
      line=${line#*'"text": "'}
      mark=${line%% *} classes=${line#*'"class": ['}
      printf '%s\n' "{\"text\": \"$mark\", \"class\": [\"brief\", $classes"
    else
      printf '%s\n' "$line"
    fi ;;
  *) echo "usage: name.sh logo|mode" >&2; exit 2 ;;
esac
