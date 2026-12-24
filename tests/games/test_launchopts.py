"""Steam games on the NVIDIA GPU: widgets/common/steamgpu.py and lib/digitalis/games.py.

prime-run goes once into each game's launch options, before %command%, and options that are there
stay. Every other byte of Steam's localconfig.vdf stays as it was. A game taken off stays off. The
session's watch adds a new game once Steam is closed, never while it runs.

All this happens in a made-up Steam folder and on copies of this machine's account files, if it has
Steam. Steam's own files are only read. No game, no Steam and no GPU is used.
"""
from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "widgets"))
from common import steamgpu as sg  # noqa: E402

R = "/opt/x/prime-run"           # the runner word the tests write

# A localconfig.vdf in Steam's own layout: tabs, escapes, and a key in capitals ("Apps", which some
# files have). One app has options, one has a block without options, and there are other sections.
LOCALCONFIG = '''"UserLocalConfigStore"
{
\t"Broadcast"
\t{
\t\t"Permissions"\t\t"1"
\t}
\t"Software"
\t{
\t\t"Valve"
\t\t{
\t\t\t"Steam"
\t\t\t{
\t\t\t\t"Apps"
\t\t\t\t{
\t\t\t\t\t"100"
\t\t\t\t\t{
\t\t\t\t\t\t"LastPlayed"\t\t"1737424788"
\t\t\t\t\t\t"LaunchOptions"\t\t"PROTON_LOG=1 %command% -name \\"a b\\""
\t\t\t\t\t\t"cloud"
\t\t\t\t\t\t{
\t\t\t\t\t\t\t"last_sync_state"\t\t"synchronized"
\t\t\t\t\t\t}
\t\t\t\t\t}
\t\t\t\t\t"200"
\t\t\t\t\t{
\t\t\t\t\t\t"Playtime"\t\t"1983"
\t\t\t\t\t}
\t\t\t\t}
\t\t\t\t"LastPlayedTimesSyncTime"\t\t"1797547183"
\t\t\t}
\t\t}
\t}
\t"WebStorage"
\t{
\t\t"Voice"\t\t"{\\"inputGain\\":1,\\"path\\":\\"C:\\\\\\\\x\\"}"
\t}
}
'''


def test_options() -> None:
    cases = [("", f"{R} %command%"),
             ("%command%", f"{R} %command%"),
             ("PROTON_LOG=1 %command%", f"PROTON_LOG=1 {R} %command%"),
             ("gamemoderun %command% -x", f"gamemoderun {R} %command% -x"),
             ("-novid -high", f"{R} %command% -novid -high"),
             ("prime-run %command%", "prime-run %command%"),                      # once, never twice
             ("prime-run gamemoderun %command%", "prime-run gamemoderun %command%"),
             ("/home/u/.local/bin/prime-run %command%", "/home/u/.local/bin/prime-run %command%"),
             ("'/a b/prime-run' %command%", "'/a b/prime-run' %command%"),
             ("my-prime-run %command%", f"my-prime-run {R} %command%")]               # another program
    for before, after in cases:
        got = sg.add_runner(before, R)
        assert got == after, (before, got, after)
        assert sg.add_runner(got, R) == got                                              # idempotent
        assert sg.has_runner(got)
        back = sg.drop_runner(got)
        assert not sg.has_runner(back) or before.startswith("my-"), (got, back)
        if not sg.has_runner(before):                # what was there comes back (with the %command% it implied)
            words = before.split() if "%command%" in before or not before.strip() else ["%command%", *before.split()]
            assert back.split() == ([] if words == ["%command%"] else words), (before, back)
    assert not sg.has_runner("nvidia-prime-runner %command%")


def test_parse_roundtrip() -> None:
    tree = sg.parse(LOCALCONFIG)
    app = tree.path("userlocalconfigstore", "software", "valve", "steam", "apps", "100")
    assert app.get("launchoptions").value == 'PROTON_LOG=1 %command% -name "a b"'
    assert tree.path("UserLocalConfigStore", "WebStorage", "Voice").value == '{"inputGain":1,"path":"C:\\\\x"}'
    assert sg.escape(sg.unescape('a\\"b\\\\c')) == 'a\\"b\\\\c'
    for bad in ('"a"\n{\n', '"a"\n}\n', '"a" "b" "c"\n'):
        try:
            sg.parse(bad)
        except sg.VDFError:
            continue
        raise AssertionError(f"parsed {bad!r}")


