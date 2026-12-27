"""What Digitalis is made of, read from the files it runs from.

No GTK, no session, no network.

Each function in FACTS returns a list of records. The first line of its docstring is its description
in `tools/docs json`. Add a fact here only if the desktop itself uses the source. A table that only
the docs read is a second copy.
"""
from __future__ import annotations

import ast
import os
import re
import sys
import tomllib
from collections.abc import Iterator
from functools import cache
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[2]
# lib/digitalis would otherwise read the files of the live checkout.
os.environ["DIGITALIS_REPO"] = str(REPO)
sys.path[:0] = [str(REPO / d) for d in ("lib", "widgets", "widgets/wall")]
NOBODY = Path("/nonexistent")                   # in place of the user's own effects


class Key(NamedTuple):
    chord: str              # "Super+Shift+T"
    stroke: tuple           # the same as common.binds has it
    action: str             # the text of `bindd`, with a capital
    section: str
    dispatcher: str
    argument: str
    everywhere: bool        # also while a menu or a panel has the keyboard
    line: int
    unbind: str             # the line for local.conf that takes it off
    command: str            # what does the same in a terminal, or from another key
    also: tuple[str, ...]   # the other shortcuts for it


class Param(NamedTuple):
    key: str
    label: str
    default: object
    choices: tuple


class Effect(NamedTuple):
    name: str
    id: str
    kind: str               # shared (video and model) | video | model | layer
    about: str
    group: str
    params: tuple[Param, ...]
    file: str


class File(NamedTuple):
    path: str               # * is any name
    place: str              # as in templates/manifest.toml
    about: str
    templates: tuple[str, ...]
    by: str                 # what writes one that has no template
    takes_effect: str


class Mode(NamedTuple):
    name: str
    id: str
    aliases: tuple[str, ...]
    accent: str
    about: str


class Named(NamedTuple):
    """A scene, a screen effect or a layer of the keyboard's lighting."""
    name: str
    id: str
    aliases: tuple[str, ...]
    about: str
    group: str


class Panel(NamedTuple):
    name: str               # "audio", as in `digitalis quick audio`
    title: str
    readings: tuple[str, ...]   # what opens it on the bar, as the bar writes it
    about: str


class Command(NamedTuple):
    form: str               # "digitalis fx [off|crt|…]"
    group: str
    changes: str            # one of commands.CHANGES
    summary: str
    detail: tuple[str, ...]     # a paragraph each. One in columns has several lines
    example: str


class Setting(NamedTuple):
    key: str
    about: str
    type: str
    default: object         # empty: not in the file until something is chosen
    choices: tuple          # for a number, the least and the most
    set_by: str             # "digitalis kbd brightness", or "" for by hand


class Message(NamedTuple):
    endpoint: str           # "quick.sock", in $XDG_RUNTIME_DIR/digitalis/
    message: str            # "toggle PANEL", or a line of JSON
    about: str


class Signal(NamedTuple):
    signal: str             # "SIGUSR2", "SIGRTMIN+9"
    to: tuple[str, ...]
    about: str


class Token(NamedTuple):
    name: str               # {{name}} in a template
    job: str
    where: str
    colour: str             # in the first mode


class Shared(NamedTuple):
    name: str
    about: str


class Workaround(NamedTuple):
    program: str            # "hyprland 0.53", as the comment has it
    effect: str
    record: str             # its decision record, or a link to a report
    file: str


class Decision(NamedTuple):
    title: str
    file: str
    remove_when: str        # empty for a choice that stays


class Package(NamedTuple):
    name: str
    group: str              # core | optional | intel


class Version(NamedTuple):
    name: str
    version: str


class Option(NamedTuple):
    script: str             # "install", for install/install.sh
    option: str             # "--dry-run"
    about: str


class Module(NamedTuple):
    name: str
    area: str
    uses: tuple[str, ...]   # what it imports of lib/digitalis, late or not
    about: str              # the first sentence of its docstring


