//! look rain
//! name "Code rain"
//! about "Code falls in some of the columns, so the picture still shows between them."
//! role layer
//! sources feed mesh scene
//! slot 40
//! over any
//! except glyph rain soundbar
//! motion always
//! cost light
//! use rain letters
//! param amount float 0.1 1.0 0.5  "Streams"
//! param trail  float 0.2 1.0 0.6  "Trail length"
//! param ink    enum  accent,fg accent "Ink"
//! param backing float 0.0 1.0 0.0 "Dimming"
//! param react  float 0.0 1.0 0.5  "Music"

// The Rain scene's two depths over a picture (lib/letters.glsl): the near rain, and small, dim letters
// further back. Only some columns have a stream (`amount`), so the picture stays readable. Music: a
// column falls faster with its band, bass at the left, and gets more streams and longer trails. A
// kick lights patches of the rain.

//! pass cells 640x288 float
void main() {
    vec2 id = floor(gl_FragCoord.xy);
    bool near = nearLetter(id);
    vec2 c = near ? nearCell() : smallCell();
    float x = clamp((id.x + 0.5) * c.x / uScreen.x, 0.0, 1.0);
    // The far rain stands in the columns between the near ones.
    float col = floor((id.x + 0.5) * c.x / nearCell().x);
    bool has = h11(col * 0.371 + 2.9) < uP_amount * (1.1 + 0.6 * musicLevel(x, uP_react, 0.0));
    if (any(greaterThan(id * c, uScreen)) || has != near) { outColor = vec4(0.0); return; }
    outColor = rainLetter(id, near, 1.0, uP_trail * 1.7, uP_react);
    if (!near) outColor.yz *= 0.4 + 1.2 * uP_amount;
}

//! layer
// A letter over the picture: its ink (rgb, a) with a soft dark edge, so that it reads on a bright one.
vec4 over(vec4 k, vec2 frag, vec2 c, vec3 ink, vec3 hot) {
    if (k.y + k.z < 0.004) return vec4(0.0, 0.0, 0.0, 1.0);
    vec2 local = fract(frag / c);
    local.y = 1.0 - local.y;
    // On a picture a trail has to be brighter than on the scene's black to look the same.
    float lit = min(1.0, 2.3 * pow(k.y, 0.75)), a = min(1.0, 1.3 * glyphAt(k.x, local, c, 1.0)) * max(lit, k.z);
    float side = local.x * 2.0 - 1.0, soft = 1.0 - side * side;
    float shade = min(1.0, 2.2 * glyphAt(k.x, local, c, 4.0)) * 0.7 * lit + uP_backing * 0.7 * lit * soft * soft;
    vec3 col = mix(mix(ink, hot, clamp(1.5 * (-1.0 - k.w) + 0.5 * k.y, 0.0, 1.0)), uFg, k.z * 0.8);
    return vec4(col * a, (1.0 - a) * (1.0 - min(shade, 0.9)));
}
vec4 layer(vec2 frag) {
    vec2 small = smallCell(), big = nearCell();
    vec3 ink = uP_ink < 0.5 ? uAcc : uN10, hot = uP_ink < 0.5 ? uHead : uFg;
    vec4 back = over(texelFetch(uPass_cells, ivec2(frag / small), 0), frag, small, ink, hot);
    vec4 near = over(texelFetch(uPass_cells, ivec2(frag / big) + ivec2(0, int(nearRow())), 0), frag, big, ink, hot);
    return vec4(near.rgb + back.rgb * near.a, near.a * back.a);
}
