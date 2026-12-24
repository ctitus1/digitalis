//! look scanlines
//! name "Scanlines"
//! about "The dark lines of an old monitor, with a bar of light rolling down now and then."
//! role layer
//! sources feed mesh scene
//! slot 80
//! motion always
//! cost light
//! param strength float 0.0 1.0 0.45 "Darkness"
//! param pitch    float 2.0 8.0 3.0  "Line spacing"
//! param roll     float 0.0 1.0 0.5  "Rolling bar"
//! param react    float 0.0 1.0 0.3  "Music"

// A monitor's raster: a dark line every `pitch` logical px, with a cosine profile that doesn't
// alias at fractional scales. A wide soft bar of light rolls down in eight seconds. Music: the
// lines deepen with the bass, and a kick sends a narrow band down in 0.4 s. Don't move the raster
// on a kick: it looks the same one line on, so all that shows is a shimmer.

//! layer
vec4 layer(vec2 frag) {
    float y = frag.y / uPx;
    float ph = y / uP_pitch;
    float line = 0.5 - 0.5 * cos(ph * TAU);                 // 0 between lines, 1 on one
    float depth = uP_strength * (0.75 + 0.25 * musicLevel(0.0, uP_react, 0.0));
    float keep = 1.0 - depth * line * 0.55;
    // The rolling bar: a fifth of the screen high, moving down.
    float bar = fract(frag.y / uScreen.y + uTime * 0.125);
    float lit = smoothstep(0.0, 0.1, bar) * smoothstep(0.2, 0.1, bar) * uP_roll * uShow;
    // Each kick's band, from the top to the bottom in 0.4 s.
    float band = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float d = (frag.y / uScreen.y - (1.0 - kk.x * 2.5)) / 0.02;
        band += kk.y * exp(-d * d) * step(kk.x, 0.45);
    }
    band = min(band, 1.0) * max(uP_strength, 0.3);
    return vec4(uN5 * (lit * 0.12 + band * 0.22) * (1.0 - line), keep * (1.0 - 0.06 * lit));
}
