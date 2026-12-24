//! look kaleido
//! name "Kaleido"
//! about "The middle of the picture, folded between mirrors and turning slowly."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion always
//! cost light
//! group optics
//! param segments int   3 16 8      "Segments"
//! param spin     float 0.0 1.0 0.3 "Spin"
//! param zoom     float 0.5 2.0 1.0 "Zoom"
//! param react    float 0.0 1.0 0.4 "Music"

// The picture's middle, folded in polar coordinates into `segments` mirrored wedges around the
// screen's centre. It turns once in two minutes by default, in forty seconds at the fastest. Music:
// the low mids turn it faster (musicClock), and a kick is a ripple that leaves the centre.

//! pass show screen
void main() {
    vec2 c = (gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y;
    float r = length(c), a = atan(c.y, c.x) + musicClock(0.3, uP_react) * uP_spin * 0.15;
    float seg = TAU / uP_segments;
    a = mod(a, seg);
    a = min(a, seg - a);                                // the mirror in each wedge
    float z = uP_zoom * (1.0 + 0.12 * musicRing(r, 0.8, 0.08, 2.5, uP_react));
    vec2 q = vec2(cos(a), sin(a)) * r / z;
    vec2 uv = 0.5 + q * vec2(uSrcSize.y / uSrcSize.x, 1.0);
    uv = abs(mod(uv + 1.0, 2.0) - 1.0);                 // (mirrored past the edges)
    float l = srcLod(uv, 0.0).a;
    vec3 col = cmap(0.06 + 0.9 * l);
    outColor = vec4(finish(col), 1.0);
}
