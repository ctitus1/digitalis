#!/usr/bin/env python3
"""The panels' texts and the room they take: one width for MEDIA and AUDIO, the figures' states."""
import json

from _rig import App, panels, run, world

world(bus=True)
audio, media, mpris, power, registry, system, ui = (panels(m) for m in ("audio", "media", "mpris", "power", "registry", "system", "ui"))
Gtk = media.Gtk
TITLE = "A very long name for a song, with (feat. a great many people) and a remix by somebody else, live"


def width(p) -> tuple[int, int]:
    return p.box.measure(Gtk.Orientation.HORIZONTAL, -1)[:2]


def test_a_songs_title_does_not_widen_the_card() -> None:
    for cls in (media.Media, audio.Audio):
        p = cls(App())
        card = p.cards.cards[""] if p.cards.cards else media.MediaCard(p.app)
        card.outer.set_visible(True)
        for w in (card.title, card.sub):
            w.set_text(TITLE)
        least, natural = width(p)
        assert natural == least < registry.WIDTH[cls.name], (cls.name, least, natural)


def test_what_two_streams_of_one_app_are_called() -> None:
    def names(*streams: tuple[str, str]) -> list[str]:
        """What AUDIO calls these streams (application, what it plays)."""
        nodes = [{"id": i, "type": "PipeWire:Interface:Node", "info": {"props": {
            "media.class": "Stream/Output/Audio", "application.name": app, "media.name": name}}} for i, (app, name) in enumerate(streams)]
        real, audio.out = audio.out, lambda *cmd, **_k: json.dumps(nodes) if cmd == ("pw-dump",) else "Volume: 0.50"
        try:
            return [n for _i, n, _v in audio.Audio.read()["apps"]]
        finally:
            audio.out = real
    s = audio.SEP
    assert names(("Mixxx", "Mixxx output"), ("mpv", "a.mp3")) == ["Mixxx", "mpv"]
    assert names(("Mixxx", "Mixxx output"), ("Mixxx", "Mixxx cue")) == [f"Mixxx{s}output", f"Mixxx{s}cue"]
    assert names(("Mixxx", "Mixxx output"), ("Mixxx", "output")) == [f"Mixxx{s}Mixxx output", f"Mixxx{s}output"]
    assert names(("Mixxx", "Mixxx"), ("Mixxx", "")) == ["Mixxx", "Mixxx"]


def test_two_streams_of_one_app() -> None:
    p = audio.Audio(App())
    level = (50.0, False)
    p.show({"sinks": [], "sources": [], "out": level, "in": level, "more": 0,
            "apps": [(7, f"Mixxx{audio.SEP}output", level), (8, f"Mixxx{audio.SEP}{TITLE}", level)]})
    labels = [p.app_list.rows[i][1].get_parent().get_first_child() for i in (7, 8)]
    assert all(l.get_ellipsize() == audio.Pango.EllipsizeMode.MIDDLE for l in labels)


def test_a_stream_that_gets_another_name_is_called_that() -> None:
    """A stream that gets another name is called that, also by a screen reader.

    Here it is Mixxx's output, once the cue is gone and something else is called "output".
    """
    called, real, level = {}, ui.name_it, (50.0, False)
    ui.name_it = lambda w, text: (called.__setitem__(w, text), real(w, text))
    try:
        p = audio.Audio(App())
        for name in ("output", "Mixxx output"):
            p.show({"sinks": [], "sources": [], "out": level, "in": level, "more": 0, "apps": [(7, f"Mixxx{audio.SEP}{name}", level)]})
            s = p.app_list.rows[7][1]
            want = f"Mixxx{audio.SEP}{name} volume"
            assert (called[s.scale], called[s.icon]) == (want, f"Mute m{want[1:]}"), called
    finally:
        ui.name_it = real


def test_the_battery_says_its_draw_where_there_is_one() -> None:
    p = power.Power(App())
    for status, pw, said in (("Full", 0, ""), ("Not charging", 0, ""), ("Discharging", 0, ""), ("Charging", 0, ""), ("Discharging", 9e6, "Using 9.0 W"),
                             ("Charging", 9e6, "Charging at 9.0 W"), ("Not charging", 9e6, "")):
        p.show_battery({"cap": 98, "status": status, "pw": pw, "en": 5e7, "full": 6e7})
        assert (p.draw.get_text() if p.draw.get_visible() else "") == said, (status, pw)
        assert (p.state.get_text() == "Not charging") == (status == "Not charging")


def test_temperature_and_the_sleeping_gpu() -> None:
    system.System.SAMPLE_MS = 3_600_000
    p = system.System(App())
    d = {**p.read(), "freq": 2.5}                      # this machine's own figures: not for the graphs
    for t, cls in ((84.4, None), (84.6, "warn"), (91.4, "warn"), (91.6, "bad"), (60.0, None), (None, None)):
        p.show({**d, "tcpu": t}, push=False)
        assert [c for c in ("warn", "bad") if p.temp_info.has_css_class(c)] == ([cls] if cls else []), t
    for state, util, height in (("suspended", None, 6), ("active", 40.0, 34), ("suspended", None, 34)):
        p.show({**d, "gpu": (state, [], "", util)})
        assert p.gpu_spark.get_content_height() == height, state       # what it did stays till it has aged out
    for _ in range(len(p.gpu_spark.vals)):
        p.show({**d, "gpu": ("suspended", [], "", None)})
    assert p.gpu_spark.get_content_height() == 6
    assert "GHz" not in p.cpu_info.get_text() and p.clock_info.get_text().startswith("2.5 GHz")


if __name__ == "__main__":
    run(globals())
