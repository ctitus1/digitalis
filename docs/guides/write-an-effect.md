# Write a wallpaper effect

An effect is one file in GLSL, and the manager finds it by itself. The `//!` lines at its top name it and say which sliders it has.

Save this one as `~/.config/digitalis/wall/looks/duotone.glsl`:

```glsl
//! look duotone
//! name "Duotone"
//! about "Two tones, with a flash on each kick."
//! sources feed mesh
//! param contrast float 0.5 2.0 1.2 "Contrast"
//! param react    float 0.0 1.0 0.5 "Music"

//! pass show screen
void main() {
    float light = pow(src(panelUV(vUV)).a, uP_contrast);
    vec3 colour = mix(uBg, uAcc, light + 0.3 * light * musicKick(uP_react));
    outColor = vec4(finish(colour), 1.0);
}
```

Open the manager again, select a video or a model, and **Duotone** is among the effects. Or run `digitalis wall model teapot effect duotone`. After a
change to the file, `digitalis wall restart` shows it. If it isn't there, `digitalis wall list effects` says *broken* beside its ID, and why.

| Line | Says |
|---|---|
| `//! look` | Its ID. The ID of a built-in effect replaces that one, for videos and models alike |
| `//! name`, `//! about` | What the manager calls it, and what it says about it |
| `//! sources` | `feed` for videos, `mesh` for models, or both |
| `//! param` | A slider: type, range, default, label. The code reads it as `uP_NAME` |
| `//! pass` | A step of the drawing and where it goes. The last one goes to `screen` |
| `//! role layer`, `//! slot` | That it's a layer, and its place from back to front |

Take the colours from the palette (`uBg`, `uFg`, `uAcc`), and it follows every mode. End the last pass with `finish()`, which draws the layers and
dims the picture when it should.

The notes at the top of [`lookmeta.py`](../../widgets/wall/lookmeta.py) have every option. The [built-in ones](../../widgets/wall/looks/) are written
the same way, and [`uniforms.glsl`](../../widgets/wall/looks/lib/uniforms.glsl) lists what an effect can read, the music included.

[All pages](../README.md)
