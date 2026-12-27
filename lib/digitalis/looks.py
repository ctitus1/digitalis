"""What a mode sets besides rendered files: cursor, GTK theme, icons, fonts, X resources, btop.

A setting changes only from a stock value or one that Digitalis set before. What the user has
picked stays, except libadwaita's accent (gtk_looks). A failure here never stops a mode switch.
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import math
import os
import re
import signal
import socket
import subprocess
import sys
import threading
from pathlib import Path

from .base import CONF, REPO, RUN, SELF, backup_once, Fail, hw, usage, write_atomic
from .proc import have, sh, spawn, tell
from .hypr import hypr_ipc, hypr_json, in_hyprland
from .claude import claude_hook, claude_present
from .state import BUILTIN_MODES, DRIFT_MODE, load_state, load_themes, theme_lock
from .palette import load_palette, palette_builder

# Degrees between IRIDIUM's GTK themes: 24 of them, each written once.
DRIFT_GTK = 15
# IRIDIUM's cursor has the same greys at every hue, because a recoloured cursor theme takes 11 MB.
DRIFT_CURSOR = ("#2c2b2b", "#d8d6d4", "#6a6867", "#f2f0ee")
_cursor = None
CURSOR_SIZE = 24                                # GNOME's default for cursor-size
CURSOR_SIZES = (16, 96)                         # the range taken from there, and Bibata's pictures


def cursor_tool():
    """Return the module palette/cursor.py, which recolours Bibata into the mode's cursor theme."""
    global _cursor
    if _cursor is None:
        spec = importlib.util.spec_from_file_location("digitalis_cursor", REPO / "palette" / "cursor.py")
        _cursor = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_cursor)
    return _cursor


def cursor_size(now: dict | None = None) -> int:
    """Return the pointer's size in pixels at scale 1: GNOME's setting cursor-size, as GTK apps have it. Takes 2 ms.

    `now` is an answer of interface_now, for a caller that has asked already.
    """
    try:
        return max(CURSOR_SIZES[0], min(CURSOR_SIZES[1], int((interface_now(("cursor-size",)) if now is None else now).get("cursor-size", ""))))
    except ValueError:
        return CURSOR_SIZE


def cursor_scale(outs: list[dict] | None = None) -> int:
    """Return how many pixels of a picture Hyprland takes for one of the pointer's size: the largest scale, rounded up.

    So a size above 96 divided by this is drawn no larger. `outs` is an answer of `hyprctl monitors`.
    """
    outs = hypr_json("monitors") if outs is None else outs
    return max((math.ceil(o.get("scale") or 1) for o in outs or () if not o.get("disabled")), default=1)


def cursor_large(outs: list[dict] | None = None, size: int = 0) -> bool:
    """Return whether a pointer of this size, or of the present one, needs a theme with the large pictures."""
    cur, shown = cursor_tool(), cursor_shown()[0]
    if outs is None and not (outs := hypr_json("monitors")) and shown and not size:        # no answer: as it is
        return shown.endswith(cur.LARGE)
    return (size or cursor_size()) * cursor_scale(outs or []) > max(cur.SIZES)


def cursor_follow(outs: list[dict]) -> None:
    """After a change of the screens, have the pointer made with the large pictures, or without, if that has changed."""
    shown = cursor_shown()[0]
    if outs and shown and cursor_large(outs) != shown.endswith(cursor_tool().LARGE):
        spawn(sys.executable, SELF, "cursor", log=RUN / "cursor.log")


def make_cursor(size: int) -> None:
    """Build the theme that a pointer of this size needs, and link it. Takes up to 0.6 s.

    Before GNOME's setting changes: GTK 3 programs load the theme then, and not again.
    """
    with contextlib.suppress(Exception):             # without it, the old one stays
        cur, large = cursor_tool(), cursor_large(size=size)
        if cur.available() and cur.built(name := cur.build(*cursor_colours(load_palette()["mode"][load_state()["mode"]]), large)):
            link_cursor(name, large)


