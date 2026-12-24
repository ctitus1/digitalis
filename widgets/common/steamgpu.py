"""Steam's launch options, edited so that every game runs on the discrete GPU by `prime-run`.

A native OpenGL game would run on the iGPU, because GLX and EGL give it Mesa. bin/prime-run sends it
to the discrete GPU, and runs it unchanged if NVIDIA's driver isn't loaded, so it is safe for every
game. Steam itself doesn't get it, or its client would keep the card awake.

Steam reads userdata/<account>/config/localconfig.vdf when it starts and writes it when it quits. An
edit while Steam runs would be lost, so the caller has to check that it doesn't. An edit replaces
or inserts only the bytes of one value or block, and leaves the rest as Steam wrote it.

If the user removes `prime-run` from a game's options in Steam, that is a choice and it stays out.
`digitalis games gpu off GAME` does the same, and `on GAME` puts it back. games.json has the record.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path

COMMAND = "%command%"
RUNNER = "prime-run"
# Not games. Steam's runtimes and Proton have a toolmanifest.vdf, the redistributables don't.
REDIST_APPIDS = {"228980"}
# A word that runs prime-run: bare, with a path, or quoted.
_HAS_RUNNER = re.compile(r"""(?:^|[\s"'])(?:[^\s"']*/)?prime-run(?=$|[\s"'])""")


# ───────────────────────────────────────────────────────────── VDF (Valve's KeyValues text)

class VDFError(ValueError):
    pass


@dataclass
class Node:
    """A key with a string value or a block of children, and where they are in the text.

    `vspan` is the span of the value with its quotes. `close` is the offset of a block's `}`.
    """
    key: str
    value: str | None = None
    vspan: tuple[int, int] = (0, 0)
    children: list[Node] = field(default_factory=list)
    close: int = -1
    depth: int = 0

    def get(self, key: str) -> Node | None:
        """Return the first child of that name, or None.

        Steam writes `apps` in one file and `Apps` in another, and ignores the case.
        """
        k = key.lower()
        return next((c for c in self.children if c.key.lower() == k), None)

    def path(self, *keys: str) -> Node | None:
        node: Node | None = self
        for k in keys:
            node = node.get(k) if node is not None and node.value is None else None
        return node


_ESC = {"n": "\n", "t": "\t", "\\": "\\", '"': '"'}


def unescape(raw: str) -> str:
    return re.sub(r'\\(.)', lambda m: _ESC.get(m.group(1), "\\" + m.group(1)), raw)


def escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t")


_TOKEN = re.compile(r'''
    (?P<ws>\s+)
  | (?P<comment>//[^\n]*)
  | (?P<cond>\[[^\]\n]*\])
  | "(?P<q>(?:[^"\\]|\\.)*)"
  | (?P<open>\{) | (?P<close>\})
  | (?P<bare>[^\s{}"]+)
''', re.X | re.S)


def parse(text: str) -> Node:
    """Return the file as a root Node with the key "". VDFError on anything Steam wouldn't write."""
    root = Node("", depth=-1)
    stack = [root]
    key: tuple[str, int] | None = None          # a key that waits for its value or block
    pos, n = 0, len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            raise VDFError(f"unreadable at offset {pos}")
        kind = m.lastgroup
        pos = m.end()
        if kind in ("ws", "comment", "cond"):
            continue
        if kind == "open":
            if key is None:
                raise VDFError(f"a block without a key at offset {m.start()}")
            node = Node(key[0], depth=len(stack) - 1)
            stack[-1].children.append(node)
            stack.append(node)
            key = None
        elif kind == "close":
            if key is not None or len(stack) == 1:
                raise VDFError(f"unexpected }} at offset {m.start()}")
            stack.pop().close = m.start()
        else:
            s = unescape(m.group("q")) if kind == "q" else m.group("bare")
            if key is None:
                key = (s, m.start())
            else:
                stack[-1].children.append(Node(key[0], s, (m.start(), m.end()), depth=len(stack) - 1))
                key = None
    if key is not None or len(stack) != 1:
        raise VDFError("the file ends inside a block")
    return root


def flatten(node: Node, prefix: tuple = ()) -> list[tuple]:
    """Return each value as (path, value) in order. If two parses agree here, so does their data."""
    out = []
    for c in node.children:
        p = (*prefix, c.key)
        out += [(p, c.value)] if c.value is not None else [(p, "{")] + flatten(c, p)
    return out


# ───────────────────────────────────────────────────────────── launch options

def has_runner(opts: str) -> bool:
    return bool(_HAS_RUNNER.search(opts or ""))


