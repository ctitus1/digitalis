"""The indicator and all that takes the keyboard start without a free inotify instance.

The user's programs can take all of them (128 a user by default), and GIO then has no file monitor.
A filter on this process's system calls returns the kernel's real error, on an off-screen display.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import io
import json
import platform
import struct
import sys

import _rig
from _rig import check, spin

CALLS = {"x86_64": (253, 294), "aarch64": (26,)}.get(platform.machine())      # inotify_init, inotify_init1


def no_inotify() -> None:
    n = len(CALLS)
    prog = [(0x20, 0, 0, 0)]                                                   # the call's number
    prog += [(0x15, n - i, 0, nr) for i, nr in enumerate(CALLS)]               # one of them: to the last line
    prog += [(0x06, 0, 0, 0x7FFF0000), (0x06, 0, 0, 0x00050000 | errno.EMFILE)]    # allowed; or this error
    code = ctypes.create_string_buffer(b"".join(struct.pack("HBBI", *x) for x in prog))
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
    fprog = ctypes.create_string_buffer(struct.pack("HxxxxxxP", len(prog), ctypes.addressof(code)))
    assert libc.prctl(38, 1, None, 0, 0) == 0 and libc.prctl(22, 2, ctypes.addressof(fprog), 0, 0) == 0
    assert libc.inotify_init1(0) == -1 and ctypes.get_errno() == errno.EMFILE


tmp = _rig.sandbox()
if CALLS is None or not _rig.display():
    sys.exit(0)
sys.path.insert(0, str(_rig.REPO / "widgets" / "osd"))
import osd  # noqa: E402

no_inotify()
osd.LayerShell = None
osd.Osd.warm_up = lambda self: False
said = io.StringIO()
with contextlib.redirect_stderr(said):
    app = osd.Osd()
    app.register(None)
    app.activate()
check("the indicator is there without a watch, and says so", app.mon is None and "can't watch the palette" in said.getvalue())
colours = {"ui": "Sans", "display": "Sans", "mono": "Mono"}
osd.PALETTE.parent.mkdir(parents=True, exist_ok=True)
osd.PALETTE.write_text(json.dumps({"mode": "x", "fonts": colours, "modes": {"x": {"accent": "#123456"}}}))
osd.os.write(app.fd, b"vol 40 0\n")
spin(2, lambda: "#123456" in (app.css_text or ""))
check("a press shows it, in the colours of now", app.win.get_visible() and "#123456" in app.css_text)

from common import modal  # noqa: E402

said = io.StringIO()
with contextlib.redirect_stderr(said):
    modal._watch_holders()
    modal._watch_holders()
check("what takes the keyboard opens, and says it once", said.getvalue().count("can't watch") == 1)
sys.exit(_rig.done())
