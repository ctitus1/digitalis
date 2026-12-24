//! look wax
//! name "Wax"
//! about "Wax with a light inside, brightest where it's thin."
//! sources mesh
//! needs gbuffer
//! scale 0.75
//! motion always
//! lod 1                    // the back faces from LOD1 (mesh.py skin_lod): thickness needs no detail
//! cost medium
//! group solid
//! use stage
//! param density float 0.5 8.0 4.0  "Density"
//! param light   float 0.0 1.5 1.0  "Inner light"
//! param gloss   float 0.0 1.0 0.5  "Gloss"
//! param react   float 0.0 1.0 0.6  "Music"

// The thickness is measured: the back faces are drawn into a half-size depth, and the wax is what
// lies between that and the G-buffer's front depth. Light inside the model leaves it by Beer's law,
// exp(-thickness x density): an ear glows in the head colour, a limb in the accent, the body hardly
// at all. In silence the lamp breathes and a slow pulse climbs the model. Music: the lamp follows
// the bass, and a kick is a pulse from the floor to the top.

//! pass back half mesh depth float clear
//! vertex
layout(location = 0) in vec3 aPos;
out float vZ;
void main() {
    vec4 v = uView * vec4(aPos, 1.0);
    vZ = -v.z;
    gl_Position = uProj * v;
}
//! fragment
in float vZ;
void main() {
    if (gl_FrontFacing) discard;
    outColor = vec4(vZ, 1.0, 0.0, 1.0);             // (g: there is a back face here)
}

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    vec3 col;
    float m = music(uP_react);
    // The lamp: breathing, or the bass.
    float lamp = uP_light * (0.55 + 0.9 * musicLevel(0.0, uP_react, (0.25 + 0.2 * sin(uTime * 0.9)) / 0.9));
    if (g.w <= 0.0) {
        col = stage(uv, uP_react);
        vec2 p;
        if (floorAt(uv, p)) {
            // The lamp's light on the floor around the model's foot.
            vec2 q = p / max(uFoot * 1.6, vec2(0.05));
            col = mix(col, uA5, exp(-dot(q, q) * 1.2) * 0.35 * min(lamp, 1.2));
        }
    } else {
        vec4 a = texture(uGaux, uv);
        // The half-size depth is read smoothed. r / g is the mean of the texels that have a back
        // face, so the model's edge doesn't seem thin. Where there is none, in an open mesh, the
        // wax counts as thick.
        vec2 bk = texture(uPass_back, uv).rg;
        float thick = bk.g > 0.3 ? max(bk.r / bk.g - g.w, 0.0) : 1.0;
        // A ray that grazes the surface crosses little wax however thick the part is. So the
        // thickness is taken along the normal: thin parts glow, outlines don't.
        thick /= max(1.0 - a.g, 0.18);
        // None where the surface turns away. Every silhouette is thin at its edge, and its
        // half-size back depth is a blend there: the outline would glow in a ragged fringe that
        // crawls as the model turns.
        vec2 o = outline(uv, g, 5.0 * uPx);
        float through = exp(-thick * uP_density) * (1.0 - smoothstep(0.7, 0.92, a.g)) * (1.0 - o.y);
        // The lamp hangs in the model's middle: far parts get less of it, however thin they are.
        vec4 away = vec4((uv * 2.0 - 1.0) * g.w / vec2(uProj[0][0], uProj[1][1]), -g.w, 1.0) - uView * vec4(0.0, mix(uFloor, uTop, 0.45), 0.0, 1.0);
        through *= 0.12 + 0.88 * exp(-dot(away.xyz, away.xyz) * 0.9);
        // A pulse of light that climbs the model, slowly by itself, and one for every kick.
        float pulse = exp(-pow((a.a - fract(uTime * 0.11)) / 0.07, 2.0)) * 0.5 * (1.0 - m);
        for (int k = 0; k < 4; k++) {
            vec2 kk = musicKickAt(k, uP_react);
            pulse += kk.y * exp(-pow((a.a - kk.x * 1.6) / 0.09, 2.0) - kk.x * 1.5);
        }
        float inner = clamp(through * lamp * (1.0 + 1.6 * pulse) + 0.12 * pulse * lamp, 0.0, 1.0);
        vec3 nw = transpose(mat3(uView)) * g.xyz;
        float wrap = clamp(0.1 + 0.6 * a.r + 0.3 * (0.5 + 0.5 * nw.y), 0.0, 1.0);
        col = mix(uBg * 0.8, uN5, wrap * wrap);
        // The light that comes through: the accent's dark step for a little, the head where the wax
        // is thin.
        vec3 glow = inner < 0.4 ? mix(uA5, uA7, inner / 0.4) : lightInk((inner - 0.4) * 1.3 + 0.1);
        col = mix(col, glow, smoothstep(0.02, 0.6, inner) * 0.92);
        vec3 hv = normalize(KEY + vec3(0.0, 0.0, 1.0));
        col = mix(col, uFg, pow(max(dot(g.xyz, hv), 0.0), 48.0) * 0.4 * uP_gloss);
        col = mix(col, uA7, o.x * 0.8);
    }
    outColor = vec4(finish(col), 1.0);
}
