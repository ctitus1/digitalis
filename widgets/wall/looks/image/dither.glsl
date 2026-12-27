//! look dither
//! name "Dither"
//! about "Two colours and nothing between. How close the dots sit does the shading."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion clip
//! cost light
//! group print
//! param pixel  int   1 4 2             "Pixel size"
//! param method enum  bayer,blue bayer  "Method"
//! param bias   float -0.3 0.3 0.0      "Ink coverage"
//! param ink    enum  accent,fg accent  "Ink"
//! param react  float 0.0 1.0 0.4       "Music"

// A cell of `pixel` px takes the picture's mean lightness (the mip level of its size) and is ink
// above its threshold: an 8 x 8 ordered matrix, or blue noise without a pattern. Music: a kick's
// ring lowers the thresholds that it crosses.

//! pass show screen
void main() {
    // A cell is a whole number of screen px. At a scale of 1.25, 2 logical px are 2.5: cells of 2
    // and 3 px side by side would show the ordered matrix as stripes.
    float p = max(1.0, floor(uP_pixel * uPx + 0.5));
    vec2 cell = floor(gl_FragCoord.xy / p);
    vec2 uv = panelUV((cell + 0.5) * p / uScreen);
    float l = srcLod(clamp(uv, 0.0, 1.0), srcLodFor(p)).a;
    float th = uP_method < 0.5 ? bayer8(cell) : blue(cell);
    th = th * 0.98 + 0.01;
    // Ink adds up as light does, so its share of a cell is the light there, not the lightness: shadows
    // stay dark instead of filling with dots.
    // INK COVERAGE bends that curve instead of adding to it. Added, it filled a dim picture's ground
    // with dots at one end and left nothing of it at the other.
    l = pow(l, 1.7 * exp2(-3.0 * uP_bias));
    float on = step(th, l + musicRing(length((gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y), 1.2, 0.1, 2.0, uP_react) * 0.2);
    vec3 ink = uP_ink < 0.5 ? uAcc : uFg;
    vec3 col = mix(uBg, ink, on);
    outColor = vec4(finish(col), 1.0);
}
