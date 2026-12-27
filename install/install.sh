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
WATCHES=/etc/sysctl.d/60-digitalis-inotify.conf
WATCHES_NOW=/proc/sys/fs/inotify/max_user_instances
# Ubuntu enables the user units of these packages for every graphical session. See below.
UNITS=(hypridle.service waybar.service mako.service hyprpolkitagent.service app-com.mitchellh.ghostty.service)

usage() {
  cat <<EOF
usage: install/install.sh [--dry-run] [--with-boot|--no-boot] [--no-extras] [--update] [--yes]
  Installs Digitalis on Ubuntu 26.04. GNOME stays, and shares some of the settings.
  --dry-run    List everything it would do, and do none of it.
  --with-boot  The boot and login screens too, for every account. It lists those
               changes and asks before it makes them.
  --no-boot    Leave the boot and login screens alone (the default).
  --no-extras  Leave out the optional packages, such as gamescope, gh and vainfo.
  --update     What an update needs, and no more: it asks for your password only if a
               package or a system file is missing, and leaves out the optional packages.
               digitalis update runs it.
  --yes        Answer yes to its questions: another Ubuntu release or another
               system, Ubuntu's "universe" packages if they're off, and the changes of
               --with-boot. sudo may still want your password.
EOF
}
BOOT=0 EXTRAS=1 DRY=0 YES=0 FONTS=1 UPDATE=0
while (($#)); do
  case "$1" in
    --with-boot) BOOT=1 ;;
    --no-boot)   BOOT=0 ;;
    --no-extras) EXTRAS=0 ;;
    --dry-run)   DRY=1 ;;
    --update)    UPDATE=1 EXTRAS=0 ;;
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
trap 'echo; warn "Stopped. Run this again to go on from here."; exit 130' INT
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
  # (an update asks nothing: it was answered at the installation)
  ((UPDATE)) || ask "Install it anyway?" || { echo "Nothing changed."; exit 1; }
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

# What it needs, and what of that isn't here yet.
mapfile -t core < <(group core)
extra=()
((EXTRAS)) && mapfile -t extra < <(group optional)
if has_intel_gpu && [[ "$(dpkg --print-architecture)" == amd64 ]]; then
  mapfile -t -O "${#extra[@]}" extra < <(group intel)
