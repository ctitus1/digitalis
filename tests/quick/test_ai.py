#!/usr/bin/env python3
"""AI: an Ollama model whose unload fails says so under its row, until it is tried again."""
import os
import time
from datetime import UTC, datetime
from urllib.error import HTTPError

from _rig import App, panels, run, spin, world

world()
q = panels("ai")


def test_failed_unload() -> None:
    p = q.AI(App())
    p.has_claude = False
    d = {"up": True, "loaded": [{"name": "qwen", "size_vram": 2**30}], "count": 3}
    p.ollama.read = lambda: d
    answers = [OSError("HTTP Error 500: busy"), None]

    def ask(_path, _body=None):
        if isinstance(a := answers.pop(0), Exception):
            raise a
        return {}
    q.ollama_get = ask
    p.show_ollama(d)
    row, _vram, _arm, nt = p.model_rows.rows["qwen"][1]
    p.unload("qwen")
    assert not row.get_sensitive() and not nt.get_visible()
    assert spin(lambda: nt.get_visible())
    assert nt.get_text() == "It's still loaded." and row.get_sensitive()
    p.show_ollama(d)                                   # a live read leaves it there
    assert nt.get_visible()
    d2 = {**d, "loaded": []}
    p.ollama.read = lambda: d2
    p.unload("qwen")                                   # tried again: gone with the model
    assert not nt.get_visible()
    assert spin(lambda: not p.model_rows.rows)
    assert not p.stuck and not p.unloading


def test_what_one_answer_cannot_say() -> None:
    """Each of the two questions can fail alone.

    The row that says why an unload failed stays until Ollama says that the model is gone.
    """
    says = {"ps": {"models": [{"name": "qwen", "size_vram": 2**30}]}, "tags": {"models": [{}, {}, {}]}}

    def ask(path, _body=None):
        if isinstance(a := says[path], Exception):
            raise a
        return a
    q.ollama_get = ask
    p = q.AI(App())
    p.has_claude = False
    p.show_ollama(p.read_ollama())
    p.stuck["qwen"] = "Couldn't unload: timed out"
    for path in ("tags", "ps"):
        was, says[path] = says[path], TimeoutError("timed out")
        p.show_ollama(p.read_ollama())
        assert "qwen" in p.stuck and "qwen" in p.model_rows.rows and p.o_state.get_text() == ("LAST READING" if path == "ps" else "LOADED"), path
        says[path] = was
    says["ps"] = {"models": []}
    says["tags"] = HTTPError("", 500, "busy", None, None)
    p.show_ollama(p.read_ollama())
    assert not p.stuck and not p.model_rows.rows and p.d["count"] == 3
    says["ps"] = says["tags"] = OSError("Connection refused")
    p.show_ollama(p.read_ollama())
    assert p.o_state.get_text() == "—"


def test_no_answer_is_not_nothing_loaded() -> None:
    """Ollama runs but hasn't said what is loaded.

    This happens as the panel first opens, or after it was off.
    """
    late = {"up": True, "loaded": [], "count": None, "late": True}
    p = q.AI(App())
    p.has_claude = False
    p.stuck["qwen"] = "Couldn't unload: timed out"

    def text() -> str:
        w = p.models.get_first_child()
        return w.get_label() if isinstance(w, q.Gtk.Label) else ""
    for before in (None, {"up": False}):
        if before:
            p.show_ollama(before)
            assert text() == "Ollama isn't answering. Still trying…"
        p.show_ollama(dict(late))
        assert (p.o_state.get_text(), text(), p.last_sub) == ("…", "Ollama hasn't said what is in memory. Still trying…", "still trying…")
        assert p.stuck
    p.show_ollama({"up": True, "loaded": [], "count": 2})
    assert text().startswith("Nothing in memory") and not p.stuck


def test_a_limit_past_its_reset_is_an_old_reading() -> None:
    """Claude Code hasn't run since the window ended.

    There is no alarm colour.
    """
    p = q.AI(App())
    at = lambda s: datetime.fromtimestamp(time.time() + s, UTC).isoformat()

    def show(week: int, hours: int) -> list:
        p.show_claude({"limits": [{"name": "WEEK", "pct": 75.0, "reset": at(week), "active": False},
                                  {"name": "5 HOURS", "pct": 96.0, "reset": at(hours), "active": True}]})
        return [(v.has_css_class("warn") or v.has_css_class("bad"), "closest to its limit" in when.get_text(),
                 v.get_text() == "—" and when.get_text().startswith("Reset ") and "Last seen at" in when.get_text())
                for v, _lv, when in p.lrows]
    assert show(9000, 900) == [(True, False, False), (True, True, False)]
    assert show(9000, -60) == [(True, False, False), (False, False, True)]
    assert show(-60, -60) == [(False, False, True)] * 2


def test_a_reset_is_told_in_the_present_time_zone() -> None:
    """TZ stands in for /etc/localtime: the C library keeps both."""
    was = os.environ.get("TZ")
    at = time.time() + 7200
    try:
        for zone, off in (("AAA+3", -3), ("BBB-4", 4)):
            os.environ["TZ"] = zone
            assert time.strftime("%a %H:%M", time.gmtime(at + off * 3600)) in q.until(datetime.fromtimestamp(at, UTC).isoformat(), 5), zone
    finally:
        os.environ.pop("TZ") if was is None else os.environ.update(TZ=was)
        time.tzset()


if __name__ == "__main__":
    run(globals())
