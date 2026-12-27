"""The environment of a resident widget. Import this first, before `gi`.

- gtk4-layer-shell has to be loaded before libwayland-client, or no window can become a layer. Its
  documentation (linking.md) gives this way for Python: load it with ctypes before `import gi`. With
  LD_PRELOAD instead, every program started from here would inherit it.
- `digitalis` starts the widgets with variables for their own drawing, such as the GPU to use.
  `child_env()` is the environment for everything that a widget starts: an app, a terminal.
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

# What widget_env (lib/digitalis/gpu.py) sets for a widget's own drawing. No program started from a
# widget gets these, by child_env() below or by spawn() in lib/digitalis/proc.py.
WIDGET_ONLY = ("LD_PRELOAD", "GDK_BACKEND", "PYOPENGL_PLATFORM", "VK_DRIVER_FILES", "VK_ICD_FILENAMES",
               "__EGL_VENDOR_LIBRARY_FILENAMES", "DIGITALIS_GDK_DISABLE")

_layer_shell: bool | None = None


def preload_layer_shell() -> bool:
    """Load libgtk4-layer-shell into this process, once. Return False if it isn't installed.

    Each widget decides whether it then runs as an ordinary window or not at all.
    """
    global _layer_shell
    if _layer_shell is None:
        import ctypes                    # takes 1 ms, and every key loads this module
        try:
            ctypes.CDLL("libgtk4-layer-shell.so.0", mode=ctypes.RTLD_GLOBAL)
            _layer_shell = True
        except OSError:
            _layer_shell = False
        # A `digitalis` of an older version may have set the preload. Don't pass it on.
        if "libgtk4-layer-shell" in os.environ.get("LD_PRELOAD", ""):
            os.environ.pop("LD_PRELOAD", None)
    return _layer_shell


def layer_shell():
    """Return gtk4-layer-shell's bindings, or None if they can't be loaded. The log then says why.

    Call it after preload_layer_shell() and after GTK's version is chosen. Without it, a widget
    opens as an ordinary window, or doesn't start.
    """
    import gi
    try:
        gi.require_version("Gtk4LayerShell", "1.0")
        from gi.repository import Gtk4LayerShell
    except (ValueError, ImportError) as e:
        print(f"{Path(sys.argv[0]).stem}: no layer surfaces: {e}", file=sys.stderr, flush=True)
        return None
    return Gtk4LayerShell


def child_env(extra: dict | None = None) -> dict:
    """Return the environment for a program that a widget starts.

    It is this process's without WIDGET_ONLY. If widget_env set the session's GDK_DISABLE aside
    (DIGITALIS_GDK_DISABLE), the program gets the session's.
    """
    env = {k: v for k, v in os.environ.items() if k not in WIDGET_ONLY}
    if "DIGITALIS_GDK_DISABLE" in os.environ:
        env["GDK_DISABLE"] = os.environ["DIGITALIS_GDK_DISABLE"]
    if extra:
        env.update(extra)
    return env


def runtime_dir() -> Path:
    """Return $XDG_RUNTIME_DIR/digitalis.

    In a broken session without that variable, this is a private folder in the user's cache. A name
    in /tmp could be guessed.
    """
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base and Path(base).is_dir():
        return Path(base) / "digitalis"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "digitalis" / "run"


def steady_icons() -> None:
    """Keep a widget on the icon theme that the modes' icon themes are made from.

    Call this as the app starts (activate), when the display is open.

    Each mode selects its own theme, Papirus-Dark with folders in the accent (palette/icons.py). At
    each switch, GTK then looks up every icon again and stops the main loop for 155 to 185 ms, so
    an open widget changed colour after the bar. Only the folders differ, and no widget shows one.
    An application setting isn't overridden by the session's. Another icon theme is followed.
    """
    from gi.repository import Gtk
    st = Gtk.Settings.get_default()
    name = st.get_property("gtk-icon-theme-name") if st else ""
    if not name or not name.startswith("Digitalis-Papirus-"):
        return
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    for root in (Path(data) / "icons", Path.home() / ".icons"):
        try:
            text = (root / name / "index.theme").read_text()
        except OSError:
            continue
        for line in text.splitlines():
            if line.startswith("Inherits="):
                base = line.split("=", 1)[1].split(",")[0].strip()
                if base:
                    st.set_property("gtk-icon-theme-name", base)
                return
        return


def ours() -> None:
    """Give every window of this process the class `digitalis` as it is made, and have it obey performance mode.

    The GTK 4 user sheet (templates/gtk4-apps.css) applies to every GTK 4 program and ranks above
    the sheets of a widget. It gives other programs' windows the desktop's shapes, and leaves out
    windows with this class.
    """
    from gi.repository import Gtk
    tops = Gtk.Window.get_toplevels()

    def mark(tops, at: int, _gone: int, new: int) -> None:
        for i in range(at, at + new):
            w = tops.get_item(i)
            if w is not None:
                w.add_css_class("digitalis")
    tops.connect("items-changed", mark)
    mark(tops, 0, 0, tops.get_n_items())
    _kept.append(tops)
    hold_screens()
    from . import motion                    # late: it loads GTK
    motion.follow()


def hold_screens() -> None:
    """Keep the wl_output of every screen, also of one that is gone, while this process runs.

    GTK releases it when the screen goes, or when the last reference to the monitor does.
    """
    # WORKAROUND(hyprland 0.53, docs/decisions/0023-screens-that-come-back.md): when a screen comes
    # back under its name, Hyprland drops what programs hold of its first object. Releasing that is
    # then a protocol error, which ends the program. Each kept screen costs a few hundred bytes.
    from gi.repository import Gdk
    display = Gdk.Display.get_default()
    if display is None:
        return
    no_format_tables(display)
    screens = display.get_monitors()

    def hold(screens, at: int, _gone: int, new: int) -> None:
        _kept.extend(screens.get_item(i) for i in range(at, at + new))
        free_hidden_windows()
    screens.connect("items-changed", hold)
    hold(screens, 0, 0, screens.get_n_items())
    _kept.append(screens)


def no_format_tables(display) -> None:
    """End GTK's subscription to the compositor's dmabuf formats. It keeps the ones it has.

    Hyprland sends all programs a new table of them each time a real screen comes or goes.
    """
    # WORKAROUND(gtk<4.23.3, docs/decisions/0037-new-format-tables.md): for each table, GTK unmaps the
    # memory page of another object of its own if that lies at the start of one. That ends the program,
    # by chance. The subscription is in no API: it is found by what it consists of, a pointer to the
    # display, the name "default" and the Wayland object. Without a match, nothing happens.
    import ctypes
    from gi.repository import GObject, Gtk
    if (Gtk.get_major_version(), Gtk.get_minor_version(), Gtk.get_micro_version()) >= (4, 23, 3):
        return
    pointer = ctypes.pythonapi.PyCapsule_GetPointer
    pointer.restype, pointer.argtypes = ctypes.c_void_p, (ctypes.py_object, ctypes.c_char_p)
    me = pointer(display.__gpointer__, None)
    wayland = ctypes.CDLL("libwayland-client.so.0")
    wayland.wl_proxy_get_class.restype, wayland.wl_proxy_get_class.argtypes = ctypes.c_char_p, (ctypes.c_void_p,)
    destroy = wayland.wl_proxy_marshal_flags
    destroy.restype, destroy.argtypes = ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32)
    with open("/proc/self/mem", "rb", buffering=0) as mem:          # an address that isn't one is an error here, not a crash

        def words(at: int, n: int) -> tuple[int, ...]:
            try:
                return struct.unpack(f"{n}Q", os.pread(mem.fileno(), 8 * n, at))
            except (OSError, OverflowError, struct.error):
                return (0,) * n
        for info in words(me, GObject.type_query(display.__gtype__).instance_size // 8):
            owner, name, feedback = words(info, 3)
            if owner == me and feedback and words(name, 1) == struct.unpack("Q", b"default\0") and \
                    wayland.wl_proxy_get_class(feedback) == b"zwp_linux_dmabuf_feedback_v1":
                destroy(feedback, 0, None, wayland.wl_proxy_get_version(ctypes.c_void_p(feedback)), 1)     # WL_MARSHAL_FLAG_DESTROY
                ctypes.c_void_p.from_address(info + 16).value = None                                       # GTK destroys it at its end
                return


FILES_MANY = 150           # of 1024. Without the tables, a widget has 20 to 50


def free_hidden_windows() -> None:
    """Close what the graphics driver holds for windows that aren't shown, if that has become much.

    The next opening can take 0.1 s longer, so this isn't done after each change of the screens.
    """
    # WORKAROUND(mesa 26.2, docs/decisions/0037-new-format-tables.md): a hidden window that has drawn
    # with Vulkan keeps a file open for each new format table. A process may have 1024.
    from gi.repository import GLib, Gtk

    def free() -> bool:
        if len(os.listdir("/proc/self/fd")) < FILES_MANY:
            return False
        for w in Gtk.Window.list_toplevels():
            if w.get_realized() and not w.get_visible():
                w.unrealize()
        return False
    GLib.timeout_add_seconds(1, free)


def still_there(monitor) -> bool:
    """Return whether the compositor still has this screen. Call it just before it gets a window.

    A screen that went and returned while this process was busy is another one to Hyprland. A
    window for the first one would end the process (see hold_screens).
    """
    monitor.get_display().sync()
    return monitor.is_valid()


# What must stay referenced: a list model that is freed sends no more signals.
_kept: list = []


def steady_theme() -> None:
    """Keep the GTK theme that the widget started with. This is for widgets that draw none of it.

    Each mode selects its own theme, and IRIDIUM another one about every 5 s. Every GTK process then
    parses it (about 170 KB) and restyles, which stops the main loop for 21 to 35 ms.
    An application setting isn't overridden by the session's. Call this as the app starts.
    """
    from gi.repository import Gtk
    ours()
    st = Gtk.Settings.get_default()
    name = st.get_property("gtk-theme-name") if st else ""
    if name:
        st.set_property("gtk-theme-name", name)


PANEL_THEME = "Digitalis-panels"


def panel_theme() -> None:
    """Keep a widget on Digitalis-panels, whose colours come from the widget's own sheet.

    That theme (palette/gtktheme.py) is Yaru-dark's GTK 4 sheet with a name for each colour of the
    mode. hud.css, menu.css and snap.css define the names, so selections, checks and scrollbars
    follow the mode without the restyle that steady_theme() describes.

    If the session has another GTK theme, or Digitalis-panels isn't written yet, the start theme
    is kept. Call this as the app starts, before its sheet is loaded.
    """
    from gi.repository import Gtk
    ours()
    st = Gtk.Settings.get_default()
    name = st.get_property("gtk-theme-name") if st else ""
    if not name:
        return
    data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    if name.startswith("Digitalis-") and (Path(data) / "themes" / PANEL_THEME / "gtk-4.0" / "gtk.css").is_file():
        name = PANEL_THEME
    st.set_property("gtk-theme-name", name)