def add_runner(opts: str, runner: str = RUNNER) -> str:
    """Return the options with prime-run in front of the game, once.

    Steam puts the game in place of %command%. Without that word, the options are arguments of the
    game. prime-run goes right before %command%, after any variables and wrappers: it would take a
    `VAR=1` for the program to run.
    """
    opts = opts or ""
    if has_runner(opts):
        return opts
    if not opts.strip():
        return f"{runner} {COMMAND}"
    if COMMAND in opts:
        return opts.replace(COMMAND, f"{runner} {COMMAND}", 1)
    return f"{runner} {COMMAND} {opts.strip()}"


def drop_runner(opts: str) -> str:
    """Return the options without prime-run. If only %command% is left, return ""."""
    word = r"""(?:"[^"]*/prime-run"|'[^']*/prime-run'|(?:[^\s"']*/)?prime-run)"""
    out = re.sub(r"(?:^|(?<=\s))" + word + r"(?:\s+|$)", "", opts or "")
    return "" if out.strip() == COMMAND else out


def runner_word(home: Path, repo: Path | None = None) -> str | None:
    """Return the full path of prime-run for the launch options, or None if there is none.

    Steam may have a PATH without ~/.local/bin, for example when a browser starts it. The link of
    install/link.sh comes first, then the file in the repository.
    """
    for p in (home / ".local" / "bin" / RUNNER, *([repo / "bin" / RUNNER] if repo else [])):
        if os.access(p, os.X_OK):
            return shlex.quote(str(p))
    return None


# ───────────────────────────────────────────────────────────── Steam's files

def steam_roots(home: Path) -> list[Path]:
    """Return the folder of each Steam once: Debian's, the classic one, Flatpak's and the snap's."""
    seen, out = set(), []
    for p in (home / ".steam" / "root", home / ".steam" / "steam", home / ".local" / "share" / "Steam",
              home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
              home / "snap" / "steam" / "common" / ".local" / "share" / "Steam"):
        try:
            real = p.resolve(strict=True)
        except OSError:
            continue
        if real not in seen and (real / "steamapps").is_dir():
            seen.add(real)
            out.append(real)
    return out


def read_vdf(path: Path) -> tuple[str, Node]:
    text = path.read_bytes().decode("utf-8", "surrogateescape")
    return text, parse(text)


def libraries(root: Path) -> list[Path]:
    """Return the steamapps folder of each library in this Steam's libraryfolders.vdf."""
    out = [root / "steamapps"]
    try:
        tree = read_vdf(root / "steamapps" / "libraryfolders.vdf")[1]
    except (OSError, VDFError):
        return out
    top = tree.get("libraryfolders") or tree.get("LibraryFolders")
    for lib in top.children if top else ():
        p = lib.get("path")
        if p is not None and p.value:
            d = Path(p.value) / "steamapps"
            if d.is_dir() and d.resolve() not in {o.resolve() for o in out}:
                out.append(d)
    return out


@dataclass
class Game:
    appid: str
    name: str
    installdir: Path
    library: Path
    tool: bool = False

    def runs_proton(self, overrides: set[str]) -> bool:
        """Return whether this is a Windows build under Proton. Only the listing asks.

        Steam has made a prefix for it, or is set to run its Windows build.
        """
        return (self.library / "compatdata" / self.appid / "pfx").is_dir() or self.appid in overrides


def games(roots: list[Path]) -> list[Game]:
    out: dict[str, Game] = {}
    for root in roots:
        for lib in libraries(root):
            for acf in sorted(lib.glob("appmanifest_*.acf")):
                try:
                    state = read_vdf(acf)[1].get("AppState")
                except (OSError, VDFError):
                    continue
                if state is None:
                    continue
                appid, name, idir = (getattr(state.get(k), "value", None) for k in ("appid", "name", "installdir"))
                if not appid or appid in out:
                    continue
                d = lib / "common" / (idir or "")
                tool = appid in REDIST_APPIDS or (d / "toolmanifest.vdf").is_file()
                out[appid] = Game(appid, name or appid, d, lib, tool)
    return sorted(out.values(), key=lambda g: g.name.lower())


def platform_overrides(root: Path) -> set[str]:
    """Return the apps that Steam runs the Windows build of (userdata/*/config/compat.vdf)."""
    out = set()
    for f in (root / "userdata").glob("*/config/compat.vdf"):
        try:
            po = read_vdf(f)[1].get("platform_overrides")
        except (OSError, VDFError):
            continue
        out |= {c.key for c in (po.children if po else ())}
    return out