def test_edit_in_place() -> None:
    want = {"100": sg.add_runner('PROTON_LOG=1 %command% -name "a b"', R),
            "200": sg.add_runner("", R), "300": sg.add_runner("", R)}
    out = sg.set_launch_options(LOCALCONFIG, want)
    a, b = LOCALCONFIG.splitlines(), out.splitlines()
    # line 100's value changed in place; 200 gained one line; 300 is a new block at the end of Apps
    changed = [(x, y) for x, y in zip(a, b) if x != y]
    assert changed[0] == ('\t\t\t\t\t\t"LaunchOptions"\t\t"PROTON_LOG=1 %command% -name \\"a b\\""',
                          f'\t\t\t\t\t\t"LaunchOptions"\t\t"PROTON_LOG=1 {R} %command% -name \\"a b\\""'), changed[0]
    assert f'\t\t\t\t\t\t"Playtime"\t\t"1983"\n\t\t\t\t\t\t"LaunchOptions"\t\t"{R} %command%"\n\t\t\t\t\t}}' in out
    assert (f'\t\t\t\t\t}}\n\t\t\t\t\t"300"\n\t\t\t\t\t{{\n\t\t\t\t\t\t"LaunchOptions"\t\t"{R} %command%"\n'
            '\t\t\t\t\t}\n\t\t\t\t}\n\t\t\t\t"LastPlayedTimesSyncTime"') in out
    assert len(b) == len(a) + 5
    tree = sg.parse(out)
    for appid, v in want.items():
        assert tree.path("UserLocalConfigStore", "Software", "Valve", "Steam", "Apps", appid, "LaunchOptions").value == v
    assert sg.set_launch_options(out, want) == out                                      # nothing more to do
    # a brace that shares its line with a value still gets a well-formed line
    squashed = LOCALCONFIG.replace('"1983"\n\t\t\t\t\t}', '"1983" }')
    out2 = sg.parse(sg.set_launch_options(squashed, {"200": "x %command%"}))
    assert out2.path("UserLocalConfigStore", "Software", "Valve", "Steam", "apps", "200", "LaunchOptions").value == "x %command%"
    try:
        sg.set_launch_options('"UserLocalConfigStore"\n{\n}\n', {"1": "x"})
    except sg.VDFError:
        pass
    else:
        raise AssertionError("wrote into a file with no apps section")


def fake_steam(root: Path, accounts=("111", "222"), games=(("100", "Native GL"), ("200", "Proton Game"))) -> Path:
    """Make a Steam installation: a library with games and tools, and account files."""
    sa = root / "steamapps"
    (sa / "common").mkdir(parents=True)
    (sa / "libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n\t"0"\n\t{{\n\t\t"path"\t\t"{root}"\n\t}}\n}}\n')
    for appid, name in (*games, ("1493710", "Proton Experimental"), ("228980", "Steamworks Common Redistributables")):
        add_game(root, appid, name)
    (sa / "common" / "Proton Experimental" / "toolmanifest.vdf").write_text('"manifest"\n{\n}\n')
    for acc in accounts:
        cfg = root / "userdata" / acc / "config"
        cfg.mkdir(parents=True)
        (cfg / "localconfig.vdf").write_text(LOCALCONFIG)
    (root / "userdata" / "0").mkdir()                    # Steam's anonymous placeholder: skipped
    return root


def add_game(root: Path, appid: str, name: str) -> None:
    sa = root / "steamapps"
    (sa / "common" / name).mkdir(parents=True, exist_ok=True)
    (sa / f"appmanifest_{appid}.acf").write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"installdir"\t\t"{name}"\n}}\n')


def opts(root: Path, acc: str, appid: str) -> str | None:
    lo = sg.read_vdf(root / "userdata" / acc / "config" / "localconfig.vdf")[1].path(
        "UserLocalConfigStore", "Software", "Valve", "Steam", "apps", appid, "LaunchOptions")
    return lo.value if lo is not None else None


