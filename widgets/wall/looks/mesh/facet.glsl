//! look facet
//! name "Facet"
//! about "Cut like a gem, in flat faces that glint as the light goes round."
//! sources mesh
//! needs gbuffer
//! scale 1.0
//! motion always
//! cost medium
//! group solid
//! use stage
//! param cuts   int   2 10 6       "Cuts"
//! param glint  float 0.0 1.0 0.6  "Glint"
//! param edges  float 0.0 1.0 0.7  "Edge glow"
//! param react  float 0.0 1.0 0.6  "Music"

// The G-buffer's normals are smoothed first (smoothed()), so that a scan's grain doesn't break the
// facets into islands. In the world, a normal is snapped to a cell of a `cuts` x `cuts` grid on the
// face of a cube that it points through: 6 x cuts^2 facets. A facet is shaded flat, with a glint
// and a slight tone of its own. Music: the facets of each height turn to the accent with its band,
// bass at the feet, and a kick's front flashes those it crosses.
uniform vec3 uEye;

#ifdef FRAGMENT
vec3 viewPos(vec2 uv, float z) { return vec3((uv * 2.0 - 1.0) * z / vec2(uProj[0][0], uProj[1][1]), -z); }
// The cut's frame, turned off the world's axes. Otherwise a model that is round about its axis (a
// vase, the teapot) is cut into upright strips. And at this turn none of the world's axes lies on the
// border of two cells, for any number of cuts: a table's top would flicker between two facets.
const mat3 CUT = mat3(-0.3286, 0.7237, -0.6069, 0.7222, 0.6066, 0.3323, 0.6086, -0.3291, -0.7219);
// A world normal snapped to its facet: the facet's direction, and its id (face, cell).
vec3 facet(vec3 w, out vec3 id) {
    vec3 n = CUT * w;
    vec3 an = abs(n);
    float k = float(uP_cuts);
    vec2 f;
    float face;
    if (an.x >= an.y && an.x >= an.z) { f = n.yz / an.x; face = n.x > 0.0 ? 0.0 : 1.0; }
    else if (an.y >= an.z)            { f = n.xz / an.y; face = n.y > 0.0 ? 2.0 : 3.0; }
    else                              { f = n.xy / an.z; face = n.z > 0.0 ? 4.0 : 5.0; }
    vec2 cell = min(floor((f * 0.5 + 0.5) * k), vec2(k - 1.0));
    id = vec3(face, cell);
    vec2 c = (cell + 0.5) / k * 2.0 - 1.0;
    vec3 d = face < 2.0 ? vec3(face == 0.0 ? 1.0 : -1.0, c) :
             face < 4.0 ? vec3(c.x, face == 2.0 ? 1.0 : -1.0, c.y) : vec3(c, face == 4.0 ? 1.0 : -1.0);
    return transpose(CUT) * normalize(d);
}
// One direction of the smoothing: 13 Gaussian taps over a twelfth of the model's radius each way,
// as seen at this depth. A tap counts by how near its normal is to this one's, and only on this
// point's tangent plane. So a scan's grain goes and a hard model's edges stay sharp.
vec3 smoothed(sampler2D src, vec2 uv, vec4 g, vec2 dir) {
    vec2 step_ = dir * 0.085 * vec2(uProj[0][0], uProj[1][1]) * 0.5 / g.w / 6.0;
    vec3 n0 = normalize(g.xyz), p = viewPos(uv, g.w), n = vec3(0.0);
    for (int i = -6; i <= 6; i++) {
        vec2 su = uv + step_ * float(i);
        vec4 s = texture(src, su);
        if (s.w <= 0.0) continue;
        vec3 ns = normalize(s.xyz);
        float plane = step(abs(dot(n0, viewPos(su, s.w) - p)), 0.03);
        float w = exp(-float(i * i) / 18.0) * plane * pow(max(dot(n0, ns), 0.0), 6.0);
        n += ns * w;
    }
    return normalize(n + n0 * 1e-3);
}
#endif

//! pass sx half float
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec4 g = texture(uGbuf, uv);
    outColor = g.w > 0.0 ? vec4(smoothed(uGbuf, uv, g, vec2(1.0, 0.0)), g.w) : vec4(0.0);
}

//! pass sy half float
void main() {
    vec2 uv = gl_FragCoord.xy / uRes;
    vec4 g = texture(uPass_sx, uv);
    outColor = g.w > 0.0 ? vec4(smoothed(uPass_sx, uv, g, vec2(0.0, 1.0)), g.w) : vec4(0.0);
}

