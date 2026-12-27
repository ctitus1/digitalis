"""AUDIO: the output and input volume, the devices, and each application's volume."""
from __future__ import annotations

import json
import re
import shutil

from gi.repository import GLib, Gtk, Pango

from common.labels import SEP

from .core import bg, Latest, out, Reader
from .ui import G, box, item, Keyed, lbl, note, section, set_item, Slider
from .base import Panel, Unread
from .media import MediaCards


def vol_glyph(v: float, muted: bool) -> str:
    if muted or v <= 0:
        return G["vol_off"]
    return G["vol"] if v > 66 else G["vol_mid"] if v > 33 else G["vol_low"]


def parse_vol(s: str) -> tuple[float, bool]:
    m = re.search(r"Volume:\s*([\d.]+)", s)
    return (float(m.group(1)) * 100 if m else 0.0), "MUTED" in s


def stream_vol(node: dict) -> tuple[float, bool] | None:
    """Return a stream's volume (%) and mute from its pw-dump object, or None if it has none.

    Matches wpctl get-volume: the loudest channel, on the cubic scale.
    """
    for pr in ((node.get("info") or {}).get("params") or {}).get("Props") or []:
        ch = pr.get("channelVolumes")
        if ch:
            try:
                return max(float(c) for c in ch) ** (1 / 3) * 100, bool(pr.get("mute"))
            except (TypeError, ValueError):
                return None
    return None


TEXTS = ("node.name", "node.description", "node.nick", "application.name", "media.name")


def text(v) -> str:
    """Return a name from pw-dump as text. It writes a track called 1979 as a number."""
    return v if isinstance(v, str) else "" if v is None else json.dumps(v)


def props(o: dict) -> dict:
    """Return an object's properties, with its names as text."""
    p = (o.get("info") or {}).get("props") or {}
    return {k: text(v) if k in TEXTS else v for k, v in p.items()}


def device_vol(target: str) -> tuple[float, bool] | None:
    """Return a default device's volume (%) and mute, or None if wpctl can't say. 0 is a volume."""
    said = out("wpctl", "get-volume", target)
    return parse_vol(said) if "Volume:" in said else None