def test_sync() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="dg-games-test-"))
    try:
        root = fake_steam(tmp / "steam")
        rec = tmp / "state" / "games.json"
        assert [g.appid for g in sg.games([root]) if not g.tool] == ["100", "200"]
        lc = root / "userdata" / "111" / "config" / "localconfig.vdf"
        os.chmod(lc, 0o600)
        ch = sg.sync([root], R, rec, dry_run=True)
        assert all(c.why == "prime-run added" for c in ch) and len(ch) == 4
        assert lc.read_text() == LOCALCONFIG and not rec.exists()                    # a dry run writes nothing
        sg.sync([root], R, rec)
        for acc in ("111", "222"):
            assert opts(root, acc, "100") == f'PROTON_LOG=1 {R} %command% -name "a b"'
            assert opts(root, acc, "200") == f"{R} %command%"
            assert opts(root, acc, "1493710") is None                                # a tool: left alone
        assert (lc.stat().st_mode & 0o777) == 0o600                                    # the mode kept
        assert lc.with_name("localconfig.vdf.pre-digitalis").read_text() == LOCALCONFIG
        # a second run changes nothing, not even the file's time
        before = {p: p.stat().st_mtime_ns for p in root.glob("userdata/*/config/localconfig.vdf")}
        assert all(c.after is None for c in sg.sync([root], R, rec))
        assert before == {p: p.stat().st_mtime_ns for p in root.glob("userdata/*/config/localconfig.vdf")}
        # taken out in Steam (account 111): kept off for good, the other account's left as it is
        text = lc.read_text().replace(f'"{R} %command%"', '""')
        lc.write_text(text)
        ch = sg.sync([root], R, rec)
        assert [c.why for c in ch if c.appid == "200"] == ["taken out in Steam: kept off", "kept off"], ch
        assert opts(root, "111", "200") == "" and opts(root, "222", "200") == f"{R} %command%"
        assert sg.load_record(rec)["off"] == ["200"]
        # on again: added back; off: taken out of every account
        sg.sync([root], R, rec, turn_on={"200"})
        assert opts(root, "111", "200") == f"{R} %command%" and sg.load_record(rec)["off"] == []
        sg.sync([root], R, rec, turn_off={"100"})
        assert opts(root, "222", "100") == 'PROTON_LOG=1 %command% -name "a b"'
        assert sg.load_record(rec)["off"] == ["100"]
        sg.sync([root], R, rec, turn_on={"100"})
        assert opts(root, "222", "100") == f'PROTON_LOG=1 {R} %command% -name "a b"'
        # a game installed later: its manifest changes the signature, and it gets a block of its own
        sig = sg.signature([root], rec)
        add_game(root, "999", "New Game")
        assert sg.signature([root], rec) != sig
        sg.sync([root], R, rec)
        assert opts(root, "111", "999") == opts(root, "222", "999") == f"{R} %command%"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_watch() -> None:
    """The session's watch (games_watch in lib/digitalis/games.py) on a made-up home.

    It does nothing while Steam runs, adds the options once it is closed, adds a new game on the
    next round, and does nothing if nothing changed.
    """
    sys.path.insert(0, str(REPO / "tests" / "wall"))
    from _sandbox import digitalis, sandbox
    tmp = sandbox()
    dg = digitalis()
    home = tmp / "home"
    root = fake_steam(home / ".steam" / "debian-installation")
    (home / ".steam" / "root").symlink_to(root)
    runner = home / ".local" / "bin" / "prime-run"
    runner.parent.mkdir(parents=True)
    runner.symlink_to(REPO / "bin" / "prime-run")
    dg.HOME, dg.GAMES_FILE = home, tmp / "conf" / "digitalis" / "games.json"
    dg.hw = lambda: type("hw", (), {"hybrid_nvidia": staticmethod(lambda: True)})
    running = [True]
    dg.steam_client_running = lambda: running[0]
    dg.games_watch()
    assert opts(root, "111", "200") is None                                          # Steam is up: untouched
    running[0] = False
    dg.games_watch()
    assert opts(root, "111", "200") == f"{runner} %command%"
    add_game(root, "999", "New Game")
    running[0] = True                                                                 # installed while Steam runs
    dg.games_watch()
    assert opts(root, "222", "999") is None
    running[0] = False
    dg.games_watch()
    assert opts(root, "222", "999") == f"{runner} %command%"
    lc = root / "userdata" / "222" / "config" / "localconfig.vdf"
    t = lc.stat().st_mtime_ns
    dg.steam_client_running = lambda: (_ for _ in ()).throw(AssertionError("looked for Steam with nothing changed"))
    dg.games_watch()
    assert lc.stat().st_mtime_ns == t
    dg.steam_client_running = lambda: False
    what_is_wrong(dg, root, runner)
    which_game(dg, root)


