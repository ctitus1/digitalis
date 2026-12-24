//! look kaleido
//! name "Kaleido"
//! about "The middle of the picture, folded between mirrors and turning slowly."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion always
//! cost medium
//! group optics
//! use tone
//! param segments int   3 16 8      "Segments"
//! param spin     float 0.0 1.0 0.3 "Spin"
//! param zoom     float 0.5 2.0 1.0 "Zoom"
//! param react    float 0.0 1.0 0.4 "Music"

// The picture's middle, folded in polar coordinates into `segments` mirrored wedges around the
// screen's centre. It turns once in two minutes by default, in forty seconds at the fastest. A second,
// larger fold turns the other way behind it, and shows where the first is dark: a well, not a flat
// pattern. Music: the low mids turn it faster (musicClock), and a kick is a ripple of light that
// leaves the centre.

//! pass show screen
float fold(vec2 c, float turn, float zoom) {            // the picture's lightness in one kaleidoscope
    float r = length(c), a = atan(c.y, c.x) + turn, seg = TAU / uP_segments;
    a = mod(a, seg);
    a = min(a, seg - a);                                // the mirror in each wedge
    vec2 uv = 0.5 + vec2(cos(a), sin(a)) * r / zoom * vec2(uSrcSize.y / uSrcSize.x, 1.0);
    return srcLod(abs(mod(uv + 1.0, 2.0) - 1.0), 0.0).a;            // (mirrored past the edges)
}
void main() {
    vec2 c = (gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y;
    float r = length(c), turn = musicClock(0.3, uP_react) * uP_spin * 0.15;
    float wave = musicRing(r, 0.8, 0.08, 2.5, uP_react), zoom = uP_zoom * (1.0 + 0.12 * wave);
    float front = deepen(fold(c, turn, zoom)), back = deepen(fold(c, 0.4 - 0.6 * turn, zoom * 1.9));
    float x = front * mix(0.55, 1.0, smoothstep(0.1, 0.5, front)) * (1.0 + 0.6 * wave);
    vec3 col = slate(0.03 + 0.42 * back) * (0.45 + 0.55 * smoothstep(0.0, 0.9, r));
    col = mix(col, tone(0.06 + x), smoothstep(0.02, 0.16, x));
    outColor = vec4(finish(col), 1.0);
}
