# SPDX-License-Identifier: Apache-2.0
"""VIEWMODEL layer: the sizes of the cache that *Settings* offers, and the one stored between sessions."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

from ..model.dataset import DEFAULT_CACHE_BYTES
from .options import ChoiceOptions

KEY: Final = "cache_bytes"  # in the stored settings: a number of bytes, or null for no limit
_MIB, _GIB = 1 << 20, 1 << 30
_SIZES = (256 * _MIB, 512 * _MIB, _GIB, 2 * _GIB, 4 * _GIB, 8 * _GIB, 16 * _GIB)


def _label(size: int | None) -> str:
    if size is None:
        return "No limit"
    if size == 0:
        return "Only what is on screen"
    text = f"{size // _GIB} GiB" if size % _GIB == 0 else f"{size / _MIB:.10g} MiB"
    return f"{text} (default)" if size == DEFAULT_CACHE_BYTES else text


def cache_options(current: int | None) -> ChoiceOptions[int | None]:
    """The sizes to choose from, smallest first, with ``current`` among them: ``--cache-size`` takes any number."""
    sizes = sorted({*_SIZES, *(() if current is None else (current,))})
    values: tuple[int | None, ...] = (*sizes, None)
    return ChoiceOptions(values, tuple(_label(size) for size in values))


def stored_choice(saved: Mapping[str, object]) -> dict[str, int | None]:
    """The size in the stored settings under ``KEY``; empty if the user has not chosen one, or if it is damaged."""
    size = saved.get(KEY, "")
    if size is None:
        return {KEY: None}
    return {KEY: size} if isinstance(size, int) and not isinstance(size, bool) and size >= 0 else {}
