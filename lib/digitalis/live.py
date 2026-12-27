"""The hue slider while it moves (`digitalis theme live`), and the steps of IRIDIUM's glide.

Each hue goes at once to the surfaces that restyle in a few milliseconds (LiveHue.fast). The
terminals (LiveHue.apps) and GTK apps (LiveHue.gtk) follow less often. A full mode switch comes
when the slider is released.

Design: docs/develop/mode-switch.md#continuous-colour-changes
"""
from __future__ import annotations

import os
import re
import select
import signal
import sys
import threading
import time

from .base import RUN, Fail
from .proc import elsewhere, pids_named, sh, signal_pids, tell
from .hypr import hypr_ipc, in_hyprland
from .state import DRIFT_MODE, fragment_lock, load_state, load_themes, save_themes, set_custom, state_change, theme_lock
from .palette import bar_mode, load_palette, palette_builder
from .looks import apply_cursor_live, gtk_looks, gtk_tool, interface_confirm, interface_now, interface_set
from .own import Entry, entries
from .render import PREVIEW_SRCS, render_all, write_held
from .switch import WIDGETS_THEMED, apply_mode, btop_reloads, hypr_colour_keywords, perf_keywords, reload_apps, themed_apps

from common.protocol import BAR_MODE

# ───────────────────────────────────────────────────────────── the custom slider, live
LIVE_FRAME_S = 0.025      # between two hues for the quick surfaces
LIVE_APPS_S = 0.1         # between two reloads of terminals, editors and mako
LIVE_IDLE_S = 120         # `theme live` ends after this long without a hue
KW_FULL_S = 1.0           # all of the hue's keywords are sent at least this often
ADW_LIVE_S = 0.3          # between two changes of libadwaita's accent (adw_start)
# GTK apps get a new theme when the hue is this far from the last, at most this often, and only once
# the slider has rested this long (gtk_live_due).
GTK_LIVE_DEG = 10
GTK_LIVE_S = 0.8
GTK_LIVE_REST_S = 0.15
MAKO_CARDS_S = 5.0        # between reloads of mako with a card up: each remakes it


def mako_cards() -> int:
    """Return how many notifications mako shows, or 1 if it doesn't say.

    With none, a reload redraws nothing on the screen.
    """
    r = sh("busctl", "--user", "call", "org.freedesktop.Notifications", "/fr/emersion/Mako", "fr.emersion.Mako",
           "ListNotifications", capture=True, timeout=1)
    m = re.match(r"aa\{sv\} (\d+)", r.stdout) if r and r.returncode == 0 else None
    return int(m.group(1)) if m else 1


def follows_live(e: Entry) -> bool:
    """Return whether a file is written for each step of a hue, while its program runs.

    That is what a program watches or is signalled to read. The rest waits for the next full switch:
    IRIDIUM would write 230 KB a second all day. So does a program that a command tells, except
    mako, whose reloads are held back here.
    """
    return bool(e.app and e.reload) and (isinstance(e.reload, str) or "mako" in e.srcs)


