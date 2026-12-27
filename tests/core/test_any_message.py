"""Anything sent to the wallpaper's socket and to the volume card's FIFO: each answers or ignores it, and takes the next one.

The right messages are the examples of widgets/common/protocol.py. The wallpaper is the real one without a window. The card
only notes what it would show, so no volume, brightness, layout or screen changes.

    python3 tests/core/test_any_message.py SEED [TIMES]     other messages, or that many times as many
"""
from __future__ import annotations

import json
import os
import random
import socket
import sys
from types import SimpleNamespace

from _any import BITS, BYTES, Check, cut, main, values
from _sandbox import REPO, digitalis, sandbox

home = sandbox()
dg = digitalis()
sys.path[:0] = [str(REPO / "widgets"), str(REPO / "widgets/wall"), str(REPO / "widgets/osd"), str(REPO / "tests/wall")]
import _engine  # noqa: E402
import library  # noqa: E402
import osd  # noqa: E402
from common import protocol  # noqa: E402

dg.RUN.mkdir(parents=True, exist_ok=True)
library.REELS.mkdir(parents=True)
(library.REELS / "night.json").write_text('{"name": "Night", "items": [{"kind": "scene", "scene": "rain"}, {"kind": "scene", "scene": "city"}]}')
REQUESTS = [json.loads(r.example) for r in protocol.REQUESTS["wall.sock"]] + [
    {"preview": {"kind": "feed", "clip": "a", "look": "glyph", "layers": ["rain"], "params": {"glyph": {"density": 1}}}},
    {"preview": {"kind": "reel", "name": "night"}}, {"preview": {"kind": "scene", "scene": "rain", "layers": ["pulse"], "params": {"pulse": {"react": 1}}}}]
WORDS = [f"{w.word} {' '.join(p.split('|')[0] for p in w.args.split())}".replace("PCT MUTED", "40 0").replace("PCT", "40").replace("MUTED", "1").encode()
         for w in protocol.MESSAGES["osd.fifo"]]
app = _engine.app()
app._still = lambda _perf: None             # it asks a display, which there is none of


def requests(R: random.Random) -> list[bytes]:
    """Return lines for the socket: requests with a wrong part, or damaged on the way."""
    return [cut(R, line, BYTES) if R.random() < 0.3 else line for line in
            (json.dumps(values(R, R.choice(REQUESTS)) if R.random() < 0.8 else R.choice(REQUESTS)).encode() for _ in range(R.randint(1, 3)))]


def ask(lines: list[bytes]) -> None:
    ours, theirs = socket.socketpair()
    with ours:
        theirs.setblocking(False)
        app.ctl_conns[theirs] = {"buf": b"", "src": 0}
        ours.settimeout(1)
        try:
            for line in [*lines, b'{"status": true}']:
                ours.sendall(line + b"\n")
                app._ctl_read(theirs)
            app._sig_reload()                                # as a change of the mode does meanwhile
            said = b""
            while b'"scene"' not in said.rpartition(b'"fps"')[0]:
                said += ours.recv(1 << 16)
        finally:
            app._ctl_close(theirs)
    for answer in map(json.loads, said.splitlines()):
        assert isinstance(answer.get("error", ""), str), answer


def words(R: random.Random) -> list[bytes]:
    return [cut(R, R.choice(WORDS), [b.encode() for b in BITS] + BYTES) for _ in range(R.randint(1, 3))]


class Card:
    """The volume card's reading of its FIFO, with nothing behind it."""
    on_line, command = osd.Osd.on_line, osd.Osd.command
    mon, buf, shown, kind, layouts = True, b"", False, "", SimpleNamespace(put=lambda _a: None)

    def __init__(self) -> None:
        self.said: list[tuple] = []

    def show(self, *a, **_k) -> None:
        assert all(isinstance(x, (str, float, int)) for x in a), a
        self.said.append(a)

    def brightness(self, _want: str) -> int:
        return 50

    def display_key(self, _how: str) -> None: ...
    def show_caps(self) -> bool: ...
    def quit(self) -> None: ...


def press(lines: list[bytes]) -> None:
    card, (out, into) = Card(), os.pipe()
    try:
        os.write(into, b"\n".join([*lines, b"vol 40 0", b""]))
        assert card.on_line(out, None), "the FIFO isn't read any more"
    finally:
        os.close(out), os.close(into)
    assert card.said[-1][:2] == ("vol", "40%"), card.said


if __name__ == "__main__":
    sys.exit(main({"wall.sock": Check(requests, ask, 1500, ([json.dumps(r).encode() for r in REQUESTS if "bench" not in r], [b'{"bench": {"secs": {}}}'], [b'{"preview": {"kind": "reel", "name": "\\u0000"}}'],
                                                        [b'{"preview": {"kind": "reel", "name": "\\ud83c"}}'])),
                   "osd.fifo": Check(words, press, 3000, (WORDS,))}))
