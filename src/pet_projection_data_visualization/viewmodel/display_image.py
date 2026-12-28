# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the image as the view draws it, and its place on the plot."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt


@dataclass(frozen=True)
class DisplayImage:
    """A ready-to-draw image: values (log-transformed if requested) and its rectangle in axis
    coordinates, where integer positions are pixel centres."""

    data: npt.NDArray[np.float32]
    x0: float
    y0: float
    width: float
    height: float
    row_label: str
    col_label: str
    title: str


def same_place(cursor: tuple[float, float], old: DisplayImage, new: DisplayImage) -> tuple[float, float]:
    """The axis coordinates on ``new`` of the point of the screen that was ``cursor`` on ``old``: both images
    fill the same plot, whatever their size."""
    if (old.x0, old.y0, old.width, old.height) == (new.x0, new.y0, new.width, new.height):
        return cursor
    return (
        new.x0 + (cursor[0] - old.x0) / old.width * new.width,
        new.y0 + (cursor[1] - old.y0) / old.height * new.height,
    )
