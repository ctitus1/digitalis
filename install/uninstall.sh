#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
#  DIGITALIS · uninstall. Takes out what the install scripts put in and puts back what they moved
#  aside, so the account and the system are as they were (GNOME is untouched throughout).
#    install/uninstall.sh --dry-run   list everything it would do, change nothing: run this first
#    install/uninstall.sh             do it (asks first; sudo once for the system's parts)
#    install/uninstall.sh --yes       without asking, the boot and login screens included
#
#  What it does, each only for what is there and is ours:
#    configs     links into this repo (install/link.sh) out, the newest <name>.pre-digitalis[.<time>]
#                copy of what was there put back; files rendered from templates/ (they say DIGITALIS
#                in their first lines) out, a .pre-digitalis copy of yours back; btop's theme lines
#    generated   ~/.config/digitalis/current, the GTK, icon and cursor themes, ~/.config/hypr/cards,
#                launcher entries, default apps and Files bookmarks (install/desktop.sh), the fonts
#                (install/fonts.sh)
#    settings    GNOME's interface settings as they were before the first install (install/install.sh
#                recorded them), or GNOME's defaults where a Digitalis value is still set
#    system      the user units install.sh switched off for every session on again, the lock screen's
#                PAM service, the keyboard rule (install/keyboard.sh), and, if you say so, the boot
#                and login screens (install/boot.sh --undo)
#  What it leaves: the packages (it names them), ~/.config/hypr/local.conf and anything else of
#  yours, the saved modes in ~/.config/digitalis, and this repo.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
C="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis"
STATE="$STATE_DIR/install.state"          # what install/install.sh and install/desktop.sh recorded
UNITS=(hypridle.service waybar.service mako.service hyprpolkitagent.service app-com.mitchellh.ghostty.service)
PAM_LOCK=/etc/pam.d/digitalis-lock
KBD_RULE=/etc/udev/rules.d/70-digitalis-mysticlight.rules

usage() { echo "usage: install/uninstall.sh [--dry-run] [--yes]"; }
DRY=0 YES=0
while (($#)); do
  case "$1" in
    --dry-run|-n) DRY=1 ;;
    -y|--yes) YES=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "uninstall.sh: unknown argument '$1'" >&2; usage >&2; exit 2 ;;
  esac
  shift
done
[[ $EUID -eq 0 ]] && { echo "run as your user, not root"; exit 1; }