def link_cursor(name: str, large: bool) -> None:
    """Have programs that start from now on take this theme, and prune the others but those of the built-in modes."""
    cur, modes = cursor_tool(), load_palette()["mode"]
    cur.link_current(name, pinned={cur.theme_name(*cursor_colours(modes[b]), large) for b in BUILTIN_MODES if b in modes})


def cursor_colours(m: dict) -> tuple[str, str, str, str]:
    """Return four colours: body, edge, and the darkest and lightest shade of the spinner."""
    if m.get("drift"):
        return DRIFT_CURSOR
    return m["n4"], m["primary"], m["a7"], m["a11"]


def apply_cursor(m: dict, large: bool | None = None) -> None:
    """Show the mode's cursor. If it isn't built yet, build it in the background and show it then.

    A build takes about 0.3 s, and twice that with the `large` pictures. Without a word on these, the
    cursor that is shown decides, so that a mode switch doesn't wait for Hyprland. On any failure the cursor stays as it is.
    """
    try:
        cur = cursor_tool()
        if not cur.available():
            return
        cols, shown = cursor_colours(m), cursor_shown()[0]
        if large is None:
            large = shown.endswith(cur.LARGE) if shown else cursor_large()
        name = cur.theme_name(*cols, large)
        if not cur.built(name):
            spawn(sys.executable, SELF, "cursor", "--build", *cols, log=RUN / "cursor.log")
            return
        link_cursor(name, large)
    except Exception:  # noqa: BLE001 (a cursor is never worth a failed mode switch)
        return
    # Hyprland takes about 7 ms to load the theme, so the switch doesn't wait for it. Never send one
    # that is already shown, as in IRIDIUM: it warps the pointer (recursor), and the app under it
    # gets a leave and an enter event.
    if in_hyprland() and cursor_shown() != (name, size := cursor_size()):
        threading.Thread(target=show_cursor, args=(name, size)).start()
    if have("gsettings"):
        # GTK apps get one stable name, a link to the current theme, and it is set once. With a new
        # name, every GTK app loads its cursors again, and GTK 3 goes on using those of the theme it
        # has freed: Waybar crashed in _gdk_wayland_cursor_get_buffer. For the same reason
        # cursor:sync_gsettings_theme is off in hyprland.conf.
        key = "org.gnome.desktop.interface cursor-theme"
        stock = "|".join(f"\"'{t}'\"" for t in ("", *CURSOR_STOCK))
        spawn("sh", "-c", f"""case "$(gsettings get {key})" in "'{cur.STABLE}'") ;; {stock}|"'{cur.STABLE}"*) gsettings set {key} {cur.STABLE} ;; esac""")


CURSOR_STOCK = ("Adwaita", "Yaru", "default", "Bibata-Modern-Classic")      # the last is what install/link.sh sets without a built one
CURSOR_SHOWN = RUN / "cursor.shown"          # what show_cursor last gave this Hyprland


def cursor_shown() -> tuple[str, int]:
    """Return the theme and the size that this Hyprland was last given, or ("", 0)."""
    try:
        sig, name, size = CURSOR_SHOWN.read_text().split(" ")
        return (name, int(size)) if sig == os.environ.get("HYPRLAND_INSTANCE_SIGNATURE", "") else ("", 0)
    except (OSError, ValueError):
        return "", 0


def show_cursor(name: str, size: int) -> None:
    """Give Hyprland the cursor theme, then have the pointer drawn again.

    Hyprland loads it in about 7 ms on the thread that draws. It gets only the part that it needs
    (cursor.py, for_hyprland).
    """
    # WORKAROUND(hyprland<0.57, hyprwm/Hyprland#16036): a new theme is drawn only when an app asks
    # for another shape, so a resting pointer would keep the old colours. The panels' process does
    # that on SIGUSR1, because the pointer may be over one of them. Without it, this process does.
    try:
        cur = cursor_tool()
        given = cur.for_hyprland(name) if cur.built(name) else name      # the slider's own is small already
        if "ok" not in hypr_ipc(f"setcursor {given} {size}", timeout=10):
            return
        write_atomic(CURSOR_SHOWN, f"{os.environ.get('HYPRLAND_INSTANCE_SIGNATURE', '')} {name} {size}")
        if not tell("quick", signal.SIGUSR1):
            from common import recursor
            recursor.kick()
    except Exception:  # noqa: BLE001 - a cursor is never worth a failed switch
        pass


