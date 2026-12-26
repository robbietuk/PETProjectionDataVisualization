# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Adapter: any ``StirProjDataHandle`` -> the model's ``ProjDataSource``."""

from __future__ import annotations

import os

import numpy as np
import numpy.typing as npt

from ..model.geometry import NO_GEOMETRY, ScannerGeometry
from ..model.info import ProjDataInfo
from .gateway import StirGateway, StirProjDataHandle


class StirProjDataSource:
    def __init__(self, handle: StirProjDataHandle) -> None:
        self._handle = handle
        lay = handle.layout()
        geometry = handle.geometry()
        self.info = ProjDataInfo(
            name=handle.name,
            min_segment=lay.min_segment,
            max_segment=lay.max_segment,
            min_view=lay.min_view,
            max_view=lay.max_view,
            min_tangential=lay.min_tangential,
            max_tangential=lay.max_tangential,
            axial_ranges=dict(lay.axial_ranges),
            min_tof=lay.min_tof,
            max_tof=lay.max_tof,
            extra=dict(handle.metadata()),
            geometry=geometry if isinstance(geometry, ScannerGeometry) else None,
            geometry_note=geometry if isinstance(geometry, str) else NO_GEOMETRY,
        )

    def get_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return self._handle.read_segment(segment, tof_bin)

    def get_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return self._handle.read_sinogram(segment, axial, tof_bin)


def open_stir_source(
    obj: object, stir_path: str | None = None, gateway: StirGateway | None = None
) -> StirProjDataSource:
    """``obj`` is a filename or a ``stir.ProjData``. ``gateway`` defaults to the real SWIG one."""
    if gateway is None:
        from .swig_gateway import SwigStirGateway  # imported here so the module can be loaded without stir

        gateway = SwigStirGateway(stir_path=stir_path)
    handle = gateway.open(os.fspath(obj)) if isinstance(obj, (str, os.PathLike)) else gateway.wrap(obj)
    return StirProjDataSource(handle)
