//! look xray
//! name "X-ray"
//! about "See-through, and brighter wherever surfaces overlap."
//! sources mesh
//! needs geometry
//! scale 1.0
//! motion none
//! lod 1                    // the skin from LOD1 (mesh.py skin_lod)
//! cost medium
//! group solid
//! use stage
//! param strength float 0.2 2.0 1.0 "Brightness"
//! param falloff  float 0.5 4.0 1.8 "Edge fade"
//! param react    float 0.0 1.0 0.4 "Music"

// Every layer of the surface adds its fresnel, bright edge-on and faint face-on, without a depth
// test or culling. So the layers add up where the model folds or overlaps itself. The sum goes from
// the dark through the accent, and only the densest places reach its bright end. Music: a kick is
// a bright slice that climbs the model, and each height is as bright as its band.

//! pass layers work xray blend=add float clear
//! vertex
layout(location = 0) in vec3 aPos;
layout(location = 1) in vec2 aNrm;
out vec3 vN;
out vec4 vV;
void main() {
    vec4 v = uView * vec4(aPos, 1.0);
    vV = vec4(v.xyz, heightOf(aPos.y));
    vN = mat3(uView) * octDecode(aNrm);
    gl_Position = uProj * v;
}
//! fragment
in vec3 vN;
in vec4 vV;
void main() {
    // Each layer adds its light, in a float target, so nothing clips.
    float f = pow(1.0 - abs(dot(normalize(vN), normalize(-vV.xyz))), uP_falloff + 0.7);
    f *= roundness(vN);
    float slice = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float x = (vV.w - kk.x * 1.5) / 0.03;
        slice += kk.y * exp(-x * x - kk.x * 1.2);
    }
    float lv = 0.8 + 0.7 * smoothstep(0.35, 1.0, musicLevel(vV.w, uP_react, 0.0));
    outColor = vec4((0.016 + 0.24 * f) * lv + slice * (0.09 + 0.3 * f), 0.0, 0.0, 0.0);
}

//! pass show screen
void main() {
    vec3 col = stage(vUV, uP_react);
    float sum = texture(uPass_layers, vUV).r * uP_strength;
    float I = sum / (sum + 0.42);
    I = I * (1.0 - 0.2 * I);
    // Greys where little adds up, then the accent.
    vec3 ink = mix(mix(uN5, uA7, 0.45), lightInk(1.1 * I), smoothstep(0.08, 0.4, I));
    col = mix(col, ink, smoothstep(0.0, 0.62, I));
    outColor = vec4(finish(col), 1.0);
}
