#!/usr/bin/env bash
# DIGITALIS · user fonts (no sudo) -> ~/.local/share/fonts/digitalis. --dry-run: only says which are missing
#   JetBrainsMono Nerd Font   terminals, code, icons
#   Symbols Nerd Font         icons that take their own width (the bar)
#   Barlow Semi Condensed     display: clocks, labels, small caps (a DIN-like grotesk)
# Inter, for the interface's text, comes from apt: fonts-inter.
#
# Every download is pinned (a Nerd Fonts release, a google/fonts commit) and checked against the
# SHA-256 below. The bar's icon sizes (widgets/common/tabs.py) were measured on these exact files, and
# another release could misalign them. Installed fonts are left alone, wherever they came from. If a
# download fails, the script reports it and goes on, and the desktop uses other fonts until the next
# run.
set -euo pipefail
case "${1:-}" in
  ""|--dry-run) ;;
  *) echo "usage: install/fonts.sh [--dry-run]" >&2; [[ "$1" == -h || "$1" == --help ]] && exit 0; exit 2 ;;
esac
NF_TAG=v3.5.1
NF_URL="https://github.com/ryanoasis/nerd-fonts/releases/download/$NF_TAG"
GF_COMMIT=a04e6ec99c9aed70c07bcefd8ef4de8b17673cdc
GF_URL="https://raw.githubusercontent.com/google/fonts/$GF_COMMIT/ofl/barlowsemicondensed"
declare -A SHA=(
  [JetBrainsMono.tar.xz]=04d5e8f903693f9dd13e16f867e994834e681eb3c72c0d337a770dcda09010cf
  [NerdFontsSymbolsOnly.tar.xz]=01172f37db8543edb102e5cb5c64101c9f4686630804d49b419aa07b23a69996
  [BarlowSemiCondensed-Light.ttf]=cc4a1ad3d68ec017a79b098228e76c722ed92e5e791978467c76437186f22a03
  [BarlowSemiCondensed-Regular.ttf]=e8c7242f612b13d026e18a94b63b0fd079e91a3faf009d1b6981dbb5f16d1153
  [BarlowSemiCondensed-Medium.ttf]=4998b693a190b76f2b11315844345a8546c1e2e6a320905507a9eed04edf8b48
  [BarlowSemiCondensed-SemiBold.ttf]=bd299f4bc5b44d30be8d42e9bad3a5df7d66af1cd55d0ed72a8b8916360a1424
  [BarlowSemiCondensed-Bold.ttf]=5bd6757e459a110da81b44532f0f43058e2dab2401688abca84f2fdbde193cbb
)
if [[ "${1:-}" == --dry-run ]]; then
  missing=()
  for f in "JetBrainsMono Nerd Font" "Symbols Nerd Font" "Barlow Semi Condensed"; do fc-list -q "$f" 2>/dev/null || missing+=("$f"); done
  if ((${#missing[@]})); then printf '  Would download %s to ~/.local/share/fonts/digitalis\n' "${missing[@]}"; else echo "  All three are installed"; fi
  exit 0
fi
# An uninstall in this session may have left them to go at its end: now, then, and not after this.
systemctl --user stop digitalis-fonts.service 2>/dev/null || true
dest="${XDG_DATA_HOME:-$HOME/.local/share}/fonts/digitalis"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$dest"
failed=()

# Whether a font of that family is installed. `fc-list | grep -q` would always fail with pipefail:
# grep stops at the first match, and SIGPIPE ends fc-list.
have() { fc-list -q "$1"; }

place() {  # place FILE...: into $dest, each one whole or not at all (a cut-off font would count as installed)
  local f
  for f; do cp "$f" "$dest/.part" && mv -f "$dest/.part" "$dest/$(basename "$f")" || { rm -f "$dest/.part"; return 1; }; done
}

fetch() {  # fetch URL FILE: download into $work and check it against SHA; 0 = good
  local name; name="$(basename "$2")"
  if ! curl -fsL --retry 2 --connect-timeout 10 --speed-limit 1000 --speed-time 20 -o "$2" "$1"; then
    echo "fonts.sh: $name didn't download." >&2
    return 1
  fi
  if ! printf '%s  %s\n' "${SHA[$name]}" "$2" | sha256sum -c --quiet - >/dev/null 2>&1; then
    echo "fonts.sh: $name isn't the file it should be (its checksum differs), so it isn't used." >&2
    return 1
  fi
}

if ! have "JetBrainsMono Nerd Font"; then
  echo "  Downloading JetBrainsMono Nerd Font $NF_TAG…"
  mkdir -p "$work/jbm"
  if fetch "$NF_URL/JetBrainsMono.tar.xz" "$work/jbm/JetBrainsMono.tar.xz" &&
     tar -xJf "$work/jbm/JetBrainsMono.tar.xz" -C "$work/jbm" &&
     place "$work"/jbm/JetBrainsMonoNerdFont-*.ttf; then :
  else
    failed+=("JetBrainsMono Nerd Font")
  fi
fi

# JetBrainsMono Nerd Font draws its icons up to 6 px wider than the space they take, so they run
# into what follows. The bar's workspace tabs use this font instead.
if ! have "Symbols Nerd Font"; then
  echo "  Downloading Symbols Nerd Font $NF_TAG…"
  mkdir -p "$work/sym"
  if fetch "$NF_URL/NerdFontsSymbolsOnly.tar.xz" "$work/sym/NerdFontsSymbolsOnly.tar.xz" &&
     tar -xJf "$work/sym/NerdFontsSymbolsOnly.tar.xz" -C "$work/sym" &&
     place "$work/sym/SymbolsNerdFont-Regular.ttf"; then :
  else
    failed+=("Symbols Nerd Font")
  fi
fi

if ! have "Barlow Semi Condensed"; then
  echo "  Downloading Barlow Semi Condensed…"
  mkdir -p "$work/barlow"
  ok=1
  for w in Light Regular Medium SemiBold Bold; do
    fetch "$GF_URL/BarlowSemiCondensed-$w.ttf" "$work/barlow/BarlowSemiCondensed-$w.ttf" || { ok=0; break; }
  done
  # All five weights or none: the boot art and the bar ask for each by name.
  if ((ok)) && place "$work"/barlow/*.ttf; then :; else failed+=("Barlow Semi Condensed"); fi
fi

fc-cache -f "$dest" >/dev/null
if ((${#failed[@]})); then
  list="$(printf '%s, ' "${failed[@]}")"
  echo "fonts.sh: Not installed: ${list%, }.
  Going on: other fonts stand in for them." >&2
  exit 1
fi
echo "  JetBrainsMono Nerd Font, Symbols Nerd Font and Barlow Semi Condensed are installed"
