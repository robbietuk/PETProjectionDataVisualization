# SPDX-License-Identifier: Apache-2.0
"""The file types that the viewer opens: the one list that the loader and every text about them use."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class FileType:
    """A file type, recognised by the suffix of the file name (in lower case)."""

    suffix: str
    description: str


INTERFILE: Final = FileType(".hs", "Interfile (read with STIR)")
NUMPY_ARRAY: Final = FileType(".npy", "numpy .npy")
NUMPY_ARCHIVE: Final = FileType(".npz", "numpy .npz")

ARRAY_FILE_TYPES: Final = (NUMPY_ARRAY, NUMPY_ARCHIVE)  # read without STIR
FILE_TYPES: Final = (INTERFILE, *ARRAY_FILE_TYPES)
