"""Fill the templates for a mode, and write every file that comes from them.

docs/develop/mode-switch.md#from-a-colour-to-a-file has the way from a colour to a file.
"""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import re
import sys
import time
from pathlib import Path

from .base import CURRENT, HOME, REPO, RUN, TEMPLATES, backup_once, Fail, NoSuch, near, usage, write_atomic
from .proc import elsewhere, sh
from .hypr import in_hyprland
from .state import MODE_ALIASES, all_modes, fragment_lock, load_state, theme_lock
from .palette import bar_mode, load_palette, mode_name, palette_builder
from .gpu import write_gpu_conf
from .looks import (
    CURSOR_SIZE, EDITOR_SCHEME, apply_looks, cursor_size, cursor_theme_name, editor_scheme, gtk_tool, interface_now, interface_set, mode_icons,
)
from .lock import lock_art
from .display import display_sync, write_display_conf
from .effects import write_fx, write_gaps, write_perf
from .own import MARK, OWN, OWN_MANIFEST, Entry, Fault, entries, expand, replaced, say_faults, watched
from .own_parts import BAR_FILES, bar_config, bar_held, bar_style, mako_tokens, objection


# ───────────────────────────────────────────────────────────── colour filters
def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _alpha_hex(a: str) -> str:
    return f"{max(0, min(255, round(float(a) * 255))):02x}"


def _mix(a: str, b: str, t: str) -> str:
    ra, rb, tt = _rgb(a), _rgb(b), float(t)
    return "#" + "".join(f"{round(x + (y - x) * tt):02x}" for x, y in zip(ra, rb))


FILTERS = {
    "hex": lambda v, *_: v.lstrip("#"),
    "rgb": lambda v, *_: ", ".join(map(str, _rgb(v))),
    "ansi": lambda v, *_: ";".join(map(str, _rgb(v))),
    "hypr": lambda v, *_: f"rgb({v.lstrip('#')})",
    "hypra": lambda v, a="1", *_: f"rgba({v.lstrip('#')}{_alpha_hex(a)})",
    "rgba": lambda v, a="1", *_: "rgba({}, {}, {}, {})".format(*_rgb(v), a),
    "hexa": lambda v, a="1", *_: f"{v}{_alpha_hex(a)}",
    "vec3": lambda v, *_: "vec3({:.4f}, {:.4f}, {:.4f})".format(*(c / 255 for c in _rgb(v))),
    "gl": lambda v, *_: "{:.4f}, {:.4f}, {:.4f}".format(*(c / 255 for c in _rgb(v))),
    "mix": lambda v, other="#000000", t="0.5", *_: _mix(v, other, t),
    "upper": lambda v, *_: v.upper(),
    "lower": lambda v, *_: v.lower(),
}

TOKEN = re.compile(r"\{\{\s*([A-Za-z0-9_.]+)\s*((?:\|\s*[a-z0-9_]+(?:\([^)]*\))?\s*)*)\}\}")
FILTER = re.compile(r"\|\s*([a-z0-9_]+)(?:\(([^)]*)\))?")


