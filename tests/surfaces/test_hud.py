"""The console's reading of the sound and of what is playing (widgets/hud/hud.py).

playerctl is the test's own.
"""
from __future__ import annotations

import html
import os
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace

import _rig
from _rig import check

tmp = _rig.sandbox()
(tmp / "bin").mkdir()
sys.path.insert(0, str(_rig.REPO / "widgets" / "hud"))
import hud  # noqa: E402

os.environ["PATH"] = f"{tmp}/bin:{os.environ['PATH']}"


def playing(**fields):
    """Return what the console reads with these playing.

    playerctl writes nothing for what it doesn't know.
    """
    text = hud.MEDIA_FORMAT if fields else ""
    for f in hud.MEDIA_FIELDS:
        text = text.replace("{{markup_escape(%s)}}" % f, html.escape(fields.get(f.split(":")[-1], "")))
    (tmp / "answer").write_text(text + ("\n" if fields else ""))
    (tmp / "bin" / "playerctl").write_text(f"#!/bin/sh\ncat {tmp}/answer\n")
    (tmp / "bin" / "playerctl").chmod(0o755)
    return hud.media_fields(hud.read_media())


song = dict(status="Playing", playerName="spotify", title="Song", artist="Band", album="LP", artUrl="file:///a b.png",
            position="1000000", length="2000000")
check("a song", playing(**song) == list(song.values()))
check("a live stream, which has no length", playing(**{**song, "length": ""}) == [*song.values()][:-1] + [""])
check("one with a name and nothing else", playing(status="Playing", playerName="mpv") == ["Playing", "mpv"] + [""] * 6)
check("a title with a tab and a line break in it", playing(**{**song, "title": "One\ttwo\nthree "})[2] == "One two three")
check("one with marks in it", playing(**{**song, "title": "R&B <3 &amp;"})[2] == "R&B <3 &amp;")
check("no player", playing() == [])
(tmp / "bin" / "playerctl").unlink()


def real_player():
    """The real playerctl, asking a player of the test's own on a bus of its own."""
    from gi.repository import Gio, GLib
    bus = _rig.child("dbus-daemon", "--session", "--nofork", "--print-address", stdout=subprocess.PIPE, text=True)
    try:
        addr = bus.stdout.readline().strip()
        c = Gio.DBusConnection.new_for_address_sync(addr, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT
                                                    | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        meta = {"mpris:trackid": GLib.Variant("o", "/t/1"), "xesam:title": GLib.Variant("s", "One\x1ftwo & <three>"),
                "xesam:artist": GLib.Variant("as", ["A & B"]), "mpris:artUrl": GLib.Variant("s", "file:///a?b=1&c=2")}
        props = {"PlaybackStatus": GLib.Variant("s", "Playing"), "Position": GLib.Variant("x", 1000000), "CanPlay": GLib.Variant("b", True),
                 "Metadata": GLib.Variant("a{sv}", meta)}
        xml = """<node><interface name="org.mpris.MediaPlayer2.Player"><property name="PlaybackStatus" type="s" access="read"/>
            <property name="CanPlay" type="b" access="read"/><property name="Position" type="x" access="read"/><property name="Metadata" type="a{sv}" access="read"/></interface></node>"""
        add = getattr(c, "register_object_with_closures2", None) or c.register_object
        add("/org/mpris/MediaPlayer2", Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0], None, lambda *a: props[a[4]], None)
        c.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "RequestName",
                    GLib.Variant("(su)", ("org.mpris.MediaPlayer2.digitalistest", 0)), None, Gio.DBusCallFlags.NONE, 2000, None)
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = addr
        got = []
        t = threading.Thread(target=lambda: got.append(hud.media_fields(hud.read_media())))
        t.start()
        _rig.spin(3, lambda: not t.is_alive())
        return got[0] if got else None
    finally:
        os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={tmp}/none"
        bus.kill()
        bus.wait()


if shutil.which("playerctl") and shutil.which("dbus-daemon"):
    got = real_player()
    check(f"a separator in a title takes nothing apart {got}",
          bool(got) and [*got[:6], got[7]] == ["Playing", "digitalistest", "Onetwo & <three>", "A & B", "", "file:///a?b=1&c=2", ""]
          and int(got[6]) >= 1000000)

check("a volume", hud.volume("Volume: 0.35") == (35, False) and hud.volume("Volume: 0.00") == (0, False))
check("a muted one, and one past 100 %", hud.volume("Volume: 1.20 [MUTED]") == (120, True))
check("no answer isn't 0 %", hud.volume("") is None and hud.volume("Could not connect to PipeWire") is None)
real, hud.out = hud.out, lambda *a, **_k: 'media.class = "Audio/Sink"' if a[1] == "inspect" else "Volume: 0.40"
check("the output that stands in for a missing microphone isn't one", hud.audio_state()[:2] == ("Volume: 0.40", ""))
hud.out = real