def apply_cursor_live(m: dict) -> None:
    """Show the slider's hue in the arrow, hand and text cursors, which takes 2 ms to build.

    The whole theme follows when the slider settles.
    """
    try:
        cur = cursor_tool()
        if not cur.available() or not in_hyprland():
            return
        name = cur.build_live(*cursor_colours(m), cursor_shown()[0].endswith(cur.LARGE))
    except Exception:  # noqa: BLE001
        return
    show_cursor(name, cursor_shown()[1] or cursor_size())


def apply_font_rendering() -> None:
    """Set GNOME's font rendering from "automatic" to "manual", so that GTK 4 hints its metrics.

    With "automatic", GTK 4 ignores gtk-hint-font-metrics of the rendered settings.ini. At a scale
    of 1.25 its glyphs then stand between pixels, and horizontal strokes thin to a third. Running
    apps follow at once.
    """
    if not have("gsettings"):
        return
    r = sh("gsettings", "get", "org.gnome.desktop.interface", "font-rendering", capture=True)
    if r and r.returncode == 0 and r.stdout.strip() == "'automatic'":
        spawn("gsettings", "set", "org.gnome.desktop.interface", "font-rendering", "manual")


def apply_fonts() -> None:
    """Set GTK's interface, document and monospace fonts to the palette's.

    GNOME's default, Adwaita Sans, isn't installed on Ubuntu, and GTK would fall back to Noto Sans.
    """
    try:
        f = load_palette()["fonts"]
    except Exception:  # noqa: BLE001 (fonts are never worth a failed login or mode switch)
        return
    stock = ("Adwaita Sans 11", "Adwaita Sans 12", "Cantarell 11", "Ubuntu 11", "Ubuntu Sans 11", "Ubuntu Sans 12")
    take_over("font-name", f"{f['ui']} {f['size']}", f["ui"], stock)
    take_over("document-font-name", f"{f['ui']} {f['size']}", f["ui"], stock)
    take_over("monospace-font-name", f"{f['mono']} {f['size']}", f["mono"],
              ("Adwaita Mono 11", "Monospace 11", "Source Code Pro 10", "Ubuntu Mono 13", "Ubuntu Sans Mono 11", "Ubuntu Sans Mono 13"))


BUTTONS_KEY = ("org.gnome.desktop.wm.preferences", "button-layout")
BUTTONS_NONE = "appmenu:"                           # no buttons in the app's own header bar
BUTTONS_STOCK = ("appmenu:close", ":close", "close:", ":minimize,maximize,close", "close,minimize,maximize:")
BUTTONS_OURS = (BUTTONS_NONE, BUTTONS_STOCK[0])
# The user's own layout, or "(default)", while a Hyprland session has set another. install.sh and uninstall.sh use it too.
BUTTONS_KEPT = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "digitalis/window-buttons"


def title_bars_on() -> bool:
    """Return whether install/plugins.sh has switched the title bars (hyprbars) on."""
    try:
        return any(line.split("#")[0].strip().endswith("libhyprbars.so")
                   for line in (CONF / "hypr" / "plugins.conf").read_text().splitlines())
    except OSError:
        return False


