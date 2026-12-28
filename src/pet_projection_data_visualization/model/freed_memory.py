# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Give freed memory back to Linux.

The GNU C library keeps freed blocks of up to 32 MiB for later use whenever a block in use lies after them, and
segments of PET data are often that size. After a large file is replaced by a small one, hundreds of MiB can stay
with the process, which looks like a memory leak. macOS and Windows have allocators of their own.
"""

from __future__ import annotations

import ctypes  # guardlint: ignore[python/only-listed-imports-in-model] asks the C library for one thing about this process, opens nothing
import sys  # guardlint: ignore[python/only-listed-imports-in-model] only the name of the system


def return_freed_memory() -> bool:
    """Give the memory that nothing uses back to the system, usually in a few milliseconds. Returns whether this C
    library can (only the GNU one, on Linux)."""
    if sys.platform != "linux":
        return False
    try:
        trim = ctypes.CDLL(None).malloc_trim
    # guardlint: ignore[exceptions/no-silent-fallback] another C library, such as musl, where there is nothing to do
    except (AttributeError, OSError):
        return False
    trim.argtypes, trim.restype = [ctypes.c_size_t], ctypes.c_int
    trim(0)
    return True
