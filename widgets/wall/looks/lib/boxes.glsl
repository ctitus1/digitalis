// DIGITALIS · the perception overlay (DETECT, and any feed look's OVERLAY): the motion mask the CPU
// reads back, and the boxes that it sends as uTrk, uTrkMeta and uTrkN. A box is
// 1 px in the accent, with a slanted ID tab, a tick for the velocity and dots for the predicted
// path.

// A cell of the motion mask: how much the lightness has changed since the last frame, there and
// around it, and whether that is past the threshold. The 3 x 3 dilation makes a moving edge a blob
// instead of a line.
vec4 motionCell(vec2 cell, vec2 grid, float sensitivity) {
    float lod = log2(max(uSrcSize.x / grid.x, 1.0));
    float m = 0.0;
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 uv = clamp((cell + vec2(float(i), float(j)) + 0.5) / grid, 0.0, 1.0);
            m = max(m, abs(srcLod(uv, lod).a - past(uv, 1.0).a));
        }
    }
    return vec4(step(mix(0.24, 0.035, sensitivity), m), m, 0.0, 1.0);
}

float segDist(vec2 p, vec2 a, vec2 b) {
    vec2 ab = b - a;
    float t = clamp(dot(p - a, ab) / max(dot(ab, ab), 1e-6), 0.0, 1.0);
    return length(p - a - ab * t);
}

#ifdef FRAGMENT
// Every tracked box at this screen pixel, premultiplied: (colour * alpha, alpha).
vec4 boxes(vec2 frag) {
    vec4 acc = vec4(0.0);
    vec2 pa = uPanel.xy * uScreen, pb = (uPanel.zw - uPanel.xy) * uScreen;
    for (int i = 0; i < 16; i++) {
        if (float(i) >= uTrkN) break;
        vec4 b = uTrk[i], meta = uTrkMeta[i];
        vec2 lo = pa + b.xy * pb - 3.0 * uPx, hi = pa + b.zw * pb + 3.0 * uPx;
        // All that a box draws lies in uTrkCull's rectangle, which the CPU works out, so a pixel
        // outside skips the rest. Doing all of it for every pixel and box cost 7.6 ms a frame live.
        vec4 reach = uTrkCull[i];
        if (any(lessThan(frag, reach.xy)) || any(greaterThan(frag, reach.zw))) continue;
        float th = 13.0 * uPx, tw = 26.0 * uPx;
        float fade = smoothstep(0.0, 0.25, meta.w) * uShow;   // a new box comes in over a quarter second
        // The box: 1 px.
        float inX = step(lo.x - 0.5, frag.x) * step(frag.x, hi.x + 0.5);
        float inY = step(lo.y - 0.5, frag.y) * step(frag.y, hi.y + 0.5);
        float o = max(max(line1(frag.x - lo.x), line1(frag.x - hi.x)) * inY,
                      max(line1(frag.y - lo.y), line1(frag.y - hi.y)) * inX);
        // Its ID's tab on the top left corner, with the right side cut at 20 degrees.
        float top = hi.y + th <= uScreen.y ? hi.y : hi.y - th;   // (inside the box at the screen's top)
        vec2 q = frag - vec2(lo.x - 0.5, top);
        float tab = step(0.0, q.y) * step(q.y, th) * step(0.0, q.x) * step(q.x, tw + (th - q.y) * 0.364);
        float ink = 0.0;
        if (tab > 0.5) {
            vec2 g = (q - vec2(4.0, 2.0) * uPx) / (vec2(6.5, 9.5) * uPx);
            if (g.y >= 0.0 && g.y < 1.0 && g.x >= 0.0 && g.x < 2.0) {
                float id = meta.x, digit = g.x < 1.0 ? floor(id / 10.0) : mod(id, 10.0);
                ink = glyphAt(56.0 + digit, vec2(1.0 - fract(g.x), 1.0 - g.y), 9.5 * uPx);   // (the atlas is mirrored)
            }
        }
        // The velocity (a tick a quarter second long) and the predicted path (dots, up to a
        // second).
        vec2 c = (lo + hi) * 0.5, v = meta.yz * pb;
        float tick = line1(segDist(frag, c, c + v * 0.25)) * step(2.0, length(v) * 0.25);
        float dots = 0.0;
        for (int k = 1; k <= 3; k++) {
            vec2 pk = c + v * (0.25 + 0.25 * float(k));
            dots = max(dots, 1.0 - smoothstep(1.2 * uPx, 2.0 * uPx, length(frag - pk)));
        }
        dots *= step(2.0, length(v) * 0.25);
        vec3 col = tab > 0.5 ? mix(uAcc, uBg, ink) : (o > 0.0 ? uAcc : uHead);
        float a = max(max(o, tab), max(tick, dots * 0.8)) * fade;
        acc = acc * (1.0 - a) + vec4(col * a, a);
    }
    return acc;
}
#endif
