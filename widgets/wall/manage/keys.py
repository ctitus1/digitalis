"""The manager's keyboard: what the keys do in each pane, the foot that lists them, and the peek."""
from __future__ import annotations

import contextlib
import os
import threading
import time

from gi.repository import Gdk, GLib, Gtk

from common import hypr
from manage.base import FOOT_GAP, MEDIA, PEEK_MS, box, btn, clear, lbl


def latin(kv: int, code: int) -> int:
    """Return the key that a shortcut with Ctrl uses, whatever layout is on.

    On a layout without Latin letters, that is the letter that the first layout with one has on the
    same key. Hebrew has them itself, with Shift.
    """
    kv = Gdk.keyval_to_lower(kv)
    if Gdk.KEY_a <= kv <= Gdk.KEY_z or not code or not Gdk.keyval_to_unicode(kv):
        return kv
    ok, keys, vals = Gdk.Display.get_default().map_keycode(code)
    each = sorted(zip(keys, map(Gdk.keyval_to_lower, vals)), key=lambda x: (x[0].group, x[0].level)) if ok else ()
    return next((v for _k, v in each if Gdk.KEY_a <= v <= Gdk.KEY_z), kv)


def hypr_focus(take: bool = False) -> None:
    """Give this window the keyboard if no window has it, and leave the pointer where it is.

    `take` is for after a dialog of this window's own: Hyprland gives the keyboard to the window before it, so take it from there.

    Hyprland itself has to do it: an inactive window may not ask through Wayland. Nothing happens if
    another workspace is in view by then. A thread asks up to five times within about 0.8 s.
    """
    def ask() -> None:
        with contextlib.suppress(OSError, ValueError, KeyError):
            # The keyboard is lost a moment after the menu closes, later still after a pick in it.
            for wait in (0.03, 0.05, 0.1, 0.2, 0.4):
                time.sleep(wait)
                active, space, clients, warps = hypr.answers(
                    "activewindow", "activeworkspace", "clients", "getoption cursor:no_warps")
                here = any(c.get("pid") == os.getpid() and c["workspace"]["id"] == space["id"] for c in clients)
                if active.get("pid") != os.getpid() and (take or not active.get("address")) and here:
                    hypr.batch("keyword cursor:no_warps 1", f"dispatch focuswindow pid:{os.getpid()}",
                               f"keyword cursor:no_warps {int(warps.get('int', 0))}")
                    return
    threading.Thread(target=ask, daemon=True).start()


