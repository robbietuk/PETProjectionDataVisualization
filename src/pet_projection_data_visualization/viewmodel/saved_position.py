# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: where the user is in a data set, as plain JSON-able values, to go back to in a later session.

What is read may be damaged, or written by another version: a part that makes no sense is left out on its own."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

import numpy as np

from ..model import ProjDataInfo, Selection, SliceMode, TofMode
from .levels import LARGEST_VALUE, LevelLock
from .profiles import LOR_AXES, FreeLine, Lor

_INDICES = ("segment", "axial", "view", "tangential", "tof")  # the axial range depends on the segment


@dataclass(frozen=True)
class DrawnLine:
    """The free profile line as the user drew it, and the row and column axis of the image it was drawn on."""

    line: FreeLine
    axes: tuple[str, str]


@dataclass(frozen=True)
class Position:
    # guardlint: ignore[python/no-model-through-viewmodel] only for the pane's view model, which keeps it to itself
    selection: Selection
    lock: LevelLock | None = None  # None: the colour levels follow each slice
    frozen: Lor | None = None  # what the profiles are frozen at
    drawn_line: DrawnLine | None = None


def _bins(info: ProjDataInfo) -> list[list[int]]:
    """The first and last bin of every axis, to tell data of other dimensions."""
    return [
        [info.min_view, info.max_view],
        [info.min_tangential, info.max_tangential],
        [info.min_tof, info.max_tof],
        *([segment, *info.axial_range(segment)] for segment in info.segments),
    ]


def position_to_save(position: Position, info: ProjDataInfo) -> dict[str, object]:
    sel, lock, drawn = position.selection, position.lock, position.drawn_line
    return {
        "bins": _bins(info),
        **{dim: sel.get(dim) for dim in _INDICES},
        "slice_mode": sel.slice_mode.name,
        "tof_mode": sel.tof_mode.name,
        "levels": None if lock is None else {"low": lock.lo, "high": lock.hi, "log": lock.log},
        "frozen": position.frozen,
        "free_line": None if drawn is None else {"ends": list(drawn.line), "axes": list(drawn.axes)},
    }


def saved_position(saved: Mapping[str, object], info: ProjDataInfo) -> Position | None:
    """What ``position_to_save`` returned, or None if that was for data of other dimensions."""
    if saved.get("bins") != _bins(info):
        return None
    selection = Selection.initial(info)
    for dim in _INDICES:
        if (index := _whole(saved.get(dim))) is not None:
            selection = selection.with_value(info, dim, index)
    slice_mode, tof_mode = saved.get("slice_mode"), saved.get("tof_mode")
    if isinstance(slice_mode, str) and slice_mode in SliceMode.__members__:
        selection = selection.with_slice_mode(SliceMode[slice_mode])
    if isinstance(tof_mode, str) and tof_mode in TofMode.__members__ and info.is_tof:
        selection = selection.with_tof_mode(TofMode[tof_mode])
    return Position(
        selection, _lock(saved.get("levels")), _frozen(saved.get("frozen"), info), _drawn(saved.get("free_line"))
    )


def entries(value: object) -> dict[str, object]:
    """``value`` as the entries of a JSON object; none if it is something else."""
    return {str(k): v for k, v in cast(dict[object, object], value).items()} if isinstance(value, dict) else {}


def numbers(value: object, count: int) -> list[float] | None:
    """``value`` as a list of ``count`` numbers that a float32 can hold, or None. NaN is not one."""
    items = cast(list[object], value) if isinstance(value, list) else []
    found = [
        float(v)
        for v in items
        if isinstance(v, (int, float)) and not isinstance(v, bool) and -LARGEST_VALUE <= v <= LARGEST_VALUE
    ]
    return found if len(found) == len(items) == count else None


def _whole(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _lock(value: object) -> LevelLock | None:
    saved = entries(value)
    levels, log = numbers([saved.get("low"), saved.get("high")], 2), saved.get("log")
    if levels is None or not isinstance(log, bool):
        return None
    low, high = levels
    # as for typed levels: switching the log display off must not make one infinite
    largest = float(np.log1p(LARGEST_VALUE)) if log else LARGEST_VALUE
    return LevelLock(low, high, log) if low < high <= largest else None


def _frozen(value: object, info: ProjDataInfo) -> Lor | None:
    saved = entries(value)
    lor = {axis: index for axis in LOR_AXES if (index := _whole(saved.get(axis))) is not None}
    if len(lor) != len(LOR_AXES):
        return None
    at = Selection.initial(info)
    for axis in LOR_AXES:  # the segment first
        at = at.with_value(info, axis, lor[axis])
    return lor if all(at.get(axis) == lor[axis] for axis in LOR_AXES) else None


def _drawn(value: object) -> DrawnLine | None:
    saved = entries(value)
    ends, axes = numbers(saved.get("ends"), 4), saved.get("axes")
    names = [a for a in cast(list[object], axes) if isinstance(a, str)] if isinstance(axes, list) else []
    if ends is None or len(names) != 2:
        return None
    return DrawnLine((ends[0], ends[1], ends[2], ends[3]), (names[0], names[1]))
