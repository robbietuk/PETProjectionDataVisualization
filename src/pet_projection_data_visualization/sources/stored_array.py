# SPDX-License-Identifier: Apache-2.0
"""numpy arrays that stay in their ``.npy`` or ``.npz`` file and are read part by part.

Not a memory map: when a program writes the file again, reading a mapped part that is gone ends Python on Linux
and macOS, and on Windows the program could not write it at all. Here the file is open only during a read, and a
file that was written to is refused.
"""

from __future__ import annotations

import logging
import os
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import numpy as np
import numpy.typing as npt

from ..model.file_types import FILE_CHANGED

_log = logging.getLogger(__name__)


def _stamp(file: IO[bytes]) -> tuple[int, int]:
    """Changes when the file is written to."""
    found = os.fstat(file.fileno())
    return found.st_size, found.st_mtime_ns


@dataclass(frozen=True)
class StoredArray:
    """A 4D array in a file, its first axis the TOF bins and its last the tangential positions."""

    path: Path
    stamp: tuple[int, int]
    offset: int  # of the first value in the file
    dtype: np.dtype[np.generic]
    shape: tuple[int, int, int, int]

    @classmethod
    def find(cls, file: IO[bytes], path: Path, start: int = 0, size: int | None = None) -> StoredArray | None:
        """The array whose ``.npy`` data starts at ``start`` of ``file`` (and takes ``size`` bytes), or None if it
        has to be read whole with numpy: it is not 3D or 4D, is not stored row by row (Fortran order), or is
        something that numpy refuses with a message of its own, such as an incomplete file."""
        stamp = _stamp(file)
        file.seek(start)
        try:
            version = np.lib.format.read_magic(file)
            if version == (1, 0):
                shape, fortran_order, dtype = np.lib.format.read_array_header_1_0(file)
            elif version == (2, 0):
                shape, fortran_order, dtype = np.lib.format.read_array_header_2_0(file)
            else:
                return None
        except ValueError:
            _log.debug("Reading %s whole: its header is not as expected", path, exc_info=True)
            return None
        offset = file.tell()
        if len(shape) == 3:
            shape = (1, *shape)
        odd = any(isinstance(n, bool) or n < 0 for n in shape)  # numpy refuses these
        if len(shape) != 4 or odd or fortran_order or dtype.hasobject:
            return None
        end = stamp[0] if size is None else min(start + size, stamp[0])
        if offset + int(np.prod(shape, dtype=object)) * dtype.itemsize > end:
            return None
        return cls(path.absolute(), stamp, offset, dtype, shape)

    @classmethod
    def find_in_archive(cls, file: IO[bytes], path: Path, archive: zipfile.ZipFile, name: str) -> StoredArray | None:
        """As ``find``, for the array ``name`` of an ``.npz`` archive. None also if it is compressed."""
        if name not in archive.namelist():  # an entry can lack the .npy at the end
            return None
        entry = archive.getinfo(name)
        if entry.compress_type != zipfile.ZIP_STORED or entry.flag_bits & 1:  # 1: encrypted
            return None
        # the name and the extra field before the data can differ in length from those in the archive's directory
        file.seek(entry.header_offset + 26)
        name_length, extra_length = struct.unpack("<HH", file.read(4))
        return cls.find(file, path, entry.header_offset + 30 + name_length + extra_length, entry.file_size)

    def read(self, first: int, second: range, third: range) -> npt.NDArray[np.generic]:
        """The values at ``first`` of the first axis and in the two ranges of the next ones, shape
        ``(len(second), len(third), tangential)``. Raises ``OSError`` if the file is not as it was."""
        _, n_second, n_third, n_last = self.shape
        values = np.empty((len(second), len(third), n_last), dtype=self.dtype)
        raw = values.reshape(-1).view(np.uint8).data
        # whole rows of the second axis follow each other in the file
        runs = [second[0]] if len(third) == n_third else second
        size = raw.nbytes // len(runs)
        with self.path.open("rb") as file:
            complete = True
            for n, row in enumerate(runs):
                position = ((first * n_second + row) * n_third + third[0]) * n_last
                file.seek(self.offset + position * self.dtype.itemsize)
                complete = complete and file.readinto(raw[n * size : (n + 1) * size]) == size
            if not complete or _stamp(file) != self.stamp:
                raise OSError(FILE_CHANGED)
        return values


@dataclass(frozen=True)
class StoredSegment:
    """One segment in a ``StoredArray``: all of an array ``(tof, views, axial, tangential)`` or, with
    ``sinograms``, those of an array ``(tof, sinograms, views, tangential)``."""

    array: StoredArray
    sinograms: range | None = None

    @property
    def dtype(self) -> np.dtype[np.generic]:
        return self.array.dtype

    @property
    def shape(self) -> tuple[int, int, int, int]:
        """(tof, views, axial, tangential)"""
        n_tof, second, third, n_tang = self.array.shape
        return (n_tof, second, third, n_tang) if self.sinograms is None else (n_tof, third, len(self.sinograms), n_tang)

    def read(self, tof: int, views: slice = slice(None), axials: slice = slice(None)) -> npt.NDArray[np.generic]:
        """The values in one TOF bin, shape ``(views, axial, tangential)``."""
        _, n_view, n_axial, _ = self.shape
        if self.sinograms is None:
            return self.array.read(tof, range(n_view)[views], range(n_axial)[axials])
        return self.array.read(tof, self.sinograms[axials], range(n_view)[views]).transpose(1, 0, 2)