class Control:
    """A slider, button or label, as the reading sets them."""
    on = True

    def set_sensitive(self, on): self.on = on
    def __getattr__(self, _name): return lambda *_a: None


def console(**read):
    c = SimpleNamespace(got=lambda k: k in read, poll=read, vol_touched=0.0,
                        **{n: Control() for n in ("vol", "vol_big", "mute_btn", "mic_btn", "sink")})
    hud.Hud.tick_audio(c)
    return [w.on for w in (c.vol, c.mute_btn, c.mic_btn)]


check("nothing to press while the sound has not answered", console() == [False] * 3)
check("nor for what isn't there", console(audio=("", "Volume: 0.5", "")) == [False, False, True])
check("else all of it", console(audio=("Volume: 0.5", "Volume: 0.5", "")) == [True] * 3)


def press(mic):
    """What the sound card's two buttons say."""
    said = {}
    c = SimpleNamespace(got=lambda _k: True, poll={"audio": ("Volume: 0.5 [MUTED]", mic, "")}, vol_touched=0.0,
                        **{n: Control() for n in ("vol", "vol_big", "mute_btn", "mic_btn", "sink")})
    for n in ("mute_btn", "mic_btn"):
        getattr(c, n).set_label = lambda t, n=n: said.__setitem__(n, t)
    hud.Hud.tick_audio(c)
    return said["mute_btn"], said["mic_btn"]


said = [press("Volume: 0.5"), press("Volume: 0.5 [MUTED]"), press("")]
check(f"a button says what a press does {said}", said == [("UNMUTE", "MUTE MIC"), ("UNMUTE", "UNMUTE MIC"), ("UNMUTE", "MIC")])

hud.app_name = lambda cls: {"firefox": "Firefox Web Browser"}.get(cls, cls)
names = [hud.player_name(p) for p in ("firefox.instance_1_9", "spotify", "")]
check(f"a player has its own name, not its bus's {names}", names == ["Firefox Web Browser", "Spotify", ""])


def graphics(st, read=None):
    """Return the GRAPHICS card for a state of the discrete GPU.

    That is its large word, its rows, and whether it offers NVIDIA-SMI. `read` is what the slower
    reading returned (state, holders, figures). Without it, none has come yet.
    """
    shown, words = {}, {}

    def row(name):
        return SimpleNamespace(set_text=lambda t: words.__setitem__(name, t),
                               get_parent=lambda: SimpleNamespace(set_visible=lambda on: shown.__setitem__(name, on)))
    c = SimpleNamespace(got=lambda _k: read is not None, poll={"gpu": read}, held={}, gpu_panel="gpu", gpu_rows=Control(),
                        hints={"gpu": SimpleNamespace(set_visible=lambda on: shown.__setitem__("hint", on))},
                        dgpu_big=SimpleNamespace(set_text=lambda t: words.__setitem__("is", t), set_css_classes=lambda _c: None),
                        dgpu_detail=row("now"), clients=row("used by"))
    real, hud.NVIDIA = hud.NVIDIA, True
    try:
        hud.Hud.tick_dgpu(c, st)
    finally:
        hud.NVIDIA = real
    return words["is"], {k: words[k] for k in ("now", "used by") if shown[k]}, shown["hint"]


check("only a card that is awake is called that", [graphics(s)[0] for s in ("active", "resuming", "unsupported", "error", "unknown", "", "suspended")]
      == ["AWAKE"] * 3 + ["ERROR"] + ["UNKNOWN"] * 2 + ["ASLEEP"])
check("a sleeping card says so once, and offers nothing that would wake it", graphics("suspended", ("suspended", [], "")) == ("ASLEEP", {}, False))
check("nor is there a row for a state that can't be read", [graphics(s, (s, [], ""))[1] for s in ("unknown", "none", "")] == [{}] * 3)
check("one that is awake says what it does and for whom", graphics("active", ("active", ["Hyprland", "ollama"], "52°C · 38 W · 17%"))
      == ("AWAKE", {"now": "52°C · 38 W · 17%", "used by": "Hyprland, ollama"}, True))
check("without figures it has no row for them", graphics("active", ("active", [], ""))[1] == {"used by": "none of your apps"})
check("what was read before it woke isn't shown", graphics("active", ("suspended", [], ""))[1] == {"now": "…", "used by": "…"} == graphics("active")[1])
check("a card in trouble says so once too", graphics("error", ("error", ["Hyprland"], ""))[1] == {"used by": "Hyprland"})


