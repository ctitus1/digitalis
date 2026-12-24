//! look paint
//! name "Paint"
//! about "The picture in flat strokes with crisp edges, on canvas."
//! sources feed mesh
//! needs image
//! scale 0.4
//! motion clip
//! cost medium
//! group print
//! use tone
//! param brush  float 1.0 8.0 4.5  "Brush size"
//! param tones  int   3 12 6       "Tones"
//! param canvas float 0.0 1.0 0.5  "Canvas"
//! param react  float 0.0 1.0 0.3  "Music"

// Kuwahara's filter lays the paint down: of four overlapping squares around a pixel it takes the mean
// of the most even one, so a flat area becomes a stroke and an edge stays sharp. A second pass finds
// which way the picture runs there. The screen pass drags the paint that way, sets it in `tones`
// steps, and drags blue noise too: the marks of the bristles, which are lit from the upper left.
// Music: the brush widens with the bass, and a kick's ring lays the paint on thicker.

#ifdef FRAGMENT
vec2 strokeAt(vec2 uv) {                // the way a stroke runs at a place of the picture
    vec2 two = texture(uPass_run, uv).xy * 2.0 - 1.0;
    float a = 0.5 * atan(two.y, two.x) + 0.5 * PI;
    return vec2(cos(a), sin(a));
}
#endif

//! pass strokes work new
void main() {
    vec2 px = 1.0 / uRes, uv = gl_FragCoord.xy * px;
    float r = uP_brush * (1.0 + 0.8 * musicLevel(0.0, uP_react, 0.0));
    float lod = log2(max(r * 0.5, 1.0));
    float best = 0.0, bestVar = 1e9;
    for (int q = 0; q < 4; q++) {
        vec2 dir = vec2(q == 1 || q == 3 ? 1.0 : -1.0, q >= 2 ? 1.0 : -1.0);
        float s = 0.0, s2 = 0.0;
        for (int k = 0; k < 4; k++) {
            vec2 o = vec2(k == 1 || k == 3 ? 0.75 : 0.25, k >= 2 ? 0.75 : 0.25) * r;
            float l = srcLod(uv + dir * o * px, lod).a;
            s += l; s2 += l * l;
        }
        float mean = s * 0.25, var = s2 * 0.25 - mean * mean;
        if (var < bestVar) { bestVar = var; best = mean; }
    }
    outColor = vec4(best, sqrt(max(bestVar, 0.0)), 0.0, 1.0);
}

//! pass run eighth new
// The direction of a stroke, across the picture's gradient, as the double angle: that way opposite
// directions add up instead of cancelling out.
void main() {
    vec2 px = 1.0 / uSrcSize, uv = gl_FragCoord.xy / uRes;
    vec2 sum = vec2(0.0);
    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 at = uv + vec2(float(i), float(j)) * px * 5.0, t = px * 3.0;
            vec2 g = vec2(srcLod(at + vec2(t.x, 0.0), 2.0).a - srcLod(at - vec2(t.x, 0.0), 2.0).a,
                          srcLod(at + vec2(0.0, t.y), 2.0).a - srcLod(at - vec2(0.0, t.y), 2.0).a);
            sum += vec2(g.x * g.x - g.y * g.y, 2.0 * g.x * g.y);
        }
    }
    // Where the picture is flat, long slow curves instead.
    float a = TAU * vnoise(uv * vec2(4.0, 2.6)) + 0.7;
    sum += vec2(cos(a), sin(a)) * 0.0012;
    outColor = vec4(normalize(sum) * 0.5 + 0.5, 0.0, 1.0);
}

//! pass hair half new
// The marks of the bristles: noise dragged along the stroke, a texel wide and some thirty long.
void main() {
    vec2 a = strokeAt(panelUV(gl_FragCoord.xy / uRes));
    float sum = 0.0, wide = 0.0;
    for (int i = -9; i <= 9; i++) {
        float w = 1.0 - abs(float(i)) / 10.0;
        sum += w * h21(floor(gl_FragCoord.xy + a * float(i) * 1.6));
        wide += w;
    }
    outColor = vec4(clamp(0.5 + 1.3 * (sum / wide - 0.5), 0.0, 1.0), 0.0, 0.0, 1.0);
}

//! pass show screen
void main() {
    vec2 along = strokeAt(panelUV(vUV)), t = 1.5 * vec2(-along.y, along.x) / uScreen;
    float reach = (0.8 + 0.7 * uP_brush) * uPx, paint = 0.0, wide = 0.0;
    for (int i = -3; i <= 3; i++) {                     // the paint, dragged along the stroke
        float w = 1.0 - abs(float(i)) * 0.2;
        paint += texture(uPass_strokes, panelUV((gl_FragCoord.xy + along * float(i) * reach) / uScreen)).r * w;
        wide += w;
    }
    paint /= wide;
    vec2 across = vec2(-along.y, along.x);
    float hair = texture(uPass_hair, vUV).r;
    float slope = (texture(uPass_hair, vUV + t).r - texture(uPass_hair, vUV - t).r) * dot(across, vec2(0.7, -0.7));
    float n = float(uP_tones), ring = musicRing(length(gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y, 1.0, 0.12, 2.0, uP_react);
    // Steps, whose edges the bristles fray.
    float x = clamp(deepen(paint) + (hair - 0.5) * 0.12 * uP_canvas, 0.0, 1.0) * n;
    float st = (floor(x) + smoothstep(0.3, 0.7, fract(x))) / n;
    // The slope across the stroke, lit, with a wet shine on the ridges of thick paint. It moves the tone
    // along its ramp: brighter by a factor, a channel would clip and the hue turn.
    float thick = (0.35 + 0.65 * st) * (1.0 + 1.2 * ring) * uP_canvas;
    st = clamp(st + (0.03 + st) * clamp(slope * 0.9 * thick, -0.35, 0.35), 0.0, 1.0);
    vec3 col = mix(slate(0.05 + 0.9 * st), tone(0.08 + 0.95 * st), smoothstep(0.06, 0.4, st));
    col = mix(col, uA12, smoothstep(0.15, 0.6, slope) * 0.2 * thick * st);
    outColor = vec4(finish(col), 1.0);
}
