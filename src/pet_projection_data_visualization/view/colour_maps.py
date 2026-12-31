# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the colour maps of the image."""

from __future__ import annotations

import pyqtgraph as pg


def colormap(name: str, reverse: bool = False) -> pg.ColorMap:
    """The colour map called ``name``, from its other end with ``reverse``. Grey if pyqtgraph has no such map."""
    if reverse:
        stops, colours = colormap(name).getStops()
        return pg.ColorMap(1 - stops[::-1], colours[::-1])  # a new one: pyqtgraph shares those of ``get``
    if name != "grey":
        try:
            return pg.colormap.get(name)
        except Exception:  # noqa: BLE001 - fall through to grey
            pass
    # guardlint: ignore[python/no-fixed-colour] a colour map for data, the same in both themes
    return pg.ColorMap([0.0, 1.0], [(0, 0, 0), (255, 255, 255)])
