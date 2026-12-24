//! look mosh
//! name "Mosh"
//! about "New frames push the old picture about instead of replacing it, so one shot melts into the next."
//! sources feed
//! needs image
//! scale 0.4
//! history 2 1.0
//! motion always
//! cost medium
//! group flow
//! use tone
//! param hold    float 0.0 1.0 0.8 "Hold"
//! param flow    float 0.0 2.0 1.0 "Smear"
//! param react   float 0.0 1.0 0.6 "Music"

// Like a stream whose keyframes were cut out: the old picture stays and is moved along the clip's
// motion, the change in lightness over its gradient (normal flow). As in a real stream the motion is
// one for each block, in whole pixels, so the picture tears into blocks and never blurs. A keyframe brings the clip back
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

const float BLOCK = 12.0;               // px of the working image

//! pass moshed feedback
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec2 t = 1.0 / uSrcSize;
    vec2 block = floor(gl_FragCoord.xy / BLOCK), top = vec2(0.0);
    float weight = 1e-4;
    for (int i = 0; i < 9; i++) {                       // the block's motion, from nine places in it
        vec2 at = (block + (vec2(float(i % 3), float(i / 3)) + 0.5) / 3.0) * BLOCK * t;
        vec2 g = vec2(srcLod(at + vec2(2.0 * t.x, 0.0), 1.0).a - srcLod(at - vec2(2.0 * t.x, 0.0), 1.0).a,
                      srcLod(at + vec2(0.0, 2.0 * t.y), 1.0).a - srcLod(at - vec2(0.0, 2.0 * t.y), 1.0).a) * 0.25;
        top += -(srcLod(at, 1.0).a - past(at, 1.0).a) * g;
        weight += dot(g, g);
    }
    vec2 v = clamp(top / weight * 2.0, -9.0, 9.0) * uP_flow * (1.0 + 1.5 * musicKick(uP_react));
    v = floor(v + h22(block + fract(uTime * 3.17) * 61.0));     // whole pixels, right on average
    vec4 prev = texture(uPrev, uv - v * t * uNewFrame);
    // A keyframe, or else a trickle of the new frame.
    float key = keyframe();
    float trickle = mix(0.25, 0.01, uP_hold);
    vec4 fresh = src(uv);
    // A kick brings back three quarters of the blocks, in patches, so the beat leaves a mosaic of then
    // and now. The clock's keyframe brings back all.
    vec2 patch_ = floor(block / 3.0);
    bool all_ = music(uP_react) < 0.01;
    key *= all_ ? 1.0 : step(h21(patch_ + musicKickId() * 71.0), 0.75);
    outColor = prev.a == 0.0 && prev.r == 0.0 ? fresh : mix(prev, fresh, max(key, trickle * uNewFrame));
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec4 m = texture(uPass_moshed, uv);
    float drift = smoothstep(0.02, 0.16, abs(m.a - src(uv).a));
    float x = deepen(m.a);
    vec3 col = mix(slate(0.02 + 0.9 * x), tone(0.14 + 0.9 * x), drift);
    outColor = vec4(finish(col), 1.0);
}
