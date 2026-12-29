# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""The narrow interface the viewer needs from STIR, expressed without any STIR types.

Two implementations are expected: ``SwigStirGateway`` (the real thing) and test fakes.
Nothing above this layer ever sees a ``stir`` object.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

import numpy as np
import numpy.typing as npt

from ..model.geometry import GeometryNote, ScannerGeometry
from ..model.stir_setup import StirInUse, StirNotFoundError

__all__ = ["ProjDataLayout", "StirGateway", "StirNotFoundError", "StirProjDataHandle"]


@dataclass(frozen=True)
class ProjDataLayout:
    """Index ranges (inclusive) as reported by STIR, and what it says about the scanner, which does not count when
    two layouts are compared."""

    min_segment: int
    max_segment: int
    min_view: int
    max_view: int
    min_tangential: int
    max_tangential: int
    min_tof: int
    max_tof: int
    axial_ranges: dict[int, tuple[int, int]]
    tof_mash_factor: int = 0  # 0: non-TOF data, or not known
    tof_mash_factor_known: bool = field(default=False, compare=False)
    scanner: str = field(default="", compare=False)  # its name, if known
    timing_resolution: float | None = field(default=None, compare=False)  # of the scanner, in ps, if known


@runtime_checkable
class StirProjDataHandle(Protocol):
    """One opened projection data set."""

    name: str
    warnings: tuple[str, ...]  # what STIR warned about while it opened the file, one line each

    def layout(self) -> ProjDataLayout: ...

    def metadata(self) -> dict[str, str]:
        """More (label, value) pairs to show, for what ``layout`` has no field for; may be empty."""
        ...

    def geometry(self) -> ScannerGeometry | GeometryNote:
        """Where the bins lie in the scanner, or the reason why that is not known.
        Never raises: a file without usable geometry can still be viewed."""
        ...

    def read_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """float32 array of shape (views, axial, tangential); must be validated by the implementation."""
        ...

    def read_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """float32 array of shape (views, tangential): one sinogram, much cheaper than a segment."""
        ...

    def read_viewgram(self, segment: int, view: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """float32 array of shape (axial, tangential): one viewgram, much cheaper than a segment."""
        ...


@runtime_checkable
class StirGateway(Protocol):
    @property
    def stir_version(self) -> tuple[int, int] | None:
        """Major and minor version of STIR, or None if it does not tell."""
        ...

    @property
    def stir_in_use(self) -> StirInUse:
        """Which STIR this is, and why it is not the one that the user chose, if so."""
        ...

    def open(self, filename: str) -> StirProjDataHandle:
        """Read a projection data file. Raises ``OSError`` if STIR cannot read it."""
        ...

    def wrap(self, projdata: object) -> StirProjDataHandle:
        """Wrap an already-loaded ``stir.ProjData`` object (opaque at this level: no STIR types here)."""
        ...