class Step(NamedTuple):
    """Something that starts at login."""
    name: str               # "digitalis quick start", or the function
    id: str
    by: str                 # the id of what starts it: Hyprland | session
    setting: str            # the one that decides whether it starts


class Endpoint(NamedTuple):
    """A socket or FIFO of a widget."""
    name: str               # "quick.sock"
    owner: str              # the widget's folder
    senders: tuple[str, ...]    # scripts, `digitalis`, folders of other programs


class Told(NamedTuple):
    """A program that a mode switch signals."""
    name: str
    signal: str
    own: bool               # a widget of Digitalis


class Missing(Exception):
    """What is read from a source, or what a page asks for, isn't there."""


def text(path: str) -> str:
    return (REPO / path).read_text()


def capital(s: str) -> str:
    """Return a sentence with its first letter large, unless it opens with a file's name."""
    return s if re.match(r"\S+\.\w", s) else s[:1].upper() + s[1:]


@cache
def keys() -> list[Key]:
    """Shortcuts with a description, from config/hypr/binds.conf"""
    from common import binds
    known = dict(re.findall(r"^\$(\w+)\s*=\s*([^#\n]*?)\s*(?:#.*)?$", text("config/hypr/hyprland.conf"), re.M))
    lines = {b.line: b for b in binds.lines(REPO / "config/hypr/binds.conf", dict(known))}
    there = [("+".join([*b.stroke.mods, binds.name(b.stroke.key).text]), b) for b in binds.read(text("config/hypr/binds.conf"))]
    does = lambda b: (b.action, b.dispatcher, b.argument)
    return [Key(chord, b.stroke, capital(b.action), capital(b.section), b.dispatcher, b.argument, "u" in b.flags, b.line,
                f"unbind = {lines[b.line].written}", in_a_terminal(b.dispatcher, b.argument, known),
                tuple(dict.fromkeys(c for c, o in there if does(o) == does(b) and c != chord)))
            for chord, b in there]


def in_a_terminal(dispatcher: str, argument: str, known: dict[str, str]) -> str:
    """Return the command that does what a shortcut does, or "" for a drag of the mouse."""
    if dispatcher in ("movewindow", "resizewindow"):
        return ""
    if dispatcher != "exec":
        return f"hyprctl dispatch {dispatcher} {argument}".rstrip()
    for name in sorted(known, key=len, reverse=True) * 2:               # one can name another: $launcher is $menus launcher
        argument = argument.replace(f"${name}", known[name])
    argument = argument.replace("~/.config/hypr/scripts/lock.sh bound", "digitalis lock")
    # Two words are only in dg.sh.
    return re.sub(r"~/\.config/hypr/scripts/(?:dg|menu)\.sh(?! (?:special|take) )|~/\.local/bin/digitalis", "digitalis", argument)


@cache
def effects() -> list[Effect]:
    """Wallpaper effects and layers, from the headers in widgets/wall/looks"""
    import lookmeta
    video, model = lookmeta.looks("feed", NOBODY), lookmeta.looks("mesh", NOBODY)
    both = {i for i in video if i in model and video[i].path == model[i].path}
    kinds = {"shared": [video[i] for i in both], "video": [m for i, m in video.items() if i not in both],
             "model": [m for i, m in model.items() if i not in both], "layer": lookmeta.layers(None, NOBODY).values()}
    found = []
    for kind, looks in kinds.items():
        for m in looks if kind == "layer" else sorted(looks, key=lambda m: m.name.lower()):
            if m.error:
                raise Missing(f"{m.path.relative_to(REPO)}: {m.error}")
            params = tuple(Param(p.name, p.label, p.default, p.choices or (p.lo, p.hi)) for p in m.params)
            found.append(Effect(m.name, m.id, kind, m.about, m.group, params, str(m.path.relative_to(REPO))))
    return found


