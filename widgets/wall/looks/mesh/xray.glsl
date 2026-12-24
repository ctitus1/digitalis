//! look xray
//! name "X-ray"
//! about "See-through, and brighter wherever surfaces overlap."
//! sources mesh
//! needs geometry
//! scale 1.0
//! motion none
//! lod 1                    // the skin from LOD1 (mesh.py skin_lod)
//! cost light
//! group solid
//! param strength float 0.2 2.0 1.0 "Brightness"
//! param falloff  float 0.5 4.0 1.8 "Edge fade"
//! param react    float 0.0 1.0 0.4 "Music"

// Every layer of the surface adds its fresnel, bright edge-on and faint face-on, without a depth
// test or culling. So the layers add up where the model folds or overlaps itself. The background is
// the floor's grid in the greys.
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
#endif


//! pass layers work xray blend=add float clear
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec3 vN;
out vec3 vV;
void main() {
    vec4 v = uView * vec4(aPos, 1.0);
    vV = v.xyz;
    vN = mat3(uView) * octDecode(aNrm);
    gl_Position = uProj * v;
}
//! fragment
in vec3 vN;
in vec3 vV;
void main() {
    // Each layer adds its light, in a float target, so nothing clips.
    float f = pow(1.0 - abs(dot(normalize(vN), normalize(-vV))), uP_falloff);
    outColor = vec4(0.035 + 0.16 * f, 0.0, 0.0, 0.0);
}

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec3 col = mix(uBg, uBg2, uv.y * 0.55);
    vec2 p;
    if (floorAt(uv, p)) {
        float fade = exp(-length(p) * 0.25);
        col = mix(col, uN4, gridLine(p, 0.25) * 0.45 * fade);
        col = mix(col, uN6, gridLine(p, 1.0) * 0.55 * fade);
    }
    // The sum goes through the mode's colormap, which keeps the one hue. Added straight to the
    // screen, the accent's red would clip first and turn yellow.
    float k = 1.0 + musicKick(uP_react) * 0.4;           // (at 0.8 the whole model flashed on every beat)
    float I = 1.0 - exp(-texture(uPass_layers, uv).r * uP_strength * k * 2.4);
    col = mix(col, cmap(0.32 + 0.66 * I), smoothstep(0.0, 0.25, I) * (0.35 + 0.65 * I));
    outColor = vec4(finish(col), 1.0);
}
