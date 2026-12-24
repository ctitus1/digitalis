# Wallpaper effects

The <!--n:effects-->54<!--/n--> effects and layers a wallpaper can have, what they look like, and what each one lets you change.

The [wallpaper manager](../guides/wallpapers.md#draw-it-another-way) draws every one of them on your own picture, which says more than a table can. In
commands, use the ID, as in `digitalis wall effect ink` when a model is on. Most have a **Music** setting, from nothing to 100%. You can also
[write one](../guides/write-an-effect.md).

## For videos and models

These run on both. The last frames linger in some of them: that's *Hold* in Fluid and Mosh, *Echoes* in Tunnel and *Persistence* in Trace and Tube.

<!-- facts: effects kind="shared" -->
| Name | ID | What you see | Settings |
|---|---|---|---|
| **Blocks** | `blocks` | A city of blocks seen from above, tallest where the picture is bright. | Block size, Height, Music |
| **Cells** | `cells` | A mosaic. Each cell takes the brightness of the picture under it. | Cell size, Irregularity, Borders, Music |
| **Fluid** | `fluid` | The picture as ink in water, stirred by whatever moves in it. | Hold, Stir, Music |
| **Glass** | `glass` | The picture through fluted glass, a strip to every rib. | Ribs, Refraction, Fringe, Music |
| **Grade** | `grade` | The picture as it is, with its colours pulled towards the accent. | Accent shift, Saturation, Contrast, Music |
| **Halftone** | `halftone` | Printed like a newspaper photograph, with bigger dots where it's bright. | Cell size, Shape, Angle, Music |
| **Kaleido** | `kaleido` | The middle of the picture, folded between mirrors and turning slowly. | Segments, Spin, Zoom, Music |
| **Paint** | `paint` | The picture in flat strokes with crisp edges, on canvas. | Brush size, Tones, Canvas, Music |
| **Plate** | `plate` | The picture pressed into metal, with a light going round it. | Depth, Lamp speed, Gloss, Music |
| **React** | `react` | A chemical pattern that grows like coral, wherever the picture is bright. | Growth, Detail, Music |
| **Ridge** | `ridge` | Rows of peaks, like the plot of a pulsar, highest where the picture is bright. | Rows, Lift, Ink, Music |
| **Slit** | `slit` | Each part of the picture shows a different moment, so movement turns into ribbons. | Split by, Frames, Music |
| **Swarm** | `swarm` | Nearly 200,000 particles, settling wherever the picture is bright. | Gather, Trails, Music |
| **Thermal** | `thermal` | As a thermal camera would show it, with brightness standing in for heat. | Contrast, Bands, Music |
| **Topo** | `topo` | The picture as a contour map: the brighter the spot, the higher the ground. | Contours, Tint, Bold lines, Music |
| **Trace** | `trace` | An oscilloscope draws the outlines, and whatever moves leaves a tail. | Brightness, Persistence, Grid, Music |
| **Tube** | `tube` | An old one-colour screen, with its curved glass and scan lines. | Curvature, Lines, Persistence, Music |
| **Tunnel** | `tunnel` | A camera pointed at its own monitor: every bright shape leaves a train of copies. | Speed, Echoes, Twist, Direction, Music |
<!-- /facts -->

## For videos

An effect with the same name under models is drawn another way.

<!-- facts: effects kind="video" -->
| Name | ID | What you see | Settings |
|---|---|---|---|
| **Detect** | `detect` | The video in greys, with a numbered box on whatever moves. | Sensitivity, Box limit, Edges, Music |
| **Dither** | `dither` | Two colours and nothing between. How close the dots sit does the shading. | Pixel size, Method, Ink coverage, Ink, Music |
| **Glyph** | `glyph` | The picture written in falling code, with the densest characters where it's bright. | Density, Trail length, Music, Ink, Invert |
| **Mosh** | `mosh` | New frames push the old picture about instead of replacing it, so one shot melts into the next. | Hold, Smear, Music |
| **Scan** | `scan` | The picture as a laser scan, with the bright parts standing out towards you. | Relief, Point density, Camera sway, Music |
| **Sort** | `sort` | Pixels line up by brightness within each column, which pulls the picture into streaks. | Lower limit, Upper limit, Streak length, Direction, Music |
<!-- /facts -->

*Scan* draws 480 × 240 points at its highest density.

## For models

These need the shape of a 3D model.

<!-- facts: effects kind="model" -->
| Name | ID | What you see | Settings |
|---|---|---|---|
| **Aura** | `aura` | Rings in the shape of the model, spreading out from it. | Ring spacing, Reach, Speed, Music |
| **Circuit** | `circuit` | A circuit board wrapped round the model, with current running along the tracks. | Trace density, Chips, Speed, Music |
| **Clay** | `clay` | Grey clay in soft shadow, its edges lit from below. | Shadows, Tones, Rim, Music |
| **Cloud** | `cloud` | The model comes apart into drifting dust, then settles back. | Points, Cycle, Scatter, Music |
| **Contour** | `contour` | Lines of equal height, and a cut moving through the model to show the inside. | Spacing, Sweep speed, Plane tilt, Cutaway, Music |
| **Crawl** | `crawl` | Code rain running down the model's skin. | Row density, Speed, Resting code, Music, Colour |
| **Dither** | `dither` | Shaded in dots. Set to SURFACE, they turn with the model. | Pixel size, Method, Ink coverage, Ink, Outline, Music |
| **Draft** | `draft` | A technical drawing, with the hidden edges dashed. | Edge density, Line spacing, Dimensions, Music |
| **Facet** | `facet` | Cut like a gem, in flat faces that glint as the light goes round. | Cuts, Glint, Edge glow, Music |
| **Ferro** | `ferro` | Liquid metal in spikes that grow with the bass. | Spikes, Waves, Gloss, Music |
| **Flow** | `flow` | Streams of light run round the model, every other one the opposite way. | Points, Streams, Speed, Music |
| **Glyph** | `glyph` | The model written in characters, densest where the light falls. | Density, Rain behind, Music, Colour |
| **Holo** | `holo` | A wireframe hologram, with a band of light climbing through it. | Edge density, Glow, Band speed, Music |
| **Ink** | `ink` | A pen drawing: flat greys, an outline, hatching in the shade. | Tones, Line weight, Hatching, Outline ink, Music |
| **Normals** | `normals` | Needles all over the surface, each pointing the way it faces there. | Needle spacing, Needle length, Shading lines, Music |
| **Scan** | `scan` | The model as a LiDAR sees it, with gaps where the beams can't reach. | Sensor orbit, Beams, Beam focus, Music |
| **Shafts** | `shafts` | A light behind the model, with the model's shadow cut out of its beams. | Beams, Reach, Haze, Music |
| **Shatter** | `shatter` | The model breaks into tumbling pieces and pulls itself together again. | Chunk size, Force, Fracture wave, Music |
| **Spectra** | `spectra` | The model sliced into rings that swell with the music, bass at the bottom. | Points, Slices, Swell, Music |
| **Tear** | `tear` | A hologram from a bad projector: its rows slip sideways and leave a ghost. | Line spacing, Tearing, Ghost image, Music |
| **Voxel** | `voxel` | Built from cubes, and now and then built again from the floor up. | Cube size, Rebuild rate, Music |
| **Wax** | `wax` | Wax with a light inside, brightest where it's thin. | Density, Inner light, Gloss, Music |
| **X-ray** | `xray` | See-through, and brighter wherever surfaces overlap. | Brightness, Edge fade, Music |
<!-- /facts -->

## Layers

A layer lies over a scene, a video or a model, on top of its effect. Four fit at once. They're drawn from back to front in the order of this list,
whichever you add first. All scenes share one set.

<!-- facts: effects kind="layer" -->
| Name | ID | What you see | Settings |
|---|---|---|---|
| **Pulse rings** | `rings` | Range rings, and the spectrum drawn as a circle round the centre. | Range rings, Spectrum, Music |
| **Code rain** | `rain` | Code falls in some of the columns, so the picture still shows between them. | Streams, Trail length, Ink, Dimming, Music |
| **Equaliser** | `eq` | A spectrum along the bottom edge, bass in the middle. | Height, Width, Music |
| **Detect boxes** | `boxes` | A numbered box on whatever moves, with dots where it's heading. |  |
| **HUD frame** | `hud` | Corner brackets, rulers and a running clock, with meters for bass and treble. | Frame, Meters, Music |
| **Scanlines** | `scanlines` | The dark lines of an old monitor, with a bar of light rolling down now and then. | Darkness, Line spacing, Rolling bar, Music |
| **Grain** | `grain` | Film grain and darker corners. | Grain, Dark corners, Music |
<!-- /facts -->

*Code rain* doesn't go over the effect Glyph or the two rain scenes, which are made of code already. *Detect boxes* goes over videos only, and not
over the effect Detect.

[All pages](../README.md)
