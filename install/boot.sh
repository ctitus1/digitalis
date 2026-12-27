#!/usr/bin/env bash
# DIGITALIS · boot and login screens: GRUB theme, Plymouth code rain, GDM login screen. Opt-in
# (install/install.sh --with-boot runs it). Run it as your user: it asks for the password itself.
# A second run leaves unchanged pieces alone. A system file that it edits is copied to
# /var/backups/digitalis/<time>/ first.
#
#   install/boot.sh --dry-run          what it would change; changes nothing and asks for nothing
#   install/boot.sh                    everything (orange / SODIUM)
#   install/boot.sh grub plymouth      just those (any of: grub plymouth login)
#   install/boot.sh --mode current     follow the desktop's mode instead of orange
#   install/boot.sh --size 1920x1080   draw GRUB for this mode (normally the built-in panel's own)
#   install/boot.sh --undo [STEP...]   back to the system's own screens
#
# What it changes, with the commands that undo it by hand:
#   plymouth  /usr/share/plymouth/themes/digitalis and the default.plymouth alternative. See
#             hybrid_panel for /etc/plymouth/plymouthd.conf and /etc/dracut.conf.d/90-digitalis-kms.conf.
#             Rebuilds the initramfs of every installed kernel.
#               sudo update-alternatives --remove default.plymouth /usr/share/plymouth/themes/digitalis/digitalis.plymouth
#               sudo rm -r /usr/share/plymouth/themes/digitalis /etc/dracut.conf.d/90-digitalis-kms.conf
#               delete the "# digitalis:" line and the UseSimpledrm=0 under it in /etc/plymouth/plymouthd.conf
#               sudo update-initramfs -u -k all
#   grub      /boot/grub/themes/digitalis, /etc/grub.d/05_digitalis, /etc/default/grub.d/99-digitalis.cfg.
#             /etc/default/grub is not edited. Runs update-grub. Only if GRUB boots the machine and the
#             screen's mode is known, because the theme is drawn for that mode, pixel for pixel.
#               sudo rm -r /etc/default/grub.d/99-digitalis.cfg /etc/grub.d/05_digitalis /boot/grub/themes/digitalis
#               sudo update-grub
#   login     Only GDM. /usr/share/gnome-shell/extensions/digitalis-rain@digitalis (rain, stylesheet and
#             pictures), /usr/share/gdm/dconf/95-digitalis and 96-digitalis-rain,
#             /usr/share/icons/Digitalis-Cursor-Login, /usr/local/share/fonts/digitalis
#               sudo rm -r /usr/share/gdm/dconf/9[56]-digitalis* /usr/share/gnome-shell/extensions/digitalis-rain@digitalis \
#                 /usr/share/icons/Digitalis-Cursor-Login /usr/local/share/fonts/digitalis && sudo /usr/share/gdm/generate-config
#
# Design: docs/decisions/0018-boot-and-login-frame.md
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
B="$REPO/boot/build"

