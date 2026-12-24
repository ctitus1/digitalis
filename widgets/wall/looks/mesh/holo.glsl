//! look holo
//! name "Holo"
//! about "A wireframe hologram, with a band of light climbing through it."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! lod 1                    // the skin from LOD1 (mesh.py skin_lod)
//! cost medium
//! group lines
//! param edges float 0.0 1.0 0.55 "Edge density"
//! param skin  float 0.0 1.0 0.5  "Glow"
//! param band  float 0.0 2.0 1.0  "Band speed"
//! param react float 0.0 1.0 0.6  "Music"

// The passes: the background, the skin's depth alone, the skin as additive fresnel layers, then the
// edges, faint behind the surface and in the accent in front. `edges` chooses how many (mesh.py): 0
// is only the creases over 60 degrees, 1 every edge of LOD1 or as many as the screen holds. Every
// pass works out the scan band and the slices alike, or the layers would come apart. Music: a kick
// moves slices sideways and brightens the lines.
uniform float uTop, uHidden;
uniform float uFloor, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2;      // screen -> floor homography (mesh.py floor_homography)
uniform vec2 uFoot;                 // the model's footprint, half extents in x and z

#ifdef FRAGMENT
// The floor under a pixel: its xz there; false above the horizon, or with the floor off.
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
float vignette() { vec2 n = gl_FragCoord.xy / uScreen * 2.0 - 1.0; return 1.0 - 0.28 * dot(n * 0.75, n * 0.75); }
// The scan band: a slab of height that rises through the model, 6 s from the floor to the top.
float bandAt(float y) {
    float h = max(uTop - uFloor, 1e-3);
    float pos = uFloor - 0.1 * h + fract(uTime * uP_band / 6.0) * 1.2 * h;
    float d = (y - pos) / (0.035 * h);
    return exp(-d * d) + 0.35 * exp(-max(pos - y, 0.0) / (0.12 * h)) * step(y, pos);
}
// Interlace: every other screen row is a little darker.
float interlace() { return 0.88 + 0.12 * step(1.0, mod(gl_FragCoord.y / max(uPx, 1.0), 2.0)); }
#endif
// How far (NDC x) a kick moves the slice at height yn (NDC y) sideways. Every pass has to use this.
// Which slices move is new for each kick.
float kickSlide(float yn) {
    float k = 0.0;
    for (int i = 0; i < 4; i++) {
        vec2 kk = musicKickAt(i, uP_react);
        k = max(k, kk.y * exp(-kk.x * 9.0));
    }
    float slice = floor((yn * 0.5 + 0.5) * 14.0);
    float h = fract(sin(slice * 12.9898 + musicKickId() * 78.233) * 43758.5453);
    return (h > 0.6 ? (h - 0.8) * 0.12 : 0.0) * k;
}


//! pass bg screen clear
void main() {
    vec2 uv = vUV;
    vec3 col = mix(uBg, uBg2, uv.y * 0.5);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.3);
        col = mix(col, uN4, gridLine(p, 0.25) * 0.35 * fade);
        col = mix(col, uA5, gridLine(p, 1.0) * 0.4 * fade);
        float r = length(p);
        float rw = max(fwidth(r), 1e-4);
        col = mix(col, uA5, (1.0 - clamp(abs(r - 1.15) / rw, 0.0, 1.0)) * 0.6 * fade);
    }
    outColor = vec4(finish(col * interlace()), 1.0);
}

//! pass depth screen mesh depth blend=over
//! vertex
layout(location = 0) in vec3 aPos;
void main() {
    vec4 c = uProj * (uView * vec4(aPos, 1.0));
    // A kick moves slices sideways, the same in every pass.
    c.x += kickSlide(c.y / c.w) * c.w;
    gl_Position = c;
}
//! fragment
void main() { outColor = vec4(0.0); }

//! pass glow screen xray blend=add
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec3 vN;
out vec3 vV;
out float vY;
void main() {
    vec4 v = uView * vec4(aPos, 1.0);
    vV = v.xyz;
    vN = mat3(uView) * octDecode(aNrm);
    vY = aPos.y;
    vec4 c = uProj * v;
    c.x += kickSlide(c.y / c.w) * c.w;
    gl_Position = c;
}
//! fragment
in vec3 vN;
in vec3 vV;
in float vY;
void main() {
    float f = 1.0 - abs(dot(normalize(vN), normalize(-vV)));
    float h = max(uTop - uFloor, 1e-3);
    // Contour slices at every 1/24 of the height, through every layer: they give a smooth scan
    // structure.
    float c = (vY - uFloor) / h * 24.0;
    float slice = 1.0 - clamp((0.5 - abs(fract(c) - 0.5)) / max(fwidth(c), 1e-4), 0.0, 1.0);
    float b = bandAt(vY);
    float a = (0.025 + 0.55 * f * f * f) * uP_skin + slice * 0.10 * (0.4 + uP_skin);
    a *= 0.7 + 1.3 * b;
    outColor = vec4(uAcc * a * vignette() * uDim * interlace(), 0.0);
}

//! pass lines screen edges depth blend=over
//! vertex
layout(location = 0) in vec3 aPos;
out float vY;
out float vZ;
void main() {
    vec4 v = uView * vec4(aPos, 1.0);
    vY = aPos.y;
    vZ = -v.z;
    vec4 c = uProj * v;
    c.x += kickSlide(c.y / c.w) * c.w;
    gl_Position = c;
}
//! fragment
in float vY;
in float vZ;
void main() {
    float b = bandAt(vY);
    vec3 col = mix(uA10, uHead, clamp(b, 0.0, 1.0));
    col = mix(col, uA12, clamp(b - 0.6, 0.0, 1.0) * 0.6);
    float a = uHidden > 0.5 ? 0.14 + 0.3 * b : 0.9 + 0.1 * b;
    a *= 1.0 + musicKick(uP_react) * 0.4;
    a = min(a, 1.0) * interlace();
    outColor = vec4(col * a * vignette() * uDim, a);
}
