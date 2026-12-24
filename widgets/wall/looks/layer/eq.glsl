//! look eq
//! name "Equaliser"
//! about "A spectrum along the bottom edge, bass in the middle."
//! role layer
//! sources feed mesh scene
//! slot 50
//! motion always
//! cost light
//! param height float 0.05 0.5 0.18 "Height"
//! param span   float 0.2 1.0 0.45  "Width"
//! param react  float 0.0 1.0 1.0   "Music"

// The code rain's equaliser as a strip over any picture: forty bars, the twenty bands mirrored,
// with the bass in the middle. The strip is `span` of the screen's width. A bar is its band's
// smoothed level, cut at the theme's 20 degrees. A cap marks its peak, which holds and then falls
// slowly. In silence, or with Music at 0, only a 1 px baseline is left.

// The bar at index i (0..39): its band, 0 bass .. 19 treble.
float bandOf(float i) { return i < 20.0 ? 19.0 - i : i - 20.0; }
// A band's bar, 0..1, times Music. A band's level is over 0.6 or so whenever anything plays,
// because it is measured against its own recent loudest. So the bar shows the part above a third,
// where the beat moves it.
float barOf(float band) {
    float m = music(uP_react);
    return m > 0.0 ? smoothstep(0.33, 1.0, musicLevel(band / 19.0, uP_react, 0.0) / m) * m : 0.0;
}

//! pass peaks 20x1 float32 swap
// Each band's peak (x), how long it has held (y, s) and the clock when it was set (z). It holds for
// 0.45 s, then falls by a third of the height a second.
void main() {
    int b = int(gl_FragCoord.x);
    vec4 was = texelFetch(uPrev, ivec2(b, 0), 0);
    float dt = clamp(uTime - was.z, 0.0, 0.1);                  // (none after a restarted clock)
    float lv = barOf(float(b));
    float pk = was.x, held = was.y + dt;
    if (lv >= pk) { pk = lv; held = 0.0; }
    else if (held > 0.45) pk = max(lv, pk - dt * 0.35);
    outColor = vec4(pk, held, uTime, 1.0);
}

//! layer
vec4 layer(vec2 frag) {
    float u = uPx;
    float pitch = floor(uP_span * uScreen.x / 40.0), wide = max(2.0, floor(pitch * 0.75));
    float x0 = 0.5 * uScreen.x - 20.0 * pitch;
    float i = floor((frag.x - x0) / pitch);
    // Outside the strip's rectangle the pixel is done here.
    if (i < 0.0 || i > 39.0 || frag.y > 18.0 * u + uP_height * uScreen.y + 0.364 * pitch) return vec4(0.0, 0.0, 0.0, 1.0);
    float lx = frag.x - x0 - i * pitch;
    float base = 14.0 * u;
    float H = uP_height * uScreen.y;
    float band = bandOf(i);
    float lv = clamp(barOf(band), 0.0, 1.0);
    float pk = clamp(texelFetch(uPass_peaks, ivec2(int(band), 0), 0).x, 0.0, 1.0);
    float y = frag.y - base + lx * 0.364;                    // the 20 degree cut
    float inX = step(0.0, lx) * step(lx, wide);
    float bar = inX * step(0.0, frag.y - base) * step(y, lv * H);
    float cap = inX * line1(y - max(pk, lv) * H - 2.0 * u) * step(0.01, pk);
    float line = inX * line1(frag.y - base);
    float a = max(max(bar * 0.8, cap), line * 0.5) * uShow;
    vec3 col = mix(uAcc, uHead, max(cap, bar * smoothstep(0.6, 1.0, y / max(lv * H, 1.0)) * 0.6));
    return vec4(col * a, 1.0 - a);
}
