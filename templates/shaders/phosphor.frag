#version 300 es
// DIGITALIS fx: phosphor — everyday glow. Bloom on bright pixels, shadows lifted
// toward the palette's night colour, faint scanlines, soft vignette. Mode {{mode}}.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
out vec4 fragColor;

const vec3 NIGHT = {{bg_alt|vec3}};
const vec3 GLOW  = {{primary|vec3}};

float luma(vec3 c) { return dot(c, vec3(0.299, 0.587, 0.114)); }

void main() {
    vec2 px = 1.0 / vec2(textureSize(tex, 0));
    vec4 base = texture(tex, v_texcoord);
    vec3 bloom = vec3(0.0);
    float wsum = 0.0, around = 0.0;
    for (int i = 0; i < 10; i++) {
        float a = float(i) * 2.39996;
        float r = 2.6 * sqrt(float(i) + 0.5);
        vec3 s = texture(tex, v_texcoord + vec2(cos(a), sin(a)) * r * px).rgb;
        float w = 1.0 / (1.0 + r);
        bloom += s * smoothstep(0.55, 1.0, luma(s)) * w;
        around += luma(s) * w;
        wsum += w;
    }
    // no glow on a bright page, or the light bleeds into the letters and greys them
    float dark = 1.0 - smoothstep(0.35, 0.75, around / wsum);
    bloom *= dark / wsum;
    vec3 col = base.rgb + bloom * 0.45 + GLOW * luma(bloom) * 0.05;
    col = mix(NIGHT * mix(0.5, 1.0, dark), vec3(1.0), col);    // lift blacks into the palette night (half as far there)
    col *= 1.0 - 0.035 * (0.5 + 0.5 * sin(v_texcoord.y / px.y * 3.14159));
    vec2 v = v_texcoord - 0.5;
    col *= 1.0 - dot(v, v) * 0.35;
    fragColor = vec4(col, base.a);
}
