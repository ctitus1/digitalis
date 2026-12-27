"""Colours and rectangles in the form that GTK and cairo take them."""
from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Graphene", "1.0")
from gi.repository import Gdk, Graphene  # noqa: E402

GREY = "#808080"                        # for a colour that is missing or can't be read


def rgba(colour: str | None, alpha: float = 1.0) -> Gdk.RGBA:
    c = Gdk.RGBA()
    if not colour or not c.parse(colour):
        c.parse(GREY)
    c.alpha = max(0.0, min(1.0, alpha))
    return c


def rgb(colour: str | None) -> tuple[float, float, float]:
    c = rgba(colour)
    return c.red, c.green, c.blue


def rect(x: float, y: float, w: float, h: float) -> Graphene.Rect:
    return Graphene.Rect().init(x, y, max(0.0, w), max(0.0, h))
