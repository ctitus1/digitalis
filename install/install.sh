#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
#  DIGITALIS · installer for Ubuntu 26.04. Run as yourself (not root); asks for sudo once.
#    install/install.sh               packages, fonts, configs, the lock screen's PAM service
#    install/install.sh --with-boot   also the boot and login screens (GRUB, Plymouth, GDM):
#                                     shows what it would change first and asks
#    install/install.sh --dry-run     list everything it would do, change nothing
#  More: --help. Undo: install/uninstall.sh. GNOME stays installed and selectable at the login screen.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
STATE="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis/install.state"   # what install/uninstall.sh undoes
PAM_LOCK=/etc/pam.d/digitalis-lock
# Ubuntu enables the user units of these packages for every graphical session. See below.
UNITS=(hypridle.service waybar.service mako.service hyprpolkitagent.service app-com.mitchellh.ghostty.service)

usage() {
  cat <<EOF
usage: install/install.sh [--dry-run] [--with-boot|--no-boot] [--no-extras] [--yes]
  Installs Digitalis on Ubuntu 26.04. GNOME stays, and shares some of the settings.
  --dry-run    List everything it would do, and do none of it.
  --with-boot  The boot and login screens too, for every account. It lists those
               changes and asks before it makes them.
  --no-boot    Leave the boot and login screens alone (the default).
  --no-extras  Leave out the optional packages, such as gamescope, gh and vainfo.
  --yes        Answer yes to its questions: another Ubuntu release or another
               system, and the changes of --with-boot. sudo may still want your password.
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
    *) echo "install.sh: There's no option '$1'." >&2; usage >&2; exit 2 ;;
  esac
  shift
done
[[ $EUID -eq 0 ]] && { echo "install.sh: Run it as yourself, without sudo. It asks for your password when it needs it." >&2; exit 1; }

