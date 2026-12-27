#version 300 es
// DIGITALIS fx: glitch — ANIMATED (forces full redraws, heavy on battery).
// Rolling scan band, bursts of sliced horizontal displacement + RGB split. Mode {{mode}}.
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
uniform float time;
out vec4 fragColor;

const vec3 A = {{primary|vec3}};
const vec3 B = {{primary_text|vec3}};

// a hash without sin(), which is imprecise for large numbers on many GPUs and would show a pattern
float hash(float p) { p = fract(p * 0.1031); p *= p + 33.33; p *= p + p; return fract(p); }

void main() {
    vec2 uv = v_texcoord;
    vec2 size = vec2(textureSize(tex, 0));
    // Hyprland's time is in seconds as float32. Values made from it have short periods, so that the
    // numbers stay small. What the time itself loses after days of uptime can't be restored.
    float t = time;
    // a burst about every 4 s, for about 0.18 s
    float epoch = floor(t / 4.0);
    float phase = t - epoch * 4.0 - hash(mod(epoch, 1024.0)) * 3.5;
    float burst = step(0.0, phase) * step(phase, 0.18);
    // (12 pictures a second: at 30 a burst flickers instead of slipping)
    float slice = floor(uv.y * 38.0 + floor(mod(t, 64.0) * 12.0));
    float jitter = (hash(slice + mod(epoch, 1024.0) * 7.0) - 0.5) * 0.04 * burst * step(0.6, hash(slice * 1.7));
    uv.x += jitter;
    // At rest under a pixel, so that text stays single; a burst pulls the colours apart.
    float split = 0.7 / size.x + 0.0075 * burst;
    vec3 col;
    col.r = texture(tex, uv + vec2(split, 0.0)).r;
    col.g = texture(tex, uv).g;
    col.b = texture(tex, uv - vec2(split, 0.0)).b;
    // a bright band that rolls slowly
    float band = smoothstep(0.0, 0.02, abs(fract(uv.y - fract(t * 0.07)) - 0.5) - 0.48);
    col += A * (1.0 - band) * 0.05;
    col = mix(col, col * B * 2.0, burst * step(0.85, hash(slice)) * 0.5);
    col *= 0.96 + 0.04 * sin(uv.y * size.y * 3.14159);
    fragColor = vec4(col, 1.0);
}
