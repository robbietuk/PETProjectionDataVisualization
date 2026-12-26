# SPDX-License-Identifier: Apache-2.0
# Partial type stub for pyqtgraph.colormap (see __init__.pyi).
from collections.abc import Sequence
from typing import overload

import numpy as np
import numpy.typing as npt

class ColorMap:
    def __init__(self, pos: Sequence[float], color: Sequence[tuple[int, int, int]]) -> None: ...
    def getLookupTable(self, start: float = ..., stop: float = ..., nPts: int = ...,
                       alpha: bool | None = ...) -> npt.NDArray[np.uint8]: ...

@overload
def get(name: str, source: None = ..., skipCache: bool = ...) -> ColorMap: ...   # raises if not found
@overload
def get(name: str, source: str, skipCache: bool = ...) -> ColorMap | None: ...
