# SPDX-License-Identifier: Apache-2.0
"""The file types that the viewer opens, each as the suffix of the file name in lower case: the one list that
the loader and every text about them use. How a type is described to the user is in ``viewmodel/formatting.py``."""

from __future__ import annotations

from typing import Final

INTERFILE: Final = ".hs"  # read with STIR
NUMPY_ARRAY: Final = ".npy"
NUMPY_ARCHIVE: Final = ".npz"

ARRAY_FILE_TYPES: Final = (NUMPY_ARRAY, NUMPY_ARCHIVE)  # read without STIR
FILE_TYPES: Final = (INTERFILE, *ARRAY_FILE_TYPES)

# for a file that is read part by part: the parts would be of two scans
# guardlint: ignore[python/no-display-text-in-model] the text of an `OSError`, which three modules raise
FILE_CHANGED = "the file has changed since it was opened; open it again when it is completely written"
