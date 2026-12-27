"""AI: Claude's plan limits, and the local models in Ollama."""
from __future__ import annotations

import json
import math
import os
import shutil
import time

from gi.repository import Gio, Gtk, Pango

from common import claudeuse, labels
from common.labels import SEP
from common.ollama import get as ollama_get, url as ollama_url  # noqa: F401

from .core import DG, HOME, bg, last_line, launch, out, Reader, run
from .ui import G, act, Arm, box, button, clear, group, item, Keyed, lbl, meter, note, section, set_item
from .values import NONE, colour, put, say
from .base import Panel


RECENT_S = 300                                # s. At an open, an older reading is renewed


def until(iso: str | None, pct: float) -> str:
    """Return "Resets Thu 14:59, in 2 days 3 h" for an ISO time, or the last figure after it.

    Beyond a week it has the date: "Resets 24 Jan 14:59".
    """
    at = claudeuse.epoch(iso)
    if at is None:
        return ""
    left = at - time.time()
    time.tzset()                                  # the time zone can change after login
    t = time.strftime("%a %H:%M" if abs(left) < 6 * 86400 else "%-d %b %H:%M", time.localtime(at))
    return f"Reset {t}. Last seen at {percent(pct)}." if left <= 0 else f"Resets {t}, in {labels.span(left)}"


def percent(value: float) -> str:
    val = math.floor(value * 10 + 1e-6) / 10          # down, never up: 100 % means that the limit is reached
    return f"{val:.0f}%" if val.is_integer() else f"{val:.1f}%"


def age_word(at: float | None) -> str:
    """Return how old the reading is, for the header."""
    if not at:
        return ""
    age = time.time() - at
    return "just now" if age < 60 else f"{labels.span(age)} ago"


def opencode_path() -> str | None:
    """Return opencode's path, or None. Its installer uses ~/.opencode/bin, not on the PATH."""
    p = HOME / ".opencode" / "bin" / "opencode"
    return str(p) if os.access(p, os.X_OK) else shutil.which("opencode")


