#!/usr/bin/env bash
# DIGITALIS · boot and login screens: GRUB theme, Plymouth code rain, GDM login screen. Opt-in
# (install/install.sh --with-boot runs it; the plain install leaves the boot screens stock).
# Run as your user; it asks for your password itself. Safe to re-run: unchanged pieces are left
# alone, and a file of the system's it edits is copied to /var/backups/digitalis/<time>/ first.
#
#   install/boot.sh --dry-run          what it would change; changes nothing and asks for nothing
#   install/boot.sh                    everything (orange / SODIUM)
#   install/boot.sh grub plymouth      just those (any of: grub plymouth login)
#   install/boot.sh --mode current     follow the desktop's mode instead of orange
#   install/boot.sh --size 1920x1080   draw GRUB for this mode (normally the built-in panel's own)
#   install/boot.sh --undo [STEP...]   back to the system's own screens: everything above taken out
#
# What it changes, all of it put back by --undo:
#   plymouth  /usr/share/plymouth/themes/digitalis and the default.plymouth alternative; on a laptop whose
#             panel hangs on an Intel or AMD GPU beside an NVIDIA one, also UseSimpledrm=0 in
#             /etc/plymouth/plymouthd.conf and /etc/dracut.conf.d/90-digitalis-kms.conf. Rebuilds the
#             initramfs of every installed kernel.
#   grub      /boot/grub/themes/digitalis, /etc/grub.d/05_digitalis, /etc/default/grub.d/99-digitalis.cfg
#             (/etc/default/grub itself is not edited); runs update-grub. Only where GRUB boots the
#             machine and the screen's mode is known: the theme is drawn for that mode, pixel for pixel.
#   login     (GDM only) /usr/share/gnome-shell/extensions/digitalis-rain@digitalis (the greeter's rain,
#             stylesheet and pictures), /usr/share/gdm/dconf/95-digitalis and 96-digitalis-rain,
#             /usr/local/share/fonts/digitalis
#
# Undo by hand (what --undo does):
#   plymouth  sudo update-alternatives --remove default.plymouth /usr/share/plymouth/themes/digitalis/digitalis.plymouth
#             sudo rm -r /usr/share/plymouth/themes/digitalis /etc/dracut.conf.d/90-digitalis-kms.conf
#             delete the "# digitalis:" line and the UseSimpledrm=0 under it in /etc/plymouth/plymouthd.conf
#             sudo update-initramfs -u -k all
#   grub      sudo rm -r /etc/default/grub.d/99-digitalis.cfg /etc/grub.d/05_digitalis /boot/grub/themes/digitalis
#             sudo update-grub
#   login     sudo rm -r /usr/share/gdm/dconf/9[56]-digitalis* /usr/share/gnome-shell/extensions/digitalis-rain@digitalis \
#               /usr/local/share/fonts/digitalis && sudo /usr/share/gdm/generate-config
set -euo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
B="$REPO/boot/build"

usage() {
  echo "usage: install/boot.sh [grub] [plymouth] [login] [--mode orange|green|purple|blue|pink|rainbow|current]"
  echo "                       [--size WxH] [--dry-run] [--undo]"
}
steps=() mode=() size="" undo=0 DRY=0
args=("$@")
while (($#)); do
  case "$1" in
    --mode) [[ $# -ge 2 ]] || { echo "boot.sh: --mode needs a value: orange, green, purple, blue, pink, rainbow or current" >&2; exit 2; }
            mode=(--mode "$2"); shift ;;
    --size) [[ $# -ge 2 && "$2" =~ ^[0-9]+x[0-9]+$ ]] || { echo "boot.sh: --size needs WIDTHxHEIGHT, e.g. 1920x1080" >&2; exit 2; }
            size="$2"; shift ;;
    --undo) undo=1 ;;
    --dry-run|-n) DRY=1 ;;
    -h|--help) usage; exit 0 ;;
    grub|plymouth|login) steps+=("$1") ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done
