#version 300 es
// DIGITALIS fx: chroma — radial chromatic aberration + static film grain. Mode {{mode}}.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
out vec4 fragColor;

const vec3 SHIFT_A = {{primary|vec3}};
const vec3 SHIFT_B = {{primary_text|vec3}};

// Grain from a hash without sin(). p is a pixel, up to 2560 x 1600 and more, and on many GPUs sin()
// of such large numbers (about 1e5) is imprecise, which shows as a pattern. The wallpaper has the
// same hash.
float hash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }

void main() {
    vec2 size = vec2(textureSize(tex, 0));
    vec2 d = v_texcoord - 0.5;
    float k = dot(d, d) * 0.0015;                          // 1 px at the corners: more prints the bar and the titles twice
    vec4 base = texture(tex, v_texcoord);
    float r = texture(tex, v_texcoord + d * k).r;
    float b = texture(tex, v_texcoord - d * k).b;
    vec3 col = vec3(r, base.g, b);
    float edge = smoothstep(0.08, 0.45, length(d));
    col += (SHIFT_A * (r - base.r) + SHIFT_B * (b - base.b)) * edge * 0.3;
    col += (hash(floor(v_texcoord * size)) - 0.5) * 0.035;
    fragColor = vec4(col, base.a);
}
