#!/usr/bin/env bash
# DIGITALIS · link configs into place (no sudo). Safe to re-run.
# Anything already at a target that isn't Digitalis's is moved to <name>.pre-digitalis.<time>.
#   install/link.sh --dry-run   list what it would do, install/desktop.sh's part included; change nothing
#   install/link.sh --check     stop with an error if the settings or this folder can't work here
set -euo pipefail
case "${1:-}" in
  ""|--dry-run|--check) ;;
  *) echo "usage: install/link.sh [--dry-run|--check]" >&2; [[ "$1" == -h || "$1" == --help ]] && exit 0; exit 2 ;;
esac
REPO="$(cd "$(dirname "$0")/.." && pwd)"
REPO_REAL="$(cd "$REPO" && pwd -P)"        # (behind a link of yours the two differ; `readlink -f` gives this one)
C="$HOME/.config"
# Hyprland's and Ghostty's configs name ~/.config, while lib/digitalis follows XDG_CONFIG_HOME. With
# the state in another place, the session would start without its colours.
if [[ -n "${XDG_CONFIG_HOME:-}" && "$(readlink -m "$XDG_CONFIG_HOME")" != "$(readlink -m "$C")" ]]; then
  echo "link.sh: XDG_CONFIG_HOME is $XDG_CONFIG_HOME, and Digitalis works only in ~/.config.
  Unset it, then run this again." >&2
  exit 1
fi
# The bar's commands and Hyprland's lines contain this path unquoted.
odd='[^[:alnum:]._/+@-]'
if [[ "$REPO$REPO_REAL" =~ $odd ]]; then
  echo "link.sh: Digitalis can't run from a folder with spaces or symbols in its path: $REPO
  Move it to a plainer one, such as ~/digitalis, and run the installer there." >&2
  exit 1
fi
# A link to dotfiles that aren't checked out yet would stop the installation half-way.
for d in "$C" "$C"/{hypr,systemd,systemd/user,xdg-desktop-portal} "$HOME"/.local{,/bin,/share,/share/applications,/state}; do
  [[ -d "$d" || ! ( -e "$d" || -L "$d" ) ]] && continue
  if [[ -L "$d" ]]; then kind=link what="is a link to $(readlink "$d"), which isn't a folder"; else kind=file what="is a file"; fi
  echo "link.sh: Digitalis needs the folder ${d/#$HOME/\~}, and that $what.
  Put the folder there, or take the $kind away, then run this again. Nothing changed." >&2
  exit 1
done
[[ "${1:-}" == --check ]] && exit 0        # (install/install.sh asks before it starts)
DRY=0
[[ "${1:-}" == --dry-run ]] && DRY=1
h() { if [[ -t 1 ]]; then printf '\033[38;2;255;130;0m» %s\033[0m\n' "$*"; else printf '» %s\n' "$*"; fi; }
short() { printf '%s' "${1/#$HOME/\~}"; }
# On the first run, nothing is rendered yet (uninstall.sh removes that too). GNOME's settings are
# set only then, so a later run leaves the user's changes.
first=1
[[ -e "$C/digitalis/current/env.conf" ]] && first=0

