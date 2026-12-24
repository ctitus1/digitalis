"""The icon theme: folders, the network globe and the dialogs' icons in the mode's colours."""
from __future__ import annotations

import os
import xml.dom.minidom

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()


def test_theme() -> None:
    from digitalis import looks
    ic, pb = looks.icons_tool(), looks.palette_builder()
    if not ic.available():
        return
    mode = pb.custom_mode("x", 40)
    name = ic.build(ic.nearest(mode["primary"], pb))
    d = ic.ICONS / name
    assert d.is_relative_to(root), d
    index = (d / "index.theme").read_text()
    listed = [x for k in ("Directories", "ScaledDirectories") for x in index.split(f"\n{k}=")[1].split("\n")[0].split(",")]
    assert "scalable/status" in listed and all(f"[{x}]" in index and (d / x).is_dir() for x in listed), index
    seen = {}
    for state in ic.STATES:
        for f in (f"dialog-{state}", *ic.ALIASES[state]):
            svg = xml.dom.minidom.parse(str(d / "scalable/status" / f"{f}.svg"))
        seen[state] = svg.getElementsByTagName("path")[0].getAttribute("fill")
    assert seen["question"] == seen["information"] and len(set(seen.values())) == 3, seen
    globe = (d / "48x48/places/network-workgroup.svg").read_text()
    folder = (d / "48x48/places/folder.svg").read_text()
    assert ic.HEX.search(globe)[0] in folder, "the globe isn't the folders' colour"
    assert not [f for f in d.rglob("*") if f.is_symlink() and not f.exists()]
    assert os.readlink(d / "scalable/status/gtk-dialog-info.svg") == "dialog-information.svg"


run(dict(globals()))
