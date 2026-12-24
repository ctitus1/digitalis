"""What happens around the wallpaper: windows, screens, power, the lock and the music players."""
from __future__ import annotations

import os
import re
import sys
import threading
from pathlib import Path

from gi.repository import Gio, GLib

from base import RUN
from common import hw, hypr


class Desktop:
    """The part of WallApp that watches the desktop.

    Each change ends in _apply_env (windows, screens, power), _lock_changed or a started cava.
    """

    # environment -----------------------------------------------------------
    # Hyprland's events after which a fullscreen window may have appeared or disappeared.
    FS_EVENTS = {"workspace", "workspacev2", "focusedmon", "focusedmonv2", "fullscreen", "openwindow",
                 "closewindow", "movewindow", "movewindowv2", "changefloatingmode", "activespecial",
                 "activespecialv2", "monitoradded", "monitoraddedv2", "monitorremoved", "monitorremovedv2"}

    @staticmethod
    def _hyprland() -> bool:
        return bool(os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"))

    VEIL = 0.75                             # the part of a screen under windows that makes it veiled
    # Classes of fullscreen windows that are clear glass over the wallpaper: the start-up sequence
    # (digitalis bootseq, unblurred by its rule in hypr/rules.conf). Behind such a window the
    # wallpaper must not drop to 2 fps.
    SHOWS_WALL = frozenset({"digitalis.boot"})
    # Classes that the wallpaper shows through: the terminals, at the opacity in palette/spec.toml
    # [term]. A fullscreen terminal counts as an ordinary window, not as a game that hides it.
    # Keep in step with TERM in widgets/common/tabs.py, plus Terminator.
    SEE_THROUGH = re.compile(r".*ghostty.*|kitty|[Tt]erminator|digitalis\..*")

    @staticmethod
    def _covered(mon: dict, wins: list[dict]) -> float:
        """Return how much of a monitor its windows cover (0-1), counted on a 32 x 20 grid."""
        scale = mon.get("scale") or 1
        w, h = mon["width"] / scale, mon["height"] / scale
        if int(mon.get("transform") or 0) % 2:
            w, h = h, w
        cells = set()
        for k in wins:
            x0, y0 = (k["at"][0] - mon["x"]) / w * 32, (k["at"][1] - mon["y"]) / h * 20
            x1, y1 = x0 + k["size"][0] / w * 32, y0 + k["size"][1] / h * 20
            cells.update((x, y) for x in range(max(0, round(x0)), min(32, round(x1)))
                         for y in range(max(0, round(y0)), min(20, round(y1))))
        return len(cells) / 640

    def _windows_now(self) -> dict[str, dict]:
        """Return what each monitor shows, by Hyprland's name for it (GDK's connector).

        - full: a fullscreen window (a game, a video) hides the wallpaper, which then idles.
          Not a maximized one (Hyprland's hasfullscreen counts those), nor SHOWS_WALL or
          SEE_THROUGH.
        - veiled: windows cover most of it.
        - glass: a SHOWS_WALL window is visible.
        - special: a scratchpad or the drop-down terminal is open.
        - off: the screen is off (DPMS).
        """
        if not self._hyprland():
            return {}
        mons, clients = hypr.answers("monitors", "clients")
        clients = [k for k in clients if k.get("mapped", True) and not k.get("hidden")]
        glass = {k["workspace"]["id"] for k in clients if k.get("class") in self.SHOWS_WALL}
        full = {k["workspace"]["id"] for k in clients
                if int(k.get("fullscreen") or 0) >= 2 and k.get("class") not in self.SHOWS_WALL
                and not self.SEE_THROUGH.fullmatch(k.get("class") or "")}
        shown = {}
        for m in mons:
            special = (m.get("specialWorkspace") or {}).get("id") or None
            ws = {m["activeWorkspace"]["id"], special}
            mine = [k for k in clients if k["workspace"]["id"] in ws and k.get("monitor") == m["id"]]
            shown[m["name"]] = {"full": bool(ws & full), "veiled": self._covered(m, mine) >= self.VEIL,
                                "glass": bool(ws & glass) and not ws & full, "special": bool(special),
                                "off": not m.get("dpmsStatus", True)}
        return shown

    def _environment(self) -> dict:
        """Return the power source and what each monitor shows. Blocks on Hyprland's answer.

        "mons" is None if Hyprland didn't answer.
        """
        env = {"battery": False, "mons": None}
        try:
            env["battery"] = hw.on_battery()
        except OSError:
            pass
        try:
            env["mons"] = self._windows_now()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            pass
        return env

    def _take_env(self, env: dict) -> None:
        self.on_battery = env["battery"]
        # None: Hyprland didn't answer in time, so keep what was known. An empty desktop instead
        # would let the wallpaper play at the full rate behind a game.
        if env["mons"] is not None:
            self.mons = env["mons"]
        ms = list(self.mons.values())
        self.all_full = bool(ms) and all(m["full"] for m in ms)
        self.whole = {"full": self.all_full, "veiled": bool(ms) and all(m["veiled"] for m in ms),
                      "glass": any(m["glass"] for m in ms), "special": any(m["special"] for m in ms),
                      "off": bool(ms) and all(m["off"] for m in ms)}

    def _apply_env(self, env: dict) -> bool:
        """Take over a new environment, on GTK's thread. A change of rate applies at once."""
        before, was_hidden = self.fps(), self.hidden()
        self._take_env(env)
        self.lock_file = self._lock_running()           # a lock that crashed leaves its PID file
        self._lock_changed()
        if self.fps() != before or self.hidden() != was_hidden:
            self._audio_state()
            self._rate_changed()
        return False

    def _watch_environment(self) -> None:
        """Read the environment on Hyprland's events and every 2 s. Runs on a thread of its own.

        The interval is for what has no event: power, a screen turned off, a missed event. In
        performance mode it waits for an event, or for WallApp to set `kick`.
        """
        def saw(line: bytes) -> None:
            if line.split(b">>", 1)[0].decode(errors="replace") in self.FS_EVENTS:
                self.kick.set()

        if self._hyprland():
            # hypr.follow connects again after a dropped connection and then reads everything anew.
            threading.Thread(target=hypr.follow, args=(saw, self.kick.set, "wall"), daemon=True).start()
        while True:
            env = self._environment()
            GLib.idle_add(self._apply_env, env)
            # Nothing says when a screen comes on again, and the wallpaper there is frozen until
            # this sees it. So poll faster while one is off.
            off = any(m["off"] for m in (env["mons"] or self.mons).values())
            self.kick.wait(0.5 if off else None if self.paused else 2.0)
            self.kick.clear()

    # the lock ----------------------------------------------------------------
    def _watch_lock(self) -> None:
        """Rest while the session is locked: Hyprland asks even a covered wallpaper for frames.

        Only a screen that is off (DPMS) stops that.

        RUN/lock.pid is there while the lock is up (`digitalis lock`) and is watched by inotify.
        logind's LockedHint covers any other locker that sets it.
        """
        self.lock_file = self._lock_running()
        try:
            self.lock_mon = Gio.File.new_for_path(str(RUN / "lock.pid")).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.lock_mon.connect("changed", self._on_lock_file)
        except GLib.Error as e:
            print(f"wall: can't watch the lock ({e.message}): seen every 2 s", file=sys.stderr)
        Gio.bus_get(Gio.BusType.SYSTEM, None, self._on_system_bus)
        self._lock_changed()

    @staticmethod
    def _lock_running() -> bool:
        """Return whether widgets/lock is up: its PID file names a running `digitalis lock`.

        A crash can leave the file behind, and its number can belong to another process since.
        """
        try:
            pid = int((RUN / "lock.pid").read_text())
            argv = [a.decode(errors="ignore") for a in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0") if a]
        except (OSError, ValueError):
            return False
        return any(Path(a).name == "digitalis" and argv[i + 1:i + 2] == ["lock"] for i, a in enumerate(argv))

    def _on_lock_file(self, *_) -> None:
        self.lock_file = self._lock_running()
        self._lock_changed()

    def _lock_changed(self) -> None:
        locked = self.lock_file or self.lock_hint
        if locked != self.locked:
            self.locked = locked
            print(f"wall: {'locked: resting' if locked else 'unlocked'}", file=sys.stderr, flush=True)
            self._audio_state()
            self._rate_changed()

    def _on_system_bus(self, _src, res) -> None:
        try:
            self.system_bus = Gio.bus_get_finish(res)
        except GLib.Error:
            return                                      # no system bus: only the PID file
        self.system_bus.call("org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
                             "GetSession", GLib.Variant("(s)", ("auto",)), GLib.VariantType("(o)"),
                             Gio.DBusCallFlags.NONE, 5000, None, self._on_session)

    def _on_session(self, bus, res) -> None:
        try:
            self.session_path = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return                                      # not in a logind session
        bus.signal_subscribe("org.freedesktop.login1", "org.freedesktop.DBus.Properties", "PropertiesChanged",
                             self.session_path, "org.freedesktop.login1.Session", Gio.DBusSignalFlags.NONE,
                             self._on_session_props)
        self._get_hint()

    def _get_hint(self) -> None:
        self.system_bus.call("org.freedesktop.login1", self.session_path, "org.freedesktop.DBus.Properties", "Get",
                             GLib.Variant("(ss)", ("org.freedesktop.login1.Session", "LockedHint")),
                             GLib.VariantType("(v)"), Gio.DBusCallFlags.NONE, 5000, None, self._on_hint)

    def _on_hint(self, bus, res) -> None:
        try:
            self.lock_hint = bool(bus.call_finish(res).unpack()[0])
        except GLib.Error:
            return
        self._lock_changed()

    def _on_session_props(self, _bus, _sender, _path, _iface, _signal, params) -> None:
        _i, changed, invalidated = params.unpack()
        if "LockedHint" in changed:
            self.lock_hint = bool(changed["LockedHint"])
            self._lock_changed()
        elif "LockedHint" in invalidated:
            self._get_hint()

    # players -----------------------------------------------------------------
    def _watch_players(self) -> None:
        """Start cava at once when a player starts (MPRIS), without waiting for its next retry."""
        if self.audio.enabled:
            Gio.bus_get(Gio.BusType.SESSION, None, self._on_session_bus)

    def _on_session_bus(self, _src, res) -> None:
        try:
            self.session_bus = Gio.bus_get_finish(res)
        except GLib.Error:
            return
        self.session_bus.signal_subscribe(None, "org.freedesktop.DBus.Properties", "PropertiesChanged",
                                          "/org/mpris/MediaPlayer2", "org.mpris.MediaPlayer2.Player",
                                          Gio.DBusSignalFlags.NONE, self._on_player)

    def _on_player(self, _bus, _sender, _path, _iface, _signal, params) -> None:
        _i, changed, _invalidated = params.unpack()
        if changed.get("PlaybackStatus") == "Playing":
            self.audio.wake()