class AI(Panel):
    """Claude's plan limits and Ollama's models. common/claudeuse.py says where the limits are from.

    `digitalis claude-usage on` turns them on, and so does the button that is there while they're off.
    """
    name = "ai"
    ahead = True
    interval = 5000

    def build(self) -> None:
        self.limits = box(True)
        self.lnames: tuple = ()                   # the limits in order. Two can have one name
        self.lrows: list[tuple] = []
        self.c_err = note()                       # why there is no usage, such as no login
        self.c_err.set_max_width_chars(48)

        # Off, it says what the command would do: it writes to Claude Code's settings.
        self.offer = box(spacing=12, cls="quick-opt")
        words = lbl("Show how much of your plan is used. This adds Digitalis to Claude Code's status line.", "quick-note", 0.0)
        words.set_wrap(True)
        words.set_hexpand(True)
        self.turn = button("TURN ON", "quick-btn", self.turn_on)
        self.turn.set_valign(Gtk.Align.CENTER)
        self.offer.append(words)
        self.offer.append(self.turn)
        self.offer.set_visible(False)
        self.turning, self.turn_err = False, ""

        self.o_state = lbl(NONE, "quick-tag", 1.0)
        self.models = box(True)
        self.model_rows = Keyed(self.models)
        # Show only what is installed.
        claude_bin = shutil.which("claude")
        self.has_claude = bool(claude_bin) or (HOME / ".claude").is_dir()      # its login is in ~/.claude
        # Ollama on this machine, or elsewhere through OLLAMA_HOST.
        self.has_ollama = bool(shutil.which("ollama")) or bool(os.environ.get("OLLAMA_HOST"))
        tools = [(G["claude"], "CLAUDE CODE", ("agent", "claude"), claude_bin),
                 (G["console"], "OPENCODE", ("agent", "opencode"), opencode_path())]
        acts = group("Open")
        acts.add_css_class("quick-acts")
        for glyph, word, cmd, there in tools:
            if there:
                acts.append(act(glyph, word, lambda c=cmd: (self.app.close(), launch(DG, *c))))
        rows = []
        if self.has_claude:
            rows += [section("CLAUDE"), self.limits, self.offer, self.c_err]
        if self.has_ollama:
            rows += [section("OLLAMA", self.o_state), self.models]
        self.first_act = acts.get_first_child()    # takes the focus of a model that is on its way out
        if self.first_act is not None:
            rows.append(acts)
        if not (self.has_claude or self.has_ollama):
            rows.insert(0, note("Nothing to read yet. Claude's limits and local Ollama models appear here."))
            rows[0].add_css_class("lead")
        for w in rows:
            self.body.append(w)
        if self.has_ollama:
            self.foot("All models", lambda: (self.app.close(), launch(DG, "llm")))
            self.first_act = self.first_act or self.box.get_last_child()
        self.mkey = None
        self.d: dict | None = None                 # Ollama's last reading
        self.unloading: set[str] = set()
        self.stuck: dict[str, str] = {}            # model -> why its unload failed
        self.usage = Reader(self.read_usage, self.reading("usage", self.show_claude))
        self.fetching = False
        # Show a new reading as soon as any process has written it.
        self.written = Gio.File.new_for_path(str(claudeuse.LIVE)).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.written.connect("changed", lambda *_a: self.usage() if self.app.current == self.name else None)
        self.ollama = Reader(self.read_ollama, self.reading("ollama", self.show_ollama))

    @staticmethod
    def read_usage() -> dict:
        """Return the last reading from its file. Without one, `digitalis claude-usage` says why."""
        return claudeuse.read() or json.loads(out(DG, "claude-usage", timeout=12) or "{}")

    def fetch(self) -> None:
        """Get a new reading if the last one is old or missing. Takes about 3 s, on a thread."""
        if self.fetching or time.time() - (labels.finite(claudeuse.read().get("at")) or 0) < RECENT_S:
            return
        self.fetching = True
        self.sub("updating…")

        def done(_res) -> None:
            self.fetching = False
            self.usage()
        bg(lambda: out(DG, "claude-usage", "refresh", timeout=100), done)

    def turn_on(self) -> None:
        """Show the limits from now on, and get the first reading. That takes about 3 s."""
        if self.turning:
            return
        self.turning, self.turn_err = True, ""
        self.turn.set_label("TURNING ON…")

        def done(res) -> None:
            self.turning = False
            self.turn.set_label("TURN ON")
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            self.turn_err = "" if ok else last_line(said) or "The limits weren't turned on."
            self.usage.stale()
            self.usage()
        bg(lambda: run(DG, "claude-usage", "on", timeout=100), done)

    def disarm_all(self) -> None:
        for _row, _vram, arm, _nt in (parts for _w, parts in self.model_rows.rows.values()):
            if arm.on():
                arm.at = -1e9
                arm.armed(False)

    def closed(self) -> None:
        self.disarm_all()                          # the next first press only asks

    def opened(self) -> None:
        self.turn_err = ""
        if self.stuck:                             # from the last time the panel was open
            self.stuck.clear()
            self.mkey = None
        self.expect(*(("usage",) if self.has_claude else ()), *(("ollama",) if self.has_ollama else ()))
        self.refresh()
        if self.has_claude:
            self.fetch()

    def refresh(self) -> None:
        if self.has_claude:
            self.usage()
        if self.has_ollama:
            self.ollama()
        if not (self.has_claude or self.has_ollama):
            self.sub("")

    @staticmethod
    def read_ollama() -> dict:
        """Return what is loaded in Ollama and how many models there are.

        `up` False: no Ollama. `late`: it is there, but didn't answer in time or failed, as while it
        loads a model. `loaded` is then unknown, not empty. `count` None: unknown.
        """
        d = {"up": True, "loaded": [], "count": None}
        try:
            d["loaded"] = ollama_get("ps").get("models", [])
        except Exception as e:  # noqa: BLE001
            from urllib.error import HTTPError     # ollama_get has imported it
            if not (isinstance(e, (TimeoutError, HTTPError)) or isinstance(getattr(e, "reason", None), TimeoutError)):
                return {"up": False}
            d["late"] = True
        try:
            d["count"] = len(ollama_get("tags").get("models", []))
        except Exception:  # noqa: BLE001
            pass
        return d

    def show_claude(self, u) -> None:
        if isinstance(u, Exception) or not isinstance(u, dict):
            u = {}
        lims = u.get("limits")
        lims = lims if isinstance(lims, list) and lims else ([{"name": "WEEK", "pct": u["week"], "reset": u.get("week_reset")}]
                                   if u.get("week") is not None else [])
        # Leave out a limit without a usable number. The endpoint can change.
        lims = [{**x, "name": str(x.get("name") or "LIMIT"), "pct": max(0.0, pct)}
                for x in lims if isinstance(x, dict) and (pct := labels.finite(x.get("pct"))) is not None]
        names = tuple(x["name"] for x in lims)
        if names != self.lnames:                # rebuild only for another set of limits
            clear(self.limits)
            self.lnames, self.lrows = names, []
            same = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)     # the meters start at one line
            for n in names:
                r = box(spacing=10, cls="quick-limit")
                v, lv, when = lbl("", "quick-val", 1.0), meter(), lbl("", "quick-status", 0.0)
                lv.set_valign(Gtk.Align.CENTER)       # 6 px as every meter, not the row's height
                key = lbl(n.capitalize(), "quick-limit-name")
                key.set_ellipsize(Pango.EllipsizeMode.END)
                key.set_max_width_chars(16)
                same.add_widget(key)
                r.append(key)
                r.append(lv)
                r.append(v)
                self.limits.append(r)
                self.limits.append(when)
                self.lrows.append((v, lv, when))
        now = [x for x in lims if not claudeuse.ended(x.get("reset"))]      # not reset since the reading
        for x, (v, lv, when) in zip(lims, self.lrows, strict=True):
            lev = labels.level("plan", x["pct"]) if x in now else ""
            put(v, percent(x["pct"]) if x in now else NONE, lev)
            lv.set_value(min(100.0, math.floor(x["pct"] * 10 + 1e-6) / 10) if x in now else 0)
            colour(lv, lev)
            how = ("" if x not in now else "used up" if x["pct"] >= 100 else
                   "closest to its limit" if x.get("active") and len(now) > 1 else "")
            when.set_text(SEP.join(filter(None, (until(x.get("reset"), x["pct"]), how))))
            when.set_visible(bool(when.get_text()))
        err = last_line(str(u.get("error") or ""), 120)
        off = bool(u.get("off")) and not lims
        self.offer.set_visible(off)
        say(self.c_err, "" if lims else self.turn_err if off else err or "No reading yet")
        # "Not read yet" is a note, not a fault. That it can't be turned on is one.
        (self.c_err.add_css_class if off else self.c_err.remove_css_class)("bad")
        self.sub("updating…" if self.fetching else age_word(labels.finite(u.get("at"))) if lims else "off" if off else "no reading")

    def show_ollama(self, d) -> None:
        if isinstance(d, Exception):
            d = {"up": False}
        had = self.d if self.d and self.d.get("up") else {}
        # Keep the last list, and why an unload failed. None if there is no list: unknown.
        if d.get("late"):
            d["loaded"] = had.get("loaded")
        if d.get("up") and d.get("count") is None:
            d["count"] = had.get("count")
        self.d = d
        late = bool(d.get("late"))
        self.o_state.set_text("—" if not d.get("up") else "LAST READING" if late and d["loaded"] is not None
                              else "…" if late else "LOADED" if d["loaded"] else "IDLE")
        if not self.has_claude:
            self.sub("—" if not d.get("up") else "still trying…" if late else
                     f"{len(d['loaded'])} loaded" if d["loaded"] else "Ollama idle")
        (self.o_state.add_css_class if d.get("up") and d["loaded"] else self.o_state.remove_css_class)("on")
        loaded = [m for m in d.get("loaded") or [] if isinstance(m, dict)]
        there = {m.get("name") for m in loaded}
        self.unloading &= there                    # out of memory: done
        known = d.get("up") and d["loaded"] is not None
        self.stuck = {n: why for n, why in self.stuck.items() if n in there or not known}
        # The key has the memory to 0.1 GiB, so the figure follows a model that is being loaded.
        key = (d.get("up"), known, tuple((m.get("name"), self.vram(m)) for m in loaded),
               d.get("count"), tuple(sorted(self.unloading)), tuple(sorted(self.stuck.items())))
        if key == self.mkey:
            return
        self.mkey = key
        by = {str(m.get("name", "?")): m for m in loaded} if d.get("up") else {}

        def fill(name: str, parts) -> None:
            row, vram, arm, nt = parts
            going = name in self.unloading
            nt.set_text(self.stuck.get(name, ""))
            nt.set_visible(name in self.stuck)
            vram.set_text(self.vram(by[name]))
            if going or arm.at < 0:                  # armed, it says SURE?
                set_item(row, tag="unloading…" if going else "unload", tag_cls="")
            set_item(row, current=not going)         # on its way out: not lit
            if going and row.get_sensitive() and (win := row.get_root()) is not None and win.get_focus() is row:
                self.focus_after(name)
            row.set_sensitive(not going)
        # A loaded model is lit, as a connected device is. A press unloads it, and asks once more,
        # because it takes a minute to load again.
        self.model_rows.sync(list(by), self.model_row, fill,
                             empty="Ollama isn't answering. Still trying…" if not d.get("up") else
                             "Ollama hasn't said what is in memory. Still trying…" if not known else
                             "Nothing in memory" + ("" if (n := d.get("count")) is None else
                                                    f", {n or 'no'} model{'' if n == 1 else 's'} on disk"))

    @staticmethod
    def vram(m: dict) -> str:
        """Return how much GPU memory a loaded model takes, or "CPU" if it has none."""
        v = labels.finite(m.get("size_vram"))
        return NONE if v is None else labels.gib(v) if v > 0 else "CPU"

    def focus_after(self, name: str) -> None:
        """Move the focus off a row that will stop taking it: to a model beside it, or a button."""
        names = list(self.model_rows.rows)
        i = names.index(name)
        for n in (*names[i + 1:], *reversed(names[:i])):
            row = self.model_rows.rows[n][1][0]
            if n not in self.unloading and row.grab_focus():
                return
        if self.first_act is not None:
            self.first_act.grab_focus()

    def model_row(self, name: str) -> tuple[Gtk.Widget, tuple]:
        vram = lbl("", "quick-val", 1.0)
        holder: list = []
        row, tag = item(G["robot"], name, "unload", True, lambda: holder[0].press(), extra=vram)

        # The end of a long name tells versions apart.
        row.get_child().get_first_child().get_next_sibling().set_ellipsize(Pango.EllipsizeMode.MIDDLE)

        def armed(on: bool) -> None:
            if name not in self.unloading:
                tag.set_text("SURE?" if on else "UNLOAD")
                (tag.add_css_class if on else tag.remove_css_class)("warn")
        holder.append(Arm(row, armed, lambda: self.unload(name)))
        nt = note(bad=True)                         # why its last unload failed
        nt.add_css_class("under-row")
        wrap = box(True)
        wrap.append(row)
        wrap.append(nt)
        return wrap, (row, vram, holder[0], nt)

    def unload(self, name: str) -> None:
        if name in self.unloading:
            return
        self.unloading.add(name)
        self.stuck.pop(name, None)
        self.ollama.stale()
        if self.d:
            self.show_ollama(self.d)                # at once: "unloading…", and no more clicks

        def done(res) -> None:
            if isinstance(res, Exception):
                self.unloading.discard(name)
                self.stuck[name] = "It's still loaded."
                self.mkey = None
                if self.d:
                    self.show_ollama(self.d)
            self.ollama.stale()
            self.ollama()
        bg(lambda: ollama_get("generate", {"model": name, "keep_alive": 0}), done)
