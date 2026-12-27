"""The media players on the session bus (MPRIS), and the way back to a player's window."""
from __future__ import annotations

import itertools
import json
import threading
import time

from gi.repository import Gio, GLib

from common import labels, mediawin, procs

from .core import hypr

MPRIS = "org.mpris.MediaPlayer2"
MPRIS_PATH = "/org/mpris/MediaPlayer2"
PLAYER_IF = "org.mpris.MediaPlayer2.Player"
MUSIC_SITES = ("music.youtube.com", "open.spotify.com", "soundcloud.com", "bandcamp.com", "music.apple.com",
               "tidal.com", "deezer.com", "music.amazon", "pandora.com", "listen.tidal")
BROWSERS = ("firefox", "chromium", "chrome", "brave", "vivaldi", "edge", "opera", "zen", "librewolf", "floorp")
VENDORS = ("mozilla", "google", "microsoft", "the", "gnu")     # a maker's name that comes before the product's
VIDEO_APPS = ("mpv", "vlc", "celluloid", "totem", "haruna", "smplayer", "kodi", "jellyfin", "showtime")
# A local file with one of these endings is music in any app, such as an MP3 in mpv.
AUDIO_FILES = (".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".wav", ".wma", ".aiff", ".alac", ".ape")


class Player:
    def __init__(self, name: str):
        self.name = name
        self.owner = ""
        self.pid = 0
        self.identity = ""
        self.status = "Stopped"
        self.meta: dict = {}
        self.pos, self.pos_at, self.rate = 0.0, time.monotonic(), 1.0
        self.active = 0.0                     # when it started to play, or changed its track
        self.can_raise = False
        self.can_next = self.can_prev = True  # until the player says otherwise
        self.can_seek = False

    @property
    def app(self) -> str:
        return self.name[len(MPRIS) + 1:].split(".")[0].lower()

    @property
    def title(self) -> str:
        return str(self.meta.get("xesam:title") or "")

    @property
    def artist(self) -> str:
        a = self.meta.get("xesam:artist") or ""
        return ", ".join(a) if isinstance(a, (list, tuple)) else str(a)

    @property
    def length(self) -> float:
        """Return the track's length in seconds, or 0 if it is unknown."""
        try:
            return labels.track_length(float(self.meta.get("mpris:length") or 0) / 1e6)
        except (TypeError, ValueError):
            return 0.0

    def position(self) -> float:
        p = self.pos + ((time.monotonic() - self.pos_at) * self.rate if self.status == "Playing" else 0)
        return min(p, self.length) if self.length else p

    def kind(self) -> str:
        url = str(self.meta.get("xesam:url") or "").lower()
        if self.app == "spotify" or any(s in url for s in MUSIC_SITES):
            return "music"
        if url.startswith("file://") and url.endswith(AUDIO_FILES):
            return "music"
        if any(self.app.startswith(b) for b in BROWSERS):
            return "music" if self.meta.get("xesam:album") else "video"
        if any(self.app.startswith(v) for v in VIDEO_APPS):
            return "video"
        return "music"

    def source(self) -> str:
        """Return the player's name in one word: "Mozilla Firefox" is FIREFOX, not MOZILLA."""
        words = [w for w in (self.identity or self.app).split() if w.lower() not in VENDORS]
        return (words[0] if words else self.app).upper()


class Mpris:
    """The MPRIS players on the session bus, kept up to date by their signals on the main loop.

    live() returns those that play or are paused, the one used last first. `listeners` are called
    after each change.
    """

    def __init__(self):
        self.players: dict[str, Player] = {}
        self.listeners: list = []
        self._learning: dict[str, int] = {}      # player -> its timer in learn_soon
        try:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        except GLib.Error:
            self.bus = None
            return
        self.bus.signal_subscribe("org.freedesktop.DBus", "org.freedesktop.DBus", "NameOwnerChanged",
                                  "/org/freedesktop/DBus", None, Gio.DBusSignalFlags.NONE, self._owner_changed)
        self.bus.signal_subscribe(None, "org.freedesktop.DBus.Properties", "PropertiesChanged", MPRIS_PATH,
                                  None, Gio.DBusSignalFlags.NONE, self._props)
        self.bus.signal_subscribe(None, PLAYER_IF, "Seeked", MPRIS_PATH, None, Gio.DBusSignalFlags.NONE, self._seeked)
        self.bus.call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "ListNames",
                      None, GLib.VariantType("(as)"), Gio.DBusCallFlags.NONE, 2000, None, self._names)

    def _call(self, name: str, iface: str, method: str, args=None, rtype: str | None = None, done=None,
              path: str = MPRIS_PATH, failed=None) -> None:
        def fin(bus, res):
            try:
                v = bus.call_finish(res)
            except GLib.Error:
                if failed:
                    failed()
                return
            if done:
                done(v.unpack())
        self.bus.call(name, path, iface, method, args, GLib.VariantType(rtype) if rtype else None,
                      Gio.DBusCallFlags.NONE, 2000, None, fin)

    def _names(self, bus, res) -> None:
        try:
            names = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        for n in names:
            self._add(n, since=self.SINCE_BEFORE)

    @staticmethod
    def wanted(name: str) -> bool:
        return name.startswith(MPRIS + ".") and "playerctld" not in name

    def _add(self, name: str, since: float | None = None) -> None:
        """Add a player. `since` is when it counts as active if its first answer says that it plays.

        The default is now. _names() passes SINCE_BEFORE for the players that were there first.
        """
        if not self.wanted(name) or name in self.players:
            return
        p = self.players[name] = Player(name)
        dbus = ("org.freedesktop.DBus", "org.freedesktop.DBus")

        def owner(v):
            p.owner = v[0]
            self._call(dbus[0], dbus[1], "GetConnectionUnixProcessID", GLib.Variant("(s)", (p.owner,)), "(u)",
                       lambda r: setattr(p, "pid", r[0]), path="/org/freedesktop/DBus")
        self._call(dbus[0], dbus[1], "GetNameOwner", GLib.Variant("(s)", (name,)), "(s)", owner,
                   path="/org/freedesktop/DBus")
        since = since or time.monotonic()
        self._ask_all(p, PLAYER_IF, lambda d: self._update(p, d, since=since))
        self._ask_all(p, MPRIS, lambda d: (setattr(p, "identity", d.get("Identity", "")),
                                           setattr(p, "can_raise", bool(d.get("CanRaise"))), self._emit()))

    ASK_AGAIN_MS, ASK_TRIES = 1000, 6
    SINCE_BEFORE = 1e-3                          # was playing before this process listened

    def _ask_all(self, p: Player, iface: str, done, tries: int = ASK_TRIES) -> None:
        """Ask a new player for its properties, up to `tries` times.

        Some take their name on the bus before they can answer, as while they load their library.
        After a single try, such a player would have no name, and no card until its next track.
        """
        def again() -> bool:
            if self.players.get(p.name) is p:
                self._ask_all(p, iface, done, tries - 1)
            return False
        self._call(p.name, "org.freedesktop.DBus.Properties", "GetAll", GLib.Variant("(s)", (iface,)), "(a{sv})",
                   lambda r: done(r[0]),
                   failed=lambda: tries > 1 and GLib.timeout_add(self.ASK_AGAIN_MS, again))

    def _owner_changed(self, _bus, _sender, _path, _iface, _sig, params, *_a) -> None:
        name, _old, new = params.unpack()
        if not self.wanted(name):
            return
        if name in self.players:
            del self.players[name]
            self._emit()
        if new:
            self._add(name)

    def _by_owner(self, sender: str) -> Player | None:
        return next((p for p in self.players.values() if p.owner == sender), None)

    def _props(self, _bus, sender, _path, _iface, _sig, params, *_a) -> None:
        iface, changed, _inv = params.unpack()
        p = self._by_owner(sender)
        if p is None:
            return
        if iface == PLAYER_IF:
            self._update(p, changed)
        elif iface == MPRIS and "Identity" in changed:
            p.identity = changed["Identity"]
            self._emit()

    def _seeked(self, _bus, sender, _path, _iface, _sig, params, *_a) -> None:
        p = self._by_owner(sender)
        if p:
            p.pos, p.pos_at = params.unpack()[0] / 1e6, time.monotonic()
            self._emit()

    def _update(self, p: Player, d: dict, since: float | None = None) -> None:
        """Take what a player says of itself. `since` is set for its first answer. See _add."""
        was_playing, old_title = p.status == "Playing", p.title
        if "PlaybackStatus" in d:
            p.pos, p.pos_at = p.position(), time.monotonic()
            p.status = d["PlaybackStatus"]
        if "Metadata" in d:
            p.meta = d["Metadata"] or {}
        if "Rate" in d:
            p.pos, p.pos_at = p.position(), time.monotonic()     # up to now at the old rate
            p.rate = float(d["Rate"] or 1.0)
        if "CanGoNext" in d:
            p.can_next = bool(d["CanGoNext"])
        if "CanGoPrevious" in d:
            p.can_prev = bool(d["CanGoPrevious"])
        if "CanSeek" in d:
            p.can_seek = bool(d["CanSeek"])
        if "Position" in d:
            p.pos, p.pos_at = d["Position"] / 1e6, time.monotonic()
        elif "Metadata" in d and p.title != old_title:
            p.pos, p.pos_at = 0.0, time.monotonic()
        playing = p.status == "Playing"
        if playing and (since or not was_playing or p.title != old_title):
            # It was playing already when this process asked. It comes before players that don't
            # play, and after any with news since then. If its own news overtook this answer, keep
            # that time.
            p.active = (p.active or since) if since else time.monotonic()
            self.learn_soon(p)
        if "PlaybackStatus" in d and not since and not ("Position" in d):
            self.sync_position(p)
        self._emit()

    def sync_position(self, p: Player) -> None:
        def got(v):
            p.pos, p.pos_at = v[0] / 1e6, time.monotonic()
            self._emit()
        self._call(p.name, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (PLAYER_IF, "Position")),
                   "(v)", got)

    def _emit(self) -> None:
        for fn in list(self.listeners):
            fn()

    def live(self) -> list[Player]:
        live = [p for p in self.players.values() if p.status in ("Playing", "Paused") and p.title]
        return sorted(live, key=lambda p: (p.active, p.status == "Playing"), reverse=True)

    def control(self, p: Player, method: str) -> None:
        self._call(p.name, PLAYER_IF, method)

    def seek(self, p: Player, to: float) -> None:
        """Go to this second of the track."""
        track, by = str(p.meta.get("mpris:trackid") or ""), to - p.position()
        p.pos, p.pos_at = to, time.monotonic()
        if track.startswith("/") and GLib.Variant.is_object_path(track):
            self._call(p.name, PLAYER_IF, "SetPosition", GLib.Variant("(ox)", (track, round(to * 1e6))))
        else:                                    # SetPosition needs the track's name
            self._call(p.name, PLAYER_IF, "Seek", GLib.Variant("(x)", (round(by * 1e6),)))

    def focus(self, p: Player) -> None:
        """Focus the window that plays, on a thread, and ask the player to raise itself.

        The window is the one with the track in its title, or else the one that learn_soon()
        remembered, or else the player's last used one (common/mediawin.py). focuswindow also shows
        a hidden special workspace.
        """
        if p.can_raise:
            self._call(p.name, MPRIS, "Raise")

        def go():
            time.sleep(0.25 if p.can_raise else 0.02)
            best = mediawin.pick(self.windows(p), p.title, p.artist, p.name)
            # Ask until Hyprland has done it. While a pinned panel still holds the keyboard,
            # Hyprland refuses to change the focus.
            for _try in range(10 if best else 0):
                try:
                    hypr(f"dispatch focuswindow address:{best['address']}")
                    if json.loads(hypr("j/activewindow")).get("address") == best["address"]:
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(0.02)
        threading.Thread(target=go, daemon=True).start()

    @staticmethod
    def windows(p: Player) -> list[dict]:
        """Return the windows of the player's process or its parents, or else those of its class.

        A player in a terminal has the terminal's window. Blocks on Hyprland, so not for the UI
        thread.
        """
        pids = set(itertools.islice(procs.above(p.pid), 4))
        try:
            clients = [c for c in json.loads(hypr("j/clients")) if c.get("mapped", True)]
        except (OSError, ValueError):
            return []
        return [c for c in clients if c.get("pid") in pids] or \
               [c for c in clients if p.app and p.app in (c.get("class", "") + c.get("initialClass", "")).lower()]

    def learn_soon(self, p: Player) -> None:
        """Remember the window that shows this track, 1.2 s from now (common/mediawin.py).

        A browser changes its window's title after the player's signal. Later the title can be
        another one, when the player is paused or another tab is in front.
        """
        if self._learning.get(p.name):
            GLib.source_remove(self._learning[p.name])

        def fire():
            self._learning.pop(p.name, None)
            if p.status == "Playing" and p.title:
                threading.Thread(target=lambda: mediawin.learn(self.windows(p), p.title, p.artist, p.name),
                                 daemon=True).start()
            return False
        self._learning[p.name] = GLib.timeout_add(1200, fire)
