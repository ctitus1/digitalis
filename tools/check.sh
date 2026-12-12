#!/usr/bin/env bash
# DIGITALIS · the checks, run here before a commit (there is no CI service): lint, compile, shell
# lint, the palette's contrast checks, and that Hyprland accepts the installed config. A tool that
# isn't installed is skipped with a note (ruff: `pipx install ruff`; shellcheck: apt).
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
fail=0
step() { printf '\033[1m» %s\033[0m\n' "$1"; }
bad()  { echo "  FAILED"; fail=1; }

step "ruff (settings in pyproject.toml)"
if command -v ruff >/dev/null; then ruff check . || bad
else echo "  skipped: no ruff"; fi

step "Python compiles"
{ printf '%s\0' bin/digitalis bin/claude-statusline; git ls-files -z '*.py'; } | xargs -0 python3 -m py_compile || bad

step "shellcheck"
if command -v shellcheck >/dev/null; then
  shellcheck -S warning install/*.sh config/hypr/scripts/*.sh bin/prime-run tools/check.sh || bad
else echo "  skipped: no shellcheck"; fi

step "palette: contrast checks, and the committed palette matches spec.toml"
python3 palette/build.py >/dev/null && git diff --exit-code --stat palette/digitalis.toml || bad

step "Hyprland accepts the installed config"
# (the installed one: Hyprland expands ~ in `source` from the account, so a render elsewhere can't
# be checked on its own. --verify-config loads no plugins, so the title bars' options are unknown to
# it: those lines are expected, anything else is an error)
conf="$HOME/.config/hypr/hyprland.conf"
if command -v Hyprland >/dev/null && [[ -e $conf ]]; then
  errs=$(Hyprland --verify-config -c "$conf" 2>/dev/null | grep '^Config error' | grep -vE 'hyprbars|hyprexpo')
  if [[ -n $errs ]]; then printf '%s\n' "$errs"; bad; else echo "  config ok (plugin options aside)"; fi
else echo "  skipped: no Hyprland or no installed config"; fi

(( fail )) && { echo "some checks failed"; exit 1; }
echo "all checks passed"
