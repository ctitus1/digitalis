//! look glyph
//! name "Glyph"
//! about "The picture written in falling code, with the densest characters where it's bright."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion always
//! cost light
//! group code
//! use rain letters
//! param density float 0.2 1.0 0.6 "Density"
//! param trail   float 0.0 1.0 0.5 "Trail length"
//! param react   float 0.0 1.0 0.5 "Music"
//! param ink     enum  accent,fg accent "Ink"
//! param invert  bool  off "Invert"

// The Rain scene, with the picture standing in it (lib/letters.glsl). A letter's brightness and its
// glyph come from the picture around it, and its strokes take the picture's light pixel by pixel, so
// that an outline is finer than a letter. Music: a column falls faster with its band and gets more
// streams, and a kick lights patches and changes letters.

float longer() { return uP_trail * 2.0; }
float seen(float l) { return uP_invert > 0.5 ? 1.0 - l : l; }
// The picture at a place on the screen, over cells of `tall` px: x how much of it stands here, y how
// bright it is. What is brighter than its surroundings counts for more, so that shapes stand out of
// a grey clip too.
vec2 pictureAt(vec2 at, float tall) {
    vec2 uv = clamp(panelUV(at / uScreen), 0.0, 1.0);
    float lod = srcLodFor(tall), l = seen(srcLod(uv, lod).a), near = seen(srcLod(uv, lod + 1.5).a),
          far = seen(srcLod(uv, lod + 3.5).a);
    float t = clamp(l + 1.1 * (l - far), 0.0, 1.0), lo = 0.46 - 0.42 * uP_density;
    return vec2(smoothstep(lo, lo + 0.45, t), smoothstep(0.12, 0.92, t + 2.0 * (l - near)));
}

//! pass letters 640x288 float
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    bool near = nearLetter(id);
    vec2 c = near ? nearCell() : smallCell();
    if (any(greaterThan(id * c, uScreen))) { outColor = vec4(0.0); return; }
    vec2 p = pictureAt((id + 0.5) * c, c.y);
    if (!near && p.x > 0.06) { outColor = writtenLetter(id, p.x, p.y, longer(), uP_react); return; }
    outColor = rainLetter(id, near, 1.0 - smoothstep(0.03, 0.12, p.x), longer(), uP_react);
}

//! pass show screen
void main() {
    vec2 frag = gl_FragCoord.xy, small = smallCell(), big = nearCell();
    vec2 uv = panelUV(vUV);
    vec3 ink = uP_ink < 0.5 ? uAcc : uN10, hot = uP_ink < 0.5 ? uHead : uFg;
    vec4 k = texelFetch(uPass_letters, ivec2(frag / small), 0);
    float l = seen(src(uv).a), cell = seen(srcLod(uv, srcLodFor(small.y)).a);
    vec3 col = mix(uBg, uBg2, vUV.y * 0.6);
    // A little of the picture's light on the ground behind the letters holds a shape together.
    if (k.w >= 0.0) col = mix(col, ink, 0.13 * k.y * smoothstep(0.1, 0.9, l));
    col = drawLetter(col, k, frag, small, ink, hot, clamp(1.05 + 2.4 * (l - cell), 0.15, 1.5));
    col = drawLetter(col, texelFetch(uPass_letters, ivec2(frag / big) + ivec2(0, int(nearRow())), 0), frag, big, ink, hot, 1.0);
    outColor = vec4(finish(col), 1.0);
}
