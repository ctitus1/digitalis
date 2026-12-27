"""The cursor themes of palette/cursor.py, in a folder of their own.

Skipped without Bibata. Every name that an app can ask for gives the picture of its shape. The
folder for Hyprland (for_hyprland) has every shape that it asks for, with the whole theme's picture,
and inherits nothing.
"""
from __future__ import annotations

import importlib.util
import os
import struct
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# names that mean the same shape: CSS, X11's cursor font, Qt's and GTK's own, and the hashes of the
# bitmaps old toolkits drew (the names libXcursor derives for them). The first of each row is
# Bibata's picture
SHAPES = """
left_ptr default arrow top_left_arrow
left_ptr_watch progress half-busy 00000000000000020006000e7e9ffc3f 08e8e1c95fe2fc01f976f1e063a24ccd 3ecb610c1bf2410f44200f48c40d3599
wait watch clock
hand2 pointer pointing_hand hand 9d800788f1b08800ae810202380a0822 e29285e634086352946a0e7090d73106
hand1 grab openhand
grabbing closedhand dnd-move fcf21c00b30f7e3f83fe0dfd12e71cff
move all-scroll fleur size_all all-resize 4498f0e0c1937ffe01fd06f973665830 9081237383d90e509aa00f00170e968f
xterm text ibeam
vertical-text
crosshair
plus cell
question_arrow help whats_this left_ptr_help 5c6cd98b3f3ebcb1f9c7f1c204630408 d9ce0ab605698f320427677b458ad60b
context-menu
copy 1081e37283d90000800003c07f3ef6bf 6407b0e94181790501fd1e167b474872 b66166c04f8c3109214a4fbd64a50fc8
link 3085a0e285430894940527032f8b26df 640fb0e74195791501fd1ed57b41487f a2a266d0498c3104214a47bd64ab0fc8
dnd-link alias
crossed_circle not-allowed 03b6e0fcb3499374a867c041f52298f0
dnd_no_drop no-drop dnd-no-drop
zoom-in
zoom-out
top_side n-resize
bottom_side s-resize
left_side w-resize
right_side e-resize
top_left_corner nw-resize
top_right_corner ne-resize
bottom_left_corner sw-resize
bottom_right_corner se-resize
sb_h_double_arrow ew-resize col-resize h_double_arrow size_hor size-hor split_h 028006030e0e7ebffc7f7070c0600140 14fef782d02440884392942c11205230
sb_v_double_arrow ns-resize row-resize v_double_arrow double_arrow size_ver size-ver split_v 00008160000006810000408080010102 2870a09082c103050810ffdffffe0204
fd_double_arrow nesw-resize size_bdiag size-bdiag fcf1c3c7cd4491d801f1e1c78f100000
bd_double_arrow nwse-resize size_fdiag size-fdiag sizing c7088f0f3e6c8088236ef8e1e3e70000
sb_up_arrow up-arrow up_arrow based_arrow_up
sb_down_arrow down-arrow based_arrow_down
"""


def main() -> None:
    with tempfile.TemporaryDirectory() as d:
        os.environ["DIGITALIS_CURSOR_DIR"] = d
        spec = importlib.util.spec_from_file_location("digitalis_cursor", REPO / "palette" / "cursor.py")
        cur = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cur)
        if not cur.available():
            print("skipped: no Bibata")
            return
        name = cur.build("#2b2827", "#f17b00", "#7a3e00", "#ffd0a8")
        seen: dict[bytes, str] = {}
        for row in SHAPES.split("\n")[1:-1]:
            shape, *names = row.split()
            picture = Path(d, name, "cursors", shape).read_bytes()
            assert picture not in seen, f"{shape} looks the same as {seen[picture]}"
            seen[picture] = shape
            for n in names:
                assert Path(d, name, "cursors", n).read_bytes() == picture, f"{n} isn't {shape}"
        # A larger pointer needs Bibata's large pictures. Nobody else pays for them.
        folder = d
        sizes = lambda theme: {struct.unpack_from("<I", d, 20 + 12 * i)[0] for d in [Path(folder, theme, "cursors/left_ptr").read_bytes()]
                               for i in range(struct.unpack_from("<I", d, 12)[0])}
        large = cur.build("#2b2827", "#f17b00", "#7a3e00", "#ffd0a8", True)
        assert large == name + "-large" and max(sizes(name)) == 64 and max(sizes(large)) == 96, (large, sizes(name), sizes(large))
        assert [max(sizes(cur.build_live("#2b2827", "#f17b00", "#7a3e00", "#ffd0a8", wide))) for wide in (False, True, True)] == [64, 96, 96]
        given = cur.for_hyprland(name)
        assert given == f"{name}/hyprland", given
        theme, whole = Path(d, given), Path(d, name, "cursors")
        assert [p.name for p in theme.iterdir()] == ["cursors"], "an index.theme there would inherit Bibata again"
        have = {p.name for p in (theme / "cursors").iterdir()}
        assert have == set(cur.HYPR_NAMES), set(cur.HYPR_NAMES) ^ have
        for n in have:
            assert (theme / "cursors" / n).read_bytes() == (whole / n).read_bytes(), n
        assert cur.for_hyprland(name) == given and not list(Path(d, name).glob(".hyprland.*"))

        # no room for it: the whole theme, as before
        other = cur.build("#262a28", "#76b900", "#355400", "#d2f59a")
        Path(d, other, "hyprland").write_text("in the way")
        assert cur.for_hyprland(other) == other
        assert not list(Path(d, other).glob(".hyprland.*"))


if __name__ == "__main__":
    main()
    print("ok")
    sys.exit(0)
