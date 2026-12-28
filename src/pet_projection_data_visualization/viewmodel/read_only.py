# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: arrays that the view gets to draw, and cannot change (numpy only, no Qt)."""

from __future__ import annotations

from typing import TypeVar

import numpy as np
import numpy.typing as npt

_Item = TypeVar("_Item", bound=np.generic)


def read_only(data: npt.NDArray[_Item]) -> npt.NDArray[_Item]:
    """``data`` for the view, which cannot write to it: it may be the data set's cached segment, not a copy."""
    shown = data.view()
    shown.flags.writeable = False
    return shown


def make_read_only(shown: object, **arrays: npt.NDArray[np.generic] | None) -> None:
    """For ``__post_init__`` of a frozen dataclass: give it its ``arrays`` again, by the names of the fields, so that
    nobody who gets it can write to them. An array may be missing (None)."""
    for name, data in arrays.items():
        if data is not None:
            object.__setattr__(shown, name, read_only(data))
