// DIGITALIS · what every look's pass is given (media.py LookRunner sets those the program uses).
// The names are a contract with looks, mesh passes and the user's own looks
// (widgets/wall/lookmeta.py). Colours come only from the palette below, so a mode switch or
// IRIDIUM's hue reaches every look without code there.

// ── frame
uniform vec2 uRes;              // this pass's target, px
uniform vec2 uScreen;           // the screen's, px
uniform float uPx;              // screen px per logical px (1.25 here)
uniform float uTime;            // the look's clock, s (starts again from zero now and then: a cut)
uniform float uDt;              // s since the last frame (media.py; 0 where nobody sets it: perFrame)
uniform float uFlow;            // rows fallen, as the code rains' (9 a second, faster with the music)
uniform float uDim;             // the screen's dim (a scratchpad, performance mode): finish() applies it
uniform float uShow;            // what moves, faded out and back in around a clock restart
uniform vec4 uPanel;            // where the source shows, in screen uv (x0, y0, x1, y1); 0 0 1 1 = fill
uniform vec2 uCellGrid;         // a `cells` target's size in cells
uniform float uGlyphs;          // how many glyphs the atlas holds

// ── palette (eased in OKLab by the wall; n: neutrals, a: the mode's accent ramp)
uniform vec3 uBg, uBg2, uN3, uN4, uN5, uN6, uN7, uN9, uN10, uFg, uA5, uA7, uAcc, uA10, uHead, uA12;
uniform vec3 uCmap[16];         // the mode's sequential colormap, dark to bright

// ── audio (the wall's Audio: cava's 40 bins, kicks, the rain's 20 bands)
uniform float uBands[40];       // left channel treble->bass, then right bass->treble
uniform float uBass, uHigh, uMusic;
uniform vec4 uKickAge, uKickAmp;
uniform sampler2D uHist;        // the bins over the last 4.3 s, 60 rows/s: R spectrum, G kick flash
uniform float uHistHead;
uniform float uLv[20];          // each band bass->treble against its own recent loudest (0..1)
uniform float uPulse[20];       // each band's onsets
uniform float uEq[40];          // the bins, smoothed (quick up, slow down)
uniform float uRF[20];          // each band's own clock, bass->treble: rows fallen, 7.65 a second in silence,
                                // faster with its level and on each kick (the rain's; musicClock() reads it)

// ── source
uniform sampler2D uSrc;         // the working image: RGB, luma in .a, mipmapped
uniform vec2 uSrcSize;
uniform float uSrcT;            // the source's time (s into the clip)
uniform float uNewFrame;        // 1 on the frame a new image arrived

// ── history (looks with //! history N)
uniform sampler2DArray uPast;   // the last N working images; layer uPastHead is the newest
uniform float uPastHead, uPastN;

// ── mesh (set by mesh.py)
uniform sampler2D uGbuf;        // view-space normal.xyz + linear depth
uniform sampler2D uGaux;        // lambert, fresnel, cavity, object height
uniform samplerCube uCube;      // the virtual LiDAR's view
uniform mat4 uProj, uView, uInvProj;
uniform vec2 uNearFar, uFocus;  // focus: distance, aperture
uniform vec3 uSensor;
uniform float uSweep;

// ── other
uniform sampler2D uPrev;        // a feedback pass's own last output
uniform sampler2D uBlue;        // 64x64 blue noise (R)
uniform sampler2D uAtlas;       // the glyph atlas (the rain's)
uniform vec2 uAtlasGrid;        // its columns, rows
uniform float uRamp[64];        // glyph numbers by ink, faint to dense
uniform vec4 uTrk[16];          // perception overlay: box (uv x0 y0 x1 y1)
uniform vec4 uTrkMeta[16];      // its id, velocity x y (uv/s), age (s)
uniform float uTrkN;
uniform vec4 uTrkCull[16];      // the screen px (x0 y0 x1 y1) all a box draws falls in (media.box_reach)
