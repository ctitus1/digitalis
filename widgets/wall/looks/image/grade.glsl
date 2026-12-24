//! look grade
//! name "Grade"
//! about "The picture as it is, with its colours pulled towards the accent."
//! sources feed mesh
//! needs image
//! scale 0.75
//! history 0
//! motion clip
//! cost light
//! group colour
//! param pull     float 0.0 1.0 0.7 "Accent shift"
//! param chroma   float 0.0 1.5 1.0 "Saturation"
//! param contrast float 0.5 1.5 1.0 "Contrast"
//! param react    float 0.0 1.0 0.0 "Music"

// In OKLCH, where the palette is made (the harmony rule in palette/spec.toml). Every hue turns
// towards the accent's by `pull`. What is still far from it loses its colour, so the accent stays
// the only hue. Lightness is mapped into the mode's range, n1 to n12.

// The result depends only on the colour and the frame's uniforms. So it is worked out once a frame,
// for a table of 33 x 33 x 33 colours: 33 slices side by side. For every screen pixel it cost the
// Intel GPU 1.3 ms a frame at 2560x1600, and 4.5 ms live. Music: a kick's ring of light, without a
// hue of its own.
vec3 grade(vec3 c) {
    vec3 lch = oklch(c);
    vec3 acc = oklch(uAcc);
    float d = hueDelta(lch.z, acc.z);
    float h = lch.z + d * uP_pull;
    float left = abs(d) * (1.0 - uP_pull);              // how far it still is from the accent's hue
    float mute = smoothstep(0.22, 0.38, left) * smoothstep(0.0, 0.08, uP_pull);   // 13-22 degrees
    float ch = lch.y * uP_chroma;
    ch = mix(ch, min(ch, 0.012), mute);                 // far hues: greys (well under the one-accent line:
    //                                                     an accent line drawn over them must not blend to a hue of its own)
    float pulling = smoothstep(0.0, 0.08, uP_pull);
    ch = mix(ch, min(ch, max(acc.y * 1.15, 0.03)), pulling);   // never louder than the accent itself
    // The tone: lightness into n1..n12, on an S-curve for contrast.
    float lo = oklab(uBg).x, hi = oklab(uFg).x;
    float x = clamp(lch.x, 0.0, 1.0);
    float s = x * x * (3.0 - 2.0 * x);
    x = clamp(mix(x, s, uP_contrast - 0.5), 0.0, 1.0);
    if (uP_contrast < 1.0) x = mix(0.5, x, 0.5 + 0.5 * uP_contrast);
    float L = mix(lo, hi, clamp(x, 0.0, 1.0));
    ch *= smoothstep(lo, lo + 0.12, L);                 // near black carries no colour
    return fromOklchFit(vec3(L, ch, h));
}

//! pass table 1089x33 float
void main() {
    ivec2 p = ivec2(gl_FragCoord.xy);
    outColor = vec4(grade(vec3(float(p.x % 33), float(p.y), float(p.x / 33)) / 32.0), 1.0);
}

//! pass show screen
vec3 graded(vec3 c) {                                   // the table, trilinear: two slices, each bilinear
    c = clamp(c, 0.0, 1.0) * 32.0;
    float b0 = min(floor(c.b), 31.0);
    vec2 rg = (c.rg + 0.5) / vec2(1089.0, 33.0);
    vec3 a = texture(uPass_table, rg + vec2(b0 * 33.0 / 1089.0, 0.0)).rgb;
    vec3 b = texture(uPass_table, rg + vec2((b0 + 1.0) * 33.0 / 1089.0, 0.0)).rgb;
    return mix(a, b, c.b - b0);
}
void main() {
    vec3 col = graded(src(panelUV(vUV)).rgb);
    col = mix(col, uFg, 0.14 * min(musicRing(length((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y), 1.2, 0.1, 2.0, uP_react), 1.0));
    outColor = vec4(finish(col), 1.0);
}
