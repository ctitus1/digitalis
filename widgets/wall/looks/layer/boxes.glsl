//! look boxes
//! name "Detect boxes"
//! about "A numbered box on whatever moves, with dots where it's heading."
//! role layer
//! sources feed
//! needs image
//! slot 60
//! over any
//! except detect
//! history 2 0.25
//! motion clip
//! cost light
//! use boxes

// DETECT's motion pass and boxes, over any other effect on a video. The CPU's tracker reads the
// mask (media.py Tracker) and sends the boxes back as uTrk.

//! pass motion 96x60 readback new
void main() {
    outColor = motionCell(floor(gl_FragCoord.xy), vec2(96.0, 60.0), 0.5);
}

//! layer
vec4 layer(vec2 frag) {
    vec4 b = boxes(frag);
    return vec4(b.rgb, 1.0 - b.a);
}
