//! look voxel
//! name "Voxel"
//! about "Built from cubes, and now and then built again from the floor up."
//! sources mesh
//! needs geometry
//! scale 0.125
//! motion always
//! cost heavy
//! group solid
//! use stage
//! param cube   float 0.0 0.8 0.4   "Cube size"
//! param build  float 0.0 1.0 0.35  "Rebuild rate"
//! param react  float 0.0 1.0 0.6   "Music"

// A grid of cells is fitted to the model's box and kept as a texture of 1024 x 1024: a texel a
// cell. When the model has moved, every surface sample (mesh.py draws all of them) writes its
// number into its cell, and the last one stays. Then the samples are drawn again, and only the one
// that its cell holds draws the cube. The grid is fixed to the model, so no cube moves or pops as
// the camera turns.
uniform vec3 uBoxLo, uBoxHi, uEye;

const float TEX = 1024.0;               // the cells' texture, a side
float cellSide() {
    float s = 0.015 * pow(0.2 / 0.015, uP_cube);
    // Never more cells than texels: the box, with a margin, at this side.
    vec3 e = uBoxHi - uBoxLo + 0.1;
    return max(s, pow(e.x * e.y * e.z / (TEX * TEX * 0.9), 1.0 / 3.0));
}
// The grid's corner, on the floor and with x and z on multiples of the side, like the floor's grid;
// and its size in cells.
vec3 gridLo(float s) { return vec3(floor((uBoxLo.x - 0.05) / s) * s, uFloor, floor((uBoxLo.z - 0.05) / s) * s); }
vec3 gridN(float s) { return floor((uBoxHi + 0.05 - gridLo(s)) / s) + 1.0; }
vec3 cellOf(vec3 p, float s) { return clamp(floor((p - gridLo(s)) / s), vec3(0.0), gridN(s) - 1.0); }
vec2 cellTexel(vec3 c, float s) {
    vec3 n = gridN(s);
    float i = c.x + n.x * (c.y + n.y * c.z);
    return vec2(mod(i, TEX), floor(i / TEX));
}
// The build at the course of height h (0..1): how grown its cubes are (0..1), how new (1: just
// laid) and how far they still have to drop (cells). In a cycle of T s it sinks from the top in D
// s, rises course by course in B s, then stands. The clock starts at three quarters of the rise, so
// that a fresh look and the manager's picture show the model.
float buildAt(float h, out float fresh, out float drop) {
    fresh = 0.0;
    drop = 0.0;
    if (uP_build <= 0.004) return 1.0;
    float T = 8.0 / uP_build;
    float B = clamp(0.45 * T, 2.5, 7.0), D = clamp(0.1 * T, 0.6, 1.2);
    float u = mod(uR_build / 8.0 * T + D + 0.75 * B, T);        // (its run: a new rate goes on from here)
    float grow;
    if (u < D) {                                                // sinking: the top goes first
        grow = 1.0 - smoothstep(0.0, 0.08, h - (1.05 - u / D * 1.15));
    } else {                                                    // rising, then standing
        float age = ((u - D) / B * 1.1 - 0.05 - h) * B / 1.1;   // s since this course was laid
        grow = smoothstep(0.0, 0.35, age);
        fresh = age < 0.0 ? 0.0 : exp(-age * 1.2) * uShow;
        drop = (1.0 - smoothstep(0.0, 0.5, age)) * 2.5 * uShow;
    }
    return mix(1.0, grow, uShow);
}
// A kick's hop at the course of height h (0..1 of a cell's 0.8): a wave up the stack.
float hopAt(float h) {
    float hop = 0.0;
    for (int k = 0; k < 4; k++) {
        vec2 kk = musicKickAt(k, uP_react);
        float x = (h - kk.x * 2.2) / 0.14;
        hop += kk.y * exp(-x * x - kk.x * 2.0);
    }
    return min(hop, 1.0) * uShow;
}

//! pass cells 1024x1024 samples clear still
//! vertex
layout(location = 0) in vec3 aPos;
flat out float vId;
void main() {
    float s = cellSide();
    gl_Position = vec4((cellTexel(cellOf(aPos, s), s) + 0.5) / TEX * 2.0 - 1.0, 0.0, 1.0);
    gl_PointSize = 1.0;
    vId = float(gl_VertexID);
}
//! fragment
flat in float vId;
void main() {
    // The sample's number in three bytes, which RGBA8 keeps exactly.
    outColor = vec4(mod(vId, 256.0), mod(floor(vId / 256.0), 256.0), floor(vId / 65536.0), 255.0) / 255.0;
}

//! pass bg screen clear
void main() {
    outColor = vec4(finish(stage(vUV, uP_react)), 1.0);
}

