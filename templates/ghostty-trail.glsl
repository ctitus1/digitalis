// DIGITALIS generated, mode {{mode}}: cursor smear
// When the cursor jumps 3 or more cells, or 2 or more lines, a slanted smear stretches from its old
// place to the new one, and retracts in 160 ms. There is none while typing, on Enter, while the
// cursor is hidden (full-screen apps that redraw), or in a terminal without the focus.
// Its colour is the accent's line tone (primary, written in below), because the cursor's fill looks
// too light in a smear. Ghostty reads this file again on every config reload, so it follows the mode.
const float DURATION = 0.16;   // seconds
const float TAPER    = 0.30;   // tail thickness relative to the cursor: the slant
const float OPACITY  = 0.72;
const vec3  SMEAR    = {{primary|vec3}};

float easeOut(float x) { return 1.0 - pow(1.0 - x, 3.0); }

// Constrain s with A*s <= B, and narrow [lo, hi].
void clip(float A, float B, inout float lo, inout float hi) {
    if (abs(A) < 1e-5) { if (B < 0.0) { lo = 1.0; hi = 0.0; } }
    else if (A > 0.0) hi = min(hi, B / A);
    else              lo = max(lo, B / A);
}

// Return whether p is inside the shape swept by a box that moves from a (tail) to b (head), while
// its half-size grows from hs*TAPER to hs. This is exact: each axis gives two linear bounds on s.
bool swept(vec2 p, vec2 a, vec2 b, vec2 hs) {
    vec2 d = b - a, u = p - a;
    float lo = 0.0, hi = 1.0;
    for (int i = 0; i < 2; i++) {
        float k0 = hs[i] * TAPER, k1 = hs[i] * (1.0 - TAPER);
        clip(-(d[i] + k1), k0 - u[i], lo, hi);   // u - s*d <= k0 + k1*s
        clip(  d[i] - k1,  k0 + u[i], lo, hi);   // s*d - u <= k0 + k1*s
    }
    return lo <= hi;
}

void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec4 base = texture(iChannel0, fragCoord / iResolution.xy);
    fragColor = base;

    float t = (iTime - iTimeCursorChange) / DURATION;
    if (t >= 1.0 || iCursorVisible == 0 || iFocus == 0) return;
    if (iPreviousCursor.z <= 0.0 || iCurrentCursor.z <= 0.0) return;

    // rects are (left, top, width, height) with y up, so the centre is xy + (w, -h) / 2
    vec2 cur  = iCurrentCursor.xy  + vec2(iCurrentCursor.z,  -iCurrentCursor.w)  * 0.5;
    vec2 prev = iPreviousCursor.xy + vec2(iPreviousCursor.z, -iPreviousCursor.w) * 0.5;
    // The cell's height. A bar cursor is thin and an underline is short, so take the longest side.
    float cell = max(max(iCurrentCursor.z, iCurrentCursor.w), max(iPreviousCursor.z, iPreviousCursor.w));
    if (distance(cur, prev) < 1.6 * cell) return;              // typing, backspace: no smear
    if (cur.y < prev.y - 0.5 * cell && iCurrentCursor.x < 4.0 * cell) return;   // Enter / new prompt

    vec2 tail = mix(prev, cur, easeOut(clamp(t, 0.0, 1.0)));  // the tail chases the cursor
    vec2 hs   = iCurrentCursor.zw * 0.5;

    // 4x supersampled coverage for clean edges on the slanted sides
    float cov = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 o = vec2(k & 1, k >> 1) * 0.5 - 0.25;
        cov += swept(fragCoord + o, tail, cur, hs) ? 0.25 : 0.0;
    }
    if (cov == 0.0) return;

    // Stay under the text: keep pixels that differ from the background (glyphs, the cursor).
    float glyph = smoothstep(0.05, 0.20, distance(base.rgb, iBackgroundColor));
    float m = cov * OPACITY * (1.0 - t * t) * (1.0 - glyph);
    fragColor = vec4(mix(base.rgb, SMEAR, m), mix(base.a, 1.0, m));
}
