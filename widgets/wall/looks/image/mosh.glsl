//! look mosh
//! name "Mosh"
//! about "New frames push the old picture about instead of replacing it, so one shot melts into the next."
//! sources feed
//! needs image
//! scale 0.25
//! history 2 1.0
//! motion always
//! cost medium
//! group flow
//! param hold    float 0.0 1.0 0.8 "Hold"
//! param flow    float 0.0 2.0 1.0 "Smear"
//! param react   float 0.0 1.0 0.6 "Music"

// Like a stream whose keyframes were cut out: the old picture stays and is moved along the clip's
// motion, the change in lightness over its gradient (normal flow). A keyframe brings the clip back
// clean every `hold` seconds. Music: kicks are keyframes too, the strongest first. At full every
// kick is one and the clock's stop; at 0 there is only the clock.

// A keyframe lasts a tenth of a second, so that at 30 fps it is never missed. A kick's strength is
// 0.65 to 1: at full Music all of them pass, at half the stronger half.
float keyframe() {
    float onKick = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);              // (its strength is already times Music)
        onKick = max(onKick, step(kk.x, 0.1) * step(0.001, kk.y) * step(uP_react * mix(1.01, 0.62, uP_react), kk.y));
    }
    float clock = step(mod(uTime, mix(1.5, 9.0, uP_hold)), 0.1) * (1.0 - music(uP_react));
    return max(onKick, clock);
}

//! pass moshed feedback
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec2 t = 1.0 / uSrcSize;
    float now = src(uv).a, was = past(uv, 1.0).a;
    vec2 g = vec2(src(uv + vec2(t.x, 0.0)).a - src(uv - vec2(t.x, 0.0)).a,
                  src(uv + vec2(0.0, t.y)).a - src(uv - vec2(0.0, t.y)).a) * 0.5;
    vec2 v = -(now - was) * g / (dot(g, g) + 0.002);    // px of motion, along the gradient
    v = clamp(v, -6.0, 6.0) * uP_flow;
    vec4 prev = texture(uPrev, uv - v * t * uNewFrame);
    // A keyframe, or else a trickle of the new frame.
    float key = keyframe();
    float trickle = mix(0.25, 0.01, uP_hold);
    vec4 fresh = src(uv);
    outColor = prev.a == 0.0 && prev.r == 0.0 ? fresh : mix(prev, fresh, max(key, trickle * uNewFrame));
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec4 m = texture(uPass_moshed, uv);
    float drift = smoothstep(0.03, 0.2, abs(m.a - src(uv).a));
    vec3 col = mix(mix(uBg, uFg, 0.06 + 0.8 * m.a), cmap(m.a), 0.2 + 0.8 * drift);
    outColor = vec4(finish(col), 1.0);
}
