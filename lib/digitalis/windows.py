"""Commands that place windows (halves, equal shares), and those that keep one window per tool."""
from __future__ import annotations

import importlib.util
import os
import shutil
import sys

from .base import HOME, REPO, Fail, usage
from .proc import terminal
from .hypr import hypr_json, hyprctl, in_hyprland, windows_now
from .residents import heard, quick_close, told_already


def opencode_exe() -> str | None:
    """Return OpenCode's command, or None. Its installer uses ~/.opencode/bin, often not in PATH."""
    local = HOME / ".opencode" / "bin" / "opencode"
    return shutil.which("opencode") or (str(local) if os.access(local, os.X_OK) else None)


def place_mod():
    """Return the module widgets/zones/place.py, which the drag zones use too."""
    spec = importlib.util.spec_from_file_location("digitalis_place", REPO / "widgets" / "zones" / "place.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def zones_took_it() -> bool:
    """Return whether the key's word is with the drag zones already. If they hang, they are ended."""
    return told_already() and heard("zones")


def cmd_snap(args: list[str]) -> None:
    """Handle `digitalis snap`: put the focused window in a half of the screen.

    The keys send the word to the drag zones, which run the same code (half_key in place.py). This
    is for when they are off.
    """
    pl = place_mod()
    if len(args) != 1 or args[0] not in pl.HALVES:
        usage("snap")
    if not zones_took_it():
        pl.half_key(args[0])


def cmd_equalize(args: list[str]) -> None:
    """Handle `digitalis equalize`: give the focused workspace's tiled windows equal shares.

    widgets/zones/tiles.py finds the panes and moves the splits. In each row and column, a pane that
    is split the other way counts as one.
    """
    if args:
        usage("equalize")
    if zones_took_it():
        return
    sys.path.insert(0, str(REPO / "widgets" / "zones"))
    tiles = importlib.import_module("tiles")
    if (said := tiles.equalize()) == tiles.OTHER_LAYOUT:
        raise Fail(said)
    print(said)


def toggle_app(cls: str, *cmd: str, close: bool = True, opacity: float | None = None) -> None:
    """Open a tool's only window, or bring it here from another workspace.

    If it is on this workspace, close it, or focus it with `close` False.
    """
    quick_close()
    now = windows_now()
    # Hyprland is busy. The window may be open, and a second one is worse than a lost key press.
    if now is None and in_hyprland():
        return
    mine = [c for c in now or [] if c.get("class") == cls]
    if not mine:
        terminal(*cmd, cls=cls, cwd=HOME, opacity=opacity)
        return
    ws = (hypr_json("activeworkspace") or {}).get("id")
    c = mine[0]
    if c["workspace"]["id"] == ws:
        if close:
            hyprctl("dispatch", "closewindow", f"address:{c['address']}")
        else:
            hyprctl("dispatch", "focuswindow", f"address:{c['address']}")
    else:
        if ws is not None:
            hyprctl("dispatch", "movetoworkspacesilent", f"{ws},address:{c['address']}")
        hyprctl("dispatch", "focuswindow", f"address:{c['address']}")


def cmd_btop(_: list[str]) -> None:
    """Handle `digitalis btop`: open btop's window, or bring it here."""
    # More opaque than other terminals, because it floats: a white page behind it hides the figures.
    toggle_app("digitalis.btop", "btop", close=False, opacity=0.96)


def cmd_agent(args: list[str]) -> None:
    """Handle `digitalis agent`: open OpenCode or Claude Code in a terminal, or bring it here."""
    which = args[0] if args else "opencode"
    exe = {"opencode": opencode_exe() or "opencode",
           "claude": shutil.which("claude") or "claude"}
    if len(args) > 1 or which not in exe:
        usage("agent")
    toggle_app(f"digitalis.{which}", exe[which], close=False)