def build_context(pal: dict, mode: str, build: bool = False) -> dict:
    """Return every token that a template can name, with its value for this mode.

    These are the mode's colours, fonts.*, term.* (shared by the terminals), paths, and the cursor
    and icon themes. With `build`, a missing icon theme is made.
    """
    ctx: dict[str, str] = {}
    ctx.update({k: str(v) for k, v in pal["mode"][mode].items()})
    for group in ("fonts", "term"):
        for k, v in pal.get(group, {}).items():
            ctx[f"{group}.{k}"] = str(v)
    ctx.update(mode=mode, home=str(HOME), repo=str(REPO), current=str(CURRENT))
    # The title bars' close glyph has the accent, except in IRIDIUM. Only a reload of Hyprland
    # replaces hyprbars' buttons, so an accent that moves would trail the border beside it.
    m = pal["mode"][mode]
    ctx["close_glyph"] = m["fg"] if m.get("drift") else m["primary_text"]
    # libadwaita's accent names as Digitalis colours (templates/gtk4-vars.css)
    gt = gtk_tool()
    ctx["adw_table"] = gt.adw_table_css(m, gt.adw_slots(pal["mode"], mode, palette_builder())).rstrip("\n")
    # the editors' colour scheme (templates/sourceview.xml). write_schemes makes one for each mode
    ctx.update(scheme=EDITOR_SCHEME, scheme_name="Digitalis", adw_accent=gt.ADW_ACCENTS[gt.adw_slot(mode, m, palette_builder())])
    # the colours named by Digitalis-panels, the GTK theme that the panels keep
    ctx["gtk_panels"] = gt.panel_names(m, palette_builder(), gt.adw_slot(mode, m, palette_builder())).rstrip("\n")
    # the same for its GTK 3 part, which the bar keeps for the tray's menus
    ctx["gtk3_panels"] = gt.panel_names(m, palette_builder(), v=3).rstrip("\n")
    ctx["icon_theme"] = mode_icons(pal["mode"][mode], build=build)       # for Qt apps too (qt6ct.conf)
    # XCURSOR_THEME for the apps started at login: the mode's, once it is built
    ctx["cursor_theme"] = cursor_theme_name()
    ctx["cursor_size"] = str(CURSOR_SIZE)        # render_all asks for the present one
    ctx["bar_fade"] = "120ms"                    # render_all has another at times
    return ctx


class Faulty(Fail):
    """A template that can't be filled. `line` is where, and `path` the file, if it's the user's."""
    path: Path | None = None

    def __init__(self, what: str, line: int) -> None:
        super().__init__(what)
        self.line = line


LEFTOVER = re.compile(r"\{\{[^{}\n]*\}\}")


def render(text: str, ctx: dict, src: str = "") -> str:
    """Replace every {{token|filter}} in a template's text.

    For a token, filter or argument that doesn't resolve, raise Faulty with the template's name. The
    same goes for a {{...}} that isn't a token. Nothing is written from a faulty template.
    """
    def wrong(m: re.Match, what: str) -> Faulty:
        return Faulty(f"{src}: {what}", m.string.count("\n", 0, m.start()) + 1)

    def sub(m: re.Match) -> str:
        key, chain = m.group(1), m.group(2)
        if key not in ctx:
            raise wrong(m, f"unknown token '{key}'.{near(key, list(ctx))}".rstrip("."))
        val = ctx[key]
        for fm in FILTER.finditer(chain):
            name, args = fm.group(1), fm.group(2)
            argv = [a.strip() for a in args.split(",")] if args else []
            # An argument can be a token's name too, as in mix(primary, 0.3).
            argv = [ctx.get(a, a) for a in argv]
            if name not in FILTERS:
                raise wrong(m, f"unknown filter '{name}' on '{key}'")
            try:
                val = FILTERS[name](val, *argv)
            except (ValueError, IndexError, TypeError):
                raise wrong(m, f"filter '{name}' can't take '{key}' = {val!r} with ({args or ''})") from None
        return val
    out = TOKEN.sub(sub, text)
    bad = LEFTOVER.search(out)
    if bad:
        raise wrong(bad, f"malformed token {bad.group(0)}")
    return out


def fill(name: str, ctx: dict) -> tuple[str, str, list[Fault]]:
    """Return a template's text, what it renders to, and what is wrong with the user's own version of it.

    That one is taken if there is one and it's right, and otherwise the built-in one. Raise Fail or
    OSError if there is no other.
    """
    faults, mine, built = [], OWN / name, TEMPLATES / name
    if mine.is_file() and not (name in BAR_FILES and bar_held()):
        try:
            text = mine.read_text()
            done = render(text, ctx, name)
            if why := objection(name, done):
                raise ValueError(f"{name}: {why}")
            return text, done, []
        except (OSError, ValueError, Fail) as e:
            why, line = getattr(e, "strerror", None) or str(e), getattr(e, "line", 0)
            if not built.is_file():
                fault = Faulty(why, line)
                fault.path = mine
                raise fault from None
            faults.append(Fault(f"Your own template is left out, and the built-in one is used. {why}", mine, line))
    text = built.read_text()
    return text, render(text, ctx, name), faults