g() { printf '\033[38;2;255;130;0m%s\033[0m\n' "$*"; }
warn() { printf '\033[38;2;255;200;0m%s\033[0m\n' "$*" >&2; }
ask() {  # ask QUESTION: 0 = yes (--yes says yes; without a terminal, no)
  ((YES)) && return 0
  [[ -t 0 ]] || return 1
  local a; read -r -p "$1 [y/N] " a; [[ "$a" == [yY]* ]]
}
short() { printf '%s' "${1/#$HOME/\~}"; }
# act: run a command, or in a dry run say it would
act() { if ((DRY)); then echo "  would run: $*"; else "$@"; fi; }
# gone PATH...: remove what is there (a file, a link, or a whole folder of ours)
gone() {
  local p
  for p in "$@"; do
    [[ -n "$p" && ( -e "$p" || -L "$p" ) ]] || continue
    if ((DRY)); then echo "  would remove $(short "$p")"; else rm -rf -- "$p"; echo "  removed $(short "$p")"; fi
  done
}
# ours PATH: a link into this repo or into ~/.config/digitalis, or a file that says DIGITALIS up top
ours() {
  local t
  if [[ -L "$1" ]]; then
    t="$(readlink -f "$1" 2>/dev/null || true)"
    [[ "$t" == "$REPO"/* || "$t" == "$C/digitalis"/* ]]
  else
    [[ -f "$1" ]] && head -c 400 "$1" 2>/dev/null | grep -q DIGITALIS
  fi
}
# the newest copy of PATH set aside: <name>.pre-digitalis.<time> (install/link.sh) or <name>.pre-digitalis
newest_backup() {
  local b best="" bt=-1 n
  for b in "$1.pre-digitalis" "$1".pre-digitalis.*; do
    [[ -e "$b" || -L "$b" ]] || continue
    n="${b##*.pre-digitalis}"; n="${n#.}"
    [[ "$n" =~ ^[0-9]+$ ]] || n=0
    ((n > bt)) && { bt=$n; best="$b"; }
  done
  printf '%s' "$best"
}
restore() {  # restore PATH: put the newest copy back where PATH was (now gone)
  local b; b="$(newest_backup "$1")"
  [[ -n "$b" ]] || return 0
  if ((DRY)); then echo "  would put back $(short "$1") from $(short "$b")"; return 0; fi
  mv -- "$b" "$1"
  echo "  put back $(short "$1") (from $(basename "$b"))"
}
take_back() {  # take_back PATH...: ours out, the copy of yours back
  local p
  for p in "$@"; do
    if [[ -e "$p" || -L "$p" ]]; then ours "$p" || continue; gone "$p"; fi
    restore "$p"
  done
}

# ─────────────────────────────────────────────────────────────── what is installed
boot_installed() {
  [[ -e /usr/share/plymouth/themes/digitalis || -e /boot/grub/themes/digitalis || -e /etc/default/grub.d/99-digitalis.cfg ||
     -e /etc/default/grub.pre-digitalis || -e /usr/share/gnome-shell/extensions/digitalis-rain@digitalis ||
     -e /usr/share/gdm/dconf/95-digitalis || -e /usr/share/gnome-shell/theme/digitalis ]]
}
recorded() { [[ -f "$STATE" ]] || return 0; sed -n "s/^$1 //p" "$STATE"; }
units_to_enable() {
  local u
  if [[ -f "$STATE" ]]; then recorded unit-disabled; return; fi
  # installed before installs kept a record: they switched all five off, wherever they were on
  for u in "${UNITS[@]}"; do
    [[ "$(systemctl --global is-enabled "$u" 2>/dev/null)" == disabled ]] && echo "$u"
  done
  return 0
}
mapfile -t units < <(units_to_enable)
system_work=0
((${#units[@]})) && system_work=1
[[ -e "$PAM_LOCK" ]] && grep -q '^# DIGITALIS' "$PAM_LOCK" && system_work=1
[[ -e "$KBD_RULE" ]] && system_work=1
boot_installed && system_work=1

g "DIGITALIS · uninstalling$( ((DRY)) && echo ' (dry run: nothing changes)')"
if [[ "${XDG_CURRENT_DESKTOP:-}" == Hyprland* ]] && ((!DRY)); then
  warn "You are in the Hyprland session: its configs go away under it. Log in to GNOME (or a text console) to do this."
  ask "Go on anyway?" || exit 1
elif ((!DRY)); then
  ask "Take Digitalis out of this account and the system?" || { echo "nothing changed"; exit 1; }
fi
if ((system_work && !DRY)); then
  sudo -v
fi

# ─────────────────────────────────────────────────────────────── configs
g "» configs"
# install/link.sh's links: every link into this repo where it puts them
while IFS= read -r -d '' l; do
  ours "$l" || continue
  gone "$l"
  restore "$l"
done < <(find "$HOME" -maxdepth 1 -type l -print0
         find "$C" "$HOME/.local/bin" -maxdepth 3 -path "$REPO" -prune -o -type l -print0 2>/dev/null)
# the files rendered from templates/ outside ~/.config/digitalis (templates/manifest.toml), and
# hypridle's, written by `digitalis idle`
mapfile -t rendered < <(python3 - "$REPO/templates/manifest.toml" <<'PY'
import os, sys, tomllib
for t in tomllib.load(open(sys.argv[1], "rb"))["t"]:
    if not t["out"].startswith("@current"):
        print(os.path.expanduser(t["out"]))
PY
)
take_back "${rendered[@]}" "$C/hypr/hypridle.conf"
[[ -f "$C/hypr/plugins.conf" ]] && grep -q 'written by install/plugins.sh' "$C/hypr/plugins.conf" && gone "$C/hypr/plugins.conf"
# btop's own config: only its two theme lines were ours (bin/digitalis apply_btop), back to btop's defaults
btop="$C/btop/btop.conf"
if [[ -f "$btop" ]] && grep -qE '^color_theme = "digitalis"' "$btop"; then
  if ((DRY)); then echo "  would set btop's theme back to its default in $(short "$btop")"
  else
    sed -i -e 's/^color_theme = "digitalis"$/color_theme = "Default"/' -e 's/^theme_background = False$/theme_background = True/' "$btop"
    echo "  btop: its default theme again"
  fi
fi
# anything else set aside whose place is now empty (a file of yours a mode switch replaced once)
while IFS= read -r -d '' b; do
  p="${b%.pre-digitalis*}"
  [[ -e "$p" || -L "$p" ]] && continue
  restore "$p"
done < <(find "$HOME" -maxdepth 1 \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0;
         find "$C" "$HOME/.local/bin" "$HOME/.icons" "$HOME/.claude" -maxdepth 4 \
           \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0 2>/dev/null)
# copies kept beside a file that is yours now: left for you to look at
while IFS= read -r -d '' b; do
  p="${b%.pre-digitalis*}"
  if [[ -e "$p" || -L "$p" ]] && ! ours "$p"; then echo "  kept: $(short "$b") (an older copy; yours is in place)"; fi
done < <(find "$HOME" -maxdepth 1 \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0;
         find "$C" "$HOME/.local/bin" "$HOME/.icons" "$HOME/.claude" -maxdepth 4 \
           \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0 2>/dev/null)

# ─────────────────────────────────────────────────────────────── generated
g "» generated themes, launcher entries, fonts"
gone "$C/digitalis/current" "$C/hypr/cards"
shopt -s nullglob
gone "$DATA"/themes/Digitalis-* "$DATA"/icons/Digitalis-* "$HOME"/.icons/Digitalis-Cursor* "$HOME"/.icons/.Digitalis-Cursor*
# install/desktop.sh: its launcher entries (tagged), the Ptyxis copy, GNOME's default apps link
for f in "$DATA"/applications/digitalis-*.desktop "$DATA/applications/org.gnome.Ptyxis.desktop"; do
  grep -qs '^# DIGITALIS generated' "$f" && gone "$f"
done
hl="$DATA/applications/hyprland-mimeapps.list"
[[ -L "$hl" && "$(readlink "$hl")" == /usr/share/applications/gnome-mimeapps.list ]] && gone "$hl"
[[ -d "$DATA/applications" ]] && command -v update-desktop-database >/dev/null && act update-desktop-database "$DATA/applications"
# the Files bookmarks it added: the ones it recorded (none recorded, by an install from before the
# record: the two exact lines it writes)
bm="$C/gtk-3.0/bookmarks"
if [[ -f "$bm" ]]; then
  mapfile -t marks < <(recorded bookmark)
  ((${#marks[@]})) || marks=("file://$HOME/Pictures/Screenshots" "file://$HOME/Videos/Screencasts")
  for m in "${marks[@]}"; do
    line="$m $(basename "$m")"
    grep -qxF -- "$line" "$bm" || continue
    if ((DRY)); then echo "  would take the bookmark $(basename "$m") out of $(short "$bm")"
    else grep -vxF -- "$line" "$bm" >"$bm.tmp" || true; mv "$bm.tmp" "$bm"; echo "  bookmark $(basename "$m"): removed"; fi
  done
fi
if [[ -d "$DATA/fonts/digitalis" ]]; then
  gone "$DATA/fonts/digitalis"
  act fc-cache -f "$DATA/fonts"
fi
shopt -u nullglob

# ─────────────────────────────────────────────────────────────── settings
g "» GNOME settings"
# ours KEY VALUE: whether a value is one Digitalis sets (link.sh, bin/digitalis apply)
ours_value() {
  local v="${2//\'/}"
  case "$1" in
    *" gtk-theme") [[ "$v" == Digitalis-* ]] ;;
    *" icon-theme") [[ "$v" == Digitalis-Papirus-* || "$v" == Papirus-Dark ]] ;;
    *" cursor-theme") [[ "$v" == Digitalis-Cursor* || "$v" == Bibata-Modern-Classic ]] ;;
    *" font-name"|*" document-font-name") [[ "$v" =~ ^Inter\ [0-9]+$ ]] ;;
    *" monospace-font-name") [[ "$v" =~ ^JetBrainsMono\ Nerd\ Font\ [0-9]+$ ]] ;;
    *" font-rendering") [[ "$v" == manual ]] ;;
    *" button-layout") [[ "$v" == appmenu: ]] ;;
    *" color-scheme") [[ "$v" == prefer-dark ]] ;;
    *) return 1 ;;
  esac
}
if command -v gsettings >/dev/null; then
  for k in "org.gnome.desktop.interface color-scheme" "org.gnome.desktop.interface gtk-theme" \
           "org.gnome.desktop.interface icon-theme" "org.gnome.desktop.interface cursor-theme" \
           "org.gnome.desktop.interface font-name" "org.gnome.desktop.interface document-font-name" \
           "org.gnome.desktop.interface monospace-font-name" "org.gnome.desktop.interface font-rendering" \
           "org.gnome.desktop.wm.preferences button-layout"; do
    read -r schema key <<<"$k"
    now="$(gsettings get "$schema" "$key" 2>/dev/null)" || continue
    ours_value "$k" "$now" || continue                  # changed since: yours, left alone
    was="$(recorded "gsetting $k" | head -n1)"
    if [[ -n "$was" && "$was" != "$now" ]] && ! ours_value "$k" "$was"; then
      verb=(set "$schema" "$key" "$was") what="$was again"
    else
      # dark mode stays unless it was recorded as something else: it is GNOME's own setting too
      [[ "$k" == *" color-scheme" ]] && continue
      verb=(reset "$schema" "$key") what="GNOME's default again"
    fi
    if ((DRY)); then echo "  would run: gsettings ${verb[*]}"
    elif gsettings "${verb[@]}"; then echo "  $key: $what"
    else warn "  $key: couldn't be changed (no session bus here?): gsettings ${verb[*]}"; fi
  done
fi

# ─────────────────────────────────────────────────────────────── system
g "» system"
if ((${#units[@]})); then
  echo "  user units for every graphical session, on again: ${units[*]}"
  act sudo systemctl --global enable "${units[@]}" || warn "  couldn't enable them all (a package gone since?)"
fi
if [[ -e "$PAM_LOCK" ]] && grep -q '^# DIGITALIS' "$PAM_LOCK"; then
  act sudo rm -f "$PAM_LOCK"
  ((DRY)) || echo "  $PAM_LOCK: removed"
fi
if [[ -e "$KBD_RULE" ]]; then
  act "$REPO/install/keyboard.sh" --undo
fi
if boot_installed; then
  if ((DRY)); then
    echo "  the boot and login screens (asked; install/boot.sh --undo):"
    "$REPO/install/boot.sh" --undo --dry-run | sed 's/^/  /'
  elif ask "Put the system's own boot and login screens back too (install/boot.sh --undo)?"; then
    "$REPO/install/boot.sh" --undo
  else
    echo "  boot and login screens kept: install/boot.sh --undo takes them out later"
  fi
fi
# the packages install.sh added (it recorded only those that weren't here before it)
mapfile -t pk < <(recorded package)
((!DRY)) && [[ -f "$STATE" ]] && rm -f -- "$STATE"

# ─────────────────────────────────────────────────────────────── what stays
g "» left in place"
echo "  ~/.config/hypr/local.conf and your saved modes in ~/.config/digitalis (delete them to forget them)"
echo "  Brave / Chrome: 'Use system title bar and borders' may still be on (Settings > Appearance)"
if ((${#pk[@]})); then
  echo "  the packages install.sh added (apt says what else would go with them before it asks):"
  echo "    sudo apt remove ${pk[*]}" | fold -s -w 100 | sed '2,$s/^/      /'
else
  echo "  the packages: install/packages.txt lists them; this install kept no record of which were new,"
  echo "  and some (gcc, curl, git, fonts, Python's modules) are used by much else: remove only what you know"
fi
if ((DRY)); then g "» dry run: nothing was changed"; else g "» done. Log out and back in (to GNOME) for everything to take."; fi
