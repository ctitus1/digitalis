//! look detect
//! name "Detect"
//! about "The video in greys, with a numbered box on whatever moves."
//! sources feed
//! needs image
//! scale 0.5
//! history 2 0.25
//! motion clip
//! cost medium
//! group lines
//! use boxes tone
//! param sensitivity float 0.0 1.0 0.5 "Sensitivity"
//! param boxes       int   1 16 8      "Box limit"
//! param edges       bool  on          "Edges"
//! param react       float 0.0 1.0 0.3 "Music"

// The motion mask is 96 x 60 cells, drawn only for a new frame. The CPU gets it two frames late,
// without a stall. There the tracker (media.py Tracker) follows its blobs and sends boxes back. The
// screen has the clip in greys, its edges (Sobel on the lightness) and the boxes. Music: a kick's
// ring lights the edges that it crosses, also if they are off.

//! pass motion 96x60 readback new swap
void main() {
    outColor = motionCell(floor(gl_FragCoord.xy), vec2(96.0, 60.0), uP_sensitivity);
    // .b is for the raster on the screen: there at once, gone over some frames. On a moving texture a
    // cell changes in one frame and not in the next, and its points would flash.
    outColor.b = max(outColor.g, mix(texelFetch(uPrev, ivec2(gl_FragCoord.xy), 0).b, outColor.g, 0.2));
}

//! pass sobel work float
// The Sobel once for each working texel, filtered up: the same picture as from nine reads for each
// screen pixel, because it is linear in them.
void main() {
    vec2 uv = vUV;
    vec2 t = 1.0 / uSrcSize;
    float tl = src(uv + t * vec2(-1, 1)).a, tc = src(uv + t * vec2(0, 1)).a, tr = src(uv + t * vec2(1, 1)).a;
    float ml = src(uv + t * vec2(-1, 0)).a, mr = src(uv + t * vec2(1, 0)).a;
    float bl = src(uv + t * vec2(-1, -1)).a, bc = src(uv + t * vec2(0, -1)).a, br = src(uv + t * vec2(1, -1)).a;
    outColor = vec4((tr + 2.0 * mr + br) - (tl + 2.0 * ml + bl), (tl + 2.0 * tc + tr) - (bl + 2.0 * bc + br), 0.0, 1.0);
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    float l = src(uv).a;
    vec3 col = slate(deepen(l) * 0.62);
    // What moves is under a raster of points in the accent: the motion mask that the boxes come from.
    float moving = smoothstep(0.02, 0.12, texture(uPass_motion, uv).b) * uShow;
    float grid = 5.0 * uPx;
    vec2 q = (fract(gl_FragCoord.xy / grid) - 0.5) * grid;
    float dots = 1.0 - smoothstep(0.5 * uPx, 1.3 * uPx, length(q));
    col = mix(col, uAcc, dots * moving * (0.25 + 0.6 * l));
    vec2 g = texture(uPass_sobel, uv).xy;
    float k = min(musicRing(length((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y), 1.2, 0.12, 2.0, uP_react), 1.0);
    float e = smoothstep(0.18 - 0.08 * k, 0.5 - 0.15 * k, length(g)) * max(uP_edges, k);
    col = mix(col, mix(uN9, uHead, max(0.7 * moving, k)), e * (0.5 + 0.3 * moving + 0.2 * k));
    vec4 b = boxes(gl_FragCoord.xy);
    col = col * (1.0 - b.a) + b.rgb;
    outColor = vec4(finish(col), 1.0);
}