# Programs that don't follow GNOME's text size themselves: a template, and in its result what grows with the text.
TEXT_SIZES = {"mako": re.compile(r'(font_desc="[^"]*? |^font=.*? |^width=)([\d.]+)(?="|$)', re.M),
              "qt6ct.conf": re.compile(r'(^(?:fixed|general)="[^,]*,)([\d.]+)', re.M)}


def text_factor() -> float:
    try:
        return max(0.8, min(2.0, float(interface_now(("text-scaling-factor",)).get("text-scaling-factor", "1"))))
    except ValueError:
        return 1.0


def filled(ctx: dict, only: set[str] | None = None) -> tuple[list[tuple[Path, str, Entry]], list[Fault]]:
    """Return what to write where, and the mistakes in the user's files. Write nothing.

    A mistake of the user's leaves that file out, or takes the built-in one. In a built-in template
    it raises Fail.
    """
    found, faults = entries()
    jobs = []
    for e in found:
        if only is not None and not set(e.srcs) & only:
            continue
        try:
            own = dict(ctx)
            if "mako" in e.srcs:
                tokens, wrong = mako_tokens(lambda text, own=own: render(text, own, "local"))
                own.update(tokens)
                faults += wrong
            own.update({k: render(str(v), ctx, f"manifest.toml ({k})") for k, v in e.tokens.items()})
            text = ""
            for src in e.srcs:
                _template, done, wrong = fill(src, own)
                text += done
                faults += wrong
        except (Fail, OSError) as why:
            if e.own:
                faults.append(Fault(f"Your template for {e.out} is left out. {getattr(why, 'strerror', None) or why}", *(
                    (why.path, why.line) if getattr(why, "path", None) else (OWN_MANIFEST,))))
                continue
            if isinstance(why, Fail):
                raise
            raise Fail(f"Couldn't read a template, so the colours stay as they are.\n  {why.filename or e.srcs}: {why.strerror}") from None
        for src in TEXT_SIZES.keys() & set(e.srcs):
            if (f := text_factor()) != 1:
                text = TEXT_SIZES[src].sub(lambda m, f=f: f"{m[1]}{float(m[2]) * f:.4g}", text)
        if "waybar-config.jsonc" in e.srcs:
            text, wrong = bar_config(text)
            faults += wrong
        if "waybar-style.css" in e.srcs:
            text = bar_style(text)
        out = expand(e.out)
        if e.own and not out.is_relative_to(CURRENT) and MARK not in text[:400]:
            faults.append(Fault(f"Your template for {e.out} is left out. It needs the word {MARK} in its first lines, in a comment for example. "
                                "By that, an uninstall knows the file from one you wrote", OWN_MANIFEST))
            continue
        jobs.append((out, text, e))
    return jobs, faults


# What each step of the hue slider and each degree of IRIDIUM renders: the surfaces that restyle in
# a frame. Hyprland's files are among them, so that a reload in between finds this hue. Writing them
# reloads nothing, because Hyprland's autoreload is off (docs/decisions/0010-mode-switch-order.md).
PREVIEW_SRCS = {"waybar-colors.css", "waybar-style.css", "hud.css", "menu.css", "snap.css",
                "hyprland-colors.conf", "hypr-plugins.conf"}
# The palette and sheet of Qt apps, which IRIDIUM writes with each GTK step. Their order doesn't
# matter: qt6ct reads them 3 s after the last change in its folder.
QT_SRCS = {"qt6ct-colors.conf", "qt6ct.conf", "qt.qss", *(f"qt-{n}.xpm" for n in ("up", "down", "check", "dash", "dot"))}


def write_schemes(pal: dict) -> None:
    """Write Text Editor's and gedit's colour scheme for each built-in mode, beside `digitalis`, the present mode's.

    A running editor knows only the schemes that were there at its start. So it follows a switch only
    if each mode has one, and the setting picks it (apply_editor_scheme).
    """
    outs = [expand(e.out) for e in entries()[0] if "sourceview.xml" in e.srcs and not e.own]
    gt, pb = gtk_tool(), palette_builder()
    for mode, m in pal["mode"].items():
        name = editor_scheme(mode)
        if name == EDITOR_SCHEME:
            continue
        ctx = {k: str(v) for k, v in m.items()} | {
            "mode": mode, "scheme": name, "scheme_name": f"Digitalis {mode_name(m)}", "adw_accent": gt.ADW_ACCENTS[gt.adw_slot(mode, m, pb)]}
        # the user's own template may have the ID written out
        text = re.sub(r'(<style-scheme\s[^>]*?\bid=")[^"]*', rf"\g<1>{name}", fill("sourceview.xml", ctx)[1], count=1)
        for out in outs:
            write_out(out.with_name(f"{name}.xml"), text)