SHORT = {"@current": "~/.config/digitalis/current", "@run": "$XDG_RUNTIME_DIR/digitalis"}


def literal(path: str) -> str:
    """Return the last piece of a path that isn't a wildcard.

    The program that writes the file must have it in its text.
    """
    for part in reversed(path.strip("/").split("/")):
        piece = max(part.split("*"), key=len)
        if re.search(r"[a-z]{2}", piece):
            return piece
    return path


@cache
def files() -> list[File]:
    """Files that Digitalis writes or links, from templates/manifest.toml"""
    def full(path: str) -> str:
        start, slash, rest = path.partition("/")
        return SHORT.get(start, start) + slash + rest
    places = {"@current/": "current", "~/.config/": "config"}
    manifest = tomllib.loads(text("templates/manifest.toml"))
    found = [File(full(t["out"]), next((name for start, name in places.items() if t["out"].startswith(start)), "elsewhere"),
                  t.get("about", ""), tuple(t["src"] if isinstance(t["src"], list) else [t["src"]]), "lib/digitalis/render.py", "")
             for t in manifest["t"]]
    for f in manifest["file"]:
        name = literal(f["path"])
        if not (REPO / f["by"]).is_file() or name not in text(f["by"]):
            raise Missing(f"templates/manifest.toml: {f['by']} doesn't write {f['path']}: {name!r} isn't in it")
        found.append(File(full(f["path"]), f["place"], f["about"], (), f["by"], f.get("from", "")))
    return found


def templates() -> list[File]:
    """The files among them that are made from a template"""
    return [f for f in files() if f.templates]


@cache
def modes() -> list[Mode]:
    """Colour modes, from widgets/common/labels.py and palette/digitalis.toml"""
    from common import labels
    palette = tomllib.loads(text("palette/digitalis.toml"))["mode"]
    return [Mode(m.name, m.id, m.aliases, palette.get(m.id, {}).get("primary", ""), m.about) for m in labels.MODES]


def named(ids, name, about: dict, aliases: dict, group=lambda _i: "") -> list[Named]:
    return [Named(name(i), i, tuple(a for a, of in aliases.items() if of == i), about[i], group(i)) for i in ids]


@cache
def tokens() -> list[Token]:
    """Colours that a template can name, from palette/spec.toml"""
    roles = tomllib.loads(text("palette/spec.toml"))["roles"]
    mode = next(iter(tomllib.loads(text("palette/digitalis.toml"))["mode"].values()))
    named = [k for k in mode if not re.fullmatch(r"[nac]\d+|label|glyph|anchor|cmap", k)]
    if odd := set(roles) ^ set(named):
        raise Missing(f"palette/spec.toml [roles]: {', '.join(sorted(odd))} is in only one of the roles and the palette")
    return [Token(k, *roles[k], mode[k]) for k in roles]


@cache
def packages() -> list[Package]:
    """Ubuntu packages by group, from install/packages.txt"""
    found, group = [], ""
    for line in text("install/packages.txt").splitlines():
        if m := re.fullmatch(r"\[(\w+)\]", line):
            group = m[1]
        elif word := line.partition("#")[0].split():
            found.append(Package(word[0], group))
    return found


@cache
def versions() -> list[Version]:
    """Versions that Digitalis is made for, from the checks of install.sh and session.py"""
    ubuntu = re.search(r'VERSION_ID:-}" != ([\d.]+)', text("install/install.sh"))
    hyprland = re.search(r"^HYPRLAND_TESTED = \((\d+), (\d+)\)", text("lib/digitalis/session.py"), re.M)
    if not ubuntu or not hyprland:
        raise Missing("install/install.sh or lib/digitalis/session.py: the check of the version isn't where it was")
    return [Version("Ubuntu", ubuntu[1]), Version("Hyprland", ".".join(hyprland.groups()))]


