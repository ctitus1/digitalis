#!/usr/bin/env bash
# The hardware keys that have an on-screen indicator: volume, microphone, brightness, caps lock.
#   hwkeys.sh raise|lower|mute|mic-mute | brightness up|down | caps
#
# The key does its job here and tells the indicator (widgets/osd) what to show: one line written
# to its FIFO, which bash does without starting a process. A volume press costs two wpctl calls
# (~10 ms each: read the level, set the new one) and nothing else; the card is told between the
# two, so it is drawing while the second runs. The level changes whether or not the indicator is
# running; if it isn't, it is started again for the next press.
# (no XDG_RUNTIME_DIR: the private folder bin/digitalis uses then, never a guessable /tmp name)
if [ -d "${XDG_RUNTIME_DIR:-}" ]; then run="$XDG_RUNTIME_DIR/digitalis"; else run="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis/run"; fi
dg="$HOME/.local/bin/digitalis"
sink=@DEFAULT_AUDIO_SINK@ source=@DEFAULT_AUDIO_SOURCE@

# osd LINE: hand a line to the indicator. Fails, without waiting, unless it is really there: its
# PID file is written once it reads the FIFO, and a FIFO nobody reads would block the write.
osd() {
  local pid argv
  { read -r pid < "$run/osd.pid"; } 2>/dev/null       # (no newline in the file: read "fails" with pid set)
  [[ $pid =~ ^[0-9]+$ && -p $run/osd.fifo ]] || return 1
  { mapfile -d '' argv < "/proc/$pid/cmdline"; } 2>/dev/null || return 1
  [[ " ${argv[*]} " == *"/osd.py "* ]] || return 1
  printf '%s\n' "$*" > "$run/osd.fifo"
}
# the indicator has gone (crashed, or never started): bring it back, without holding up the key
# (not one stopped on purpose: `digitalis osd stop` leaves osd.off behind)
revive() { [[ -e $run/osd.off ]] || { "$dg" osd >/dev/null 2>&1 & disown; }; }

# level NODE: sets pct (0.70 -> 70) and muted (0|1) from `wpctl get-volume`
level() {
  local out
  out=$(wpctl get-volume "$1" 2>/dev/null) || return 1          # "Volume: 0.70 [MUTED]"
  [[ $out =~ ([0-9]+)\.([0-9][0-9]) ]] || return 1
  pct=$(( 10#${BASH_REMATCH[1]} * 100 + 10#${BASH_REMATCH[2]} ))
  [[ $out == *MUTED* ]] && muted=1 || muted=0
}
set_volume() { wpctl set-volume "$sink" "$(( $1 / 100 )).$(printf '%02d' $(( $1 % 100 )))"; }
show() { osd "$@" || revive; }

case "${1:-}" in
  raise|lower)
    if ! level "$sink"; then
      # no reading (no sink yet, wpctl changed its output): still move it, without a popup
      [[ $1 == raise ]] && exec wpctl set-volume -l 1.0 "$sink" 5%+
      exec wpctl set-volume "$sink" 5%-
    fi
    # The keys stop at 100 %. Above it (set in some app), raise leaves the level alone: wpctl's
    # own limit (-l 1.0) would pull it down to 100, a volume-up key that turns the sound down.
    if [[ $1 == raise ]]; then new=$(( pct >= 100 ? pct : (pct + 5 > 100 ? 100 : pct + 5) ))
    else new=$(( pct > 5 ? pct - 5 : 0 )); fi
    show vol "$new" "$muted"
    # (if the level didn't take, the card is put right: it must never show what isn't so)
    [[ $new == "$pct" ]] || set_volume "$new" || show vol "$pct" "$muted" ;;
  mute)
    if ! level "$sink"; then exec wpctl set-mute "$sink" toggle; fi
    show vol "$pct" $(( 1 - muted ))
    wpctl set-mute "$sink" $(( 1 - muted )) || show vol "$pct" "$muted" ;;
  mic-mute)
    if ! level "$source"; then exec wpctl set-mute "$source" toggle; fi
    show mic $(( 1 - muted ))
    wpctl set-mute "$source" $(( 1 - muted )) || show mic "$muted" ;;
  brightness)
    [[ ${2:-} == up || ${2:-} == down ]] || { echo "usage: $0 brightness up|down" >&2; exit 2; }
    # the indicator steps the backlight itself (it is already running and holds a logind
    # connection: no 40 ms Python start per repeat of a held key); without it, the CLI does
    osd brt "$2" || { revive; exec "$dg" brightness "$2"; } ;;
  caps)
    show caps ;;
  *) echo "usage: $0 raise|lower|mute|mic-mute | brightness up|down | caps" >&2; exit 2 ;;
esac
