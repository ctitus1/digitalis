"""The manager's PLAYLISTS tab: the lists, their items and settings, and adding to one."""
from __future__ import annotations

import json
import time
from pathlib import Path

from gi.repository import Gdk, GObject, Graphene, Gtk

import library as L
from common import labels
from manage.base import (
    GLYPH, REELS_W, SEP, box, btn, clear, dur_choices, dur_word, inks, lbl, reason, scene_still, spacer)
from manage.views import StripView, counted, cut_name, empty_note, faded, say_empty


FAILED = "Its import failed"                      # what lost() says of an item whose import failed


def drop_place(a: int, row: int, below: bool) -> int:
    """Return the place that item `a` gets when dropped above or below a row."""
    to = row + int(below)
    return to - 1 if a < to else to


def drop_line(row, cls: str) -> None:
    for c in ("drop-above", "drop-below"):
        if row is not None:
            (row.add_css_class if c == cls else row.remove_css_class)(c)


def drag_begins(src, _drag) -> None:
    """Drag a picture of the row itself, not the desktop's document icon."""
    row = src.get_widget()
    snap, paint = Gtk.Snapshot(), Gtk.WidgetPaintable.new(row)
    w, h = row.get_width(), row.get_height()
    ground = Gdk.RGBA()
    ground.parse(inks()[1])
    snap.append_color(ground, Graphene.Rect().init(0, 0, w, h))
    paint.snapshot(snap, w, h)
    still = snap.to_paintable(Graphene.Size().init(w, h))
    src.set_icon(still, 24, h // 2)
    row.add_css_class("dragged")


class Playlists:
    """The PLAYLISTS tab, mixed into manager.Manager."""

    # ── playlists ───────────────────────────────────────────────────────────
    def build_reels(self) -> Gtk.Widget:
        page = box(spacing=0)
        left = box(True, 0)
        left.set_size_request(REELS_W[0], -1)           # REELS_W[1] in a narrow window (_fit_due)
        self.reels_left = left
        left.set_hexpand(False)                          # the name field expands inside it, not the pane
        self.reel_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.BROWSE, activate_on_single_click=False)
        self.reel_list.add_css_class("wm-reels")
        self.right_clicks(self.reel_list)
        self.reel_list.connect("row-selected", self.reel_row_selected)
        self.reel_list.connect("row-activated", lambda *_: self.play_reel())      # a double-click: one only shows it
        sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        sc.set_child(self.reel_list)
        self.reels_scroll = sc
        left.append(faded(sc, self.ground))
        newrow = box(spacing=8, cls="wm-newreel")
        self.reel_new = Gtk.Entry(placeholder_text="Playlist name", hexpand=True, max_length=L.NAME_MAX)
        self.reel_new.add_css_class("wm-entry")
        self.reel_new.connect("activate", lambda *_: self.new_reel())
        newrow.append(self.reel_new)
        newrow.append(btn("+ NEW", "wm-btn", self.new_reel, "New playlist"))
        left.append(newrow)
        page.append(left)
        right = box(True, 0)
        right.add_css_class("wm-mid")
        right.set_hexpand(True)
        self.items_count = lbl("", "wm-count")
        self.items_head = head = counted("ITEMS", self.items_count, "wm-items-head")
        right.append(head)
        self.items = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.items.add_css_class("wm-items")
        self.right_clicks(self.items)
        self.items.set_margin_start(6)
        self.items.set_margin_end(6)
        isc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        isc.set_child(self.items)
        self.items_sc = isc
        self.scroll_drags(isc)
        self.items_scroll = faded(isc, self.ground)
        self.reel_empty = empty_note("", "")
        right.append(self.reel_empty)
        right.append(self.items_scroll)
        page.append(right)
        return page

    def fill_reels(self) -> None:
        reels = self.lib.get("reels", {})
        cur = labels.state_item(self.st)
        on = self.st["wall_on"]
        sig = tuple((k, r.get("name"), len(r["items"]), on and cur == {"kind": "reel", "name": k}) for k, r in reels.items())
        if sig != self.reel_sig:
            self.reel_sig = sig
            self.filling = True
            f = self.win.get_focus() if self.win else None
            inside = f is not None and f.is_ancestor(self.reel_list)
            clear(self.reel_list)
            for rid, r in reels.items():
                row = Gtk.ListBoxRow()
                row.rid = rid
                inner = box(spacing=8)
                name = lbl(r.get("name") or rid, "wm-reel-name", 0.0, ellipsize=True)
                cut_name(name, name, name.get_text)
                inner.append(name)
                inner.append(lbl(f"{len(r['items']):,}", "wm-count"))
                if on and cur == {"kind": "reel", "name": rid}:
                    inner.append(lbl(GLYPH["check"], "wm-on"))
                row.set_child(inner)
                self.reel_list.append(row)
            self.filling = False
            if self.reel_sel not in reels:
                self.reel_sel = next(iter(reels), None)
            self.select_reel_row()
            if inside:                      # at once: until GTK finds another, the window hears no key
                self.focus_grid()
        self.fill_items()

    def select_reel_row(self) -> None:
        i = 0
        while (row := self.reel_list.get_row_at_index(i)) is not None:
            if getattr(row, "rid", None) == self.reel_sel:
                self.filling = True
                self.reel_list.select_row(row)
                self.filling = False
                return
            i += 1

    def reel_row_selected(self, _lb, row) -> None:
        if self.filling or row is None:
            return
        self.reel_sel = row.rid
        self.fill_items()
        self.inspect_reel()

    def reel(self) -> dict | None:
        return self.lib.get("reels", {}).get(self.reel_sel) if self.reel_sel else None

    def fill_items(self) -> None:
        r = self.reel()
        # The rows can change while the playlist stays the same: a video was removed or renamed.
        sig = (self.reel_sel, json.dumps(r, sort_keys=True) if r else "",
               [(self.lost(it), labels.item_name(it, self.lib)) for it in r["items"]] if r else [])
        if sig == getattr(self, "items_sig", None):
            return
        self.items_sig = sig
        f = self.win.get_focus() if self.win else None
        inside = f is not None and f.is_ancestor(self.items)
        adj = self.items_sc.get_vadjustment()
        at, self.items_of = adj.get_value() if self.items_of == self.reel_sel else 0.0, self.reel_sel
        srow = self.items.get_selected_row()
        sel_i = srow.get_index() if srow is not None else None
        clear(self.items)
        n = len(r["items"]) if r else 0
        self.items_head.set_visible(r is not None)
        self.items_count.set_text(f"{n:,}")
        self.items_scroll.set_visible(n > 0)
        self.reel_empty.set_visible(not n)
        if r is None:
            say_empty(self.reel_empty, "No playlists yet", "Name one at the bottom left to start it.")
            return
        if not n:
            say_empty(self.reel_empty, "This playlist is empty", "On another tab, press R on a wallpaper to send it here.")
        for i, it in enumerate(r["items"]):
            row = Gtk.ListBoxRow()
            row.idx, row.item = i, it
            # A row has the picture, the name, how long it plays and ×. In a narrow window the last
            # two go under the name, which then has the width to itself.
            inner = box(spacing=6 if self.narrow else 10)
            pic = row.pic = StripView(*((48, 30) if self.narrow else (64, 40)), GLYPH.get(it.get("kind", "scene"), ""))
            inner.append(pic)
            self.item_picture(pic, it)
            full = labels.item_name(it, self.lib)
            said = labels.item_name(it, self.lib, most=1)
            if self.narrow and it.get("kind") in ("feed", "mesh"):
                said = said.split(SEP, 1)[-1]       # without "Video": the picture shows that
            name = lbl(said, "wm-item-name", 0.0, ellipsize=True)
            cut_name(name, name, lambda full=full: full)
            row.on = lbl(GLYPH["check"], "wm-on")    # marks the item that plays now (mark_item)
            row.on.set_visible(False)
            if self.lost(it):                       # its file or its effect is gone: say so instead of a length
                row.add_css_class("gone")
                d = lbl("failed" if self.lost(it) == FAILED else "missing", "wm-gone", 1.0)
                d.set_tooltip_text(self.lost(it))
            else:
                long = dur_word(it.get("dur", 60), it)
                d = Gtk.Button()
                face = box(spacing=4)
                word = lbl(long)
                word.set_hexpand(True)
                face.append(word)
                face.append(lbl("▾"))
                d.set_child(face)
                d.add_css_class("wm-dur")
                d.set_cursor_from_name("pointer")
                d.update_property([Gtk.AccessibleProperty.LABEL], [f"How long it plays: {long}"])
                d.connect("clicked", lambda b, i=i: self.dur_menu(b, i))
            d.set_size_request(84, -1)
            d.set_hexpand(False)                    # the label fills the button, not the row
            x = btn("×", "wm-x", lambda i=i: self.remove_item(i), "Remove from the playlist")
            for b in (d, x):
                b.set_valign(Gtk.Align.CENTER)
            if self.narrow:
                col = box(True, 2)
                col.set_valign(Gtk.Align.CENTER)
                col.append(name)
                line = box(spacing=6)
                d.set_halign(Gtk.Align.START)
                line.append(d)
                line.append(row.on)
                line.append(spacer())
                line.append(x)
                col.append(line)
                inner.append(col)
            else:
                inner.append(name)
                inner.append(row.on)
                inner.append(d)
                inner.append(x)
            row.set_child(inner)
            self.add_item_dnd(row)
            self.items.append(row)
        self.mark_item()
        if sel_i is not None and n and (row := self.items.get_row_at_index(min(sel_i, n - 1))) is not None:
            self.items.select_row(row)
            if inside:                              # for another Delete or Alt+Up
                row.grab_focus()
                adj.set_value(at)                   # the focus went to a row without a place yet
        # The last item went. Don't focus the playlists: Delete there would remove one.
        elif inside:
            self.tab_btns["reels"][0].grab_focus()

    def item_picture(self, pic: StripView, it: dict) -> None:
        kind = it.get("kind")
        if kind == "scene":
            p = scene_still(str(it.get("scene")))
            if p.exists():
                self.pics.get(str(p), 1, pic.set_strip, tint=True, lift=True)
            return
        if self.lost(it):
            pic.fail()
            return
        e = self.entry(kind, it.get("clip") or it.get("model") or "")
        if e.get("strip") and Path(e["strip"]).exists():
            self.pics.get(e["strip"], L.STRIP_N, pic.set_strip, tint=kind == "mesh")

    def lost(self, it: dict) -> str:
        """Return why an item can't play: its clip, model, scene or effect is gone. '' if it can."""
        kind = it.get("kind")
        if kind == "scene":
            sid = labels.wall_id(it.get("scene") or "")
            return "That scene isn't there any more" if not sid else self.wrong(labels.own_scene(sid))
        e = self.entry(kind, it.get("clip") or it.get("model") or "")
        if not e:
            return f"The {dict(labels.KINDS)[kind].lower()} isn't in the library any more"
        if e.get("state") in ("missing", "error"):
            return "Its file is missing" if e["state"] == "missing" else FAILED
        looks = L.looks(kind)
        if looks and it.get("look") and it["look"] not in looks and it["look"] not in ("cycle", "shuffle"):
            return f"The effect {it['look']} isn't there any more"
        return ""

    def mark_item(self) -> None:
        """Mark the item that plays now, which the wallpaper's status says every two seconds."""
        at = self.status.get("reel") if self.reel_plays() else None
        now = at.get("index") if isinstance(at, dict) and at.get("id") == self.reel_sel else None
        i = 0
        while (row := self.items.get_row_at_index(i)) is not None:
            row.on.set_visible(i == now)
            (row.add_css_class if i == now else row.remove_css_class)("playing")
            i += 1

    def add_item_dnd(self, row: Gtk.ListBoxRow) -> None:
        """Let a row be dragged onto another one, to move its item.

        The handlers ask for their row. One that held it would keep it and its pictures for ever.
        """
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda s, _x, _y: Gdk.ContentProvider.new_for_value(GObject.Value(GObject.TYPE_INT, s.get_widget().idx)))
        src.connect("drag-begin", drag_begins)
        src.connect("drag-end", lambda s, *_: s.get_widget() is not None and s.get_widget().remove_css_class("dragged"))
        row.add_controller(src)
        dst = Gtk.DropTarget.new(GObject.TYPE_INT, Gdk.DragAction.MOVE)
        dst.set_preload(True)                       # which row it is, for the line in drag_over
        dst.connect("motion", self.drag_over)
        dst.connect("leave", lambda t: drop_line(t.get_widget(), ""))
        dst.connect("drop", self.dropped)
        row.add_controller(dst)

    @staticmethod
    def scroll_drags(sc: Gtk.ScrolledWindow) -> None:
        """Scroll the list while a row is held near its upper or lower edge."""
        near, ticks = 36, []
        over = Gtk.DropControllerMotion()

        def frame(_w, _clock) -> bool:
            h, adj = sc.get_height(), sc.get_vadjustment()
            far = min(0.0, at[0] - near) or max(0.0, at[0] - h + near)
            adj.set_value(adj.get_value() + far / 3)      # faster nearer to the edge, 12 px a frame at most
            return True
        at = [0.0]

        def leave(*_a) -> None:
            while ticks:
                sc.remove_tick_callback(ticks.pop())

        def motion(_c, _x: float, y: float) -> None:
            at[0] = y
            if near < y < sc.get_height() - near:
                leave()
            elif not ticks:
                ticks.append(sc.add_tick_callback(frame))
        over.connect("motion", motion)
        over.connect("leave", leave)
        sc.add_controller(over)

    def drag_over(self, target, _x: float, y: float):
        """Draw a line above or below the row under the pointer, where the item would go."""
        row, a = target.get_widget(), target.get_value()
        to = drop_place(a, row.idx, y > row.get_height() / 2) if a is not None else row.idx
        drop_line(row, "" if a is not None and to == a else "drop-below" if y > row.get_height() / 2 else "drop-above")
        return Gdk.DragAction.MOVE

    def dropped(self, target, v, _x: float, y: float) -> bool:
        row = target.get_widget()
        drop_line(row, "")
        self.move_item(int(v), drop_place(int(v), row.idx, y > row.get_height() / 2))
        return True

    def save_reel(self, mutate, items: bool = False, token: str | None = None, rid: str | None = None) -> dict | None:
        """Change a playlist as its file is now, and return it as saved, None if it wasn't.

        It is the one shown, or the one that `rid` and `token` name. `digitalis wall playlist` may have
        changed it meanwhile. With items=True, mutate() finds items by their place, so nothing is
        saved unless they are still the ones shown.
        """
        r = self.reel()
        if r is None:
            return None

        def change(now: dict) -> None:
            if items and now["items"] != r["items"]:
                raise ValueError("it was changed somewhere else meanwhile")
            mutate(now)
        saved = None
        try:
            saved = L.edit_reel(rid or self.reel_sel, change, r.get("token", "") if token is None else token)
            if saved is None:
                self.note("That playlist is gone.", bad=True)
        except (OSError, ValueError) as e:
            self.note(f"The playlist wasn't saved: {reason(e)}", bad=True)
        if saved is None:
            self.insp_sig = None                    # rebuild the pane, whose control shows the new value
        self.reload(first=True)
        return saved

    def move_item(self, a: int, b: int) -> None:
        if a == b:
            return

        def mv(r):
            it = r["items"].pop(a)
            r["items"].insert(b, it)
        if self.save_reel(mv, items=True) is not None and (row := self.items.get_row_at_index(b)) is not None:
            adj = self.items_sc.get_vadjustment()
            at = adj.get_value()
            self.items.select_row(row)
            row.grab_focus()
            adj.set_value(at)                       # clear_of_fades() brings the row into view

    def dur_menu(self, button: Gtk.Button, i: int) -> None:
        """Open the menu under an item's length, with every choice for it."""
        r = self.reel()
        if r is None or i >= len(r["items"]):
            return
        self.menu(button, [(word, lambda d=d: self.save_reel(lambda r: r["items"][i].update(dur=d), items=True), on)
                           for d, word, on in dur_choices(r["items"][i])], button)

    def reel_rows(self, item: dict | None = None) -> list[tuple]:
        """Return the menu rows that add an item, or the picked one, to a playlist or to a new one."""
        return [*((r.get("name") or rid, lambda rid=rid, r=r: self.add_to_reel(rid, r, item)) for rid, r in self.lib.get("reels", {}).items()),
                ("A new playlist", lambda: self.add_to_reel(None, None, item))]

    def remove_item(self, i: int) -> None:
        r = self.reel()
        if r is None or i >= len(r["items"]):
            return
        item, name = r["items"][i], labels.item_name(r["items"][i], self.lib)
        saved = self.save_reel(lambda x: x["items"].pop(i), items=True)
        if saved is None:
            return
        self.reel_back, self.reel_back_at = (self.reel_sel, saved["token"], i, item), time.monotonic()
        self.offer_undo(f"Removed from the playlist: {name}")
        self.update_undo()

    def reel_pane(self) -> tuple:
        """Return what the playlist's settings show, so they are made again only if it changed."""
        r = self.reel()
        return ("reels", self.reel_sel, json.dumps(r, sort_keys=True) if r else "", self.reel_plays(), self.details_open)

    def reel_plays(self) -> bool:
        return self.st["wall_on"] and labels.state_item(self.st) == {"kind": "reel", "name": self.reel_sel}

    def inspect_reel(self) -> None:
        self.edit, self.edit_for = None, ("reels", self.reel_sel)
        self.stop_fx()
        with self.pane_again(self.reel_pane()):
            self.reel_settings()

    def reel_settings(self) -> None:
        r = self.reel()
        if r is None:
            self.title_row(dict(labels.KINDS_PLURAL)["reel"])
            self.side_top.append(lbl("couldn't be read" if self.trouble else "none yet", "wm-meta", ellipsize=True))
            self.insp.append(lbl("A playlist can mix scenes, videos and models. Each plays for as long as you say, then the next one takes over.",
                                 "wm-about", wrap=True))
            return
        n = len(r["items"])
        playing = self.reel_plays()
        self.title_row(r["name"], rename=True)
        self.side_top.append(lbl(SEP.join(["playlist", f"{n:,} item{'s' * (n != 1)}"] + (["on the wallpaper"] if playing else [])),
                                 "wm-meta", ellipsize=True))
        self.section("Order")
        self.insp.get_last_child().add_css_class("first")
        self.insp.append(self.seg([("loop", "IN ORDER"), ("shuffle", "SHUFFLE")], r["order"],
                                  lambda v: self.save_reel(lambda x: x.update(order=v)), tag="order"))
        self.section("Transition")
        self.insp.append(self.seg([(t, n_.upper()) for t, n_ in labels.TRANSITIONS], r["transition"],
                                  lambda v: self.save_reel(lambda x: x.update(transition=v)), tag="between"))
        row = box(spacing=10, cls="wm-row")
        row.set_margin_top(6)
        lab = box(spacing=6, cls="wm-row-label wide")
        lab.set_hexpand(True)
        lab.append(lbl(GLYPH["music"], "wm-music-glyph"))
        lab.append(lbl("Change on the beat", "", 0.0, ellipsize=True))
        row.append(lab)
        sw = Gtk.Switch(active=bool(r["on_kick"]), valign=Gtk.Align.CENTER)
        sw.set_cursor_from_name("pointer")
        sw.update_property([Gtk.AccessibleProperty.LABEL], ["Change on the beat"])
        sw.connect("notify::active", lambda s, _p: self.save_reel(lambda x: x.update(on_kick=s.get_active())))
        self.tagged["beat"] = sw
        row.append(sw)
        self.insp.append(row)
        self.insp.append(lbl("With music playing, the next one waits up to 2 seconds for the beat.", "wm-about", wrap=True))
        self.details([f"digitalis wall playlist {self.reel_sel}"])
        b = btn("PLAY", "wm-btn primary", self.play_reel, "Play (Enter)")
        b.set_sensitive(bool(r["items"]) and not playing)
        self.side_acts.append(b)
        self.undo_btn = btn("UNDO", "wm-btn", self.undo, "Undo (Ctrl+Z)")
        self.side_acts.append(self.undo_btn)
        self.side_acts.append(spacer())
        self.side_acts.append(btn("DELETE", "wm-btn quiet", self.delete_clicked, "Delete this playlist"))

    def delete_clicked(self) -> None:
        """DELETE under a playlist. The second half of a double click does nothing.

        By then the next playlist's DELETE is in the same place.
        """
        last, self.delete_at = self.delete_at, time.monotonic()
        if self.delete_at - last > Gtk.Settings.get_default().props.gtk_double_click_time / 1000:
            self.remove()

    def new_reel(self) -> str | None:
        name = L.clean_name(self.reel_new.get_text())
        if not name:                                # Enter again in the emptied field: no second one
            self.reel_new.grab_focus()
            self.note("It needs a name first")
            return None
        try:
            rid = L.new_reel(name)
        except (OSError, ValueError) as e:
            self.note(f"The playlist wasn't made: {reason(e)}", bad=True)
            return None
        self.reel_new.set_text("")
        self.reel_sel = rid
        self.reload(first=True)
        if self.tab == "reels":
            self.select_reel_row()
            self.inspect_reel()
            self.reel_list.grab_focus()
            if (row := self.reel_list.get_selected_row()) is not None:
                row.grab_focus()
        return rid

    def add_to_reel(self, rid: str | None, r: dict | None = None, item: dict | None = None) -> None:
        """Add an item, or else the picked one, to playlist `rid`, or to a new one if None.

        `r` is the playlist as the menu showed it; its token says which one is meant.
        """
        if item is None and self.edit is None:
            self.note("No wallpaper is picked yet.", bad=True)
            return
        item, why = self.resolved(item or self.edit, self.lib)
        if why:
            self.note(why, bad=True)
            return
        long_clip = item["kind"] == "feed" and (self.lib["clips"].get(item.get("clip"), {}).get("probe", {}).get("dur", 0) >= 20)
        item.setdefault("dur", "clip" if long_clip else 60)
        if rid is None:
            if item["kind"] == "scene":
                own = labels.scene_name(item["scene"]).split(SEP)[-1]
            else:
                own = self.entry(item["kind"], item.get("clip") or item.get("model")).get("name") or "Playlist"
            self.reel_new.set_text(own)
            keep, keep_edit, keep_for = self.tab, self.edit, self.edit_for
            rid = self.new_reel()
            self.tab, self.edit, self.edit_for = keep, keep_edit, keep_for
            if rid is None:
                return
            r = self.lib["reels"].get(rid, {})
        try:
            r = L.edit_reel(rid, lambda r: r["items"].append(item), r.get("token", ""))
        except (OSError, ValueError) as e:
            self.note(f"The playlist wasn't saved: {reason(e)}", bad=True)
            return
        if r is None:
            self.note("That playlist is gone.", bad=True)
            return
        self.reload(first=True)
        if self.tab != "reels" and self.edit_for and self.edit_for[0] == self.tab:
            self.build_settings()                   # its menu lists the new playlist
        self.note(f"Added to {r.get('name') or rid}, now {len(r['items']):,} item{'s' * (len(r['items']) != 1)}")

    def play_reel(self) -> None:
        if not self.reel_sel or self.committing:
            return
        r = self.reel() or {}
        if not r.get("items"):
            self.note("This playlist is empty, so there's nothing to play.", bad=True)
            return
        self.unpreview()
        self.run_item({"kind": "reel", "name": self.reel_sel}, self.applied())