@cache
def options() -> list[Option]:
    """Options of the scripts in install/, from what each prints for --help"""
    found = []
    for script in ("install", "boot", "uninstall"):
        usage = re.search(r"^usage\(\) \{(.*?)\}$", text(f"install/{script}.sh"), re.M | re.S)
        for m in re.finditer(r"^  (--[\w-]+) +(\S.*(?:\n {12,}\S.*)*)", usage[1] if usage else "", re.M):
            found.append(Option(script, m[1], " ".join(m[2].rstrip('"; ').split())))
    return found


@cache
def numbers() -> dict[str, str]:
    """Return what a sentence can have by name besides the count of a fact: versions, minutes until the idle timers act, and the like."""
    from common.labels import LEVELS, MODES
    from digitalis.idle import timers
    from digitalis.state import IDLE_DEFAULT
    minutes = {f"idle_{k}": f"{s // 60}" for k, s in timers(IDLE_DEFAULT).items()}
    low, critical = map(str, LEVELS["battery"])
    *first, last = (f"{m.name} {'is ' * (not i)}{m.id}" for i, m in enumerate(MODES[:-1]))      # IRIDIUM has every colour
    return {v.name.lower(): v.version for v in versions()} | minutes | {
        "battery_low": low, "battery_critical": critical, "mode_colours": f"{', '.join(first)} and {last}"}


@cache
def scenes() -> list[Named]:
    """Wallpaper scenes in the order of Super+Shift+W, from widgets/common/labels.py"""
    from common import labels
    return named((s[0] for s in labels.SCENES), labels.scene_name, labels.SCENE_ABOUT, labels.WALL_ALIASES)


@cache
def screen_effects() -> list[Named]:
    """Screen effects in the order of Super+X, from widgets/common/labels.py"""
    from common import labels
    return named(labels.FX_ORDER, labels.FX_NAMES.get, labels.FX_ABOUT, {})


@cache
def lighting() -> list[Named]:
    """Layers of the keyboard's lighting in drawing order, from labels.py and state.py"""
    from common import labels
    from digitalis import state
    word = {"heat": "CPU load"}
    over = state.KBD_EFFECTS.index("wave")      # the ones before it fill the keyboard
    return named(state.KBD_EFFECTS, lambda i: word.get(i, i.capitalize()), labels.KBD_ABOUT, state.KBD_ALIASES,
                 lambda i: "background" if state.KBD_EFFECTS.index(i) < over else "on top")


@cache
def panels() -> list[Panel]:
    """The bar's panels in their order there, from widgets/common/panels.py"""
    from common.panels import BAR_PANELS
    return [Panel(p.name, p.title, tuple(name for _word, name in p.readouts), p.about) for p in BAR_PANELS]


@cache
def commands() -> list[Command]:
    """Commands with their help, from lib/digitalis/commands.py"""
    from digitalis.commands import USES, paragraphs
    return [Command(f"digitalis {u.command} {u.args}".strip(), u.group, u.changes, u.summary, tuple(paragraphs(u)),
                    u.example and f"digitalis {u.example}") for u in USES]


@cache
def settings() -> list[Setting]:
    """Saved settings (state.json) with their defaults, from widgets/common/settings.py"""
    from common.settings import SETTINGS
    return [Setting(s.key, s.about, type(s.default).__name__, s.default, tuple(s.choices), s.set_by and f"digitalis {s.set_by}") for s in SETTINGS]


@cache
def messages() -> list[Message]:
    """Words that sockets and FIFOs take, from widgets/common/protocol.py"""
    from common import protocol
    return [Message(where, f"{w.word} {w.args}".strip(), w.about) for where, words in protocol.MESSAGES.items() for w in words]


@cache
def requests() -> list[Message]:
    """JSON requests of the menus and the wallpaper, from widgets/common/protocol.py"""
    from common import protocol
    return [Message(where, *r) for where, asked in protocol.REQUESTS.items() for r in asked]


