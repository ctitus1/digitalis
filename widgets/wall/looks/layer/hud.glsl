//! look hud
//! name "HUD frame"
//! about "Corner brackets, rulers and a running clock, with meters for bass and treble."
//! role layer
//! sources feed mesh scene
//! slot 70
//! motion always
//! cost light
//! param frame  float 0.0 1.0 0.8 "Frame"
//! param meters float 0.0 1.0 0.7 "Meters"
//! param react  float 0.0 1.0 0.6 "Music"

// A robotics panel in 1 px lines, grey, with the accent for what is measured: corner brackets clear
// of the bar at the top, rulers down both sides, a reticle, and the source's clock in the lower
// right. The wallpaper's corner tag is in the lower left, 34 px in and up, so the rulers and meters
// start 12 px above it. Music: a meter on each ruler, bass left and treble right, that lights the
// ticks it passes, and a kick opens the reticle's gap.

float digitAt(vec2 q, float n) {               // the atlas's digits (mirrored in the atlas, as the rain draws them)
    if (q.x < 0.0 || q.x >= 1.0 || q.y < 0.0 || q.y >= 1.0) return 0.0;
    return glyphAt(56.0 + n, vec2(1.0 - q.x, 1.0 - q.y), 13.0 * uPx);
}

//! layer
vec4 layer(vec2 frag) {
    float u = uPx;
    vec2 lo = vec2(22.0, 22.0) * u, hi = uScreen - vec2(22.0, 52.0) * u;     // (the bar takes the top 30)
    // Everything is in the margins, around the centre or in the clock's box. The rest, nine pixels
    // in ten, is done here.
    vec2 pc = abs(frag - 0.5 * uScreen);
    bool margin = frag.x < lo.x + 40.0 * u || frag.x > hi.x - 40.0 * u;
    bool centre = max(pc.x, pc.y) < 32.0 * u;
    bool clock = frag.y < lo.y + 30.0 * u && frag.x > hi.x - 84.0 * u;
    if (!margin && !centre && !clock) return vec4(0.0, 0.0, 0.0, 1.0);
    float a = 0.0, hot = 0.0, live = 0.0;            // live: how much of the accent
    // Corner brackets with 34 px arms.
    vec2 c = vec2(frag.x < 0.5 * uScreen.x ? lo.x : hi.x, frag.y < 0.5 * uScreen.y ? lo.y : hi.y);
    vec2 dir = vec2(frag.x < 0.5 * uScreen.x ? 1.0 : -1.0, frag.y < 0.5 * uScreen.y ? 1.0 : -1.0);
    vec2 r = (frag - c) * dir;
    float arm = 34.0 * u;
    float br = max(line1(r.y) * step(-0.5, r.x) * step(r.x, arm), line1(r.x) * step(-0.5, r.y) * step(r.y, arm));
    a = max(a, br * uP_frame);
    live = max(live, br);
    // Rulers down both sides: a tick every 20 px, a longer one every 100.
    float side = frag.x < 0.5 * uScreen.x ? frag.x - lo.x : hi.x - frag.x;   // inward from the frame
    float yy = (frag.y - lo.y) / u;
    float foot = lo.y + arm + 14.0 * u;                        // (where the rulers and the meters stand)
    float inY = step(foot, frag.y) * step(frag.y, hi.y - arm - 8.0 * u);
    float tick = line1((abs(fract(yy / 20.0 - 0.5) - 0.5)) * 20.0 * u);
    float major = step(abs(fract(yy / 100.0 - 0.5) - 0.5) * 100.0, 0.6);
    float len = mix(5.0, 11.0, major) * u;
    a = max(a, tick * step(0.0, side) * step(side, len) * inY * mix(0.55, 0.9, major) * uP_frame);
    // The reticle: four short arms around a gap that a kick opens, and a dot in the centre.
    vec2 p = frag - 0.5 * uScreen;
    float k = musicKick(uP_react);
    float gap = (7.0 + 9.0 * k) * u, reach = gap + 13.0 * u;
    float ax = line1(p.y) * step(gap, abs(p.x)) * step(abs(p.x), reach);
    float ay = line1(p.x) * step(gap, abs(p.y)) * step(abs(p.y), reach);
    float ret = max(max(ax, ay), 1.0 - smoothstep(0.8 * u, 1.6 * u, length(p)));
    a = max(a, ret * 0.8 * uP_frame);
    hot = max(hot, ret * k);
    live = max(live, ret);
    // The meters: bars beside the rulers, with their tops cut at 20 degrees.
    float m = music(uP_react) * uP_meters;
    // A band's level is over 0.6 or so whenever anything plays (against its own recent loudest). So
    // the meter shows the part above a third, where the beat moves it.
    float lvl = smoothstep(0.33, 1.0, musicLevel(frag.x < 0.5 * uScreen.x ? 0.0 : 1.0, uP_react, 0.0) / max(music(uP_react), 1e-3));
    float base = foot, span = hi.y - arm - 8.0 * u - base;
    float top = base + span * lvl * m;
    float bx = side - 15.0 * u;                                // 15..21 px in from the frame
    float inBar = step(0.0, bx) * step(bx, 6.0 * u) * step(base, frag.y) * step(frag.y + bx * 0.364, top);
    // The bar is a stack of cells, 6 px each.
    float cut = fract((frag.y - base + bx * 0.364) / (6.0 * u)) * 6.0 * u;
    inBar *= mix(0.4, 1.0, clamp(4.0 * u - cut, 0.0, 1.0) * clamp(cut + 0.5, 0.0, 1.0));
    float past = tick * step(0.0, side) * step(side, len) * step(base, frag.y) * step(frag.y, top) * step(0.001, m);
    a = max(a, past * 0.95);
    live = max(live, past);
    a = max(a, inBar * 0.95 * step(0.001, m));
    live = max(live, step(0.001, inBar));
    hot = max(hot, inBar * smoothstep(top - 0.3 * span, top, frag.y + bx * 0.364));
    // The rail that the meter is on, always there.
    float rail = max(line1(bx + 1.0), line1(bx - 6.0 * u - 1.0)) * step(base, frag.y) * step(frag.y, base + span);
    a = max(a, rail * 0.4 * uP_meters);
    // The source's clock, lower right: mm ss cc.
    float t = max(uSrcT, 0.0);
    vec2 g = (frag - (vec2(hi.x, lo.y) + vec2(-14.0 - 64.0, 12.0) * u)) / (vec2(8.0, 13.0) * u);
    if (g.y >= 0.0 && g.y < 1.0 && g.x >= 0.0 && g.x < 8.0) {
        float i = floor(g.x);
        float mm = mod(floor(t / 60.0), 100.0), ss = mod(floor(t), 60.0), cc = floor(fract(t) * 100.0);
        float v = i < 2.0 ? mm : i < 5.0 ? ss : cc;
        float first = i < 2.0 ? 0.0 : i < 5.0 ? 3.0 : 6.0;
        float n = (i - first) < 0.5 ? floor(v / 10.0) : mod(v, 10.0);
        float ink = (i == 2.0 || i == 5.0) ? 0.0 : digitAt(vec2(fract(g.x), g.y), n);
        // The separators: two dots.
        if (i == 2.0 || i == 5.0) {
            vec2 q = vec2(fract(g.x) - 0.5, g.y);
            ink = max(1.0 - smoothstep(0.07, 0.11, length((q - vec2(0.0, 0.3)) * vec2(0.62, 1.0))),
                      1.0 - smoothstep(0.07, 0.11, length((q - vec2(0.0, 0.7)) * vec2(0.62, 1.0))));
        }
        a = max(a, ink * 0.9 * uP_frame);
        live = max(live, ink);
    }
    a *= uShow;
    vec3 col = mix(uN9, mix(uAcc, uHead, clamp(hot, 0.0, 1.0)), clamp(live, 0.0, 1.0));
    return vec4(col * a, 1.0 - a);
}