cpus = {"Intel(R) Core(TM) Ultra 9 275HX": "Intel Core Ultra 9 275HX", "AMD Ryzen 9 7950X 16-Core Processor": "AMD Ryzen 9 7950X",
        "Intel(R) Xeon(R) CPU E5-2680 v4 @ 2.40GHz": "Intel Xeon E5-2680 v4", "AMD Ryzen 7 7840U w/ Radeon 780M Graphics": "AMD Ryzen 7 7840U"}
check("a processor by the name people use", all(hud.cpu_name(f"vendor_id\t: x\nmodel name\t: {k}\nflags\t: a\n") == v for k, v in cpus.items()))
check("and none where it isn't told", hud.cpu_name("Processor\t: 0\n") == "")
check("a model without its source and tag", [hud.model_name(n) for n in ("hf.co/unsloth/Qwen3.6-35B-GGUF:Q4_K_M", "gemma4:31b", "?")]
      == ["Qwen3.6-35B-GGUF", "gemma4", "?"])


def arrows(clicks, saved):
    """Return where the console's wallpaper arrows end after these fast clicks.

    state.json has `saved` meanwhile.
    """
    asked = []
    c = SimpleNamespace(wall_want=None, wall_until=0.0, WALL_ID=hud.Hud.WALL_ID, wall_variants=lambda _k: ["a", "b", "c", "d"],
                        set_wall=asked.append, refresh_ctl=lambda: None, soon_ctl=lambda: None)
    c.wall_item = lambda st: hud.Hud.wall_item(c, st)
    real, hud.state = hud.state, lambda: {"wall": saved}
    try:
        for d in clicks:
            hud.Hud.step_wall(c, d)
        now = c.wall_item({"wall": saved})["scene"], c.wall_item({"wall": "d"})["scene"]
        return [a[0] for a in asked], now, c.wall_item({"wall": saved})["scene"]
    finally:
        hud.state = real


check("each quick click of the arrows counts", arrows((1, 1, 1), "a") == (["b", "c", "d"], ("d", "d"), "a"))
check("back as well", arrows((1, 1, -1), "a")[0] == ["b", "c", "b"])


def stopped(media):
    """The page of NOW PLAYING with this read (None: nothing yet), and its one line."""
    said = {}
    c = SimpleNamespace(got=lambda _k: media is not None, poll={"media": media}, show_art=lambda _t: None, spectrum=Control(),
                        m_stack=SimpleNamespace(set_visible_child_name=lambda n: said.__setitem__("page", n)),
                        m_none=SimpleNamespace(set_text=lambda t: said.__setitem__("line", t)))
    hud.Hud.tick_media(c)
    return said["page"], said["line"]


def clock(length):
    """The time the console writes 5 s into a track its player says is this long (µs)."""
    said = []
    c = SimpleNamespace(got=lambda _k: True, poll={"media": "\x1f".join(["Playing", "brave", "t", "", "", "", "5000000", length])},
                        m_time=SimpleNamespace(set_text=said.append), show_art=lambda _t: None, art_url="",
                        **{n: Control() for n in ("spectrum", "m_stack", "m_title", "m_sub", "m_bar", "m_player", "m_play")})
    hud.Hud.tick_media(c)
    return said[-1]


check("a live stream that says it lasts for ever has no length", [clock(n) for n in ("", str(2**63 - 1), "187000000")] == ["0:05", "0:05", "0:05 / 3:07"])


def rates(*readings):
    """Return what SysReader makes of these, a second apart.

    Each is the default route's interface, its bytes in, its bytes out.
    """
    real, now, left = (hud.hw.default_iface, hud.psutil.net_io_counters, hud.time), [100.0], list(readings)
    hud.hw.default_iface = lambda: left[0][0]
    hud.psutil.net_io_counters = lambda pernic=False: {k: SimpleNamespace(bytes_recv=rx, bytes_sent=tx) for k, rx, tx in (
        ("lo", 9 << 40, 9 << 40), left[0])} if pernic else None
    hud.time = SimpleNamespace(**{**vars(real[2]), "monotonic": lambda: now[0]})
    try:
        r, got = hud.SysReader(), []
        while left[1:]:
            del left[0]
            now[0] += 1
            got.append(tuple(round(x) for x in r()["net"]))
        return got
    finally:
        hud.hw.default_iface, hud.psutil.net_io_counters, hud.time = real


check("the network's rate is the default route's, from its own start on another",
      rates(("wlan0", 5000, 100), ("wlan0", 6000, 300), ("eth0", 9 << 30, 9 << 30), ("eth0", (9 << 30) + 50, 9 << 30), (None, 0, 0),
            ("eth0", (9 << 30) + 90, 9 << 30), ("eth0", 0, 0)) == [(1000, 200), (0, 0), (50, 0), (0, 0), (0, 0), (0, 0)])
