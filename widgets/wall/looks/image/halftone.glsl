//! look halftone
//! name "Halftone"
//! about "Printed like a newspaper photograph, with bigger dots where it's bright."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion clip
//! cost medium
//! group print
//! param cell  float 3.0 12.0 6.0 "Cell size"
//! param shape enum  dot,line dot  "Shape"
//! param angle float 0.0 90.0 20.0 "Angle" °
//! param react float 0.0 1.0 0.0  "Music"

// A screen of cells `cell` logical px apart, turned by `angle`. A cell prints a dot whose area is
// the picture's lightness there (the mip level of its size), or a line of that width. Bright dots
// spread past their cell, so a pixel looks at the four cells around it, or they would be cut
// square. Music: a kick's ring swells the dots that it crosses.

float ink(vec2 q, float c, float a, float swell) {
    float best = 0.0;
    vec2 base = floor(q - 0.5);
    for (int j = 0; j < 2; j++) {
        for (int i = 0; i < 2; i++) {
            vec2 id = base + vec2(float(i), float(j)) + 0.5;
            vec2 centre = rot(id * c, a);
            float l = srcLod(clamp(panelUV(centre / uScreen), 0.0, 1.0), srcLodFor(c)).a;
            l = clamp(l + swell, 0.0, 1.0);
            vec2 d = q - id;
            float aa = 0.75 / c;
            if (uP_shape < 0.5) {
                float r = sqrt(l / PI) * 1.02;            // the dot's area is the cell's lightness
                best = max(best, 1.0 - smoothstep(r - aa, r + aa, length(d)));
            } else {
                float w = 0.5 * l;                         // an engraving: the line's width
                best = max(best, (1.0 - smoothstep(w - aa, w + aa, abs(d.y))) * step(abs(d.x), 0.5));
            }
        }
    }
    return best;
}

//! pass show screen
void main() {
    float c = max(2.0, uP_cell * uPx);
    float a = radians(uP_angle);
    vec2 q = rot(gl_FragCoord.xy, -a) / c;
    float swell = 0.2 * musicRing(length(gl_FragCoord.xy - 0.5 * uScreen) / uScreen.y, 1.2, 0.1, 2.0, uP_react);
    vec3 col = mix(uBg, uAcc, ink(q, c, a, swell));
    outColor = vec4(finish(col), 1.0);
}
