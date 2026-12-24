# 0028 Moving one line between tiles

`widgets/zones/tiles.py` finds out which window moves a line by resizing each window by 8 px and back, in one request that Hyprland answers without drawing.
Edge drags, and evening out the tiles, then resize that window.

_Decided 2026-12-10, completed by 2026-12-16. Seen on Hyprland 0.53.3 with the dwindle layout._

## Context

The dwindle layout is a binary tree of splits. Hyprland reports where the windows are and nothing of the tree.
The only request that moves a split is a resize of a window (`resizewindowpixel`).
Hyprland then moves the nearest split above that window on that axis (`DwindleLayout::resizeActiveWindow`). Which line that is depends on the tree.

Three rules get in the way:

1. A split whose two sides are both split the same way has no window that moves it, such as four columns made as two pairs.
2. The commands for splits (`togglesplit`, `swapsplit`, `splitratio`) act on the focused window only.
3. Hyprland starts the fade of a border from the colour set last, not from the one on the screen. A focus there and back lit the border of a window in the accent and faded it for 300 ms, even within one request.

Hyprland also refuses a resize that would leave a window under 1 px, and resizes a pseudotiled window by the pointer.

## Decision

- **Panes** (`build`): the frames of the windows are cut into rows and columns at every gap that runs the full length. Splits side by side in each other become one row, so three windows in a row get a third each.
- **Levers** (`probe`, `levers`): each window is resized by `PROBE` px, all windows are read, and the resize is undone. A window whose own edge went the whole way moves that line. A split at its limit of 5 or 95 % doesn't answer a push further, so it is probed the other way.
- **Lines without a lever** (`pry`): for evening out, one side's split is turned for the length of a request, so that its window answers for the split above. A drag leaves such a line to Hyprland's own resize.
- **Borders** (`place.hop`, `turned`): a window that needs focus for a command has the tag `digitalis-behind` meanwhile. Its rule keeps the border in the unfocused colour. `cursor:no_warps` keeps the pointer in place.
- **Snapping to a half** (`place.retile`) looks once after `movetoroot` and sends the rest in one request, so the windows glide once.

Evening out with `Super+=` takes about 50 ms.

## Consequences

- This depends on Hyprland answering a whole request before it draws.
- A floating window has no part in it. A workspace with a fullscreen or maximised window is left alone, a tab group is one pane, and a pseudotiled window is never a lever.
- Another layout than dwindle has no lines to move, and every part is floated.
- `tests/windows/test_zones.py` has a changed layout, with made-up answers. Four columns made as two pairs, a line at its limit and a corner where two lines meet have to be tried by hand.

## Remove when

Hyprland tells the tree of splits, or can move a split by itself.
