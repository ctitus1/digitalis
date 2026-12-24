# 0015 The cursor over an edge, and who takes the press

`widgets/zones/edges.py` keeps a transparent layer surface over the edges of the windows. It asks for the cursor there and takes the press.
`tiles.Scene` decides both, so the cursor always shows what a press will do.

_Decided 2026-12-10, completed 2026-12-22. Seen on Hyprland 0.53.3._

## Context

Hyprland's own resize by the border (`general:resize_on_border`) knows only corners.
A press anywhere on a border takes the corner of the quarter it is in: the side of a floating window changed its height too, and the line between two tiles moved the split across it as well. No option changes that.
So the zones move edges themselves, and then Hyprland's cursor is wrong. In sweeps along every edge, 727 of 1,587 points showed another cursor than the press deserved:

| Where | What Hyprland shows |
|---|---|
| An edge that is being dragged | The arrow. It shows a border's cursor only with no button down, or in a resize of its own |
| The strip above a title bar, and the lower half of the gap between two windows above each other | Nothing. A decoration isn't a border |
| The band inside a window that counts as edge | The app's cursor |
| A corner | A corner's cursor within about 15 px, where the zones have a quarter of each side |

Only the client that the pointer is in can ask for a cursor (cursor-shape-v1), and a held button keeps the pointer in the surface where it was pressed.

Tried and dropped:

- A GTK window. GTK attaches no buffer to a window that draws nothing, so it never mapped.
- The double arrows on the line between two tiles. The fan of the window whose half of the gap the pointer is in says more, and Hyprland's own does the same.

## Decision

- **One surface a screen,** above the windows, on a Wayland connection of its own. Its input region is `Scene.strips()`. The pointer enters it there and nowhere else, and it asks for the shape of that strip.
- **Hyprland starts no resize** from a layer surface, and the app below gets no press. `drag_line` and `drag_float` move the edge.
- **No cost:** the surface is one pixel, stretched. It tells Hyprland that no part of it is visible (`hyprland_surface_v1`, `set_visible_region`). Without that, Hyprland blended it over the screen in each frame.
- **A menu over a gap keeps its clicks.** A menu that has grabbed the pointer holds it, so the pointer is over a strip without having entered it. `Edges.pointer` sees that and takes the strips away until the pointer has left.
- **What counts as edge:** the gap, 5 px inside a window (a scrollbar is 12 to 15 px wide), up to 8 px of a terminal's padding, and the top 4 px of a title bar. That gives 22 to 28 px to grab between two tiles that are 12 px apart.
- **Menus of X11 apps** aren't windows here (`common/xpopup.py`). As windows, they had resize cursors along their sides, and Steam closed a menu when the pointer left it for a strip.

GPU time for a frame, forced full redraws at 2560 x 1600 on an integrated Intel GPU, medians of 5:

| Without strips | With them, blended | With them, marked as invisible |
|---|---|---|
| 2.38 ms | 2.64 ms | 2.40 ms |

## Consequences

- The strips are worked out again after each event that can move an edge, and once more 0.4 s later, when the layout has settled. During an edge drag they stay as they were at the press.
- A compositor without the protocols keeps its own cursors. Edges still move alone, because a press on the border ends Hyprland's resize as it begins.
- In a band inside a window, a press is an edge only while the surface is there (`Edges.live`). Otherwise the app has it too.
- `tests/windows/test_xpopup.py` holds that menus have no edges. No test has the cursors: sweep along the edges of tiled and floating windows by hand.

## Remove when

Hyprland can resize by one edge, and shows that edge's cursor during the drag.
