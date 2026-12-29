# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Adapter: any ``StirProjDataHandle`` -> the model's ``ProjDataSource``."""

from __future__ import annotations

import logging
import os
from dataclasses import replace
from pathlib import Path

import numpy as np
import numpy.typing as npt

from ..model.geometry import GeometryNote, ScannerGeometry
from ..model.info import ProjDataInfo
from .gateway import StirGateway, StirProjDataHandle
from .interfile_header import InterfileHeader
from .tof_limit import refuse_ge_tof, refuse_too_large_tof

_log = logging.getLogger(__name__)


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
            tof_mash_factor=lay.tof_mash_factor,
            extra=dict(handle.metadata()),
            geometry=geometry if isinstance(geometry, ScannerGeometry) else None,
            geometry_note=geometry if isinstance(geometry, GeometryNote) else GeometryNote.MISSING,
            warnings=handle.warnings,
            scanner=lay.scanner,
            timing_resolution=lay.timing_resolution,
            tof_mash_factor_known=lay.tof_mash_factor_known,
        )

    def get_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return self._handle.read_segment(segment, tof_bin)

    def get_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return self._handle.read_sinogram(segment, axial, tof_bin)

    def get_viewgram(self, segment: int, view: int, tof_bin: int) -> npt.NDArray[np.float32]:
        return self._handle.read_viewgram(segment, view, tof_bin)


def open_stir_source(
    obj: object, stir_path: str | None = None, gateway: StirGateway | None = None
) -> StirProjDataSource:
    """``obj`` is a filename or a ``stir.ProjData``. ``gateway`` defaults to the real SWIG one.

    The header of an Interfile file is checked against its data file (see ``interfile_header``). A path that is too
    long for STIR, a header without a matrix size or that ends in a backslash and one whose data file is not named or no
    file (a folder, pipe or device) are refused, and so is TOF data that is too large for it or in GE's raw format (see
    ``tof_limit``)."""
    if gateway is None:
        from .swig_gateway import SwigStirGateway  # imported here so the module can be loaded without stir

        gateway = SwigStirGateway(stir_path=stir_path)
    if not isinstance(obj, (str, os.PathLike)):
        source = StirProjDataSource(gateway.wrap(obj))
        stir = gateway.stir_in_use
        if not stir_path:  # the caller chose this STIR by importing it, whatever the settings say
            stir = replace(stir, not_used=())
        source.info = replace(source.info, stir=stir)
        refuse_too_large_tof(source.info, gateway.stir_version)
        return source
    filename = os.fspath(obj)
    header = InterfileHeader.read(filename)
    if header is not None:
        header.refuse_too_long_path()
        header.refuse_endless_line()
        header.refuse_compressed()
        header.refuse_missing_matrix_size()
        header.refuse_no_file()
    try:
        source = StirProjDataSource(gateway.open(filename))
    except OSError as exc:
        if not_used := gateway.stir_in_use.not_used:  # else the STIR that was expected gets the blame
            _log.warning("Another STIR was used to read %s: %s", filename, "; ".join(not_used))
        why = None if header is None else header.why_not_opened()
        if why is None:
            raise
        raise why from exc
    refuse_ge_tof(source.info, filename)
    source.info = replace(source.info, name=Path(filename).name or filename, path=filename, stir=gateway.stir_in_use)
    if header is not None:  # first: too large a size may also be a mistake in the header
        source.info = replace(source.info, header=header.check(source.info.total_bins))
    refuse_too_large_tof(source.info, gateway.stir_version)
    return source
