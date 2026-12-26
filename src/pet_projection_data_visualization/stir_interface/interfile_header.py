# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Check an Interfile header against its data file, without STIR.

STIR opens a file whose data file has another size than the header describes, and silently guesses a
missing number format or byte order. Its Python module tells nothing about either, so the few header
lines that matter are read here, by the rules of STIR's ``KeyParser``. A file that is not an Interfile
header, or that this reader does not understand, is left to STIR.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..model.header import HeaderGuess, HeaderReport

SIZE_TOLERANCE = 0.05  # a data file this much shorter or longer than expected passes
_MAX_HEADER_BYTES = 4 << 20  # real headers are a few kB

_DATA_FILE = "name of data file"
_NUMBER_FORMAT = "number format"
_BYTES_PER_VALUE = "number of bytes per pixel"
_OFFSET = "data offset in bytes"
_BYTE_ORDERS = ("littleendian", "bigendian")
# what STIR uses when the line is missing (``MinimalInterfileHeader`` and ``InterfileHeader`` constructors)
_DEFAULT_NUMBER_FORMAT = "unsigned integer"
_DEFAULT_BYTE_ORDER = "BIGENDIAN"


class HeaderMismatchError(OSError):
    """The header does not describe its data file."""


def _standard(keyword: str) -> str:
    """As STIR's ``standardise_interfile_keyword``: case, ``!``, ``_`` and repeated blanks do not matter."""
    return re.sub(r"[\s_!]+", " ", keyword).strip().lower()


def _parse(text: str) -> dict[str, str] | None:
    """The header's ``keyword := value`` lines (the last one counts), or None if it is not Interfile."""
    lines = re.sub(r"\\\r?\n", "", text).splitlines()  # a backslash continues a line
    if not lines or _standard(lines[0].partition(":")[0]) != "interfile":
        return None
    values: dict[str, str] = {}
    for line in lines[1:]:
        keyword, separator, value = line.partition(":=")
        keyword = re.sub(r"\s*\[\s*", "[", _standard(keyword)).replace(" ]", "]")
        if keyword == "end of interfile":
            break
        if separator and not keyword.startswith(";"):
            values[keyword] = value.strip()
    return values


def _int(text: str) -> int | None:
    return int(text) if re.fullmatch(r"\d+", text) else None


@dataclass(frozen=True)
class InterfileHeader:
    path: Path
    values: dict[str, str]

    @classmethod
    def read(cls, filename: str) -> InterfileHeader | None:
        """The header in ``filename``, or None if there is no such file or it is of another kind."""
        path = Path(filename)
        if not path.is_file():
            return None  # STIR reports it
        with path.open("rb") as file:
            values = _parse(file.read(_MAX_HEADER_BYTES).decode("latin-1"))
        return None if values is None else cls(path, values)

    @property
    def _data_path(self) -> Path | None:
        name = self.values.get(_DATA_FILE, "")
        if not name or "${" in name:  # STIR replaces ${NAME} with an environment variable
            return None
        return self.path.parent / name

    @property
    def _byte_order_keyword(self) -> str:
        siemens = any(keyword.startswith("%sms-mi") for keyword in self.values)
        return "image data byte order" if siemens else "imagedata byte order"

    @property
    def _has_more_data_sets(self) -> bool:
        """Several data sets in one file (Siemens prompts and delayeds, time frames): STIR shows the first."""
        if any(re.fullmatch(rf"{_OFFSET}\[0*([2-9]|[1-9]\d+)\]", keyword) for keyword in self.values):
            return True
        counts = (self.values.get("number of time frames", ""), self.values.get("number of scan data types", ""))
        return any((_int(count) or 1) > 1 for count in counts)

    def check_before_opening(self) -> None:
        """Raise ``HeaderMismatchError`` for what STIR refuses with no more than "unsupported file format"."""
        if not self.values.get(_DATA_FILE):
            raise HeaderMismatchError(f"the header {self.path.name} has no '{_DATA_FILE}' line")
        data = self._data_path
        if data is not None and not data.is_file():
            raise HeaderMismatchError(f"the header {self.path.name} names the data file '{data}', which does not exist")
        if not self.values.get(_BYTES_PER_VALUE):
            raise HeaderMismatchError(f"the header {self.path.name} has no '{_BYTES_PER_VALUE}' line")

    def check(self, total_bins: int) -> HeaderReport:
        """Compare with the data file, for data of ``total_bins`` values. Raises ``HeaderMismatchError`` when
        the file is shorter by more than ``SIZE_TOLERANCE``. A longer file is only reported: a header may
        describe the first part of a file on purpose (as in STIR's own SPECT test data)."""
        difference = self._size_difference(total_bins)
        return HeaderReport(self._guesses(), difference, too_long=difference > SIZE_TOLERANCE)

    def _guesses(self) -> tuple[HeaderGuess, ...]:
        guesses: list[HeaderGuess] = []
        number_format = self.values.get(_NUMBER_FORMAT, "")
        if not number_format:
            guesses.append(HeaderGuess(_NUMBER_FORMAT, _DEFAULT_NUMBER_FORMAT))
        byte_order = self.values.get(self._byte_order_keyword, "")
        one_byte = self.values.get(_BYTES_PER_VALUE) == "1"  # nothing to order
        if _standard(byte_order) not in _BYTE_ORDERS and not one_byte:
            guesses.append(HeaderGuess(self._byte_order_keyword, _DEFAULT_BYTE_ORDER, byte_order))
        return tuple(guesses)

    def _size_difference(self, total_bins: int) -> float:
        data, bytes_per_value = self._data_path, _int(self.values.get(_BYTES_PER_VALUE, ""))
        offset = _int(self.values.get(f"{_OFFSET}[1]") or self.values.get(_OFFSET) or "0")
        if data is None or not bytes_per_value or offset is None or total_bins <= 0:
            return 0.0
        expected = total_bins * bytes_per_value
        actual = max(0, data.stat().st_size - offset)
        if actual > expected and self._has_more_data_sets:
            return 0.0
        difference = (actual - expected) / expected
        if difference < -SIZE_TOLERANCE:
            raise HeaderMismatchError(
                f"the data file {data.name} is too short for its header {self.path.name}: the header describes "
                f"{expected:,} bytes and the file has {actual:,}. Check the matrix sizes, "
                f"'{_BYTES_PER_VALUE}' and '{_OFFSET}' in the header, and that the data file is complete"
            )
        return difference