def apply_window_buttons() -> None:
    """Take the close button out of apps' own header bars while windows have title bars.

    Apps that draw a header bar, such as Files, would show a second one right under the title
    bar's. GTK apps follow the setting while they run. Without title bars, the button comes back.
    GNOME's windows have only the buttons that this setting names, so it changes for Hyprland alone.
    """
    if not in_hyprland():
        give_buttons_back()
        return
    if not have("gsettings"):
        return
    r = sh("gsettings", "get", *BUTTONS_KEY, capture=True)
    now = r.stdout.strip().strip("'") if r and r.returncode == 0 else ""
    want = BUTTONS_NONE if title_bars_on() else BUTTONS_STOCK[0]
    if now != want and now in (BUTTONS_NONE, *BUTTONS_STOCK):
        if now not in BUTTONS_OURS or not BUTTONS_KEPT.exists():
            r = sh("dconf", "read", f"/{'/'.join(BUTTONS_KEY).replace('.', '/')}", capture=True)
            if not r or r.returncode:
                return
            try:
                write_atomic(BUTTONS_KEPT, (r.stdout.strip() or "(default)") + "\n")
            except OSError:
                return                                  # without a note of theirs, theirs stays
        spawn("gsettings", "set", *BUTTONS_KEY, want)


def give_buttons_back() -> None:
    """Set the button layout that the user had before a Hyprland session changed it, unless they have changed it since."""
    try:
        theirs = BUTTONS_KEPT.read_text().strip()
    except OSError:
        return
    r = sh("gsettings", "get", *BUTTONS_KEY, capture=True)
    if not r or r.returncode:
        return
    if r.stdout.strip().strip("'") in BUTTONS_OURS:
        r = sh("gsettings", *(("reset", *BUTTONS_KEY) if theirs == "(default)" else ("set", *BUTTONS_KEY, theirs)))
        if not r or r.returncode:
            return
    BUTTONS_KEPT.unlink(missing_ok=True)


def cursor_theme_name() -> str:
    """Return the cursor theme's name for apps: the stable link, or Bibata until that exists.

    A mode switch points the link to another build.
    """
    try:
        stable = cursor_tool().ICONS / cursor_tool().STABLE
        if (stable / "cursors" / "left_ptr").exists():
            return stable.name
    except Exception:  # noqa: BLE001
        pass
    return "Bibata-Modern-Classic"


def apply_x_resources() -> None:
    """Give X11 apps their cursor and scale through the X server's resources.

    Steam and Java programs read them there, also in a sandbox that drops XCURSOR_THEME. Without a
    theme, Steam shows X's old core cursors. Xft.dpi tells apps the scale, because
    xwayland:force_zero_scaling leaves the scaling to them. That is the built-in screen's scale, or
    the largest one. Only apps that start afterwards read this. Doesn't wait for xrdb.
    """
    if not in_hyprland() or not have("xrdb") or not os.environ.get("DISPLAY"):
        return
    lines = [f"Xcursor.theme: {cursor_theme_name()}", f"Xcursor.size: {cursor_size()}"]
    zero = hypr_json("getoption xwayland:force_zero_scaling") or {}
    mons = hypr_json("monitors") or []
    if zero.get("int") and mons:
        try:
            scale = next((float(m["scale"]) for m in mons if str(m.get("name", "")).startswith(hw().PANEL_CONNECTORS)),
                         max(float(m["scale"]) for m in mons))
            lines.append(f"Xft.dpi: {round(96 * scale)}")
        except (KeyError, TypeError, ValueError):
            pass
    try:
        p = subprocess.Popen(["xrdb", "-merge"], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True, text=True)
        p.stdin.write("".join(f"{x}\n" for x in lines))
        p.stdin.close()                                 # don't wait: XWayland may still be starting
    except OSError:
        pass


# The profile folders of Chromium-based browsers, under ~/.config
BROWSER_DIRS = ("BraveSoftware/Brave-Browser", "BraveSoftware/Brave-Browser-Beta", "BraveSoftware/Brave-Browser-Nightly",
                "google-chrome", "google-chrome-beta", "chromium", "microsoft-edge", "vivaldi")