//! pass cubes screen samples depth
//! vertex
layout(location = 0) in vec3 aPos;
out vec4 vCube;                         // its centre, and half its side (0: nothing to draw)
out vec4 vTone;                         // its band's level, how new it is (1 = just laid), its hop, its edge's strength
flat out ivec4 vOpen;                   // the sides (x, y, z) toward the eye with no cube against them, and its course
void main() {
    vCube = vTone = vec4(0.0);
    vOpen = ivec4(1);
    gl_Position = vec4(0.0);
    float s = cellSide();
    vec3 cell = cellOf(aPos, s);
    // Only the sample that its cell holds draws the cube.
    vOpen.w = int(cell.y);
    vec4 t = texelFetch(uPass_cells, ivec2(cellTexel(cell, s)), 0);
    if (dot(floor(t.rgb * 255.0 + 0.5), vec3(1.0, 256.0, 65536.0)) != float(gl_VertexID)) return;
    vec3 c = gridLo(s) + (cell + 0.5) * s;
    float span = max(uTop - uFloor, 1e-3);
    float h = clamp((c.y - uFloor) / span, 0.0, 1.0);
    float fresh, drop;
    float grow = buildAt(h, fresh, drop);
    if (grow < 0.02) return;
    // Music: the course lights with its band, bass at the floor, and a kick hops up the stack.
    // Don't let a cube's size follow the music: a smaller course opens gaps that show the far side,
    // and flickers.
    // In silence a faint light climbs it slowly.
    float calm = (h - fract(uTime * 0.09) * 1.3 + 0.15) / 0.1;
    float lv = smoothstep(0.35, 1.0, musicLevel(h, uP_react, 0.0)) + 0.6 * exp(-calm * calm) * (1.0 - music(uP_react)) * uShow;
    float hop = hopAt(h);
    // Don't draw a face with a cube against it, nor a cube with all three hidden (half of them, on
    // the far side). That holds only while this course and those beside it stand whole and still:
    // when the build or a hop moves them apart, a gap may show the face.
    float dh = s / span, f2, d2;
    if (grow > 0.999 && drop < 1e-3 && buildAt(h + dh, f2, d2) > 0.999 && d2 < 1e-3
            && abs(hopAt(h + dh) - hop) < 0.02 && abs(hopAt(h - dh) - hop) < 0.02) {
        vec3 e = sign(uEye - c), n = gridN(s);
        for (int i = 0; i < 3; i++) {
            vec3 to = cell;
            to[i] += e[i];
            if (to[i] >= 0.0 && to[i] < n[i] && texelFetch(uPass_cells, ivec2(cellTexel(to, s)), 0).a > 0.5) vOpen[i] = 0;
        }
        if (vOpen.xyz == ivec3(0)) return;
    }
    c.y += (drop + hop * 0.8) * s;
    float half_ = 0.5 * s * grow;
    float w = -(uView * vec4(c, 1.0)).z;
    float px = uProj[1][1] * 0.5 * uScreen.y / max(w, 1e-3);     // screen px per unit at its depth
    vCube = vec4(c, half_);
    // The edges: full where a cube is 10 px or more on the screen, none under 5.
    vTone = vec4(lv, fresh, hop, smoothstep(5.0, 10.0, 2.0 * half_ * px));
}
//! geometry
// The faces towards the eye, three at most. A point sprite with a ray cast at the box in every
// pixel costs twice as much.
layout(points) in;
layout(triangle_strip, max_vertices = 12) out;
in vec4 vCube[];
in vec4 vTone[];
flat in ivec4 vOpen[];
out vec2 vAt;                           // -1..1 across the face
flat out vec3 vCol;                     // the face's colour, lit
flat out vec3 vMix;                     // how new it is, its hop, its edge's strength
void main() {
    float r = vCube[0].w;
    if (r <= 0.0) return;
    vec3 c = vCube[0].xyz, eye = uEye - c;
    mat4 m = uProj * uView;
    vec4 at = m * vec4(c, 1.0);
    // A little nearer for each higher course. Where one sinks into another their sides are in one
    // plane, and which one shows would change from pixel to pixel.
    at.z -= float(vOpen[0].w) * r * 3e-5 * at.w;
    for (int i = 0; i < 3; i++) {
        if (abs(eye[i]) <= r || vOpen[0][i] == 0) continue;     // (seen edge-on or from inside, or covered)
        vec3 n = vec3(0.0), a = vec3(0.0), b = vec3(0.0);
        n[i] = sign(eye[i]);
        a[(i + 1) % 3] = 1.0;
        b[(i + 2) % 3] = 1.0;
        float lit = 0.22 + 0.5 * max(dot(mat3(uView) * n, KEY), 0.0) + 0.28 * (0.5 + 0.5 * n.y);
        lit *= lit;
        vec3 col = lit < 0.5 ? mix(uBg * 0.7, uN4, lit * 2.0) : mix(uN4, uN6, lit * 2.0 - 1.0);
        // A course that its band lights glows from the top faces down.
        col = mix(col, lightInk(0.1 + 0.55 * vTone[0].x), vTone[0].x * (0.15 + 0.6 * max(n.y, 0.0)));
        for (int k = 0; k < 4; k++) {
            vec2 q = vec2(k & 1, k >> 1) * 2.0 - 1.0;
            gl_Position = at + m * vec4((n + a * q.x + b * q.y) * r, 0.0);
            vAt = q;
            vCol = col;
            vMix = vTone[0].yzw;
            EmitVertex();
        }
        EndPrimitive();
    }
}
//! fragment
in vec2 vAt;
flat in vec3 vCol, vMix;
void main() {
    // The face's edges, 1 px wide, by this pixel's distance from the sides in pixels. A line fades
    // out where the face is too narrow for two lines and a face between: a top seen edge-on would
    // flicker as the camera rises.
    vec2 a = abs(vAt), fw = max(fwidth(a), vec2(1e-4));
    vec2 line = (1.0 - clamp((1.0 - a) / fw - 0.25, 0.0, 1.0)) * smoothstep(5.0, 10.0, 2.0 / fw);
    float edge = max(line.x, line.y) * vMix.z;
    vec3 col = mix(vCol, uN7, edge * 0.55);
    // New cubes and hopping ones are lit along their edges first.
    float hot = clamp(max(vMix.x * 1.3, vMix.y), 0.0, 1.0);
    col = mix(col, lightInk(0.2 + 0.4 * hot), hot * 0.55);
    col = mix(col, lightInk(0.5 + 0.5 * hot), edge * hot);
    outColor = stageLit(col);
}
