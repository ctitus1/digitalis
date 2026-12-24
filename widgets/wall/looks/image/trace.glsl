//! look trace
//! name "Trace"
//! about "An oscilloscope draws the outlines, and whatever moves leaves a tail."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion clip
//! cost medium
//! group lines
//! param gain    float 0.2 3.0 1.2 "Brightness"
//! param persist float 0.0 1.0 0.3 "Persistence"
//! param grid    bool  on          "Grid"
//! param react   float 0.0 1.0 0.5 "Music"

// An oscilloscope in X-Y mode: the beam writes the picture's edges (a Sobel of the working image).
// Its phosphor fades slowly, so what moves draws a tail. Behind it is the graticule, a division for
// each tenth of the height. Music: the treble shakes the beam sideways, the bass raises the gain,
// and a kick's ring overdrives the strokes that it crosses.

//! pass edges feedback
void main() {
    vec2 px = 1.0 / uRes, uv = gl_FragCoord.xy * px;
    uv.x += (h11(floor(gl_FragCoord.y * 0.5) + floor(uTime * 50.0)) - 0.5) * 0.004 * musicLevel(1.0, uP_react, 0.0);
    // Sobel in four bilinear taps, each the mean of 2 x 2 texels of the first mip: outlines, not
    // every blade of grass.
    float a = srcLod(uv + vec2(-px.x, px.y), 1.0).a, b = srcLod(uv + vec2(px.x, px.y), 1.0).a;
    float c = srcLod(uv + vec2(-px.x, -px.y), 1.0).a, d = srcLod(uv + vec2(px.x, -px.y), 1.0).a;
    float e = length(vec2((b + d) - (a + c), (a + b) - (c + d)));
    float kick = musicRing(length((gl_FragCoord.xy / uRes - 0.5) * vec2(uRes.x / uRes.y, 1.0)), 1.0, 0.12, 2.0, uP_react);
    float gain = uP_gain * (1.0 + 0.6 * musicLevel(0.0, uP_react, 0.0) + 1.5 * kick);
    // Faint edges are left out, or the texture of grass would light the whole tube.
    float beam = 1.0 - exp(-max(e - 0.09, 0.0) * 5.0 * gain);
    // What fades in a frame goes from a half to 3.5 % in equal ratios, so that the glow's length
    // grows in even steps along the slider.
    float keep = perFrame(1.0 - 0.5 * pow(0.07, uP_persist));       // (as long in seconds at any frame rate)
    float was = texture(uPrev, gl_FragCoord.xy * px).r;
    outColor = vec4(max(beam, was * keep), beam, 0.0, 1.0);
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec2 e = texture(uPass_edges, uv).rg;
    vec3 col = mix(uBg, uBg2, vUV.y * 0.5);
    if (uP_grid > 0.5) {
        // Ten square divisions up the screen, with ticks at each fifth of one on the two centre
        // lines.
        float div = uScreen.y / 10.0;
        vec2 g = (gl_FragCoord.xy - 0.5 * uScreen) / div;
        vec2 dl = abs(fract(g - 0.5) - 0.5) * div;
        col = mix(col, uN3, max(line1(dl.x), line1(dl.y)) * 0.9);
        vec2 dt = abs(fract(g * 5.0 - 0.5) - 0.5) * div / 5.0;
        float tick = max(line1(dt.x) * step(abs(g.y) * div, 4.0 * uPx), line1(dt.y) * step(abs(g.x) * div, 4.0 * uPx));
        col = mix(col, uN5, tick);
    }
    float glow = e.r, now = e.g;
    vec3 beam = mix(uA7, uAcc, smoothstep(0.0, 0.45, glow));
    beam = mix(beam, uHead, smoothstep(0.35, 0.9, now));
    beam = mix(beam, uFg, smoothstep(0.85, 1.0, now) * 0.6);
    col = mix(col, beam, smoothstep(0.02, 0.5, glow));
    outColor = vec4(finish(col), 1.0);
}
