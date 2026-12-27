"""Rendering: the filters, and every template of the manifest in every mode."""
from __future__ import annotations

import contextlib
import io
import json
import re
import shutil
import subprocess
import tomllib

from _sandbox import digitalis, run, sandbox

root = sandbox()
dg = digitalis()
CTX = {"primary": "#fe5000", "bg": "#000000", "n": "7"}


def fails(text: str) -> str:
    try:
        dg.render(text, CTX, "x.conf")
    except dg.Fail as e:
        return str(e)
    raise AssertionError(f"rendered: {text}")


def test_filters() -> None:
    for text, want in (("{{primary}}", "#fe5000"), ("{{ primary | hex }}", "fe5000"), ("{{primary|rgb}}", "254, 80, 0"),
                       ("{{primary|hypra(0.5)}}", "rgba(fe500080)"), ("{{primary|rgba(0.25)}}", "rgba(254, 80, 0, 0.25)"),
                       ("{{primary|mix(bg,0.5)}}", "#7f2800"), ("{{primary|mix(#ffffff,1)|upper}}", "#FFFFFF"),
                       ("{{primary|ansi}}", "254;80;0"), ("{{primary|gl}}", "0.9961, 0.3137, 0.0000"), ("a {b} c", "a {b} c")):
        assert dg.render(text, CTX) == want, (text, dg.render(text, CTX))


def test_mistakes_name_their_template() -> None:
    for text in ("{{nope}}", "{{primary|nope}}", "{{n|rgb}}", "{{a b}}", "{{primary|rgba(1,2,3)|vec3}}"):
        assert "x.conf" in fails(text), text


def test_every_template_in_every_mode() -> None:
    with contextlib.redirect_stdout(io.StringIO()):
        dg.save_themes({"hue": 137, "rainbow": 222, "saved": {"mine": {"hue": 301}}})
        manifest = tomllib.loads((dg.TEMPLATES / "manifest.toml").read_text())["t"]
        for mode in (*dg.BUILTIN_MODES, "mine", "custom"):
            dg.render_all(mode, apply=False)
            for item in manifest:
                text = dg.expand(item["out"]).read_text()
                assert "{{" not in text or "DIGITALIS" not in text.split("{{")[0][:400] or not re.search(r"\{\{\s*[a-z_.]+", text), item["out"]
            pal = json.loads((dg.CURRENT / "palette.json").read_text())
            assert pal["mode"] == mode and set(pal["modes"]) == {*dg.BUILTIN_MODES, "mine", "custom"}
            assert pal["modes"][mode]["primary"].lstrip("#") in (dg.CURRENT / "hyprland.conf").read_text()
        for f in ("gpu", "display", "input", "fx", "perf", "gaps", "env", "plugins"):
            assert (dg.CURRENT / f"{f}.conf").exists(), f
    assert not list(root.rglob("*.dgtmp"))


def test_editor_schemes() -> None:
    """Each built-in mode has one that names itself, and the accent by which the GTK 4 table finds the mode."""
    with contextlib.redirect_stdout(io.StringIO()):
        dg.render_all("custom", apply=False)
    folder = dg.expand("~/.local/share/gtksourceview-5/styles")
    for mode in dg.BUILTIN_MODES[:-1]:
        text = (folder / f"digitalis-{mode}.xml").read_text()
        assert f'id="digitalis-{mode}"' in text and dg.gtk_tool().ADW_ACCENTS[mode] in text, mode
        assert dg.load_palette()["mode"][mode]["primary_text"] in text
    assert 'id="digitalis"' in (folder / "digitalis.xml").read_text() and dg.editor_scheme("custom") == dg.editor_scheme("mine") == "digitalis"
    # a template of the user's own, from before a mode had its own scheme, and one that another file is made from
    dg.OWN.mkdir(parents=True, exist_ok=True)
    (dg.OWN / "sourceview.xml").write_text('<!-- DIGITALIS --><style-scheme name="Mine" id="digitalis"><color value="{{bg}}"/></style-scheme>')
    dg.OWN_MANIFEST.write_text('[[t]]\nsrc = "sourceview.xml"\nout = "~/elsewhere/my.xml"\n')
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            dg.render_all("green", apply=False)
        assert 'name="Mine" id="digitalis-green"' in (folder / "digitalis-green.xml").read_text()
        assert [f.name for f in dg.expand("~/elsewhere").iterdir()] == ["my.xml"]
    finally:
        shutil.rmtree(dg.OWN)


