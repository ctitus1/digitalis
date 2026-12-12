#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
#  DIGITALIS · installer for Ubuntu 26.04. Run as yourself (not root); asks for sudo once.
#    install/install.sh               packages, fonts, configs, the lock screen's PAM service
#    install/install.sh --with-boot   also the boot and login screens (GRUB, Plymouth, GDM):
#                                     shows what it would change first and asks
#    install/install.sh --dry-run     list what it would do, change nothing
#  More: --help. Undo: install/uninstall.sh. GNOME stays installed and selectable at the login screen.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis/install.state"   # what install/uninstall.sh undoes
PAM_LOCK=/etc/pam.d/digitalis-lock
# Ubuntu enables these packages' user units for every graphical session (see "session services")
UNITS=(hypridle.service waybar.service mako.service hyprpolkitagent.service app-com.mitchellh.ghostty.service)

usage() {
  cat <<EOF
usage: install/install.sh [--with-boot] [--no-extras] [--dry-run] [--yes]
  --with-boot   also theme the boot and login screens (GRUB, Plymouth, GDM; install/boot.sh)
  --no-extras   leave out the optional packages (games, toys, gh, recording helpers)
  --dry-run     print what would be done and change nothing
  --yes         don't ask (another Ubuntu release, the boot screens' changes)
  --no-boot     the default; kept for old instructions
EOF
}
BOOT=0 EXTRAS=1 DRY=0 YES=0
while (($#)); do
  case "$1" in
    --with-boot) BOOT=1 ;;
    --no-boot)   BOOT=0 ;;
    --no-extras) EXTRAS=0 ;;
    --dry-run)   DRY=1 ;;
    -y|--yes)    YES=1 ;;
    -h|--help)   usage; exit 0 ;;
    *) echo "install.sh: unknown argument '$1'" >&2; usage >&2; exit 2 ;;
  esac
  shift
done
[[ $EUID -eq 0 ]] && { echo "run as your user, not root"; exit 1; }

g() { printf '\033[38;2;255;130;0m%s\033[0m\n' "$*"; }   # SODIUM, the default mode
warn() { printf '\033[38;2;255;200;0m%s\033[0m\n' "$*" >&2; }
ask() {  # ask QUESTION: 0 = yes. --yes answers yes; without a terminal there is no one to ask: no
  ((YES)) && return 0
  [[ -t 0 ]] || { warn "$1 (no terminal to ask in: re-run with --yes to go ahead)"; return 1; }
  local a; read -r -p "$1 [y/N] " a; [[ "$a" == [yY]* ]]
}
run() { if ((DRY)); then echo "  would run: $*"; else "$@"; fi; }

# packages in one group of packages.txt ([core], [optional], [intel])
group() { awk -v want="[$1]" '/^\[.*\]$/ { on = ($0 == want); next } on && !/^[[:space:]]*(#|$)/ { print $1 }' "$REPO/install/packages.txt"; }
has_intel_gpu() {
  local v
  for v in /sys/class/drm/card[0-9]*/device/vendor; do [[ "$(cat "$v" 2>/dev/null)" == 0x8086 ]] && return 0; done
  return 1
}

# the record install/uninstall.sh reads back: one fact per line, the first value of a setting wins
note() { ((DRY)) && return 0; mkdir -p "$(dirname "$STATE")"; touch "$STATE"; grep -qxF -- "$*" "$STATE" || printf '%s\n' "$*" >>"$STATE"; }
noted() { [[ -f "$STATE" ]] && grep -q -- "^$1 " "$STATE"; }

# ─────────────────────────────────────────────────────────────── which system
# Digitalis is built against 26.04's Hyprland (0.53), GTK and GNOME Shell; elsewhere package names,
# config syntax and the login screen's extension differ
# shellcheck source=/dev/null
. /etc/os-release 2>/dev/null || true
if [[ "${ID:-}" != ubuntu || "${VERSION_ID:-}" != 26.04 ]]; then
  warn "This is ${PRETTY_NAME:-an unknown system}; Digitalis is made for Ubuntu 26.04 and may not install or work here."
  ask "Continue anyway?" || exit 1
fi

g "DIGITALIS · installing from $REPO$( ((DRY)) && echo ' (dry run: nothing changes)')"
if ((BOOT)); then
  # the boot and login screens change files outside your home: show them all before asking
  g "» boot and login screens: what install/boot.sh would change"
  "$REPO/install/boot.sh" --dry-run
  if ((!DRY)) && ! ask "Install the boot and login screens as listed?"; then
    BOOT=0; echo "  boot screens skipped (install/boot.sh installs them later)"
  fi
fi

if ((!DRY)); then
  sudo -v
  # keep sudo's ticket fresh until the last root step; stopped when this script ends, however it ends
  ( while sleep 50; do sudo -n true || exit; kill -0 "$$" || exit; done ) >/dev/null 2>&1 &
  keep=$!
  trap 'kill "$keep" 2>/dev/null || true' EXIT
fi

g "» packages"
mapfile -t core < <(group core)
extra=()
((EXTRAS)) && mapfile -t extra < <(group optional)
if has_intel_gpu && [[ "$(dpkg --print-architecture)" == amd64 ]]; then
  mapfile -t -O "${#extra[@]}" extra < <(group intel)
