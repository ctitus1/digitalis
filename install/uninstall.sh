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
#                in their first lines) out, a .pre-digitalis copy of yours back; btop's theme lines;
#                Claude Code's status line (`digitalis claude-usage on`) as you had it
#    generated   ~/.config/digitalis/current, ~/.cache/digitalis, the GTK, icon and cursor themes, ~/.config/hypr/cards,
#                launcher entries, default apps and Files bookmarks (install/desktop.sh), the fonts
#                (install/fonts.sh)
#    settings    GNOME's interface settings as they were before the first install (install/install.sh
#                recorded them), or GNOME's defaults where a Digitalis value is still set
#    system      the user units install.sh switched off for every session on again, the lock screen's
#                PAM service, the keyboard rule (install/keyboard.sh), and, if you say so, the boot
#                and login screens (install/boot.sh --undo)
#  What it leaves: the packages (it names them), ~/.config/hypr/local.conf and anything else of
#  yours, the saved modes in ~/.config/digitalis, this repo, and a copy of prime-run while Steam's
#  launch options name it.
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd -P)"     # (-P: as `readlink -f` gives it, also when started through a link)
C="${XDG_CONFIG_HOME:-$HOME/.config}"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/digitalis"
STATE="$STATE_DIR/install.state"          # what install/install.sh and install/desktop.sh recorded
UNITS=(hypridle.service waybar.service mako.service hyprpolkitagent.service app-com.mitchellh.ghostty.service)
CACHE="${XDG_CACHE_HOME:-$HOME/.cache}/digitalis"
ROOT="${DIGITALIS_ROOT:-}"                # another system than / (install/boot.sh: the tests')
PAM_LOCK=$ROOT/etc/pam.d/digitalis-lock
WATCHES=$ROOT/etc/sysctl.d/60-digitalis-inotify.conf
KBD_RULE=$ROOT/etc/udev/rules.d/70-digitalis-mysticlight.rules

usage() { echo "usage: install/uninstall.sh [--dry-run] [--yes] [--everyone]
  Takes Digitalis out and puts back what it moved aside. The packages stay.
  --dry-run   List everything it would do, and do none of it.
  --yes       Don't ask, not even inside Hyprland. The boot and login screens go
              back to the system's too. sudo may still want your password.
  --everyone  Take out what all accounts share, even if another one uses Digitalis."; }
DRY=0 YES=0 EVERYONE=0
while (($#)); do
  case "$1" in
    --dry-run|-n) DRY=1 ;;
    -y|--yes) YES=1 ;;
    --everyone) EVERYONE=1 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "uninstall.sh: There's no option '$1'." >&2; usage >&2; exit 2 ;;
  esac
  shift
done
[[ $EUID -eq 0 ]] && { echo "uninstall.sh: Run it as yourself, without sudo. It asks for your password when it needs it." >&2; exit 1; }

# The gear menu is GDM's. Other login screens have a list of sessions.
case "$(readlink /etc/systemd/system/display-manager.service 2>/dev/null || true)" in
  */gdm*) menu="from the gear menu" ;;
  *) menu="at the login screen" ;;