# The folder that this home was linked to before, from the link of the `digitalis` command. If the
# repo was moved, or this is a second clone, the links into the old folder are replaced as well.
was="$(readlink "$HOME/.local/bin/digitalis" || true)"
if [[ "$was" == /*/bin/dg ]]; then was="${was%/bin/dg}"; else was="$REPO"; fi
ours() {  # ours PATH: a link into this repo, or into the folder it was in
  [[ -L "$1" ]] && [[ "$(readlink -f "$1")" == "$REPO_REAL"/* || "$(readlink "$1")" == "$was"/* ]]
}

right=0                                    # links that need nothing done
link() {  # link <repo-relative src> <absolute dest>
  local src="$REPO/$1" dst="$2" aside
  if [[ -L "$dst" && "$(readlink -f "$dst")" == "$(readlink -f "$src")" ]]; then right=$((right + 1)); return; fi
  ((DRY)) || mkdir -p "$(dirname "$dst")"
  # A link to an older layout or an old place of the repo is changed, not backed up.
  if ours "$dst"; then
    if ((DRY)); then echo "  Would point $(short "$dst") at $1 here"; return; fi
    ln -sfn "$src" "$dst"
    echo "  Linked $(short "$dst") to $1"
    return
  fi
  if [[ -e "$dst" || -L "$dst" ]]; then
    aside="$dst.pre-digitalis.$(date +%s)"
    if ((DRY)); then echo "  Would move your $(short "$dst") aside, to $(basename "$dst").pre-digitalis.<time>"
    else
      mv "$dst" "$aside"
      echo "  Moved your $(short "$dst") aside, to $(basename "$aside")"
      [[ "$1" != config/hypr/hyprland.conf ]] || echo "    What you want to keep of it, such as screens and shortcuts, goes in ~/.config/hypr/local.conf"
    fi
  fi
  if ((DRY)); then echo "  Would link $(short "$dst") to $1"; return; fi
  ln -s "$src" "$dst"
  echo "  Linked $(short "$dst") to $1"
}

h "Settings files, linked to the ones in this folder"
# hypridle.conf isn't linked: `digitalis idle apply` writes it from the template at login.
for f in hyprland.conf rules.conf binds.conf hyprlock-safe.conf digitalis.xkb scripts; do
  link "config/hypr/$f" "$C/hypr/$f"
done
link config/hypr/hyprlock-safe.conf "$C/hypr/hyprlock.conf"
# ~/.zshrc is linked only if there is none, or if it is Digitalis's already. Otherwise it stays, and
# can source this one. Personal lines go in ~/.zshrc.local.
if [[ ! -e "$HOME/.zshrc" ]] || ours "$HOME/.zshrc"; then
  link config/zsh/.zshrc "$HOME/.zshrc"
else
  echo "  Your ~/.zshrc stays as it is. For the Digitalis prompt and colours, add this line to it:
    source \"$REPO/config/zsh/.zshrc\""
fi
login_shell="$(getent passwd "$(id -u)" | cut -d: -f7)"
if [[ "$login_shell" != */zsh ]]; then
  echo "  Your login shell stays $(basename "$login_shell"). The Digitalis prompt is made for zsh: chsh -s /usr/bin/zsh switches to it."
fi
link config/gamemode/gamemode.ini "$C/gamemode.ini"
link config/xdg-desktop-portal/hyprland-portals.conf "$C/xdg-desktop-portal/hyprland-portals.conf"
# GNOME's portal backend answers for the accent colour. This lets it start outside GNOME.
link config/systemd/xdg-desktop-portal-gnome.service "$C/systemd/user/xdg-desktop-portal-gnome.service"
((DRY)) || systemctl --user daemon-reload 2>/dev/null || true
# A plain copy identical to bin/prime-run is what uninstall.sh left for Steam's games, so replace
# it.
runner="$HOME/.local/bin/prime-run"
if [[ ! -L "$runner" ]] && cmp -s "$REPO/bin/prime-run" "$runner"; then
  if ((DRY)); then echo "  Would link $(short "$runner") to bin/prime-run"; else rm -- "$runner"; link bin/prime-run "$runner"; fi
else link bin/prime-run "$runner"; fi
link config/bash/digitalis "$HOME/.local/share/bash-completion/completions/digitalis"
# bin/dg runs bin/digitalis from its bytecode cache, which halves the start-up time. This link comes
# last: until it changes, a run that was interrupted still finds the old folder (`was` above).
link bin/dg "$HOME/.local/bin/digitalis"
((right)) && echo "  $right link$( ((right == 1)) && echo " is" || echo "s are") already right"

# In a dry run, plan lists what the rest of this script would do.
plan() {
  local hook
  [[ -e "$C/hypr/local.conf" || -L "$C/hypr/local.conf" ]] || echo "  Would write ~/.config/hypr/local.conf, empty: it's for your own settings"
  if [[ -L "$C/hypr/plugins.conf" && ! -e "$C/hypr/plugins.conf" ]]; then
    echo "  Would move your ~/.config/hypr/plugins.conf aside, a link that leads nowhere"
  fi
  [[ -e "$C/hypr/plugins.conf" ]] || echo "  Would write ~/.config/hypr/plugins.conf, empty until install/plugins.sh adds title bars"
  # The hook's path is stale after the repo moves: see claude_hook in lib/digitalis/claude.py.
  if hook="$(grep -oPsm1 '"\K/[^"]*(?=/claude-statusline")' "$HOME/.claude/settings.json")" && [[ ! -e "$hook/claude-statusline" ]] &&
     grep -qsE '"claude_usage": *true' "$C/digitalis/state.json"; then
    echo "  Would point the Claude Code status line in ~/.claude/settings.json at this folder"
  fi
  h "Settings shared with GNOME"
  if ((first)); then
    echo "  Would set the dark style, theme, icons, pointer, fonts, font rendering and accent colour"
  else
    echo "  Would bring the theme, icons, pointer and accent colour to the mode you use. A font or theme you chose yourself stays."
  fi
  echo "  Would leave only the close button in apps' own title bars, and none while Digitalis draws them, unless you set another layout"
  echo "  Would have btop and Text Editor use the Digitalis colours, unless you picked others there"
  h "Settings files, written in Digitalis's colours"
  echo "  Would make a pointer in ~/.icons, and GTK themes and folder icons in ~/.local/share, where they're missing"
  echo "  Would link the graphics cards by name in ~/.config/hypr/cards"
  echo "  Would write what only the desktop reads in ~/.config/digitalis/current and ~/.cache/digitalis"
  /usr/bin/python3 -B - "$REPO/templates/manifest.toml" <<'PY'
import sys, tomllib
from pathlib import Path
others = []
for t in tomllib.load(open(sys.argv[1], "rb"))["t"]:
    if not t["out"].startswith("@current"):
        others.append(t["out"])
print(f"  Would write {len(others)} files where other programs look for theirs:")
for out in others:
    p, new = Path(out).expanduser(), ""
    try:                                 # (as backup_once in lib/digitalis/base.py)
        yours = not str(p.resolve()).startswith(str(Path.home() / ".config/digitalis")) if p.is_symlink() else \
            p.is_file() and "DIGITALIS" not in p.read_text(errors="ignore")[:400]
    except OSError:
        yours = False
    if yours:
        kept = p.with_name(p.name + ".pre-digitalis")
        new = f"   over yours, {'kept earlier' if kept.exists() or kept.is_symlink() else 'kept'} as {kept.name}"
    print(f"    {out}{new}")
PY
  "$REPO/install/desktop.sh" --dry-run
}
if ((DRY)); then plan; exit 0; fi

