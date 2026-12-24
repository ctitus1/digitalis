//! look tunnel
//! name "Tunnel"
//! about "A camera pointed at its own monitor: every bright shape leaves a train of copies."
//! sources feed mesh
//! needs image
//! scale 0.5
//! motion always
//! cost medium
//! group flow
//! param speed  float 0.0 1.0 0.5 "Speed"
//! param hold   float 0.0 1.0 0.4 "Echoes"
//! param twist  float -1.0 1.0 0.2 "Twist"
//! param way    enum  in,out in   "Direction"
//! param react  float 0.0 1.0 0.6 "Music"

// Video feedback, like a camera pointed at its own monitor. The last picture is drawn again a
// little smaller or larger, turned and faded, and the new frame goes over it where that is
// brighter. The second channel counts each echo's age, which gives its colour: greys for now, then
// through the colormap to graphite. Music: the bass makes the zoom faster, a kick is a jump of it,
// and the twist leans with the treble.

//! pass echo feedback float
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    // Zoom, turn and fade are for a 60th of a second, times the frames that this one stands for.
    float rate = ((0.004 + 0.02 * uP_speed) * (1.0 + 2.0 * musicLevel(0.0, uP_react, 0.0)) + 0.05 * musicKick(uP_react)) * frames60();
    float z = uP_way < 0.5 ? 1.0 + rate : 1.0 - rate;       // in: the old picture is read from further out
    float turn = uP_twist * 0.012 * (1.0 + 2.0 * musicLevel(1.0, uP_react, 0.0)) * uShow * frames60();
    vec2 c = uv - 0.5;
    c.x *= uRes.x / uRes.y;
    c = rot(c, turn) * z;
    c.x *= uRes.y / uRes.x;
    vec2 from = c + 0.5;
    vec4 was = texture(uPrev, from);
    was *= step(0.0, from.x) * step(from.x, 1.0) * step(0.0, from.y) * step(from.y, 1.0);
    // What fades in a frame goes from 20 % to 1.5 % in equal ratios, so that the echoes' reach
    // grows in even steps along the slider.
    float keep = perFrame(1.0 - 0.2 * pow(0.075, uP_hold));
    float now = src(uv).a;
    float old = was.r * keep;
    // .g: the echo's age, 0 where the new frame wins.
    float age = now >= old ? 0.0 : min(was.g + 0.035, 1.0);
    outColor = vec4(max(now, old), age, 0.0, 1.0);
}

//! pass show screen
void main() {
    vec2 uv = panelUV(vUV);
    vec4 e = texture(uPass_echo, uv);
    float now = src(uv).a;
    float age = e.g * step(now + 0.02, e.r);
    vec3 fresh = mix(uBg, uFg, 0.05 + 0.85 * now);
    vec3 echo = cmap(clamp(e.r * (1.0 - 0.55 * age), 0.0, 1.0)) * (1.0 - 0.35 * age);
    vec3 col = mix(fresh, echo, smoothstep(0.0, 0.08, age));
    outColor = vec4(finish(col), 1.0);
}
