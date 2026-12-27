//! look react
//! name "React"
//! about "A chemical pattern that grows like coral, wherever the picture is bright."
//! sources feed mesh
//! needs image
//! scale 0.2
//! motion always
//! cost heavy
//! group flow
//! param growth float 0.0 1.0 0.5 "Growth"
//! param detail float 0.0 1.0 0.25 "Detail"
//! param react  float 0.0 1.0 0.6 "Music"

// Gray-Scott: U is fed in everywhere, V eats it (U + 2V -> 3V) and dies off. The clip sets both
// rates, so its bright parts are fertile, its dark ones barren, and the culture follows the picture
// a little behind. There are eight steps a frame, a pass for each; the first reads the last one's
// result of the frame before. The state is 1 - U and V, so that a new, empty texture is barren.
// Music: the bass raises the feed, and a kick drops seeds.

#ifdef FRAGMENT
// How fertile the picture's lightness makes a place. It is measured against the picture's own mean,
// the last mip: on a fixed scale a dim photo grew a few lonely spots, and a snowfield one solid mat.
float fertile(float a) {
    float mean = clamp(srcLod(vec2(0.5), 16.0).a, 0.2, 0.7);
    return smoothstep(mean * 0.45, mean * 1.5, a);
}
vec4 rdStep(sampler2D st) {
    vec2 px = 1.0 / uRes;
    vec2 uv = gl_FragCoord.xy * px;
    vec4 c = texture(st, uv);
    // A 9-point Laplacian: the 5-point one grows square corals.
    vec2 lap = -c.rg;
    lap += 0.2 * (texture(st, uv + vec2(px.x, 0.0)).rg + texture(st, uv - vec2(px.x, 0.0)).rg
                  + texture(st, uv + vec2(0.0, px.y)).rg + texture(st, uv - vec2(0.0, px.y)).rg);
    lap += 0.05 * (texture(st, uv + px).rg + texture(st, uv - px).rg
                   + texture(st, uv + vec2(px.x, -px.y)).rg + texture(st, uv + vec2(-px.x, px.y)).rg);
    float U = 1.0 - c.r, V = c.g;
    float l = fertile(src(uv).a);
    float grow = clamp(0.25 + 0.75 * uP_growth + 0.5 * musicLevel(0.0, uP_react, 0.0) + 0.06 * sin(uTime * 0.37), 0.0, 1.2);
    // (feed, kill): from spots that divide slowly (0.037, 0.0625) to mazes that fill a space in a
    // second (0.027, 0.055). Nothing lives at the dark end.
    float F = mix(0.008, mix(0.037, 0.027, grow), l);
    float K = mix(0.074, mix(0.0625, 0.055, grow), l);
    // Below about 0.7 a branch is only four texels wide, and the culture grows square.
    float D = mix(1.0, 0.72, uP_detail);
    float uvv = U * V * V;
    // Two time units a step, so that the culture keeps up with a clip. At three its fronts grow
    // square.
    const float DT = 2.0;
    U += DT * (D * 0.21 * -lap.r - uvv + F * (1.0 - U));
    V += DT * (D * 0.105 * lap.g + uvv - (F + K) * V);
    // Seeds are blobs of 5 x 5, because smaller ones die. They come along the picture's edges where
    // a shape has just arrived, a few elsewhere, and many on a kick.
    vec2 cell = floor(gl_FragCoord.xy / 5.0);
    float fresh = 1.0 - c.b;                                 // (.b marks a state written before)
    float edge = smoothstep(0.04, 0.2, abs(l - fertile(srcLod(uv, 3.0).a)));
    // In silence only where the ground around can feed them: on dim or finely textured ground one
    // would pop up, live for half a second and leave a hole for the next.
    float feeds = smoothstep(0.55, 0.75, fertile(srcLod(uv, 3.0).a));
    float rate = (0.0015 + 0.012 * edge) * feeds + 0.03 * musicKick(uP_react);
    float round_ = 1.0 - smoothstep(1.2, 2.4, length(gl_FragCoord.xy - (cell + 0.5) * 5.0));
    float seed = step(1.0 - rate, h21(cell + floor(uTime * 20.0) * 7.13)) * step(0.25, l) * step(V, 0.1) * round_;
    V = max(V, 0.5 * seed);
    U = min(U, 1.0 - 0.5 * seed);
    // A new texture starts with blobs of the culture's size all over the fertile parts, so that its
    // first frame is already the picture.
    float start = fresh * smoothstep(0.52, 0.62, vnoise(gl_FragCoord.xy * 0.24)) * step(0.25, l) * feeds;
    V = max(V, 0.35 * start);
    U = min(U, 1.0 - 0.6 * start);
    return vec4(1.0 - clamp(U, 0.0, 1.0), clamp(V, 0.0, 1.0), 1.0, 1.0);
}
#endif

//! pass a work float
void main() { outColor = rdStep(uPass_h); }
//! pass b work float
void main() { outColor = rdStep(uPass_a); }
//! pass c work float
void main() { outColor = rdStep(uPass_b); }
//! pass d work float
void main() { outColor = rdStep(uPass_c); }
//! pass e work float
void main() { outColor = rdStep(uPass_d); }
//! pass f work float
void main() { outColor = rdStep(uPass_e); }
//! pass g work float
void main() { outColor = rdStep(uPass_f); }
//! pass h work float
void main() { outColor = rdStep(uPass_g); }

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec2 t = 1.0 / uSrcSize;
    float v = texture(uPass_h, uv).g;
    vec2 g = vec2(texture(uPass_h, uv + vec2(t.x, 0.0)).g, texture(uPass_h, uv + vec2(0.0, t.y)).g) - v;
    float l = src(uv).a;
    float body = smoothstep(0.1, 0.22, v);
    // Lit from the upper left, like the theme's panels.
    float lit = clamp(0.5 + dot(g, vec2(-1.0, 1.0)) * 7.0, 0.0, 1.0);
    // The picture itself, dim in graphite: without it nobody can tell what the culture grows on.
    vec3 ground = mix(uBg, uBg2, vUV.y * 0.6) + (uN7 - uBg) * l * 0.8;
    vec3 col = mix(ground, accentRamp(0.22 + 0.5 * lit + 0.25 * v), body);
    col = mix(col, uHead, body * smoothstep(0.72, 1.0, lit) * 0.7);
    col *= 1.0 - 0.3 * smoothstep(0.04, 0.1, v) * (1.0 - body);        // a shadow round each body
    outColor = vec4(finish(col), 1.0);
}