@cache
def signals() -> list[Signal]:
    """Signals and who they are for, from widgets/common/protocol.py"""
    from common import protocol
    return [Signal(f"SIGRTMIN+{s.signal}" if isinstance(s.signal, int) else f"SIG{s.signal}", s.to, s.about) for s in protocol.SIGNALS]


@cache
def config() -> dict:
    """Return docs/docs.toml."""
    return tomllib.loads(text("docs/docs.toml"))


def purpose(tree: ast.Module) -> str:
    """Return the first sentence of a module's docstring."""
    first = re.match(r"(.*?)[.]?(?=\s\s|[.]\s|$)", " ".join((ast.get_docstring(tree) or "").split("\n\n")[0].split()))[1]
    return capital(first)


@cache
def common() -> list[Shared]:
    """Modules of widgets/common, each with the first sentence of its docstring"""
    return [Shared(f.stem, purpose(ast.parse(f.read_text()))) for f in sorted((REPO / "widgets/common").glob("*.py")) if f.stem != "__init__"]


@cache
def modules() -> list[Module]:
    """Modules of lib/digitalis by area, from docs/docs.toml and their import lines"""
    area = {name: a["name"] for a in config()["area"] for name in a["modules"]}
    there = {f.stem: f for f in sorted((REPO / "lib/digitalis").glob("*.py")) if f.stem != "__init__"}
    if gone := area.keys() - there.keys():
        raise Missing(f"docs/docs.toml: no module {', '.join(sorted(gone))} in lib/digitalis")
    if new := there.keys() - area.keys():
        raise Missing(f"docs/docs.toml: give {', '.join(sorted(new))} an area")
    found = []
    for name in area:
        uses, tree = set(), ast.parse(there[name].read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                uses |= {node.module} if node.module else {a.name for a in node.names}
        found.append(Module(name, area[name], tuple(sorted(uses & there.keys())), purpose(tree) or name))
    return found


@cache
def services() -> list:
    """Programs that run while someone is logged in, from lib/digitalis/services.py"""
    from digitalis.services import SERVICES
    return list(SERVICES)


@cache
def login() -> list[Step]:
    """What starts at login, in order, from hyprland.conf and cmd_session"""
    found = []
    for line in re.findall(r"^exec-once = (.+)$", text("config/hypr/hyprland.conf"), re.M):
        words = line.partition("#")[0].split()
        own = words[0] == "$dg"
        found.append(Step(" ".join(["digitalis", *words[1:]]) if own else words[0], words[1] if own else words[0], "Hyprland", ""))
    tree = ast.parse(text("lib/digitalis/session.py"))
    session = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "cmd_session")

    def begun(body: list, setting: str) -> None:
        for n in body:
            if isinstance(n, ast.If):
                begun(n.body, next((c.value for c in ast.walk(n.test) if isinstance(c, ast.Constant) and isinstance(c.value, str)), ""))
            elif isinstance(n, ast.With):
                begun(n.body, setting)
            elif isinstance(n, ast.For) and ast.unparse(n.iter) == "SERVICES":
                found.extend(Step(f"digitalis {s.command}", f"session {s.name}", "session", s.setting) for s in services() if s.at == "session")
            elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and ast.unparse(n.value.func) == "begin":
                what, *args = n.value.args
                name = next(c.func.id for c in ast.walk(what) if isinstance(c, ast.Call)) if isinstance(what, ast.Lambda) else what.id
                words = [c.value for a in args for c in ast.walk(a) if isinstance(c, ast.Constant)]
                command = name.startswith("cmd_") or name == "terminal"
                said = " ".join(["digitalis", *([name[4:]] if name.startswith("cmd_") else []), *words]) if command else name.strip("_")
                found.append(Step(said, f"session {name}", "session", setting))
    begun(session.body, "")
    return found


