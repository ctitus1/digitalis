//! look slit
//! name "Slit"
//! about "Each part of the picture shows a different moment, so movement turns into ribbons."
//! sources feed mesh
//! needs image
//! scale 0.5
//! history 32 0.5
//! motion clip
//! cost light
//! group glitch
//! use tone
//! param axis  enum  x,y,radial,luma x "Split by"
//! param depth int   4 32 24          "Frames"
//! param react float 0.0 1.0 0.4      "Music"

// A pixel shows the frame that is as old as its place along the axis: now at the left and `depth`
// frames ago at the right, or by the distance from the centre, or by brightness. The frames are
// uPast, a quarter of the screen's size, and it blends between two of them. The clip's own hues
// would be a second accent, so colour says how old a pixel is: greys for now, the accent for the
// past. Music: a kick sends a ripple of fresh frames along the axis.

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    float a = uP_axis < 0.5 ? uv.x : uP_axis < 1.5 ? 1.0 - uv.y
            : uP_axis < 2.5 ? clamp(length((uv - 0.5) * vec2(uScreen.x / uScreen.y, 1.0)) * 1.25, 0.0, 1.0)
            : src(uv).a;
    float ripple = musicRing(a * 10.0, 8.0, 0.6, 3.0, uP_react);
    float age = clamp(a * (uP_depth - 1.0) * (1.0 - 0.6 * ripple), 0.0, uP_depth - 1.0);
    float l = mix(past(uv, floor(age)).a, past(uv, floor(age) + 1.0).a, fract(age));
    float old = age / max(uP_depth - 1.0, 1.0);
    float x = deepen(l);
    vec3 col = mix(slate(0.02 + 0.95 * x), tone(0.03 + x), smoothstep(0.05, 0.6, old));
    col = mix(col, uHead, 0.35 * min(ripple, 1.0) * x);
    outColor = vec4(finish(col), 1.0);
}
