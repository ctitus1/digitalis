//! look rings
//! name "Pulse rings"
//! about "Range rings, and the spectrum drawn as a circle round the centre."
//! role layer
//! sources feed mesh scene
//! slot 30
//! motion always
//! cost light
//! param range    float 0.0 1.0 0.5 "Range rings"
//! param spectrum float 0.0 1.0 0.6 "Spectrum"
//! param react    float 0.0 1.0 0.8 "Music"

// The LiDAR scene's rings in 1 px lines: faint range rings every 160 logical px and a cross at the
// centre. Music: a kick sends a ring out from the centre. The twenty bands go around a circle, a
// third of the screen high, as a line that swells where a band is loud.

//! layer
vec4 layer(vec2 frag) {
    vec2 p = frag - 0.5 * uScreen;
    float d = length(p);
    float a = 0.0, hot = 0.0;
    // Range rings, and a small cross at the centre.
    float step_ = 160.0 * uPx;
    float rr = abs(fract(d / step_ - 0.5) - 0.5) * step_;
    a = line1(rr) * 0.22 * uP_range * step(0.5 * step_, d);
    float cross = max(line1(p.x) * step(abs(p.y), 9.0 * uPx), line1(p.y) * step(abs(p.x), 9.0 * uPx));
    a = max(a, cross * 0.5 * uP_range);
    // The spectrum around a circle, bass at the bottom and treble at the top on both sides. Only
    // the ring of the screen where the line can be works it out.
    float m = music(uP_react);
    float r0 = 0.3 * uScreen.y;
    if (d > r0 - 2.0 && d < r0 + 0.16 * uScreen.y + 2.0 && uP_spectrum > 0.0) {
        float th = atan(p.x, -p.y);                          // 0 at the bottom, +-pi at the top
        // A band's level is over 0.6 or so whenever anything plays (against its own recent
        // loudest). So the line swells by the part above a third, where the beat moves it.
        float lv = smoothstep(0.33, 1.0, musicLevel(abs(th) / PI, uP_react, 0.0) / max(m, 1e-3)) * m;
        float lift = lv * 0.16 * uScreen.y * uP_spectrum;
        float sd = abs(d - r0 - lift);
        a = max(a, line1(sd) * uP_spectrum * (0.35 + 0.65 * m));
        hot = max(hot, line1(sd) * smoothstep(0.0, 0.05 * uScreen.y, lift));
        // A faint fill inside the swollen line, so that the spectrum looks like a shape.
        a = max(a, step(r0, d) * step(d, r0 + lift) * 0.07 * uP_spectrum);
    }
    // The kicks' rings.
    if (m > 0.0) {
        for (int k = 0; k < 4; k++) {
            vec2 kk = musicKickAt(k, uP_react);
            float ring = clamp(1.5 * uPx - abs(d - kk.x * 0.9 * uScreen.x), 0.0, 1.0);
            float w = kk.y * exp(-kk.x * 2.2);
            a = max(a, ring * w);
            hot = max(hot, ring * w);
        }
    }
    a *= uShow;
    vec3 col = mix(uAcc, uHead, clamp(hot, 0.0, 1.0));
    return vec4(col * a, 1.0 - a);
}
