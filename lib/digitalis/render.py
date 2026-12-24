"""Fill the templates for a mode, and write every file that comes from them.

docs/develop/mode-switch.md#from-a-colour-to-a-file has the way from a colour to a file.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

from .base import CURRENT, HOME, REPO, RUN, TEMPLATES, backup_once, Fail, NoSuch, usage, write_atomic
from .proc import sh
from .hypr import in_hyprland
from .state import MODE_ALIASES, all_modes, fragment_lock, load_state, theme_lock
from .palette import bar_mode, load_palette, palette_builder, read_toml
from .gpu import write_gpu_conf
from .looks import (
    CURSOR_SIZE, apply_looks, cursor_theme_name, gtk_tool, interface_now, interface_set, mode_icons,
)
from .lock import lock_art
from .display import display_sync, write_display_conf
from .effects import write_fx, write_gaps, write_perf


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
    # the colours named by Digitalis-panels, the GTK theme that the panels keep
    ctx["gtk_panels"] = gt.panel_names(m, palette_builder(), gt.adw_slot(mode, m, palette_builder())).rstrip("\n")
    # the same for its GTK 3 part, which the bar keeps for the tray's menus
    ctx["gtk3_panels"] = gt.panel_names(m, palette_builder(), v=3).rstrip("\n")
    ctx["icon_theme"] = mode_icons(pal["mode"][mode], build=build)       # for Qt apps too (qt6ct.conf)
    # XCURSOR_THEME for the apps started at login: the mode's, once it is built
    ctx["cursor_theme"] = cursor_theme_name()
    ctx["cursor_size"] = str(CURSOR_SIZE)
    return ctx


LEFTOVER = re.compile(r"\{\{[^{}\n]*\}\}")


def render(text: str, ctx: dict, src: str = "") -> str:
    """Replace every {{token|filter}} in a template's text.

    For a token, filter or argument that doesn't resolve, raise Fail with the template's name. The
    same goes for a {{...}} that isn't a token. Nothing is written from a faulty template.
    """
    def sub(m: re.Match) -> str:
        key, chain = m.group(1), m.group(2)
        if key not in ctx:
            raise Fail(f"{src}: unknown token '{key}'")
        val = ctx[key]
        for fm in FILTER.finditer(chain):
            name, args = fm.group(1), fm.group(2)
            argv = [a.strip() for a in args.split(",")] if args else []
            # An argument can be a token's name too, as in mix(primary, 0.3).
            argv = [ctx.get(a, a) for a in argv]
            if name not in FILTERS:
                raise Fail(f"{src}: unknown filter '{name}' on '{key}'")
            try:
                val = FILTERS[name](val, *argv)
            except (ValueError, IndexError, TypeError):
                raise Fail(f"{src}: filter '{name}' can't take '{key}' = {val!r} with ({args or ''})") from None
        return val
    out = TOKEN.sub(sub, text)
    bad = LEFTOVER.search(out)
    if bad:
        raise Fail(f"{src}: malformed token {bad.group(0)}")
    return out


def expand(p: str) -> Path:
    return Path(p.replace("@current", str(CURRENT)).replace("~", str(HOME), 1))


# What each step of the hue slider and each degree of IRIDIUM renders: the surfaces that restyle in
# a frame. Hyprland's files are among them, so that a reload in between finds this hue. Writing them
# reloads nothing, because Hyprland's autoreload is off (docs/decisions/0010-mode-switch-order.md).
PREVIEW_SRCS = {"waybar-colors.css", "waybar-style.css", "hud.css", "menu.css", "snap.css",
                "hyprland-colors.conf", "hypr-plugins.conf"}
# What a running program reloads by itself when the file changes. A mode switch writes these last,
# together with the signals to the other programs. The volume card watches palette.json too.
WATCHED_SRCS = {"waybar-colors.css", "waybar-style.css", "claude-theme.json", "qt6ct-colors.conf", "qt6ct.conf",
                "rhythmbox.css"}
# The palette and sheet of Qt apps, which IRIDIUM writes with each GTK step. Their order doesn't
# matter: qt6ct reads them 3 s after the last change in its folder.
QT_SRCS = {"qt6ct-colors.conf", "qt6ct.conf", "qt.qss", *(f"qt-{n}.xpm" for n in ("up", "down", "check", "dash", "dot"))}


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
               bar_fade: str | None = None, ctx_out: dict | None = None) -> list[Path]:
    """Render the manifest's templates for a mode, and return the files that changed.

    A full render also writes hyprland.conf's fragments. To change the mode, hold theme_lock.

    Args:
        only: Render just these templates, for a step of the slider.
        apply: Also set the screens and, with `looks`, the cursor, GTK, icons and btop.
        held: A list that gets the files that programs watch. The caller writes them (write_held).
        ctx_out: A dict that gets the tokens, which take 10 ms to build.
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
    if ctx_out is not None:
        ctx_out.update(ctx)
    try:
        manifest = read_toml(TEMPLATES / "manifest.toml")["t"]
    except (OSError, ValueError, KeyError) as e:
        raise Fail(f"Couldn't read templates/manifest.toml, so the colours stay as they are.\n  {e}") from None
    # Render everything before writing anything, so that a faulty template leaves the desktop as it
    # was, not half in the new mode.
    jobs = []
    for item in manifest:
        srcs = item["src"] if isinstance(item["src"], list) else [item["src"]]
        if not full and not set(srcs) & only:
            continue
        try:
            own = {**ctx, **{k: render(str(v), ctx, f"manifest.toml ({k})") for k, v in item.get("with", {}).items()}}
            text = "".join(render((TEMPLATES / s).read_text(), own, s) for s in srcs)
        except OSError as e:
            raise Fail(f"Couldn't read a template, so the colours stay as they are.\n  {e.filename or srcs}: {e.strerror}") from None
        jobs.append((expand(item["out"]), text, srcs))
    written = []
    for out, text, srcs in jobs:
        if held is not None and WATCHED_SRCS & set(srcs):
            # The bar's style goes before its colours, or a reload in between uses the old fade.
            if "waybar-style.css" in srcs:
                held.insert(0, (out, text))
            else:
                held.append((out, text))
            continue
        if write_out(out, text):
            written.append(out)
    # The lock screen's pictures for this mode, or none until they are drawn in the background. The
    # drawing starts only after a full render, and not for each hue in passing. In a switch,
    # apply_mode starts it after saving the mode, which the drawing reads.
    if full or "hyprlock-colors.conf" in only:
        lock_art(pal["mode"][mode], build=full and held is None and not pal["mode"][mode].get("drift"))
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


def write_input_conf() -> bool:
    """Write current/input.conf, the system's keyboard layout, and return whether it changed.

    Hyprland applies it at its next reload. A layout of the user's own belongs in
    ~/.config/hypr/local.conf.
    """
    layout, variant, options = system_keyboard()
    return write_atomic(CURRENT / "input.conf",
                 "# DIGITALIS generated: the system's keyboard layout (GNOME's input sources, else /etc/default/keyboard)\n"
                 f"input:kb_layout = {layout}\ninput:kb_variant = {variant}\ninput:kb_options = {options}\n")