RENDERED = RUN / "rendered"           # its time is when a full render last read the templates
_unwritten: set[Path] = set()         # apps' files whose failed write has been reported


def write_out(out: Path, text: str) -> bool:
    """Write one rendered file, and return whether it changed. The user's own is backed up first.

    If an app's file can't be written, say so once and go on: that app only keeps its old colours.
    A file of the desktop itself (in CURRENT) must be there, so its error is raised.
    """
    backup_once(out)
    try:
        return write_atomic(out, text)
    except OSError as e:
        if out.is_relative_to(CURRENT):
            raise
        if out not in _unwritten:
            _unwritten.add(out)
            print(f"digitalis: Couldn't write {out}, so it keeps its old colours.\n  {e.strerror or e}.\n  Once that is put right, digitalis theme reload catches up.",
                  file=sys.stderr, flush=True)
        return False


def write_held(held: list[tuple[Path, str]]) -> None:
    """Write what render_all kept back in `held`."""
    for out, text in held:
        write_out(out, text)


def render_all(mode: str, quiet: bool = False, only: set[str] | None = None, apply: bool = True,
               live: bool = False, looks: bool = True, held: list | None = None,
               bar_fade: str | None = None, ctx_out: dict | None = None,
               wrote: list | None = None) -> list[Path]:
    """Render the manifest's templates for a mode, and return the files that changed.

    To change the mode, hold theme_lock. A full render also writes hyprland.conf's fragments.

    Args:
        only: Just these templates, for a step of the slider.
        apply: Also set the screens and, with `looks`, the cursor, GTK, icons and btop.
        held: A list that gets the files that programs watch. The caller writes them (write_held).
        ctx_out: A dict that gets the tokens. They take 10 ms to build.
    """
    began = time.time()
    pal = load_palette(sure=True)
    if mode not in pal["mode"]:
        raise Fail(f"There's no mode called {mode!r}.\n  digitalis theme list shows them all.")
    full = only is None
    ctx = build_context(pal, mode, build=full and apply)
    # The bar's hover fade. Waybar loads its style again for every new colour, and each load starts
    # the fade over. So it is off while the hue moves, or the bar would trail behind, and during a
    # switch, because the bar's gradients don't fade (apply_mode).
    ctx["bar_fade"] = bar_fade or ("0ms" if live or pal["mode"][mode].get("drift") else "120ms")
    if full:
        ctx["cursor_size"] = str(cursor_size())
    if ctx_out is not None:
        ctx_out.update(ctx)
    # Render everything before writing anything, so that a faulty template leaves the desktop as it
    # was, not half in the new mode.
    jobs, faults = filled(ctx, only)
    say_faults(faults)
    written: list[Path] = [] if wrote is None else wrote       # the caller's has them after an error too
    for out, text, e in jobs:
        # A mode switch writes what running programs watch last, together with the signals to the
        # others. The volume card watches palette.json too.
        if held is not None and watched(e):
            # The bar's style goes before its colours, or a reload in between uses the old fade.
            if "waybar-style.css" in e.srcs:
                held.insert(0, (out, text))
            else:
                held.append((out, text))
            continue
        if write_out(out, text):
            written.append(out)
    # The lock screen's pictures for this mode, drawn in the background. Not for each hue in passing,
    # and in a switch, apply_mode starts it after saving the mode, which the drawing reads.
    if full and held is None and not pal["mode"][mode].get("drift"):
        lock_art(pal["mode"][mode])
    # The palette for the widgets. It is replaced in one step, because they may be reading it.
    palette = json.dumps({"mode": mode, "modes": pal["mode"], "swatch": pal["swatch"], "fonts": pal["fonts"]}, indent=1)
    if held is not None:
        held.append((CURRENT / "palette.json", palette))
    else:
        write_atomic(CURRENT / "palette.json", palette)
    if not full:
        return written
    tab = bar_mode(mode)                        # custom/mode on the bar reads this file
    if held is not None:
        held.append(tab)
    elif write_atomic(*tab):
        written.append(tab[0])
    if not quiet:
        print(f"Updated {len(written)} file{'' if len(written) == 1 else 's'} for {pal['mode'][mode].get('label') or mode}")
        if mine := replaced():
            print(f"Yours in place of the built-in ones: {', '.join(mine)}")
    write_schemes(pal)
    if write_input_conf():
        written.append(CURRENT / "input.conf")
    with fragment_lock():      # hyprland.conf sources these, so they must always exist
        st = load_state(sure=True)
        write_gpu_conf(st["gpus"])
        write_fx(st["fx"])
        write_perf(st["perf"], mode)
        write_gaps(st["gaps"])
    RENDERED.touch()
    os.utime(RENDERED, (began, began))      # so a template saved meanwhile counts as newer
    if apply and in_hyprland():
        with contextlib.suppress(Fail):       # Hyprland is busy: the rest still gets its colours
            display_sync()
    # An existing one is left to whoever has Hyprland read it.
    elif not (CURRENT / "display.conf").exists():
        with fragment_lock():
            write_display_conf()
    if apply and looks:                # otherwise the caller sets them (apply_mode)
        apply_looks(mode, pal["mode"][mode])
    return written


