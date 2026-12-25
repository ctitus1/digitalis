"""The manager's settings pane: the picked item, its effect, layers, frame or camera, DETAILS."""
from __future__ import annotations

import contextlib
from pathlib import Path

from gi.repository import GLib, Gtk, Pango

import library as L
from common import labels
from manage.base import (
    CHOICE_NAMES, GLYPH, MEDIA, PREFS, RIG_PARAMS, RUN, SEP, SIDE_W, TAB_KIND, VA_PLUGINS, bg, box, btn, clear,
    drop_popover, lbl, mesh_anims, read_json, reason, run_dg, scene_still, spacer, trough, wheel_scrolls)
from manage.views import StripView, cut_name, cut_tip, draw_progress


def number(v: float, span: float, whole: bool = False, unit: str = "") -> str:
    """Return a setting's value as shown: whole for a range of 10 or more, else with 2 decimals."""
    return (f"{round(v):,}" if whole or span >= 10 else f"{v:.2f}") + unit


class Settings:
    """The settings pane, mixed into manager.Manager."""

    # ── the settings pane ───────────────────────────────────────────────────
    def item_for(self, kind: str, key: str) -> dict:
        """Return the item that a tile stands for.

        If it is on the wallpaper, that item. If not, what is in use is carried over to it
        (library.carry): the pick in the panes, or else what is on the wallpaper, or else this
        kind's last item.
        """
        cur = labels.state_item(self.st)
        if kind == "scene":                         # all scenes share their layers
            scenes = labels.state_item({"wall": key, "wall_layers": self.st.get("wall_layers"), "wall_scenes": self.st.get("wall_scenes")})
            item = {"kind": "scene", "scene": key}
            if L.layers("scene"):
                item |= {"layers": list(scenes.get("layers") or []), "params": dict(scenes.get("params") or {})}
                self.fit_layers(item)
            return item
        k = "clip" if kind == "feed" else "model"
        if cur.get("kind") == kind and cur.get(k) == key:
            return {**cur, "params": dict(cur.get("params") or {})}
        media = ("feed", "mesh")
        if (self.edit or {}).get("kind") in media:
            using = self.edit
        elif self.media_pick is not None and self.media_pick_t >= self.st_t:   # picked on another tab and not saved yet
            using = self.media_pick
        else:                                         # the wallpaper, also if it was changed elsewhere since
            using = cur if cur.get("kind") in media and self.st["wall_on"] else None
        last = self.st.get("wall_feed" if kind == "feed" else "wall_mesh") or {}
        item = L.carry(kind, key, using, last)
        if kind == "feed":
            item.setdefault("fit", "fill")
            item.setdefault("overlay", False)
        else:
            item.setdefault("rig", L.DEFAULT_RIG)
            item.setdefault("floor", "grid")
        if not item.get("look"):                     # nothing in use and no last one: its own or the default
            item["look"] = self.entry(kind, key).get("look") or (L.DEFAULT_FEED_LOOK if kind == "feed" else L.DEFAULT_MESH_LOOK)
        if L.layers(kind):
            self.fit_layers(item)
        else:
            item.pop("layers", None)
        return item

    def inspect(self, key: str | None, keep_edit: bool = False) -> None:
        kind = TAB_KIND[self.tab]
        if kind == "reel":
            return self.inspect_reel()
        if key is None:
            self.edit, self.edit_for = None, (self.tab, None)
        elif not (keep_edit and self.edit_for == (self.tab, key) and self.edit is not None):
            self.edit = self.item_for(kind, key)
            self.edit_for = (self.tab, key)
        self.build_settings()

    def refresh(self, key: str | None) -> None:
        """Rebuild the panes if what they show has changed, unless a control there is in use."""
        if self.pane_sig(self.tab, key) != self.insp_sig and not self.insp_busy():
            self.inspect(key, keep_edit=True)

    def pane_sig(self, tab: str, key: str | None) -> tuple:
        """Return what the panes show of an entry, for comparing.

        Its import's token is in it, because RETRY from the command line may begin and end between
        two looks at the index.
        """
        kind = TAB_KIND[tab]
        e = self.entry(kind, key)
        return (tab, key, e.get("state"), e.get("stage"), round(float(e.get("p") or 0), 2), e.get("name"),
                tuple((k, r["name"], r.get("token")) for k, r in self.lib.get("reels", {}).items()), self.made(kind, key), self.own_sig, *self.own_faults.values())

    def build_settings(self) -> None:
        """Rebuild the settings pane for the selection, and show the effects for the same import.

        The scroll position and the control with the keyboard are kept (pane_again).
        """
        tab, key = self.edit_for or (self.tab, None)
        if tab == "reels":
            return self.inspect_reel()
        kind = TAB_KIND[tab]
        with self.pane_again(self.pane_sig(tab, key)):
            if key is None:
                self.inspect_none(kind)
            elif kind == "scene":
                self.inspect_scene(key)
            else:
                self.inspect_media(kind, key)
        if tab in MEDIA and tab == self.tab:
            self.show_fx(kind, key if self.playable(kind, key) else None, key)

    @contextlib.contextmanager
    def pane_again(self, sig: tuple):
        """Empty the settings pane, let the caller fill it, and restore scroll and focus.

        `sig` is what it will show, the tab and the key first. If those two are other ones, the pane
        starts at the top.
        """
        adj = self.side_scroll.get_vadjustment()
        keep = adj.get_value() if self.insp_sig is not None and self.insp_sig[:2] == sig[:2] else 0.0
        self.insp_sig = sig
        f = self.win.get_focus() if self.win else None
        inside = f is not None and (f is self.side or f.is_ancestor(self.side))
        tag = next((k for k, w in self.tagged.items() if w is f), None) if inside else None
        for b in (self.side_top, self.insp, self.side_acts):
            clear(b)
        self.title_row_box, self.rename_back, self.hero_view = None, None, None
        self.reel_menu, self.reel_menu_pop, self.undo_btn = None, None, None
        self.tagged, self.resets = {}, {}
        yield
        self.side_acts.set_visible(self.side_acts.get_first_child() is not None)
        self.update_undo()
        if keep:
            GLib.idle_add(lambda: (adj.set_value(min(keep, max(0.0, adj.get_upper() - adj.get_page_size()))), False)[1])
        if inside:
            w = self.tagged.get(tag) if tag else None
            GLib.idle_add(lambda: ((w is not None and w.get_root() is not None and w.grab_focus()) or self.focus_grid(), False)[1])

    def title_row(self, text: str, rename: bool = False) -> None:
        row = box(spacing=8, cls="wm-title-row")
        name = lbl(text, "wm-title", 0.0, ellipsize=True)
        cut_name(name, name, name.get_text)
        row.append(name)
        if rename:
            b = btn("RENAME", "wm-btn", self.rename_start, "Rename (F2)")
            b.set_valign(Gtk.Align.CENTER)
            row.append(b)
        self.side_top.append(row)
        self.title_row_box = row

    def acts(self, playlist: bool = True, remove: bool = False) -> None:
        """Add the buttons below the settings: ADD TO PLAYLIST, UNDO, and REMOVE at the right."""
        if playlist:
            self.side_acts.append(self.reel_button())
        self.undo_btn = btn("UNDO", "wm-btn", self.undo, "Undo (Ctrl+Z)")
        self.side_acts.append(self.undo_btn)
        if remove:
            self.side_acts.append(spacer())
            self.side_acts.append(btn("REMOVE", "wm-btn quiet", self.remove, "Remove from the library"))

    def update_undo(self) -> None:
        if self.undo_btn is not None and self.undo_btn.get_root() is not None:
            self.undo_btn.set_sensitive(bool(self.history or self.trash or self.reel_back) and not self.committing)

    def section(self, text: str, right: str = "", reset: Gtk.Button | None = None) -> None:
        """Add a block's heading, with a RESET button and `right` (a cost, a count) beside it."""
        line = box(spacing=8, cls="wm-secline")
        line.set_baseline_position(Gtk.BaselinePosition.CENTER)
        name = lbl(text.upper(), "wm-sec flat", 0.0, ellipsize=True)
        for w in (name, reset, lbl(right, "wm-cost") if right else None):
            if w is not None:
                w.set_valign(Gtk.Align.BASELINE_CENTER)
                line.append(w)
        self.insp.append(line)

    def reset_button(self, lid: str, name: str, meta) -> Gtk.Button | None:
        """Return RESET for a block with settings, visible while one of them isn't its default."""
        if not getattr(meta, "params", ()):
            return None
        vals = (self.edit.get("params") or {}).get(lid, {})
        b = btn("RESET", "wm-btn quiet reset", lambda: self.reset(lid), f"Reset {name} to its defaults")
        b.set_visible(bool(vals) and self.changed(meta, vals))
        self.resets[lid] = (b, meta)
        self.tagged[f"reset:{lid}"] = b
        return b

    def inspect_none(self, kind: str) -> None:
        off = not self.st["wall_on"]
        self.title_row(dict(labels.KINDS_PLURAL)[kind])
        none = kind != "scene" and not self.entries(kind)
        fact = ("couldn't be read" if none and self.trouble else "none yet" if none else "the wallpaper is off" if off
                else "none picked")
        self.side_top.append(lbl(fact, "wm-meta", ellipsize=True))
        if not none:                                # without any, the list says how to add one
            self.insp.append(lbl("Pick one and the wallpaper comes back on." if off else "Pick one and it becomes the wallpaper.",
                                 "wm-about", wrap=True))
        if kind != "scene":
            self.section("Add")
            if none:
                self.insp.get_last_child().add_css_class("first")
            self.insp.append(lbl("Videos: MP4, MKV, WebM, MOV, GIF and most others. "
                                 "Models: OBJ, PLY, STL, glTF 2.0 or GLB, up to 1 GiB.", "wm-about", wrap=True))
            row = box(spacing=8)
            row.set_margin_top(8)
            row.append(btn("ADD FILES…", "wm-btn", self.add_files))
            row.append(btn("SCAN FOLDERS", "wm-btn", self.scan_folders))
            self.insp.append(row)
            folder = str(L.MEDIA).replace(str(Path.home()), "~")
            where = lbl(f"You can also keep them in these two folders. They're looked through whenever this window opens.\n{folder}/videos\n{folder}/models", "wm-about", wrap=True)
            where.set_margin_top(8)
            self.insp.append(where)
        self.acts(playlist=False)

    def inspect_scene(self, sid: str) -> None:
        self.title_row(labels.scene_name(sid))
        p = scene_still(sid)
        if p.exists():
            view = StripView(160, 0, GLYPH["scene"], aspect=16 / 10)      # the pane's width, at the picture's shape
            view.set_hexpand(True)
            view.set_margin_bottom(6)
            self.insp.append(view)
            self.hero_view = view
            self.pics.get(str(p), 1, view.set_strip, tint=True, lift=True)       # as on its tile
        if about := labels.scene_about(sid):
            self.insp.append(lbl(about, "wm-about", wrap=True))
        if (mine := labels.own_scene(sid)) is not None:
            if err := self.wrong(mine):
                self.insp.append(lbl(f"It can't be drawn. {err}", "wm-meta bad", wrap=True))
                self.details([str(mine.path)])
                return
            self.section("Settings", self.cost(mine), reset=self.reset_button(sid, mine.name, mine))
            self.param_rows(mine)
        self.layers_block("scene")
        aliases = [a for a, i in labels.WALL_ALIASES.items() if i == sid]
        self.details([f"digitalis wall {sid}" + (f"  (also {', '.join(aliases)})" if aliases else ""), *([str(mine.path)] if mine else [])])
        self.acts()

    def inspect_media(self, kind: str, key: str) -> None:
        e = self.entry(kind, key)
        state = e.get("state", "ready")
        self.title_row(e.get("name") or key, rename=not e.get("builtin"))
        facts: list[str] = []
        if kind == "feed":
            pr = e.get("probe") or {} if state == "ready" else {}       # a broken file's own facts mislead
            facts = [labels.mmss(pr.get("dur", 0)), f"{pr.get('w')} × {pr.get('h')}", f"{pr['fps']:g} fps" if pr.get("fps") else "—"] if pr else []
        else:
            m = e.get("mesh") or {}
            facts = [f"{m.get('tris', 0):,} triangle{'s' * (m.get('tris') != 1)}"] if m else ["built in"] if e.get("builtin") else []
        self.side_top.append(lbl(SEP.join([dict(labels.KINDS)[kind].lower(), *facts]), "wm-meta", ellipsize=True))
        if state == "importing":
            stage = e.get("stage", "")
            words = {"copy": "Copying the file", "probe": "Reading the file", "proxy": "Converting the video",
                     "thumbs": "Drawing its previews", "bake": "Preparing the model"}.get(stage, "Importing")
            pct = f", {round(float(e.get('p') or 0) * 100)}%" if stage in ("proxy", "bake") else "…"
            self.insp.append(lbl(words + pct, "wm-about", wrap=True))
            da = Gtk.DrawingArea(content_height=6)
            da.add_css_class("wm-progress")
            frac = float(e.get("p") or 0.0)
            da.set_draw_func(lambda a, cr, w, h: draw_progress(a, cr, w, h, frac, a.get_color(), trough()))
            self.insp.append(da)
            return
        if state in ("error", "missing"):
            msg = e.get("error") if state == "error" else L.not_there(e.get("src", "?"))
            self.insp.append(lbl(msg or "The import failed.", "wm-meta bad", wrap=True))
            row = box(spacing=8)
            row.set_margin_top(12)
            if state == "error":
                row.append(btn("RETRY", "wm-btn primary", lambda: self.retry(key)))
            else:
                row.append(btn("LOCATE…", "wm-btn primary", lambda: self.locate(key)))
            row.append(btn("REMOVE", "wm-btn", self.remove, "Remove from the library"))
            self.insp.append(row)
            if state == "error" and e.get("detail"):      # the failed tool's own words
                self.details([str(e["detail"])])
            return
        known = L.looks(kind)
        if known and self.edit.get("look") not in known and self.edit.get("look") not in ("cycle", "shuffle"):
            fixed, _w = self.resolved({**self.edit, "look": ""}, self.lib)
            self.edit["look"] = fixed.get("look")
        self.effect_block(kind)
        self.layers_block(kind)
        if kind == "feed":
            self.section("Frame")
            self.insp.append(self.seg([("fill", "FILL THE SCREEN"), ("panel", "WHOLE VIDEO")], self.edit.get("fit", "fill"),
                                      lambda v: self.change(fit=v)))
            if not L.layers(kind):                  # with layers, the boxes are one of them
                row = box(spacing=10, cls="wm-row")
                row.append(lbl("Detect boxes", "wm-row-label wide", 0.0, ellipsize=True))
                sw = Gtk.Switch(active=bool(self.edit.get("overlay")), valign=Gtk.Align.CENTER)
                sw.set_cursor_from_name("pointer")
                sw.update_property([Gtk.AccessibleProperty.LABEL], ["Detect boxes over the video"])
                sw.connect("notify::active", lambda s, _p: self.change(overlay=s.get_active()))
                row.append(sw)
                self.insp.append(row)
        else:
            self.camera_block(key)
        self.details(self.facts(kind, key, e), extra=self.backend_note if kind == "feed" else None)
        self.acts(remove=not e.get("builtin"))

    def facts(self, kind: str, key: str, e: dict) -> list[str]:
        """Return the lines for DETAILS: how the file plays, where it came from, its command."""
        out = []
        if kind == "feed":
            pr = e.get("probe") or {}
            codec = {"h264": "H.264", "hevc": "HEVC", "vp9": "VP9", "av1": "AV1"}.get(pr.get("codec"), str(pr.get("codec", "")).upper())
            pp = e.get("proxy_probe") or {}
            how = (f"converted to {L.CODEC_SHOWN.get(pp.get('codec'), 'MP4')} "
                   f"{pp.get('w') or '—'} × {pp.get('h') or '—'} ({e.get('proxy_why') or '—'})"
                   if e.get("proxy") else "plays as it is")
            out.append(SEP.join(x for x in (codec, how) if x))
        else:
            m = e.get("mesh") or {}
            src = m.get("source_tris") or m.get("tris")
            if m:
                out.append(f"{m.get('tris', 0):,} triangle{'s' * (m.get('tris') != 1)}" + (f" of {src:,}" if src and src != m.get("tris") else "")
                           + (f"{SEP}{m['up']} is up" if m.get("up") else ""))
            elif e.get("builtin"):
                out.append("Made the first time it's used")
        if e.get("collection") and e.get("collection") != "built-in":
            out.append(f"From the folder {e['collection']}")
        word = dict(labels.KINDS)[kind].lower()
        out.append(f"digitalis wall {word} {key}")
        return out

    def details(self, lines: list[str], extra=None) -> None:
        """Add DETAILS, folded: the facts that nobody picks a wallpaper by, and then extra()."""
        b = Gtk.Button()
        inner = box(spacing=6)
        inner.append(lbl(GLYPH["less" if self.details_open else "more"], "glyph"))
        inner.append(lbl("DETAILS"))
        b.set_child(inner)
        b.add_css_class("wm-fold")
        b.set_cursor_from_name("pointer")
        b.connect("clicked", lambda *_: self.toggle_details())
        b.update_property([Gtk.AccessibleProperty.LABEL], ["Details"])
        b.update_state([Gtk.AccessibleState.EXPANDED], [int(self.details_open)])
        b.set_halign(Gtk.Align.START)
        self.tagged["details"] = b
        self.insp.append(b)
        if not self.details_open:
            return
        for text in lines:
            self.insp.append(lbl(text, "wm-meta", wrap=True))
        if extra is not None:
            extra()

    def toggle_details(self) -> None:
        self.details_open = not self.details_open
        self.build_settings()

    def backend_note(self) -> None:
        """Say how video is decoded here, and offer FASTER VIDEO.

        The offer goes away with the plugin, or when it is dismissed.
        """
        # The backend of the video that plays now, also in a playlist. Without one, the only known
        # thing is what video.py wrote down as not working here.
        be = str(self.status.get("backend") or "") if self.status.get("shown", self.status.get("scene")) == "feed" else ""
        if not be and read_json(RUN / "wall-media.json").get("vaapi") is False:
            be = "ffmpeg-sw"
        words = {"gst-va": "decoded on the GPU, no copy (GStreamer · VA-API)",
                 "va": "decoded on the GPU, no copy (GStreamer · VA-API)",
                 "ffmpeg-vaapi": "decoded on the GPU, copied back (ffmpeg · VA-API)",
                 "ffmpeg-sw": "decoded on the CPU (ffmpeg)"}.get(be.partition(" ")[0], f"plays on {be}" if be else "")
        if words:
            self.insp.append(lbl(words, "wm-meta", wrap=True))
        if be.startswith("ffmpeg-sw"):
            self.insp.append(lbl("The GPU couldn't do it, so the CPU decodes the video.", "wm-meta warn", wrap=True))
        if any(p.exists() for p in VA_PLUGINS) or read_json(PREFS).get("faster_video_dismissed"):
            return
        row = box(spacing=8)
        row.set_margin_top(6)
        row.append(lbl("Faster video decoder", "wm-about", 0.0, ellipsize=True))
        row.append(btn("INSTALL", "wm-btn", self.faster_video, "Install the faster video decoder"))
        row.append(btn("×", "wm-x", self.dismiss_faster, "Hide this offer"))
        self.insp.append(row)

    def faster_video(self) -> None:
        self.note("Installing the video decoder… It may ask for your password.")
        bg(lambda: run_dg("wall", "setup", "--yes", timeout=900), lambda res: (
            self.note("The faster decoder is installed" if res[0] else res[1] or "The faster decoder wasn't installed. digitalis wall setup shows why.", bad=not res[0]),
            self.reload(first=True)))

    def dismiss_faster(self) -> None:
        prefs = read_json(PREFS)
        prefs["faster_video_dismissed"] = True
        try:
            L._write_json(PREFS, prefs)
        except OSError as e:
            self.note(f"The offer will be back: {PREFS.name} couldn't be saved ({reason(e)}).", bad=True)
        self.build_settings()

    # ── an effect's settings, the layers, the camera ───────────────────────
    def effect_block(self, kind: str) -> None:
        looks = L.looks(kind)
        meta = looks.get(self.edit.get("look"))
        if meta is None:
            self.insp.append(lbl("No effects found. They belong in widgets/wall/looks." if not looks else "Pick an effect and its settings are here.",
                                 "wm-about", wrap=True))
            return
        name = getattr(meta, "name", "") or meta.id
        self.section(name, self.cost(meta), reset=self.reset_button(meta.id, name, meta))
        self.insp.get_last_child().add_css_class("first")
        err = self.wrong(meta)
        about = f"This effect's file can't be used: {err}" if err else getattr(meta, "about", "")
        if about:
            self.insp.append(lbl(about, "wm-meta bad" if err else "wm-about", wrap=True))
        self.param_rows(meta)

    @staticmethod
    def cost(meta) -> str:
        c = str(getattr(meta, "cost", "") or "")
        return f"GPU{SEP}{c.upper()}" if c else ""

    def slider(self, lo: float, hi: float, step: float, value, on_change, fmt, name: str):
        sc = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, lo, hi, step)
        # An arrow key moves it by a twentieth of the range, Page Up by a quarter.
        sc.set_increments(max(step, (hi - lo) / 20), max(step, (hi - lo) / 4))
        sc.set_draw_value(False)
        sc.set_hexpand(True)
        sc.set_cursor_from_name("pointer")
        try:
            sc.set_value(float(value))
        except (TypeError, ValueError):
            sc.set_value(lo)
        sc.update_property([Gtk.AccessibleProperty.LABEL], [name])
        val = lbl(fmt(sc.get_value()), "wm-val", 1.0)

        def quiet() -> None:                        # at OFF nothing is lit
            (sc.add_css_class if val.get_text() == "OFF" else sc.remove_css_class)("off")
        quiet()
        sc.connect("value-changed", lambda s: (val.set_text(fmt(s.get_value())), quiet(), on_change(s.get_value())))
        wheel_scrolls(sc, self.side_scroll)
        return sc, val

    def music_row(self, has: bool, value, on_change, about: str = "") -> None:
        """Add MUSIC, the first row of an effect, a layer or the camera: how far music moves it.

        Without a response to music (has=False), it says so in the same place.
        """
        row = box(spacing=10, cls="wm-row music")
        lab = box(spacing=6, cls="wm-row-label")
        lab.append(lbl(GLYPH["music"], "wm-music-glyph"))
        lab.append(lbl("Music"))
        row.append(lab)
        if not has:
            row.append(lbl(about or "doesn't react to it", "wm-about", 0.0, ellipsize=True))
        else:
            sc, val = self.slider(0.0, 1.0, 0.01, value, lambda v: on_change(round(v, 3)),
                                  lambda x: "OFF" if x < 0.005 else f"{round(x * 100)}%", "Music response")
            row.append(sc)
            row.append(val)
        self.insp.append(row)

    def param_rows(self, meta) -> None:
        """Add an effect's or a layer's settings from its header, MUSIC first.

        A number gets a slider, a choice a row of buttons, on/off a switch. While dragged, a setting
        shows on the wallpaper (PARAM_HZ); it is saved when the drag stops.
        """
        lid = meta.id
        vals = (self.edit.get("params") or {}).get(lid, {})
        react = meta.param("react") if hasattr(meta, "param") else None
        self.music_row(react is not None, vals.get("react", react.default if react else 0),
                       lambda v, lid=lid: self.param(lid, "react", v))
        rest = [p for p in getattr(meta, "params", ()) if p.name != "react"]
        for p in rest:
            v = vals.get(p.name, p.default)
            row = box(spacing=10, cls="wm-row")
            name = p.label or p.name.title()
            if p.kind in ("float", "int"):
                row.append(lbl(name, "wm-row-label", 0.0))
                step = 1 if p.kind == "int" else max(0.001, (p.hi - p.lo) / 100)
                # CLAY's bands at 0 are no steps at all.
                fmt = lambda x, p=p: ("Smooth" if (lid, p.name) == ("clay", "bands") and x < 0.5       # noqa: E731
                                      else number(x, p.hi - p.lo, p.kind == "int", p.unit))
                sc, val = self.slider(p.lo, p.hi, step, v if isinstance(v, (int, float)) else p.default,
                                      lambda x, p=p, lid=lid: self.param(lid, p.name, round(x) if p.kind == "int" else round(x, 3)),
                                      fmt, name)
                row.append(sc)
                row.append(val)
            elif p.kind == "enum":
                seg = self.seg([(c, CHOICE_NAMES.get(c, str(c)).upper()) for c in p.choices], v,
                               lambda c, p=p, lid=lid: self.param(lid, p.name, c, now=True))
                seg.set_hexpand(True)
                if self.too_wide(seg):                # a long choice has the pane's width to itself
                    self.insp.append(lbl(name, "wm-row-label alone", 0.0))
                    self.insp.append(seg)
                    continue
                row.append(lbl(name, "wm-row-label", 0.0))
                row.append(seg)
            else:
                row.append(lbl(name, "wm-row-label wide", 0.0, ellipsize=True))
                sw = Gtk.Switch(active=bool(v), valign=Gtk.Align.CENTER)
                sw.set_cursor_from_name("pointer")
                sw.update_property([Gtk.AccessibleProperty.LABEL], [name])
                sw.connect("notify::active", lambda s, _x, p=p, lid=lid: self.param(lid, p.name, s.get_active(), now=True))
                row.append(sw)
            self.insp.append(row)

    def too_wide(self, seg: Gtk.Box) -> bool:
        """Return whether a choice's buttons need more room than there is beside a label (94 px).

        If not even the whole pane holds equal buttons, each gets the width of its own word.
        """
        words = list(seg)
        room = SIDE_W[int(bool(self.narrow))] - 28
        wide = seg.measure(Gtk.Orientation.HORIZONTAL, -1)[1] + 8 * len(words)      # 4 px free at each end of a word
        if wide > room:
            seg.set_homogeneous(False)
            for b in words:
                b.set_hexpand(True)
        return wide > room - 94

    @staticmethod
    def changed(meta, vals: dict) -> bool:
        return any(p.name in vals and vals[p.name] != p.default for p in getattr(meta, "params", ()))

    def reset(self, lid: str) -> None:
        if self.edit is None:
            return
        params = dict(self.edit.get("params") or {})
        params.pop(lid, None)
        self.edit["params"] = params
        self.build_settings()
        self.touched(1)

    def fit_layers(self, item: dict) -> None:
        """Remove the layers that don't go over the item's effect, by the wallpaper's own rule."""
        kind = item.get("kind")
        lay = L.layers(kind)
        if not lay:
            return
        base = self.base_of(item)
        item["layers"] = [x for x in lay if x in (item.get("layers") or []) and L.stackable(lay[x], base, kind)][:L.max_layers()]

    @staticmethod
    def base_of(item: dict):
        """Return what an item's layers go over: its effect, or a scene's stand-in (scene_base)."""
        if item.get("kind") == "scene":
            return L.scene_base(item.get("scene", ""))
        return L.looks(item.get("kind")).get(item.get("look"))

    def layers_block(self, kind: str) -> None:
        """Add LAYERS: a toggle for each layer that fits this effect, then the settings of those on.

        The wallpaper has its own order for them, so there is none to choose.
        """
        lay = L.layers(kind)
        if not lay:
            return
        base = self.base_of(self.edit)
        on = [x for x in self.edit.get("layers") or [] if x in lay]
        fits = {lid: m for lid, m in lay.items() if not self.wrong(m) and L.stackable(m, base, kind)}
        on = [x for x in on if x in fits]           # others aren't drawn, so they don't count
        most = L.max_layers()
        self.section(labels.LAYERS, f"{len(on)} of {most}" if on else "over the scene" if kind == "scene" else "over the effect")
        if not fits:
            self.insp.append(lbl(f"No layer goes over this {'scene' if kind == 'scene' else 'effect'}.", "wm-about", wrap=True))
            return
        across = 2 if self.narrow else 3            # three would cut the names in a narrow window
        fb = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=across, min_children_per_line=across,
                         column_spacing=4, row_spacing=4, homogeneous=True)
        fb.add_css_class("wm-chips")
        for lid, m in fits.items():
            name = getattr(m, "name", "") or labels.look_name(lid)
            b = btn(name.upper(), "wm-chip", lambda lid=lid: self.toggle_layer(lid),
                    f"{name} layer")
            b.update_state([Gtk.AccessibleState.PRESSED], [int(Gtk.AccessibleTristate.TRUE if lid in on else Gtk.AccessibleTristate.FALSE)])
            b.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            cut_name(b, b.get_child(), lambda name=name: name)
            if lid in on:
                b.add_css_class("on")
            elif len(on) >= most:
                b.set_sensitive(False)                # all places are taken: take one off first
            self.tagged[f"layer:{lid}"] = b
            fb.append(b)
            b.get_parent().set_focusable(False)
            if not b.get_sensitive():                 # a disabled button takes no pointer
                b.get_parent().set_tooltip_text(f"{most} at most. Take one off first.")
        self.insp.append(fb)
        for lid in on:
            m = lay[lid]
            name = getattr(m, "name", "") or lid
            self.section(name, self.cost(m), reset=self.reset_button(lid, name, m))
            if getattr(m, "about", ""):
                self.insp.append(lbl(m.about, "wm-about", wrap=True))
            self.param_rows(m)

    def toggle_layer(self, lid: str) -> None:
        if self.edit is None:
            return
        on = list(self.edit.get("layers") or [])
        if lid in on:
            on.remove(lid)
        else:
            on.append(lid)
        self.edit["layers"] = on
        self.edit["overlay"] = False                  # that old switch is now the layer `boxes`
        self.fit_layers(self.edit)
        self.build_settings()
        self.touched(1)

    def camera_block(self, mid: str) -> None:
        """Add CAMERA: which one, then only the settings that this camera reads, MUSIC first."""
        rig = self.edit.get("rig", L.DEFAULT_RIG)
        self.section(labels.CAMERA)
        seg = self.seg([(r, n.upper()) for r, n in labels.RIGS], rig, self.pick_rig, tag="rig")
        self.insp.append(seg)
        vals = (self.edit.get("params") or {}).get("rig", {})
        spec = {p[0]: p for p in L.rig_params()}
        anims = mesh_anims(mid)
        names = [n for n in RIG_PARAMS.get(rig, ()) if n in spec] + (["anim"] if anims and "anim" in spec else [])
        if "react" in names:
            self.music_row(True, vals.get("react", spec["react"][4]), lambda v: self.rig_param("react", v))
        elif rig == "still":
            self.music_row(False, 0, None, "a still camera ignores it")
        for name in names:
            if name == "react":
                continue
            _n, kind, lo, hi, default, label, choices = spec[name]
            v = vals.get(name, default)
            row = box(spacing=10, cls="wm-row")
            if kind == "enum":
                if name == "anim":                  # the model's own animations, by their names
                    opts = [("cycle", "ALL"), ("off", "OFF")] + [(str(i + 1), a) for i, a in enumerate(anims[:4])]
                else:
                    opts = [(c, str(c).upper()) for c in choices]
                seg = self.seg(opts, v, lambda c, n=name: self.rig_param(n, c))
                seg.set_hexpand(True)
                if len(opts) > 3:
                    self.insp.append(lbl(label or name.title(), "wm-row-label alone", 0.0))
                    self.insp.append(seg)
                    continue
                row.append(lbl(label or name.title(), "wm-row-label", 0.0))
                row.append(seg)
            else:
                row.append(lbl(label or name.title(), "wm-row-label", 0.0))
                deg = name in ("fov", "azimuth", "elevation")
                sc, val = self.slider(lo, hi, 1.0 if deg else max(0.001, (hi - lo) / 100), v if isinstance(v, (int, float)) else default,
                                      lambda x, n=name: self.rig_param(n, round(x, 3)),
                                      lambda x, span=hi - lo, deg=deg: number(x, span, deg, "°" if deg else ""), label or name)
                row.append(sc)
                row.append(val)
            self.insp.append(row)
        row = box(spacing=10, cls="wm-row")
        row.append(lbl("Floor", "wm-row-label", 0.0))
        seg = self.seg([(f, f.upper()) for f in L.FLOORS], self.edit.get("floor", "grid"), lambda v: self.change(floor=v))
        seg.set_hexpand(True)
        row.append(seg)
        self.insp.append(row)

    def pick_rig(self, rig: str) -> None:
        if self.edit is None:
            return
        self.edit["rig"] = rig
        self.build_settings()
        self.touched(1)

    def rig_param(self, name: str, v) -> None:
        if self.edit is None:
            return
        params = dict(self.edit.get("params") or {})
        params["rig"] = {**(params.get("rig") or {}), name: v}
        self.edit["params"] = params
        self.param_soon(now=isinstance(v, str))

    def seg(self, options, current, on_pick, tag: str = "") -> Gtk.Box:
        b = Gtk.Box(homogeneous=True)
        b.add_css_class("seg")
        btns = {}

        def pick(k):
            for kk, bb in btns.items():
                (bb.add_css_class if kk == k else bb.remove_css_class)("on")
            on_pick(k)
        for k, text in options:
            x = btn(text, "", lambda k=k: pick(k))
            x.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            x.set_has_tooltip(True)
            x.connect("query-tooltip", cut_tip, text)
            if k == current:
                x.add_css_class("on")
            if tag:                                   # it rebuilds the pane, which then focuses it again
                self.tagged[f"{tag}:{k}"] = x
            btns[k] = x
            b.append(x)
        return b

    def reel_word(self) -> str:
        """Return the button's label, shorter in a narrow window, where the row has no room."""
        return "TO PLAYLIST ▾" if self.narrow else "ADD TO PLAYLIST ▾"

    def reel_button(self) -> Gtk.Button:
        """Return ADD TO PLAYLIST with its menu: the playlists, and a new one."""
        mb = btn(self.reel_word(), "wm-btn", self.reel_menu_open, "Add to playlist")
        pop = Gtk.Popover(has_arrow=False, position=Gtk.PositionType.TOP, halign=Gtk.Align.START)
        pop.set_parent(mb)
        mb.connect("destroy", lambda *_: drop_popover(pop))
        pop.connect("closed", lambda *_: self.keys_back(mb))
        pop.add_css_class("wm-pop")
        col = box(True, 0)
        for rid, r in self.lib.get("reels", {}).items():
            b = btn(r.get("name") or rid, "wm-pop-row", lambda rid=rid, r=r, pop=pop: (pop.popdown(), self.add_to_reel(rid, r)))
            b.get_child().set_xalign(0.0)
            col.append(b)
        nb = btn("A new playlist", "wm-pop-row", lambda pop=pop: (pop.popdown(), self.add_to_reel(None)))
        nb.get_child().set_xalign(0.0)
        col.append(nb)
        pop.set_child(col)
        self.reel_menu, self.reel_menu_pop = mb, pop
        return mb