//! pass show screen
void main() {
    vec2 uv = vUV;
    vec4 g = texture(uGbuf, uv);
    vec3 col;
    if (g.w <= 0.0) {
        col = mix(stage(uv, uP_react), uN7, fringe(uv));
        outColor = vec4(finish(col), 1.0);
        return;
    }
    vec4 a = texture(uGaux, uv);
    mat3 toWorld = transpose(mat3(uView));
    vec3 pv = vec3((uv * 2.0 - 1.0) * g.w / vec2(uProj[0][0], uProj[1][1]), -g.w);
    vec3 V = -normalize(toWorld * pv);          // toward the eye
    vec3 id;
    vec4 sm = texture(uPass_sy, uv);
    vec3 fn = facet(toWorld * (sm.w > 0.0 ? normalize(sm.xyz) : g.xyz), id);
    float hid = h21(id.yz + id.x * 17.31);
    // The light that circles the model, a little above it.
    float la = uTime * TAU / 40.0;
    vec3 L = normalize(vec3(cos(la), 0.75, sin(la)));
    float dif = max(dot(fn, L), 0.0);
    float sky = 0.5 + 0.5 * fn.y;
    // A fill from the other side and a tone of the facet's own, so that every face catches some
    // light.
    float fill = max(dot(fn, normalize(vec3(-L.x, 0.2, -L.z))), 0.0);
    float t = clamp(0.06 + 0.55 * dif + 0.15 * sky + 0.18 * fill + 0.28 * hid * hid, 0.0, 1.0);
    col = t < 0.45 ? mix(uBg * 0.7, uN4, t / 0.45) : mix(uN4, uN7, (t - 0.45) / 0.55);     // smoked glass
    // A few facets let the accent through from inside.
    float deep = smoothstep(0.62, 1.0, h11(hid * 91.7));
    col = mix(col, uA7, deep * (0.25 + 0.75 * fill) * 0.7);
    // The glint: the facet mirrors the light to the eye, and a little of the key light too.
    vec3 key = toWorld * KEY;
    float sp = pow(max(dot(reflect(-V, fn), L), 0.0), 60.0) + 0.5 * pow(max(dot(reflect(-V, fn), key), 0.0), 90.0);
    col = mix(col, lightInk(0.45 + 0.55 * sp), clamp(sp * 1.6, 0.0, 1.0) * uP_glint);
    // Music: each height's facets turn to the accent with its band, and a kick's front flashes
    // them.
    float h = a.a;
    float lift = smoothstep(0.35, 1.0, musicLevel(h, uP_react, 0.0) * (0.6 + 0.8 * hid));
    col = mix(col, lightInk(0.1 + 0.6 * dif + 0.2 * hid), lift * (0.25 + 0.6 * hid));
    float front = musicRing(h + 0.15 * hid, 1.4, 0.08, 2.5, uP_react);
    col = mix(col, uHead, clamp(front, 0.0, 1.0) * (0.4 + 0.6 * hid));
    // The edges: a neighbour on another facet, or off the model (the outline).
    vec2 o = 1.0 / uScreen;
    float cut = 0.0, rim = 0.0;
    for (int i = 0; i < 4; i++) {
        vec2 d = vec2(i == 0 ? 1.0 : i == 1 ? -1.0 : 0.0, i == 2 ? 1.0 : i == 3 ? -1.0 : 0.0);
        vec4 gn = texture(uGbuf, uv + d * o);
        if (gn.w <= 0.0 || abs(gn.w - g.w) > 0.04 * g.w) { rim = 1.0; continue; }
        vec4 sn = texture(uPass_sy, uv + d * o);
        vec3 idn;
        facet(toWorld * (sn.w > 0.0 ? normalize(sn.xyz) : gn.xyz), idn);
        cut = max(cut, any(notEqual(idn, id)) ? 1.0 : 0.0);
    }
    col = mix(col, mix(uN7, uAcc, clamp(front + lift + sp + deep * 0.6 + 0.25 * dif, 0.0, 1.0)), cut * uP_edges * (0.5 + 0.5 * max(dif, sky * 0.6)));
    col = mix(col, mix(uN9, uAcc, clamp(front, 0.0, 1.0)), rim * 0.8);
    outColor = vec4(finish(col), 1.0);
}
