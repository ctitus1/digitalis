#!/bin/sh
# DIGITALIS · a reading of the user's own on the bar, which gives way on a bar without room for it.
#
#   own.sh file          the lines of local.json, as a program of the user's writes them (custom/local)
#   own.sh once COMMAND  what the command prints, for a module that Waybar runs now and then
#   own.sh stream COMMAND    the lines of a command that stays
#
# `fit` names what has given way on this bar (widgets/common/tabs.py): "own" is all of these together.
# Waybar hides a module with an empty text or no output. Digitalis writes the calls of `once` and
# `stream` into the bar's config (lib/digitalis/own_parts.py).
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
fit="$run/ws/${WAYBAR_OUTPUT_NAME:-none}/fit"
mine="$run/local.json"
tail=$(command -v gnutail || echo tail)
# At most 40 characters of a value, or one would push the clock and the battery off the bar. In JSON,
# a text with markup or a character written as \\u stays whole.
short='/^\{/!s/^(.{40}).+/\1…/; /^\{/s/("text": *"[^"\\<&]{40})[^"\\<&]+"/\1…"/'
# Its line breaks (\n) become spaces, but not in C:\\new.
flat='s/\\\\/\x01/g; s/\\n/ /g; s/\x01/\\\\/g'
clip() { if [ ${#1} -gt 40 ]; then printf '%s\n' "$1" | LC_ALL=C.UTF-8 sed -E "$short"; else printf '%s\n' "$1"; fi; }
tie=$(command -v setpriv >/dev/null && echo setpriv --pdeathsig TERM)

# Runs a command that ends with this shell, or each bar that ends would leave one behind. The inner sh
# first compares its parent, because nothing reports a shell that ended before setpriv.
tied() { exec $tie sh -c '[ $PPID = "$0" ] && exec "$@"' $$ "$@"; }

# Prints the latest line of $mine, or $none while it has given way. tail names the file before its
# lines. Of local.json, a line that isn't JSON is dropped, and tail says when the file is removed.
show() {
  from='' away='' last=$none
  while IFS= read -r line; do
    case $line in
      "==> $fit <==") from=fit; continue ;;
      '==> '*' <==') from=mine; continue ;;
      *"$mine"*inaccessible*) last=$none ;;
      '{'*) if [ "$from" = fit ]; then
              was=$away
              case $line in *'"own"'*) away=1 ;; *) away='' ;; esac
              [ "$was" = "$away" ] && continue
            else
              last=$line
              # a line break would make the bar taller, and move every window
              case $last in *'\n'*) last=$(printf '%s\n' "$last" | sed "$flat") ;; esac
              last=$(clip "$last")
            fi ;;
      :*) last=$(clip "${line#:}") ;;
      *) continue ;;
    esac
    if [ -n "$away" ]; then printf '%s\n' "$none"; else printf '%s\n' "$last"; fi
  done
}

# Made first where they aren't there yet: tail looks for a missing file only every few seconds (follow.sh).
mkdir -p "${fit%/*}"
[ -e "$fit" ] || : >> "$fit"

kind=${1:-}
case $kind in
  file)
    none='{"text":""}'
    [ -e "$mine" ] || : >> "$mine"
    tied "$tail" -v -n 1 -F "$fit" "$mine" 2>&1 | show ;;
  once)
    grep -qs '"own"' "$fit" && exit 0
    said=$(sh -c "${2:?}"); was=$?
    clip "$said"
    exit $was ;;                          # Waybar hides a reading whose command failed
  stream)
    # Its lines go through a file, so that one tail hears of them and of `fit`. The colon tells
    # them from the empty line that tail puts before a file's name.
    none=''
    mine="${fit%/*}/own-$(printf %s "${2:?}" | cksum | tr ' ' -)"
    : > "$mine"
    tied sh -c "$2" | { while IFS= read -r line; do printf ':%s\n' "$line" > "$mine.new" && mv "$mine.new" "$mine"; done; kill $$ 2>/dev/null; } &
    tied "$tail" -v -n 1 -F "$fit" "$mine" 2>/dev/null | show ;;
  *) echo "own.sh: file, once COMMAND or stream COMMAND" >&2; exit 2 ;;
esac
