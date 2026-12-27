# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Refuse TOF data that STIR reads from the wrong place in the file.

STIR adds up the values of one TOF bin in a 32-bit ``int`` to find where the next TOF bin starts
(``ProjDataFromStream::activate_TOF``). Above ``MAX_TOF_BIN_SIZE`` the sum overflows, and every TOF bin but
the first gives an error or the values of another place, without a word. Data without TOF does not use that
sum. See https://github.com/UCL/STIR/issues/1838.
"""

from __future__ import annotations

from ..model.info import ProjDataInfo, TofTooLargeError

MAX_TOF_BIN_SIZE = 2**31 - 1
# STIR's development version calls itself 6.6 and still has the fault. A build of it with the fix cannot be told
# from one without, so both are refused. Lower this only if no STIR of that version without the fix is in use.
LAST_AFFECTED_STIR = (6, 6)


def refuse_too_large_tof(info: ProjDataInfo, stir_version: tuple[int, int] | None) -> None:
    """Raises ``TofTooLargeError`` for data that this version of STIR (None: unknown, taken as affected) reads
    wrongly."""
    if info.num_tof_bins <= 1 or (stir_version is not None and stir_version > LAST_AFFECTED_STIR):
        return
    size = info.total_bins // info.num_tof_bins
    if size > MAX_TOF_BIN_SIZE:
        stir = "this STIR" if stir_version is None else f"STIR {stir_version[0]}.{stir_version[1]}"
        raise TofTooLargeError(
            f"the data has {size:,} values in each TOF bin (all segments, views, axial and tangential positions), "
            f"and {stir} can only read up to {MAX_TOF_BIN_SIZE:,}. Above that it shows wrong values for every TOF bin "
            "but the first (https://github.com/UCL/STIR/issues/1838). Data with fewer segments or views, or without "
            "TOF, can be opened"
        )