class Audio(Panel):
    name = "audio"
    ahead = True
    interval = 900

    def build(self) -> None:
        self.setv: dict[str, Latest] = {}
        self.muted: dict[str, bool] = {}              # target -> whether it was at the last reading
        self.out = Slider(G["vol"], lambda v: self.set_vol("@DEFAULT_AUDIO_SINK@", v),
                          lambda: self.mute("@DEFAULT_AUDIO_SINK@"), name="Output volume")
        self.mic = Slider(G["mic"], lambda v: self.set_vol("@DEFAULT_AUDIO_SOURCE@", v),
                          lambda: self.mute("@DEFAULT_AUDIO_SOURCE@"), name="Microphone volume")
        self.sinks, self.sources, self.apps = box(True), box(True), box(True)
        self.lists = {"sinks": Keyed(self.sinks), "sources": Keyed(self.sources)}
        self.defaults: dict[str, int | None] = {}     # "sinks" or "sources" -> the default's node
        self.virtual: dict[int, str] = {}             # sources that a program made, node -> name
        self.app_list = Keyed(self.apps, gone=lambda s: s.drop())
        self.apps_head = section("APPS")
        self.cards = MediaCards(self.app)
        for w in (self.cards, section("OUTPUT"), self.out, self.sinks, section("INPUT"), self.mic,
                  self.sources, self.apps_head, self.apps):
            self.body.append(w)
        self.more = note()                       # how many streams aren't shown
        self.body.append(self.more)
        self.app.media_listeners.append(self.cards.update)
        self.reader = Reader(self.read, self.reading("read", self.show))
        self.foot("Advanced mixer", lambda: self.open_app("pavucontrol"), needs="pavucontrol")

    def set_vol(self, target: str, v: int) -> None:
        """Set a volume, and end a mute: who moves the slider wants to hear it."""
        def put(x: int) -> None:
            out("wpctl", "set-volume", "-l", "1.0", target, f"{x / 100:.2f}")
            if x > 0 and self.muted.get(target):          # after the volume, or the old one would sound
                self.muted[target] = False
                GLib.idle_add(lambda: (self.act("wpctl", "set-mute", target, "0"), False)[1])
        if target not in self.setv:
            self.setv[target] = Latest(put)
        self.setv[target](v)

    def act(self, *cmd: str) -> None:
        # A reading that runs now is out of date: drop it, and read again after the command.
        self.reader.stale()
        bg(lambda: out(*cmd), lambda _: (self.reader.stale(), self.refresh()))

    def mute(self, target: str) -> None:
        self.act("wpctl", "set-mute", target, "toggle")

    def device_row(self, node: int) -> tuple[Gtk.Widget, Gtk.Widget]:
        row = item("", "", "", False, lambda: self.set_default(node), "on check")[0]
        return row, row

    def set_default(self, node: int) -> None:
        if node in self.defaults.values():         # already the default
            return
        # wpctl refuses a source that isn't a device. For a device, it sets this same key.
        if node in self.virtual:
            self.act("pw-metadata", "0", "default.configured.audio.source", json.dumps({"name": self.virtual[node]}), "Spa:String:JSON")
        else:
            self.act("wpctl", "set-default", str(node))

    @staticmethod
    def read() -> dict:
        try:
            dump = json.loads(out("pw-dump"))
        except ValueError as e:        # no pw-dump, no PipeWire, or half an answer
            raise Unread("The sound devices couldn't be read. Still trying…") from e
        devices, nodes, defaults = {}, [], {}
        for o in dump:
            t = o.get("type", "")
            if t == "PipeWire:Interface:Device":
                devices[o["id"]] = text(((o.get("info") or {}).get("props") or {}).get("device.description"))
            elif t == "PipeWire:Interface:Node":
                nodes.append(o)
            elif t == "PipeWire:Interface:Metadata" and (o.get("props") or {}).get("metadata.name") == "default":
                for m in o.get("metadata") or []:
                    if m.get("key") in ("default.audio.sink", "default.audio.source"):
                        v = m.get("value")
                        defaults[m["key"]] = text(v.get("name") if isinstance(v, dict) else v)

        def nice(p: dict) -> str:
            desc = p.get("node.description") or p.get("node.nick") or p.get("node.name", "?")
            dev = devices.get(int(p.get("device.id", -1) or -1), "")
            rest = desc[len(dev):].strip() if dev and desc.startswith(dev) else desc
            if dev and re.fullmatch(r"(?:Analog|Digital|Pro|Mono|Stereo|Surround|Multichannel|Input|Output"
                                    r"|\(.*?\)|[\d.]+|\s)*", rest):
                return dev
            nick = p.get("node.nick") or ""
            if nick and len(nick) < len(rest) and not dev.startswith(nick):
                return nick
            return rest

        def glyph(p: dict, sink: bool) -> str:
            text = (p.get("node.description", "") + " " + p.get("node.name", "")).lower()
            if "hdmi" in text or "displayport" in text:
                return G["hdmi"]
            if p.get("device.bus") in ("usb", "bluetooth") or re.search(r"head|cloud|buds|pods|earph", text):
                return G["head"]
            return G["speaker"] if sink else G["mic"]

        sinks, sources, apps, virtual = [], [], [], {}
        for o in nodes:
            p = props(o)
            mc = p.get("media.class", "")
            if mc == "Audio/Sink":
                sinks.append((o["id"], nice(p), glyph(p, True), p.get("node.name") == defaults.get("default.audio.sink")))
            elif mc in ("Audio/Source", "Audio/Source/Virtual") and not p.get("node.name", "").endswith(".monitor"):
                if mc != "Audio/Source":           # made by a program, such as a noise filter
                    virtual[o["id"]] = p.get("node.name", "")
                sources.append((o["id"], nice(p), glyph(p, False), p.get("node.name") == defaults.get("default.audio.source")))
            elif mc == "Stream/Output/Audio":
                name = p.get("application.name") or p.get("node.description") or p.get("node.name") or "app"
                apps.append((o["id"], name, p.get("media.name") or "", stream_vol(o)))
        # What they play tells two streams of one app apart.
        twice = {n for _, n, _m, _v in apps if sum(1 for a in apps if a[1] == n) > 1}
        said = {(n, m) for _, n, m, _v in apps}

        # "Mixxx output" becomes "output", unless another stream already has that name.
        def plays(n: str, m: str) -> str:
            short = m.removeprefix(n + " ")
            return m if (n, short) in said else short
        shown = [(i, f"{n}{SEP}{plays(n, m)}" if n in twice and m and m != n else n,
                  v or parse_vol(out("wpctl", "get-volume", str(i)))) for i, n, m, v in apps[:6]]
        return {"sinks": sorted(sinks, key=lambda s: (not s[3], s[1])),
                "sources": sorted(sources, key=lambda s: (not s[3], s[1])),
                # The defaults from wpctl, because a device's volume is the one of its route. The
                # streams from the dump, which saves a process for each.
                "out": device_vol("@DEFAULT_AUDIO_SINK@"),
                # Without a default, WirePlumber gives the output for it.
                "in": device_vol("@DEFAULT_AUDIO_SOURCE@") if any(s[3] for s in sources) else None,
                "virtual": virtual, "apps": shown, "more": max(0, len(apps) - 6)}

    def refresh(self) -> None:
        self.cards.tick()
        self.reader()

    def opened(self) -> None:
        self.cards.update(sort=True)
        self.expect("read")
        self.refresh()

    def show(self, d) -> None:
        if isinstance(d, Exception):
            self.fail(d)
            return
        # Over 100 %, as an app can set, the slider stays at its end, and the figure has the value.
        for s, vol, there, mic in ((self.out, d["out"], d["sinks"], False), (self.mic, d["in"], d["sources"], True)):
            s.set_visible(bool(there))             # the line under the heading says it
            s.set_sensitive(vol is not None)
            v, muted = vol or (0.0, False)
            self.muted["@DEFAULT_AUDIO_SOURCE@" if mic else "@DEFAULT_AUDIO_SINK@"] = muted
            icon = (G["mic_off"] if muted else G["mic"]) if mic else vol_glyph(v, muted) if vol else G["vol"]
            s.display(min(v, 100), "—" if vol is None else "muted" if muted else f"{round(v)}%", icon, muted,
                      over=v > 100.5)
        self.virtual = d.get("virtual", {})
        cur = next((s[1] for s in d["sinks"] if s[3]), "no output")
        self.sub(cur)
        for key, rows in (("sinks", d["sinks"]), ("sources", d["sources"])):
            by = {node: (name, gl, is_def) for node, name, gl, is_def in rows}
            self.defaults[key] = next((node for node, *_r, is_def in rows if is_def), None)

            def fill(node, row, by=by) -> None:
                name, gl, is_def = by[node]
                set_item(row, gl, name, G["check"] if is_def else "", is_def)
                # The default can't be clicked, but it stays a button. If Enter made it the default,
                # the keyboard's focus stays on it.
                row.set_can_target(not is_def)
            self.lists[key].sync(list(by), self.device_row, fill,
                                 empty="No output devices" if key == "sinks" else "No input devices")
        names = {i: n for i, n, _ in d["apps"]}

        def app_row(i):
            r = box(True, 0, "quick-app")
            label = lbl(names[i], "quick-app-name", 0.0, ellipsize=True)
            label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)        # two streams of one app differ at the end
            r.append(label)
            s = Slider(G["app"], lambda v, t=str(i): self.set_vol(t, v), lambda t=str(i): self.mute(t),
                       name=f"{names[i]} volume")
            r.append(s)
            return r, s

        def app_fill(i, s) -> None:
            label = s.get_parent().get_first_child()
            if label.get_text() != names[i]:          # a tab's stream is named after what it plays
                label.set_text(names[i])
                s.named(f"{names[i]} volume")
        self.app_list.sync(list(names), app_row, app_fill)
        self.apps_head.set_visible(bool(d["apps"]))
        more = d.get("more", 0)
        self.more.set_text(("" if not more else f"{more} more in the advanced mixer" if shutil.which("pavucontrol") else
                            f"{more} more audio stream{'s' if more != 1 else ''}"))
        self.more.set_visible(bool(more))
        for i, _n, (v, muted) in d["apps"]:
            s = self.app_list.rows[i][1]
            self.muted[str(i)] = muted
            s.display(min(v, 100), "muted" if muted else f"{round(v)}%", vol_glyph(v, muted), muted, over=v > 100.5)
