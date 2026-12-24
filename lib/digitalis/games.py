"""Steam's games on the discrete GPU: `prime-run` in each game's launch options.

Native OpenGL games would otherwise draw on the integrated GPU. widgets/common/steamgpu.py edits
Steam's files, for `digitalis games gpu` and for the session's watch (games_watch).
"""
from __future__ import annotations

import contextlib
import sys
import time

from .base import HOME, REPO, STATE_DIR, Fail, hw, near, usage
from .proc import pids_named
from .state import keep_broken

# ───────────────────────────────────────────────────────────── games on the dGPU
GAMES_FILE = STATE_DIR / "games.json"       # games to leave alone, and those with prime-run added
_games_seen: list = [None]                  # steamgpu.signature at the watch's last look


def steamgpu():
    from common import steamgpu as mod      # base has put widgets/ on sys.path
    return mod


def steam_client_running() -> bool:
    """Return whether Steam's client runs.

    It reads localconfig.vdf at its start and writes all of it when it exits, so an edit meanwhile
    would be lost.
    """
    return any(pids_named("steam", "steam.sh", "steamwebhelper").values())


@contextlib.contextmanager
def games_record():
    """Turn an error on reading or writing the record into a Fail that names the file."""
    try:
        yield
    except OSError as e:
        raise Fail(f"The list of games couldn't be read or saved.\n  {GAMES_FILE}: {e.strerror or e}") from None


def game_named(word: str, found: list):
    """Return the one game that a word means: by ID or whole name, else by a part of the name.

    Raise Fail for none or several. The whole name comes first, or Half-Life would also be
    Half-Life 2.
    """
    hits = ([g for g in found if word == g.appid or word.lower() == g.name.lower()]
            or [g for g in found if word.lower() in g.name.lower()])
    if len(hits) == 1:
        return hits[0]
    raise Fail(f"{word!r} could be any of these: {', '.join(g.name for g in hits)}.\n"
               "  Use the full name, or an ID from digitalis games list." if hits else
               f"No installed game matches {word!r}.{near(word, [g.name for g in found])}\n"
               "  digitalis games list shows what is installed.")


def cmd_games(args: list[str]) -> None:
    """Handle `digitalis games`: list the installed games, or set where they draw."""
    sg = steamgpu()
    roots = sg.steam_roots(HOME)
    dry = "--dry-run" in args
    args = [a for a in args if a != "--dry-run"]
    if args not in ([], ["list"], ["gpu"]) and (args[0] != "gpu" or args[1] not in ("on", "off") or not args[2:]):
        usage("games")
    if not roots:
        if args[:1] == ["gpu"]:
            raise Fail("Steam isn't in any of the usual places, so there are no games to set up.")
        print("Steam isn't in any of the usual places")
        return
    found = [g for g in sg.games(roots) if not g.tool]
    if args in ([], ["list"]):
        with games_record():
            rec = sg.load_record(GAMES_FILE)
        overrides = set().union(*(sg.platform_overrides(r) for r in roots))
        for g in found:
            opts = set()
            for root in roots:
                for _account, path in sg.accounts(root):
                    with contextlib.suppress(OSError, sg.VDFError):
                        lo = sg.read_vdf(path)[1].path("UserLocalConfigStore", "Software", "Valve", "Steam", "apps",
                                                        g.appid, "LaunchOptions")
                        opts.add(lo.value if lo is not None and lo.value is not None else "")
            proton = g.runs_proton(overrides)
            gpu = ("kept off the discrete GPU" if g.appid in rec["off"] else
                   "discrete GPU (prime-run)" if opts and all(sg.has_runner(o) for o in opts) else
                   "discrete GPU (Proton picks it)" if proton else "its default GPU")
            print(f"{g.appid:>8}  {g.name[:34]:<34}  {'Proton' if proton else 'native':<6}  {gpu}")
        return
    if not hw().hybrid_nvidia():
        print("There's nothing to set up here. It's for an NVIDIA card beside a GPU that draws the desktop.")
        return
    pick: set[str] = set()
    for word in args[2:]:
        pick.add(game_named(word, found).appid)
    if not dry and steam_client_running():
        raise Fail("Steam is open, and would write over this when it closes.\n  Quit Steam, then run the same command.")
    runner = sg.runner_word(HOME, REPO)
    if not runner:
        raise Fail(f"Games start through prime-run, and it's missing or can't be run.\n  Digitalis looks for it in two places:\n  ~/.local/bin/prime-run\n  {REPO / 'bin' / 'prime-run'}")
    on = args[1:2] == ["on"]
    if not dry:
        keep_broken(GAMES_FILE)
    with games_record():
        changes = sg.sync(roots, runner, GAMES_FILE, dry_run=dry,
                          turn_on=pick if on else set(), turn_off=pick if not on else set())
    failed = [c for c in changes if c.why.startswith(("not written", "unreadable"))]
    for c in changes:
        if c in failed or not pick or c.appid in pick:
            print(f"{c.account:>10}  {c.name[:34] or 'Launch options':<34}  {c.why}" + (f": {c.after!r}" if c.after is not None else ""))
    if failed:
        raise Fail(f"The launch options of account {', '.join(sorted({c.account for c in failed}))} didn't change.\n"
                   "  They're in Steam's folder, in userdata/ACCOUNT/config/localconfig.vdf.")
    if dry:
        print("Nothing changed: this was a dry run.")


def games_watch() -> None:
    """Bring launch options in line after Steam's files have changed, for the session's watch.

    A round without a change costs a few stats. While Steam runs, this waits for it to exit, because
    Steam then writes the file again.
    """
    sg = steamgpu()
    roots = sg.steam_roots(HOME)
    if not roots:
        return
    sig = sg.signature(roots, GAMES_FILE)
    if sig == _games_seen[0] or steam_client_running():
        return
    # Set this first: if the record can't be read, don't try again until something changes.
    _games_seen[0] = sig
    runner = sg.runner_word(HOME, REPO)
    if runner and hw().hybrid_nvidia():
        keep_broken(GAMES_FILE)
        for c in sg.sync(roots, runner, GAMES_FILE):
            if c.after is not None or c.why.startswith(("not written", "unreadable", "taken out")):
                print(f"{time.strftime('%H:%M:%S')} games: {c.account} {c.name or ''}: {c.why}", file=sys.stderr, flush=True)
        _games_seen[0] = sg.signature(roots, GAMES_FILE)
