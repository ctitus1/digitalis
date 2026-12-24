// A picture's light on the theme's dark ground: `//! use tone`. The colormap (cmap) starts at a middle
// grey, for data over a panel. A whole picture through it is a pale grey one, so the effects that
// fill the screen use these. Both go from the ground up in even steps of lightness (OKLab).

// Dark ground, deep accent, accent, head, nearly white: what glows.
vec3 tone(float x) {
    x = clamp(x, 0.0, 1.0);
    // The first step comes in late: a dim background stays graphite instead of turning brown.
    float low = clamp(x / 0.24, 0.0, 1.0);
    vec3 c = mix(uBg, uA5, low * low);
    c = mix(c, uA7, clamp((x - 0.24) / 0.16, 0.0, 1.0));
    c = mix(c, uAcc, clamp((x - 0.40) / 0.26, 0.0, 1.0));
    c = mix(c, uHead, clamp((x - 0.66) / 0.20, 0.0, 1.0));
    return mix(c, uA12, clamp((x - 0.86) / 0.14, 0.0, 1.0));
}
// The same in graphite: what stands still or lies behind.
vec3 slate(float x) {
    x = clamp(x, 0.0, 1.0);
    vec3 c = mix(uBg, uN4, clamp(x / 0.15, 0.0, 1.0));
    c = mix(c, uN7, clamp((x - 0.15) / 0.25, 0.0, 1.0));
    c = mix(c, uN9, clamp((x - 0.40) / 0.30, 0.0, 1.0));
    return mix(c, uFg, clamp((x - 0.70) / 0.30, 0.0, 1.0));
}
// A picture's lightness with its shadows let down to the ground, and its lights kept.
float deepen(float l) { l = clamp(l, 0.0, 1.0); return l * l * (2.1 - 1.1 * l); }
