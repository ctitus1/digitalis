"""What the keys type on the user's keyboard layout, for the shortcuts that name one.

Hyprland finds a bind like `SUPER, slash` only if a key types / without Shift or AltGr. On a German
keyboard none does, so binds.conf has a second key for these, and only that one is worth showing.
"""
from __future__ import annotations

import ctypes
from functools import lru_cache

from . import hypr

LEFT_OF_1 = 49
DEAD = {"dead_circumflex": "^", "dead_grave": "`", "dead_acute": "´", "dead_tilde": "~", "dead_diaeresis": "¨", "dead_abovering": "°", "dead_caron": "ˇ"}


def now(timeout: float = 0.3) -> tuple[str, str, str]:
    """Ask Hyprland for the (layout, variant, options) in use. All are "" if it doesn't say: that is US."""
    there = hypr.get("devices", timeout)
    boards = there.get("keyboards", []) if isinstance(there, dict) else []
    b = next((b for b in boards if b.get("main")), boards[0] if boards else {})
    return b.get("layout", ""), b.get("variant", ""), b.get("options", "")


@lru_cache(maxsize=4)
def typed(names: tuple[str, str, str]) -> dict[int, str]:
    """Return what each key types on its own, {keycode: character}. {} without libxkbcommon or for an unknown layout."""
    try:
        x = ctypes.CDLL("libxkbcommon.so.0")
    except OSError:
        return {}
    ptr, u32 = ctypes.c_void_p, ctypes.c_uint32
    x.xkb_context_new.restype = x.xkb_keymap_new_from_names.restype = ptr
    x.xkb_keymap_new_from_names.argtypes = [ptr, ptr, ctypes.c_int]
    x.xkb_keymap_key_get_syms_by_level.argtypes = [ptr, u32, u32, u32, ctypes.POINTER(ctypes.POINTER(u32))]
    x.xkb_keymap_unref.argtypes = x.xkb_context_unref.argtypes = [ptr]
    layout, variant, options = (n.encode() for n in names)
    context = x.xkb_context_new(0)
    keymap = context and x.xkb_keymap_new_from_names(context, (ctypes.c_char_p * 5)(b"evdev", b"pc105", layout or b"us", variant, options), 0)
    out: dict[int, str] = {}
    if keymap:
        for code in range(9, 128):
            syms = ctypes.POINTER(u32)()
            if x.xkb_keymap_key_get_syms_by_level(keymap, code, 0, 0, ctypes.byref(syms)) > 0:
                name = ctypes.create_string_buffer(64)
                x.xkb_keysym_get_name(syms[0], name, 64)
                char = chr(x.xkb_keysym_to_utf32(syms[0]))
                if not name.value.startswith(b"KP_"):            # the keypad's / is another key to Hyprland
                    out[code] = DEAD.get(name.value.decode(), char if char.isprintable() else "")
        x.xkb_keymap_unref(keymap)
    if context:
        x.xkb_context_unref(context)
    return out


def fit(there: list[dict], names: tuple[str, str, str]) -> list[dict]:
    """Return the entries of `hyprctl -j binds` as this keyboard has them.

    A key that it can't type without Shift is left out, if another does the same. The one left of 1
    gets its character.
    """
    from .binds import name             # late: binds asks this module
    keys = typed(names)
    if not keys:
        return there
    own = set(keys.values())

    def works(b: dict) -> bool:
        text = name(b["key"]).text if b.get("key") else ""
        return len(text) != 1 or text.isalpha() or text in own
    does = lambda b: (b.get("dispatcher"), b.get("arg"), b.get("description"), b.get("submap"))
    reached = {does(b) for b in there if works(b)}
    out = [b for b in there if works(b) or does(b) not in reached]
    mark = keys.get(LEFT_OF_1, "")
    return [{**b, "key": mark} if mark not in ("", "`") and not b.get("key") and b.get("keycode") == LEFT_OF_1 else b for b in out]
