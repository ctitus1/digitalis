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

// The equaliser of Rain · Equaliser as a strip over any picture: forty bars, the twenty bands
// mirrored, with the bass in the middle. The strip is `span` of the screen's width. A bar is a stack
// of cells, like the bits in Circuit · Signal's wires: grey where it rests, in the accent up to its
// band's smoothed level. A cap marks its peak, which holds and then falls slowly. The picture is a
// little darker behind it, so that it shows on a bright video too.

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
    float pitch = floor(uP_span * uScreen.x / 40.0), wide = max(2.0, floor(pitch * 0.72));
    float x0 = 0.5 * uScreen.x - 20.0 * pitch;
    float i = floor((frag.x - x0) / pitch);
    float base = 14.0 * u, H = uP_height * uScreen.y;
    float edge = clamp(min(frag.x - x0, x0 + 40.0 * pitch - frag.x) / (8.0 * pitch) + 1.0, 0.0, 1.0);
    // Away from the strip the pixel is done here.
    if (edge <= 0.0 || frag.y > base + 1.25 * H + pitch) return vec4(0.0, 0.0, 0.0, 1.0);
    float lx = frag.x - x0 - i * pitch, band = bandOf(clamp(i, 0.0, 39.0));
    float m = music(uP_react);
    float lv = clamp(barOf(band), 0.0, 1.0), pk = clamp(texelFetch(uPass_peaks, ivec2(int(band), 0), 0).x, 0.0, 1.0);
    // The cells: as many as fit, 7 logical px each, their ends cut at 20 degrees.
    float n = max(4.0, floor(H / (7.0 * u))), cell = floor(H / n);
    float y = frag.y - base - lx * 0.18, k = floor(y / cell), f = y - k * cell;
    float on = i < 0.0 || i > 39.0 || k < 0.0 || k >= n ? 0.0
        : step(0.0, lx) * step(lx, wide) * clamp(f, 0.0, 1.0) * clamp(cell - max(2.0, 0.3 * cell) - f, 0.0, 1.0);
    float top = max(lv, pk) * n, lit = clamp(lv * n - k, 0.0, 1.0) * step(0.001, lv);
    float cap = step(0.01, pk) * step(abs(k - floor(min(top, n - 1.0))), 0.1);
    float h = (k + 0.5) / n;
    // The foot is always there, and the empty cells above it only while something plays.
    float rest = max(step(k, 0.5) * 0.55, 0.16 * m * smoothstep(1.0, 0.2, h));
    float a = on * max(max(lit * 0.95, cap), rest) * uShow;
    vec3 col = mix(uN9, h < 0.5 ? mix(uA7, uAcc, 0.4 + 1.2 * h) : mix(uAcc, uHead, 1.3 * h - 0.65), max(lit, cap));
    float shade = 0.45 * edge * edge * (3.0 - 2.0 * edge) * smoothstep(1.2, 0.0, (frag.y - base) / H) * (0.35 + 0.65 * m) * uShow;
    return vec4(col * a, (1.0 - a) * (1.0 - shade));
}
