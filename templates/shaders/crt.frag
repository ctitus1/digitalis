#version 300 es
// DIGITALIS fx: crt — curved glass, RGB shadow mask, heavy scanlines, vignette. Mode {{mode}}.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
out vec4 fragColor;

const vec3 TINT = {{primary|vec3}};
const float CURVE = 0.035;

vec2 curve(vec2 uv) {
    uv = uv * 2.0 - 1.0;
    vec2 off = abs(uv.yx) * CURVE;
    uv += uv * off * off * 8.0;
    return uv * 0.5 + 0.5;
}

void main() {
    vec2 size = vec2(textureSize(tex, 0));
    vec2 uv = curve(v_texcoord);
    if (uv.x < 0.0 || uv.x > 1.0 || uv.y < 0.0 || uv.y > 1.0) { fragColor = vec4(0.0, 0.0, 0.0, 1.0); return; }
    vec3 col;
    col.r = texture(tex, uv + vec2(0.6, 0.0) / size).r;
    col.g = texture(tex, uv).g;
    col.b = texture(tex, uv - vec2(0.6, 0.0) / size).b;
    // A shadow mask (every third column favours one channel) and scanlines (every other row) on the
    // screen's own pixels. A pattern of 2 or 3 pixels can't follow the curve: worked out from the
    // curved uv, it makes moiré, wide arcs of stripes and flat grey.
    vec2 pix = floor(v_texcoord * size);
    int m = int(mod(pix.x, 3.0));
    vec3 mask = m == 0 ? vec3(1.0, 0.82, 0.82) : (m == 1 ? vec3(0.82, 1.0, 0.82) : vec3(0.82, 0.82, 1.0));
    col *= mask;
    float scan = 0.78 + 0.22 * sin((pix.y + 0.5) * 3.14159);
    col *= scan * 1.18;
    col += TINT * 0.025;                                   // phosphor never fully black
    vec2 v = uv - 0.5;
    col *= mix(0.70, 1.0, smoothstep(0.82, 0.25, length(v * vec2(0.95, 1.1))));    // (the corners hold the bar and the clock)
    fragColor = vec4(col, 1.0);
}
