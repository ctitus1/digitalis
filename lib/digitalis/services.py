"""What runs while someone is logged in: one record for each program, in the order they start.

Functions of other modules are named as text, so this imports nothing above itself. Every key press
loads it, so it imports only namedtuple.
"""
from collections import namedtuple

Service = namedtuple("Service", (
    "name",         # of NAME.pid, .lock, .off and .log, or another program's
    "script",       # from the root of the repository. "" is another program
    "args",         # started with these, and known by them but for options
    "command",      # what starts it, after `digitalis`
    "start",        # "module:function", if service() in residents.py can't
    "at",           # login (hyprland.conf) | session (cmd_session) | demand
    "setting",      # the switch in state.json without which it doesn't run
    "watched",      # the session's watch starts it again
    "restyle",      # SIGUSR2 has it read the colours again
    "draws",        # it needs a widget's environment (widget_env in gpu.py)
    "socket",       # answers `ping`. The wallpaper's takes `status` instead
    "stop_wait",    # s it has to exit before it is killed
    "loads",        # the folders whose code it runs: a change needs a restart
    "called",       # its name in a sentence. One thing, never several
    "about",
), defaults=("", (), "", "", "demand", "", False, False, False, "", 3.0, (), "", ""))

LIB, COMMON = "lib/digitalis/", "widgets/common/"


def widget(name: str, *others: str, **fields) -> Service:
    """Return the record of a widget that draws. `others` are widgets whose code it also loads."""
    fields = {"command": f"{name} start", "at": "session", "watched": True, "restyle": True, "draws": True, **fields}
    folders = tuple(f"widgets/{folder}/" for folder in (name, *others))
    return Service(name, f"widgets/{name}/{name}.py", loads=(*folders, COMMON), **fields)


def supervisor(name: str, *args: str, **fields) -> Service:
    """Return the record of a `digitalis` command that stays.

    It takes its own lock (single_instance in proc.py).
    """
    return Service(name, "bin/digitalis", args, loads=(LIB, COMMON), **{"command": " ".join(args), **fields})


# The watch looks in this order too. hypridle is first, because without it nothing locks the screen.
SERVICES = (
    Service("hypridle", command="idle apply", start="watch:start_hypridle", at="login", watched=True, called="the idle timer",
            about="Dims, locks and sleeps after a time without input"),
    Service("mako", at="login", called="the program for notifications", about="Notifications"),
    supervisor("bar", "bar", start="watch:start_bar", at="login", watched=True, called="the bar's supervisor",
               about="Runs Waybar, and starts it or the watch again when one ends"),
    Service("waybar", command="bar", at="login", called="the bar", about="The bar"),
    supervisor("peek", "peek", called="the helper for Super+Z", about="Holds the bar over a fullscreen window, from Super+Z on"),
    supervisor("idle", "idle", "watch", command="idle apply", at="login", called="the session's watch",
               about="The session's watch: starts again what has died, and follows the charger, the battery and the screens"),
    supervisor("auth-watch", "auth", "watch", command="auth start", called="the password prompt's supervisor",
               about="Starts the password prompt again when it crashes"),
    # `digitalis session` starts these, on a computer with few processors in turn (wait_turn): first
    # what keeps the focus right, before a menu can open, then the most wanted
    Service("thaw", "widgets/thaw/thaw.py", (), "thaw start", at="session", watched=True, loads=("widgets/thaw/", COMMON),
            called="the helper for frozen terminals", about="Wakes terminals that stay frozen after a change of workspace. Hyprland 0.55 has no need of it"),
    Service("modal", "widgets/common/modal.py", ("watch",), "modal start", at="session", watched=True, loads=(COMMON,),
            called="the keyboard watcher", about="Gives the shortcuts back when a menu dies while it has the keyboard"),
    Service("clip", "widgets/clip/clip.py", (), "clip start", at="session", watched=True, loads=("widgets/clip/", COMMON),
            called="the clipboard keeper", about="Puts what is copied into the history, and keeps it when its program ends"),
    supervisor("drift", "drift", start="switch:drift_start", called="IRIDIUM's motion", about="Moves IRIDIUM's hue, while that is the mode"),
    widget("menu", "keys", command="menus start", socket="menu.sock", stop_wait=2.0, called="the program behind the menus",
           about="The launcher, the cheat sheet and every menu"),
    widget("wall", command="wall on", setting="wall_on", socket="wall.sock", called="the wallpaper", about="The wallpaper"),
    widget("quick", "wall", socket="quick.sock", called="the program behind the bar's panels",
           about="The panels that open from the bar"),
    widget("zones", socket="zones.sock", called="the program behind drag zones and window keys",
           about="Drag zones, the edges of windows, and the shortcuts that move or resize one"),
    widget("overview", "zones", socket="overview.sock", stop_wait=2.0, called="the overview",
           about="The window overview, hidden until Super+Tab"),
    widget("snap", command="shot start", socket="snap.sock", stop_wait=15.0,        # it finishes a recording first
           called="the capture toolbar", about="Screenshots and recordings, hidden until Print Screen"),
    widget("hud", "wall", args=("--hidden",), socket="hud.sock", called="the system console",
           about="The system console, hidden until Super+D"),
    widget("osd", command="osd start", restyle=False,       # it watches palette.json itself
           called="the volume card", about="The card for volume, brightness, the microphone and Caps Lock"),
    # Slow to look for, so after the others: the keyboard's controller, and the password prompt's stand-in
    Service("kbd", "widgets/kbd/kbd.py", command="kbd", start="kbd:kbd_start", at="session", setting="kbd_on", watched=True, restyle=True,
            loads=("widgets/kbd/", COMMON), called="the keyboard lighting", about="The keyboard's lighting"),
    widget("auth", start="residents:auth_start", called="the password prompt", about="The administrator's password prompt"),
    widget("keys", "menu", command="keys", at="demand", watched=False, called="the cheat sheet", about="The cheat sheet, when the menus aren't running"),
    supervisor("lock", "lock", called="the lock screen's supervisor", about="Keeps a lock screen up until the password is right"),
)
SERVICE = {s.name: s for s in SERVICES}
# They are stopped in this order: the bar's is first, because it starts the watch again.
SUPERVISORS = tuple(s.name for s in SERVICES if s.script == "bin/digitalis")
