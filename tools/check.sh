#!/usr/bin/env bash
# DIGITALIS · the checks, run here before a commit (there is no CI service): lint, compile, shell
# lint, the palette's contrast checks, and that Hyprland accepts the installed config. A tool that
# isn't installed is skipped with a note (ruff: `pipx install ruff`; shellcheck: apt).
#
#   tools/check.sh                 all of it, as before a merge
#   tools/check.sh AREA|FILE...    lint, the docs and those tests only: `quick`, `surfaces`, tests/core/test_state.py
set -uo pipefail
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO" || exit 1
tests=()
for a in "${@:-*}"; do
  found=$(compgen -G "tests/$a/test_*.py" || compgen -G "${a%.py}.py") || { echo "no tests for $a. Areas: $(cd tests && echo *)"; exit 2; }
  mapfile -t -O "${#tests[@]}" tests <<< "$found"
done
fail=0
step() { printf '\033[1m» %s\033[0m\n' "$1"; }
bad()  { echo "  FAILED"; fail=1; }

step "ruff (settings in pyproject.toml)"
if command -v ruff >/dev/null; then ruff check . tools/dev || bad
else echo "  skipped: no ruff"; fi

step "comments: no file has more to mend than before (tools/comments.py FILE lists it, --lower keeps a gain)"
python3 tools/comments.py --ratchet || bad

step "Python compiles"
{ printf '%s\0' bin/digitalis bin/claude-statusline tools/dev; git ls-files -z '*.py'; } | xargs -0 python3 -m py_compile || bad

step "shellcheck"
if command -v shellcheck >/dev/null; then
  shellcheck -S warning install/*.sh config/hypr/scripts/*.sh bin/prime-run tools/check.sh || bad
else echo "  skipped: no shellcheck"; fi

step "the docs say what the code does (python3 tools/docs write fills them)"
python3 tools/docs check || bad

if (( ! $# )); then
step "palette: contrast checks, and the committed palette matches spec.toml"
python3 palette/build.py >/dev/null && git diff --exit-code --stat palette/digitalis.toml || bad

step "Hyprland accepts the installed config"
# This checks the installed config, because Hyprland expands ~ in `source` from the account and a
# render elsewhere can't be checked alone. --verify-config loads no plugins, so errors about the
# title bars' options are expected.
conf="$HOME/.config/hypr/hyprland.conf"
if command -v Hyprland >/dev/null && [[ -e $conf ]]; then
  errs=$(Hyprland --verify-config -c "$conf" 2>/dev/null | grep '^Config error' | grep -vE 'hyprbars|hyprexpo')
  if [[ -n $errs ]]; then printf '%s\n' "$errs"; bad; else echo "  config ok (plugin options aside)"; fi
else echo "  skipped: no Hyprland or no installed config"; fi

step "wallpaper shaders compile (every look, pass and transition, GL and GLES)"
# Without a Wayland display or GL, it says so and exits 0. It starts itself again with the
# wallpaper's pins for the Intel GPU.
python3 widgets/wall/wall.py --compile-looks || bad
fi

step "tests (tests/*/test_*.py)"
# Each is a plain script that exits 0 for a pass and touches nothing of the machine's, only made-up
# folders and copies. A new one is found by its name. Several run at once, so a test must not share a
# fixed path, port or socket. Without numpy, the wallpaper's are skipped.
# None reaches the desktop's session bus, or a wallpaper that is broken on purpose shows a real
# notification. A test that needs a bus starts its own.
export DBUS_SESSION_BUS_ADDRESS=unix:path=/nonexistent/digitalis-tests
run_test() {
  local out rc
  out=$(timeout 180 python3 "$1" 2>&1); rc=$?
  (( rc )) || return 0
  (( rc != 124 )) || out+=$'\nnot done after 180 s'
  printf '  %s failed:\n%s\n' "$1" "$(printf '%s\n' "$out" | tail -n 15)"
  [[ -z ${AGAIN:-} ]] || printf '%s\0' "$1" >> "$AGAIN"
  return 1
}
export -f run_test
if ! python3 -c "import numpy" 2>/dev/null; then
  echo "  the wallpaper's skipped: no numpy"
  mapfile -t tests < <(printf '%s\n' "${tests[@]}" | grep -v '^tests/wall')
fi
run_all() { xargs -0 -P "$1" -I{} bash -c 'run_test "$1"' _ {}; }
printf '%s\0' "${tests[@]}" | { grep -zv '^tests/session/' || true; } | run_all "$(( $(nproc) / 4 + 1 ))" || bad
# Last, and fewer at once. Each starts a whole desktop and types at a person's pace, to a tenth of a
# second. So one that fails beside others runs once more, alone, and the output says so.
again=$(mktemp)
printf '%s\0' "${tests[@]}" | grep -z '^tests/session/' | AGAIN=$again run_all 3 || {
  while IFS= read -r -d '' t; do
    echo "  $t: again, alone"
    AGAIN='' run_test "$t" && echo "  $t: passes alone" || bad
  done < "$again"
}
rm -f "$again"
echo "  ${#tests[@]} files"

(( fail )) && { echo "some checks failed"; exit 1; }
echo "all checks passed"
