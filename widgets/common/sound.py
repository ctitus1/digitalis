"""Tells when a program starts to play, on any output, by listening to the sound server.

    sound.follow(started)          started() on another thread, each time

This wakes a cava that sleeps through silence. It uses libpulse's subscription, which PipeWire
answers too. It opens no stream, so nothing is recorded, no card stays awake and no mixer shows it.
"""
from __future__ import annotations

import ctypes
import threading
import time

READY, FAILED = 4, 5                    # pa_context_state (6: terminated)
NOAUTOSPAWN = 1                         # pa_context_flags
SINK_INPUT, REMOVED = 0x0004, 0x20      # subscription mask; event type, its kind is in 0x30
_SAID = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32, ctypes.c_void_p)


def follow(started) -> threading.Thread | None:
    """Call started() when a stream to the speakers appears or changes, as at the end of a pause.

    Without libpulse this returns None and never calls. If the server ends, it tries again after
    2 s, and less often up to every 60 s.
    """
    try:
        pa = ctypes.CDLL("libpulse.so.0")
        for fn, res, *args in (("pa_mainloop_new", ctypes.c_void_p), ("pa_mainloop_free", None, ctypes.c_void_p),
                               ("pa_mainloop_get_api", ctypes.c_void_p, ctypes.c_void_p),
                               ("pa_mainloop_iterate", ctypes.c_int, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p),
                               ("pa_context_new", ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p),
                               ("pa_context_connect", ctypes.c_int, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p),
                               ("pa_context_get_state", ctypes.c_int, ctypes.c_void_p),
                               ("pa_context_set_subscribe_callback", None, ctypes.c_void_p, _SAID, ctypes.c_void_p),
                               ("pa_context_subscribe", ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p),
                               ("pa_operation_unref", None, ctypes.c_void_p),
                               ("pa_context_disconnect", None, ctypes.c_void_p), ("pa_context_unref", None, ctypes.c_void_p)):
            getattr(pa, fn).restype, getattr(pa, fn).argtypes = res, args
    except (OSError, AttributeError):
        return None
    said = _SAID(lambda _c, kind, _i, _d: started() if kind & 0x30 != REMOVED else None)

    def run() -> None:
        pause = 2.0
        while True:
            pause = 2.0 if _listen(pa, said) else min(60.0, pause * 2)
            time.sleep(pause)
    t = threading.Thread(target=run, daemon=True, name="sound")
    t.start()
    return t


def _listen(pa, said) -> bool:
    """Keep one connection until the server ends it. Return whether it ever worked."""
    loop, up = pa.pa_mainloop_new(), False
    ctx = pa.pa_context_new(pa.pa_mainloop_get_api(loop), b"digitalis")
    try:
        if pa.pa_context_connect(ctx, None, NOAUTOSPAWN, None) < 0:
            return False
        while pa.pa_mainloop_iterate(loop, 1, None) >= 0:
            state = pa.pa_context_get_state(ctx)
            if state >= FAILED:
                break
            if state == READY and not up:
                up = True
                pa.pa_context_set_subscribe_callback(ctx, said, None)
                op = pa.pa_context_subscribe(ctx, SINK_INPUT, None, None)
                if op:
                    pa.pa_operation_unref(op)
        return up
    finally:
        pa.pa_context_disconnect(ctx)
        pa.pa_context_unref(ctx)
        pa.pa_mainloop_free(loop)