fi
installed() { [[ "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" == installed ]]; }
# (An interrupted update leaves a package half here. That doesn't make it one that Digitalis added.)
here() { case "$(dpkg-query -W -f='${db:Status-Status}' "$1" 2>/dev/null)" in ''|not-installed|config-files) return 1 ;; esac; }
# The packages that weren't here before, for install/uninstall.sh to name. The last trap records
# them, so that a run that stops halfway doesn't lose them.
added=()
for p in "${core[@]}" "${extra[@]}"; do here "$p" || added+=("$p"); done
pam_text='# DIGITALIS · the lock screen (widgets/lock). Installed by install/install.sh; install/uninstall.sh removes it.
@include common-auth
@include common-account'
watches_enough() { [[ -e "$WATCHES" ]] || (($(cat "$WATCHES_NOW" 2>/dev/null || echo 1024) >= 512)); }
root_done() {  # the packages, the units and the system files are as they should be: another account did that
  local p u
  ((!BOOT)) && [[ "$(cat "$PAM_LOCK" 2>/dev/null)" == "$pam_text" ]] && watches_enough || return 1
  for p in "${core[@]}"; do installed "$p" || return 1; done
  for u in "${UNITS[@]}"; do [[ "$(systemctl --global is-enabled "$u" 2>/dev/null)" != enabled ]] || return 1; done
}
ROOT=1 AGAIN=0
[[ ! -e "$HOME/.config/digitalis/current/env.conf" ]] || AGAIN=1
if ((UPDATE)) && root_done; then ROOT=0; fi
if ((!DRY && ROOT)); then
  # Without a password for sudo there's nothing to ask; without a terminal, no way to.
  if ! sudo -n true 2>/dev/null; then
    if root_done && [[ ! " $(id -nG) " =~ \ (sudo|admin|wheel)\  ]]; then
      ROOT=0; echo "  Another account has installed the packages already, so this one needs no sudo."
    elif [[ ! " $(id -nG) " =~ \ (sudo|admin|wheel)\  ]] && ! sudo -n -l >/dev/null 2>&1; then
      lacking=()
      for p in "${core[@]}"; do installed "$p" || lacking+=("$p"); done
      if ((UPDATE && ${#lacking[@]})) && [[ -e "$PAM_LOCK" ]]; then
        warn "Your account ($(id -un)) may not install packages, and this version needs ${lacking[*]}.
  Ask someone who administers this computer to run: sudo apt install --no-install-recommends ${lacking[*]}
  Then run this again."
      else
        warn "Your account ($(id -un)) may not use sudo, and Digitalis has to install packages and system files.
  Someone who administers this computer can install Digitalis in their own account first. Yours needs no sudo then."
      fi
      exit 1
    elif ! { : </dev/tty; } 2>/dev/null; then
      warn "sudo needs your password, and there's no terminal to type it in. Run this in a terminal."
      exit 1
    else sudo -v || { warn "Nothing changed."; exit 1; }; fi
  fi
  # Keep sudo's ticket fresh until the last root step. The loop ends with this script.
  if ((ROOT)); then
    ( while sleep 50; do sudo -n true || exit; kill -0 "$$" || exit; done ) >/dev/null 2>&1 &
    keep=$!
    trap 'kill "$keep" 2>/dev/null || true' EXIT
  fi
fi

g "» Packages"
note_packages() { for p in "${added[@]}"; do here "$p" && note "package $p"; done; return 0; }

# apt says several hundred lines, so they go to a log, and a terminal sees how far it is.
LOG="$(dirname "$STATE")/install.log"
apt_() {  # apt_ ARGUMENTS: apt-get, with what it says in the log. Its errors are shown at the end
  local from tty=; [[ -t 1 ]] && tty=1; from=$(($(wc -l <"$LOG") + 1))
  if sudo DEBIAN_FRONTEND=noninteractive apt-get -y -o DPkg::Lock::Timeout=600 -o Dpkg::Use-Pty=0 -o APT::Status-Fd=1 "$@" 2>&1 </dev/null |
     (trap '' INT; exec awk -v log_="$LOG" -v tty="$tty" -F: '
       /^(dl|pm)status:/ { if (tty) { printf "\r  %s %3d%%\033[K", $1 == "dlstatus" ? "Downloading" : "Installing ", $3; fflush() } next }
       { print >>log_; fflush(log_) }
       END { if (tty) printf "\r\033[K" }')      # (Ctrl+C is for apt, which finishes the package it's at)
  then return 0; fi
  tail -n "+$from" "$LOG" | grep -E '^(E:|dpkg: error)' | head -n 12 | sed 's/^/  /' >&2 || true
  return 1
}
# Ubuntu's own updater often has apt right after a start, and apt waits for only one of its locks.
apt_free() {
  local who i
  for ((i = 0; i < 200; i++)); do
    who="$(sudo lslocks -nro PATH,COMMAND 2>/dev/null | awk '$1 ~ "^/var/(lib/dpkg/lock|lib/apt/lists/lock|cache/apt/archives/lock)" { print $2; exit }')" || true
    [[ -n "$who" ]] || return 0
    ((i)) || echo "  Another program is installing or updating software ($who). Waiting until it's done…"
    sleep 3
  done
}
stop() { warn "  $1
  Digitalis isn't installed yet. When that's done, run this again: it goes on from here."
  [[ ! -s "$LOG" ]] || warn "  What apt said is in ${LOG/#$HOME/\~}"
  exit 1; }

if ((!ROOT)); then echo "  Everything it needs is here"
elif ((DRY)); then
  echo "  Would refresh apt's package lists, and write what apt says to ${LOG/#$HOME/\~}"
  if ((${#added[@]})); then
    echo "  Would install ${#added[@]} package$( ((${#added[@]} == 1)) || echo s)"
    echo "    ${added[*]}" | fold -s -w 96 | sed '2,$s/^/    /'
  fi
  have=$((${#core[@]} + ${#extra[@]} - ${#added[@]}))
  ((have)) && echo "  Would update those with a newer version among the $have packages it needs that are here already"
else
  mkdir -p "$(dirname "$LOG")"; : >"$LOG"
  trap 'note_packages; kill "$keep" 2>/dev/null || true' EXIT
  room() { df --output=avail -BM "$1" 2>/dev/null | tail -n 1 | tr -dc 0-9 || true; }      # megabytes free
  for d in "$HOME" /usr /var/cache/apt; do
    need=300
    [[ "$d" == "$HOME" && "$(df --output=target "$d" 2>/dev/null)" != "$(df --output=target /usr 2>/dev/null)" ]] ||
      ((${#added[@]} < 20)) || need=2000
    free="$(room "$d")"
    [[ -z "$free" ]] || ((free >= need)) ||
      stop "The disk with $d has $free MB free, and Digitalis needs about $need. Make some room first."
  done
  # (without a network, apt would retry for minutes)
  if ((${#added[@]})) && [[ "$(LC_ALL=C nmcli networking connectivity 2>/dev/null)" == none ]]; then
    stop "This computer isn't online, and there are packages to download. Connect it first."
  fi
  apt_free
  # A power cut or a closed window during an update leaves this. dpkg refuses everything until it's done.
  if [[ -n "$(ls -A /var/lib/dpkg/updates 2>/dev/null)" ]]; then
    echo "  An earlier installation was interrupted. Finishing it first…"
    # shellcheck disable=SC2024 # (the log is the user's own)
    sudo DEBIAN_FRONTEND=noninteractive dpkg --force-confold --configure -a >>"$LOG" 2>&1 </dev/null || true
  fi
  # Go on if one source, such as an old PPA, doesn't answer: only Ubuntu's own matter.
  echo "  Refreshing the package lists…"
  if ! apt_ update -o Acquire::Retries=1 -o APT::Update::Error-Mode=any; then
    if ((${#added[@]})) && ! grep -qE '^(Hit|Get):' "$LOG"; then
      stop "None of the package sources can be reached. Check that this computer is online."
    fi
    warn "  apt couldn't refresh every package source; going on with what it has"
  fi
  candidate() { [[ "$(LC_ALL=C apt-cache policy "$1" 2>/dev/null)" == *"Candidate: "[^\(]* ]]; }
  if ! candidate hyprland; then
    # A minimal or a tidied system can have Ubuntu's "universe" section switched off.
    if grep -rqsE --include='*.list' --include='*.sources' '^[^#]*\buniverse\b' /etc/apt; then
      stop "apt doesn't know the package hyprland. Check that this computer is online."
    fi
    ask "  Ubuntu's \"universe\" packages are switched off here, and Digitalis needs them. Switch them on?" ||
      stop "To switch them on yourself: sudo add-apt-repository universe"
    # shellcheck disable=SC2024
    sudo add-apt-repository -y universe >>"$LOG" 2>&1 </dev/null || true
    candidate hyprland || stop "That didn't work. Try: sudo add-apt-repository universe"
  fi
  # A package that is here and on hold stays as it is: with one in the list, apt refuses the rest.
  held=" $(apt-mark showhold 2>/dev/null | tr '\n' ' ') "
  want=()
  for p in "${core[@]}"; do [[ "$held" == *" $p "* ]] && installed "$p" || want+=("$p"); done
  ((${#added[@]} < 20)) || echo "  Installing them. That's a download of about 300 MB…"
  if ! apt_ install --no-install-recommends "${want[@]}"; then
    lacking=()
    for p in "${core[@]}"; do installed "$p" || lacking+=("$p"); done
    if ((!${#lacking[@]})); then
      warn "  apt has trouble with a package that isn't Digitalis's. What Digitalis needs is here, so it goes on."
    elif [[ -n "$(sudo LC_ALL=C apt-get check 2>&1 | grep 'Unmet dep')" ]]; then
      stop "Another package here is broken, and apt installs nothing until it's repaired: sudo apt --fix-broken install"
    else stop "apt couldn't install ${#lacking[@]} of the packages Digitalis needs. The lines above say why."; fi
  fi
  # The extras are a transaction of their own. If one isn't available (multiverse is off, another
  # architecture), leave out only that one.
  if ((${#extra[@]})); then
    want=() missing=()
    for p in "${extra[@]}"; do
      if [[ "$held" == *" $p "* ]] && installed "$p"; then continue; fi
      if candidate "$p"; then want+=("$p"); else missing+=("$p"); fi
    done
    if ((${#want[@]})) && ! apt_ install --no-install-recommends "${want[@]}" 2>/dev/null; then
      for p in "${want[@]}"; do installed "$p" || apt_ install --no-install-recommends "$p" 2>/dev/null || installed "$p" || missing+=("$p"); done
    fi
    ((${#missing[@]})) && warn "  apt couldn't install these. Digitalis works without them.
    ${missing[*]}"
  fi
  note_packages
  echo "  Everything it needs is here"
fi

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
# (a dry run can't ask about units whose packages aren't here yet)
if ((DRY)) && [[ " ${added[*]} " == *" hyprland "* ]]; then
  echo "  Would stop those that the new packages bring: ${UNITS[*]%.service}"
elif ((quiet)); then echo "  Nothing to change"; else echo "  Digitalis starts what it needs of these in its own session"; fi

# The lock screen has its own PAM service. The "login" service, which hyprlock's includes, also runs
# pam_nologin and a 3 s pam_faildelay after a wrong password. Both are meant for a login.
# widgets/lock uses only the auth rules. The account rules are there for a lock screen that asks
# them.
g "» Lock screen"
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

# Ubuntu lets each user have 128 inotify instances, and this desktop with its apps can need them all.
# Then the bar's battery goes without a word, and GTK programs fail as they start.
g "» File watches"
if watches_enough; then
  echo "  There are enough"
elif ((DRY)); then
  echo "  Would write $WATCHES, which allows each user more of them"
else
  printf '%s\n' "# DIGITALIS · how many inotify instances a user may have. Ubuntu's 128 is little for a desktop:" \
    "# its bar, its widgets and most apps hold one or more each." "fs.inotify.max_user_instances = 1024" | sudo tee "$WATCHES" >/dev/null
  sudo chmod 644 "$WATCHES"
  sudo sysctl -q -p "$WATCHES" || true                 # else from the next start of the computer
  note "file $WATCHES"
  echo "  Wrote $WATCHES, which allows each user more of them"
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
    # (Ubuntu's own defaults, such as Yaru, count only in its session, and this can run over ssh)
    v="$(XDG_CURRENT_DESKTOP=ubuntu:GNOME gsettings get $k 2>/dev/null)" || continue
    # Never set: write that down, not the value, or it would stop following Ubuntu's defaults. Only if
    # dconf can say so: without it, a value of the user's would be lost.
    path="/${k//.//}"
    if set_to="$(dconf read "${path/ //}" 2>/dev/null)" && [[ -z "$set_to" ]]; then v="(default)"; fi
    note "gsetting $k $v"
    new=1
  done
  # Up to 0.3.0, Digitalis changed the buttons of GNOME's windows too. Once, have `digitalis apply` (link.sh, below) or the end of
  # the Hyprland session give back what was written down.
  k="org.gnome.desktop.wm.preferences button-layout"
  if ((had && !DRY)) && ! noted "buttons apart"; then
    # shellcheck disable=SC2086 # schema and key: two words
    case "$(XDG_CURRENT_DESKTOP=ubuntu:GNOME gsettings get $k 2>/dev/null)" in
      "'appmenu:'"|"'appmenu:close'") sed -n "s/^gsetting $k //p" "$STATE" | head -n1 >"$(dirname "$STATE")/window-buttons" ;;
    esac
  fi
  note "buttons apart since 0.3.1"
fi
where="${STATE/#$HOME/\~}, for the uninstaller"
if ((new && DRY)); then echo "  Would write them down in $where"
elif ((new)); then echo "  Written down in $where"
elif ((had)); then echo "  Already written down in $where"
else echo "  They can't be read here, so the uninstaller will go back to GNOME's defaults"; fi

g "» Fonts"
if ((DRY)); then "$REPO/install/fonts.sh" --dry-run
elif ! "$REPO/install/fonts.sh"; then FONTS=0; fi

if ((DRY)); then "$REPO/install/link.sh" --dry-run; else "$REPO/install/link.sh"; fi

if ((BOOT)); then
  g "» Boot and login screens, for every account"
  if ((DRY)); then "$REPO/install/boot.sh" --dry-run
  # (it builds the assets itself, boot/generate.py)
  elif ! "$REPO/install/boot.sh"; then warn "  The desktop is installed, but not all of these screens. Fix what's named above and run install/boot.sh."; fi
fi

((BOOT || UPDATE)) || echo "The boot and login screens stay as they are. install/boot.sh --dry-run lists what Digitalis would change there."
((DRY)) && { g "That's everything. Nothing changed."; exit 0; }
((FONTS)) || warn "Some fonts are missing, so a few icons are boxes. When GitHub can be reached again: install/fonts.sh"
((UPDATE)) && exit 0             # (digitalis update says what comes next)
# (A login screen that was up all the while, as over ssh, doesn't know Hyprland until it starts again.)
if [[ -n "${XDG_CURRENT_DESKTOP:-}" ]]; then out="Log out"; else out="Restart the computer"; fi
((AGAIN)) && { g "Digitalis is up to date here. What is running now changes when you log out and in again."; exit 0; }
# The gear menu is GDM's. A server has no login screen at all.
dm="$(basename "$(readlink /etc/systemd/system/display-manager.service 2>/dev/null || true)" .service)"
case "$dm" in
  gdm*) how="$out, click your name, pick Hyprland from the gear menu and log in." ;;
  "") how="This computer has no login screen. At a text console, log in and run: start-hyprland" ;;
  *) how="$out, pick Hyprland from the list of sessions and log in." ;;
esac
here="${REPO/#$HOME/\~}/install/"
g "Digitalis is installed.
$how"
back="To go back to GNOME, log out and pick Ubuntu. "; [[ -n "$dm" ]] || back=""
echo "  There, tap Super and type an app's name to open it. Super+F1 lists every shortcut.
  Windows have no title bars unless you want them, with buttons: ${here}plugins.sh
  ${back}To take Digitalis off: ${here}uninstall.sh"
