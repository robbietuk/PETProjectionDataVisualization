# SPDX-License-Identifier: Apache-2.0
"""The arrays that the view gets to draw."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pytest

from pet_projection_data_visualization.viewmodel.read_only import make_read_only


@dataclass(frozen=True)
class Shown:
    data: npt.NDArray[np.float64]
    mask: npt.NDArray[np.float64] | None = None

    def __post_init__(self) -> None:
        make_read_only(self, data=self.data, mask=self.mask)


def test_an_array_is_read_only_for_the_view_alone():
    own = np.zeros(3)
    shown = Shown(own)
    with pytest.raises(ValueError, match="read-only"):
        shown.data[0] = 1
    own[0] = 2  # the owner still can, and it is no copy
    assert shown.data[0] == 2


def test_an_array_may_be_missing():
    assert Shown(np.zeros(3)).mask is None