def cmd_render(args: list[str]) -> None:
    """Handle `digitalis render`: write the files for the present mode, and reload nothing.

    `digitalis theme reload` also reloads the programs. MODE may only name the present mode, because
    the files of another one wouldn't match the saved state.
    """
    with theme_lock():
        cur = load_state(sure=True)["mode"]      # under the lock, after any switch that held it
        want = MODE_ALIASES.get(args[0].lower(), args[0].lower()) if args else cur
        if len(args) > 1 or want not in all_modes():
            usage("render", f"You're in {cur}.")
        if want != cur:
            raise NoSuch(f"digitalis render only does the mode you're in, {cur}.\n  digitalis theme {want} switches to that one.")
        render_all(cur, apply=False)
        if elsewhere():
            return
        # One setting is needed all the same. The GTK 4 sheet takes its colours from GNOME's accent,
        # so without the right name a libadwaita app started now would show another mode.
        try:
            accent = gtk_tool().adw_slot(cur, load_palette()["mode"][cur], palette_builder())
        except Exception:  # noqa: BLE001 - never worth a failed render
            accent = None
        if accent and interface_now(("accent-color",)).get("accent-color") != accent:
            t = interface_set({"accent-color": accent})
            if t:
                t.join(5)


def system_keyboard() -> tuple[str, str, str]:
    """Return the system's keyboard layouts, variants and options, by their xkb names.

    They come from GNOME's input sources, or else from /etc/default/keyboard, or else are US.
    """
    r = sh("gsettings", "get", "org.gnome.desktop.input-sources", "sources", capture=True, timeout=2)
    lay, var = [], []
    for kind, name in re.findall(r"\('(\w+)', '([^']+)'\)", r.stdout if r else ""):
        if kind == "xkb":
            layout, _, variant = name.partition("+")
            lay.append(layout)
            var.append(variant)
    if lay:
        r = sh("gsettings", "get", "org.gnome.desktop.input-sources", "xkb-options", capture=True, timeout=2)
        opts = ",".join(re.findall(r"'([^']+)'", r.stdout if r else ""))
        return ",".join(lay), ",".join(var) if any(var) else "", opts
    try:
        kv = dict(re.findall(r'^(XKB\w+)="?([^"\n]*)"?', Path("/etc/default/keyboard").read_text(), re.M))
        if kv.get("XKBLAYOUT"):
            return kv["XKBLAYOUT"], kv.get("XKBVARIANT", ""), kv.get("XKBOPTIONS", "")
    except OSError:
        pass
    return "us", "", ""


