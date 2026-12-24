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

// The rings of LiDAR · City, laid over any picture: faint range rings every 160 logical px with a
// cross at the centre, and between them the scanner's dotted rings, which show only where the music
// crosses them. Each note and kick runs out from the centre, bass downward and treble upward. The
// twenty bands also stand round a circle, a third of the screen high, as spokes of dots.

//! layer
vec4 layer(vec2 frag) {
    vec2 p = frag - 0.5 * uScreen;
    float d = length(p), u = uPx, m = music(uP_react);
    float th = atan(p.x, -p.y), way = abs(th) / PI;             // 0 at the bottom, +-pi at the top
    float a = 0.0, hot = 0.0;
    // Range rings, and a small cross at the centre.
    float step_ = 160.0 * u;
    float rr = abs(fract(d / step_ - 0.5) - 0.5) * step_;
    a = line1(rr) * 0.3 * uP_range * step(0.5 * step_, d);
    float cross = max(line1(p.x) * step(abs(p.y), 9.0 * u), line1(p.y) * step(abs(p.x), 9.0 * u));
    a = max(a, cross * 0.6 * uP_range);
    if (m > 0.0) {
        // The dotted rings, 16 px apart: a dot every 6 px round each.
        float n = floor(d / (16.0 * u) + 0.5), r = n * 16.0 * u, dots = max(floor(TAU * r / (6.0 * u)), 1.0);
        vec2 q = vec2(d - r, (fract(th / TAU * dots) - 0.5) * TAU * r / dots);
        float dot_ = clamp(1.5 * u - length(q), 0.0, 1.0) * step(1.5, n);
        vec2 was = musicHeard(way, r / (0.55 * uScreen.x), uP_react);
        float w = clamp(was.g * 1.1 + smoothstep(0.35, 1.0, was.r) * 0.6, 0.0, 1.0) * smoothstep(0.62 * uScreen.x, 0.1 * uScreen.x, r);
        a = max(a, dot_ * w * (0.4 + 0.6 * uP_range));
        hot = max(hot, dot_ * w);
    }
    // The spectrum: a spoke for every 3 degrees, dots 5 px apart from the circle outward.
    float r0 = 0.3 * uScreen.y, reach = 0.16 * uScreen.y;
    if (d > r0 - 3.0 * u && d < r0 + reach + 3.0 * u && uP_spectrum > 0.0) {
        float k = floor(th / TAU * 120.0) + 0.5, off = abs(th - k * TAU / 120.0) * d;
        // A band's level is over 0.6 or so whenever anything plays (against its own recent loudest).
        // So a spoke shows the part above a third, where the beat moves it.
        float lv = smoothstep(0.33, 1.0, musicLevel(abs(k) / 60.0, uP_react, 0.0) / max(m, 1e-3)) * m;
        float j = floor((d - r0) / (5.0 * u) + 0.5), at = j * 5.0 * u, lift = lv * reach * uP_spectrum;
        float dot_ = clamp(1.7 * u - length(vec2(d - r0 - at, off)), 0.0, 1.0);
        float on = j < 0.5 ? 0.35 + 0.65 * lv : clamp((lift - at) / (5.0 * u) + 1.0, 0.0, 1.0);
        a = max(a, dot_ * on * min(uP_spectrum * 1.6, 1.0));
        hot = max(hot, dot_ * on * smoothstep(0.0, reach, at));
    }
    a *= uShow;
    vec3 col = mix(uAcc, uHead, clamp(hot, 0.0, 1.0));
    return vec4(col * a, 1.0 - a);
}