class LiveHue:
    """The hue in motion, for the slider or for IRIDIUM.

    Each method takes theme_lock without waiting, and returns False if another change holds it.
    What takes longer than these steps is left to the full switch at the end: the icons, the whole
    cursor theme and Hyprland's reload.
    """

    def __init__(self, mode: str = "custom") -> None:
        self.mode = mode                        # custom for the slider, or IRIDIUM's (drift_glide)
        self.key = "rainbow" if mode == DRIFT_MODE else "hue"
        self.gone = False                       # IRIDIUM only: another mode was picked, so stop
        self.fast_hue: int | None = None        # on the quick surfaces
        self.apps_hue: int | None = None        # in the terminals
        self.apps_at = 0.0
        self.pids: dict[str, list[int]] = {}
        self.pids_at = -1e9
        self.btop = False
        self.mako_at = -1e9                     # the last reload
        self.accent: str | None = None          # GNOME's accent-color, as last set or read here
        self.accent_at = -1e9
        self.gtk_hue: int | None = None         # the slider's hue that GTK apps have
        self.gtk_at = -1e9
        self.kw_sent: dict[str, str] = {}       # Hyprland's colour keywords as last sent, by option
        self.kw_at = -1e9                       # when all of them were last sent

    def procs(self) -> dict[str, list[int]]:
        now = time.monotonic()
        if now - self.pids_at > 2:
            self.pids, self.pids_at = pids_named(*themed_apps()), now
            self.btop = bool(self.pids.get("btop")) and btop_reloads()
        return self.pids

    def _ours(self) -> bool:
        """Return whether this hue may be applied. The caller holds the lock.

        IRIDIUM's only while it is still the mode, or its next step would undo a switch. The
        slider's always.
        """
        if self.mode == DRIFT_MODE and load_state(sure=True)["mode"] != DRIFT_MODE:
            self.gone = True
        return not self.gone

    def fast(self, hue: int) -> bool:
        """Show a hue on the surfaces that restyle in milliseconds. False if the lock was taken.

        The order is that of apply_mode: files first, then borders, bar and signals together.
        """
        with theme_lock(wait=False) as mine:
            if not mine or not self._ours():
                return False
            th = load_themes(sure=True)
            before = dict(th)
            # From a mode of your own, the slider goes on with that mode's background.
            if self.key == "hue" and (left := th["saved"].get(load_state(sure=True)["mode"])):
                set_custom(th, left)
            th[self.key] = hue
            if th != before:
                save_themes(th)
            with state_change() as st:
                switched = st["mode"] != self.mode
                st["mode"] = self.mode
                fx = st["fx"]
            held: list = []
            ctx: dict = {}
            render_all(self.mode, quiet=True, only=PREVIEW_SRCS, live=True, held=held, ctx_out=ctx)
            if elsewhere():
                write_held(held)
                self.fast_hue = hue
                return True
            m = load_palette(sure=True)["mode"][self.mode]
            # The tab's words don't depend on the hue, and each change makes Waybar run a command.
            if switched:
                held.append(bar_mode(self.mode, fx))
            if in_hyprland():
                # Send only the keywords that this hue changes, 6 to 12 of 26: each takes Hyprland's
                # main thread about 0.2 ms (docs/decisions/0010-mode-switch-order.md). Now and then
                # send all, in case something else has set one.
                colours, now = hypr_colour_keywords(ctx), time.monotonic()
                with fragment_lock():
                    kws = {k.split(" ", 2)[1]: k for k in perf_keywords(colours, ctx)}
                    if switched or now - self.kw_at >= KW_FULL_S:
                        send, self.kw_at = list(kws.values()), now
                    else:
                        send = [k for key, k in kws.items() if self.kw_sent.get(key) != k]
                    try:
                        if send:
                            hypr_ipc("[[BATCH]]" + " ; ".join(send))
                        self.kw_sent = kws
                    except OSError:
                        self.kw_sent = {}
            write_held(held)
            if switched:
                signal_pids(self.procs()["waybar"], signal.SIGRTMIN + BAR_MODE)
            for w in WIDGETS_THEMED:
                tell(w, signal.SIGUSR2)
            if not m.get("drift"):           # IRIDIUM's cursor has fixed greys
                apply_cursor_live(m)
            self.fast_hue = hue
        return True

    def apps(self, hue: int) -> bool:
        """Show a hue in the terminals, Neovim, mako and libadwaita. False if the lock was taken."""
        with theme_lock(wait=False) as mine:
            if not mine or not self._ours():
                return False
            if elsewhere() or self.mode != DRIFT_MODE and load_state()["mode"] != self.mode:
                # Or a mode was picked after the slider's last step. Leave the terminals in it.
                self.apps_hue, self.apps_at = hue, time.monotonic()
                return True
            pids = self.procs()
            adw = self.adw_start()
            only = {src for e in entries()[0] if follows_live(e) and pids.get(e.app) for src in e.srcs}
            # The wallpaper manager and the Screens window look at their sheet each second, and draw
            # their pictures in the same accent.
            if any((RUN / f"{w}.pid").exists() for w in ("wall-manager", "screens")):
                only.add("wall-manager.css")
            if only:
                render_all(self.mode, quiet=True, only=only, live=True)
            reload_apps(pids, self.btop)
            if adw:
                adw.join(2)                     # under the lock, so that it can't undo a later switch
            # A reload makes mako fade its cards in again. With a card on the screen, reload only
            # every MAKO_CARDS_S.
            now = time.monotonic()
            if pids.get("mako") and (now - self.mako_at >= MAKO_CARDS_S or not mako_cards()):
                sh("makoctl", "reload")
                self.mako_at = now
            self.apps_hue, self.apps_at = hue, time.monotonic()
        return True

    def adw_start(self) -> threading.Thread | None:
        """Give libadwaita the accent name for this hue, and return the thread that writes it.

        None if the name is the same, or if the last change is less than ADW_LIVE_S ago. The hue
        must be rendered already, and the caller waits for the thread before it releases the lock.
        There are ten names, so a new one comes about every 36 degrees, and each makes every
        libadwaita app and Brave restyle once.
        """
        now = time.monotonic()
        if now - self.accent_at < ADW_LIVE_S:
            return None
        try:
            name = gtk_tool().adw_slot(self.mode, load_palette()["mode"][self.mode], palette_builder())
        except Exception:  # noqa: BLE001 - never worth a failed step
            return None
        if name == self.accent:
            return None
        # A GTK step or a switch may have set it meanwhile. Reading it takes 2 ms.
        self.accent = interface_now(("accent-color",)).get("accent-color", "")
        if name == self.accent:
            return None
        self.accent, self.accent_at = name, now
        return interface_set({"accent-color": name})

    def gtk(self, hue: int) -> bool:
        """Give GTK apps the slider's hue while it rests. False if the lock was taken.

        As on release, this selects a new theme, libadwaita's accent and an icon theme. A new icon
        theme blocks each GTK 4 app for 140 to 190 ms while GTK loads it.
        """
        with theme_lock(wait=False) as mine:
            if not mine or not self._ours():
                return False
            if load_state()["mode"] != self.mode:     # another mode was picked: GTK apps stay in it
                self.gtk_hue, self.gtk_at = hue, time.monotonic()
                return True
            changes, _prune = gtk_looks(self.mode, load_palette(sure=True)["mode"][self.mode], interface_now())
            t = interface_set(changes)
            if t:
                t.join(5)
            interface_confirm(changes)
            if "accent-color" in changes:
                self.accent, self.accent_at = changes["accent-color"], time.monotonic()
            self.gtk_hue, self.gtk_at = hue, time.monotonic()
        return True


