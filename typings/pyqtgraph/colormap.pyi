# SPDX-License-Identifier: Apache-2.0
# Partial type stub for pyqtgraph.colormap (see __init__.pyi).
from collections.abc import Sequence
from typing import overload

import numpy as np
import numpy.typing as npt

class ColorMap:
    def __init__(
        self,
        pos: Sequence[float] | npt.NDArray[np.float64],
        color: Sequence[tuple[int, int, int]] | npt.NDArray[np.generic],
    ) -> None: ...
    def getStops(self) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.generic]]: ...  # (positions, colours)
    def getLookupTable(
        self, start: float = ..., stop: float = ..., nPts: int = ..., alpha: bool | None = ...
    ) -> npt.NDArray[np.uint8]: ...

@overload
def get(name: str, source: None = ..., skipCache: bool = ...) -> ColorMap: ...  # raises if not found
@overload
def get(name: str, source: str, skipCache: bool = ...) -> ColorMap | None: ...