set -- "${args[@]}"
((${#steps[@]})) || steps=(grub plymouth login)
want() { [[ " ${steps[*]} " == *" $1 "* ]]; }

# under sudo, start again as the user (the assets are built as the user, fonts come from ~)
if [[ $EUID -eq 0 && -n "${SUDO_USER:-}" && "${SUDO_USER}" != root ]]; then
  exec sudo -u "$SUDO_USER" -- "$0" "$@"
fi

# DIGITALIS_ROOT=/some/dir: test run into a scratch tree, system tools only echoed.
# DIGITALIS_SYSFS=/some/dir: read the GPUs and screens from a copy of /sys instead (tests).
ROOT="${DIGITALIS_ROOT:-}"
SYS="${DIGITALIS_SYSFS:-/sys}"
# Ask for the password once, up front (not for a dry run). In a terminal, sudo asks; without one (a
# `!` line in Claude Code, a launcher) the whole script runs again through pkexec, whose password
# dialog comes from the session's polkit agent and names this script. Either way it is one prompt,
# and nothing carries on unasked.
if ((!DRY)) && [[ -z "$ROOT" && $EUID -ne 0 ]]; then
  if [[ -t 0 ]]; then
    sudo -v || exit 1
  elif command -v pkexec >/dev/null; then
    exec pkexec "$(readlink -f "$0")" "$@"
  else
    echo "boot.sh needs root: run it in a terminal, e.g. ~/digitalis/install/boot.sh" >&2
    exit 1
  fi
fi
# as root through pkexec (which says who asked in PKEXEC_UID): the assets are still built as you,
# and your fonts come from your home
RUN_AS="" UHOME="$HOME"
if [[ $EUID -eq 0 && -n "${PKEXEC_UID:-}" ]]; then
  RUN_AS="$(id -nu "$PKEXEC_UID")"
  UHOME="$(getent passwd "$PKEXEC_UID" | cut -d: -f6)"
fi
as_user() { if [[ -n "$RUN_AS" ]]; then runuser -u "$RUN_AS" -- env HOME="$UHOME" "$@"; else "$@"; fi; }

# change: a change to the system (only printed in a dry run). sys: a system tool (only printed in a
# test run into DIGITALIS_ROOT, where the files land in the scratch tree but nothing is rebuilt)
change() {
  if ((DRY)); then echo "  would run: $*"
  elif [[ -n "$ROOT" || $EUID -eq 0 ]]; then "$@"
  else sudo "$@"; fi
}
sys() { if [[ -n "$ROOT" ]] && ((!DRY)); then echo "  (test) would run: $*"; else change "$@"; fi; }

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
FONTS="$ROOT/usr/local/share/fonts/digitalis"
STATE="$ROOT/var/lib/digitalis/boot.state"      # what was there before: the splash that was chosen
BKROOT="$ROOT/var/backups/digitalis"
BK="$BKROOT/$(date +%Y%m%d-%H%M%S)"
BK_KEEP=5                                       # runs whose backups are kept

# ─────────────────────────────────────────────────────────────── files
# ours: in a folder of ours, named for us, or a file that says so in its first lines
ours() { [[ "$1" == */digitalis || "$1" == */digitalis/* || "$1" == *digitalis-* ]] || head -c 400 "$1" 2>/dev/null | grep -q DIGITALIS; }
backup() {  # backup PATH: copy a file of the system's (not one of ours) under $BK, keeping its path
  [[ -e "$1" ]] && ! ours "$1" || return 0
  ((DRY)) && { echo "  would save the old ${1#"$ROOT"} in ${BK#"$ROOT"}"; return 0; }
  change install -d "$BK$(dirname "${1#"$ROOT"}")"
  change cp -a "$1" "$BK${1#"$ROOT"}"
  echo "  saved the old ${1#"$ROOT"} in ${BK#"$ROOT"}"
}
prune_backups() {  # keep the newest BK_KEEP runs' backups (the folders sort by their time)
  local ds=("$BKROOT"/*/) i
  [[ -d "${ds[0]}" ]] || return 0
  for ((i = 0; i < ${#ds[@]} - BK_KEEP; i++)); do change rm -rf "${ds[i]%/}"; done
}
put_tree() {  # put_tree SRC DST: make DST hold exactly SRC's files (all ours: no backup); 0 = changed
  if ((DRY)); then echo "  would install ${2#"$ROOT"}"; return 0; fi
  if [[ -d "$2" ]] && diff -rq "$1" "$2" >/dev/null 2>&1; then echo "  ${2#"$ROOT"}: up to date"; return 1; fi
  change rm -rf "$2.new"
  change install -d -m 755 "$2.new"
  change install -m 644 "$1"/* "$2.new/"
  change rm -rf "$2"
  change mv "$2.new" "$2"
  echo "  ${2#"$ROOT"}: installed"
}
put_file() {  # put_file SRC DST [MODE]: 0 = changed
  if cmp -s "$1" "$2" 2>/dev/null; then echo "  ${2#"$ROOT"}: up to date"; return 1; fi
  if ((DRY)); then echo "  would write ${2#"$ROOT"}"; return 0; fi
  backup "$2"
  change install -D -m "${3:-644}" "$1" "$2"
  echo "  ${2#"$ROOT"}: installed"
}
remove() {  # remove PATH...: take out what we installed (a file of the system's is backed up first)
  local p
  for p in "$@"; do
    [[ -e "$p" || -L "$p" ]] || continue
    backup "$p"
    change rm -rf "$p"
    ((DRY)) || echo "  ${p#"$ROOT"}: removed"
  done
}
TMPD="$(mktemp -d)"
trap 'rm -rf "$TMPD"' EXIT
tmpfile() { mktemp -p "$TMPD"; }

# a fact about the system as it was before the first install, kept for --undo (root-owned)
state_get() { [[ -f "$STATE" ]] || return 0; sed -n "s/^$1=//p" "$STATE" | tail -n1; }
state_set() {
  if ((DRY)) || [[ -z "$2" ]]; then return 0; fi
  [[ -n "$(state_get "$1")" ]] && return 0                 # the first one is the one that counts
  local t; t="$(tmpfile)"
  { cat "$STATE" 2>/dev/null || true; echo "$1=$2"; } >"$t"
  change install -D -m 644 "$t" "$STATE"
}

# ─────────────────────────────────────────────────────────────── the machine
# the built-in panel: a connected eDP (or LVDS) connector
panel() {
  local c
  for c in "$SYS"/class/drm/card*-eDP-* "$SYS"/class/drm/card*-LVDS-*; do
    [[ "$(cat "$c/status" 2>/dev/null)" == connected ]] && { echo "$c"; return 0; }
  done
  return 0
}
# the screen GRUB draws on: the panel's preferred mode (the first line of its modes), else the first
# connected screen's; nothing if no screen says (no KMS driver, a headless machine)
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
# The splash used to start twice with a black screen between: Ubuntu starts plymouth on the
# firmware's framebuffer (simpledrm, UseSimpledrm=1) inside the initramfs, which holds no real
# display driver, and about three seconds later i915 loads, takes the screen from simpledrm and
# sets a mode under the running splash. UseSimpledrm=0 is the distribution's own switch for the
# other order: Ubuntu's dracut plymouth module reads it and then packs the machine's KMS driver
# into the initramfs, and plymouth waits for that driver (DeviceTimeout, 8 s, then it takes
# whatever there is) while GRUB's picture, the splash's first frame, stays on screen.
# dracut's "drm" module would pack the NVIDIA driver and 200 MB of its firmware too (the initramfs
# grew from 41 to 236 MB in a test build); 90-digitalis-kms.conf keeps the discrete GPU's drivers
# out, as they are today (55 MB with i915 and its firmware). Only done where it was tested: a
# laptop whose panel hangs on an Intel or AMD GPU beside an NVIDIA one, with dracut building the
# initramfs. Everything else is left as the distribution has it, and a re-run on a machine that no
# longer fits (a MUX switched to the discrete GPU alone) puts the distribution's settings back.
hybrid_panel() {
  { [[ -n "$ROOT" ]] || command -v dracut >/dev/null; } || return 1
  case "$(panel_driver)" in i915|xe|amdgpu) has_nvidia ;; *) return 1 ;; esac
}
has_grub() { [[ -f "$GRUB_CONF" ]] && { [[ -n "$ROOT" ]] || command -v update-grub >/dev/null; }; }
has_plymouth() { [[ -d "$ROOT/usr/share/plymouth/themes" ]] && { [[ -n "$ROOT" ]] || command -v update-alternatives >/dev/null; }; }

# ─────────────────────────────────────────────────────────────── plymouthd.conf
# Only our two lines are ours: the "# digitalis:" note and the UseSimpledrm under it. A setting of
# yours is kept as "#digitalis-was: UseSimpledrm=…" while ours stands, and given back with --undo.
ply_conf_clean() {  # the file without our lines, yours given back
  [[ -e "$PLY_CONF" ]] || return 0
  # a [Daemon] header with nothing under it but our two lines is the one we added: it goes too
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
  local t; t="$(tmpfile)"
  if [[ -n "$1" ]]; then ply_conf_with "$1" >"$t"; else ply_conf_clean >"$t"; fi
  if cmp -s "$t" "$PLY_CONF" 2>/dev/null || { [[ ! -e "$PLY_CONF" && ! -s "$t" ]]; }; then return 1; fi
  if ((DRY)); then
    if [[ -n "$1" ]]; then echo "  would set UseSimpledrm=$1 in ${PLY_CONF#"$ROOT"}"; else echo "  would put UseSimpledrm in ${PLY_CONF#"$ROOT"} back as it was"; fi
    return 0
  fi
  backup "$PLY_CONF"
  change install -D -m 644 "$t" "$PLY_CONF"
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
  echo "  rebuilding the initramfs of every kernel (the splash lives there)"
  sys update-initramfs -u -k all
}
alt_query() { update-alternatives --query default.plymouth 2>/dev/null | sed -n "s/^$1: //p"; }
# whether a splash is one of the alternatives (the list read whole first: `| grep -q` under pipefail
# fails whenever grep stops reading before the writer is done)
alt_has() { local l; l="$(update-alternatives --list default.plymouth 2>/dev/null)" || return 1; grep -Fxq -- "$1" <<<"$l"; }

# ─────────────────────────────────────────────────────────────── /etc/default/grub (older versions)
# Older versions of this script edited /etc/default/grub in place and kept its first state as
# grub.pre-digitalis. Each line they wrote is put back as that copy had it, unless it was changed
# since (then it is yours, and stays); everything else in the file is left alone.
GRUB_OURS=('GRUB_THEME="/boot/grub/themes/digitalis/theme.txt"' 'GRUB_TIMEOUT_STYLE=menu' 'GRUB_TIMEOUT=4'
           'GRUB_GFXMODE="2560x1600,1920x1200,auto"' 'GRUB_GFXPAYLOAD_LINUX=keep')
grub_legacy() {  # 0 = changed (or would)
  local pre="$GRUB_CONF.pre-digitalis" t
  [[ -f "$pre" && -f "$GRUB_CONF" ]] || return 1
  t="$(tmpfile)"
  awk -v ours="$(printf '%s\n' "${GRUB_OURS[@]}")" '
    BEGIN { n = split(ours, o, "\n"); for (i = 1; i <= n; i++) { split(o[i], kv, "="); mine[o[i]] = kv[1] } }
    FNR == NR { if (match($0, /^#?[ \t]*GRUB_[A-Z_]+=/)) { k = substr($0, RSTART, RLENGTH - 1); sub(/^#?[ \t]*/, "", k); was[k, ++cnt[k]] = $0 } next }
    ($0 in mine) { k = mine[$0]; if (++used[k] <= cnt[k]) print was[k, used[k]]; next }
    { print }' "$pre" "$GRUB_CONF" >"$t"
  if ! cmp -s "$t" "$GRUB_CONF"; then
    if ((DRY)); then echo "  would put back the lines older versions changed in /etc/default/grub"
    else
      backup "$GRUB_CONF"
      change install -m 644 "$t" "$GRUB_CONF"
      echo "  /etc/default/grub: the lines older versions changed are back as they were"
    fi
  fi
  ((DRY)) && { echo "  would move ${pre#"$ROOT"} to ${BK#"$ROOT"}"; return 0; }
  change install -d "$BK/etc/default"
  change mv "$pre" "$BK/etc/default/"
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
    echo "» plymouth: back to the system's splash"
    changed=0
    if alt_has "$PLY_THEME"; then
      sys update-alternatives --remove default.plymouth "$PLY_THEME"
      # the splash that was chosen by hand before is chosen again; otherwise the best one left (auto)
      prev="$(state_get plymouth_prev)"
      if [[ "$(state_get plymouth_prev_status)" == manual && -n "$prev" && "$prev" != "$PLY_THEME" ]] && alt_has "$prev"; then
        sys update-alternatives --set default.plymouth "$prev"
      fi
      changed=1
    fi
    ply_kms "" && { ((DRY)) || echo "  ${PLY_CONF#"$ROOT"}: UseSimpledrm as it was"; changed=1; }
    [[ -e "$DRACUT_KMS" || -e "$PLY_DIR" ]] && changed=1
    remove "$DRACUT_KMS" "$PLY_DIR"
    if ((changed)); then initramfs; else echo "  nothing of ours here"; fi
  fi
  if want grub; then
    echo "» grub: back to the system's menu"
    changed=0
    [[ -e "$GRUB_DROPIN" || -e "$GRUB_D" || -e "$GRUB_DIR" ]] && changed=1
    remove "$GRUB_DROPIN" "$GRUB_D" "$GRUB_DIR"
    grub_legacy && changed=1
    if ((changed)) && has_grub; then sys update-grub; elif ((!changed)); then echo "  nothing of ours here"; fi
  fi
  if want login; then
    echo "» login screen: back to the stock one"
    changed=0
    legacy=()
    for f in "$SHELL_THEME/gdm-dark.css" "$SHELL_THEME/gdm-light.css"; do
      [[ -e "$f" ]] && ours "$f" && legacy+=("$f")
    done
    for f in "$GDM_DCONF" "$RAIN_DCONF" "$RAIN_EXT" "$SHELL_THEME/digitalis" "${legacy[@]}"; do [[ -e "$f" ]] && changed=1; done
    remove "$GDM_DCONF" "$RAIN_DCONF" "$RAIN_EXT" "$SHELL_THEME/digitalis" "${legacy[@]}"
    if [[ -e "$FONTS" ]]; then remove "$FONTS"; sys fc-cache -f /usr/local/share/fonts; fi
    if ((changed)) && [[ -x "$ROOT/usr/share/gdm/generate-config" || -n "$ROOT" ]]; then sys /usr/share/gdm/generate-config; fi
    ((changed)) || echo "  nothing of ours here"
  fi
  if want plymouth && want grub && want login; then remove "$STATE"; fi
  prune_backups
  if ((DRY)); then echo "dry run: nothing was changed"; else echo "done (the next boot and login screen are the system's own)"; fi
  exit 0
fi

# ─────────────────────────────────────────────────────────────── build
screen="$(screen_mode)"
if [[ -n "$screen" ]] && { (( ${screen%x*} < 1024 || ${screen#*x} < 640 )); }; then
  echo "» the screen's mode is $screen: too small for the boot screens' layout"; screen=""
fi
dm="$(basename "$(readlink -f "$ROOT/etc/systemd/system/display-manager.service" 2>/dev/null || true)" .service)"
gdm_here() { [[ -n "$ROOT" || "$dm" == gdm* ]]; }
gen=()
want plymouth && has_plymouth && gen+=(plymouth)
want grub && has_grub && [[ -n "$screen" ]] && gen+=(grub)
want login && gdm_here && gen+=(gdm)
if ((DRY)); then
  echo "» would build ${gen[*]:-nothing} (boot/generate.py ${mode[*]:-} ${screen:+--size $screen}) as $(id -un)"
elif ((${#gen[@]})); then
  echo "» building ${gen[*]} ${mode[*]:-(orange)}${screen:+ for $screen}"
  if ! as_user python3 -c 'import numpy, PIL' 2>/dev/null; then
    echo "boot.sh: the art needs Python's numpy and Pillow: sudo apt install python3-numpy python3-pil" >&2
    exit 1
  fi
  as_user python3 "$REPO/boot/generate.py" "${gen[@]}" "${mode[@]}" ${screen:+--size "$screen"}
fi

# ─────────────────────────────────────────────────────────────── plymouth
if want plymouth; then
  echo "» plymouth: code rain boot splash"
  if ! has_plymouth; then
    echo "  plymouth isn't installed: skipped"
  else
    changed=0
    put_tree "$B/plymouth" "$PLY_DIR" && changed=1
    if [[ "$(alt_query Value)" != "$PLY_THEME" ]]; then
      # the splash chosen now, so --undo can choose it again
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
        ((DRY)) || echo "  ${PLY_CONF#"$ROOT"}: UseSimpledrm=0 (the splash waits for the $(panel_driver) driver: no black flash under it)"
        changed=1
      else
        echo "  ${PLY_CONF#"$ROOT"}: up to date"
      fi
    else
      echo "  early display driver: left as the distribution has it (only changed on a laptop whose panel is on an Intel or AMD GPU beside an NVIDIA one, with dracut)"
      # set on a run when the machine was such a laptop: no longer right for it
      if [[ -e "$DRACUT_KMS" ]] || grep -qs '^# digitalis:' "$PLY_CONF"; then
        echo "  the panel's GPU has changed since the last run: UseSimpledrm and the drivers back to the distribution's"
        ply_kms "" || true
        remove "$DRACUT_KMS"
        changed=1
      fi
    fi
    if ((changed)); then initramfs; else echo "  initramfs already has it"; fi
    grep -qsE '^GRUB_CMDLINE_LINUX_DEFAULT=.*splash' "$GRUB_CONF" "$ROOT"/etc/default/grub.d/*.cfg ||
      echo "  note: the kernel command line has no 'splash', so the boot shows text instead"
  fi
fi

# ─────────────────────────────────────────────────────────────── grub
if want grub; then
  echo "» grub: theme"
  if ! has_grub; then
    echo "  GRUB doesn't boot this machine (no /etc/default/grub or update-grub): skipped"
  elif [[ -z "$screen" ]]; then
    echo "  warning: no screen here says its mode (no KMS driver, or nothing connected), and GRUB's theme is" >&2
    echo "  drawn for one exact mode: skipped. install/boot.sh grub --size WIDTHxHEIGHT draws it for that one." >&2
  else
    changed=0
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
      # yours is kept; a hidden menu (0) gets a few seconds, so the menu is seen at all
      [[ "$to" =~ ^-?[0-9]+$ && "$to" != 0 ]] || echo "GRUB_TIMEOUT=4"
      # exactly the mode the picture was drawn for, so it shows 1:1 and the menu lies on its panel
      echo "GRUB_GFXMODE=$screen"
      echo "GRUB_GFXPAYLOAD_LINUX=keep"
    } >"$t"
    put_file "$t" "$GRUB_DROPIN" && changed=1
    if ((changed)); then sys update-grub; else echo "  grub.cfg already uses it"; fi
  fi
fi

# ─────────────────────────────────────────────────────────────── login screen
if want login; then
  if gdm_here; then
    echo "» login screen (GDM): rain backdrop, console-style prompt"
    changed=0
    # the greeter's GNOME Shell extension: the rain, the panel's shadow, the stylesheet and every
    # picture. Shell loads its stylesheet only while the extension runs, and only on the Shell
    # version it lists: a Shell it doesn't know gives the stock login screen, not a broken one.
    put_tree "$B/gdm/rain" "$RAIN_EXT" && changed=1
    put_file "$B/gdm/95-digitalis" "$GDM_DCONF" && changed=1
    put_file "$B/gdm/96-digitalis-rain" "$RAIN_DCONF" && changed=1
    # older versions put the stylesheet into Shell's theme folder, where it loaded on any Shell
    for f in "$SHELL_THEME/gdm-dark.css" "$SHELL_THEME/gdm-light.css"; do
      [[ -e "$f" ]] && ours "$f" && { remove "$f"; changed=1; }
    done
    [[ -e "$SHELL_THEME/digitalis" ]] && { remove "$SHELL_THEME/digitalis"; changed=1; }
    # the greeter runs as the gdm user: it can't see fonts in your home
    fonts_changed=0
    for f in "$UHOME"/.local/share/fonts/digitalis/BarlowSemiCondensed-*.ttf; do
      [[ -e "$f" ]] || continue
      put_file "$f" "$FONTS/$(basename "$f")" >/dev/null && fonts_changed=1
    done
    if ((fonts_changed)); then echo "  Barlow Semi Condensed -> /usr/local/share/fonts"; sys fc-cache -f /usr/local/share/fonts/digitalis; fi
    if ((changed)) && [[ -x "$ROOT/usr/share/gdm/generate-config" || -n "$ROOT" ]]; then
      sys /usr/share/gdm/generate-config     # what gdm.service runs before it starts: compiles the greeter settings
    fi
    echo "  shows the next time the login screen starts (log out, or reboot); your session is untouched"
  else
    echo "» login screen: display manager is '${dm:-none}', not GDM; skipped"
  fi
fi
prune_backups
if ((DRY)); then echo "dry run: nothing was changed"; else echo "done"; fi