@cache
def endpoints() -> list[Endpoint]:
    """Sockets and FIFOs of the widgets, from protocol.py, and who writes to them, from the code"""
    from common import protocol
    names = sorted(protocol.MESSAGES | protocol.REQUESTS)
    senders: dict[str, list] = {n: [] for n in names}
    # A script or module names the file, or gives the widget's name to `say` or send_word().
    said = {n: re.compile(rf'[/"]{re.escape(n)}\b' + (rf'|\)\s+say {n[:-5]} |send_word\("{n[:-5]}"' if n.endswith(".sock") else "")) for n in names}
    for f in sorted([*(REPO / "config/hypr/scripts").glob("*.sh"), *(REPO / "lib/digitalis").glob("*.py"), *(REPO / "widgets").rglob("*.py")]):
        folder, *inner, name = f.relative_to(REPO).parts
        who = {"config": name, "lib": "digitalis"}.get(folder, "/".join(inner))
        written = f.read_text()
        for n in names:
            # A widget that names its own socket listens there. The wallpaper manager is a program
            # of its own.
            own = inner[:1] == [n.partition(".")[0]] and who != "wall/manage"
            # services.py lists the sockets and says nothing to them.
            if not own and name != "services.py" and who not in ("common", *senders[n]) and said[n].search(written):
                senders[n].append(who)
    return [Endpoint(n, n.partition(".")[0], tuple(who)) for n, who in senders.items()]


@cache
def callers() -> dict[str, set[str]]:
    """Return which scripts Hyprland and Waybar run."""
    where = {"Hyprland": ("config/hypr/binds.conf", "config/hypr/hyprland.conf"), "Waybar": ("templates/waybar-config.jsonc",)}
    scripts = [f.name for f in (REPO / "config/hypr/scripts").glob("*.sh")]
    return {who: {s for s in [*scripts, "digitalis"] if any(re.search(rf"[/ ]{re.escape(s)}\b", text(f)) for f in files)} for who, files in where.items()}


@cache
def told() -> list[Told]:
    """Programs that a mode switch signals, from templates/manifest.toml and lib/digitalis/switch.py"""
    from common import protocol
    from digitalis import own, switch
    entries = [own.entry(t) for t in tomllib.loads(text("templates/manifest.toml"))["t"]]
    sent = re.findall(r'signal_pids\(pids\["([\w-]+)"\], signal\.(SIG\w+)(?: \+ (BAR_\w+))?\)', text("lib/digitalis/switch.py"))
    apps = [Told(name, signal.name, False) for name, signal in own.signals_of(entries)]
    apps += [Told(name, f"{signal}+{getattr(protocol, bar)}" if bar else signal, False) for name, signal, bar in sent]
    return apps + [Told(name, "SIGUSR2", True) for name in switch.WIDGETS_THEMED]


CODE = ("lib", "widgets", "config", "templates", "palette", "boot", "install", "bin", "tools")


@cache
def comments() -> dict[str, str]:
    """Return the text of every source file under CODE, by its path from the repository's root."""
    found = {}
    for path in sorted(p for d in CODE for p in (REPO / d).rglob("*") if p.is_file() and "build" not in p.parts and p.suffix != ".pyc"):
        try:
            found[str(path.relative_to(REPO))] = path.read_text()
        except UnicodeDecodeError:
            continue                            # a picture or a font
    return found


def strings(tree: ast.AST) -> Iterator[str]:
    """Yield the string constants of a program. ast.walk() takes twice as long, and this is most of a check."""
    todo: list = [tree]
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Constant):
            if isinstance(node.value, str):
                yield node.value
            continue
        for field in node._fields:
            value = getattr(node, field, None)
            if isinstance(value, list):
                todo += [x for x in value if isinstance(x, ast.AST)]
            elif isinstance(value, ast.AST) and not isinstance(value, (ast.Name, ast.expr_context)):
                todo.append(value)


