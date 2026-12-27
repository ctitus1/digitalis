#!/usr/bin/python3
"""The wallpaper manager's window: `digitalis wall manage`, Super+Alt+W, or MANAGE in DISPLAY.

It is a window (app id digitalis.wallpaper) and not a layer, because the file chooser and drags from
Files must reach it. How to use it: docs/reference/wallpapers.md.

A pick shows on the real wallpaper at once, as a preview through wall.sock, and is saved with
`digitalis wall …` when it has stood for APPLY_MS. Only state.json says what the wallpaper is:
poll() reads it back.

Nothing slow runs on the main loop. Pictures load on a thread (Pictures), the effects are drawn by a
wallpaper process without a window (FxRenders), imports run in `digitalis wall add`, and commands
run on threads (bg).
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
for _p in (HERE.parent, HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from common import env as _env, find, hypr, labels  # noqa: E402
from common.runfiles import drop_pid, write_pid  # noqa: E402
from common.settings import clean, read as read_settings  # noqa: E402

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Gsk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Gio, GLib, Gtk  # noqa: E402

from common import paint, sheets  # noqa: E402
from common.current import colours  # noqa: E402
import library as L  # noqa: E402
import lookmeta  # noqa: E402
import own  # noqa: E402
from manage.base import (  # noqa: E402
    APPLY_MS, APP_ID, CSS, DROP_ACTIONS, FADE, FX_COLS, GLYPH, KIND_TAB, LIST_W, MEDIA, NARROW, PARAM_HZ,
    PREVIEW_MS, REELS_W, SCENE_W, SEP, SIDE_W, STATE, STRIP_FPS, TABS, TAB_ARGS,
    TAB_KIND, TAB_WORD, TILE_H, TILE_W, UNDO_MAX, WIN_H, WIN_W, bg, box, btn, ident, item_args, lbl,
    mode_key, run_dg, same, scene_still, scene_tiles, spacer)
from manage.pictures import FxRenders, Pictures  # noqa: E402
from manage.wallsock import WallSock  # noqa: E402
from manage.views import AddTile, FxTile, StripView, Tile, WidthWatch, cut_name, empty_note, faded, say_empty  # noqa: E402
from manage.settings import Settings  # noqa: E402
from manage.effects import Effects  # noqa: E402
from manage.playlists import Playlists  # noqa: E402
from manage.files import Files  # noqa: E402
from manage.keys import Keys  # noqa: E402
from manage.menus import Menus  # noqa: E402


NO_LIBRARY = "The library couldn't be read"


def changed_word(was: dict, item: dict) -> str:
    """Return what differs between two items of one name: the frame, the camera or the floor."""
    if was.get("fit") != item.get("fit"):
        return "Frame: " + ("the whole video" if item.get("fit") == "panel" else "fills the screen")
    if was.get("rig") != item.get("rig"):
        return f"{labels.CAMERA}: {dict(labels.RIGS).get(item.get('rig'), item.get('rig'))}"
    if was.get("floor") != item.get("floor"):
        return f"Floor: {item.get('floor')}"
    if bool(was.get("overlay")) != bool(item.get("overlay")):
        return "Detect boxes " + ("on" if item.get("overlay") else "off")
    return ""


# ───────────────────────────────────────────────────────────── the window
class Manager(Settings, Effects, Playlists, Files, Menus, Keys, Gtk.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)
        self.win: Gtk.ApplicationWindow | None = None
        self.pics = Pictures()
        self.fx_renders = FxRenders()
        self.sock = WallSock(self.answered)
        self.lib: dict = {"clips": {}, "models": {}, "reels": {}}
        self.st = clean(None)
        self.keys: dict = {}
        self.own_sig: tuple = ()                # the user's own effects, layers and scenes, as last checked
        self.own_faults: dict[Path, str] = {}   # those that can't be drawn, and why
        self.tab = "scenes"
        self.tiles: dict[str, dict[str, Gtk.Widget]] = {t: {} for t, _k in TABS}
        self.order: dict[str, list[str]] = {t: [] for t, _k in TABS}       # their keys as they lie in the grid
        self.near: dict[str, set[Tile]] = {t: set() for t, _k in TABS}     # those that hold a picture (show_near)
        self.near_due: set[str] = set()
        self.bare = False                        # the tab has nothing in it to pick
        self.query: list[str] = []               # the words of the search, folded
        self.edit: dict | None = None            # the picked item, as the panes have it
        self.edit_for: tuple | None = None       # the (tab, key) it belongs to
        self.history: list[dict] = []            # what was on before each change, for Ctrl+Z
        self.previewing = False
        self.preview_due = 0
        self.commit_due = 0
        self.committing = False
        self.commit_again = False
        self.closing_down = False
        self.param_due = 0
        self.param_last = 0.0
        self.status: dict = {}
        self.fx_failed: set[str] = set()         # the effects whose pictures couldn't be drawn
        self.menu_from: Gtk.Widget | None = None    # had the keyboard when a menu opened
        self.scene_w = SCENE_W                   # width of a scene's picture (scene_fit)
        self.tinted_in = dict.fromkeys((t for t, _k in TABS), mode_key())    # the mode_key of each tab's pictures
        self.trouble = ""                        # what is wrong with the library's index, or ''
        # What was just removed and is still on the disk: table, id, ref, name, at, timer.
        self.trash: dict | None = None
        # The last item taken out of a playlist: the playlist's id and token, its place, the item.
        self.reel_back: tuple | None = None
        self.reel_back_at = 0.0                  # when that was; the later of two removals comes back first
        self.undo_until = 0.0                    # the foot offers UNDO until then
        # The (tab, key) on the wallpaper but not picked, because something was just removed.
        self.unpicked: tuple | None = None
        self.delete_at = 0.0                     # when a playlist's DELETE was last clicked
        self.awaited: str | None = None     # the picked tile, if it is still being imported
        self.peek_timer = 0
        self.peeking = False
        self.peek_tick = 0
        self.css = Gtk.CssProvider()
        self.reel_sel: str | None = None
        self.reel_sig = None
        self.items_of: str | None = None         # the playlist whose items are listed
        self.filling = False
        self.sel: dict[str, str | None] = {}     # the picked tile of each tab, or None
        self.reel_menu: Gtk.Button | None = None
        self.reel_menu_pop: Gtk.Popover | None = None
        self.title_row_box: Gtk.Box | None = None
        self.rename_back = None                  # what Esc calls while a name is being typed
        self.rename_save = None                  # and what the window's end calls then
        self.default_note = self.short_note = ""
        self.note_until = 0.0
        self.hero_view: StripView | None = None
        self.fx_tiles: dict[str, FxTile] = {}
        self.fx_cells: dict[tuple, str] = {}     # the shown effects by (row, column), for the arrows
        self.fx_sig = None
        self.fx_left: set[str] = set()           # the effects whose pictures are still to come
        self.insp_sig = None
        self.tagged: dict[str, Gtk.Widget] = {}  # controls that rebuild the pane, by name
        self.resets: dict[str, Gtk.Button] = {}
        self.undo_btn: Gtk.Button | None = None
        self.details_open = False
        self.media_empty: dict[str, bool] = {}
        self.narrow: bool | None = None          # whether the window is less than NARROW wide
        self.win_w = WIN_W
        self.fit_due = 0
        self.fx_tight = False                    # whether the effects' head has room only for the search
        self.fx_cols = FX_COLS                   # the effects' columns (fx_columns)
        self.fx_refit = 0
        self.key_hints: list[tuple[Gtk.Widget, int, int]] = []   # the foot's keys: widget, rank (0 stays longest), width
        # The video or model that was picked when another tab was opened, and when that was. It is
        # carried over to the next pick, unless state.json is newer.
        self.media_pick: dict | None = None
        self.media_pick_t = 0.0
        self.st_t = 0.0                          # state.json's mtime when last read

    # ── start ───────────────────────────────────────────────────────────────
    def do_command_line(self, cmd) -> int:
        args = [TAB_ARGS.get(a, a) for a in cmd.get_arguments()[1:]]
        first = self.win is None
        if first:
            self.build()
        tab = next((a for a in args if a in TAB_KIND), None)
        if tab and first:
            self.tab = tab                          # first_fill shows it
        elif tab:
            self.show_tab(tab)
        if first:                                   # the first frame has this tab's panes already, still empty
            self.stack.set_visible_child_name(self.tab)
            self.lay_out()
        self.closing_down = False                   # if it was closing while its last pick is saved, it stays
        self.win.present()
        if "--add" in args:
            GLib.timeout_add(150 if first else 1, lambda: (self.add_files(), False)[1])
        return 0

    def build(self) -> None:
        _env.ours()                                 # keep the GTK user stylesheet off this window
        self.load_css()
        self.filled = False                         # whether first_fill has run for this window
        win = Gtk.ApplicationWindow(application=self, title="Wallpaper manager")
        win.add_css_class("wm-win")
        win.set_default_size(WIN_W, WIN_H)
        self.win = win
        write_pid("wall-manager")                   # while it is there, LiveHue.apps renders the stylesheet
        root = box(True, 0, "wm-root")
        # The head is the window's only title bar: hypr-plugins.conf gives this window none of
        # Hyprland's. zones.py moves the window by it.
        head = box(spacing=0, cls="wm-head")
        tab = lbl("WALLPAPER", "wm-tab")
        head.append(tab)                            # as tall as the head, so it meets the line below
        self.head_status = lbl("", "wm-status", 1.0, ellipsize=True)
        self.head_status.set_valign(Gtk.Align.CENTER)
        head.append(self.head_status)
        self.head_state = lbl("", "wm-status")      # frame rate, loading or error: never cut for the name
        self.head_state.set_valign(Gtk.Align.CENTER)
        head.append(self.head_state)
        x = btn("\U000f0156", "wm-x close", lambda: self.win.close(), "Close (Esc)")
        x.set_valign(Gtk.Align.CENTER)
        x.set_focus_on_click(False)
        head.append(x)
        for w in (self.head_status, self.head_state):       # in a narrow window the tooltip has it whole
            cut_name(w, self.head_status, lambda: self.head_full)
        self.head_full = ""
        twice = Gtk.GestureClick(button=Gdk.BUTTON_PRIMARY)
        twice.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        # As on a title bar (templates/hypr-plugins.conf). GTK's own request is ignored: rules.conf.
        twice.connect("pressed", lambda _g, n, *_p: bg(lambda: hypr.batch("dispatch fullscreen 1")) if n == 2 else None)
        head.add_controller(twice)
        root.append(head)
        # tabs, filter, + ADD
        bar = box(spacing=0, cls="wm-bar")
        self.tab_btns: dict[str, tuple[Gtk.Button, Gtk.Label]] = {}
        for t, _k in TABS:
            inner = box(spacing=0)
            inner.set_baseline_position(Gtk.BaselinePosition.CENTER)
            w_ = lbl(TAB_WORD[t])
            w_.set_valign(Gtk.Align.BASELINE_FILL)
            inner.append(w_)
            count = lbl("", "wm-count")
            count.set_valign(Gtk.Align.BASELINE_FILL)
            inner.append(count)
            b = Gtk.Button()
            b.set_child(inner)
            b.add_css_class("wm-tabbtn")
            b.set_cursor_from_name("pointer")
            b.set_focus_on_click(False)
            b.connect("clicked", lambda _b, t=t: self.show_tab(t))
            b.update_property([Gtk.AccessibleProperty.LABEL], [TAB_WORD[t].title()])
            self.tab_btns[t] = (b, count)
            bar.append(b)
        bar.append(spacer())
        self.found = lbl("", "wm-count found")          # "3 of 69", while the filter has text
        self.found.set_margin_end(14)
        self.found.set_visible(False)
        bar.append(self.found)
        self.search_glyph = lbl(GLYPH["search"], "wm-search-glyph")
        bar.append(self.search_glyph)
        self.filter = Gtk.Text(placeholder_text="Search")
        self.filter.add_css_class("wm-filter")
        self.filter.set_width_chars(16)                 # 10 in a narrow window (_fit_due)
        self.filter.set_valign(Gtk.Align.CENTER)
        self.filter.connect("changed", lambda *_: self.refilter())
        self.filter.connect("activate", lambda *_: self.filter_entered())
        self.filter.update_property([Gtk.AccessibleProperty.LABEL], ["Search wallpapers"])
        bar.append(self.filter)
        self.add_btn = btn("+ ADD", "wm-btn", self.add_files, "Add videos or models (Ctrl+O)")
        self.add_btn.set_valign(Gtk.Align.CENTER)
        self.add_btn.set_margin_start(14)
        bar.append(self.add_btn)
        root.append(bar)
        # The library, the effects of the picked item, and its settings.
        body = box(spacing=0, cls="wm-body")
        body.set_vexpand(True)
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True, hhomogeneous=False)
        self.grids: dict[str, Gtk.FlowBox] = {}
        self.empties: dict[str, Gtk.Widget] = {}
        self.nones: dict[str, Gtk.Widget] = {}
        self.bads: dict[str, Gtk.Widget] = {}           # shown while the library can't be read
        self.list_panes: dict[str, Gtk.Widget] = {}     # each list with its fades
        self.lists: dict[str, Gtk.ScrolledWindow] = {}
        for t, kind in TABS:
            if kind == "reel":
                self.stack.add_named(self.build_reels(), t)
                continue
            media = t in MEDIA
            # The picked tile has the class `on`, not the FlowBox's selection. GTK selects a tile
            # whenever the focus enters the box, and a pick is on the wallpaper at once. A scene's
            # tile reaches 6 px past its picture on each side, so its row has no spacing.
            fb = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=False, column_spacing=6 if media else 0,
                             row_spacing=4 if media else 10, max_children_per_line=1 if media else 12,
                             activate_on_single_click=True, valign=Gtk.Align.START,
                             halign=Gtk.Align.FILL if media else Gtk.Align.START)
            fb.add_css_class("wm-grid")
            if not media:
                fb.add_css_class("wm-scenes")
            fb.set_filter_func(self.filter_tile)
            fb.connect("child-activated", lambda f, c, t=t: self.activated(t, c))
            self.right_clicks(fb)
            self.grids[t] = fb
            sc = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True, hexpand=not media)
            sc.set_child(fb)
            fb.set_vadjustment(sc.get_vadjustment())         # scrolls the focused tile into view
            self.lists[t] = sc
            for sig in ("changed", "value-changed"):
                sc.get_vadjustment().connect(sig, lambda _a, t=t: self.near_soon(t))
            page = box(True)
            if media:
                sc.set_size_request(LIST_W[0], -1)          # LIST_W[1] in a narrow window (_fit_due)
                sc.add_css_class("wm-list")
                page.set_hexpand(False)
                empty = self.build_empty(kind)
                empty.set_visible(False)
                page.append(empty)
                self.empties[t] = empty
                bad = empty_note(NO_LIBRARY, "", btn("TRY AGAIN", "wm-btn", self.try_library))
                bad.set_visible(False)
                page.append(bad)
                self.bads[t] = bad
            none = empty_note("Nothing matches", "Esc clears the search.")
            none.set_visible(False)                  # shown instead of the grid if the filter leaves nothing
            page.append(none)
            self.nones[t] = none
            self.list_panes[t] = faded(sc, self.ground)
            page.append(self.list_panes[t])
            self.stack.add_named(page if media else WidthWatch(page, self.scene_fit), t)
        body.append(self.stack)
        body.append(self.build_fx())
        body.append(self.build_side())
        root.append(body)
        # foot
        foot = box(spacing=0, cls="wm-foot")
        self.foot_note = lbl("", "wm-note", 0.0, ellipsize=True)
        self.note_tip = ""
        cut_name(self.foot_note, self.foot_note, lambda: self.note_tip or self.foot_note.get_text())
        foot.append(self.foot_note)
        self.foot_keys = box(spacing=0)
        foot.append(self.foot_keys)
        root.append(foot)
        # While files are dragged over: a frame, and what letting go does.
        ov = Gtk.Overlay()
        ov.set_child(root)
        self.drop_frame = box(True, 0, "wm-drop")
        self.drop_word = lbl("", "wm-drop-word", 0.5)
        self.drop_word.set_halign(Gtk.Align.CENTER)
        self.drop_word.set_valign(Gtk.Align.CENTER)
        self.drop_word.set_vexpand(True)
        self.drop_frame.append(self.drop_word)
        self.drop_frame.set_can_target(False)
        self.drop_frame.set_visible(False)
        ov.add_overlay(self.drop_frame)
        self.root = WidthWatch(ov, self.fit)            # its width decides the panes' widths
        win.set_child(self.root)
        # Accept every action. Files offers a drag to another app only as a move, and a target that
        # takes only copies never gets it. The file is copied into the library all the same, and
        # Files deletes nothing.
        drop = Gtk.DropTarget.new(Gdk.FileList, DROP_ACTIONS)
        drop.set_preload(True)
        drop.connect("enter", self.drag_enter)
        drop.connect("leave", lambda *_: self.drop_frame.set_visible(False))
        drop.connect("notify::value", self.drag_value)
        drop.connect("drop", self.drag_drop)
        ov.add_controller(drop)                        # on the content, so the whole window takes a drop
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key_pressed)
        keys.connect("key-released", self.key_released)
        win.add_controller(keys)
        win.connect("close-request", self.closing)
        win.connect("notify::focus-widget", lambda *_: self.laid_out(win, self.clear_of_fades))
        win.connect("notify::is-active", lambda w, _p: None if w.is_active() else self.peek_over())
        # Once a second, stat() what changes outside: the index and the playlists, state.json, and
        # the stylesheet when the mode changes.
        GLib.timeout_add(1000, self.poll)
        GLib.timeout_add(int(1000 / STRIP_FPS), self.animate)
        GLib.timeout_add(2000, self.ask_status)
        # Build the tiles after the first frame, so that the window opens at once.
        self.st = read_settings(STATE)
        cur = labels.state_item(self.st)["kind"]
        self.tab = KIND_TAB.get(cur, "scenes")
        self.show_head()
        self.show_keys()
        win.connect("map", lambda *_: GLib.idle_add(self.first_fill, priority=GLib.PRIORITY_LOW))

    def build_side(self) -> Gtk.Widget:
        """Build the settings pane: the title and the actions stay, the settings between scroll.

        It is exactly SIDE_W wide: a scrolled window that ignores its child's width, so that no long
        line can push the other panes.
        """
        outer = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER)
        outer.set_propagate_natural_width(False)
        outer.set_min_content_width(SIDE_W[0])
        outer.set_max_content_width(SIDE_W[0])
        self.side_outer = outer
        outer.set_hexpand(False)
        outer.add_css_class("wm-side")
        side = box(True, 0)
        self.side_top = box(True, 0, "wm-top")
        side.append(self.side_top)
        self.side_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True)
        self.insp = box(True, 4, "wm-insp")
        self.side_scroll.set_child(self.insp)
        side.append(faded(self.side_scroll, self.ground))
        self.side_acts = box(spacing=8, cls="wm-acts")
        side.append(self.side_acts)
        outer.set_child(side)
        self.side = side
        return outer

    def first_fill(self) -> bool:
        if self.win is None or self.filled:         # mapped again, because it was called while closing
            return False
        self.filled = True
        L.give_tokens()
        self.reload(first=True)
        self.show_tab(self.tab)
        self.ask_status()
        # Draw the turntables that models lack, in the background.
        if L.missing_strips(self.lib):
            bg(lambda: run_dg("wall", "thumbs", timeout=900), lambda _r: self.reload(first=True))
        # Import new files from the drop folders, in the background.
        if not self.trouble:                        # with an unreadable index, every file looks new
            bg(self.new_in_drop_folders,
               lambda files: self.import_files(files, show=False) if isinstance(files, list) and files else None)
        bg(FxRenders.prune)
        return False

    def load_css(self) -> None:
        if not sheets.refresh(self.css, CSS):
            return
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), self.css,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_USER)
        if self.key_hints:                          # another font has other widths
            GLib.idle_add(lambda: (self.show_keys(), False)[1])

    def ground(self) -> Gdk.RGBA:
        """Return the panes' ground, the theme's `bg_alt`, for what is drawn here (Fade)."""
        return paint.rgba(colours()["bg_alt"])

    def clear_of_fades(self) -> None:
        """Scroll the focused control out from under its pane's fade."""
        f = self.win.get_focus() if self.win else None
        # Where it is in the scrolled content: its place on the screen is the last frame's.
        for sc in (self.fx_scroll, self.side_scroll, self.reels_scroll, self.items_sc, *self.lists.values()):
            if f is None or not f.is_ancestor(sc):
                continue
            view, adj = sc.get_child(), sc.get_vadjustment()
            ok, b = f.compute_bounds(view.get_child() if isinstance(view, Gtk.Viewport) else view)
            if ok and b.get_height() + 2 * FADE < adj.get_page_size():
                y = b.get_y() - adj.get_value()
                over = min(0, y - FADE) or max(0, y + b.get_height() + FADE - adj.get_page_size())
                if over:
                    adj.set_value(adj.get_value() + over)

    def build_empty(self, kind: str) -> Gtk.Widget:
        return empty_note("No videos yet" if kind == "feed" else "No models yet",
                          "Drop one anywhere on this window.")

    def try_library(self) -> None:
        self.reload(first=True)
        if self.trouble:
            self.note(self.trouble, bad=True)
        else:
            self.show_tab(self.tab)

    # ── reading what is there ──────────────────────────────────────────────
    def poll(self) -> bool:
        if self.win is None:
            return False
        self.load_css()
        self.recolour()
        self.reload()
        if self.note_until and time.monotonic() > self.note_until:
            self.quiet()
        if self.undo_until and time.monotonic() > self.undo_until:
            self.undo_until, self.reel_back = 0.0, None
            self.show_keys()
        return True

    def reload(self, first: bool = False) -> None:
        keys = []
        for f in (L.INDEX, L.REELS, STATE):
            try:
                s = f.stat()
                keys.append((s.st_mtime_ns, s.st_size))
            except OSError:
                keys.append(None)
        keys += [int(time.time() // 30), sig := own.signature()]
        if keys == self.keys.get("all") and not first:
            return
        self.keys["all"] = keys
        if sig != self.own_sig:
            self.own_sig = sig
            bg(lambda: (own.check()[0], own.draw_pictures())[0], lambda faults: self.own_checked(sig, faults))
        was, before = self.lib, self.trouble
        try:
            self.lib = L.load()
            self.trouble = self.lib.pop("trouble", "")
        except Exception as e:
            print(f"manager: the library: {type(e).__name__}: {e}", file=sys.stderr)
            self.trouble = "Something in Digitalis itself went wrong. wall-manager.log has the details."
        if self.trouble and not (self.lib.get("clips") or {k: 1 for k, m in self.lib.get("models", {}).items() if not m.get("builtin")}):
            # Nothing in it can be read. Keep what was there a moment ago; the note says why.
            self.lib = {**self.lib, "clips": was.get("clips", {}), "models": was.get("models") or self.lib.get("models", {})}
        if self.trouble and self.trouble != before:
            self.note(self.trouble, bad=True)
        self.st = read_settings(STATE)
        self.st_t = keys[2][0] / 1e9 if keys[2] else 0.0
        t = self.trash                               # out of every list already, but still on the disk
        if t is not None and L.ref(self.lib, t["table"], t["id"]) == t["ref"]:
            self.lib[t["table"]].pop(t["id"], None)
        self.fill_tiles()
        self.fill_reels()
        self.show_head()
        self.counts()
        if self.tab == "reels":
            if self.edit_for and self.edit_for[0] == "reels" and self.reel_pane() != self.insp_sig and not self.insp_busy():
                self.inspect_reel()
        elif not self.busy():
            self.sync_selection()
        self.update_undo()

    def own_checked(self, sig: tuple, faults) -> None:
        """Take what own.check() found in the files as `sig` has them, and show the new pictures."""
        if self.win is None or sig != self.own_sig or not isinstance(faults, list):
            return
        self.own_faults = {f.path: str(f) for f in faults}
        self.reload(first=True)

    def wrong(self, meta) -> str:
        """Return why an effect, a layer or a scene can't be drawn: its header, or own.check()'s answer. '' if it can."""
        if meta is None:
            return ""
        return self.own_faults.get(meta.path, "") or str(lookmeta.fault(meta) or "")

    def insp_busy(self) -> bool:
        """Return whether a slider or a text field in the settings is in use: don't rebuild it."""
        f = self.win.get_focus() if self.win else None
        return f is not None and f.is_ancestor(self.side) and isinstance(f, (Gtk.Text, Gtk.Scale, Gtk.Entry))

    def busy(self) -> bool:
        """Return whether a change made here is still on its way to the wallpaper or to state.json.

        The selection must not follow state.json until it has landed.
        """
        return bool(self.commit_due or self.committing or self.preview_due or self.param_due or self.insp_busy())

    def counts(self) -> None:
        n = {"scenes": len(labels.scene_ids()), "feeds": len(self.lib.get("clips", {})),
             "meshes": len(self.lib.get("models", {})), "reels": len(self.lib.get("reels", {}))}
        for t, (_b, c) in self.tab_btns.items():
            c.set_text("–" if self.trouble and t in MEDIA and not n[t] else f"{n[t]:,}")
        busy = sum(1 for t in ("clips", "models") for e in self.lib.get(t, {}).values() if e.get("state") == "importing")
        # The tabs have the counts. This line says what the window does, or the rows of PLAYLISTS.
        rows = self.tab == "reels" and any(len(r["items"]) > 1 for r in self.lib.get("reels", {}).values())
        rest = ("Drag an item to move it", "Drag to reorder") if rows else ("Changes are saved as you make them", "Saved as you go") \
            if self.tab == "reels" else ("Changes show at once",) * 2
        self.default_note, self.short_note = (f"Importing {busy} file{'s' * (busy != 1)}…",) * 2 if busy else rest
        if self.note_until < time.monotonic():
            self.quiet()
        if self.bare != (bare := not n[self.tab]):
            self.bare = bare
            self.show_keys()

    def resolved(self, item: dict | None, lib: dict | None = None) -> tuple[dict, str]:
        """Return library.resolve(item), with the reason cut to its first line.

        If scenes can have layers, a scene always gets "layers", empty for none. So the command that
        saves it clears them, and two scenes compare alike.
        """
        out, why = L.resolve(item, lib if lib is not None else self.lib)
        if out.get("kind") == "scene" and L.layers("scene"):
            out.setdefault("layers", [])
            out.setdefault("params", {})
        if not why and self.own_faults:
            kind = out.get("kind")
            over = L.layers(kind)
            for m in (labels.own_scene(out["scene"]) if kind == "scene" else L.looks(kind).get(out.get("look")),
                      *(over.get(x) for x in out.get("layers") or ())):
                why = why or self.wrong(m)
        return out, why.partition("\n")[0]          # the command below it is for a terminal

    def applied(self) -> dict | None:
        """Return the item that state.json names, made clean; None if it is off or can't play."""
        if not self.st["wall_on"]:
            return None
        item, why = self.resolved(labels.state_item(self.st), self.lib)
        return None if why else item

    def showing(self) -> dict | None:
        """Return the pick while it is on its way to state.json, or None."""
        if self.edit is not None and self.tab != "reels" and (self.previewing or self.commit_due or self.committing
                                                              or self.preview_due):
            item, why = self.resolved(self.edit, self.lib)
            if not why:
                return item
        return None

    def show_head(self) -> None:
        on = self.st["wall_on"]
        item = self.showing()
        if item is None:                            # as it plays: without layers that don't fit
            item = labels.state_item(self.st)
            if item["kind"] != "reel":
                item, why = self.resolved(item, self.lib)
                item = labels.state_item(self.st) if why else item
            elif item.get("name") not in self.lib.get("reels", {}):
                item = {"kind": "reel", "name": "since deleted"}     # it plays on until something else is picked
        self.head_item = item if on or self.showing() else None      # None: the wallpaper is off
        self.fit_head()
        bits = []
        fps = self.status.get("fps")
        loading = self.status.get("loading")                 # a model is being prepared: "Bunny · loading 42%"
        if on and loading:
            # Without the name: the label beside it has that. This part is never cut.
            bits.append((str(loading).removeprefix(str(self.status.get("title") or "")).lstrip(" ·") or "loading").upper())
        elif on and isinstance(fps, (int, float)) and fps > 0:
            bits.append(f"{fps:.0f} fps")
        err = str(self.status.get("error") or "")
        if err:
            bits.append(err if len(err) <= 40 else err[:39] + "…")
        self.head_state.set_text(SEP.join(bits))
        self.head_state.set_visible(bool(bits))
        self.head_full = "\n".join(x for x in (labels.item_name(item, self.lib) if self.head_item else "Off", err) if x)

    def fit_head(self) -> None:
        """Show what plays, naming as many layers as the head has room for, then a count."""
        if self.head_item is None:
            self.head_status.set_text("Off")
            return
        room = self.head_status.get_width() or 10 ** 6
        n = len(self.head_item.get("layers") or ()) if self.head_item["kind"] != "reel" else 0
        for most in range(n, -1, -1):
            text = labels.item_name(self.head_item, self.lib, most=most)
            if not most or self.head_status.create_pango_layout(text).get_pixel_size()[0] <= room:
                break
        self.head_status.set_text(text)

    def entries(self, kind: str) -> list[tuple[str, dict]]:
        table = "clips" if kind == "feed" else "models"
        rows = list(self.lib.get(table, {}).items())
        rows.sort(key=lambda kv: (kv[1].get("collection") == "built-in", -(kv[1].get("added") or 0), kv[0]))
        return rows

    def entry(self, kind: str, key: str | None) -> dict:
        if kind == "scene" or not key:
            return {}
        return self.lib.get("clips" if kind == "feed" else "models", {}).get(key, {})

    def ref(self, key: str) -> str:
        """Return the word that names this tab's entry to a command, by its token (library.ref)."""
        return L.ref(self.lib, "clips" if self.tab == "feeds" else "models", key)

    def made(self, kind: str, key: str) -> str | None:
        """Return the token of the import that an entry's pictures are of (library.import_of)."""
        if kind == "scene":
            return getattr(labels.own_scene(key), "mtime", None)
        return L.import_of(self.entry(kind, key))

    def playable(self, kind: str, key: str | None) -> bool:
        if kind == "scene":
            return bool(key) and not self.wrong(labels.own_scene(key))
        return bool(key) and key != "+add" and self.entry(kind, key).get("state", "ready") == "ready"

    def fill_tiles(self) -> None:
        cur = labels.state_item(self.st)
        on = self.st["wall_on"]
        for t, kind in TABS:
            if kind == "reel":
                continue
            fb = self.grids[t]
            have = self.tiles[t]
            rows = ([(sid, {"fam": fam, "var": var}) for sid, fam, var in labels.scenes()] if kind == "scene"
                    else self.entries(kind))
            want = {k for k, _e in rows} | ({"+add"} if kind != "scene" else set())
            for k in [k for k in have if k not in want]:
                self.near[t].discard(have[k])
                fb.remove(have.pop(k).get_parent())
            self.order[t] = [k for k, _e in rows] + (["+add"] if kind != "scene" else [])
            for i, (k, e) in enumerate(rows):
                tile = have.get(k)
                if tile is None:
                    tile = Tile(k, kind, *self.tile_size(kind))
                    have[k] = tile
                    fb.insert(tile, i)
                elif tile.get_parent().get_index() != i:
                    fb.remove(tile.get_parent())
                    fb.insert(tile, i)
                current = on and ((kind == "scene" and cur.get("kind") == "scene" and cur.get("scene") == k) or
                                  (cur.get("kind") == kind and cur.get("clip" if kind == "feed" else "model") == k))
                if kind == "scene":
                    mine = labels.own_scene(k)
                    err = self.wrong(mine)
                    tile.fill(e["fam"], e["var"], "", "error" if err else "ready", err=err, current=current)
                    tile.words = find.fold("\n".join((k, labels.scene_name(k), *(a for a, i in labels.WALL_ALIASES.items() if i == k))))
                else:
                    st = e.get("state", "ready")
                    tile.fill("", e.get("name") or k, self.tile_meta(kind, e), st, e.get("stage", ""),
                              float(e.get("p") or 0.0), e.get("error", "") if st == "error" else
                              ("Not where it was" if st == "missing" else ""), current=current)
                    if tile.named != (names := (k, str(e.get("name", "")), str(e.get("collection", "")))):
                        tile.named, tile.words = names, find.fold("\n".join(names))
            if kind != "scene":
                add = have.get("+add")
                if add is None:
                    add = AddTile(kind, self.tile_size(kind)[0])
                    have["+add"] = add
                    fb.append(add)
                elif add.get_parent().get_index() != len(rows):
                    fb.remove(add.get_parent())
                    fb.insert(add, -1)
                was = self.media_empty.get(t)
                self.media_empty[t] = not rows
                self.empties[t].set_visible(not rows and not self.trouble)
                self.bads[t].set_visible(not rows and bool(self.trouble))
                if self.trouble:
                    say_empty(self.bads[t], NO_LIBRARY, self.trouble)
                if was is not None and was != self.media_empty[t] and t == self.tab:
                    self.lay_out()
                    if self.edit is None:            # its pane says "none yet" for the first one
                        self.build_settings()
            self.mark(self.sel.get(t), t)            # a tile made again gets its mark back
            self.near_soon(t)
        self.say_none()

    def tile_size(self, kind: str) -> tuple[int, int]:
        """Return the size of a tile's picture. A list's tiles are as wide as the list."""
        if kind == "scene":
            return self.scene_w, round(self.scene_w * 9 / 16)      # three rows fit the window
        w = TILE_W - (LIST_W[0] - LIST_W[int(bool(self.narrow))])
        return w, round(w * TILE_H / TILE_W)

    def scene_fit(self, w: int) -> None:
        """Fit the scenes' tiles to their pane's new width, after this frame's layout."""
        across, wide = scene_tiles(w - 28)
        if (across, wide) == (self.grids["scenes"].get_max_children_per_line(), self.scene_w):
            return

        def set_() -> bool:
            if self.win is not None:
                self.scene_w = wide
                self.grids["scenes"].set_max_children_per_line(across)
                for tile in self.tiles["scenes"].values():
                    tile.size(*self.tile_size("scene"))
            return False
        GLib.idle_add(set_)

    def recolour(self) -> None:
        """Tint the visible tab's pictures again if the mode or the hue's step (mode_key) changed.

        Only the pictures change. Making a row again would end a drag, or the menu open on it.
        """
        now, t = mode_key(), self.tab
        if t == "feeds" or self.tinted_in.get(t) == now:
            return
        self.tinted_in[t] = now
        if t == "reels":
            i = 0
            while (row := self.items.get_row_at_index(i)) is not None:
                self.item_picture(row.pic, row.item)
                i += 1
            return
        for tile in self.near[t]:
            self.load_picture(tile)
        if t == "scenes" and self.hero_view is not None and self.sel.get(t):
            self.pics.get(str(scene_still(self.sel[t])), 1, self.hero_view.set_strip, tint=True, lift=True)

    @staticmethod
    def tile_meta(kind: str, e: dict) -> str:
        if kind == "feed":
            pr = e.get("probe") or {}
            if not pr:
                return e.get("collection", "")
            return SEP.join(x for x in (labels.mmss(pr.get("dur", 0)), f"{pr.get('w')} × {pr.get('h')}") if x)
        m = e.get("mesh") or {}
        if e.get("builtin"):
            return "built in"
        return f"{m['tris']:,} triangle{'s' * (m['tris'] != 1)}" if m.get("tris") else e.get("collection", "")

    def near_soon(self, t: str) -> None:
        if t not in self.near_due:
            self.near_due.add(t)
            self.laid_out(self.grids[t], lambda: self.show_near(t))      # on a hidden tab, once it shows

    @staticmethod
    def laid_out(w: Gtk.Widget, then) -> None:
        """Call then() once what changed in a widget has its place: in the second frame from now."""
        seen: list[int] = []

        def frame(_w, _clock) -> bool:
            seen.append(1)
            if len(seen) > 1:
                then()
            return len(seen) < 2
        w.add_tick_callback(frame)

    def show_near(self, t: str) -> None:
        """Give a picture to the tiles in view and those up to a page away. Take the others'.

        A strip is 2.7 MB of pixels, so a library of 2,800 videos would need 7 GB for all.
        """
        self.near_due.discard(t)
        if self.win is None:
            return
        fb, adj = self.grids[t], self.lists[t].get_vadjustment()
        page = adj.get_page_size()
        top, end = adj.get_value() - page, adj.get_value() + 2 * page
        kids = self.shown_tiles(t)

        def y(i: int) -> float:
            ok, b = kids[i].compute_bounds(fb)
            return b.get_y() if ok else 0.0
        # The first one that isn't above it all. Their places only grow.
        lo, hi = 0, len(kids)
        while lo < hi:
            mid = (lo + hi) // 2
            lo, hi = (mid + 1, hi) if y(mid) < top else (lo, mid)
        near: dict[Tile, bool] = {}                 # whether it is out of view
        for i in range(max(0, lo - 1), len(kids)):
            if (at := y(i)) > end:
                break
            if isinstance(tile := kids[i].get_child(), Tile):
                near[tile] = not top + page - kids[i].get_height() < at < end - page
        for tile in self.near[t] - near.keys():
            tile.asked = None
            tile.pic.set_strip(None, 1)
        self.near[t] = set(near)
        for tile in sorted(near, key=near.get):     # those in view first, from the top
            if tile.asked != self.picture_of(tile):
                self.load_picture(tile)

    def picture_of(self, tile: Tile) -> tuple | None:
        """Return (file, frames, the import it is of) for a tile's picture, None if there is none yet."""
        e = self.entry(tile.kind, tile.key)
        files = [(scene_still(tile.key), 1)] if tile.kind == "scene" else [(e.get("strip"), L.STRIP_N), (e.get("poster"), 1)]
        return next(((str(f), n, self.made(tile.kind, tile.key)) for f, n in files if f and Path(f).exists()), None)

    def load_picture(self, tile: Tile) -> None:
        """Load a tile's picture. A scene's and a model's are tinted in this mode's accent."""
        tile.asked = what = self.picture_of(tile)
        if what is not None:
            tile.pic.fail()                         # an empty box for the moment that it takes
            self.pics.get(what[0], what[1], lambda tex, n: tile.pic.set_strip(tex, n) if tile.asked == what else None,
                          wanted=lambda: tile.asked == what, tint=tile.kind != "feed", lift=tile.kind == "scene")

    def animate(self) -> bool:
        if self.win is None:
            return False
        if not self.win.get_visible() or self.peeking:
            return True
        if self.tab not in self.grids:
            return True
        sel = self.tiles[self.tab].get(self.sel.get(self.tab))
        still = not Gtk.Settings.get_default().props.gtk_enable_animations      # then only under the pointer
        for tile in self.near[self.tab]:
            if tile.pic.n > 1:
                tile.pic.step(tile.hover or tile is sel and not still)
        return True

    def filter_tile(self, child: Gtk.FlowBoxChild) -> bool:
        return self.fits(child.get_child())

    def fits(self, tile: Gtk.Widget) -> bool:
        """Return whether the search leaves a tile: all its words are in the tile's. The ADD tile stays."""
        return not self.query or isinstance(tile, AddTile) or all(w in tile.words for w in self.query)

    def refilter(self) -> None:
        """Filter every grid. The pick stays, shown or not."""
        self.query = find.fold(self.filter.get_text()).split()
        for t, fb in self.grids.items():
            fb.invalidate_filter()
            self.near_soon(t)
        self.say_none()

    def say_none(self) -> None:
        """Show how many tiles the filter leaves, and a note in the list's place if none."""
        q = self.filter.get_text().strip()
        for t, none in self.nones.items():
            n = sum(1 for tile in self.tiles[t].values() if isinstance(tile, Tile) and self.fits(tile))
            empty = bool(self.media_empty.get(t))
            none.set_visible(bool(q) and not empty and not n)
            self.list_panes[t].set_visible(not empty and not none.get_visible())
            if t == self.tab:
                total = sum(1 for tile in self.tiles[t].values() if isinstance(tile, Tile))
                self.found.set_text(f"{n:,} of {total:,}")
        self.found.set_visible(bool(q) and self.tab in self.nones)

    def shown_tiles(self, t: str | None = None) -> list[Gtk.FlowBoxChild]:
        t = t or self.tab
        return [tile.get_parent() for k in self.order[t] if self.fits(tile := self.tiles[t][k])]

    def filter_entered(self) -> None:
        """On Enter in the filter, pick the first tile shown unless the pick is shown. Focus it."""
        if self.tab not in self.grids:
            return
        kids = [c for c in self.shown_tiles() if not isinstance(c.get_child(), AddTile)]
        if kids and self.sel.get(self.tab) not in [c.get_child().key for c in kids]:
            self.pick(kids[0].get_child().key)
        self.focus_grid()

    # ── tabs and selection ──────────────────────────────────────────────────
    def lay_out(self) -> None:
        """Show the panes that this tab has: only VIDEOS and MODELS have effects, if not empty."""
        t = self.tab
        media = t in MEDIA and not self.media_empty.get(t)
        self.stack.set_hexpand(not media)
        self.fxcol.set_visible(media)
        self.add_btn.set_visible(t in MEDIA)

    def show_tab(self, t: str) -> None:
        if self.commit_due:                          # save a pick on its way before the panes change
            self.commit_now()
        self.tab, self.unpicked, self.awaited = t, None, None
        if t not in MEDIA:
            self.stop_fx()                          # its pane is hidden now
        self.stack.set_visible_child_name(t)
        for k, (b, _c) in self.tab_btns.items():
            (b.add_css_class if k == t else b.remove_css_class)("on")
        self.lay_out()
        self.filter.set_visible(t != "reels")           # PLAYLISTS has no filter: typing names a new one
        self.search_glyph.set_visible(t != "reels")
        self.say_none()
        self.counts()
        self.recolour()                             # the mode may have changed while this tab was hidden
        self.filter.set_placeholder_text("Search" if self.win_w < NARROW else f"Search {TAB_WORD[t].lower()}")
        self.show_keys()
        if t == "reels":
            cur = labels.state_item(self.st)
            if cur.get("kind") == "reel" and cur.get("name") in self.lib.get("reels", {}):
                self.reel_sel = cur["name"]
            if self.reel_sel is None and self.lib.get("reels"):
                self.reel_sel = next(iter(self.lib["reels"]))
            self.select_reel_row()
            self.fill_items()
            self.inspect_reel()
            GLib.idle_add(self.focus_grid)
            return
        if (self.edit or {}).get("kind") in ("feed", "mesh"):    # in use for the next pick (item_for)
            self.media_pick, self.media_pick_t = self.edit, time.time()
        self.edit_for = None
        self.sync_selection()
        GLib.idle_add(self.focus_grid)

    def step_tab(self, d: int) -> None:
        names = [t for t, _k in TABS]
        self.show_tab(names[(names.index(self.tab) + d) % len(names)])

    def selected_key(self) -> str | None:
        return self.sel.get(self.tab) if self.tab in self.grids else None

    def mark(self, key: str | None, t: str | None = None) -> None:
        """Mark one tile of a tab as the picked one, or none."""
        t = t or self.tab
        self.sel[t] = key if key in self.tiles.get(t, {}) else None
        for k, tile in self.tiles.get(t, {}).items():
            child = tile.get_parent()
            if child is not None:
                (child.add_css_class if k == self.sel[t] else child.remove_css_class)("on")

    def sync_selection(self) -> None:
        """Pick the tile that is on the wallpaper, or none if the wallpaper isn't from this tab.

        After a removal none is picked either (unpicked): REMOVE and Delete take the picked one, and
        that has to be the user's choice. A tile that can't play (importing, an error) stays picked,
        so that its pane can be read.
        """
        t = self.tab
        kind = TAB_KIND[t]
        tiles = self.tiles[t]
        cur = labels.state_item(self.st)
        on = self.st["wall_on"]
        key = {"scene": cur.get("scene"), "feed": cur.get("clip"), "mesh": cur.get("model")}.get(kind) \
            if on and cur.get("kind") == kind else None
        if self.unpicked == (t, key):
            key = None
        else:
            self.unpicked = None
        sel = self.selected_key()
        if sel is not None and sel == self.awaited and self.playable(kind, sel):
            self.pick(sel, now=True)
            return
        if sel is not None and sel != key and sel in tiles and not self.playable(kind, sel):
            self.refresh(sel)
            return
        if key in tiles:
            if sel != key:
                self.mark(key)
            mine = self.resolved(self.edit, self.lib)[0] if self.edit is not None and self.edit_for == (t, key) else None
            if not same(mine, self.applied()):
                self.inspect(key)
            else:
                self.refresh(key)
            return
        if sel is not None:
            self.mark(None)
        if self.edit_for != (t, None):
            self.inspect(None)

    def pick(self, key: str, now: bool = False) -> None:
        """Pick a tile: show its panes and preview it. now=True saves it at once, as for a click."""
        if key not in self.tiles.get(self.tab, {}) or key == "+add":
            return
        self.unpicked = self.awaited = None
        if self.undo_until <= time.monotonic():     # a removal's note stays, with its UNDO
            self.quiet()
        self.mark(key)
        self.inspect(key)
        if self.playable(TAB_KIND[self.tab], key):
            self.touched(0 if self.tab == "scenes" else PREVIEW_MS)
        if now:
            self.commit_now()

    def activated(self, t: str, child: Gtk.FlowBoxChild) -> None:
        """A click on a tile, or Enter: pick it and save it now, or open the file chooser on ADD."""
        if t != self.tab:
            return
        child.grab_focus()                          # Delete takes the tile with the keyboard
        key = child.get_child().key
        if key == "+add":
            self.add_files()
        elif key == self.sel.get(t):
            self.commit_now()
        else:
            self.pick(key, now=True)

    def tile_entered(self) -> None:
        """Enter or Space in the library: the same as a click on the focused tile."""
        f = self.win.get_focus()
        if isinstance(f, Gtk.FlowBoxChild):
            self.activated(self.tab, f)
        else:
            self.commit_now()

    # ── a change: on the wallpaper now, saved when it has stood ────────────
    def change(self, **kv) -> None:
        if self.edit is None:
            return
        self.edit.update(kv)
        self.touched(1)

    def param(self, lid: str, name: str, v, now: bool = False) -> None:
        if self.edit is None:
            return
        params = dict(self.edit.get("params") or {})
        params[lid] = {**(params.get(lid) or {}), name: v}
        self.edit["params"] = params
        b, meta = self.resets.get(lid) or (None, None)
        if b is not None and b.get_root() is not None:
            b.set_visible(self.changed(meta, params[lid]))
        self.param_soon(now)

    def param_soon(self, now: bool = False) -> None:
        """Preview a dragged setting, at most PARAM_HZ times a second, and save it after the drag.

        The last value always lands.
        """
        gap = time.monotonic() - self.param_last
        if now or gap >= 1 / PARAM_HZ:
            self.param_last = time.monotonic()
            self.preview()
        elif not self.param_due:
            self.param_due = GLib.timeout_add(int((1 / PARAM_HZ - gap) * 1000) + 1, self._param_due)
        self.commit_soon()

    def _param_due(self) -> bool:
        self.param_due = 0
        self.param_last = time.monotonic()
        self.preview()
        return False

    def touched(self, ms: int = PREVIEW_MS) -> None:
        """Preview the changed pick after `ms`, and save it when it has stood for APPLY_MS.

        Because of the wait, arrows held down don't open every clip that they pass. A scene opens
        nothing, so it can be shown at once (0).
        """
        if self.preview_due:
            GLib.source_remove(self.preview_due)
            self.preview_due = 0
        if ms:
            self.preview_due = GLib.timeout_add(ms, self._preview_due)
        else:
            self.preview()
        self.commit_soon()
        self.show_head()

    def _preview_due(self) -> bool:
        self.preview_due = 0
        self.preview()
        return False

    def preview(self) -> None:
        """Send the pick to the wallpaper, unless it can't play or is what plays already."""
        if self.edit is None:
            return
        item, why = self.resolved(self.edit, self.lib)
        if why:
            return
        if same(item, self.applied()):
            self.unpreview()
            return
        if self.sock.send({"preview": item}):
            self.previewing = True

    def unpreview(self) -> None:
        if self.previewing:
            self.sock.send({"preview": None})
        self.previewing = False

    def commit_soon(self, ms: int = APPLY_MS) -> None:
        if self.commit_due:
            GLib.source_remove(self.commit_due)
        self.commit_due = GLib.timeout_add(ms, self._commit_due)

    def _commit_due(self) -> bool:
        self.commit_due = 0
        self.commit()
        return False

    def commit_now(self) -> None:
        if self.commit_due:
            GLib.source_remove(self.commit_due)
            self.commit_due = 0
        self.commit()

    def commit(self) -> None:
        """Save the pick as the wallpaper with `digitalis wall …`, one command at a time.

        The preview ends when state.json names the same item, so nothing changes on the screen.
        """
        if self.edit is None or self.tab == "reels":
            return
        item, why = self.resolved(self.edit, self.lib)
        if why:
            e = self.entry(self.edit.get("kind", ""), self.edit.get("clip") or self.edit.get("model"))
            if e.get("state", "ready") == "ready":      # for other states the pane says why
                self.note(why, bad=True)
            return
        was = self.applied()
        if same(item, was):
            self.unpreview()
            self.show_head()
            return
        if self.committing:
            self.commit_again = True
            return
        self.run_item(item, was)

    def run_item(self, item: dict, was: dict | None, undo: bool = False) -> None:
        self.committing = True
        self.update_undo()
        name = labels.item_name(item, self.lib, most=1)

        def done(res) -> None:
            self.committing = False
            ok, said = res if isinstance(res, tuple) else (False, str(res))
            if self.win is None:
                return
            if ok:
                if not undo and was is not None and ident(was) != ident(item):
                    self.history.append(was)
                    del self.history[:-UNDO_MAX]
                self.st = read_settings(STATE)
                now = self.resolved(self.edit, self.lib)[0] if self.edit is not None else None
                if undo or now is None or same(now, item):
                    self.unpreview()               # what was saved plays now
                self.reload(first=True)
                if undo:
                    self.follow(item)
                    self.note(f"Back to {name}")
                elif self.undo_until > time.monotonic():
                    pass                            # a removal's note stays, with its UNDO
                else:
                    # Framed or filmed another way: say what changed, not its name again.
                    same_name = was is not None and labels.item_name(was, self.lib) == labels.item_name(item, self.lib)
                    self.note((changed_word(was, item) if same_name else "") or f"Showing {name}")
            else:
                self.note(said or "The wallpaper didn't change.", bad=True)
                self.reload(first=True)
            self.update_undo()
            if self.commit_again:
                self.commit_again = False
                self.commit()
            if self.closing_down and not self.committing:
                self.finish()
        bg(lambda: run_dg("wall", *item_args(item)), done)

    def undo(self) -> None:
        """Ctrl+Z or UNDO: bring back what was removed, or the wallpaper before the last change.

        A change is another scene, clip, model, effect, layer or camera. Settings aren't undone;
        they have RESET.
        """
        if self.untrash() or self.committing:
            return
        was = self.applied()
        mine = self.resolved(self.edit)[0] if self.edit is not None and self.commit_due else None
        if mine is not None and (was is None or ident(mine) != ident(was)):
            self.drop_timers()                      # a pick not saved yet: go back to what is saved
            self.edit, self.edit_for = None, None
            self.unpreview()
            self.follow(was or {})                  # {}: the wallpaper is off, or what it had can't play
            self.show_head()
            self.note(f"Back to {labels.item_name(was, self.lib)}" if was else
                      "The wallpaper didn't change" if self.st["wall_on"] else "The wallpaper stays off")
            return
        while self.history and self.resolved(self.history[-1])[1]:
            self.history.pop()                      # it was removed for good meanwhile
        if not self.history:
            self.note("Nothing to undo")
            self.update_undo()
            return
        self.drop_timers()
        item = self.history.pop()
        self.edit, self.edit_for = None, None
        self.sock.send({"preview": item})          # at once, like a pick
        self.previewing = True
        self.note(f"Going back to {labels.item_name(item, self.lib)}…")
        self.run_item(item, None, undo=True)

    def drop_timers(self) -> None:
        """Cancel the changes on their way: the preview and the save."""
        for attr in ("commit_due", "preview_due", "param_due"):
            if getattr(self, attr):
                GLib.source_remove(getattr(self, attr))
                setattr(self, attr, 0)

    def follow(self, item: dict) -> None:
        """Go to the tab of an item, after an undo."""
        t = KIND_TAB.get(item.get("kind"), self.tab)
        if t != self.tab:
            self.show_tab(t)
        elif t != "reels":
            self.unpicked = None
            self.sync_selection()

    # ── the wallpaper's answers ────────────────────────────────────────────
    def ask_status(self) -> bool:
        if self.win is None:
            return False
        if self.win.get_visible():
            self.sock.send({"status": True})
        return True

    def answered(self, obj: dict) -> None:
        """Take a reply from the wallpaper: a status for the head, or an error for the foot."""
        if "fps" in obj or "shown" in obj:
            self.status = obj
            self.show_head()
            self.mark_item()
        elif obj.get("error") and self.previewing:
            self.note(str(obj["error"]), bad=True)

    # ── the window's size ───────────────────────────────────────────────────
    def fit(self, w: int) -> None:
        """Fit the panes to the window's width, after this frame: not inside an allocation."""
        self.win_w = w
        if not self.fit_due:
            self.fit_due = GLib.idle_add(self._fit_due)

    def _fit_due(self) -> bool:
        """Switch the panes and filters to their narrow or wide size, and fit the head and foot."""
        self.fit_due = 0
        if self.win is None:
            return False
        narrow = self.win_w < NARROW
        if narrow != self.narrow:
            self.narrow = narrow
            i = int(narrow)
            side = self.side_outer
            if SIDE_W[i] < side.get_min_content_width():      # the minimum may never be above the maximum
                side.set_min_content_width(SIDE_W[i])
                side.set_max_content_width(SIDE_W[i])
            else:
                side.set_max_content_width(SIDE_W[i])
                side.set_min_content_width(SIDE_W[i])
            for t in MEDIA:
                self.lists[t].set_size_request(LIST_W[i], -1)
                size = self.tile_size(TAB_KIND[t])
                for tile in self.tiles[t].values():
                    tile.size(*size)
            self.reels_left.set_size_request(REELS_W[i], -1)
            self.reel_new.set_placeholder_text("Name" if narrow else "Playlist name")
            self.items_sig = None                    # its rows are made again in their new size
            self.fill_items()
            self.filter.set_width_chars(10 if narrow else 16)
            self.filter.set_placeholder_text("Search" if narrow else f"Search {TAB_WORD[self.tab].lower()}")
            self.fx_filter.set_width_chars(9 if narrow else 14)
            self.fx_filter.set_placeholder_text("Search" if narrow else "Search effects")
            (self.win.add_css_class if narrow else self.win.remove_css_class)("narrow")
            if self.reel_menu is not None:
                self.reel_menu.set_label(self.reel_word())
            if self.edit_for is not None and not self.insp_busy():
                self.build_settings()
        self.fit_head()
        self.fit_keys()
        return False

    # ── the foot's note ─────────────────────────────────────────────────────
    def quiet(self) -> None:
        """End the foot's note and show the resting line."""
        self.note_until = 0.0
        self.foot_note.remove_css_class("bad")
        self.note_tip = ""
        self.fit_keys()

    def note(self, text: str, bad: bool = False, tip: str = "") -> None:
        """Show a line in the foot for 5 seconds, 8 if `bad`. `tip` is its tooltip."""
        if not text or self.win is None:
            return
        self.foot_note.set_text(L.shown(text))
        self.note_tip = tip
        (self.foot_note.add_css_class if bad else self.foot_note.remove_css_class)("bad")
        self.note_until = time.monotonic() + (8 if bad else 5)
        self.fit_keys()

    def closing(self, _w) -> bool:
        """Close the window, after saving a pick that is still on its way to state.json.

        The window is hidden at once, but the process stays until state.json has the pick. If the
        preview ended before that, the old wallpaper would flash up.
        """
        if self.closing_down:
            return True
        if self.rename_back is not None:
            self.rename_save(wait=True)
        self.empty_trash(wait=True)
        if self.commit_due:
            self.commit_now()
        if self.committing:
            self.closing_down = True
            self.win.set_visible(False)
            return True
        self.finish(destroy=False)
        return False

    def finish(self, destroy: bool = True) -> None:
        self.unpreview()
        self.sock.close()
        self.fx_renders.stop()
        drop_pid("wall-manager")
        win, self.win = self.win, None
        if destroy and win is not None:
            win.destroy()


def main(argv: list[str] | None = None) -> None:
    import faulthandler
    faulthandler.enable()                           # a crash in GTK leaves its trace in wall-manager.log
    argv = list(sys.argv[1:] if argv is None else argv)
    GLib.set_prgname(APP_ID)
    GLib.set_application_name("Wallpaper manager")
    app = Manager()
    code = app.run([sys.argv[0] or "manager", *argv])
    sys.stderr.flush()
    # While `app` is there, or each picture says that Python left it half taken apart.
    os._exit(code)


if __name__ == "__main__":
    main()
