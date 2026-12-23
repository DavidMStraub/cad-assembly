"""Colours: sRGBA floats in [0, 1], as the protocol stores them."""

from __future__ import annotations

import math
from collections.abc import Sequence

Color = tuple[float, float, float, float]

NAMED_COLORS: dict[str, str] = {
    "black": "#000000",
    "silver": "#c0c0c0",
    "gray": "#808080",
    "grey": "#808080",
    "white": "#ffffff",
    "maroon": "#800000",
    "red": "#ff0000",
    "purple": "#800080",
    "fuchsia": "#ff00ff",
    "green": "#008000",
    "lime": "#00ff00",
    "olive": "#808000",
    "yellow": "#ffff00",
    "navy": "#000080",
    "blue": "#0000ff",
    "teal": "#008080",
    "aqua": "#00ffff",
    "orange": "#ffa500",
}
"""The sixteen basic CSS colours, ``grey`` and ``orange``."""


def color(value: str | Sequence[float]) -> Color:
    """Read a colour as sRGBA floats.

    Accepts ``"#rrggbb"``, ``"#rrggbbaa"``, a name from :data:`NAMED_COLORS`,
    or three or four floats in [0, 1]. Opacity defaults to 1.
    """
    if isinstance(value, str):
        text = NAMED_COLORS.get(value.lower(), value)
        if not text.startswith("#") or len(text) not in (7, 9):
            raise ValueError(f"not a colour: {value!r}")
        try:
            channels = [int(text[i : i + 2], 16) / 255 for i in range(1, len(text), 2)]
        except ValueError:
            raise ValueError(f"not a colour: {value!r}") from None
    else:
        channels = [float(x) for x in value]
        if len(channels) not in (3, 4):
            raise ValueError(
                f"a colour needs three or four numbers, not {len(channels)}"
            )
        if not all(math.isfinite(x) and 0 <= x <= 1 for x in channels):
            raise ValueError(f"colour channels must be in [0, 1], not {channels}")
    if len(channels) == 3:
        channels.append(1.0)
    r, g, b, a = channels
    return (r, g, b, a)