class Keys:
    """The keyboard and the foot, mixed into manager.Manager."""

    def fit_keys(self) -> None:
        """Share out the foot's width: ESC and the key that picks always, then the message.

        The other keys come by rank, until one doesn't fit. Without a message, the foot says what
        this window does, in the long form if there is room for all of it.
        """
        if self.win is None:
            return

        def wide(text: str) -> int:
            return self.foot_note.create_pango_layout(text).get_pixel_size()[0]
        nat = lambda wd: wd.measure(Gtk.Orientation.HORIZONTAL, -1)[1]     # noqa: E731
        said = self.note_until >= time.monotonic()
        hints = [h for h, _r, _w in self.key_hints]
        kept = [c for c in self.foot_keys if c not in hints and c.get_visible()]   # UNDO's key and button
        room = self.win_w - 28 - FOOT_GAP - sum(nat(c) for c in kept)
        want = wide(self.foot_note.get_text() if said else self.short_note)
        for h, rank, w in sorted(self.key_hints, key=lambda k: k[1]):
            fits = rank <= 1 or w + want <= room
            h.set_visible(fits)
            room = room - w if fits else 0          # after one that doesn't fit, no lesser one either
        if not said:
            self.foot_note.set_text(self.default_note if wide(self.default_note) <= room else self.short_note)

    def show_keys(self) -> None:
        clear(self.foot_keys)
        if self.undo_until > time.monotonic():      # something was just removed
            k = lbl("CTRL+Z", "wm-key")
            k.set_valign(Gtk.Align.CENTER)
            self.foot_keys.append(k)
            b = btn("UNDO", "wm-btn foot primary", self.undo, "Bring it back (Ctrl+Z)")
            b.set_valign(Gtk.Align.CENTER)
            b.set_focus_on_click(False)
            self.foot_keys.append(b)
        # Each is a key, its word and a rank: a narrow window keeps the lowest ranks (fit_keys).
        if self.bare:
            pairs = ((("CTRL+O", "ADD FILES", 2),) if self.tab != "reels" else ()) + (("HOLD P", "SEE WALLPAPER", 5), ("ESC", "CLOSE", 0))
        elif self.tab == "reels":
            pairs = (("ENTER", "PLAY", 1), ("ALT+↑ ALT+↓", "MOVE ITEM", 2), ("DEL", "REMOVE", 4),
                     ("HOLD P", "SEE WALLPAPER", 5), ("ESC", "CLOSE", 0))
        elif self.tab == "scenes":
            pairs = (("← → ↑ ↓", "PICK", 1), ("R", "ADD TO PLAYLIST", 4), ("HOLD P", "SEE WALLPAPER", 5), ("ESC", "CLOSE", 0))
        else:
            pairs = (("↑ ↓", "PICK", 1), ("TAB", "NEXT PANE", 2), ("R", "ADD TO PLAYLIST", 4), ("HOLD P", "SEE WALLPAPER", 5),
                     ("ESC", "CLOSE", 0))
        self.key_hints = []
        for k, w, rank in pairs:
            hint = box(spacing=0)
            for text, cls in ((k, "wm-key"), (w, "wm-keyword")):
                x = lbl(text, cls)
                x.set_valign(Gtk.Align.CENTER)
                hint.append(x)
            self.foot_keys.append(hint)
            # Measured now, because a hidden one measures 0.
            self.key_hints.append((hint, rank, hint.measure(Gtk.Orientation.HORIZONTAL, -1)[1]))
        self.fit_keys()

    def keys_back(self, button: Gtk.Widget) -> None:
        """After a menu closes, give the keyboard back to where it was, and to the window.

        GTK gives it to the menu's button. With the pointer outside the window, Hyprland gives it to
        no window at all.
        """
        def back() -> bool:
            f, self.menu_from = getattr(self, "menu_from", None), None
            if self.win is None:
                return False
            now = self.win.get_focus()
            if f is None and self.in_text():
                return False                        # a letter went on to the search
            if now is None or now is button or now.is_ancestor(button) or now.get_root() is None:
                if f is not None and f.get_root() is self.win and f.get_mapped():
                    f.grab_focus()
                elif f is not None or now is None or now.get_root() is None:      # that widget was made again meanwhile
                    self.focus_grid()
            if self.win.get_visible():
                hypr_focus()                        # GTK still takes the window for active
            return False
        GLib.idle_add(back)

    def in_text(self) -> bool:
        f = self.win.get_focus() if self.win else None
        while f is not None:
            if isinstance(f, (Gtk.Text, Gtk.Entry)):
                return True
            f = f.get_parent() if not isinstance(f, Gtk.Window) else None
        return False

    def pane(self) -> str:
        """Return the pane with the keyboard: 'grid', 'fx', 'side', 'page' or ''.

        'grid' is the library, 'fx' the effects with their filter, 'side' the settings, and 'page'
        the playlists' lists. '' is the line of tabs, or nowhere.
        """
        f = self.win.get_focus() if self.win else None
        if f is None:
            return "grid" if self.tab != "reels" else "page"
        if f is self.fxcol or f.is_ancestor(self.fxcol):
            return "fx"
        if f is self.side or f.is_ancestor(self.side):
            return "side"
        page = self.stack.get_visible_child()
        if page is not None and (f is page or f.is_ancestor(page)):
            return "grid" if self.tab != "reels" else "page"
        return ""

    def tab_key(self, back: bool) -> bool:
        """Move from pane to pane on Tab: the library, the effects, the settings, the tabs.

        In the settings it stops at each control. Inside the other panes the arrows move.
        Return False to leave the key to GTK.
        """
        where = self.pane()
        if self.tab == "reels" or where in ("", "page"):
            return False                            # GTK's own order: the tabs, the filter, the lists
        if where == "grid":
            if back:
                (self.add_btn if self.add_btn.get_visible() else self.filter).grab_focus()
            elif not self.focus_fx() and not self.side_in():
                self.tab_btns[self.tab][0].grab_focus()
            return True
        if where == "fx":
            if back:
                self.focus_grid()
            elif not self.side_in():
                self.tab_btns[self.tab][0].grab_focus()
            return True
        if self.side.child_focus(Gtk.DirectionType.TAB_BACKWARD if back else Gtk.DirectionType.TAB_FORWARD):
            return True
        if not back:
            self.tab_btns[self.tab][0].grab_focus()
        elif not self.focus_fx():
            self.focus_grid()
        return True

    def on_the_pick(self) -> bool:
        """Return whether the tile or playlist that has the keyboard is the picked one."""
        f = self.win.get_focus()
        if self.tab == "reels":
            return f is self.reel_list or isinstance(f, Gtk.ListBoxRow) and f.get_parent() is self.reel_list and f.rid == self.reel_sel
        return isinstance(f, Gtk.FlowBoxChild) and f.get_child().key == self.selected_key()

    def side_in(self) -> bool:
        """Focus the first control of the settings. Return False if there is none."""
        return bool(self.side.child_focus(Gtk.DirectionType.TAB_FORWARD))

    def key_pressed(self, ctrl_, kv: int, code: int, state) -> bool:
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        letter = latin(kv, code) if ctrl else 0
        # Show where the keyboard is. GTK does it in the window's own key handler, which never sees
        # the keys that this one takes.
        if kv in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down,
                  Gdk.KEY_Home, Gdk.KEY_End):
            self.win.set_focus_visible(True)
        if ctrl and kv in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_KP_Tab):
            self.step_tab(-1 if shift or kv == Gdk.KEY_ISO_Left_Tab else 1)
            return True
        if ctrl and kv in (Gdk.KEY_Page_Down, Gdk.KEY_Page_Up):
            self.step_tab(1 if kv == Gdk.KEY_Page_Down else -1)
            return True
        if letter in (Gdk.KEY_w, Gdk.KEY_q):
            self.win.close()
            return True
        if letter == Gdk.KEY_o:
            self.add_files()
            return True
        if letter == Gdk.KEY_f:
            (self.fx_filter if self.pane() == "fx" else self.filter if self.tab != "reels" else self.reel_new).grab_focus()
            return True
        if letter == Gdk.KEY_z and not shift and not self.in_text():
            self.undo()
            return True
        if kv in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and not ctrl and not alt:
            return self.tab_key(shift or kv == Gdk.KEY_ISO_Left_Tab)
        if kv == Gdk.KEY_Escape:
            if self.rename_back is not None:        # a name is being typed: show the title again
                self.rename_back()
                return True
            if self.fx_filter.get_text() and self.pane() == "fx":
                self.fx_filter.set_text("")
                self.focus_fx()
                return True
            if self.filter.get_text():              # clear the filter first, wherever the focus is
                self.filter.set_text("")
                self.focus_grid()
                return True
            if self.tab == "reels" and self.reel_new.get_text():
                self.reel_new.set_text("")
                self.reel_list.grab_focus()
                return True
            if self.in_text():
                if self.pane() != "fx" or not self.focus_fx():
                    self.focus_grid()
                return True
            self.win.close()
            return True
        if self.in_text():
            return False
        where = self.pane()
        if kv == Gdk.KEY_F2:
            self.rename_start()
            return True
        if kv == Gdk.KEY_Menu or shift and kv == Gdk.KEY_F10:
            return self.menu_for(self.win.get_focus())
        if kv == Gdk.KEY_Delete:
            f = self.win.get_focus()
            if self.tab == "reels" and f is not None and (f is self.items or f.is_ancestor(self.items)):
                row = self.items.get_selected_row()
                if row is not None:
                    self.remove_item(row.idx)
                return True
            if self.tab != "scenes" and where in ("grid", "page") and not self.on_the_pick():
                return True                         # on another tile, + ADD or + NEW: remove nothing
            if where in ("grid", "page"):
                self.remove()
                return True
            return False
        if alt and kv in (Gdk.KEY_Up, Gdk.KEY_Down) and self.tab == "reels":
            row = self.items.get_selected_row()
            if row is not None:
                n = len((self.reel() or {}).get("items", []))
                self.move_item(row.idx, max(0, min(n - 1, row.idx + (-1 if kv == Gdk.KEY_Up else 1))))
            return True
        arrows = (Gdk.KEY_Left, Gdk.KEY_Right, Gdk.KEY_Up, Gdk.KEY_Down, Gdk.KEY_Home, Gdk.KEY_End, Gdk.KEY_Page_Up, Gdk.KEY_Page_Down)
        if kv in arrows and not alt and not ctrl:
            if where == "grid":
                return self.move_sel(kv)
            if where == "fx":
                return self.move_fx(kv)
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and where in ("grid", "page"):
            if self.tab == "reels":
                f = self.win.get_focus()
                if isinstance(f, Gtk.Button):
                    return False
                self.play_reel()
            else:
                self.tile_entered()
            return True
        if kv == Gdk.KEY_space and where == "grid" and self.tab != "reels":
            self.tile_entered()                     # FlowBox's own Space would unselect the tile
            return True
        if kv in (Gdk.KEY_r, Gdk.KEY_R) and not ctrl and not alt and self.tab != "reels" and where in ("grid", "fx") \
                and self.reel_menu is not None and self.edit is not None:      # with nothing picked it's a letter
            self.reel_menu_open(chr(Gdk.keyval_to_unicode(kv)))
            return True
        if kv in (Gdk.KEY_p, Gdk.KEY_P) and not ctrl and not alt and where in ("grid", "fx", "page", ""):
            # Held, P shows the wallpaper through the window. Tapped, it is typed into the filter.
            if not self.peek_timer and not self.peeking:
                self.peek_timer = GLib.timeout_add(250, self._peek)
            return True
        if not ctrl and not alt and where in ("grid", "fx", "page"):
            if ctrl_ is not None and ((Gdk.keyval_name(kv) or "").startswith("dead_") or kv == Gdk.KEY_Multi_key):
                self.type_into_filter("")           # an accent: the field joins it to the next key
                return ctrl_.forward(self.win.get_focus())
            ch = Gdk.keyval_to_unicode(kv)
            if ch and chr(ch).isprintable() and not chr(ch).isspace():
                self.type_into_filter(chr(ch))
                return True
        return False

    def move_sel(self, kv: int) -> bool:
        """Move through the shown tiles by row and column, and pick the one landed on.

        Start from the tile with the keyboard, or else the picked one. The ADD tile only takes the
        focus; Enter opens its file chooser.
        """
        fb = self.grids.get(self.tab)
        kids = self.shown_tiles()
        if not kids:
            return True
        f = self.win.get_focus()
        cur = next((i for i, c in enumerate(kids) if c is f), None)
        if cur is None:
            cur = next((i for i, c in enumerate(kids) if c.get_child().key == self.sel.get(self.tab)), None)

        def bounds(c):
            return c.compute_bounds(fb)[1]
        top = bounds(kids[0])
        cols = 1 if self.tab in MEDIA else max(1, sum(1 for c in kids if round(bounds(c).get_y()) == round(top.get_y())))
        page = cols * max(1, int(self.lists[self.tab].get_vadjustment().get_page_size() // max(1, top.get_height())))
        if cols == 1 and kv == Gdk.KEY_Right:       # a list: right goes to the pane beside it
            return self.tab_key(False)
        if cols == 1 and kv == Gdk.KEY_Left:
            return True
        if cur is None:                             # nothing is picked, and the keyboard is elsewhere
            n = 0
        else:
            n = {Gdk.KEY_Left: cur - 1, Gdk.KEY_Right: cur + 1, Gdk.KEY_Up: cur - cols, Gdk.KEY_Down: cur + cols,
                 Gdk.KEY_Page_Up: cur - page, Gdk.KEY_Page_Down: cur + page, Gdk.KEY_Home: 0, Gdk.KEY_End: len(kids) - 1}[kv]
            n = max(0, min(len(kids) - 1, n))
        kids[n].grab_focus()
        key = kids[n].get_child().key
        if key != "+add" and key != self.sel.get(self.tab):
            self.pick(key)
        return True

    def type_into_filter(self, ch: str) -> None:
        if self.tab == "reels":                     # PLAYLISTS has no filter: typing names a new one
            w = self.reel_new
        else:
            w = self.fx_filter if self.pane() == "fx" else self.filter
        w.grab_focus()
        if ch:
            w.set_text(w.get_text() + ch)
        w.set_position(-1)

    def key_released(self, _c, kv: int, _kc: int, _state) -> None:
        if kv in (Gdk.KEY_p, Gdk.KEY_P):
            if self.peek_timer:
                GLib.source_remove(self.peek_timer)
                self.peek_timer = 0
                if not self.in_text():
                    self.type_into_filter(Gdk.keyval_name(kv) or "p")
            self.peek_over()

    def peek_over(self) -> None:
        """End a peek: P was released, or another window has the keyboard and gets the release."""
        if self.win is None:
            return
        if self.peek_timer:
            GLib.source_remove(self.peek_timer)
            self.peek_timer = 0
        if self.peeking:
            self.peeking = False
            self.fade_to(1.0)

    def _peek(self) -> bool:
        self.peek_timer = 0
        self.peeking = True
        self.fade_to(0.12)
        return False

    def fade_to(self, target: float) -> None:
        """Fade the window to an opacity in PEEK_MS, starting from what it is now."""
        if self.peek_tick:
            self.win.remove_tick_callback(self.peek_tick)
        start, t0 = self.win.get_opacity(), time.monotonic()

        def step(win, _clock) -> bool:
            x = min(1.0, (time.monotonic() - t0) * 1000 / PEEK_MS)
            win.set_opacity(start + (target - start) * (1 - (1 - x) ** 3))
            if x < 1:
                return True
            self.peek_tick = 0
            return False
        self.peek_tick = self.win.add_tick_callback(step)

    def focus_grid(self) -> bool:
        """Give the tiles or the playlists the keyboard. Not while a name is being typed.

        This often runs a moment after what asked for it, and F2 may have come first. The letters
        would then go to the list, as shortcuts.
        """
        if self.win is None or self.rename_back is not None:
            return False
        if self.tab == "reels":
            self.reel_list.grab_focus()
            return False
        kids = self.shown_tiles()
        mine = next((c for c in kids if c.get_child().key == self.sel.get(self.tab)), None)
        if mine is not None:
            mine.grab_focus()
        elif kids:
            kids[0].grab_focus()                    # only focused: Enter or an arrow picks it
        return False
