# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the image a pane shows, ready to draw (Qt-free, no state)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from .read_only import make_read_only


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

    def __post_init__(self) -> None:
        make_read_only(self, data=self.data)

    @property
    def x1(self) -> float:
        return self.x0 + self.width

    @property
    def y1(self) -> float:
        return self.y0 + self.height

    def part_at(self, x: float, y: float) -> tuple[float, float]:
        """Where the axis coordinates ``(x, y)`` lie on the image, as fractions of its width and height."""
        return (x - self.x0) / self.width, (y - self.y0) / self.height


def same_place(cursor: tuple[float, float], old: DisplayImage, new: DisplayImage) -> tuple[float, float]:
    """The axis coordinates on ``new`` of the point of the screen that was ``cursor`` on ``old``: both images
    fill the same plot, whatever their size."""
    if (old.x0, old.y0, old.width, old.height) == (new.x0, new.y0, new.width, new.height):
        return cursor
    return (
        new.x0 + (cursor[0] - old.x0) / old.width * new.width,
        new.y0 + (cursor[1] - old.y0) / old.height * new.height,
    )


def display_values(data: npt.NDArray[np.float32], log_display: bool) -> npt.NDArray[np.float32]:
    """The pixels to draw for ``data``: the counts, or log(1 + x) of them."""
    if log_display:
        return np.log1p(np.clip(data, 0, None)).astype(np.float32)
    return np.ascontiguousarray(data, dtype=np.float32)