def apply_browser_title_bars() -> None:
    """Have Brave and Chrome use the desktop's title bar instead of a frame of their own.

    This is their setting "Use system title bar and borders", one key in a profile's Preferences.
    The browser writes that file while it runs, so change it only while the browser is closed. A
    choice made in the browser stays, because the key is set only where it is missing.
    """
    if not title_bars_on():
        return
    for d in BROWSER_DIRS:
        root = CONF / d
        try:
            if not root.is_dir() or (root / "SingletonLock").is_symlink() and browser_running(root):
                continue
            prefs = [root / "Default" / "Preferences", *root.glob("Profile */Preferences")]
        except OSError:
            continue
        for f in prefs:
            try:
                text = f.read_text()
                if '"custom_chrome_frame"' in text:
                    continue
                data = json.loads(text)
                if not isinstance(data, dict) or not isinstance(data.setdefault("browser", {}), dict):
                    continue
                data["browser"]["custom_chrome_frame"] = False
                write_atomic(f, json.dumps(data, separators=(",", ":"), ensure_ascii=False), mode=0o600)
            except (OSError, ValueError):
                continue


def browser_running(root: Path) -> bool:
    """Return whether the browser that owns this profile folder is running on this machine.

    SingletonLock is a link named HOST-PID, and stays behind when the browser is killed.
    """
    try:
        host, _, pid = os.readlink(root / "SingletonLock").rpartition("-")
        return host == socket.gethostname() and Path(f"/proc/{int(pid)}").exists()
    except (OSError, ValueError):
        return False


IFACE = "org.gnome.desktop.interface"
GTK_STOCK = ("Adwaita", "Adwaita-dark", "Yaru", "Yaru-dark")   # the defaults of GNOME and Ubuntu


def interface_now(keys: tuple[str, ...] = ("gtk-theme", "icon-theme", "cursor-theme")) -> dict[str, str]:
    """Return GNOME's interface settings. A key at its default is missing.

    `dconf dump` reads all of them in 2 ms. Without dconf, gsettings reads `keys`, 4 ms for each.
    """
    out: dict[str, str] = {}
    if have("dconf"):
        r = sh("dconf", "dump", "/org/gnome/desktop/interface/", capture=True)
        for line in (r.stdout.splitlines() if r and r.returncode == 0 else ()):
            k, eq, v = line.partition("=")
            if eq and not line.startswith("["):
                out[k.strip()] = v.strip().strip("'")
        return out
    for k in keys if have("gsettings") else ():
        r = sh("gsettings", "get", IFACE, k, capture=True)
        if r and r.returncode == 0:
            out[k] = r.stdout.strip().strip("'")
    return out


def taken(now: dict[str, str], key: str, name: str, ours: str, stock: tuple[str, ...]) -> bool:
    """Return whether to set a GNOME setting to `name`.

    That is so if the present value differs and is in `stock`, or starts with the prefix of
    the names that Digitalis itself uses, the fourth argument. A theme the user picked stays.
    """
    cur = now.get(key, "")
    return cur != name and (cur in ("", *stock) or cur.startswith(ours))


def interface_set(changes: dict[str, str]) -> threading.Thread | None:
    """Set GNOME interface settings in one dconf change, so that GTK apps restyle only once.

    Return the thread that writes, for a caller that must not read the old value back. None if
    there is nothing to set, or without dconf.
    """
    if not changes:
        return None
    if not have("dconf"):
        for k, v in changes.items():
            spawn("gsettings", "set", IFACE, k, v)
        return None
    text = "[/]\n" + "".join("{}='{}'\n".format(k, v.replace("\\", "\\\\").replace("'", "\\'")) for k, v in changes.items())

    def load() -> None:
        sh("dconf", "load", "/org/gnome/desktop/interface/", input=text)
    t = threading.Thread(target=load)
    t.start()
    return t


def interface_confirm(changes: dict[str, str]) -> None:
    """Read GNOME's settings back, and set again what wasn't taken.

    Call it after waiting for interface_set. `dconf load` can fail, or be cut off after 5 s behind a
    busy disk, and GTK apps would then keep the old mode until the next switch. Blocks for 2 ms, or
    for up to 10 s if something has to be set again.
    """
    if not changes or not have("dconf"):
        return
    now = interface_now()
    again = {k: v for k, v in changes.items() if now.get(k) != v}
    if again:
        print(f"digitalis: GNOME hadn't taken these settings, so they're set once more: {', '.join(again)}", file=sys.stderr, flush=True)
        t = interface_set(again)
        if t:
            t.join(10)


