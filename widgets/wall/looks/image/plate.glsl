//! look plate
//! name "Plate"
//! about "The picture pressed into metal, with a light going round it."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion always
//! cost medium
//! group solid
//! use tone
//! param depth  float 0.0 1.0 0.5 "Depth"
//! param lamp   float 0.0 1.0 0.3 "Lamp speed"
//! param gloss  float 0.0 1.0 0.5 "Gloss"
//! param react  float 0.0 1.0 0.5 "Music"

// A bas-relief: the clip's lightness is a height field, and a low lamp goes round it slowly. At
// half size each texel takes eight steps towards the lamp over a soft mip, to find how much of it a
// ridge hides. The steps start at a blue-noise offset, which the next frames average away. The
// screen pass lights the slope: graphite, a highlight, that shadow, and the accent from the other
// side. Music: the bass moves the lamp faster, and a kick is a ring of height.

vec3 lampDir() {                        // toward the lamp, from the plate (z out of the screen)
    // The lamp's own clock runs faster with the bass and never jumps back.
    float a = 0.05 * musicClock(0.0, uP_react) + 0.5 * uRB_lamp[0] + 2.2;
    return normalize(vec3(cos(a), sin(a), 0.5));
}
float heightAt(vec2 uv, float lod) {
    vec2 c = (uv - 0.5) * vec2(uSrcSize.x / uSrcSize.y, 1.0);
    return srcLod(uv, lod).a + 0.3 * musicRing(length(c), 0.8, 0.06, 2.6, uP_react);
}

//! pass shade work
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec3 L = lampDir();
    float h0 = heightAt(uv, 1.0);
    float zs = (0.02 + 0.1 * uP_depth);                      // the relief's height, in picture heights
    vec2 dir = L.xy * vec2(uSrcSize.y / uSrcSize.x, 1.0);
    float jit = blue(gl_FragCoord.xy + floor(uTime * 60.0) * vec2(5.0, 3.0));
    float lit = 1.0;
    for (int i = 0; i < 8; i++) {
        float t = (float(i) + jit) * 0.009;                  // along the plate toward the lamp
        float h = heightAt(uv + dir * t, 2.0);
        float ray = h0 + t * L.z / max(length(L.xy), 1e-3) / zs * 0.5;
        lit = min(lit, 1.0 - smoothstep(0.0, 0.12, h - ray));
    }
    float was = texture(uPass_shade, uv).r;                  // (the last frame's: the jitter averaged)
    outColor = vec4(vec3(mix(was, lit, 0.35)), 1.0);
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec2 t = 2.0 / uSrcSize;
    float h = heightAt(uv, 1.3);
    float zs = 0.02 + 0.1 * uP_depth;
    vec2 g = vec2(heightAt(uv + vec2(t.x, 0.0), 1.3) - heightAt(uv - vec2(t.x, 0.0), 1.3),
                  heightAt(uv + vec2(0.0, t.y), 1.3) - heightAt(uv - vec2(0.0, t.y), 1.3)) * 0.5 / t
             * vec2(uSrcSize.y / uSrcSize.x, 1.0) * zs;
    vec3 n = normalize(vec3(-g, 1.0));
    vec3 L = lampDir();
    float shadow = mix(0.3, 1.0, texture(uPass_shade, uv).r);
    float diff = max(dot(n, L), 0.0) * shadow;
    vec3 H = normalize(L + vec3(0.0, 0.0, 1.0));
    float spec = pow(max(dot(n, H), 0.0), mix(12.0, 90.0, uP_gloss)) * shadow * (0.3 + 0.9 * uP_gloss);
    float back = max(dot(n, normalize(vec3(-L.xy, 0.35))), 0.0);
    // Dark steel. The lamp is white; the light from the other side is the accent, and lies along the
    // edges that turn away from the lamp.
    vec3 metal = slate(0.05 + 0.6 * deepen(h));
    float edge = clamp(length(n.xy) * 1.6, 0.0, 1.0);
    vec3 col = metal * (0.25 + 1.15 * diff) + uAcc * back * back * edge * (0.25 + 0.75 * h) + uFg * spec * (0.35 + 0.65 * edge);
    outColor = vec4(finish(min(col, vec3(1.0))), 1.0);
}
