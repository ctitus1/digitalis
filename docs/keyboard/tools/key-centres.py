"""Each key's centre (x, y in pixels) in the 1920x1080 frames of the mapping video, by row."""
# key centres in the 1920x1080 video frame: (name, x, y[, half-width])
R = {302: "Esc:100 F1:185 F2:272 F3:360 F4:447 F5:535 F6:622 F7:708 F8:795 F9:880 F10:965 F11:1050 F12:1135 ScrLk:1212 Ins:1296 Del:1380 PrtSc:1468 Home:1560 End:1652 Power:1738",
     378: "grave:88 1:175 2:268 3:362 4:457 5:555 6:652 7:748 8:843 9:937 0:1030 minus:1123 equal:1215 BackSpace:1350 NumLk:1472 KPslash:1564 KPstar:1655 KPminus:1745",
     473: "Tab:108 q:215 w:312 e:408 r:506 t:604 y:702 u:798 i:890 o:985 p:1077 bracketleft:1172 bracketright:1265 backslash:1370 KP7:1478 KP8:1570 KP9:1660",
     570: "Caps:115 a:237 s:333 d:432 f:530 g:628 h:725 j:822 k:916 l:1010 semicolon:1103 apostrophe:1195 Return:1340 KP4:1483 KP5:1575 KP6:1667",
     668: "LShift:120 z:282 x:378 c:478 v:577 b:677 n:773 m:870 comma:963 period:1058 slash:1153 RShift:1272 Up:1390 KP1:1487 KP2:1580 KP3:1673",
     765: "LCtrl:130 Win:278 LAlt:376 SpaceL:520 Space:672 SpaceR:830 AltGr:960 less:1045 Copilot:1125 Fn:1210 Left:1300 Down:1395 Right:1490 KP0:1587 KPdot:1680"}
KEYS = [(k.split(":")[0], int(k.split(":")[1]), y) for y, row in R.items() for k in row.split()]
KEYS += [("KPplus", 1755, 520), ("KPenter", 1770, 715)]
