//! look tube
//! name "Tube"
//! about "An old one-colour screen, with its curved glass and scan lines."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion clip
//! cost medium
//! group optics
//! use tone
//! param curve   float 0.0 1.0 0.5  "Curvature"
//! param lines   float 120.0 480.0 300.0 "Lines"
//! param persist float 0.0 1.0 0.25 "Persistence"
//! param react   float 0.0 1.0 0.5  "Music"

// A tube with one gun. The phosphor pass, at the working image's size, keeps the brighter of what
// the beam writes now and the faded last frame; its mipmaps are the glow in the glass. The screen
// pass bends the picture (a barrel map). It draws `lines` scan lines with a Gaussian beam that
// widens with its current, behind slits that are offset by half in every other row. Music: the bass
// pumps the beam, and a kick slips the vertical hold.

float slip() {                          // how far the hold has slipped, in frames (0 once it catches)
    float s = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        s += kk.y * exp(-kk.x * 7.0) * (mod(float(k), 2.0) * 2.0 - 1.0);
    }
    return s * 0.12;
}

//! pass glow work swap mip
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    float roll = slip();
    vec2 at = vec2(uv.x, fract(uv.y + roll));
    // The band of torn lines where the picture catches again.
    float tear = exp(-pow((uv.y - fract(0.3 + roll * 4.0)) * 14.0, 2.0)) * abs(roll) * 9.0;
    at.x += tear * (h11(floor(uv.y * uRes.y) + floor(uTime * 60.0)) - 0.5) * 0.25;
    float beam = deepen(src(at).a) * (1.0 + 0.25 * musicLevel(0.0, uP_react, 0.0));
    float was = texture(uPrev, uv).r;
    // What fades in a frame goes from 70 % to 7 % in equal ratios, so that the glow's length grows
    // in even steps along the slider.
    float keep = perFrame(1.0 - 0.7 * pow(0.1, uP_persist));        // (as long in seconds at any frame rate)
    outColor = vec4(vec3(max(beam, was * keep)), 1.0);
}

//! pass show screen
void main() {
    // The glass: a barrel map of the screen. Outside 0..1 is the tube's surround.
    vec2 p = vUV * 2.0 - 1.0;
    float k = 0.16 * uP_curve;
    vec2 q = p * (1.0 + k * vec2(p.y * p.y, p.x * p.x)) / (1.0 + k * 0.5);
    vec2 uv = panelUV(q * 0.5 + 0.5);
    vec2 edge = smoothstep(vec2(1.0), vec2(1.0) - 6.0 / uScreen, abs(q));
    float inside = edge.x * edge.y;
    float beam = texture(uPass_glow, uv).r;
    float halo = textureLod(uPass_glow, uv, 4.0).r;
    // Scan lines: the beam's Gaussian across its line, wider and so flatter where it is bright.
    // A line has 3.5 px at least: finer ones make moiré with the grille and the curve.
    float lines = min(uP_lines, uScreen.y / 3.5);
    float ly = uv.y * lines;
    float d = fract(ly) - 0.5;
    float wide = mix(0.2, 0.52, beam);
    float prof = exp(-d * d / (2.0 * wide * wide)) * mix(1.7, 1.0, beam);
    float lum = beam * prof + halo * 0.12;
    // The aperture grille: slits 3 px apart, a third of each a dark bar. Every other row of slots
    // is half a pitch over.
    float pitch = max(3.0, floor(2.4 * uPx + 0.5));
    float row = floor(gl_FragCoord.y / (pitch * 3.0));
    float gx = fract(gl_FragCoord.x / pitch + 0.5 * mod(row, 2.0));
    // The gap between slots goes on a coarse screen, where its rows would beat with the scan lines.
    float slotGap = 1.0 - 0.5 * step(fract(gl_FragCoord.y / (pitch * 3.0)), 0.16) * smoothstep(3.5, 5.0, uScreen.y / lines);
    float mask = mix(1.0, (0.62 + 0.38 * smoothstep(0.0, 0.34, gx) * smoothstep(1.0, 0.66, gx)) * slotGap, 0.75);
    lum *= mask * 1.04;
    // The phosphor: dark, the accent, its head, then white where the beam overdrives.
    vec3 col = accentRamp(clamp(lum, 0.0, 1.0) * 0.96);
    col += uN4 * 0.045 * (1.0 - lum);                                    // the glass lit by the room
    col *= inside;
    col = mix(uBg * 0.6, col, inside);
    // A sheen on the glass along the theme's slant.
    vec2 s = slant(p);
    col += uN6 * 0.035 * smoothstep(0.5, 0.0, abs(s.y - 0.45)) * inside * uP_curve;
    outColor = vec4(finish(col), 1.0);
}
