//! look ridge
//! name "Ridge"
//! about "Rows of peaks, like the plot of a pulsar, highest where the picture is bright."
//! sources feed mesh
//! needs image
//! scale 0.25
//! motion clip
//! cost medium
//! group lines
//! use tone
//! param rows   float 24.0 120.0 64.0 "Rows"
//! param lift   float 0.0 1.0 0.5   "Lift"
//! param ink    enum  accent,fg fg   "Ink"
//! param react  float 0.0 1.0 0.6   "Music"

// Like the plot of a pulsar: `rows` lines, each a row of the picture whose lightness lifts it by up
// to three and a half rows. A line hides those behind it. So a pixel tries five rows, from the
// lowest that could reach it to its own, and belongs to the first that passes over it. The profiles
// have a pass of their own, since they are the same all the way up a column. Music: the spectrum
// lies along every line, and a kick's crest rolls up the rows in 1.6 s.

// The row's height at x. snd: the sound in it, light: the picture's own lightness.
float profile(float x, float k, float rows, out float snd, out float light) {
    vec2 uv = panelUV(vec2(x, (k + 0.5) / rows));
    float l = srcLod(clamp(uv, 0.0, 1.0), srcLodFor(uScreen.y / rows * 0.5)).a;
    light = l;
    float m = music(uP_react);
    float envelope = 1.0 - pow(abs(x * 2.0 - 1.0), 6.0);        // (the lines are pinned at both ends)
    snd = 0.0;
    if (m <= 0.0) return l * envelope;
    float back = k / rows;
    float lv = musicLevel(abs(x - 0.5) * 2.0, uP_react, 0.0);
    float crest = 0.0;
    for (int i = 0; i < 4; i++) {
        vec2 kk = musicKickAt(i, uP_react);
        float at = kk.x / 1.6, d = (back - at) / 0.035;
        crest += kk.y * exp(-d * d) * (1.0 - 0.5 * clamp(at, 0.0, 1.0));
    }
    crest = min(crest, 1.0) * (0.5 + 0.5 * lv / m);              // (the crest takes the spectrum's shape)
    snd = crest;
    return (l * (1.0 - 0.2 * m) + lv * mix(0.5, 0.15, back) + crest * 0.45) * envelope;
}

//! pass profiles widex128 float32
// A texel for each row and column: the row's height there, how much higher it is one pixel on, the
// sound in it, and the picture's lightness.
void main() {
    float k = gl_FragCoord.y - 0.5, rows = floor(uP_rows);
    if (k >= rows) { outColor = vec4(0.0); return; }
    float snd, light, snd1, light1;
    float h = profile(vUV.x, k, rows, snd, light);
    outColor = vec4(h, profile(vUV.x + 1.0 / uScreen.x, k, rows, snd1, light1) - h, snd, light);
}

//! pass show screen
void main() {
    float rows = floor(uP_rows);
    float rowPx = uScreen.y / rows;
    float amp = rowPx * (0.5 + 3.0 * uP_lift);
    float y = gl_FragCoord.y;
    float k0 = floor(y / rowPx);
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    for (int i = 4; i >= 0; i--) {
        float k = k0 - float(i);
        if (k < 0.0) continue;
        vec4 pr = texelFetch(uPass_profiles, ivec2(int(gl_FragCoord.x), int(k)), 0);
        float h = pr.x, snd = pr.z;
        float top = (k + 0.25) * rowPx + h * amp;
        if (y > top + 1.0) continue;                         // this row's profile is under the pixel
        // A line 1 px wide at any slope. The slope comes from the same row's profile one pixel on.
        // dFdx is wrong here: inside this loop, neighbours have stopped at other rows, and it drew
        // ticks over the line.
        float slope = pr.y * amp;
        float d = abs(y - top) / sqrt(1.0 + slope * slope);
        float line = 1.0 - clamp(d - 0.5 * uPx, 0.0, 1.0);
        float near = 1.0 - 0.45 * k / rows;                  // rows fade a little toward the back
        float x = deepen(max(pr.w, 0.5 * h));       // (what only the music lifts stays dim)
        vec3 lc = mix(uN6, tone(0.42 + 0.6 * x), smoothstep(0.015, 0.16, x));
        if (uP_ink > 0.5) lc = mix(lc, uFg, smoothstep(0.02, 0.3, x) * 0.5);
        lc = mix(lc, uHead, clamp(snd * 1.5, 0.0, 1.0));
        // A slope glows under its line and goes dark at its foot, so that a peak is a body.
        float foot = exp(-(top - y) / (0.55 * rowPx));
        vec3 ground = mix(mix(uBg, uBg2, 0.3), uAcc, foot * (0.34 * smoothstep(0.05, 0.7, x) + 0.3 * snd));
        col = mix(ground, lc * near, line);
        break;
    }
    outColor = vec4(finish(col), 1.0);
}