h() { if [[ -t 1 ]]; then printf '\033[38;2;255;130;0m» %s\033[0m\n' "$*"; else printf '» %s\n' "$*"; fi; }
usage() {
  echo "usage: install/boot.sh [grub] [plymouth] [login] [--mode MODE]
                       [--size WIDTHxHEIGHT] [--dry-run] [--undo]
  Puts Digitalis on the boot menu, the boot splash and the login screen, or on
  the ones you name. Every account sees them.
  --dry-run  List what it would change, and change nothing.
  --mode     A mode by its name, such as neon, or one you saved. current takes
             the mode the desktop is in. Without this, it's sodium.
  --size     The resolution to draw the boot menu for, such as 1920x1080. It
             takes the screen's own if you leave this out. At least 1024x640.
  --undo     Give those screens back to the system."
}
steps=() mode=() size="" undo=0 DRY=0
args=("$@")
while (($#)); do
  case "$1" in
    --mode) [[ $# -ge 2 ]] || { echo "boot.sh: --mode needs a mode, such as --mode neon or --mode current. digitalis theme list shows them all." >&2; exit 2; }
            mode=(--mode "$2"); shift ;;
    --size) [[ $# -ge 2 && "$2" =~ ^[0-9]+x[0-9]+$ ]] || { echo "boot.sh: --size needs a resolution, such as --size 1920x1080." >&2; exit 2; }
            size="$2"
            (( ${size%x*} >= 1024 && ${size#*x} >= 640 )) || { echo "boot.sh: $size is too small to draw the boot menu for. It needs 1024x640." >&2; exit 2; }
            shift ;;
    --undo) undo=1 ;;
    --dry-run|-n) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    grub|plymouth|login) steps+=("$1") ;;
    *) echo "boot.sh: There's nothing called '$1' here." >&2; usage >&2; exit 2 ;;
  esac
  shift
done
set -- "${args[@]}"
((${#steps[@]})) || steps=(grub plymouth login)
want() { [[ " ${steps[*]} " == *" $1 "* ]]; }

# Under sudo, start again as the user: the pictures are built as the user, with fonts from the home
# folder.
if [[ $EUID -eq 0 && -n "${SUDO_USER:-}" && "${SUDO_USER}" != root ]]; then
  exec sudo -u "$SUDO_USER" -- "$0" "$@"
fi

# DIGITALIS_ROOT=/some/dir: test run into a scratch tree, system tools only echoed.
# DIGITALIS_SYSFS=/some/dir: read the GPUs and screens from a copy of /sys instead (tests).
ROOT="${DIGITALIS_ROOT:-}"
SYS="${DIGITALIS_SYSFS:-/sys}"
# Ask for the password once, at the start. In a terminal, sudo asks. Without one (a `!` line in
# Claude Code, a launcher), the whole script runs again through pkexec, whose dialog comes from the
# session's polkit agent. If the user refuses, nothing runs.
if ((!DRY)) && [[ -z "$ROOT" && $EUID -ne 0 ]]; then
  if [[ -t 0 ]]; then
    sudo -v || exit 1
  elif command -v pkexec >/dev/null; then
    exec pkexec "$(readlink -f "$0")" "$@"
  else
    echo "boot.sh: This needs your password, and there's no terminal and no pkexec to ask with. Run it in a terminal." >&2
    exit 1
  fi
fi
# Only one run at a time, because two would move each other's half-written files into place. The
# lock is on a folder that always exists. It is the same for root and user, and ends with this
# process.
if ((!DRY)); then
  exec 9<"${ROOT:-/etc}"
  flock -n 9 || { echo "boot.sh: Another one is running. Let it finish first." >&2; exit 1; }
fi
# Under pkexec (PKEXEC_UID says who asked), the pictures are still built as that user.
RUN_AS="" UHOME="$HOME"
if [[ $EUID -eq 0 && -n "${PKEXEC_UID:-}" ]]; then
  RUN_AS="$(id -nu "$PKEXEC_UID")"
  UHOME="$(getent passwd "$PKEXEC_UID" | cut -d: -f6)"
fi
as_user() { if [[ -n "$RUN_AS" ]]; then runuser -u "$RUN_AS" -- env HOME="$UHOME" "$@"; else "$@"; fi; }

# change: a change to the system (only printed in a dry run). sys: a system tool (only printed in a
# test run into DIGITALIS_ROOT, where the files land in the scratch tree but nothing is rebuilt)
change() {
  if ((DRY)); then echo "  Would run $*"
  elif [[ -n "$ROOT" || $EUID -eq 0 ]]; then "$@"
  else sudo "$@"; fi
}
sys() { if [[ -n "$ROOT" ]] && ((!DRY)); then echo "  (test) would run: $*"; else change "$@"; fi; }
quiet() {  # quiet TOOL...: as sys, and what a tool with much to say said is shown only if it fails
  if ((DRY)) || [[ -n "$ROOT" ]]; then sys "$@"; return; fi
  local said; said="$(tmpfile)"
  change "$@" >"$said" 2>&1 && return 0
  tail -n 15 "$said" >&2
  return 1
}

PLY_DIR="$ROOT/usr/share/plymouth/themes/digitalis"
PLY_THEME="/usr/share/plymouth/themes/digitalis/digitalis.plymouth"
PLY_CONF="$ROOT/etc/plymouth/plymouthd.conf"
PLY_NOTE="# digitalis: one clean start for the splash (install/boot.sh; --undo plymouth removes it)"
DRACUT_KMS="$ROOT/etc/dracut.conf.d/90-digitalis-kms.conf"
GRUB_DIR="$ROOT/boot/grub/themes/digitalis"
GRUB_CONF="$ROOT/etc/default/grub"
GRUB_DROPIN="$ROOT/etc/default/grub.d/99-digitalis.cfg"
GRUB_D="$ROOT/etc/grub.d/05_digitalis"          # the terminal's background (boot/grub/05_digitalis)
SHELL_THEME="$ROOT/usr/share/gnome-shell/theme"   # where older versions put the login screen's stylesheet
GDM_DCONF="$ROOT/usr/share/gdm/dconf/95-digitalis"
RAIN_DCONF="$ROOT/usr/share/gdm/dconf/96-digitalis-rain"      # switches the greeter's extension on
RAIN_EXT="$ROOT/usr/share/gnome-shell/extensions/digitalis-rain@digitalis"
GDM_CURSOR="$ROOT/usr/share/icons/Digitalis-Cursor-Login"   # the greeter's cursor (it can't read your ~/.icons)
FONTS="$ROOT/usr/local/share/fonts/digitalis"
STATE="$ROOT/var/lib/digitalis/boot.state"      # what was there before: the splash that was chosen
BKROOT="$ROOT/var/backups/digitalis"
BK="$BKROOT/$(date +%Y%m%d-%H%M%S)"
BK_KEEP=5                                       # runs whose backups are kept

# ─────────────────────────────────────────────────────────────── files
# A step that fails ends the run and says so. The functions below are called as `put_… &&
# changed=1`, which switches `set -e` off inside them. So they check each step themselves: with
# /boot full, half a theme would otherwise replace a working one. Nothing is removed before its
# replacement is complete.
fail() { echo "boot.sh: $1, so it stopped here. ${2:-What was installed before is as it was.}" >&2; exit 1; }
recover() {  # recover DST: a run cut short between swap_in's two moves left what works in DST.old alone
  [[ ! -e "$1" && -e "$1.old" ]] || return 0
  change mv "$1.old" "$1" || fail "Couldn't restore ${1#"$ROOT"}" "The previous copy is in ${1#"$ROOT"}.old."
}
# swapped DST: whether swap_in replaces this folder, with a .new and a .old beside it.
swapped() { [[ "$1" == "$PLY_DIR" || "$1" == "$GRUB_DIR" || "$1" == "$RAIN_EXT" || "$1" == "$GDM_CURSOR" ]]; }
swap_in() {  # swap_in DST: DST.new, complete, takes the place of DST
  recover "$1"
  change rm -rf "$1.old" || fail "Couldn't remove ${1#"$ROOT"}.old"
  if [[ -e "$1" ]]; then change mv "$1" "$1.old" || fail "Couldn't move ${1#"$ROOT"} aside"; fi
  if ! change mv "$1.new" "$1"; then
    if [[ ! -e "$1.old" ]] || change mv "$1.old" "$1"; then fail "Couldn't replace ${1#"$ROOT"}"; fi
    fail "Couldn't replace ${1#"$ROOT"}" "What was there before is in ${1#"$ROOT"}.old, and the next run puts it back."
  fi
  change rm -rf "$1.old" || true
}
# ours: a path named after Digitalis, or a file with the mark in its first 400 bytes.
ours() { [[ "$1" == */digitalis || "$1" == */digitalis/* || "$1" == *digitalis-* || "$1" == */Digitalis-* ]] || grep -q DIGITALIS < <(head -c 400 "$1" 2>/dev/null); }
backup() {  # backup PATH: copy a file of the system's (not one of ours) under $BK, keeping its path
  [[ -e "$1" ]] && ! ours "$1" || return 0
  ((DRY)) && { echo "  Would keep a copy of ${1#"$ROOT"} in ${BK#"$ROOT"}"; return 0; }
  { change install -d "$BK$(dirname "${1#"$ROOT"}")" && change cp -a "$1" "$BK${1#"$ROOT"}"; } ||
    fail "Couldn't back up ${1#"$ROOT"}"
  echo "  Kept a copy of ${1#"$ROOT"} in ${BK#"$ROOT"}"
}
prune_backups() {  # keep the newest BK_KEEP runs' backups (the folders sort by their time)
  local ds=("$BKROOT"/*/) i
  [[ -d "${ds[0]}" ]] || return 0
  for ((i = 0; i < ${#ds[@]} - BK_KEEP; i++)); do change rm -rf "${ds[i]%/}"; done
}
# A dry run doesn't draw the pictures, so of a folder that is there already it can't say more.
would_put() { if [[ -d "$1" ]]; then echo "  Would replace ${1#"$ROOT"} if its pictures come out different"; return 1; fi; echo "  Would install ${1#"$ROOT"}"; }
put_tree() {  # put_tree SRC DST: make DST hold exactly SRC's files (all ours: no backup); 0 = changed
  if ((DRY)); then would_put "$2"; return; fi
  recover "$2"
  if [[ -d "$2" ]] && diff -rq "$1" "$2" >/dev/null 2>&1; then echo "  ${2#"$ROOT"} is up to date"; return 1; fi
  if ! { change rm -rf "$2.new" && change install -d -m 755 "$2.new" && change install -m 644 "$1"/* "$2.new/"; }; then
    change rm -rf "$2.new" || true
    fail "Couldn't prepare ${2#"$ROOT"}"
  fi
  swap_in "$2"
  echo "  Installed ${2#"$ROOT"}"
}
put_dir() {  # put_dir SRC DST: as put_tree, with folders and links (a cursor theme's aliases); 0 = changed
  if ((DRY)); then would_put "$2"; return; fi
  recover "$2"
  if [[ -d "$2" ]] && diff -rq --no-dereference "$1" "$2" >/dev/null 2>&1; then echo "  ${2#"$ROOT"} is up to date"; return 1; fi
  # -R copies links as links
  if ! { change rm -rf "$2.new" && change install -d -m 755 "$(dirname "$2")" &&
         change cp -R --no-preserve=ownership "$1" "$2.new" && change chmod -R u=rwX,go=rX "$2.new" &&
         { [[ -n "$ROOT" ]] || change chown -R root:root "$2.new"; }; }; then
    change rm -rf "$2.new" || true
    fail "Couldn't prepare ${2#"$ROOT"}"
  fi
  swap_in "$2"
  echo "  Installed ${2#"$ROOT"}"
}
replace() {  # replace SRC DST [MODE]: DST is SRC, whole, or stays what it was (a file of yours is saved first)
  backup "$2"
  change install -D -m "${3:-644}" "$1" "$2.digitalis-new" && change mv -f "$2.digitalis-new" "$2" || {
    change rm -f "$2.digitalis-new" || true
    fail "Couldn't write ${2#"$ROOT"}"
  }
}
put_file() {  # put_file SRC DST [MODE]: 0 = changed
  if cmp -s "$1" "$2" 2>/dev/null; then echo "  ${2#"$ROOT"} is up to date"; return 1; fi
  if ((DRY)); then echo "  Would write ${2#"$ROOT"}"; return 0; fi
  replace "$1" "$2" "${3:-644}"
  echo "  Wrote ${2#"$ROOT"}"
}
remove() {  # remove PATH...: take out what we installed (a file of the system's is backed up first)
  local p
  for p in "$@"; do
    # Remove what an interrupted run left beside a Digitalis folder, and do it first: recover would
    # put a .old without its folder back. Beside any other file, a .old or .new belongs to someone
    # else.
    if ((!DRY)) && swapped "$p" && [[ -e "$p.old" || -e "$p.new" ]]; then change rm -rf "$p.old" "$p.new"; fi
    [[ -e "$p" || -L "$p" ]] || continue
    backup "$p"
    if ((DRY)); then echo "  Would remove ${p#"$ROOT"}"; continue; fi
    change rm -rf "$p"
    echo "  Removed ${p#"$ROOT"}"
  done
}
TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT
trap 'echo; echo "boot.sh: Stopped. Run it again to finish." >&2; exit 130' INT
tmpfile() { mktemp -p "$TMPD"; }

# A fact about the system before the first install, kept for --undo in a file of root's.
state_get() { [[ -f "$STATE" ]] || return 0; sed -n "s/^$1=//p" "$STATE" | tail -n1; }
state_set() {
  if ((DRY)) || [[ -z "$2" ]]; then return 0; fi
  [[ -n "$(state_get "$1")" ]] && return 0                 # the first one is the one that counts
  local t; t="$(tmpfile)"
  { cat "$STATE" 2>/dev/null || true; echo "$1=$2"; } >"$t"
  replace "$t" "$STATE"
}

# A step's mark, there from before its first change until its last one is done. A run that was cut
# short (Ctrl+C, a power cut) leaves it, so the next one rebuilds the initramfs or GRUB's menu even
# though every file is in place already.
mark() { echo "${STATE%/*}/unfinished-$1"; }
begin() {  # begin STEP: 0 = an earlier run didn't finish this step
  local m; m="$(mark "$1")"
  if [[ -e "$m" ]]; then echo "  An earlier run was cut short here, so this one finishes it"; return 0; fi
  ((DRY)) || { change install -d "${m%/*}" && change touch "$m"; } || fail "Couldn't write ${m#"$ROOT"}"
  return 1
}
finish() { ((DRY)) || change rm -f "$(mark "$1")"; }

# ─────────────────────────────────────────────────────────────── the machine
# The built-in panel: a connected eDP or LVDS connector.
panel() {
  local c
  for c in "$SYS"/class/drm/card*-eDP-* "$SYS"/class/drm/card*-LVDS-*; do
    [[ "$(cat "$c/status" 2>/dev/null)" == connected ]] && { echo "$c"; return 0; }
  done
  return 0
}
# The screen that GRUB draws on: the panel's preferred mode (the first in its list), else that of
# the first connected screen. Prints nothing without one (no KMS driver, a headless machine).
screen_mode() {
  local c
  [[ -n "$size" ]] && { echo "$size"; return; }
  c="$(panel)"
  if [[ -z "$c" ]]; then
    for c in "$SYS"/class/drm/card*-*; do
      [[ "$(cat "$c/status" 2>/dev/null)" == connected ]] && break
      c=""
    done
  fi
  [[ -n "$c" ]] && head -n1 "$c/modes" 2>/dev/null | grep -E '^[0-9]+x[0-9]+' -o || true
}
panel_driver() {  # the kernel driver of the GPU the built-in panel is wired to
  local c; c="$(panel)"
  [[ -n "$c" ]] && basename "$(readlink -f "$c/device/device/driver")"
}
has_nvidia() {
  local v
  for v in "$SYS"/class/drm/card[0-9]*/device/vendor; do [[ "$(cat "$v" 2>/dev/null)" == 0x10de ]] && return 0; done
  return 1
}
# Whether the initramfs should carry the panel's display driver, with UseSimpledrm=0.
#
# By default, Ubuntu starts plymouth on the firmware's framebuffer (simpledrm). The initramfs holds
# no display driver, so i915 loads seconds later and sets a mode under the running splash: the
# screen goes black and the splash starts again. With UseSimpledrm=0, dracut's plymouth module packs
# the KMS driver, and plymouth waits for it for up to 8 s (DeviceTimeout). GRUB's picture stays
# until then.
#
# dracut would pack the NVIDIA driver and its firmware too, about 200 MB, so 90-digitalis-kms.conf
# leaves the discrete GPU's drivers out. This is done only where it was tested: with dracut, on a
# laptop whose panel is on an Intel or AMD GPU beside an NVIDIA one. A later run on a machine that
# doesn't fit any more, such as one with its MUX on the discrete GPU, restores the defaults.
hybrid_panel() {
  { [[ -n "$ROOT" ]] || command -v dracut >/dev/null; } || return 1
  case "$(panel_driver)" in i915|xe|amdgpu) has_nvidia ;; *) return 1 ;; esac
}
has_grub() { [[ -f "$GRUB_CONF" ]] && { [[ -n "$ROOT" ]] || command -v update-grub >/dev/null; }; }
has_plymouth() { [[ -d "$ROOT/usr/share/plymouth/themes" ]] && { [[ -n "$ROOT" ]] || command -v update-alternatives >/dev/null; }; }

# ─────────────────────────────────────────────────────────────── plymouthd.conf
# Digitalis owns two lines in this file: the "# digitalis:" note and the UseSimpledrm under it. A
# UseSimpledrm that was there before is kept as "#digitalis-was: UseSimpledrm=…", and --undo
# restores it.
ply_conf_clean() {  # the file without our lines, yours given back
  [[ -e "$PLY_CONF" ]] || return 0
  # If a [Daemon] header has only these two lines under it, Digitalis added it, so remove it too.
  awk '{ L[NR] = $0 }
       END {
         for (i = 1; i <= NR; i++) {
           if (L[i] ~ /^# digitalis:/) { if (L[i + 1] ~ /^UseSimpledrm=/) i++; continue }
           if (L[i] == "[Daemon]" && L[i + 1] ~ /^# digitalis:/ && L[i + 2] ~ /^UseSimpledrm=/ &&
               (i + 3 > NR || L[i + 3] ~ /^\[/)) continue
           line = L[i]; sub(/^#digitalis-was: /, "", line); print line
         }
       }' "$PLY_CONF"
}
ply_conf_with() {  # the file with UseSimpledrm=$1 in [Daemon]
  ply_conf_clean | awk -v v="$1" -v note="$PLY_NOTE" '
    /^UseSimpledrm=/ { print "#digitalis-was: " $0; next }
    { print }
    /^\[Daemon\]$/ && !done { print note; print "UseSimpledrm=" v; done = 1 }
    END { if (!done) { print "[Daemon]"; print note; print "UseSimpledrm=" v } }'
}
ply_kms() {  # ply_kms 0: wait for the real driver; ply_kms "": as it was. 0 = changed
  local t; t="$(tmpfile)" || fail "Couldn't create a temporary file for Plymouth"
  if [[ -n "$1" ]]; then ply_conf_with "$1" >"$t"; else ply_conf_clean >"$t"; fi ||
    fail "Couldn't prepare ${PLY_CONF#"$ROOT"}"
  if cmp -s "$t" "$PLY_CONF" 2>/dev/null || { [[ ! -e "$PLY_CONF" && ! -s "$t" ]]; }; then return 1; fi
  if ((DRY)); then
    if [[ -n "$1" ]]; then echo "  Would set UseSimpledrm=$1 in ${PLY_CONF#"$ROOT"}, so the splash waits for the $(panel_driver) driver"; else echo "  Would put UseSimpledrm in ${PLY_CONF#"$ROOT"} back as it was"; fi
    return 0
  fi
  replace "$t" "$PLY_CONF"
}
dracut_conf() {
  cat <<'EOF'
# DIGITALIS (install/boot.sh; `install/boot.sh --undo plymouth` removes it). With UseSimpledrm=0 in
# /etc/plymouth/plymouthd.conf the initramfs carries the panel's display driver; the NVIDIA GPU's
# drivers stay out of it, as before. Checked each time an initramfs is built (dracut sources this):
# only while the built-in panel hangs on the integrated GPU. A laptop switched to its discrete GPU
# alone (a MUX) gets them back with the next build.
for _dg_c in /sys/class/drm/card*-eDP-* /sys/class/drm/card*-LVDS-*; do
  [ "$(cat "$_dg_c/status" 2>/dev/null)" = connected ] || continue
  case "$(basename "$(readlink -f "$_dg_c/device/device/driver")")" in
    i915|xe|amdgpu) omit_drivers+=" nvidia nvidia_drm nvidia_modeset nvidia_uvm nouveau " ;;
  esac
  break
done
unset _dg_c
EOF
}
initramfs() {  # every installed kernel's: the splash and its settings live in each one
  if ((DRY)); then echo "  Would rebuild the initramfs of every kernel, where the splash lives (update-initramfs -u -k all)"; return; fi
  echo "  Rebuilding the initramfs of every kernel, where the splash lives…"
  quiet update-initramfs -u -k all && return 0
  late initramfs "$(df -h --output=avail /boot 2>/dev/null | tail -n1 | tr -d ' ') is free in /boot. Each kernel's initramfs is written there anew before the old one goes, so that has to fit. If it's full, sudo apt autoremove takes out old kernels."
  return 1
}
# late WHAT WHY: a rebuild that failed. The old one still starts the computer, the step's mark stays,
# and the other steps go on: --undo must reach the login screen with /boot full, too.
late() { unfinished=1; echo "boot.sh: The $1 couldn't be rebuilt, so it's still the one from before, and the computer starts with it.
  $2
  Run this again when that's fixed: it does the rest." >&2; }
unfinished=0
done_or_not() {  # the last line, and the exit code
  prune_backups
  if ((unfinished)); then echo "boot.sh: Not everything is done. What's missing is named above." >&2; exit 1; fi
  if [[ -n "${DIGITALIS_STEP:-}" ]]; then :
  elif ((DRY)); then echo "That's everything. Nothing changed."
  else echo "$1"; fi
  exit 0
}
alt_query() { update-alternatives --query default.plymouth 2>/dev/null | sed -n "s/^$1: //p"; }
# Whether a splash is one of the alternatives. The list is read whole first: with pipefail, `| grep
# -q` fails if grep stops reading before the writer is done.
alt_has() { local l; l="$(update-alternatives --list default.plymouth 2>/dev/null)" || return 1; grep -Fxq -- "$1" <<<"$l"; }

# ─────────────────────────────────────────────────────────────── /etc/default/grub (older versions)
# Older versions edited /etc/default/grub in place and kept its first state as grub.pre-digitalis.
# Restore each line that they wrote from that copy, unless it has changed since. Leave the rest
# alone.
GRUB_OURS=('GRUB_THEME="/boot/grub/themes/digitalis/theme.txt"' 'GRUB_TIMEOUT_STYLE=menu' 'GRUB_TIMEOUT=4'
           'GRUB_GFXMODE="2560x1600,1920x1200,auto"' 'GRUB_GFXPAYLOAD_LINUX=keep')
grub_legacy() {  # 0 = changed (or would)
  local pre="$GRUB_CONF.pre-digitalis" t
  [[ -f "$pre" && -f "$GRUB_CONF" ]] || return 1
  t="$(tmpfile)" || fail "Couldn't create a temporary file for GRUB"
  awk -v ours="$(printf '%s\n' "${GRUB_OURS[@]}")" '
    BEGIN { n = split(ours, o, "\n"); for (i = 1; i <= n; i++) { split(o[i], kv, "="); mine[o[i]] = kv[1] } }
    FILENAME == ARGV[1] { if (match($0, /^#?[ \t]*GRUB_[A-Z_]+=/)) { k = substr($0, RSTART, RLENGTH - 1); sub(/^#?[ \t]*/, "", k); was[k, ++cnt[k]] = $0 } next }
    ($0 in mine) { k = mine[$0]; if (++used[k] <= cnt[k]) print was[k, used[k]]; next }
    { print }' "$pre" "$GRUB_CONF" >"$t" || fail "Couldn't prepare ${GRUB_CONF#"$ROOT"}"
  if ! cmp -s "$t" "$GRUB_CONF"; then
    if ((DRY)); then echo "  Would take what an older Digitalis wrote out of /etc/default/grub"
    else
      replace "$t" "$GRUB_CONF"
      echo "  Took what an older Digitalis wrote out of /etc/default/grub"
    fi
  fi
  ((DRY)) && { echo "  Would move ${pre#"$ROOT"}, the copy it kept, to ${BK#"$ROOT"}"; return 0; }
  { change install -d "$BK/etc/default" && change mv "$pre" "$BK/etc/default/"; } || fail "Couldn't move ${pre#"$ROOT"} to the backup folder"
  return 0
}
grub_timeout() {  # GRUB_TIMEOUT as grub-mkconfig will see it without our drop-in
  ( set +eu
    # shellcheck source=/dev/null
    . "$GRUB_CONF"
    # shellcheck source=/dev/null
    for f in "$ROOT"/etc/default/grub.d/*.cfg; do [[ "$f" == "$GRUB_DROPIN" || ! -e "$f" ]] || . "$f"; done
    printf '%s' "${GRUB_TIMEOUT:-}" ) 2>/dev/null | tr -d "\"'"
}

# ─────────────────────────────────────────────────────────────── undo
if ((undo)); then
  if want plymouth; then
    h "Boot splash (Plymouth): back to the system's"
    changed=0
    begin plymouth && changed=1
    if alt_has "$PLY_THEME"; then
      sys update-alternatives --remove default.plymouth "$PLY_THEME"
      # Restore a splash that was chosen by hand before. Otherwise the best one left is used (auto).
      prev="$(state_get plymouth_prev)"
      if [[ "$(state_get plymouth_prev_status)" == manual && -n "$prev" && "$prev" != "$PLY_THEME" ]] && alt_has "$prev"; then
        sys update-alternatives --set default.plymouth "$prev"
      fi
      changed=1
    fi
    ply_kms "" && { ((DRY)) || echo "  UseSimpledrm in ${PLY_CONF#"$ROOT"} is back as it was"; changed=1; }
    [[ -e "$DRACUT_KMS" || -e "$PLY_DIR" ]] && changed=1
    remove "$DRACUT_KMS" "$PLY_DIR"
    if ((!changed)); then echo "  Nothing of Digitalis here"; finish plymouth; elif initramfs; then finish plymouth; fi
  fi
  if want grub; then
    h "Boot menu (GRUB): back to the system's"
    changed=0
    begin grub && changed=1
    [[ -e "$GRUB_DROPIN" || -e "$GRUB_D" || -e "$GRUB_DIR" ]] && changed=1
    remove "$GRUB_DROPIN" "$GRUB_D"
    grub_legacy && changed=1
    if ((!changed)); then echo "  Nothing of Digitalis here"; fi
    # The pictures go after the menu that names them: without its files, GRUB stops at every start for a key.
    if ((!changed)) || ! has_grub || quiet update-grub; then remove "$GRUB_DIR"; finish grub
    else late "boot menu" "update-grub says why, above."; fi
  fi
  if want login; then
    h "Login screen (GDM): back to the system's"
    changed=0
    legacy=()
    for f in "$SHELL_THEME/gdm-dark.css" "$SHELL_THEME/gdm-light.css"; do
      [[ -e "$f" ]] && ours "$f" && legacy+=("$f")
    done
    for f in "$GDM_DCONF" "$RAIN_DCONF" "$RAIN_EXT" "$GDM_CURSOR" "$SHELL_THEME/digitalis" "${legacy[@]}"; do [[ -e "$f" ]] && changed=1; done
    remove "$GDM_DCONF" "$RAIN_DCONF" "$RAIN_EXT" "$GDM_CURSOR" "$SHELL_THEME/digitalis" "${legacy[@]}"
    if [[ -e "$FONTS" ]]; then remove "$FONTS"; sys fc-cache -f /usr/local/share/fonts; fi
    if ((changed)) && [[ -x "$ROOT/usr/share/gdm/generate-config" || -n "$ROOT" ]]; then sys /usr/share/gdm/generate-config; fi
    ((changed)) || echo "  Nothing of Digitalis here"
  fi
  if want plymouth && want grub && want login && ((!unfinished)); then remove "$STATE"; fi
  done_or_not "Done. Each screen changes back the next time you see it."
fi

# ─────────────────────────────────────────────────────────────── build
screen="$(screen_mode)"
if [[ -n "$screen" ]] && { (( ${screen%x*} < 1024 || ${screen#*x} < 640 )); }; then
  echo "  $screen is too small to draw the boot menu for. It needs 1024x640."; screen=""
fi
dm="$(basename "$(readlink "$ROOT/etc/systemd/system/display-manager.service" 2>/dev/null || true)" .service)"
gdm_here() { [[ -n "$ROOT" || "$dm" == gdm* ]]; }
gen=()
want plymouth && has_plymouth && gen+=(plymouth)
want grub && has_grub && [[ -n "$screen" ]] && gen+=(grub)
want login && gdm_here && gen+=(gdm)
m="${mode[1]:-${DIGITALIS_BOOT_MODE:-orange}}"
if [[ "$m" == current ]]; then m="the desktop's mode"
else                                                                # by the name people know
  m="$(as_user /usr/bin/python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); from common import labels as l
print(l.MODE_NAMES.get(l.MODE_ALIASES.get(sys.argv[2], sys.argv[2]), sys.argv[2].upper()))' "$REPO/widgets" "${m,,}" 2>/dev/null || true)"
  m="${m:-${mode[1]:-SODIUM}}"
fi
if ((DRY)); then
  ((${#gen[@]})) && echo "  Would draw the pictures for ${gen[*]} in $m${screen:+, at $screen}"
elif ((${#gen[@]})); then
  echo "  Drawing the pictures for ${gen[*]} in $m${screen:+, at $screen}…"
  if ! as_user /usr/bin/python3 -c 'import numpy, PIL' 2>/dev/null; then
    echo "boot.sh: The pictures are drawn with NumPy and Pillow, and Python can't load them.
  sudo apt install python3-numpy python3-pil" >&2
    exit 1
  fi
  as_user /usr/bin/python3 "$REPO/boot/generate.py" "${gen[@]}" "${mode[@]}" ${screen:+--size "$screen"} | { grep -v ' assets ' || true; }
fi

# ─────────────────────────────────────────────────────────────── plymouth
if want plymouth; then
  h "Boot splash (Plymouth)"
  if ! has_plymouth; then
    echo "  Plymouth isn't installed, so there's no splash to change"
  else
    changed=0
    begin plymouth && changed=1
    put_tree "$B/plymouth" "$PLY_DIR" && changed=1
    if [[ "$(alt_query Value)" != "$PLY_THEME" ]]; then
      # the present splash, for --undo
      state_set plymouth_prev "$(alt_query Value)"
      state_set plymouth_prev_status "$(alt_query Status)"
      sys update-alternatives --install /usr/share/plymouth/themes/default.plymouth default.plymouth "$PLY_THEME" 200
      sys update-alternatives --set default.plymouth "$PLY_THEME"
      changed=1
    fi
    t="$(tmpfile)"
    if hybrid_panel; then
      dracut_conf >"$t"
      put_file "$t" "$DRACUT_KMS" && changed=1
      if ply_kms 0; then
        ((DRY)) || echo "  Set UseSimpledrm=0 in ${PLY_CONF#"$ROOT"}, so the splash waits for the $(panel_driver) driver"
        changed=1
      else
        echo "  ${PLY_CONF#"$ROOT"} is up to date"
      fi
    else
      echo "  The splash starts on the display driver it does now. Digitalis changes that only where it was
  tested: with dracut, on laptops whose own screen is on an Intel or AMD GPU beside an NVIDIA one."
      # A run set this while the machine was such a laptop.
      if [[ -e "$DRACUT_KMS" ]] || grep -qs '^# digitalis:' "$PLY_CONF"; then
        echo "  An earlier run did change it here. Taking that back:"
        ply_kms "" || true
        remove "$DRACUT_KMS"
        changed=1
      fi
    fi
    if ((!changed)); then echo "  $( ((DRY)) && echo "Would rebuild the initramfs only for a change above" || echo "The initramfs already has it")"; finish plymouth; elif initramfs; then finish plymouth; fi
    grep -qsE '^GRUB_CMDLINE_LINUX_DEFAULT=.*splash' "$GRUB_CONF" "$ROOT"/etc/default/grub.d/*.cfg ||
      echo "  GRUB's settings don't say 'splash', so starting up may show text in its place"
  fi
fi

# ─────────────────────────────────────────────────────────────── grub
if want grub; then
  h "Boot menu (GRUB)"
  if ! has_grub; then
    echo "  This computer has no /etc/default/grub or no update-grub, so there's no GRUB menu to change"
  elif [[ -z "$screen" ]]; then
    echo "boot.sh: The boot menu stays as it is: there's no resolution to draw it for.
  install/boot.sh grub --size WIDTHxHEIGHT names one, of 1024x640 or more." >&2
  else
    changed=0
    begin grub && changed=1
    grub_legacy && changed=1
    put_tree "$B/grub" "$GRUB_DIR" && changed=1
    put_file "$REPO/boot/grub/05_digitalis" "$GRUB_D" 755 && changed=1
    to="$(grub_timeout)"
    t="$(tmpfile)"
    {
      echo "# DIGITALIS · GRUB's settings for the Digitalis theme, drawn for $screen (install/boot.sh;"
      echo "# \`install/boot.sh --undo grub\` removes this file). grub-mkconfig reads it after /etc/default/grub,"
      echo "# so these win while it is here; /etc/default/grub itself is not changed."
      echo 'GRUB_THEME="/boot/grub/themes/digitalis/theme.txt"'
      echo "GRUB_TIMEOUT_STYLE=menu"
      # Keep the timeout of the system, but give a hidden menu (0) a few seconds.
      [[ "$to" =~ ^-?[0-9]+$ && "$to" != 0 ]] || echo "GRUB_TIMEOUT=4"
      # the mode that the picture was drawn for, so that it shows unscaled
      echo "GRUB_GFXMODE=$screen"
      echo "GRUB_GFXPAYLOAD_LINUX=keep"
    } >"$t"
    put_file "$t" "$GRUB_DROPIN" && changed=1
    if ((!changed)); then echo "  $( ((DRY)) && echo "Would rebuild the menu only for a change above" || echo "GRUB already has it")"; finish grub
    elif quiet update-grub; then finish grub
    else late "boot menu" "update-grub says why, above."; fi
  fi
fi

# ─────────────────────────────────────────────────────────────── login screen
if want login; then
  if gdm_here; then
    h "Login screen (GDM)"
    changed=0
    # The greeter's GNOME Shell extension: rain, panel shadow, stylesheet and pictures. GNOME Shell
    # loads the stylesheet only while the extension runs, and that only on a listed Shell version.
    # An unknown version shows the stock login screen, not a broken one.
    put_tree "$B/gdm/rain" "$RAIN_EXT" && changed=1
    # The mode's cursor, where the greeter can read it (95-digitalis names it). The pointer then
    # looks the same before and after the login.
    if [[ -d "$B/gdm/Digitalis-Cursor-Login" ]]; then
      put_dir "$B/gdm/Digitalis-Cursor-Login" "$GDM_CURSOR" && changed=1
    elif ((!DRY)) && [[ -e "$GDM_CURSOR" ]]; then
      remove "$GDM_CURSOR"; changed=1
    fi
    put_file "$B/gdm/95-digitalis" "$GDM_DCONF" && changed=1
    put_file "$B/gdm/96-digitalis-rain" "$RAIN_DCONF" && changed=1
    # Older versions put the stylesheet into GNOME Shell's theme folder, where any version loaded
    # it.
    for f in "$SHELL_THEME/gdm-dark.css" "$SHELL_THEME/gdm-light.css"; do
      [[ -e "$f" ]] && ours "$f" && { remove "$f"; changed=1; }
    done
    [[ -e "$SHELL_THEME/digitalis" ]] && { remove "$SHELL_THEME/digitalis"; changed=1; }
    # The greeter runs as the user gdm, which can't read fonts in a home folder.
    fonts_changed=0
    for f in "$UHOME"/.local/share/fonts/digitalis/BarlowSemiCondensed-*.ttf; do
      [[ -e "$f" ]] || continue
      put_file "$f" "$FONTS/$(basename "$f")" >/dev/null && fonts_changed=1
    done
    if ((fonts_changed)); then echo "  $( ((DRY)) && echo Would copy || echo Copied) Barlow Semi Condensed to /usr/local/share/fonts/digitalis, where the login screen can read it"; sys fc-cache -f /usr/local/share/fonts/digitalis; fi
    if ((changed)) && [[ -x "$ROOT/usr/share/gdm/generate-config" || -n "$ROOT" ]]; then
      sys /usr/share/gdm/generate-config     # what gdm.service runs before it starts: compiles the greeter settings
    fi
    ((DRY)) || echo "  You see it the next time the login screen starts"
  else
    h "Login screen"
    echo "  Only GDM's can be changed, and this computer $( [[ -n "$dm" ]] && echo "uses $dm" || echo "has none")"
  fi
fi
done_or_not "Done."