def take_over(key: str, name: str, ours: str, stock: tuple[str, ...]) -> None:
    """Set a GNOME interface setting to `name`, unless the user has picked another (taken)."""
    if taken(interface_now((key,)), key, name, ours, stock):
        interface_set({key: name})


def gtk_looks(mode: str, m: dict, now: dict[str, str]):
    """Write the mode's GTK theme, and return the settings that select it and its icons.

    Nothing shows until the caller passes them to interface_set. Writing takes about 10 ms.

    Returns:
        The changes, and a function that removes unused themes, or None. Call it once the
        settings are in place, because apps still use the old theme before.
    """
    changes: dict[str, str] = {}
    try:
        gt = gtk_tool()
        # libadwaita apps load no theme. GNOME's accent-color selects the mode for them, by one of
        # ten names (docs/decisions/0034-libadwaita-accent.md). Set it whatever it was: every name
        # stands for a mode, so an accent of the user's own would only show as another mode.
        accent = gt.adw_slot(mode, m, palette_builder())
        if now.get("accent-color") != accent:
            changes["accent-color"] = accent
        slot, tm = mode, m
        if m.get("drift"):
            # A running app restyles only for a new theme name, and one for each degree would make
            # 360 themes of 0.5 MB. So IRIDIUM has one for every DRIFT_GTK degrees.
            q = round(m["hue"] / DRIFT_GTK) * DRIFT_GTK % 360
            tm = palette_builder().custom_mode(mode, q)
            slot = f"{mode}-{q}"
        elif mode == "custom" and now.get("gtk-theme") == gt.PREFIX + mode:
            # For the same reason, the custom hue alternates between two names.
            slot = mode + "-b"
        name = gt.write(slot, tm, palette_builder(), icons=mode_icons(m, now), accent=accent)
        # The theme that the bar and the panels keep. Reads one line of each part if it is there.
        with contextlib.suppress(OSError):
            gt.write_panels(palette_builder())
        if name and taken(now, "gtk-theme", name, gt.PREFIX, GTK_STOCK):
            changes["gtk-theme"] = name
        # The themes that a mode can still select. Others, of removed modes and old custom hues, go.
        keep = {*BUILTIN_MODES, *load_themes(sure=True)["saved"], "custom", "custom-b",
                *(f"{DRIFT_MODE}-{q}" for q in range(0, 360, DRIFT_GTK))} - {DRIFT_MODE}

        def prune() -> None:
            try:
                gt.prune(keep=keep, spare=slot)
            except OSError:
                pass
    except Exception:  # noqa: BLE001 (never worth a failed mode switch)
        prune = None
    # GTK apps follow the icon theme while they run. Qt apps read the name from their rendered
    # config. Building it takes about 20 ms, because it is only links.
    icons = mode_icons(m, now)
    if icons != ICONS_STOCK and taken(now, "icon-theme", icons, icons_tool().PREFIX, (ICONS_STOCK,)):
        changes["icon-theme"] = icons
    return changes, prune


_gtk = None


def gtk_tool():
    """Return the module palette/gtktheme.py: the GTK theme, and libadwaita's accent table."""
    global _gtk
    if _gtk is None:
        spec = importlib.util.spec_from_file_location("digitalis_gtktheme", REPO / "palette" / "gtktheme.py")
        _gtk = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_gtk)
    return _gtk


def apply_gtk_theme(mode: str, m: dict) -> None:
    """Select the mode's GTK theme and icons in one change, and wait for it (gtk_looks)."""
    changes, prune = gtk_looks(mode, m, interface_now())
    t = interface_set(changes)
    if t:
        t.join(5)
    interface_confirm(changes)
    if prune:
        prune()


_icons = None
ICONS_STOCK = "Papirus-Dark"


def icons_tool():
    """Return the module palette/icons.py, which gives Papirus-Dark another folder colour."""
    global _icons
    if _icons is None:
        spec = importlib.util.spec_from_file_location("digitalis_icons", REPO / "palette" / "icons.py")
        _icons = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_icons)
    return _icons