# For each machine, not tracked by Git. `digitalis render` makes ~/.config/hypr/cards/{igpu,dgpu}
# for AQ_DRM_DEVICES from this machine's GPUs (widgets/common/hw.py). A broken link of the user's
# stays, and nothing is written through it.
[[ -e "$C/hypr/local.conf" || -L "$C/hypr/local.conf" ]] || printf '# personal overrides (untracked), sourced last\n' > "$C/hypr/local.conf"
if [[ -L "$C/hypr/plugins.conf" && ! -e "$C/hypr/plugins.conf" ]]; then      # (Hyprland complains of it at every start)
  mv "$C/hypr/plugins.conf" "$C/hypr/plugins.conf.pre-digitalis.$(date +%s)"
fi
[[ -e "$C/hypr/plugins.conf" ]] || printf '# written by install/plugins.sh\n' > "$C/hypr/plugins.conf"

# The mode's cursor: Bibata recoloured, in ~/.icons/Digitalis-Cursor. If that fails, use Bibata.
DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" cursor >/dev/null || true
cursor=Bibata-Modern-Classic
[[ -e "$HOME/.icons/Digitalis-Cursor/cursors/left_ptr" ]] && cursor=Digitalis-Cursor

h "Settings shared with GNOME"
# The fonts from the palette (palette/spec.toml [fonts]), as "ui|mono|size".
IFS='|' read -r ui mono size < <(/usr/bin/python3 - "$REPO/palette/digitalis.toml" <<'PY' 2>/dev/null || echo 'Inter|JetBrainsMono Nerd Font|11'
import sys, tomllib
f = tomllib.load(open(sys.argv[1], "rb"))["fonts"]
print(f"{f['ui']}|{f['mono']}|{f['size']}")
PY
)
# Only on the first run. After it, `digitalis apply`, mode switches and logins keep the fonts and
# themes up to date, but only if the value is GNOME's default or an earlier one from Digitalis.
if ((first)) && command -v gsettings >/dev/null; then
  iface=org.gnome.desktop.interface
  gsettings set $iface color-scheme prefer-dark || true
  # Papirus-Dark, unless a Digitalis icon theme is chosen already. `digitalis apply` below replaces
  # Papirus-Dark with the mode's theme.
  [[ "$(gsettings get $iface icon-theme)" == "'Digitalis-Papirus-"* ]] || gsettings set $iface icon-theme Papirus-Dark || true
  gsettings set $iface cursor-theme "$cursor" || true
  gsettings set $iface font-name "$ui $size" || true
  gsettings set $iface monospace-font-name "$mono $size" || true
  echo "  Setting the dark style, theme, icons, pointer, fonts and accent colour…"
else echo "  Bringing the theme, icons, pointer and accent colour to the mode you use…"; fi
# The mode's GTK theme, icon theme and btop theme. A mode switch and every login do this too.
DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" apply || true
h "Settings files, written in Digitalis's colours"
# Render after the settings, because the check for a first run looks for its files. Also after the
# cursor and the icon theme, because the templates name them.
DIGITALIS_REPO="$REPO" "$REPO/bin/digitalis" render
# Launcher entries, GNOME's default apps, bookmarks in Files.
"$REPO/install/desktop.sh"
[[ -n "${DIGITALIS_STEP:-}" ]] || echo "Done."