def what_is_wrong(dg, root: Path, runner: Path) -> None:
    """A record or an account's file that is damaged or can't be read, in test_watch's home."""
    def games(*args: str) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            return dg.main(["games", *args]), out.getvalue()
    assert games("gpu", "off", "200")[0] == 0 and opts(root, "111", "200") in (None, "")
    whole = dg.GAMES_FILE.read_text()
    dg.GAMES_FILE.chmod(0)                                    # can't be read: nothing is touched, and it is said
    for args in ((), ("gpu",)):
        rc, out = games(*args)
        assert rc == 1 and "games.json" in out, out
    try:
        dg.games_watch()
        raise AssertionError("went on without the record")
    except PermissionError:
        pass
    asked = []
    dg.steam_client_running = lambda: asked.append(1) or False
    dg.games_watch()                                          # and not looked for again every round,
    assert not asked
    dg.GAMES_FILE.chmod(0o644)
    dg.games_watch()                                          # until that is put right
    assert asked
    assert dg.GAMES_FILE.read_text() == whole and opts(root, "111", "200") in (None, "")
    dg.GAMES_FILE.write_text('{"off": ["2')                   # a hand edit gone wrong: a copy is kept
    with contextlib.redirect_stderr(io.StringIO()) as out:
        dg.games_watch()
    assert dg.GAMES_FILE.with_name("games.json.broken").read_text() == '{"off": ["2' and "games.json.broken" in out.getvalue()
    lc = root / "userdata" / "222" / "config" / "localconfig.vdf"
    lc.write_bytes(lc.read_bytes()[:60])                      # an account's file cut short: named, for one game too
    for args in (("gpu",), ("gpu", "off", "200"), ("gpu", "--dry-run")):
        rc, out = games(*args)
        assert rc == 1 and "222" in out and "unreadable" in out, (args, out)


def which_game(dg, root: Path) -> None:
    """A name that is part of another's still means that game.

    A part that two share is a question. This uses test_watch's home.
    """
    from digitalis.base import Fail
    dg.GAMES_FILE.unlink()
    add_game(root, "300", "Native GL 2")
    found = [g for g in sg.games([root]) if not g.tool]
    assert dg.game_named("native gl", found).appid == "100"
    try:
        dg.game_named("native", found)
        raise AssertionError("it chose one")
    except Fail as e:
        assert "could be any of these: Native GL, Native GL 2." in str(e), e


def test_real_files_copied() -> None:
    """This machine's own account files, if it has Steam.

    Each parses. After an edit to a copy (with an app id that no store has) the rest is the same,
    and the copy reads back. The originals are only read.
    """
    roots = sg.steam_roots(Path.home())
    tmp = Path(tempfile.mkdtemp(prefix="dg-games-real-"))
    try:
        for root in roots:
            for acc, path in sg.accounts(root):
                text = sg.read_vdf(path)[0]
                copy = tmp / f"{acc}.vdf"
                shutil.copy2(path, copy)
                apps = sg.parse(text).path("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
                some = next((c.key for c in apps.children if c.value is None), None) if apps else None
                want = {"4000000001": f"{R} %command%", **({some: "x %command%"} if some else {})}
                sg.write_vdf(copy, sg.set_launch_options(text, want))
                tree = sg.read_vdf(copy)[1]
                for appid, v in want.items():
                    assert tree.path("UserLocalConfigStore", "Software", "Valve", "Steam", "apps", appid,
                                     "LaunchOptions").value == v
                assert sg.read_vdf(path)[0] == text                                   # the original untouched
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("games launch options: ok")
