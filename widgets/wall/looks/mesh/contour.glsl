//! look contour
//! name "Contour"
//! about "Lines of equal height, and a cut moving through the model to show the inside."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost medium
//! group lines
//! use stage
//! param spacing float 0.02 0.12 0.05 "Spacing"
//! param sweep   float 0.0 1.0 0.4    "Sweep speed"
//! param tilt    float 0.0 45.0 20.0  "Plane tilt" °
//! param cut     bool  on             "Cutaway"
//! param react   float 0.0 1.0 0.4    "Music"

// A relative of LiDAR · Descent. Drawn from the model itself and not from a G-buffer: the height is
// exact for each pixel, so the lines are sharp at any spacing. The section plane leans by `tilt` and
// moves through the model and back. With `cutaway` what is in front of it goes, and the inside
// shows, its cut faces hatched. Music: a line lights with the band at its height, bass at the floor,
// and a kick sends bright lines up from the floor.
uniform vec3 uBoxLo, uBoxHi;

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

//! pass bg screen clear depth
void main() {
    vec2 uv = vUV;
    vec3 col = stage(uv, uP_react);
    vec2 p;
    if (floorAt(uv, p)) {
        // The line where the section plane meets the floor, in the accent's dim step.
        float d = dot(vec3(p.x, uFloor, p.y), planeN()) - planeD();
        col = mix(col, uA7, (1.0 - clamp(abs(d) / max(fwidth(d), 1e-4), 0.0, 1.0)) * 0.7 * exp(-length(p) * 0.4));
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
// A line `wide` px across where x is whole. Closer together than 3 px, lines become their mean tone:
// a level top would be painted over by one of them.
float isoLine(float x, float fw, float wide) {
    float w = max(fw, 1e-4), d = abs(fract(x - 0.5) - 0.5) / w;
    return clamp(0.5 * wide + 0.5 - d, 0.0, 1.0) * smoothstep(0.5, 0.25, w) * smoothstep(0.0005, 0.004, w);
}
void main() {
    float d = dot(vP, planeN()) - planeD();
    if (uP_cut > 0.5 && d > 0.0) discard;              // the cutaway
    vec3 n = normalize(gl_FrontFacing ? vN : -vN);
    vec3 nv = mat3(uView) * n;
    float lt = clamp(0.15 + 0.85 * max(dot(nv, KEY), 0.0), 0.0, 1.0);
    float rim = 1.0 - abs(nv.z);
    // The body is nearly as dark as the ground: the lines are the picture, brighter toward the light.
    vec3 col = mix(uBg * 0.8, uN4, lt * lt);
    float hgt = (vP.y - uFloor) / uP_spacing, fw = fwidth(hgt);
    float h = heightOf(vP.y);
    float lv = smoothstep(0.35, 1.0, musicLevel(h, uP_react, 0.0));
    float up = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float x = (h - kk.x * 1.4) / 0.06;
        up = max(up, kk.y * exp(-x * x - kk.x * 1.2));
    }
    float hot = clamp(max(lv * 0.8, up * 1.3), 0.0, 1.0);
    // The lines are thin and grey, every fourth is strong and in the
    // accent, as on a map.
    float shade = 0.35 + 0.65 * lt;
    col = mix(col, mix(mix(uN6, uN9, lt), lightInk(0.5 + 0.5 * up), hot), isoLine(hgt, fw, uPx) * mix(0.75, 1.0, max(lt, hot)));
    col = mix(col, lightInk(0.34 + 0.3 * lt + 0.5 * hot), isoLine(hgt / 4.0, fw / 4.0, uPx * 1.5) * mix(shade, 1.0, hot));
    col = mix(col, uN7, smoothstep(0.75, 1.0, rim) * 0.5);
    if (!gl_FrontFacing && uP_cut > 0.5) {
        // Inside, seen through the cut: the section's fill, hatched at 20 degrees in the accent.
        vec2 s = slant(gl_FragCoord.xy / uPx);
        float hatch = line1(abs(fract(s.y / 7.0) - 0.5) * 7.0 * uPx - 0.5);
        col = mix(mix(uBg * 0.8, uA5, 0.10), uA7, hatch * 0.6);
    }
    // The plane's own line where it cuts the surface.
    col = mix(col, uAcc, clamp(1.7 * uPx - abs(d) / max(fwidth(d), 1e-4), 0.0, 1.0));
    // No layers and no noise here: this runs for every layer of a dense model, not once a pixel.
    outColor = stageLit(col);
}
