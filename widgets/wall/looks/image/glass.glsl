//! look glass
//! name "Glass"
//! about "The picture through fluted glass, a strip to every rib."
//! sources feed mesh
//! needs image
//! scale 0.75
//! motion clip
//! cost light
//! group optics
//! param ribs    float 8.0 96.0 36.0 "Ribs"
//! param bend    float 0.0 1.0 0.5   "Refraction"
//! param fringe  float 0.0 1.0 0.5   "Fringe"
//! param react   float 0.0 1.0 0.5   "Music"

// Fluted glass: `ribs` half-cylinders at the theme's slant. Each is a lens that shows a squeezed
// strip of the picture. Glass bends short light more than long; with one hue, the three taps of a
// prism are three tones, and an edge of the accent stays where they differ. Music: a rib bends more
// with its band, bass at the left, and a kick sends a swell across all of them.

//! pass show screen
void main() {
    vec2 px = gl_FragCoord.xy;
    vec2 n = vec2(cos(SLANT), -sin(SLANT));                 // across the ribs (they lean 20 degrees)
    float pitch = uScreen.x / uP_ribs;
    float s = dot(px, n) / pitch;
    float rib = floor(s), x = fract(s) * 2.0 - 1.0;         // -1..1 across this rib
    float lv = musicLevel(clamp((rib + 0.5) / uP_ribs, 0.0, 1.0), uP_react, 0.0);
    float swell = musicRing(abs(rib / uP_ribs - 0.5) * 6.0, 5.0, 0.5, 3.0, uP_react);
    float power = uP_bend * (1.1 + 1.2 * lv + 0.9 * swell);       // (at full the edges of a rib fold the picture back)
    // A half-cylinder's ray goes straight through the middle and bends hard near the edge.
    float bendAt = x * abs(x) * pitch * 0.5 * power;
    vec2 uv0 = px / uScreen;
    vec2 off = n * bendAt / uScreen;
    float f = 0.16 * uP_fringe;
    float a = src(panelUV(uv0 - off * (1.0 - f))).a;
    float b = src(panelUV(uv0 - off)).a;
    float c = src(panelUV(uv0 - off * (1.0 + f))).a;
    vec3 col = mix(uBg, uFg, 0.05 + 0.85 * b);
    col = mix(col, cmap(0.25 + 0.75 * b), 0.3 + 0.5 * lv);
    col = mix(col, uAcc, clamp(abs(a - c) * 5.0 * uP_fringe, 0.0, 0.85));
    // The glass itself: a highlight on each crest, a shadow in each groove, less light at the
    // edges.
    float w = 1.0 / pitch;
    col *= 1.0 - 0.3 * smoothstep(1.0 - 3.0 * w, 1.0, abs(x));
    col *= 1.0 - 0.1 * x * x;
    col = mix(col, uN10, (1.0 - smoothstep(0.0, 2.0 * w, abs(x + 0.35))) * (0.16 + 0.5 * lv));
    outColor = vec4(finish(col), 1.0);
}
