//! look grain
//! name "Grain"
//! about "Film grain and darker corners."
//! role layer
//! sources feed mesh scene
//! slot 90
//! motion always
//! cost light
//! param grain    float 0.0 1.0 0.4 "Grain"
//! param vignette float 0.0 1.0 0.4 "Dark corners"
//! param react    float 0.0 1.0 0.3 "Music"

// Sensor noise: the 64 x 64 blue-noise tile, moved 24 times a second like film grain. It is added
// in a neutral grey and taken away in equal measure, so the picture's mean stays. The vignette
// darkens the corners more than every effect's own does; a kick opens it for a moment.

//! layer
vec4 layer(vec2 frag) {
    float f = floor(uTime * 24.0);
    vec2 o = floor(vec2(h11(f * 0.731), h11(f * 1.913)) * 64.0);
    float n = blue(frag / max(1.0, floor(uPx + 0.5)) + o) - 0.5;
    float g = uP_grain * 0.14;
    vec2 ndc = frag / uScreen * 2.0 - 1.0;
    float open = 1.0 - 0.6 * musicKick(uP_react);
    float v = 1.0 - uP_vignette * open * smoothstep(0.35, 1.25, dot(ndc, ndc) * 0.62);
    return vec4(uN6 * max(n, 0.0) * g * 2.0, v * (1.0 - max(-n, 0.0) * g * 2.2));
}