def accounts(root: Path) -> list[tuple[str, Path]]:
    """Return (account ID, its localconfig.vdf) for each account that has logged in here.

    0 and `ac` are Steam's placeholders.
    """
    out = []
    for d in sorted((root / "userdata").glob("*")):
        f = d / "config" / "localconfig.vdf"
        if d.name.isdigit() and d.name != "0" and f.is_file():
            out.append((d.name, f))
    return out


# ───────────────────────────────────────────────────────────── the edit

def set_launch_options(text: str, want: dict[str, str]) -> str:
    """Return a localconfig.vdf with the LaunchOptions of each appid set to want[appid].

    An app without the line gets one, and an app without a block gets a block.

    Raises:
        VDFError: The file has no section for apps, or the result has another change as well.
    """
    tree = parse(text)
    apps = tree.path("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
    if apps is None or apps.value is not None:
        raise VDFError("no UserLocalConfigStore > Software > Valve > Steam > apps")
    edits: list[tuple[int, int, str]] = []          # (start, end, new text), applied from the end

    def line_before(close: int, depth: int, body: str) -> tuple[int, int, str]:
        """Return the edit that puts `body` before a block's closing brace.

        Each NUL in it becomes the indentation, one step deeper than the brace.
        """
        start = text.rfind("\n", 0, close) + 1
        if text[start:close].strip():               # the brace shares its line, so add a line break
            return close, close, "\n" + body.replace("\x00", "\t" * (depth + 1)) + "\t" * depth
        return start, start, body.replace("\x00", text[start:close] + "\t")

    new_apps = ""
    for appid, value in want.items():
        app = apps.get(appid)
        v = escape(value)
        if app is not None and app.value is None:
            lo = app.get("LaunchOptions")
            if lo is not None and lo.value is not None:
                edits.append((lo.vspan[0], lo.vspan[1], f'"{v}"'))
            else:
                edits.append(line_before(app.close, app.depth, f'\x00"LaunchOptions"\t\t"{v}"\n'))
        else:                                       # without a block; a plain value is left as it is
            if app is not None:
                raise VDFError(f"apps > {appid} is a value, not a block")
            new_apps += f'\x00"{appid}"\n\x00{{\n\x00\t"LaunchOptions"\t\t"{v}"\n\x00}}\n'
    if new_apps:
        edits.append(line_before(apps.close, apps.depth, new_apps))
    out = text
    for start, end, new in sorted(edits, key=lambda e: e[0], reverse=True):
        out = out[:start] + new + out[end:]
    verify(text, out, want)
    return out


def verify(before: str, after: str, want: dict[str, str]) -> None:
    """Raise VDFError unless the new text has the same data and exactly the wanted LaunchOptions."""
    old, new = flatten(parse(before)), flatten(parse(after))
    base = ("UserLocalConfigStore", "Software", "Valve", "Steam")

    def is_ours(path: tuple) -> bool:
        return (len(path) >= 6 and tuple(k.lower() for k in path[:5]) == tuple(k.lower() for k in (*base, "apps"))
                and path[5] in want and (len(path) == 6 or (len(path) == 7 and path[6].lower() == "launchoptions")))
    strip = [e for e in old if not is_ours(e[0])]
    if strip != [e for e in new if not is_ours(e[0])]:
        raise VDFError("the edit changed more than the launch options")
    got = {e[0][5]: e[1] for e in new if is_ours(e[0]) and len(e[0]) == 7}
    if got != want:
        raise VDFError(f"the launch options read back as {got}, not {want}")


def write_vdf(path: Path, text: str) -> None:
    """Replace the file by a rename, with the same mode.

    The first call keeps the original as .pre-digitalis, and each call the last one as
    .digitalis-prev.
    """
    data = text.encode("utf-8", "surrogateescape")
    old = path.read_bytes()
    if old == data:
        return
    first = path.with_name(path.name + ".pre-digitalis")
    if not first.exists():
        shutil.copy2(path, first)
    shutil.copy2(path, path.with_name(path.name + ".digitalis-prev"))
    tmp = path.with_name(f".{path.name}.{os.getpid()}.dgtmp")
    try:
        tmp.write_bytes(data)
        os.chmod(tmp, os.stat(path).st_mode & 0o7777)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


# ───────────────────────────────────────────────────────────── the whole step

def load_record(path: Path) -> dict:
    """Return games.json: {"off": [appid…], "set": {account: [appid…]}}.

    "off" has the games kept off the discrete GPU. "set" has those that got prime-run, so that its
    removal in Steam shows. A file that is missing or isn't JSON counts as empty. One that can't be
    read raises OSError: if it counted as empty, it would be overwritten and forget what is off.
    """
    try:
        raw = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        raw = {}
    raw = raw if isinstance(raw, dict) else {}
    off = raw.get("off") if isinstance(raw.get("off"), list) else []
    put = raw.get("set") if isinstance(raw.get("set"), dict) else {}
    return {"off": sorted({str(a) for a in off}),
            "set": {str(k): sorted({str(a) for a in v}) for k, v in put.items() if isinstance(v, list)}}


def save_record(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.dgtmp")
    tmp.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    tmp.replace(path)


@dataclass
class Change:
    account: str
    appid: str
    name: str
    before: str | None          # None: there were no LaunchOptions
    after: str | None           # None: not changed
    why: str


def sync(roots: list[Path], runner: str, record_path: Path, dry_run: bool = False,
         turn_on: set[str] = frozenset(), turn_off: set[str] = frozenset()) -> list[Change]:
    """Put prime-run into the options of each installed game on each account, or take it out.

    Games that are kept off don't get it. Steam must not be running, and the caller checks that.
    Returns one Change for each game and account, whether it was written or not.

    Args:
        turn_on: App IDs to take off the list of those kept off.
        turn_off: App IDs to put on it. Their options lose prime-run.
    """
    rec = load_record(record_path)
    off = (set(rec["off"]) | set(turn_off)) - set(turn_on)
    changes: list[Change] = []
    for root in roots:
        found = [g for g in games([root]) if not g.tool]
        for account, path in accounts(root):
            try:
                text, tree = read_vdf(path)
            except (OSError, VDFError) as e:
                changes.append(Change(account, "", "", None, None, f"unreadable: {e}"))
                continue
            apps = tree.path("UserLocalConfigStore", "Software", "Valve", "Steam", "apps")
            put = set(rec["set"].get(account, []))
            want: dict[str, str] = {}
            for g in found:
                app = apps.get(g.appid) if apps is not None and apps.value is None else None
                lo = app.get("LaunchOptions") if app is not None and app.value is None else None
                cur = lo.value if lo is not None else None
                if g.appid in off:
                    if g.appid in turn_off and has_runner(cur or ""):
                        want[g.appid] = drop_runner(cur or "")
                        put.discard(g.appid)
                        changes.append(Change(account, g.appid, g.name, cur, want[g.appid], "turned off"))
                    else:
                        changes.append(Change(account, g.appid, g.name, cur, None, "kept off"))
                elif has_runner(cur or ""):
                    put.add(g.appid)
                    changes.append(Change(account, g.appid, g.name, cur, None, "already on the dGPU"))
                elif g.appid in put and app is not None and g.appid not in turn_on:
                    # It was put there, and the game still has its block, so the user removed it.
                    off.add(g.appid)
                    put.discard(g.appid)
                    changes.append(Change(account, g.appid, g.name, cur, None, "taken out in Steam: kept off"))
                else:
                    want[g.appid] = add_runner(cur or "", runner)
                    put.add(g.appid)
                    changes.append(Change(account, g.appid, g.name, cur, want[g.appid], "prime-run added"))
            if want and not dry_run:
                try:
                    write_vdf(path, set_launch_options(text, want))
                except (OSError, VDFError) as e:
                    for c in changes:
                        if c.account == account and c.appid in want:
                            c.after, c.why = None, f"not written: {e}"
                    continue
            rec["set"][account] = sorted(put)
    rec["off"] = sorted(off)
    if not dry_run:
        save_record(record_path, rec)
    return changes


def signature(roots: list[Path], record_path: Path) -> tuple:
    """Return what changes when a sync could be due. The session's watch compares it each round.

    It costs a few stats: the localconfig.vdf of each account, the libraries and their folders (a
    new appmanifest changes the time of its folder), and the record.
    """
    sig = []
    for p in [record_path, *(r / "userdata" for r in roots)]:
        sig.append(_stat(p))
    for root in roots:
        sig += [_stat(f) for _a, f in accounts(root)]
        sig.append(_stat(root / "steamapps" / "libraryfolders.vdf"))
        sig += [_stat(lib) for lib in libraries(root)]
    return tuple(sig)


def _stat(p: Path) -> tuple:
    try:
        st = os.stat(p)
        return (str(p), st.st_ctime_ns, st.st_size)      # ctime, so that repaired permissions count too
    except OSError:
        return (str(p), None)
