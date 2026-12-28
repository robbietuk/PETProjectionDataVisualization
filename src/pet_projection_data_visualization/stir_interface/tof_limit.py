# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Refuse TOF data that STIR reads from the wrong place.

GE raw data (RDF9): STIR 6.5 adds up its TOF bins, but the development version after it keeps them, and then looks
for the values of a bin outside its own memory (``ProjDataGEHDF5::get_viewgram``), which can end the program.

Large data: STIR adds up the values of one TOF bin in a 32-bit ``int`` to find where the next TOF bin starts
(``ProjDataFromStream::activate_TOF``). Above ``MAX_TOF_BIN_SIZE`` the sum overflows, and every TOF bin but
the first gives an error or the values of another place, without a word. Data without TOF does not use that
sum. See https://github.com/UCL/STIR/issues/1838.
"""

from __future__ import annotations

from pathlib import Path

from ..model.info import ProjDataInfo, TofTooLargeError

GE_TOF_REFUSED = (
    "this version of STIR cannot read GE raw data (RDF9) with TOF without crashing. STIR 6.5 can show it without TOF"
)
_HDF5_SIGNATURE = b"\x89HDF\r\n\x1a\n"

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


def refuse_ge_tof(info: ProjDataInfo, filename: str) -> None:
    """Raises ``OSError`` for GE raw data with TOF bins: the only projection data in HDF5 that STIR reads. Every
    version is refused that keeps them, as none that reads them rightly is known."""
    path = Path(filename)
    if info.num_tof_bins <= 1 or not path.is_file():
        return
    with path.open("rb") as file:
        if file.read(len(_HDF5_SIGNATURE)) == _HDF5_SIGNATURE:
            raise OSError(GE_TOF_REFUSED)
