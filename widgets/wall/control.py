"""The control socket: previews from the manager, a playlist's steps, the status, the bench.

RUN/wall.sock takes and gives one JSON object a line, on the main loop without a thread.
The requests are in docs/develop/messages.md#json-requests.
"""
from __future__ import annotations

import json
import os
import socket
import sys
import time

from gi.repository import GLib

from base import MEDIA, RUN
from common.keep import keep
from common.resident import fd_add_full


class Control:
    """WallApp's control socket."""

    # the control socket ----------------------------------------------------
    # s without a message after which a preview ends: the manager may hang.
    PREVIEW_IDLE = 120.0

    def _control(self) -> None:
        path = RUN / "wall.sock"
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM | socket.SOCK_NONBLOCK | socket.SOCK_CLOEXEC)
            path.unlink(missing_ok=True)            # the PID file says that it's this process's
            old = os.umask(0o077)
            try:
                s.bind(str(path))
            finally:
                os.umask(old)
            s.listen(8)
        except OSError as e:
            print(f"wall: no control socket ({e})", file=sys.stderr, flush=True)
            return
        self.ctl = s
        fd_add_full(GLib.PRIORITY_DEFAULT, s.fileno(), GLib.IOCondition.IN, keep(lambda *_: self._ctl_accept()))
        GLib.timeout_add_seconds(10, keep(self._ctl_idle))

    def _ctl_accept(self) -> bool:
        try:
            conn, _ = self.ctl.accept()
        except OSError:
            return True
        conn.setblocking(False)
        rec = {"buf": b"", "src": 0}
        self.ctl_conns[conn] = rec
        rec["src"] = fd_add_full(GLib.PRIORITY_DEFAULT, conn.fileno(),
                                      GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                                      keep(lambda _fd, _cond, c=conn: self._ctl_read(c)))
        return True

    def _ctl_read(self, conn) -> bool:
        rec = self.ctl_conns.get(conn)
        if rec is None:
            return False
        try:
            chunk = conn.recv(65536)
        except BlockingIOError:
            return True
        except OSError:
            chunk = b""
        if not chunk or len(rec["buf"]) > 1 << 20:
            self._ctl_close(conn)
            return False
        *lines, rec["buf"] = (rec["buf"] + chunk).split(b"\n")
        for line in lines:
            if line.strip():
                try:
                    req = json.loads(line)
                except (ValueError, RecursionError):
                    reply = {"error": "not JSON"}
                else:
                    reply = self._ctl_handle(conn, req) if isinstance(req, dict) else {"error": "not an object"}
                if reply is not None:
                    self._ctl_send(conn, reply)
        return True

    def _ctl_send(self, conn, reply: dict) -> None:
        try:
            conn.send(json.dumps(reply).encode() + b"\n")
        except OSError:
            pass

    def _ctl_close(self, conn) -> None:
        rec = self.ctl_conns.pop(conn, None)
        if rec and rec["src"]:
            GLib.source_remove(rec["src"])
        try:
            conn.close()
        except OSError:
            pass
        if self.preview_conn is conn:            # the manager closed or crashed: end its preview
            self._set_preview(None, None)
        self.bench_replies = [(c, end) for c, end in self.bench_replies if c is not conn]

    def _ctl_idle(self) -> bool:
        if self.preview is not None and time.monotonic() - self.preview_seen > self.PREVIEW_IDLE:
            print("wall: preview ended (no word from it for two minutes)", file=sys.stderr, flush=True)
            self._set_preview(None, None)
        return True

    def _ctl_handle(self, conn, req: dict) -> dict | None:
        if self.preview_conn is conn:
            self.preview_seen = time.monotonic()
        if "preview" in req:
            item = req["preview"]
            if item is not None and not (isinstance(item, dict) and item.get("kind") in ("scene", "feed", "mesh", "reel")):
                return {"error": "a preview is an item: {kind: scene|feed|mesh|reel, ...}, or null"}
            self._set_preview(item, conn)
            return {"ok": True, "scene": self.scene}
        if "reel" in req:
            # The playlist may have been edited: the next item comes from the file as it is now.
            gone = self.scene == "reel" and self._want_reel()
            if self.scene != "reel" or self.reel is None:
                return {"error": "No playlist is playing, so there's nothing to skip."}
            if req["reel"] == "prev" or not gone:
                self.reel.step(1 if req["reel"] != "prev" else -1)
            if self.paused or not self.ticking:     # no frames for a transition to run over
                self.reel.trans = ("cut", 0.0)
            self._reel_moved("switch")
            self._redraw(at_once=True)
            return {"ok": True, "index": self.reel.index, "of": len(self.reel.items)}
        if req.get("status"):
            return self.status()
        if "bench" in req:
            secs = req["bench"].get("secs", 20) if isinstance(req["bench"], dict) else 20
            if type(secs) not in (int, float):
                return {"error": "secs is a number, from 1 to 120"}
            secs = float(max(1, min(120, secs)))
            # Offscreen, the look draws into a texture of its own, and one blit copies it to GTK's
            # framebuffer. Each is timed, which shows where a frame's time goes.
            self.bench_offscreen = bool(isinstance(req["bench"], dict) and req["bench"].get("offscreen"))
            self.prof_until = time.monotonic() + secs
            self.bench_replies.append((conn, self.prof_until))
            GLib.timeout_add(int(secs * 1000) + 200, keep(self._bench_done))
            return None                          # _bench_done sends the answer
        return {"error": f"unknown request {sorted(req)}"}

    def _bench_done(self) -> bool:
        now = time.monotonic()
        due = [(c, end) for c, end in self.bench_replies if end <= now]
        self.bench_replies = [(c, end) for c, end in self.bench_replies if end > now]
        report = {}
        for a in self.areas:
            m = a.gl.media if a.gl else None
            p = m.prof if m is not None and m.prof is not None and self.view() in MEDIA else a.prof
            if p is not None:
                report[a.connector or "screen"] = {**p.report(), "size": list(getattr(a, "vp_seen", ()))}
        for conn, _end in due:
            self._ctl_send(conn, {"bench": report, "status": self.status()})
        if not self.bench_replies:
            self.bench_offscreen = False
        return False

    def status(self) -> dict:
        """Return the answer to {"status"}: what plays, at which rate, and what went wrong.

        `backend` is the video decoder: gst-va, ffmpeg-vaapi or ffmpeg-sw. `by_processor`: the graphics
        have no driver, and the rate is lower for it.
        """
        kind = self.reel.kind() if self.scene == "reel" and self.reel is not None else self.scene
        st = self.media.status() if self.media is not None and kind in MEDIA else {}
        return {"scene": self.scene, "shown": self.view(), "item": self.reel.item() if self.reel else self.item,
                "preview": self.preview is not None, "fps": round(self.fps_seen, 1) if self.ticking else 0.0,
                "backend": st.get("backend", ""),
                "by_processor": self.spare is not None,
                "loading": self._named(st["loading"]) if st.get("loading") else "",
                "title": self.media.title if st else "",
                "look": self.media.look.id if st and self.media.look else "",
                "layers": [m.id for m in (self.media.layers if st else self.media.scene_over.layers)]
                if self.media is not None else [],
                "error": (self.media.error or self.media.scene_error if self.media is not None else "") or "",
                "ready": self.view() not in MEDIA or self.media_ready(),
                "reel": {"id": self.reel.id, "index": self.reel.index, "of": len(self.reel.items),
                         "t": round(self.reel.t, 2)} if self.reel is not None else None}

    def _set_preview(self, item: dict | None, conn) -> None:
        """Show an item now without saving it, or go back to state.json's (None)."""
        if item == self.preview and conn is self.preview_conn:
            return
        self.preview, self.preview_conn = item, (conn if item is not None else None)
        self.preview_seen = time.monotonic()
        self._sig_reload()