check("nothing playing: one line and no buttons, once that is known", [stopped(m) for m in ("", None)] == [("none", "Nothing playing"), ("none", "…")])


def ollama_count(times):
    """Return how often the count of models is asked for while Ollama answers without it."""
    kicks = []
    poll = type("P", (dict,), {"kick": lambda _s, k: kicks.append(k), "at": {"models": 5.0}})(models=[], installed=None)
    c = SimpleNamespace(got=lambda _k: True, poll=poll, llm_asked=0.0, loaded=lambda _n: None,
                        **{n: Control() for n in ("llm_big", "llm_detail", "llm_vram", "llm_count")})
    c.llm_rows = Control()
    for at in times:
        poll.at["models"] = at
        hud.Hud.tick_ollama(c)
    return kicks


def ollama(models, count):
    """Return the card's large line for this answer, and the line below ("" for the rows)."""
    said = []
    c = SimpleNamespace(got=lambda _k: True, poll=type("P", (dict,), {"kick": lambda *_a: None, "at": {"models": 5.0}})(models=models, installed=count),
                        llm_asked=0.0, loaded=lambda _n: None, llm_big=SimpleNamespace(set_text=said.append, set_css_classes=lambda _c: None),
                        llm_rows=SimpleNamespace(say=lambda t="": said.append(t)), llm_detail=Control(), llm_vram=Control(),
                        llm_count=SimpleNamespace(set_text=lambda _t: None, get_parent=Control))
    hud.Hud.tick_ollama(c)
    return said


check("nothing in memory is one line", [ollama([], n)[1] for n in (5, 1, 0, None)]
      == ["Nothing in memory, 5 models on disk", "Nothing in memory, 1 model on disk", "No models on disk", "Nothing in memory"])
check("no answer isn't idle", ollama(None, None) == ["NO ANSWER", "Still trying…"])
check("a model in memory has its rows", ollama([{"name": "gemma4:31b", "size_vram": 1 << 30}], 5) == ["gemma4", ""])


check("a count that is missing is asked for with each new answer, once", ollama_count((5.0, 5.0, 8.0)) == ["installed"] * 2)


def sink(desc, nick=""):
    return hud.sink_name(f'id 57, type PipeWire:Interface:Node\n    device.id = "50"\n  * node.description = "{desc}"\n'
                         f'  * node.name = "alsa_output"\n' + (f'  * node.nick = "{nick}"\n' if nick else ""))


check("an output by its short name", sink("800 Series Chipset Family Audio Context Engine (ACE) Speaker", "Speaker") == "Speaker")
check("one whose nick says something else keeps its own", sink("Schiit Modi Analog Stereo", "USB Audio") == "Schiit Modi Analog Stereo")
check("one with no nick", sink("WH-1000XM5") == "WH-1000XM5" and hud.sink_name("") == "")


def spectrum():
    """The bars under a made-up frame clock: how long it runs, and where they end."""
    at, ticking, drawn, n = [0], [], [], hud.Spectrum.BARS
    # only its sums: no widget, because there is no display here
    bars = type("Bars", (), {"_aim": hud.Spectrum._aim, "on_frame": hud.Spectrum.on_frame, "BARS": n, "on": True, "born": 0.0,
                             "frame_cb": None, "last": None, "vals": [0.0] * n, "target": [0.0] * n, "drawn": [0.0] * n,
                             "add_tick_callback": lambda _s, fn: ticking.append(fn) or len(ticking),
                             "queue_draw": lambda s: drawn.append(s.vals[0])})()

    def frames(most):
        n = 0
        while bars.frame_cb is not None and n < most:
            at[0] += 4167
            n += 1
            ticking[-1](None, SimpleNamespace(get_frame_time=lambda: at[0]))
        return n
    bars._aim([0.0] * bars.BARS)
    silent = len(ticking)
    bars._aim([0.5] * bars.BARS)
    up = frames(10000)
    bars._aim([0.0] * bars.BARS)
    bars._aim([0.0] * bars.BARS)
    drawn.clear()
    down = frames(10000)
    return silent, up, down, bars.vals == [0.0] * bars.BARS, len(ticking), drawn


silent, up, down, landed, clocks, drawn = spectrum()
check(f"the spectrum's frame clock runs while its bars move, and only then {silent, up, down, clocks}",
      silent == 0 and 20 < up < 60 and 100 < down < 250 and clocks == 2)
check("and they end where the sound has them", landed and len(drawn) > 50)
steps = [(a - b) * 34 for a, b in zip(drawn, drawn[1:], strict=False)]    # px
check(f"gliding there, no jump at the end ({max(steps[-20:]):.2f} px)", max(steps[-20:]) < 0.5)
sys.exit(_rig.done())
