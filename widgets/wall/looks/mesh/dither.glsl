//! look dither
//! name "Dither"
//! about "Shaded in dots. Set to SURFACE, they turn with the model."
//! sources mesh
//! needs gbuffer
//! scale 0.5
//! motion none
//! cost light
//! group print
//! param pixel   int   1 4 2                      "Pixel size"
//! param method  enum  surface,blue,bayer blue "Method"
//! param bias    float -0.3 0.3 0.0               "Ink coverage"
//! param ink     enum  accent,fg accent           "Ink"
//! param outline bool  on                         "Outline"
//! param react   float 0.0 1.0 0.0                "Music"

// DITHER for a model (looks/image/dither.glsl is for a video), from the G-buffer. A cell of `pixel`
// px takes the model's light at its centre and is ink above its threshold. With `surface` the
// threshold is blue noise fixed to the model: the surface point under the cell, projected on the
// plane its normal faces most, picks the noise texel. So the pattern turns with the model, but a
// cell flips each time another patch comes under it, and a turning model boils. `blue` and `bayer`
// are fixed to the screen, and calm. Outlines are jumps in depth between cells.
uniform float uFloor, uFloorOn;
uniform vec3 uFH0, uFH1, uFH2;
uniform vec2 uFoot;

#ifdef FRAGMENT
bool floorAt(vec2 uv, out vec2 xz) {
    vec3 q = vec3(uv * 2.0 - 1.0, 1.0);
    float w = dot(uFH2, q);
    xz = vec2(dot(uFH0, q), dot(uFH1, q)) / w;
    return uFloorOn > 0.5 && w > 0.0;
}
float gridLine(vec2 g, float spacing) {
    vec2 c = g / spacing;
    vec2 w = max(fwidth(c), vec2(1e-4));
    vec2 a = abs(fract(c - 0.5) - 0.5) / w;
    return (1.0 - clamp(min(a.x, a.y), 0.0, 1.0)) * (1.0 - smoothstep(0.12, 0.45, max(w.x, w.y)));
}
// The point under a G-buffer texel, in the model's space: the view position from the depth, then
// back.
vec3 surfacePoint(vec2 uv, float z) {
    vec4 v = uInvProj * vec4(uv * 2.0 - 1.0, 1.0, 1.0);
    vec3 view = v.xyz / v.w;
    view *= z / max(-view.z, 1e-5);
    return transpose(mat3(uView)) * (view - uView[3].xyz);
}
#endif

//! pass show screen
void main() {
    float p = max(1.0, floor(uP_pixel * uPx + 0.5));        // (whole pixels: looks/image/dither.glsl has the reason)
    vec2 cell = floor(gl_FragCoord.xy / p);
    vec2 uv = (cell + 0.5) * p / uScreen;
    vec4 g = texture(uGbuf, uv);
    vec4 a = texture(uGaux, uv);
    vec3 ink = uP_ink < 0.5 ? uAcc : uFg;
    float k = musicKick(uP_react) * 0.25;
    float on;
    if (g.w <= 0.0) {
        // Paper, with the floor's grid as sparse ink that fades with the distance.
        vec2 fp;
        float l = 0.0;
        if (floorAt(uv, fp)) l = (gridLine(fp, 0.25) * 0.25 + gridLine(fp, 1.0) * 0.6) * exp(-length(fp) * 0.3);
        on = step(blue(cell) * 0.98 + 0.01, l);
    } else {
        vec3 nw = transpose(mat3(uView)) * g.xyz;
        // The key light gives the form. The rim and the sky only lift the edge of the shaded side.
        float light = 0.92 * pow(a.r, 1.35) + 0.3 * pow(a.g, 3.0) + 0.06 * (0.5 + 0.5 * nw.y);
        light = pow(clamp(light, 0.0, 1.0), exp2(-3.0 * uP_bias));      // (bent, not added to: as for a video)
        float th;
        if (uP_method < 0.5) {
            // A noise texel for each patch of the surface. A patch is as large as the cell at the
            // model's distance: one size for the whole frame, so it changes only when the camera
            // moves closer or away.
            vec3 sp = surfacePoint(uv, g.w);
            vec3 an = abs(nw);
            vec2 suv = an.x > an.y && an.x > an.z ? sp.yz : an.y > an.z ? sp.xz : sp.xy;
            float dist = length(uView[3].xyz);
            float patchSize = p / uScreen.y * 2.0 * dist / uProj[1][1];
            // The patches are laid like bricks, each row and column shifted by its own fraction. On
            // a square grid their sides line up, and whole columns of cells flip at once as the
            // camera turns: stripes that crawl over the model.
            vec2 q = suv / patchSize;
            q.x += h11(floor(q.y) * 0.731 + 3.1);
            q.y += h11(floor(q.x) * 0.613 + 7.7);
            th = blue(floor(q) + (an.x > an.y && an.x > an.z ? 17.0 : an.y > an.z ? 41.0 : 0.0));
        } else {
            th = uP_method < 1.5 ? blue(cell) : bayer8(cell);
        }
        on = step(th * 0.98 + 0.01, light + k);
        if (uP_outline > 0.5) {
            // A neighbouring cell well behind, or off the model: this is the outline.
            vec2 o = vec2(p) / uScreen;
            vec4 z4 = vec4(texture(uGbuf, uv + vec2(o.x, 0.0)).w, texture(uGbuf, uv - vec2(o.x, 0.0)).w,
                           texture(uGbuf, uv + vec2(0.0, o.y)).w, texture(uGbuf, uv - vec2(0.0, o.y)).w);
            z4 = mix(vec4(1e4), z4, step(vec4(1e-6), z4));
            vec4 jump = (z4 - g.w) / max(g.w, 1e-3);
            if (max(max(jump.x, jump.y), max(jump.z, jump.w)) > 0.04) on = 1.0;
        }
    }
    outColor = vec4(finish(mix(uBg, ink, on)), 1.0);
}
