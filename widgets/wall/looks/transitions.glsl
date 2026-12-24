// DIGITALIS · a reel's transitions (media.py TransitionGL): the outgoing item's last frame (uFrom,
// a still) into the incoming one (uTo, live), over uP 0 -> 1. CUT never comes here.
uniform sampler2D uFrom, uTo;
uniform float uP;                       // progress, 0..1
uniform int uKind;                      // 0 fade, 1 slant, 2 glitch
in vec2 vUV;
out vec4 outColor;

void main() {
    vec3 a = texture(uFrom, vUV).rgb, b = texture(uTo, vUV).rgb;
    vec2 frag = gl_FragCoord.xy;
    float p = uP * uP * (3.0 - 2.0 * uP);
    vec3 col;
    if (uKind == 0) {
        // FADE, mixed in OKLab like the mode's crossfade: no muddy middle.
        col = fromOklab(mix(oklab(a), oklab(b), p));
    } else if (uKind == 1) {
        // SLANT: an edge at the theme's 20 degrees moves from left to right, and a 1 px line on it.
        float s = frag.x - (frag.y - uScreen.y * 0.5) * 0.364;   // the screen along the slanted edge
        float span = uScreen.x + uScreen.y * 0.364;
        float e = mix(-0.5 * uScreen.y * 0.364 - 2.0, uScreen.x + 0.5 * uScreen.y * 0.364 + 2.0, p);
        col = s < e ? b : a;
        col = mix(col, uHead, line1(s - e) * step(0.001, uP) * step(uP, 0.999));
    } else {
        // GLITCH: bands slanted at 20 degrees. Each is moved sideways by a multiple of 8 logical
        // px, and switches from the old picture to the new at a moment of its own.
        float q = 8.0 * uPx;
        float s = frag.y + frag.x * 0.364;
        float band = floor(s / (3.0 * q));
        float when = h11(band * 1.37 + 0.5);
        float jolt = (floor(h11(band * 2.11 + floor(uP * 9.0)) * 9.0) - 4.0) * q * (1.0 - abs(2.0 * uP - 1.0));
        vec2 uv = (frag + vec2(jolt, 0.0)) / uScreen;
        col = p > when ? texture(uTo, uv).rgb : texture(uFrom, uv).rgb;
    }
    outColor = vec4(col, 1.0);
}
