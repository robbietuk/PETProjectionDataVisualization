# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: what the card of the 3D scanner view says about a data set, and its detectors."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Final, NamedTuple

from ..model import GeometryNote, ProjDataInfo, Selection, SliceMode
from .formatting import describe_geometry_note
from .scanner_boxes import DetectorBoxes, build_boxes

SCANNER_TITLE: Final = "Scanner view"

_log = logging.getLogger(__name__)


class ScannerCard(NamedTuple):
    boxes: DetectorBoxes | None  # None without a 3D view
    title: str
    note: str  # why there is no 3D view; "" if there is


NO_CARD: Final = ScannerCard(None, SCANNER_TITLE, describe_geometry_note(GeometryNote.UNREADABLE))


def scanner_card(info: ProjDataInfo) -> ScannerCard:
    """Never raises: a problem with the scanner only costs the 3D view, the slices do not need it."""
    if (geometry := info.geometry) is None:
        return ScannerCard(None, SCANNER_TITLE, describe_geometry_note(info.geometry_note))
    if not info.geometry_fits():
        _log.warning("%s: the scanner geometry is not that of the data's bins", info.path or info.name)
        return NO_CARD
    try:
        boxes = build_boxes(geometry)
    except Exception:  # noqa: BLE001 - whatever goes wrong, see above
        _log.warning("%s: no 3D view", info.path or info.name, exc_info=True)
        return NO_CARD
    return ScannerCard(boxes, f"{SCANNER_TITLE} (invented scanner)" if geometry.invented else SCANNER_TITLE, "")


def view_angle(info: ProjDataInfo, sel: Selection, frozen: Mapping[str, int] | None) -> float | None:
    """The angle phi of the view on screen, in radians: the viewgram's, or in the other slice types, which show
    every view, that of the frozen LOR. None without one, or if the geometry is not known. Not the view number
    times a step: mashed views can start at an angle other than 0."""
    if (geometry := info.geometry) is None:
        return None
    if sel.slice_mode is SliceMode.VIEWGRAM:
        return geometry.phi[sel.view - geometry.min_view]
    return None if frozen is None else geometry.phi[frozen["view"] - geometry.min_view]