@cache
def shown() -> set[str]:
    """Return every text that a widget, the bar, a menu or a boot screen may show, also in capitals.

    These are the string constants of the programs. One that begins small, as an ID does, counts in
    capitals only from a widget, and never if it's what a panel is called in commands.
    """
    found = {k.action for k in keys()} | {k.section.upper() for k in keys()}
    found |= {n.name for n in (*modes(), *scenes(), *screen_effects(), *lighting())}
    called = {p.name for p in panels()}
    for e in effects():
        found |= {e.name, *(p.label for p in e.params), *(str(c) for p in e.params for c in p.choices)}
    for name, source in comments().items():
        if name.startswith("templates/waybar"):
            found |= set(re.findall(r"[>\"]([A-Z]{2,})[<\"]", source))
        elif name.endswith(".py") and name.startswith(("widgets/", "lib/digitalis/", "boot/", "templates/")):
            for constant in strings(ast.parse(re.sub(r"\{\{.*?\}\}", "", source) if name.startswith("templates/") else source)):
                said = [line.strip() for line in constant.split("\n")]
                found.update(said)
                found.update(s.upper() for s in said if s[:1].isupper() or name.startswith("widgets/") and s not in called)
    return {s.rstrip(".:") for s in found if s}


@cache
def workarounds() -> list[Workaround]:
    """Limits of other programs that the code works around, from its WORKAROUND comments"""
    found = []
    for name, source in comments().items():
        lines = source.split("\n")
        for i, line in enumerate(lines):
            if not (m := re.match(r"\s*(#|//|\*) WORKAROUND\(([^,)]+), (\S+)\): (.+)", line)):
                continue
            more = []
            for after in lines[i + 1:]:
                if not (n := re.match(rf"\s*{re.escape(m[1])} +(\S.*)", after)):
                    break
                more.append(n[1])
            effect = re.match(r".+?(?:[.](?=\s|$)|$)", " ".join([m[4], *more]))[0]
            found.append(Workaround(m[2], effect[0].upper() + effect[1:], m[3], name))
    return found


@cache
def decisions() -> list[Decision]:
    """Decision records, from docs/decisions, with what would make each one unnecessary"""
    found = []
    for path in sorted((REPO / "docs/decisions").glob("[0-9]*.md")):
        page = path.read_text()
        gone = re.search(r"^## Remove when\n+(.+?)(?=\n## |\Z)", page, re.M | re.S)
        found.append(Decision(re.search(r"^# (.+)$", page, re.M)[1], str(path.relative_to(REPO)), " ".join(gone[1].split()) if gone else ""))
    return found


def upward_imports() -> list[str]:
    """Return a complaint for each module that imports one from an area above its own."""
    level = {a["name"]: i for i, a in enumerate(config()["area"])}
    area = {m.name: m.area for m in modules()}
    return [f"lib/digitalis/{m.name}.py: {m.area} imports {used} from {area[used]}, which is above it (docs/docs.toml)"
            for m in modules() for used in m.uses if level[area[used]] < level[m.area]]


FACTS = {f.__name__: f for f in (keys, commands, panels, effects, scenes, screen_effects, lighting, files, templates, modes, tokens, settings, packages, options, versions,
                                   services, login, messages, requests, signals, endpoints, told, modules, common, workarounds, decisions)}


def plain(value):
    """Return records as dictionaries, for JSON."""
    if hasattr(value, "_asdict"):
        return {k: plain(v) for k, v in value._asdict().items()}
    return [plain(v) for v in value] if isinstance(value, list | tuple) else value


def matching(name: str, part: str) -> list:
    """Return the records of one fact that have `part` as a value.

    It can be a section, an id, a chord or an area.
    """
    if name == "keys" and (found := [k for k in keys() if part.lower().replace(" ", "") in (k.chord.lower(), "+".join([*k.stroke.mods, k.stroke.key]).lower())]):
        return found

    def has(value) -> bool:
        return any(map(has, value)) if isinstance(value, tuple) else str(value).lower() == part.lower()
    return [r for r in FACTS[name]() if any(map(has, r))]
