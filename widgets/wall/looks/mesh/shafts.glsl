//! look shafts
//! name "Shafts"
//! about "A light behind the model, with the model's shadow cut out of its beams."
//! sources mesh
//! needs gbuffer
//! scale 0.75
//! motion always
//! cost medium
//! group optics
//! use stage
//! param beams  int   24 240 96      "Beams"
//! param reach  float 0.3 1.5 0.9    "Reach"
//! param haze   float 0.0 1.0 0.4    "Haze"
//! param react  float 0.0 1.0 0.7    "Music"

// Light shafts, marched in screen space at an eighth of the screen's size. From each cell 24 steps
// go towards the lamp, a point behind the model, and ask the G-buffer whether the model is in the
// way. Blue noise shifts the steps, and the screen pass reads the result smoothed: how much of the
// lamp a pixel sees. The lamp sends out `beams` 1 px rays, which the model's shadow cuts. Music:
// the rays are the spectrum, bass straight down, and a kick runs out along them.
// The lamp on the screen (uv): behind the model's middle, a little up and left, drifting.
vec2 lampAt() {
    vec4 c = uProj * (uView * vec4(0.0, mix(uFloor, uTop, 0.6), 0.0, 1.0));
    vec2 at = c.xy / max(c.w, 1e-3) * 0.5 + 0.5;
    return at + vec2(-0.035 + 0.03 * sin(uTime * 0.23), 0.05 + 0.03 * sin(uTime * 0.31 + 1.0)) * uShow;
}

//! pass seen eighth
//! vertex
out vec2 vUV;
flat out vec2 vLamp;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
    vLamp = lampAt();
}
//! fragment
in vec2 vUV;
flat in vec2 vLamp;
void main() {
    vec2 d = vLamp - vUV;
    float j = blue(gl_FragCoord.xy);
    float seen = 0.0;
    for (int i = 0; i < 24; i++) {
        vec2 at = vUV + d * (float(i) + j) / 24.0;
        seen += step(texture(uGbuf, at).w, 0.0);
    }
    outColor = vec4(seen / 24.0);
}

//! pass show screen
//! vertex
out vec2 vUV;
flat out vec2 vLamp;
void main() {
    vec2 p = vec2((gl_VertexID << 1) & 2, gl_VertexID & 2);
    vUV = p;
    gl_Position = vec4(p * 2.0 - 1.0, 0.0, 1.0);
    vLamp = lampAt();
}
//! fragment
in vec2 vUV;
flat in vec2 vLamp;
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    float kk = musicKick(uP_react);
    vec2 asp = vec2(uScreen.x / uScreen.y, 1.0);
    vec2 r = (uv - vLamp) * asp;                    // from the lamp, in screen heights
    float dist = length(r);
    vec3 col;
    if (g.w > 0.0) {
        // The model against the light: dark, with hardly any tones, and a rim where the surface
        // turns towards the lamp at a grazing angle.
        vec4 a = texture(uGaux, uv);
        col = mix(uBg * 0.7, uN4, a.r * a.r);
        vec2 toLamp = normalize(-r + vec2(1e-5));
        vec2 o = outline(uv, g, 46.0 * uPx);
        float rim = max(o.y, o.x) * smoothstep(-0.5, 0.6, dot(normalize(g.xy + vec2(1e-5)), toLamp));
        col = mix(col, uAcc, clamp(rim * 1.3, 0.0, 1.0));
        col = mix(col, uHead, o.x * smoothstep(0.5, 1.0, rim) * (0.35 + 0.65 * kk));
    } else {
        col = mix(uBg, uBg2, uv.y * 0.5);                   // (no floor: the beams are the stage)
        float seen = texture(uPass_seen, uv).r;
        // The compass: bass straight down, treble at the top, the same on both sides.
        float th = atan(r.x, -r.y);
        float lv = 0.2 + 1.3 * musicLevel(abs(th) / PI, uP_react, 0.269);
        float reach = uP_reach * (0.55 + 0.6 * lv) * (1.0 + 0.5 * kk);
        float fall = smoothstep(reach, 0.0, dist);
        // The rays: `beams` around the turn, each a pixel wide, or two close to the lamp.
        float n = float(uP_beams);
        float ph = (th / TAU + 0.5 + uTime * 0.004 * uShow) * n;
        float w = max(fwidth(ph), 1e-4);
        float ray = (1.0 - clamp((abs(fract(ph) - 0.5) - 0.5 * min(w, 0.25)) / w + 0.5, 0.0, 1.0)) * smoothstep(0.9, 0.25, w);
        ray *= 0.45 + 0.55 * h11(floor(ph) * 1.37 + 3.0);              // no two rays alike
        float light = seen * fall;
        // What the lamp played runs out along the rays.
        vec2 was = musicHeard(abs(th) / PI, dist / 1.6, uP_react);
        col = mix(col, uA5, light * uP_haze * (0.5 + 0.5 * lv));
        col = mix(col, lightInk(0.25 + 0.45 * light * lv + 0.5 * was.g), ray * sqrt(light) * clamp(0.45 + 0.6 * lv + was.g, 0.0, 1.0));
        // The lamp itself: a small ring, where it isn't behind the model.
        float ring = line1((dist - 0.012) * uScreen.y);
        col = mix(col, uHead, ring * seen);
    }
    outColor = vec4(finish(col), 1.0);
}
