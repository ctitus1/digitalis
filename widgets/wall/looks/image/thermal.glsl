//! look thermal
//! name "Thermal"
//! about "As a thermal camera would show it, with brightness standing in for heat."
//! sources feed mesh
//! needs image
//! scale 0.75
//! motion clip
//! cost light
//! group colour
//! use tone
//! param contrast float 0.5 2.0 1.0 "Contrast"
//! param bands    int   4 16 8      "Bands"
//! param react    float 0.0 1.0 0.4 "Music"

// Local contrast, like an infrared camera's automatic gain: a pixel's lightness, and how far it is over
// the mean around it. A 1 px line
// (fwidth) runs where it crosses a band of the colormap. Music: a kick is a ring of heat.

// The mean around a pixel: a weighted 3 x 3 of the 1/16 mip. A single bilinear tap of a coarser one
// shows its texels as steps where the clip is flat.
float localMean(vec2 uv) {
    vec2 t = 24.0 / uSrcSize;
    float m = 0.0;
    for (int j = -1; j <= 1; j++)
        for (int i = -1; i <= 1; i++)
            m += srcLod(uv + vec2(float(i), float(j)) * t, 4.0).a * (i == 0 ? 2.0 : 1.0) * (j == 0 ? 2.0 : 1.0);
    return m / 16.0;
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    float l = src(uv).a;
    float m = localMean(uv);
    float x = deepen(clamp(l + 0.7 * (l - m), 0.0, 1.0));
    x = clamp(0.4 + (x - 0.4) * uP_contrast + musicRing(length((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y), 1.2, 0.1, 2.0, uP_react) * 0.16, 0.0, 1.0);
    // White-hot over a cold, dark ground, with the fine grain of a sensor.
    vec3 col = tone(0.05 + 0.95 * x);
    col *= 1.0 + 0.10 * (blue(gl_FragCoord.xy / max(1.0, floor(1.5 * uPx)) + floor(uTime * 12.0) * vec2(17.0, 29.0)) - 0.5);
    float f = x * uP_bands;
    float w = max(fwidth(f), 1e-4);
    float iso = 1.0 - clamp(abs(fract(f - 0.5) - 0.5) / w, 0.0, 1.0);
    // Not where the picture is flat: there a contour would be the noise of the clip.
    col = mix(col, mix(uBg, uHead, smoothstep(0.55, 0.35, x) * 0.6), iso * 0.6 * smoothstep(0.02, 0.12, x) * smoothstep(0.012, 0.06, w));
    outColor = vec4(finish(col), 1.0);
}
