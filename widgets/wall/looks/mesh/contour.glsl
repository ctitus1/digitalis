//! look contour
//! name "Contour"
//! about "Lines of equal height, and a cut moving through the model to show the inside."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group lines
//! param spacing float 0.02 0.12 0.05 "Spacing"
//! param sweep   float 0.0 1.0 0.4    "Sweep speed"
//! param tilt    float 0.0 45.0 20.0  "Plane tilt" °
//! param cut     bool  on             "Cutaway"
//! param react   float 0.0 1.0 0.4    "Music"

// Drawn from the model itself and not from a G-buffer: the height is exact for each pixel, so the
// lines are sharp at any spacing. The section plane leans by `tilt` and moves through the model and
// back. With `cutaway` what is in front of it goes, and the inside shows, its cut faces hatched.
// Music: a line lights with the band at its height, bass at the floor, and a kick sends a bright
// line up from the floor.
uniform float uFloor, uTop, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2, uBoxLo, uBoxHi;
uniform vec2 uFoot;

// The section plane faces the camera and leans back by `tilt`, so the cut always opens towards the
// viewer. It goes from a sliver to about half of the model: deeper, a close camera would see only a
// fragment. It is measured on the model's own box along the plane's normal. In the unit sphere it
// would be outside a slim model half of the time.
vec3 planeN() {
    vec3 back = vec3(uView[0][2], uView[1][2], uView[2][2]);       // the eye's direction, from the model
    vec3 bh = normalize(vec3(back.x, 0.0, back.z) + vec3(1e-5, 0.0, 0.0));
    float a = radians(uP_tilt);
    return normalize(bh * cos(a) + vec3(0.0, sin(a), 0.0));
}
float planeD() {
    vec3 n = planeN();
    vec3 c = 0.5 * (uBoxLo + uBoxHi), e = 0.5 * (uBoxHi - uBoxLo);
    float mid = dot(c, n), r = dot(e, abs(n));          // the box's reach along n, either side of its middle
    return mix(mid, mid + 0.4 * r, 0.5 + 0.5 * sin(uTime * (0.05 + 0.4 * uP_sweep)));
}

#ifdef FRAGMENT
bool floorAt(vec2 uv, out vec2 xz) {
    vec3 q = vec3(uv * 2.0 - 1.0, 1.0);
    float w = dot(uFH2, q);
    xz = vec2(dot(uFH0, q), dot(uFH1, q)) / w;
    return uFloorOn > 0.5 && w > 0.0;
}
float gridLine(vec2 g, float spacing) {
    vec2 c = g / spacing;
    vec2 w = max(fwidth(c), vec2(1e-4));
    vec2 a = abs(fract(c - 0.5) - 0.5) / w;
    return (1.0 - clamp(min(a.x, a.y), 0.0, 1.0)) * (1.0 - smoothstep(0.12, 0.45, max(w.x, w.y)));
}
float isoLine(float x) {               // 1 at whole x, a pixel wide
    float w = max(fwidth(x), 1e-4);
    return 1.0 - clamp(abs(fract(x - 0.5) - 0.5) / w, 0.0, 1.0);
}
#endif

//! pass bg screen clear depth
void main() {
    vec2 uv = vUV;
    vec3 col = mix(uBg, uBg2, uv.y * 0.55);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.25);
        col = mix(col, uN4, gridLine(p, 0.25) * 0.4 * fade);
        col = mix(col, uN6, gridLine(p, 1.0) * 0.5 * fade);
        // The line where the section plane meets the floor, in the accent's dim step.
        float d = dot(vec3(p.x, uFloor, p.y), planeN()) - planeD();
        col = mix(col, uA7, (1.0 - clamp(abs(d) / max(fwidth(d), 1e-4), 0.0, 1.0)) * 0.7 * fade);
    }
    outColor = vec4(finish(col), 1.0);
    gl_FragDepth = 0.99999;
}

//! pass model screen mesh depth
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec3 vP;
out vec3 vN;
void main() {
    vP = aPos;
    vN = octDecode(aNrm);
    gl_Position = uProj * (uView * vec4(aPos, 1.0));
}
//! fragment
in vec3 vP;
in vec3 vN;
void main() {
    float d = dot(vP, planeN()) - planeD();
    if (uP_cut > 0.5 && d > 0.0) discard;              // the cutaway
    vec3 n = normalize(gl_FrontFacing ? vN : -vN);
    vec3 nv = mat3(uView) * n;
    float lit = clamp(0.2 + 0.8 * max(dot(nv, vec3(-0.6804, 0.6203, 0.3902)), 0.0), 0.0, 1.0);
    vec3 col = mix(uN4, uN7, lit);
    // Lines of equal height above the floor, one each `spacing`; every fifth is stronger.
    float hgt = (vP.y - uFloor) / uP_spacing;
    // With music, a line is as bright as the band at its height, and a kick's line climbs the
    // model.
    float h = clamp((vP.y - uFloor) / max(uTop - uFloor, 1e-3), 0.0, 1.0);
    float lv = smoothstep(0.25, 1.0, musicLevel(h, uP_react, 0.0));
    float up = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float x = (h - kk.x * 1.4) / 0.025;
        up = max(up, kk.y * exp(-x * x - kk.x * 1.5));
    }
    col = mix(col, mix(uN9, uA10, lv), isoLine(hgt) * 0.8);
    col = mix(col, mix(uFg, uHead, lv), isoLine(hgt / 5.0));
    col = mix(col, uHead, clamp(up, 0.0, 1.0) * 0.85);
    if (!gl_FrontFacing && uP_cut > 0.5) {
        // Inside, seen through the cut: the section's fill, hatched at 20 degrees in the accent.
        vec2 s = slant(gl_FragCoord.xy / uPx);
        float hatch = line1(abs(fract(s.y / 6.0) - 0.5) * 6.0 * uPx - 0.5);
        col = mix(mix(uBg2, uA5, 0.12), uA7, hatch * 0.6);
    }
    // The plane's own line where it cuts the surface.
    col = mix(col, uHead, 1.0 - clamp(abs(d) / max(fwidth(d), 1e-4) - 0.5, 0.0, 1.0));
    // The vignette and the dim of finish(), without its dither: the flat tones don't band, and this
    // runs for every layer of a dense model, not once a pixel.
    vec2 nd = gl_FragCoord.xy / uScreen * 2.0 - 1.0;
    outColor = vec4(col * (1.0 - 0.28 * dot(nd * 0.75, nd * 0.75)) * uDim, 1.0);
}