def gtk_live_due(live: LiveHue, want: int, hist: list[tuple[float, int]], now: float) -> float | None:
    """Return the seconds until the slider's GTK step is due, 0.0 for now, or None for no step.

    Each step stops the main loop of every GTK app for about 30 ms, the slider's own panel
    included. While the knob moves, that shows as a stutter, so a step waits until it rests.

    Args:
        hist: The last second's hues with their times (time.monotonic), oldest first.
    """
    if live.gtk_hue is not None and abs((want - live.gtk_hue + 180) % 360 - 180) < GTK_LIVE_DEG:
        return None
    rest = now - hist[-1][0] if hist else 1e9
    if rest >= GTK_LIVE_REST_S:
        return max(0.0, live.gtk_at + GTK_LIVE_S - now)
    return GTK_LIVE_REST_S - rest


def theme_live() -> None:
    """Handle `digitalis theme live`: read hues from stdin, one a line, until it closes.

    The DISPLAY panel's slider sends them, and `settle HUE` on release. One process serves the
    whole drag, because starting Python takes longer than a step. It applies only the newest hue
    waiting, and a settle after the last preview. Before it ends, it does all that is left.
    """
    live = LiveHue()
    if load_state()["mode"] == "custom":
        live.gtk_hue = load_themes()["hue"]     # what GTK apps show already
    fd = sys.stdin.fileno()
    os.set_blocking(fd, False)
    buf, want, settle, eof = b"", None, None, False
    hist: list[tuple[float, int]] = []          # the last second's hues with their times
    last = time.monotonic()
    while True:
        now = time.monotonic()
        busy = want is not None and (want != live.fast_hue or want != live.apps_hue)
        gtk_due = gtk_live_due(live, want, hist, now) if want is not None and settle is None else None
        if settle is not None or (want is not None and want != live.fast_hue):
            wait = 0.0
        elif busy:
            wait = max(0.0, live.apps_at + LIVE_APPS_S - now)       # until the terminals' turn
            if gtk_due is not None:
                wait = min(wait, gtk_due)
        elif gtk_due is not None:
            wait = gtk_due
        elif eof or now - last > LIVE_IDLE_S:
            return
        else:
            wait = LIVE_IDLE_S
        if not eof and select.select([fd], [], [], wait)[0]:
            try:
                chunk = os.read(fd, 65536)
            except BlockingIOError:
                chunk = None
            if chunk == b"":
                eof = True
            elif chunk:
                buf += chunk
                *lines, buf = buf.split(b"\n")
                for ln in lines:                    # only the newest counts
                    words = ln.decode(errors="ignore").split()
                    if words and words[-1].isdigit():
                        want = int(words[-1]) % 360
                        settle = want if words[0] == "settle" else None
                        last = time.monotonic()
                        hist = [x for x in hist if last - x[0] <= 1.0] + [(last, want)]
                continue                            # read what else is waiting first
        elif eof and wait:
            time.sleep(wait)
        if want is None:
            continue
        try:
            if want != live.fast_hue:
                t0 = time.monotonic()
                if not live.fast(want):
                    time.sleep(0.02)                # another change is being applied: try again
                    continue
                time.sleep(max(0.0, LIVE_FRAME_S - (time.monotonic() - t0)))
            if want != live.apps_hue and (time.monotonic() - live.apps_at >= LIVE_APPS_S or settle is not None):
                if not live.apps(want):
                    time.sleep(0.02)                # the same
                    continue
            if settle is None and gtk_live_due(live, want, hist, time.monotonic()) == 0.0:
                if not live.gtk(want):
                    time.sleep(0.02)
                    continue
            if settle is not None and settle == want:
                with theme_lock():
                    th = load_themes(sure=True)
                    th["hue"] = settle
                    save_themes(th)
                    # Don't undo a mode that was picked after the slider's last step.
                    if load_state(sure=True)["mode"] == "custom":
                        apply_mode("custom")
                live.apps_hue = live.gtk_hue = settle
                live.gtk_at = time.monotonic()
                settle = None
        # For example a broken template. Drop this hue and go on, since the process ends with its
        # input.
        except Fail as e:
            print(f"digitalis: {e}", file=sys.stderr, flush=True)
            want = settle = None
