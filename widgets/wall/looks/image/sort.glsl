//! look sort
//! name "Sort"
//! about "Pixels line up by brightness within each column, which pulls the picture into streaks."
//! sources feed
//! needs image
//! scale 0.4
//! motion clip
//! cost medium
//! group glitch
//! use tone
//! param low    float 0.0 1.0 0.25 "Lower limit"
//! param high   float 0.0 1.0 0.85 "Upper limit"
//! param length int   8 32 24      "Streak length"
//! param direction enum down,up down "Direction"
//! param react  float 0.0 1.0 0.3  "Music"

// A run is a stretch of a column whose lightness stays between `low` and `high`, at most `length`
// px each way. A pixel finds its run's ends and extremes and takes its place on the ramp between
// them. So a frame is sorted in one pass. An odd-even network that is fed back between frames gets
// only a few steps into each frame of a clip, and leaves stripes. Music: a kick's ring brightens
// the streaks that it crosses.

// (the limits in either order: a lower one above the upper would leave nothing to sort)
float inRange(float l) { return step(min(uP_low, uP_high), l) * step(l, max(uP_low, uP_high)); }

//! pass sorted work
void main() {
    vec2 px = 1.0 / uRes;
    vec2 uv = gl_FragCoord.xy * px;
    float me = src(uv).a;
    if (inRange(me) < 0.5) { outColor = vec4(me, 0.0, 0.0, 1.0); return; }
    // Level 0 by name. The GPU's own choice of level is undefined in a loop that the neighbours
    // have left, and streaks came from a smaller copy of the picture.
    float lo = me, hi = me, below = 0.0, above = 0.0;
    for (int k = 1; k <= 32; k++) {
        if (float(k) > uP_length) break;
        float y = uv.y - float(k) * px.y;
        float l = srcLod(vec2(uv.x, y), 0.0).a;
        if (y < 0.0 || inRange(l) < 0.5) break;
        lo = min(lo, l); hi = max(hi, l); below += 1.0;
    }
    for (int k = 1; k <= 32; k++) {
        if (float(k) > uP_length) break;
        float y = uv.y + float(k) * px.y;
        float l = srcLod(vec2(uv.x, y), 0.0).a;
        if (y > 1.0 || inRange(l) < 0.5) break;
        lo = min(lo, l); hi = max(hi, l); above += 1.0;
    }
    float n = below + above;
    float t = n > 0.0 ? below / n : 0.5;                    // my place in the run, bottom to top
    if (uP_direction < 0.5) t = 1.0 - t;                    // down: the bright end at the bottom
    outColor = vec4(mix(lo, hi, t), step(2.0, n), 0.0, 1.0);
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec4 s = texture(uPass_sorted, uv);
    float moved = s.g * smoothstep(0.01, 0.08, abs(s.r - src(uv).a));
    float swell = musicRing(length((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y), 1.2, 0.1, 2.0, uP_react) * s.g;
    // Streaks in the accent over the picture in graphite. A column is a pixel of the working image
    // wide, and every other one is a little darker: threads instead of a smear.
    float x = deepen(clamp(s.r + 0.14 * swell, 0.0, 1.0)), thread = mod(floor(uv.x * uSrcSize.x), 2.0);
    vec3 col = mix(slate(0.02 + 0.85 * x), tone(0.05 + x * (1.0 + 0.12 * s.g)), max(max(moved, 0.85 * s.g), smoothstep(0.55, 0.85, s.r)));
    col *= 1.0 - 0.16 * thread * s.g;
    outColor = vec4(finish(col), 1.0);
}
