"""palette/gtktheme.py: Yaru's style sheet, as it is read from its bundle and cached."""
from __future__ import annotations

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
gt = dg.gtk_tool()


def fake_yaru() -> None:
    gt.YARU = root / "Yaru-dark"
    for v in (3, 4):
        d = gt.YARU / f"gtk-{v}.0"
        d.mkdir(parents=True, exist_ok=True)
        (d / "gtk.gresource").write_text("x")
    for f in gt.CACHE.glob("*.css"):
        f.unlink()


def program(text: str) -> None:
    f = root / "bin" / "gresource"
    f.unlink(missing_ok=True)
    f.write_text(text)
    f.chmod(0o755)


def test_no_gresource_is_no_theme() -> None:
    """Without gresource (libglib2.0-bin), a mode is rendered without Yaru's parts.

    There is no traceback.
    """
    fake_yaru()
    (root / "bin" / "gresource").unlink(missing_ok=True)
    assert gt.yaru_css(4) is None
    ctx = dg.build_context(dg.load_palette(), "green")
    assert ctx["gtk_panels"] == "" and ctx["primary"] == dg.load_palette()["mode"]["green"]["primary"]


def test_the_cache_is_never_read_half_written() -> None:
    """At the first login after a Yaru update, the bar and the session both want the sheet.

    A reader that finds half of it would write half a theme, and Digitalis-panels keeps its own
    until Yaru changes.
    """
    whole = "a { color: #123456; }\n" * 600
    program(f"#!/bin/sh\nexec /usr/bin/cat {root}/sheet\n")
    (root / "sheet").write_text(whole)
    fake_yaru()
    real, seen = gt.Path.write_text, []

    def slowly(path, text: str) -> int:
        """Half of it, a look at what a reader finds, and then all of it."""
        real(path, text[:len(text) // 2])
        seen.append([f.name for f in gt.CACHE.glob("yaru-dark-4-*.css")])
        return real(path, text)
    gt.Path.write_text = slowly
    try:
        assert gt.yaru_css(4) == whole
    finally:
        gt.Path.write_text = real
    assert seen == [[]], seen                            # written in one go, elsewhere
    assert [f.read_text() == whole for f in gt.CACHE.glob("yaru-dark-4-*.css")] == [True]
    assert [f.name for f in gt.CACHE.iterdir() if f.name.startswith(".")] == []


def test_the_application_sheets_name_only_colours_there_are() -> None:
    """GTK drops a rule with a name nobody defines, and says so nowhere the owner looks."""
    import re
    m = dg.load_palette()["mode"]["orange"]
    gtk3 = {k for k, v in m.items() if isinstance(v, str) and gt.SLOT.fullmatch(v)}
    t = gt.HERE.parent / "templates"
    for text, have in ((gt.gtk3_rules(), gtk3), ((t / "rhythmbox.css").read_text(), gtk3),
                       ((t / "gtk4-vars.css").read_text() + (t / "gtk4-apps.css").read_text(), set(gt.ADW_KEYS))):
        used = set(re.findall(r"@digitalis_(\w+)", text))
        assert used and used <= have, used - have


def test_every_gtk3_rule_is_raised_over_yarus() -> None:
    assert gt.raised("/* a, b { } */\na:hover, b > c {\n  color: red;  top: 0; }") == \
        "*:not(#dgt) a:hover, *:not(#dgt) b > c {color: red; top: 0;}\n"
    # a tooltip is a window: no node is above it for *:not(#dgt) to match
    assert gt.raised("tooltip.background { top: 0; }") == "tooltip:not(#dgt).background {top: 0;}\n"
    # the bar draws itself: of the theme it gets the tray's menus alone
    assert "button" not in gt.gtk3_rules(menus_only=True) and "menuitem" in gt.gtk3_rules(menus_only=True)


def test_the_gtk4_rules_leave_our_own_windows_alone() -> None:
    """The sheet is read by our widgets too, over the sheets they load."""
    import re
    css = re.sub(r"/\*.*?\*/", "", (gt.HERE.parent / "templates" / "gtk4-apps.css").read_text(), flags=re.S)
    for sel in re.findall(r"([^{}]+)\{", css):
        for s in sel.split(","):
            s = s.strip()
            assert s.startswith("window:not(.digitalis) ") or (s.startswith("window.") and "dialog" in s), s


run(dict(globals()))