def icon_theme(m: dict, build: bool = False) -> str:
    """Return the icon theme for a mode: Papirus-Dark with folders in the colour nearest the accent.

    Plain Papirus-Dark until it exists, or without Papirus. With `build`, it is built now, which
    takes about 20 ms.
    """
    try:
        ic = icons_tool()
        colour = ic.nearest(m["primary"], palette_builder())
        if not colour:
            return ICONS_STOCK
        name = ic.theme_name(colour)
        if build and not ic.built(name):
            ic.build(colour)
        return name if ic.built(name) else ICONS_STOCK
    except Exception:  # noqa: BLE001 (icons are never worth a failed mode switch)
        return ICONS_STOCK


_drift_icons: str | None = None


def mode_icons(m: dict, now: dict[str, str] | None = None, build: bool = True) -> str:
    """Return the icon theme that a mode sets. IRIDIUM keeps the one it finds.

    A new icon theme blocks every GTK 4 app for 140 to 190 ms while GTK loads Papirus, so IRIDIUM
    must not change it as its hue moves. It picks one only if none from Digitalis is set yet. The
    answer is kept for the life of this process, which for the glide is as long as IRIDIUM lasts.

    Args:
        now: GNOME's settings from interface_now, if the caller has them.
    """
    global _drift_icons
    if not m.get("drift"):
        return icon_theme(m, build=build)
    if _drift_icons is None:
        cur = (now if now is not None and "icon-theme" in now else interface_now(("icon-theme",))).get("icon-theme", "")
        try:
            ours = cur.startswith(icons_tool().PREFIX) and icons_tool().built(cur)
        except Exception:  # noqa: BLE001 (as icon_theme)
            ours = False
        _drift_icons = cur if ours else icon_theme(m, build=build)
    return _drift_icons


BTOP_THEME = "digitalis"


def apply_btop() -> None:
    """Name the rendered theme in btop.conf, and let the terminal's background show through.

    Every other line stays as it is. Without a btop.conf, write one of two lines, and btop adds
    the rest when it exits. A theme that the user picked stays.
    """
    conf = CONF / "btop" / "btop.conf"
    try:
        text = conf.read_text()
    except (OSError, ValueError):
        text = None
    want = {"color_theme": f'"{BTOP_THEME}"', "theme_background": "False"}
    if text is None:
        if not have("btop"):
            return
        new = ("#? Config file for btop. DIGITALIS wrote these two lines; btop adds its other settings when it exits.\n\n"
               + "".join(f"{k} = {v}\n" for k, v in want.items()))
    else:
        cur = re.search(r"^color_theme\s*=\s*(.*)$", text, re.M)
        now = cur.group(1).strip().strip('"') if cur else "Default"
        if now not in ("", "Default", BTOP_THEME) and Path(now).name != f"{BTOP_THEME}.theme":
            return
        new = text
        for k, v in want.items():
            line = re.compile(rf"^{k}\s*=.*$", re.M)
            new = line.sub(f"{k} = {v}", new, count=1) if line.search(new) else new.rstrip("\n") + f"\n{k} = {v}\n"
        if new != text:
            backup_once(conf)
    try:
        write_atomic(conf, new)
    except OSError:
        pass


EDITOR_SCHEME = "digitalis"


def editor_scheme(mode: str) -> str:
    """Return the ID of a mode's colour scheme for editors (templates/sourceview.xml).

    Only a built-in mode has its own. An editor reads the schemes once, so one saved while it runs
    would be unknown to it, and it would fall back to GNOME's colours.
    """
    return f"digitalis-{mode}" if mode in BUILTIN_MODES and mode != DRIFT_MODE else EDITOR_SCHEME