def test_one_folder_that_cannot_be_written() -> None:
    """A sudo run left an app's folder to root.

    It is named and skipped, once, and the rest is written.
    """
    theme, env = dg.HOME / ".claude/themes/digitalis.json", dg.CURRENT / "env.conf"
    said = []
    for held in (None, []):                             # a switch writes that one last, with what else is watched
        theme.parent.mkdir(parents=True, exist_ok=True)
        theme.write_text("{}")
        env.unlink(missing_ok=True)
        theme.parent.chmod(0o555)
        try:
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as out:
                dg.render_all("green", apply=False, held=held)
                dg.write_held(held or [])
        finally:
            theme.parent.chmod(0o755)
        said.append(out.getvalue())
        assert theme.read_text() == "{}" and env.exists()
    assert str(theme) in said[0] and not said[1], said
    dg.CURRENT.chmod(0o555)                             # the desktop's own: no half of it in silence
    try:
        dg.write_out(dg.CURRENT / "x", "x")
        raise AssertionError("passed over")
    except PermissionError:
        pass
    finally:
        dg.CURRENT.chmod(0o755)


def test_a_broken_template_writes_nothing() -> None:
    before = {p: p.read_text() for p in dg.CURRENT.glob("*.css")}
    real = dg.TEMPLATES
    bad = root / "templates"
    import shutil
    shutil.copytree(real, bad)
    (bad / "wall-manager.css").write_text("/* DIGITALIS */ {{no_such_colour}}")
    dg.TEMPLATES = bad
    try:
        dg.render_all("green", apply=False)
        raise AssertionError("it rendered")
    except dg.Fail as e:
        assert "wall-manager.css" in str(e) and "no_such_colour" in str(e)
    finally:
        dg.TEMPLATES = real
    assert before == {p: p.read_text() for p in dg.CURRENT.glob("*.css")}


def test_colour_keywords() -> None:
    """The colours sent to a running Hyprland are the rendered files' own."""
    ctx = dg.build_context(dg.load_palette(), "green")
    kws = dg.hypr_colour_keywords(ctx)
    assert any(k.startswith("keyword general:col.active_border ") for k in kws) and not any("{{" in k for k in kws)
    assert dg.perf_keywords(kws, ctx) == kws
    with dg.state_change() as st:
        st["perf"] = True
    perf = [k for k in dg.perf_keywords(kws, ctx) if "col.active_border" in k and "general:" in k]
    assert perf == [f"keyword general:col.active_border {dg.perf_border(ctx)}"]


def test_a_hue_builds_only_its_own_colours() -> None:
    """Each step of a hue reads the palette twice, but parses only files that have changed.

    It doesn't build the saved modes' colours again either. A caller that changes its copy changes
    nothing else.
    """
    pb = dg.palette_builder()
    with dg.theme_lock():
        dg.save_themes({**dg.load_themes(), "saved": {"rose": {"hue": 350}}})
    first = dg.load_palette()
    first["mode"]["green"] = first["mode"]["rose"]["primary"] = None
    built, real = [], pb.build_mode
    pb.build_mode = lambda name, m: built.append(name) or real(name, m)
    try:
        with dg.theme_lock():
            dg.save_themes({**dg.load_themes(), "rainbow": 123})
        again = dg.load_palette()
        assert again["mode"]["green"] and again["mode"]["rose"]["primary"] and again["mode"]["rainbow"]["hue"] == 123
        dg.load_palette()
        assert set(built) == {"rainbow"}, built
    finally:
        pb.build_mode = real


def test_a_palette_written_again_is_read_again() -> None:
    from digitalis import palette
    f = dg.CURRENT / "some.toml"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("a = 1\n")
    assert palette.read_toml(f) == {"a": 1} and palette.read_toml(f) is palette.read_toml(f)
    f.write_text("a = 22\n")
    assert palette.read_toml(f) == {"a": 22}


def test_the_first_layout_has_latin_letters() -> None:
    """Hyprland finds a shortcut by the first layout: with a Russian one there, Super+T was dead."""
    from digitalis.render import latin_first
    for given, want in ((("us,ru", ""), ("us,ru", "", 0)), (("ru", ""), ("us,ru", "", 1)), (("ru,de", ",nodeadkeys"), ("de,ru", "nodeadkeys,", 1)),
                        (("il,gr,ru,ara,us", ""), ("us,il,gr,ru", "", 1)), (("us", "dvorak"), ("us", "dvorak", 0))):
        assert latin_first(*given) == want, (given, latin_first(*given))


def test_gnomes_settings_of_the_pointer() -> None:
    """Only what was changed there comes along, or everybody's typing would get GNOME's defaults."""
    from digitalis import render
    base = "org.gnome.desktop.peripherals"
    said = f"{base}.mouse left-handed true\n{base}.touchpad natural-scroll true\n{base}.keyboard repeat-interval uint32 20\n{base}.keyboard delay uint32 500\n"
    real, render.sh = render.sh, lambda *_a, **_k: subprocess.CompletedProcess([], 0, said)
    try:
        assert render.own_peripherals() == ["input:left_handed = true", "input:repeat_rate = 50"]
    finally:
        render.sh = real


def test_a_disabled_button_is_never_lit() -> None:
    """.on, .primary and :disabled weigh the same in CSS, so the last one wins. APPLY in Screens looked ready with nothing to apply."""
    css = (dg.REPO / "templates/cards.css").read_text()
    assert css.index("button.wm-btn:disabled {") > css.index("button.wm-btn.primary {")


run(dict(globals()))