esac
g() { if [[ -t 1 ]]; then printf '\033[38;2;255;130;0m%s\033[0m\n' "$*"; else printf '%s\n' "$*"; fi; }
warn() { if [[ -t 2 ]]; then printf '\033[38;2;255;200;0m%s\033[0m\n' "$*"; else printf '%s\n' "$*"; fi >&2; }
ask() {  # ask QUESTION: 0 = yes (--yes says yes; without a terminal, no)
  ((YES)) && return 0
  [[ -t 0 ]] || { warn "$1
  There's no terminal to answer in, so that's a no. Run it in one, or with --yes."; return 1; }
  local a; read -r -p "$1 [y/N] " a; [[ "$a" == [yY]* ]]
}
short() { printf '%s' "${1/#$HOME/\~}"; }
# gone PATH...: remove what exists: a file, a link or a whole folder.
gone() {
  local p
  for p in "$@"; do
    [[ -n "$p" && ( -e "$p" || -L "$p" ) ]] || continue
    if ((DRY)); then echo "  Would remove $(short "$p")"; else rm -rf -- "$p"; echo "  Removed $(short "$p")"; fi
  done
}
# gone_all WHAT PATH...: remove many of a kind and report them in one line.
gone_all() {
  local what="$1" p n=0; shift
  for p in "$@"; do
    [[ -e "$p" || -L "$p" ]] || continue
    n=$((n + 1))
    ((DRY)) || rm -rf -- "$p"
  done
  ((n)) || return 0
  if ((DRY)); then echo "  Would remove $what, $n in all"; else echo "  Removed $what, $n in all"; fi
}
# The folder that the link of the `digitalis` command names. It differs from REPO if the repo was
# moved (as in install/link.sh).
WAS="$(readlink "$HOME/.local/bin/digitalis" || true)"
if [[ "$WAS" == /*/bin/dg ]]; then WAS="${WAS%/bin/dg}"; else WAS="$REPO"; fi
OURS_DIR="$(readlink -m "$C/digitalis")"
# ours PATH: a link into this repo or into ~/.config/digitalis, or a file that says DIGITALIS up top
ours() {
  local t
  if [[ -L "$1" ]]; then
    t="$(readlink -f "$1" 2>/dev/null || true)"
    [[ "$t" == "$REPO"/* || "$t" == "$OURS_DIR"/* || "$(readlink "$1")" == "$WAS"/* ]]
  else
    [[ -f "$1" ]] && grep -q DIGITALIS < <(head -c 400 "$1" 2>/dev/null)
  fi
}
# The newest copy set aside of PATH: <name>.pre-digitalis.<time> (install/link.sh) or
# <name>.pre-digitalis.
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
  if ((DRY)); then echo "  Would put your $(short "$1") back, from $(basename "$b")"; return 0; fi
  mv -- "$b" "$1"
  echo "  Put your $(short "$1") back, from $(basename "$b")"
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
  local f
  for f in /usr/share/plymouth/themes/digitalis /boot/grub/themes/digitalis /etc/default/grub.d/99-digitalis.cfg \
           /etc/default/grub.pre-digitalis /usr/share/gnome-shell/extensions/digitalis-rain@digitalis \
           /usr/share/gdm/dconf/95-digitalis /usr/share/gnome-shell/theme/digitalis \
           /var/lib/digitalis/unfinished-plymouth /var/lib/digitalis/unfinished-grub; do
    [[ -e "$ROOT$f" ]] && return 0
  done
  return 1
}
noted() { [[ -f "$STATE" ]] && grep -q -- "^$1 " "$STATE"; }
recorded() { [[ -f "$STATE" ]] || return 0; sed -n "s/^$1 //p" "$STATE"; }
units_to_enable() {
  local u
  # Those of a package that the installer added stay off. In GNOME they fail at each login (hypridle dumps
  # core, which brings up Ubuntu's crash window), and they weren't there before.
  if [[ -f "$STATE" ]]; then
    for u in $(recorded unit-disabled); do
      grep -qxF -- "$(dpkg-query -S "*/systemd/user/$u" 2>/dev/null | sed -n '1s/[:,].*//p')" < <(recorded package) || echo "$u"
    done
    return 0
  fi
  # Installs from before the record disabled all five units, wherever they were enabled.
  for u in "${UNITS[@]}"; do
    [[ "$(systemctl --global is-enabled "$u" 2>/dev/null)" == disabled ]] && echo "$u"
  done
  return 0
}
mapfile -t units < <(units_to_enable)
system_work=0
((${#units[@]})) && system_work=1
for f in "$PAM_LOCK" "$WATCHES"; do [[ -e "$f" ]] && grep -q '^# DIGITALIS' "$f" && system_work=1; done
[[ -e "$KBD_RULE" ]] && system_work=1
boot_installed && system_work=1

if ((DRY)); then
  g "Digitalis uninstaller · dry run"
  echo "  This is everything it would do. None of it happens now."
else g "Digitalis uninstaller"; fi
if [[ "${XDG_CURRENT_DESKTOP:-}" == Hyprland* ]] && ((!DRY)); then
  warn "You're in Hyprland, and this takes out files it's using. Save your work first.
It's safer from GNOME: log out, pick Ubuntu $menu and run it there."
  ask "Go on here anyway?" || { echo "Nothing changed."; exit 1; }
elif ((!DRY)); then
  ask "Take Digitalis out of your account and the system?" || { echo "Nothing changed."; exit 1; }
fi
# What all accounts share stays if this one may not change it, or if another one's desktop needs it.
kept_for="" unseen=""
may_sudo() { sudo -n true 2>/dev/null || [[ " $(id -nG) " =~ \ (sudo|admin|wheel)\  ]] || sudo -n -l >/dev/null 2>&1; }
others() {  # the other accounts with Digitalis. With `unseen`, those whose home can't be read without sudo
  local name uid home
  while IFS=: read -r name _ uid _ _ home _; do
    ((uid >= 1000 && uid < 60000 && uid != EUID)) && [[ -d "$home" ]] || continue
    if [[ "${1:-}" == unseen ]]; then [[ -x "$home" ]] || sudo -n true </dev/null 2>/dev/null || echo "$name"
    elif [[ -L "$home/.local/bin/digitalis" ]] || sudo -n test -L "$home/.local/bin/digitalis" </dev/null 2>/dev/null; then echo "$name"; fi
  done < <(getent passwd)
}
if ((system_work)); then
  if ! may_sudo; then kept_for="your account may not use sudo"
  else
    ((DRY)) || sudo -v || { echo "Nothing changed."; exit 1; }
    who="$(others | paste -sd, | sed 's/,/, /g')" unseen="$(others unseen | paste -sd, | sed 's/,/, /g')"
    [[ -z "$who" ]] || ((EVERYONE)) || kept_for="also in use by $who"
  fi
fi
[[ -z "$kept_for" ]] || units=()
# Asked before anything changes: from here on it needs nobody (and a terminal whose font goes may close).
give_boot=0
if ((!DRY)) && [[ -z "$kept_for" ]] && boot_installed && ask "Give the boot and login screens back to the system too, for every account?"; then give_boot=1; fi

undone=0                                             # something couldn't be put back: the ending says so
# Report a step that fails or is cancelled, and go on with the rest.
left() { undone=1; warn "  $*"; }

# ─────────────────────────────────────────────────────────────── configs
g "» Settings files"
# `digitalis claude-usage on` makes Claude Code's status line run a script of this repo. The script
# counts as Digitalis's if `dg` is beside it, or if it is missing because the folder was moved
# (claude_ours in lib/digitalis/claude.py).
hook="$(grep -oPsm1 '"\K/[^"]*(?=/claude-statusline")' "$HOME/.claude/settings.json" || true)"
if [[ -n "$hook" && ( -e "$hook/dg" || ! -e "$hook/claude-statusline" ) ]]; then
  if ((DRY)); then echo "  Would put the Claude Code status line in ~/.claude/settings.json back as it was"
  elif DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" claude-usage off >/dev/null; then echo "  The Claude Code status line is back as it was"
  else left "The Claude Code status line is still Digitalis's.
  Take statusLine out of ~/.claude/settings.json yourself."; fi
fi
# Steam's launch options name prime-run by its full path (widgets/common/steamgpu.py), and a game
# whose program is missing doesn't start. So while they do, leave a copy in place of the link.
runner="$HOME/.local/bin/prime-run" in_steam=0
grep -qsF -- "$runner" "$HOME"/.steam/{root,steam}/userdata/*/config/localconfig.vdf \
  "$HOME"/{,.var/app/com.valvesoftware.Steam/,snap/steam/common/}.local/share/Steam/userdata/*/config/localconfig.vdf && in_steam=1
if ((in_steam && DRY)); then                         # (not where one of yours is, or comes back)
  [[ -z "$(newest_backup "$runner")" ]] && { ours "$runner" || cmp -s "$REPO/bin/prime-run" "$runner"; } || in_steam=0
fi
# Also look in folders of ~/.config that are links, to dotfiles for example. `find` doesn't enter
# them.
places=("$C/" "$HOME/.local/bin/" "$HOME/.local/share/bash-completion/")
for d in "$C"/* "$C/systemd/user"; do
  if [[ -L "$d" && -d "$d" ]] && ! ours "$d"; then places+=("$d/"); fi
done
# Every link into this repo where install/link.sh puts them. "$HOME/" has a slash, because it can be
# a link.
while IFS= read -r -d '' l; do
  ours "$l" || continue
  gone "$l"
  restore "$l"
done < <(find "$HOME/" -maxdepth 1 -type l -print0
         find "${places[@]}" -maxdepth 3 -path "$REPO" -prune -o -type l -print0 2>/dev/null)
# The files rendered from templates/ outside ~/.config/digitalis, and hypridle's, which `digitalis
# idle` writes. Those of the user's own manifest too: nothing changes their colours any longer.
mapfile -t rendered < <(/usr/bin/python3 - "$REPO/templates/manifest.toml" "$C/digitalis/templates/manifest.toml" <<'PY'
import os, sys, tomllib
for path in sys.argv[1:]:
    try:
        outs = [t["out"] for t in tomllib.load(open(path, "rb"))["t"]]
    except (OSError, ValueError, KeyError, TypeError):      # there is none, or it's broken
        continue
    for out in outs:
        if isinstance(out, str) and out.startswith("~/"):
            print(os.path.expanduser(out))
PY
)
take_back "${rendered[@]}" "$C/hypr/hypridle.conf"
# Rhythmbox compiles the plugin into a folder beside it. Without the plugin, only that folder is
# left.
rbp="$DATA/rhythmbox/plugins/digitalis"
if [[ -d "$rbp" ]] && [[ -z "$(find "$rbp" -mindepth 1 -not -path "$rbp/__pycache__" -not -path "$rbp/__pycache__/*" -print -quit)" ]]; then
  gone "$rbp"
fi
if ((in_steam && !DRY)); then
  if [[ ! -e "$runner" && ! -L "$runner" ]]; then
    install -m 755 "$REPO/bin/prime-run" "$runner" || left "prime-run couldn't be copied to $(short "$runner").
  The Steam games that name it in their launch options won't start without it."
  fi
  cmp -s "$REPO/bin/prime-run" "$runner" || in_steam=0          # (one of yours is back)
fi
# A link there is the user's, whatever file it points to.
plugins="$C/hypr/plugins.conf"
[[ -f "$plugins" && ! -L "$plugins" ]] && grep -q 'written by install/plugins.sh' "$plugins" && gone "$plugins"
# In btop's config, only the two theme lines are Digitalis's (apply_btop in lib/digitalis/looks.py).
# Set them to btop's defaults.
btop="$C/btop/btop.conf"
if [[ -f "$btop" ]] && grep -qE '^color_theme = "digitalis"' "$btop"; then
  if ((DRY)); then echo "  Would give btop its own theme back, in $(short "$btop")"
  else
    sed -i --follow-symlinks -e 's/^color_theme = "digitalis"$/color_theme = "Default"/' -e 's/^theme_background = False$/theme_background = True/' "$btop"
    echo "  btop has its own theme back"
  fi
fi
# Restore any other copy whose place is now empty, such as a file that a mode switch replaced once.
while IFS= read -r -d '' b; do
  p="${b%.pre-digitalis*}"
  [[ -e "$p" || -L "$p" ]] && continue
  restore "$p"
done < <(find "$HOME/" -maxdepth 1 \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0;
         find "${places[@]}" "$HOME/.icons" "$HOME/.claude" -maxdepth 4 \
           \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0 2>/dev/null)
# Copies beside a file that is the user's now stay.
while IFS= read -r -d '' b; do
  p="${b%.pre-digitalis*}"
  [[ "$b" == "$C/digitalis/current/"* ]] && continue     # (that folder goes, below)
  if [[ -e "$p" || -L "$p" ]] && ! ours "$p"; then echo "  $(short "$b") stays: the file beside it is yours too"; fi
done < <(find "$HOME/" -maxdepth 1 \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0;
         find "${places[@]}" "$HOME/.icons" "$HOME/.claude" -maxdepth 4 \
           \( -name '*.pre-digitalis' -o -name '*.pre-digitalis.[0-9]*' \) -print0 2>/dev/null)

# ─────────────────────────────────────────────────────────────── settings
g "» Settings shared with GNOME"
# The accent of the present mode. Any of GNOME's names can be a mode's, so only this one is reset.
accent="$(/usr/bin/python3 - "$REPO" <<'PY' 2>/dev/null || true
import sys
sys.path.insert(0, sys.argv[1] + "/lib")
from digitalis import looks
mode = looks.load_state()["mode"]
print(looks.gtk_tool().adw_slot(mode, looks.load_palette()["mode"][mode], looks.palette_builder()))
PY
)"
# ours_value KEY VALUE: whether Digitalis sets this value (install/link.sh, `digitalis apply`).
ours_value() {
  local v="${2//\'/}"
  case "$1" in
    *" gtk-theme") [[ "$v" == Digitalis-* ]] ;;
    *" icon-theme") [[ "$v" == Digitalis-Papirus-* || "$v" == Papirus-Dark ]] ;;
    *" cursor-theme") [[ "$v" == Digitalis-Cursor* || "$v" == Bibata-Modern-Classic ]] ;;
    *" font-name"|*" document-font-name") [[ "$v" =~ ^Inter\ [0-9]+$ ]] ;;
    *" monospace-font-name") [[ "$v" =~ ^JetBrainsMono\ Nerd\ Font\ [0-9]+$ ]] ;;
    *" font-rendering") [[ "$v" == manual ]] ;;
    *" button-layout") [[ "$v" == appmenu: || "$v" == appmenu:close ]] ;;
    *" color-scheme") [[ "$v" == prefer-dark ]] ;;
    *" style-scheme"|*" scheme") [[ "$v" == digitalis || "$v" == digitalis-* ]] ;;
    *" accent-color") [[ -n "$accent" && "$v" == "$accent" ]] ;;
    *) return 1 ;;
  esac
}
if command -v gsettings >/dev/null; then
  for k in "org.gnome.desktop.interface color-scheme" "org.gnome.desktop.interface gtk-theme" \
           "org.gnome.desktop.interface icon-theme" "org.gnome.desktop.interface cursor-theme" \
           "org.gnome.desktop.interface font-name" "org.gnome.desktop.interface document-font-name" \
           "org.gnome.desktop.interface monospace-font-name" "org.gnome.desktop.interface font-rendering" \
           "org.gnome.desktop.interface accent-color" \
           "org.gnome.TextEditor style-scheme" "org.gnome.gedit.preferences.editor scheme" \
           "org.gnome.desktop.wm.preferences button-layout"; do
    read -r schema key <<<"$k"
    now="$(gsettings get "$schema" "$key" 2>/dev/null)" || continue
    ours_value "$k" "$now" || continue                  # changed since: yours, left alone
    was="$(recorded "gsetting $k" | head -n1)"
    if [[ "$k" == *" button-layout" ]]; then
      # 0.3.0 and earlier left it set. Since then only a Hyprland session sets it, and keeps yours in this file meanwhile.
      if [[ -s "$STATE_DIR/window-buttons" ]]; then was="$(<"$STATE_DIR/window-buttons")"
      elif noted "buttons apart"; then continue; fi
    fi
    [[ "$k" == *" accent-color" || "$k" == *" button-layout" ]] && [[ "$was" == "$now" ]] && continue      # the same one as yours
    if [[ "$was" == "(default)" ]]; then
      verb=(reset "$schema" "$key") what="the default"
    elif [[ -n "$was" && "$was" != "$now" ]] && { [[ "$k" == *" button-layout" ]] || ! ours_value "$k" "$was"; }; then
      verb=(set "$schema" "$key" "$was") what="$was"
    else
      # Dark mode stays unless another value was recorded, because it is GNOME's own setting too.
      [[ "$k" == *" color-scheme" ]] && continue
      verb=(reset "$schema" "$key") what="GNOME's default"
    fi
    if ((DRY)); then echo "  Would set $key back to $what"
    elif gsettings "${verb[@]}"; then echo "  Set $key back to $what"
    else left "$key is still Digitalis's. Run this from your desktop:
    gsettings ${verb[*]}"; fi
  done
fi

# ─────────────────────────────────────────────────────────────── generated
# After the settings that name these: an open program follows them at once.
g "» What Digitalis made: themes, launcher entries, bookmarks, fonts"
# Look before they are removed: did install/desktop.sh ever run here?
desktop_ran=0; grep -qs '^# DIGITALIS generated' "$DATA"/applications/digitalis-*.desktop && desktop_ran=1
gone "$C/digitalis/current" "$C/hypr/cards" "$CACHE"
shopt -s nullglob
gone_all "the GTK themes $(short "$DATA")/themes/Digitalis-*" "$DATA"/themes/Digitalis-*
gone_all "the icon themes $(short "$DATA")/icons/Digitalis-*" "$DATA"/icons/Digitalis-*
gone_all "the pointers ~/.icons/Digitalis-Cursor*" "$HOME"/.icons/Digitalis-Cursor* "$HOME"/.icons/.Digitalis-Cursor*
# one colour scheme for each built-in mode (write_schemes in lib/digitalis/render.py)
for f in "$DATA"/*gtksourceview-*/styles/digitalis-*.xml; do
  grep -qs 'DIGITALIS generated' "$f" && gone "$f"
done
# install/desktop.sh's launcher entries (tagged), its copies for Ptyxis and the game launchers, and
# the link to GNOME's default apps.
for f in "$DATA"/applications/*.desktop; do
  grep -qs '^# DIGITALIS generated' "$f" && gone "$f"
done
hl="$DATA/applications/hyprland-mimeapps.list"
[[ -L "$hl" && "$(readlink "$hl")" == /usr/share/applications/gnome-mimeapps.list ]] && gone "$hl"
# a cache that can't be rebuilt is no reason to stop
((!DRY)) && [[ -d "$DATA/applications" ]] && command -v update-desktop-database >/dev/null && { update-desktop-database "$DATA/applications" || true; }
# Remove the bookmarks in Files that were recorded as added. If install/desktop.sh ran and nothing
# of either kind is recorded, the install is older than the record, and the two exact lines that it
# writes are its own. If it didn't run, as on a second run of this script, they are the user's.
without() {  # without LINE FILE: the file less that line, whole or as it was (through a link: the file it leads to)
  local f t s=0
  f="$(readlink -f "$2")" && t="$(mktemp "$f.XXXXXX")" || return 1
  grep -vxF -- "$1" "$f" >"$t" || s=$?                 # (1: it was the only line)
  if ((s <= 1)) && chmod --reference="$f" "$t" && mv -- "$t" "$f"; then return 0; fi
  rm -f -- "$t"; return 1
}
bm="$C/gtk-3.0/bookmarks"
if [[ -f "$bm" ]]; then
  mapfile -t marks < <(recorded bookmark)
  yours="$(recorded bookmark-yours)"
  if ((desktop_ran && !${#marks[@]})) && [[ -z "$yours" ]]; then
    marks=("file://$HOME/Pictures/Screenshots" "file://$HOME/Videos/Screencasts")
  fi
  for m in "${marks[@]}"; do
    ! grep -qxF -- "$m" <<<"$yours" || continue
    line="$m $(basename "$m")"
    grep -qxF -- "$line" "$bm" || continue
    if ((DRY)); then echo "  Would remove the bookmark $(basename "$m") from Files"
    elif without "$line" "$bm"; then echo "  Removed the bookmark $(basename "$m") from Files"
    else left "The bookmark $(basename "$m") is still in Files. Right-click it there to remove it."; fi
  done
fi
shopt -u nullglob

# ─────────────────────────────────────────────────────────────── system
g "» The system, for every account"
if [[ -n "$kept_for" ]]; then
  echo "  All of it stays: $kept_for."
  [[ "$kept_for" != also* ]] || echo "  With --everyone it goes, and those accounts lose what they need of it."
fi
if ((DRY)) && [[ -z "$kept_for" && -n "$unseen" ]]; then
  echo "  A dry run can't see whether Digitalis is in use by $unseen too. If it is, all of this stays:"
fi
if ((${#units[@]})); then
  if ((DRY)); then printf '  Would let %s start by itself again\n' "${units[@]}"
  elif sudo systemctl --global enable "${units[@]}" 2>/dev/null; then printf '  %s starts by itself again\n' "${units[@]}"
  else left "Not every service starts by itself again. This is the command for it:
    sudo systemctl --global enable ${units[*]}"; fi
fi
for f in "$PAM_LOCK" "$WATCHES"; do
  [[ -z "$kept_for" && -e "$f" ]] && grep -q '^# DIGITALIS' "$f" || continue
  if ((DRY)); then echo "  Would remove $f"
  elif sudo rm -f "$f"; then echo "  Removed $f"
  else left "$f is still there. sudo rm $f takes it out."; fi
done
if [[ -z "$kept_for" && -e "$KBD_RULE" ]]; then
  if ((DRY)); then echo "  Would remove $KBD_RULE, the keyboard's rule"
  else "$REPO/install/keyboard.sh" --undo || left "The keyboard's rule may still be there. install/keyboard.sh --undo removes it."; fi
fi
if [[ -z "$kept_for" ]] && boot_installed; then
  if ((DRY)); then
    g "» Boot and login screens, for every account. It asks first."
    DIGITALIS_STEP=1 "$REPO/install/boot.sh" --undo --dry-run
  elif ((give_boot)); then
    DIGITALIS_STEP=1 "$REPO/install/boot.sh" --undo || left "The boot and login screens aren't all back to the system's. install/boot.sh --undo does the rest."
  else
    echo "  The boot and login screens stay Digitalis's. install/boot.sh --undo gives them back later."
  fi
fi
# The packages that install.sh recorded because they weren't here before.
mapfile -t pk < <(recorded package)
# Keep the record while something isn't undone, because the next run needs it.
# The packages stay in it: a second run, or one after a second install, names them again.
((!DRY && !undone)) && rm -f -- "$STATE_DIR/install.log" "$STATE_DIR/window-buttons"
if ((!DRY && !undone)) && [[ -f "$STATE" ]]; then
  rest="$(grep -E "^(package${kept_for:+|unit-disabled}) " "$STATE" || true)"
  if [[ -n "$rest" ]]; then printf '%s\n' "$rest" >"$STATE"; else rm -f -- "$STATE"; fi
fi

# ─────────────────────────────────────────────────────────────── fonts
# GNOME's terminal goes on drawing with a font that it has open, whatever the settings say by now. Without
# the file it shows boxes, or it crashes and takes this script with it. So while a program has one open, the
# folder goes at the end of the session: a unit of the user's whose stopping removes it.
fonts="$DATA/fonts/digitalis"
if [[ -d "$fonts" ]]; then
  if ((!DRY)) && grep -qsF -- "$fonts/" /proc/[0-9]*/maps &&
     systemd-run --user --quiet --collect --unit=digitalis-fonts -p RemainAfterExit=yes -p "ExecStop=/bin/rm -rf -- \"$fonts\"" /bin/true 2>/dev/null; then
    echo "  $(short "$fonts") goes when you log out. Open programs still use it."
  else
    gone "$fonts"
    ((DRY)) || fc-cache -f "$DATA/fonts" || true
  fi
fi

# ─────────────────────────────────────────────────────────────── what stays
g "» What stays"
echo "  ~/.config/hypr/local.conf, your own settings
  ~/.config/digitalis, your saved modes and templates
  ~/.config/mako/local and the like, your own settings beside those that Digitalis wrote"
((in_steam)) && echo "  $(short "$runner"), as a copy in place of the link: Steam games start through it.
    Take it out of their launch options before you delete it."
echo "  'Use system title bar and borders' in Brave and Chrome, under Settings > Appearance, if it's on"
# Without its shell, an account can't log in over SSH or at a text console. So this one isn't in the command.
if [[ "$(getent passwd "$(id -u)" | cut -d: -f7)" == */zsh ]]; then
  for i in "${!pk[@]}"; do [[ "${pk[i]}" != zsh ]] || unset "pk[i]"; done
  echo "  zsh, since it's your login shell. chsh -s /bin/bash changes that; then sudo apt remove zsh"
fi
if [[ -n "$kept_for" ]]; then echo "  The packages: $kept_for"
elif ((${#pk[@]})); then
  echo "  The packages the installer added, since other programs may need them by now. This removes them.
    Read apt's list before you agree:"
  echo "    sudo apt remove ${pk[*]}" | fold -s -w 72 | sed -e '2,$s/^/      /' -e '$!s/ *$/ \\/'      # (can be copied whole)
  echo "    sudo apt autoremove then takes out what only those needed."
else
  echo "  The packages. There's no record of any the installer added; install/packages.txt lists what it needs."
fi
if ((DRY)); then g "That's everything. Nothing changed."
elif ((undone)); then warn "Some of Digitalis is still here. The warnings above say what, and how to take it out;
or run install/uninstall.sh again."; exit 1
elif [[ "${XDG_CURRENT_DESKTOP:-}" == Hyprland* ]]; then
  g "Digitalis is uninstalled, its shortcuts and menus too. To log out, run: hyprctl dispatch exit
Then pick Ubuntu $menu."
else g "Digitalis is uninstalled. Log out, and pick Ubuntu $menu."; fi
