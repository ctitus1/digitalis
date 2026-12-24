//! look glass
//! name "Glass"
//! about "The picture through fluted glass, a strip to every rib."
//! sources feed mesh
//! needs image
//! scale 0.75
//! motion clip
//! cost light
//! group optics
//! use tone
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
    float l = deepen(b);
    vec3 col = mix(slate(0.02 + l), tone(0.03 + l), clamp(0.6 + 0.4 * lv + swell, 0.0, 1.0));
    col = mix(col, uAcc, clamp(abs(a - c) * 5.0 * uP_fringe, 0.0, 0.85));
    // The glass itself: a highlight on each crest, a shadow in each groove, less light at the
    // edges.
    float w = 1.0 / pitch;
    col *= 1.0 - 0.7 * smoothstep(1.0 - 4.0 * w, 1.0, abs(x));
    col *= 1.0 - 0.3 * x * x;
    // A rib holds the light of what is behind it along its crest.
    float shine = exp(-pow((x + 0.42) / 0.16, 2.0));
    col = mix(col, mix(uN9, uHead, smoothstep(0.05, 0.4, l)), shine * (0.05 + 0.4 * l + 0.25 * lv * l + 0.2 * swell));
    col = mix(col, uN10, (1.0 - smoothstep(0.0, 2.0 * w, abs(x + 0.42))) * (0.10 + 0.45 * lv * (0.3 + l)));
    outColor = vec4(finish(col), 1.0);
}
