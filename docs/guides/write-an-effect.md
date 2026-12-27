# Write a wallpaper, an effect or a layer

Each is one file in GLSL, and the manager finds it by itself. The `//!` lines at its top name it and say which sliders it has.

| You want | Write | Shown with |
|---|---|---|
| Your video or model drawn another way | an effect | `digitalis wall model teapot effect duotone` |
| Something over any wallpaper, such as mist or a frame | [a layer](#a-layer) | `digitalis wall layers mist` |
| A wallpaper that needs no video or model | [a scene](#a-wallpaper-of-its-own) | `digitalis wall snowfall` |

## An effect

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

Open the manager again, select a video or a model, and **Duotone** is among the effects. Or run `digitalis wall model teapot effect duotone`.

Take the colours from the palette (`uBg`, `uFg`, `uAcc`), and it follows every mode. End the last pass with `finish()`, which draws the layers and
dims the picture when it should.

## A layer

A layer says what it puts over the picture and how much of the picture stays. Save this one as `mist.glsl` in the same folder:

```glsl
//! look mist
//! name "Mist"
//! about "Slow mist along the lower edge."
//! role layer
//! sources feed mesh scene
//! param thick float 0.0 1.0 0.6 "Thickness"

//! layer
vec4 layer(vec2 frag) {
    vec2 p = frag / uScreen.y * vec2(2.0, 5.0);
    float wisps = 0.6 * vnoise(p + vec2(uTime * 0.05, 0.0)) + 0.4 * vnoise(p * 2.3 - vec2(uTime * 0.04, 3.0));
    float mist = uP_thick * smoothstep(0.55, 0.0, frag.y / uScreen.y) * smoothstep(0.15, 0.85, wisps);
    return vec4(mix(uBg, uAcc, 0.35) * mist, 1.0 - mist);
}
```

`digitalis wall layers mist` puts it over what is showing, and `digitalis wall layers mist mist.thick=0.9` sets it.

- `layer()` gets the pixel, counted from the lower left. In its answer, `rgb` is the light that it adds and `a` is how much of the picture stays:
  the result is `picture * a + rgb`. `vec4(0.0, 0.0, 0.0, 1.0)` changes nothing, and with `a` at 0 the picture is gone.
- To lay a colour over the picture, multiply it by how much it covers, as `mist` does here. To only add light, leave `a` at 1.
- `//! sources` lists what it goes over. Without `scene`, it isn't offered for scenes, only for videos and models.
- It has no `finish()`: the picture under it does that.

## A wallpaper of its own

With `//! role scene`, the file is a wallpaper by itself. It has a tile under **SCENES** in the manager and in the bar's **DISPLAY** panel, comes up with
`Super+Shift+W`, and can go in a playlist. Save this one as `snowfall.glsl` in the same folder:

```glsl
//! look snowfall
//! name "Snowfall"
//! about "Slow snow at dusk, fine far away and soft up close."
//! role scene
//! cost medium
//! param density float 0.1 1.0 0.5 "Density"
//! param react   float 0.0 1.0 0.3 "Music"

// One sheet of snow, a flake at most in each cell of a grid. z is how near it is, from 0 to 1.
float sheet(vec2 p, float z) {
    float cell = mix(26.0, 170.0, z * z);
    p += vec2(z * 977.0 + 30.0 * z * sin(uTime * 0.13 + z * 40.0), uTime * mix(8.0, 42.0, z));
    p.y += cell * h11(floor(p.x / cell) + z * 57.0);                    // no two columns level
    vec2 id = floor(p / cell), dice = h22(id + z * 131.0);
    vec2 flake = (id + mix(vec2(0.3), vec2(0.7), dice)) * cell;
    float size = mix(0.9, 9.0, z * z) * mix(0.6, 1.0, dice.x), soft = mix(0.8, 7.0, z * z);
    float there = smoothstep(0.0, 0.1, uP_density - h21(id.yx + z * 71.0));
    return there * (1.0 - smoothstep(max(size - soft, 0.0), size + soft, length(p - flake)));
}

//! pass show screen
void main() {
    vec2 uv = gl_FragCoord.xy / uScreen, p = gl_FragCoord.xy / uPx;
    float glow = pow(1.0 - uv.y, 3.0) * exp(-3.0 * (uv.x - 0.5) * (uv.x - 0.5));
    vec3 colour = mix(mix(uBg, uBg2, 1.0 - uv.y), uAcc, glow * (0.13 + 0.12 * musicLevel(0.1, uP_react, 0.0)));
    for (int i = 0; i < 7; i++) {
        float z = float(i) / 6.0;
        float light = mix(0.35, 0.8, smoothstep(0.0, 0.5, z)) * mix(1.0, 0.3, smoothstep(0.5, 1.0, z));
        colour = mix(colour, mix(uAcc, uFg, 0.2 + 0.6 * z), uShow * light * sheet(p, z));
    }
    outColor = vec4(finish(colour), 1.0);
}
```

`digitalis wall snowfall` shows it, and `digitalis wall snowfall density=0.8` sets it. The settings stay when you go to another scene and back.

- It has no video or model to read, so it takes no `sources`, `needs` or `history`.
- Move things by `uTime`, in seconds, and lengths by `uPx`, so that it's the same on every screen. After about four and a half hours, `uTime` starts again. `uShow` goes to 0
  around that moment: multiply what moves by it.
- For a speed with a slider, read `uR_speed`: the seconds times the slider `speed`, added up as it's moved. With `uTime * uP_speed`, everything would
  jump while it's dragged.
- For something that comes now and then, cut the time into slots of a few seconds, give each slot a number with `h11`, and let the slider say how many
  of them count.
- The layers go over it as over the built-in scenes.
- The ID can't be a word that `digitalis wall` has already, such as `rain` or `list`.

## When it doesn't work

`digitalis wall check` compiles every file of yours and names the file, the line and the mistake. `digitalis wall list`, the manager and
`digitalis doctor` say it too. The wallpaper stays up meanwhile: Rain · Spectrum stands in for a scene that can't be drawn.

After a change to a file that is showing, `digitalis wall restart` shows it. To look without changing your wallpaper, run this in a checkout of
Digitalis: `tools/dev shot scene:snowfall --own --time 30`.

## The lines at the top

| Line | Says |
|---|---|
| `//! look` | Its ID. The ID of a built-in effect replaces that one, for videos and models alike |
| `//! name`, `//! about` | What the manager calls it, and what it says about it |
| `//! role` | `layer` or `scene`. Without it, the file is an effect |
| `//! sources` | `feed` for videos, `mesh` for models, or both. For a layer also `scene` |
| `//! param` | A slider: type, range, default, label, and a unit if it has one, as in `"Angle" °`. The code reads it as `uP_NAME` |
| `//! pass` | A step of the drawing and where it goes. The last one goes to `screen` |
| `//! layer` | That the rest of the file is the layer's `layer()` |
| `//! slot` | A layer's place from back to front |
| `//! cost` | What a frame takes the GPU: `light` is under 1 ms, `medium` under 3 ms and `heavy` more |

The cost is for 1920 × 1080 on an integrated GPU of 2024. For a layer, it's what the layer adds. `digitalis wall bench snowfall` measures it and names the class.

The notes at the top of [`lookmeta.py`](../../widgets/wall/lookmeta.py) have every option. The [built-in ones](../../widgets/wall/looks/) are written
the same way, and [`uniforms.glsl`](../../widgets/wall/looks/lib/uniforms.glsl) lists what an effect can read, the music included.

[All pages](../README.md)