# GNOME's settings of the pointer and of typing: (schema, key, GNOME's default, Hyprland's lines for another value).
# Only what the user changed there counts. The rest is as hyprland.conf has it.
PERIPHERALS = (
    ("mouse", "left-handed", "false", lambda v: ["left_handed = true"]),
    ("mouse", "natural-scroll", "false", lambda v: ["natural_scroll = true"]),
    ("touchpad", "natural-scroll", "true", lambda v: ["touchpad:natural_scroll = false"]),
    ("touchpad", "tap-to-click", "true", lambda v: ["touchpad:tap-to-click = false"]),
    ("touchpad", "disable-while-typing", "true", lambda v: ["touchpad:disable_while_typing = false"]),
    ("touchpad", "click-method", "'fingers'", lambda v: ["touchpad:clickfinger_behavior = false"] if v == "'areas'" else []),
    ("keyboard", "delay", "uint32 500", lambda v: [f"repeat_delay = {v.split()[-1]}"]),
    ("keyboard", "repeat-interval", "uint32 30", lambda v: [f"repeat_rate = {round(1000 / max(1, int(v.split()[-1])))}"]),
    ("keyboard", "repeat", "true", lambda v: ["repeat_rate = 0"]),
    ("keyboard", "numlock-state", "false", lambda v: ["numlock_by_default = true"]),
)


def own_peripherals() -> list[str]:
    """Return Hyprland's lines for what the user changed in GNOME's mouse, touchpad and typing settings."""
    base = "org.gnome.desktop.peripherals"
    r = sh("gsettings", "list-recursively", base, capture=True, timeout=2)
    there = {tuple(line.split(None, 2)[:2]): line.split(None, 2)[2] for line in (r.stdout if r else "").splitlines() if line.count(" ") >= 2}
    return [f"input:{line}" for schema, key, default, lines in PERIPHERALS
            if (v := there.get((f"{base}.{schema}", key), default)) != default for line in lines(v)]


MOST_LAYOUTS = 4                         # that xkb takes at once


def latin_first(layout: str, variant: str) -> tuple[str, str, int]:
    """Return the layouts and variants with one that types Latin letters in front, and where the user's first one is now.

    Hyprland finds a shortcut by what its key types in the first layout. With a Russian, Greek or
    Hebrew one there, none with a letter works, whichever layout is on.
    """
    from common.layout import typed      # late: it loads ctypes
    both = [*itertools.zip_longest(layout.split(","), variant.split(",") if variant else (), fillvalue="")][:MOST_LAYOUTS]
    latin = [n for n, (lay, var) in enumerate(both) if "t" in (keys := typed((lay, var, "")).values()) or not keys]
    if latin[:1] == [0]:
        first = 0
    elif latin:
        both.insert(0, both.pop(latin[0]))
        first = 1
    else:
        both, first = [("us", ""), *both[:MOST_LAYOUTS - 1]], 1
    layouts, variants = zip(*both, strict=True)
    return ",".join(layouts), ",".join(variants) if any(variants) else "", first


def write_input_conf() -> bool:
    """Write current/input.conf, what the system says of the keyboard and the pointer, and return whether it changed.

    Hyprland applies it at its next reload. A layout of the user's own belongs in
    ~/.config/hypr/local.conf.
    """
    layout, variant, options = system_keyboard()
    layout, variant, first = latin_first(layout, variant)
    lines = ["# DIGITALIS generated: the system's keyboard layout (GNOME's input sources, else /etc/default/keyboard)",
             f"input:kb_layout = {layout}", f"input:kb_variant = {variant}", f"input:kb_options = {options}"]
    if "," in layout:
        lines += ["# With several layouts, GNOME's key for the next one. Super alone still opens the launcher.",
                  "unbind = SUPER, Space", "binddu = SUPER, Space, next keyboard layout, exec, ~/.config/hypr/scripts/hwkeys.sh layout"]
    if first:
        lines += ["# The shortcuts need a layout with Latin letters in front. Your own first one is on from the start all the same.",
                  f"exec-once = hyprctl switchxkblayout all {first}"]
    if mine := own_peripherals():
        lines += ["# changed in GNOME's settings", *mine]
    return write_atomic(CURRENT / "input.conf", "\n".join(lines) + "\n")