def apply_editor_scheme(mode: str) -> None:
    """Select a mode's colour scheme in Text Editor and gedit, unless the user has picked another.

    A running one follows to a built-in mode. For any other it shows the colours of its start.
    """
    if not have("gsettings"):
        return
    want = editor_scheme(mode)
    for schema, key, stock in (("org.gnome.TextEditor", "style-scheme", ("Adwaita", "Yaru", "Yaru-dark")),
                               ("org.gnome.gedit.preferences.editor", "scheme", ("tango", "Yaru", "Yaru-dark"))):
        r = sh("gsettings", "get", schema, key, capture=True)       # fails if the editor isn't installed
        now = r.stdout.strip().strip("'") if r and r.returncode == 0 else ""
        if now != want and (now in stock or now == EDITOR_SCHEME or now.startswith(EDITOR_SCHEME + "-")):
            sh("gsettings", "set", schema, key, want)


def apply_looks(mode: str, m: dict) -> None:
    """Set everything in this module for a mode, except the editors' scheme."""
    apply_cursor(m)
    apply_gtk_theme(mode, m)
    apply_fonts()
    apply_window_buttons()
    apply_browser_title_bars()
    apply_x_resources()
    apply_btop()


def write_looks(mode: str, m: dict) -> None:
    """Make a mode's icons, GTK theme and pointer, and select none of them.

    That is for a home without a running desktop. Its next login selects them (apply_looks).
    """
    icon_theme(m, build=True)
    gtk_looks(mode, m, {})
    with contextlib.suppress(Exception):             # without the pointer, the old one stays
        cur = cursor_tool()
        if cur.available():
            name = cur.build(*cursor_colours(m), cursor_large())
            if cur.built(name):
                cur.link_current(name)


def cmd_apply(args: list[str]) -> None:
    """Handle `digitalis apply`: set what a mode sets besides files, building what is missing.

    The installer runs it after `digitalis render`. A mode switch and the login do this themselves.
    """
    if args:
        usage("apply")
    with theme_lock():                   # it may rename the mode (settle_names)
        mode = load_state(sure=True)["mode"]
    m = load_palette(sure=True)["mode"][mode]
    icon_theme(m, build=True)
    apply_looks(mode, m)
    apply_editor_scheme(mode)
    with contextlib.suppress(OSError):
        if claude_present():
            claude_hook(True)            # updates the script's path if the repository has moved


def cmd_cursor(args: list[str]) -> None:
    """Handle `digitalis cursor`: build the mode's cursor if needed, and show it.

    A render starts `--build BODY EDGE LO HI` in the background. That one is shown only if its
    colours are still the mode's when it is done.
    """
    cur = cursor_tool()
    hexes = all(re.fullmatch(r"#[0-9a-fA-F]{6}", a) for a in args[1:])
    if args[:1] == ["--build"] and len(args) == 5 and hexes:
        cols = tuple(args[1:5])
    elif args in ([], ["status"]):
        cols = cursor_colours(load_palette(sure=True)["mode"][load_state(sure=True)["mode"]])
    else:
        usage("cursor")
    if args[:1] == ["status"]:
        name = cur.theme_name(*cols, cursor_large())
        print(f"{name}  {'built' if cur.built(name) else 'not built'}  body {cols[0]} edge {cols[1]}"
              f"  source {'ok' if cur.available() else 'missing: ' + str(cur.SRC)}")
        return
    if not cur.available():
        raise Fail(f"The theme the pointer is made from isn't installed.\n  sudo apt install bibata-cursor-theme\n  Digitalis looks in {cur.SRC}")
    name = cur.build(*cols, large := cursor_large())
    if not cur.built(name):
        raise Fail("The pointer for this mode wasn't built.\n  digitalis cursor status shows what it's made from.")
    now = load_palette(sure=True)["mode"][load_state(sure=True)["mode"]]
    # If the mode changed during the build, that switch applies its own cursor.
    if cursor_colours(now) == cols:
        apply_cursor(now, large)
        if in_hyprland():
            # For programs started from now on. The next render writes the same into env.conf.
            with contextlib.suppress(OSError):
                hypr_ipc("[[BATCH]]" + " ; ".join(f"keyword env {k},{cursor_size()}" for k in ("XCURSOR_SIZE", "HYPRCURSOR_SIZE")), timeout=10)
            apply_x_resources()
    print(name)