g() { if [[ -t 1 ]]; then printf '\033[38;2;255;130;0m%s\033[0m\n' "$*"; else printf '%s\n' "$*"; fi; }   # SODIUM, the default mode
warn() { if [[ -t 2 ]]; then printf '\033[38;2;255;200;0m%s\033[0m\n' "$*"; else printf '%s\n' "$*"; fi >&2; }
ask() {  # ask QUESTION: 0 = yes. --yes answers yes; without a terminal there is no one to ask: no
  ((YES)) && return 0
  [[ -t 0 ]] || { warn "$1
  There's no terminal to answer in, so that's a no. --yes would answer yes to everything."; return 1; }
  local a; read -r -p "$1 [y/N] " a; [[ "$a" == [yY]* ]]
}
export DIGITALIS_STEP=1        # (the scripts this one runs: they leave their own first and last lines out)

# The packages in one group of packages.txt: core, optional or intel.
group() { awk -v want="[$1]" '/^\[.*\]$/ { on = ($0 == want); next } on && !/^[[:space:]]*(#|$)/ { print $1 }' "$REPO/install/packages.txt"; }
has_intel_gpu() {
  local v
  for v in /sys/class/drm/card[0-9]*/device/vendor; do [[ "$(cat "$v" 2>/dev/null)" == 0x8086 ]] && return 0; done
  return 1
}

# The record that install/uninstall.sh reads: one fact on a line, and the first value of a setting
# wins.
note() { ((DRY)) && return 0; mkdir -p "$(dirname "$STATE")"; touch "$STATE"; grep -qxF -- "$*" "$STATE" || printf '%s\n' "$*" >>"$STATE"; }
noted() { [[ -f "$STATE" ]] && grep -q -- "^$1 " "$STATE"; }

# Check for a settings folder that can't work before any package, unit or file changes.
"$REPO/install/link.sh" --check || exit 1

# ─────────────────────────────────────────────────────────────── which system
# Digitalis is built for Ubuntu 26.04's Hyprland (0.53), GTK and GNOME Shell. Elsewhere, package
# names, the configuration's syntax and the login screen's extension differ.
# shellcheck source=/dev/null
. /etc/os-release 2>/dev/null || true
if [[ "${ID:-}" != ubuntu || "${VERSION_ID:-}" != 26.04 ]]; then
  warn "This is ${PRETTY_NAME:-a system that gives no name}, and Digitalis is made for Ubuntu 26.04.
Packages, Hyprland's settings and the login screen may not fit."
  ask "Install it anyway?" || { echo "Nothing changed."; exit 1; }
fi

if ((DRY)); then
  g "Digitalis installer · dry run"
  echo "  This is everything it would do. None of it happens now."
else g "Digitalis installer"; fi
echo "  It installs from $REPO, and the desktop then runs from there.
  GNOME stays, and shares some of the settings."
if ((BOOT && !DRY)); then
  # These change files outside the home folder, so list them all before asking. A dry run lists them
  # at the end.
  g "» Boot and login screens, for every account: what would change"
  "$REPO/install/boot.sh" --dry-run
  if ! ask "Make these changes too?"; then
    BOOT=0; echo "  The boot and login screens stay as they are"
  fi
fi

if ((!DRY)); then
  sudo -v
  # Keep sudo's ticket fresh until the last root step. The loop ends with this script.
  ( while sleep 50; do sudo -n true || exit; kill -0 "$$" || exit; done ) >/dev/null 2>&1 &
  keep=$!
  trap 'kill "$keep" 2>/dev/null || true' EXIT
fi

g "» Packages"
mapfile -t core < <(group core)
extra=()
((EXTRAS)) && mapfile -t extra < <(group optional)
if has_intel_gpu && [[ "$(dpkg --print-architecture)" == amd64 ]]; then
  mapfile -t -O "${#extra[@]}" extra < <(group intel)
fi
apt_install() { sudo DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "$@"; }
installed() { [[ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" == installed ]]; }
# The packages that weren't here before, for install/uninstall.sh to name.
added=()
for p in "${core[@]}" "${extra[@]}"; do installed "$p" || added+=("$p"); done
if ((DRY)); then
  echo "  Would refresh apt's package lists"
  if ((${#added[@]})); then
    echo "  Would install ${#added[@]} package$( ((${#added[@]} == 1)) || echo s)"
    echo "    ${added[*]}" | fold -s -w 96 | sed '2,$s/^/    /'
  fi
  here=$((${#core[@]} + ${#extra[@]} - ${#added[@]}))
  ((here)) && echo "  Would update those with a newer version among the $here packages it needs that are here already"
else
  # Go on if one source, such as an old PPA, doesn't answer: only Ubuntu's own matter.
  sudo apt-get update -qq || warn "  apt couldn't refresh every package source; going on with what it has"
  apt_install "${core[@]}"
  # The extras are a transaction of their own. If one isn't available (multiverse is off, another
  # architecture), try each alone, so that only that one is left out.
  if ((${#extra[@]})) && ! apt_install "${extra[@]}" 2>/dev/null; then
    missing=()
    for p in "${extra[@]}"; do apt_install "$p" >/dev/null 2>&1 || missing+=("$p"); done
    ((${#missing[@]})) && warn "  apt couldn't install these. Digitalis works without them.
    ${missing[*]}"
  fi
fi
for p in "${added[@]}"; do installed "$p" && note "package $p"; done

# Ubuntu enables these units for every graphical session, the login screen's too. There they fail:
# hypridle dumps core without a config, and Waybar finds no layer shell. Under GNOME they would run
# beside GNOME's own services. hyprland.conf starts what Digitalis needs, and D-Bus starts mako,
# Ghostty and hyprpolkitagent on demand. The change covers all accounts, so only units that were
# enabled are disabled, and each is recorded for install/uninstall.sh.
g "» Services that start with every session, for every account"
quiet=1
for u in "${UNITS[@]}"; do
  [[ "$(systemctl --global is-enabled "$u" 2>/dev/null)" == enabled ]] || continue
  quiet=0
  if ((DRY)); then echo "  Would stop $u from starting by itself"
  elif sudo systemctl --global disable "$u" 2>/dev/null; then
    note "unit-disabled $u"
    echo "  $u no longer starts by itself"
  else warn "  $u still starts by itself: the change didn't go through"; fi
done
if ((quiet)); then echo "  Nothing to change"; else echo "  Digitalis starts what it needs of these in its own session"; fi

# The lock screen has its own PAM service. The "login" service, which hyprlock's includes, also runs
# pam_nologin and a 3 s pam_faildelay after a wrong password. Both are meant for a login.
# widgets/lock uses only the auth rules. The account rules are there for a lock screen that asks
# them.
g "» Lock screen"
pam_text='# DIGITALIS · the lock screen (widgets/lock). Installed by install/install.sh; install/uninstall.sh removes it.
@include common-auth
@include common-account'
if [[ -e "$PAM_LOCK" ]] && ! grep -q '^# DIGITALIS' "$PAM_LOCK"; then
  warn "  $PAM_LOCK isn't one Digitalis wrote, so it stays as it is.
  The lock screen checks your password by what it says."
elif [[ "$(cat "$PAM_LOCK" 2>/dev/null)" == "$pam_text" ]]; then
  echo "  $PAM_LOCK is up to date"
elif ((DRY)); then
  echo "  Would write $PAM_LOCK, which says how the password is checked"
else
  printf '%s\n' "$pam_text" | sudo tee "$PAM_LOCK" >/dev/null
  sudo chmod 644 "$PAM_LOCK"
  note "file $PAM_LOCK"
  echo "  Wrote $PAM_LOCK, which says how the password is checked"
fi

# GNOME's settings that the configs step and every mode switch change: fonts, themes, cursor, accent
# colour, dark mode and title-bar buttons. Record them once, before the first install, for
# install/uninstall.sh to restore.
g "» GNOME's settings as they are now"
had=0 new=0
if command -v gsettings >/dev/null; then
  for k in "org.gnome.desktop.interface color-scheme" "org.gnome.desktop.interface gtk-theme" \
           "org.gnome.desktop.interface icon-theme" "org.gnome.desktop.interface cursor-theme" \
           "org.gnome.desktop.interface font-name" "org.gnome.desktop.interface document-font-name" \
           "org.gnome.desktop.interface monospace-font-name" "org.gnome.desktop.interface font-rendering" \
           "org.gnome.desktop.interface accent-color" \
           "org.gnome.desktop.wm.preferences button-layout"; do
    noted "gsetting $k" && { had=1; continue; }
    # shellcheck disable=SC2086 # schema and key: two words
    v="$(gsettings get $k 2>/dev/null)" || continue
    note "gsetting $k $v"
    new=1
  done
fi
where="${STATE/#$HOME/\~}, for the uninstaller"
if ((new && DRY)); then echo "  Would write them down in $where"
elif ((new)); then echo "  Written down in $where"
elif ((had)); then echo "  Already written down in $where"
else echo "  They can't be read here, so the uninstaller will go back to GNOME's defaults"; fi

g "» Fonts"
if ((DRY)); then "$REPO/install/fonts.sh" --dry-run
elif ! "$REPO/install/fonts.sh"; then warn "  Going on without the missing ones"; fi

if ((DRY)); then "$REPO/install/link.sh" --dry-run; else "$REPO/install/link.sh"; fi

if ((BOOT)); then
  g "» Boot and login screens, for every account"
  if ((DRY)); then "$REPO/install/boot.sh" --dry-run
  else "$REPO/install/boot.sh"; fi     # builds the assets itself (boot/generate.py)
fi

((BOOT)) || echo "The boot and login screens stay as they are. install/boot.sh --dry-run lists what Digitalis would change there."
((DRY)) && { g "That's everything. Nothing changed."; exit 0; }
g "Digitalis is installed.
Log out, click your name and pick Hyprland from the gear menu.
Your first key is Super+/ . It lists all the others."