fi
apt_install() { run sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@"; }
installed() { [[ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" == installed ]]; }
# the packages this install adds (not those that were here already): what install/uninstall.sh names
added=()
for p in "${core[@]}" "${extra[@]}"; do installed "$p" || added+=("$p"); done
run sudo apt-get update -qq
apt_install "${core[@]}"
# the extras one by one in a second transaction: one that isn't available here (multiverse off, another
# architecture) is skipped and named, and doesn't take the others or the install down with it
if ((${#extra[@]})); then
  if ! apt_install "${extra[@]}" 2>/dev/null; then
    missing=()
    for p in "${extra[@]}"; do apt_install "$p" >/dev/null 2>&1 || missing+=("$p"); done
    ((${#missing[@]})) && warn "  optional packages not installed: ${missing[*]}"
  fi
fi
for p in "${added[@]}"; do installed "$p" && note "package $p"; done

# Ubuntu enables these packages' user units for every graphical session, the login screen's
# included: there hypridle (no config) dumped core five times at every boot, waybar (no layer shell)
# failed six times and mako once, each leaving a report in /var/crash. Under GNOME they would
# start beside GNOME's own. hyprland.conf starts what Digitalis needs; D-Bus still starts mako,
# Ghostty and hyprpolkitagent on demand. This is a system-wide setting (it covers the greeter's
# session and other accounts too), so only units that were enabled are switched off, and each is
# recorded: install/uninstall.sh enables exactly those again.
g "» session services"
for u in "${UNITS[@]}"; do
  [[ "$(systemctl --global is-enabled "$u" 2>/dev/null)" == enabled ]] || continue
  run sudo systemctl --global disable "$u" 2>/dev/null && note "unit-disabled $u"
  echo "  $u: off for every graphical session"
done

# The lock screen's own PAM service: only the password check (auth) and the account's state
# (account). The "login" service hyprlock includes also runs pam_nologin and a 3 s pam_faildelay
# after each wrong password, both meant for logging in, not unlocking.
g "» lock screen (PAM)"
pam_text='# DIGITALIS · the lock screen (widgets/lock). Installed by install/install.sh; install/uninstall.sh removes it.
@include common-auth
@include common-account'
if [[ -e "$PAM_LOCK" ]] && ! grep -q '^# DIGITALIS' "$PAM_LOCK"; then
  warn "  $PAM_LOCK exists and isn't ours: left as it is"
elif [[ "$(cat "$PAM_LOCK" 2>/dev/null)" == "$pam_text" ]]; then
  echo "  $PAM_LOCK: up to date"
elif ((DRY)); then
  echo "  would write $PAM_LOCK"
else
  printf '%s\n' "$pam_text" | sudo tee "$PAM_LOCK" >/dev/null
  sudo chmod 644 "$PAM_LOCK"
  note "file $PAM_LOCK"
  echo "  $PAM_LOCK: installed"
fi

# GNOME's settings that the configs step and every mode switch change (interface fonts, themes,
# cursor, dark mode, title-bar buttons), as they are now, before the first install: what
# install/uninstall.sh puts back
g "» settings as they are"
if command -v gsettings >/dev/null; then
  for k in "org.gnome.desktop.interface color-scheme" "org.gnome.desktop.interface gtk-theme" \
           "org.gnome.desktop.interface icon-theme" "org.gnome.desktop.interface cursor-theme" \
           "org.gnome.desktop.interface font-name" "org.gnome.desktop.interface document-font-name" \
           "org.gnome.desktop.interface monospace-font-name" "org.gnome.desktop.interface font-rendering" \
           "org.gnome.desktop.wm.preferences button-layout"; do
    noted "gsetting $k" && continue
    # shellcheck disable=SC2086 # schema and key: two words
    v="$(gsettings get $k 2>/dev/null)" || continue
    note "gsetting $k $v"
  done
  if ((DRY)); then echo "  would record them in ${STATE/#$HOME/\~}"; else echo "  recorded in ${STATE/#$HOME/\~}"; fi
fi

g "» fonts"
if ((DRY)); then
  echo "  would run install/fonts.sh (JetBrainsMono Nerd Font, Symbols Nerd Font, Barlow Semi Condensed into ~/.local/share/fonts)"
elif ! "$REPO/install/fonts.sh"; then
  warn "  some fonts are missing; everything works with fallbacks until install/fonts.sh is run again"
fi

g "» configs"
run "$REPO/install/link.sh"

if ((BOOT)); then
  g "» boot themes"
  run "$REPO/install/boot.sh"          # builds the assets itself (boot/generate.py)
fi

((DRY)) && { g "» dry run: nothing was changed"; exit 0; }
g "» done. Log out, pick 'Hyprland' from the gear on the login screen, log in."
g "  Super+/ lists every keybind · Super+T cycles the modes (SODIUM, RADIUM, ARGON, NEON, LITHIUM, IRIDIUM) · Super+W turns the live wallpaper on and off"
((BOOT)) || g "  The boot and login screens are left stock: install/boot.sh (--dry-run first) themes them."
