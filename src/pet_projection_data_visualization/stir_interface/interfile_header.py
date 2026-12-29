# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Check an Interfile header against its data file, without STIR.

STIR opens a file whose data file has another size than the header describes, and silently guesses a
missing number format or byte order. Its Python module tells nothing about either, so the few header
lines that matter are read here, by the rules of STIR's ``KeyParser``. A file that is not an Interfile
header, or that this reader does not understand, is left to STIR.
"""

from __future__ import annotations

import codecs
import errno
import itertools
import locale
import math
import os
import re
import stat
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from ..model.file_types import FILE_CHANGED
from ..model.header import (
    CompressedDataError,
    HeaderGuess,
    HeaderMismatchError,
    HeaderReport,
    PathTooLongError,
    UnreadableDataFileError,
)
from .other_computer import is_on_other_computer

SIZE_TOLERANCE = 0.05  # a data file this much shorter than expected still opens, with a warning
MAX_PATH_BYTES = 999  # STIR copies paths, with a zero at the end, into 1,000 bytes without a check
_MAX_HEADER_BYTES = 4 << 20  # real headers are a few kB
_MAX_SHOWN_NAME = 60
_MAX_VARIABLES = 1000  # in one line; more means a variable that contains itself

_DATA_FILE = "name of data file"
_CRYSTAL_MAP = "name of crystal map"  # STIR reads this file too
_END = "end of interfile"
# As STIR's ``get_keyword`` and ``standardise_interfile_keyword`` find it. The locale decides, there and here, if a
# small i is the same letter as a capital one: in Turkish it is not.
_SURE_END = re.compile(rb"[ \t_!]*END[\s_!]+OF[\s_!]+INTERFILE[ \t_!]*(:=|\[|:?\Z)", re.IGNORECASE | re.LOCALE)
_NUMBER_FORMAT = "number format"
_BYTES_PER_VALUE = "number of bytes per pixel"
_OFFSET = "data offset in bytes"
_TYPE_OF_DATA = "type of data"
_MODALITY = "imaging modality"
_SPECT = ("nm", "nucmed", "spect")  # as in STIR's ``ImagingModality``
_SIEMENS = "%sms-mi version number"
_SCALING_FACTORS = "image scaling factor"
_NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?", re.ASCII | re.IGNORECASE)
_COMPRESSION = "%compression"  # Siemens headers only
_DIMENSIONS = "number of dimensions"
_MATRIX_SIZE = "matrix size"
_RING_DIFFERENCES = ("minimum ring difference per segment", "maximum ring difference per segment")
_WINDOWS = sys.platform == "win32"
_BLANKS = " \t\n\v\f\r"  # in C++; Python has more, such as the no-break space
_COUNTS = ("number of time frames", "number of scan data types", "number of energy windows")  # of data sets
_NO_SUCH_FILE = (errno.ENOENT, errno.ENOTDIR, errno.EINVAL, errno.ENAMETOOLONG)  # also names that cannot exist
_BYTE_ORDERS = ("littleendian", "bigendian")
# what STIR uses when the line is missing (``MinimalInterfileHeader`` and ``InterfileHeader`` constructors)
_DEFAULT_NUMBER_FORMAT = "unsigned integer"
_DEFAULT_BYTE_ORDER = "BIGENDIAN"


def _standard(keyword: str) -> str:
    """As STIR's ``standardise_interfile_keyword``: case, ``!``, ``_`` and repeated blanks do not matter. Of the other
    blanks, such as a form feed, it leaves one at each end."""
    return re.sub(r"[\s_!]+", " ", keyword.strip(" \t_!"), flags=re.ASCII).lower()


def _encoding() -> str:
    return locale.getencoding() if sys.platform == "win32" else sys.getfilesystemencoding()


def _text(data: bytes) -> str:
    """Decoded so that a file name in it opens the file that the same bytes open in STIR."""
    return data.decode(_encoding(), "surrogateescape")


def _variable(name: bytes) -> bytes:
    """An environment variable as C finds it: a zero byte ends its name. Empty when it is not set."""
    if _WINDOWS and not name.isascii():  # Python and C compare such names differently there
        raise HeaderMismatchError("a header line has an environment variable (${...}) with other letters than a to z")
    value = os.environ.get(_text(name.partition(b"\0")[0]), "")
    return value.encode(_encoding(), "replace" if sys.platform == "win32" else "surrogateescape")


def _shown(name: object) -> str:
    """A file name for a message: bytes that are no text cannot be shown."""
    return str(name).encode("utf-8", "replace").decode("utf-8")


def _short(name: str) -> str:
    """A file name that fits in the window."""
    return name if len(name) <= _MAX_SHOWN_NAME else f"{name[: _MAX_SHOWN_NAME // 2]}…{name[-_MAX_SHOWN_NAME // 2 :]}"


def _expand(line: bytes) -> bytes:
    """Replaces ``${NAME}`` by the environment variable as STIR does: from the left, one at a time, until none is
    left, also those that a replacement brings in."""
    for _ in range(_MAX_VARIABLES):
        match = re.search(rb"\$\{([^}]*)\}", line)
        if match is None:
            return line
        line = line[: match.start()] + _variable(match[1]) + line[match.end() :]
    raise HeaderMismatchError("a header line has an environment variable (${...}) whose replacement never ends")


def _split(data: bytes) -> list[bytes]:
    """As STIR's ``read_line``: only a newline ends a line (``bytes.splitlines`` knows others), and a backslash
    continues it. Not decoded yet: in some encodings a letter can end in the byte of a backslash or a brace, which STIR
    takes for one."""
    lines: list[bytes] = []
    continued = b""
    for part in data.split(b"\n"):
        line = continued + part.removesuffix(b"\r")
        if line.endswith(b"\\"):
            continued = line[:-1]
            continue
        continued = b""
        lines.append(line)
    lines.append(continued)  # the file ends in a continued line
    return lines


def _is_sure_end(line: bytes) -> bool:
    """Does STIR surely stop reading after this line (as ``_split`` gives it)? If in doubt, no: the lines after it are
    then checked like the others."""
    found = _SURE_END.match(line)
    return found is not None and found[0].isascii()


def _lines(data: bytes) -> list[bytes]:
    """The lines with ``${NAME}`` replaced by the environment variable (empty when not set). What follows the end of
    the header can be the data, which only looks like text by chance: STIR does not read it, so it is left as it is."""
    lines = _split(data)
    end = next((number for number, line in enumerate(lines) if _is_sure_end(line)), len(lines))
    return [_expand(line) for line in lines[:end]] + lines[end:]


def _never_ends(data: bytes, lines: list[str]) -> bool:
    """Does STIR's ``read_line`` go on for ever? It does if the file ends in a backslash, without a newline after it:
    it then adds the last line again and again. STIR does not read beyond the end of the header.
    (Built with Microsoft's compiler it stops, but such a header is probably cut off there too.)"""
    if not data.rpartition(b"\n")[2].removesuffix(b"\r").endswith(b"\\"):
        return False
    return all(_keyword(line) != _END for line in lines[1:-1])  # the last one is the endless line


def _parse(lines: list[str]) -> dict[str, str]:
    """The header's ``keyword := value`` lines. The last line of a keyword counts, and a line without a value
    does not."""
    values: dict[str, str] = {}
    for line in lines[1:]:
        keyword, _, value = line.partition(":=")
        keyword = re.sub(r"\s*\[\s*", "[", _standard(keyword)).replace(" ]", "]")
        if keyword == _END:
            break
        if value.strip() and not keyword.startswith(";"):
            values[keyword] = value.strip()
    return values


def _keyword(line: str) -> str:
    """The keyword as STIR finds it, without an index in brackets."""
    return _standard(re.split(r":=|\[", line, maxsplit=1)[0])


def _data_file_names(lines: list[str]) -> tuple[str, ...]:
    """Every data file name that STIR might take from the header, also from a line with an index or one after the
    end: for a check that must not miss any."""
    found = (line for line in lines if _keyword(line) == _DATA_FILE)
    return tuple(line.partition("=")[2].strip(" \t") for line in found)


def _refuse_name(filename: str) -> None:
    """Raises ``UnreadableDataFileError`` for a path with which STIR on Windows opens another file than this one, so
    that checking this one says nothing."""
    name = _shown(Path(filename).name)
    if (
        not filename.isascii() and codecs.lookup(locale.getencoding()).name != "utf-8"
    ):  # STIR gets UTF-8, and Windows takes it for this
        raise UnreadableDataFileError(
            f"the path of {name} has letters that STIR cannot use on Windows. Rename the file, or move it to a folder, "
            "so that the whole path has only unaccented letters, digits and signs",
            "The path has letters that STIR cannot use on Windows.",
        )
    kind_from = filename.partition(",")[0]
    if kind_from != filename and Path(kind_from).is_file():
        raise UnreadableDataFileError(
            f"STIR takes the file {_shown(Path(kind_from).name)} for the start of {name}, because of the comma. Rename "
            "the file or folder without the comma",
            "STIR cannot use the comma in the path.",
        )


def _refuse_unchecked(data: bytes, is_whole: bool, filename: str) -> None:
    """Raises ``HeaderMismatchError`` if STIR may find lines in the header that this reader does not: ``data`` is only
    the start of it, or, on Windows, a zero byte makes STIR lose its place. After the end of the header neither matters."""
    zero = data.find(b"\0") if _WINDOWS else -1
    if is_whole and zero < 0:
        return
    checked = data if zero < 0 else data[:zero]
    *finished, _ = _split(checked.rpartition(b"\n")[0])  # the last one is empty, or goes on in the next line
    if not any(map(_is_sure_end, finished)):
        what = f"is longer than {_MAX_HEADER_BYTES:,} bytes" if zero < 0 else "contains a zero byte"
        raise HeaderMismatchError(f"the header {_shown(Path(filename).name)} {what}, so it cannot be checked")


def _may_be(keyword: str, line: str) -> bool:
    """Could STIR take the keyword of ``line`` for this one? It asks Windows what is a blank and what is a capital, and
    in some languages other bytes are blanks, or a capital i. So blanks, those bytes and every i are left out."""
    unsure = re.compile(r"[^!-~]|[!_i]")
    return unsure.sub("", re.split(r":=|\[", line, maxsplit=1)[0].lower()) == unsure.sub("", keyword)


def _refuse_other_computer(lines: list[bytes], filename: str) -> None:
    """Raises ``UnreadableDataFileError`` if the header names a file on a server that the user did not choose. This
    must come before anything looks at that file (see ``other_computer``)."""
    for line in lines:
        text, single_bytes = _text(line), line.decode("latin-1")
        name = text.partition("=")[2].strip()
        for keyword in (_DATA_FILE, _CRYSTAL_MAP):
            if not _may_be(keyword, text) and not _may_be(keyword, single_bytes):
                continue
            if is_on_other_computer(name, filename):
                raise UnreadableDataFileError(
                    f"the header {_shown(Path(filename).name)} names the file '{_shown(name)}', which may be on "
                    "another computer, so it was not opened. If you trust that computer, put the header next to the "
                    f"file and write only the file's name in the '{keyword}' line, or connect the network folder as "
                    "a drive and use its letter there",
                    "The header names a file on another computer.",
                )


def _is_pipe_or_device(path: Path) -> bool:
    """Is there something at ``path`` that is neither a file nor a folder? Does not open it: that alone can wait."""
    try:
        mode = path.stat().st_mode
    # guardlint: ignore[exceptions/no-silent-fallback] then there is nothing to wait for, and STIR reports it
    except (OSError, ValueError):  # ValueError: a zero byte in the name
        return False
    return not stat.S_ISREG(mode) and not stat.S_ISDIR(mode)


def _int(text: str | None) -> int | None:
    """The number that ``text`` starts with, as C++ reads it: whatever follows is ignored."""
    match = re.match(r"[+-]?\d+", text or "")
    return int(match[0]) if match else None


def _c_int(text: str) -> tuple[int | None, str]:
    """The number at the start of ``text`` as a C++ stream reads it, and the rest. None if there is none, or if it
    does not fit in an ``int``."""
    match = re.match(r"\s*([+-]?)(\d*)", text, re.ASCII)
    if match is None or not match[2]:
        return None, text if match is None else text[match.end() :]
    number = int(match[1] + match[2])
    return number if -(2**31) <= number < 2**31 else None, text[match.end() :]


def _has_size(value: str) -> bool | None:
    """Does STIR get a number from the value of a matrix size, such as ``5`` or ``{5, 6}``? None if it ignores the
    line, so that an earlier one still counts."""
    if not value.startswith("{"):
        return None if _c_int(value)[0] is None else True
    found, rest = False, "," + value[1:]
    while rest.startswith(","):
        number, rest = _c_int(rest[1:])
        rest = rest.lstrip(_BLANKS)
        if number is None:
            break
        found = True
    return found if rest else None  # a list that is cut off is no list, but any character ends it


def _entries(lines: list[str]) -> Iterator[tuple[str, int | None, str]]:
    """The keyword, the index in brackets (None without one) and the value of each line up to the end, in order."""
    for line in lines[1:]:
        keyword = _keyword(line)
        if keyword == _END:
            break
        index, _ = _c_int(line.partition(":=")[0].partition("[")[2])
        yield keyword, index, line.partition("=")[2].partition("\0")[0].strip(_BLANKS)


def _skipped_offset(lines: list[str]) -> int:
    """The offset of the (first) data set if STIR skips it, else 0. In PET headers STIR knows the keyword only after
    the line ``type of data := PET``; an offset below that line replaces a skipped one."""
    known, skipped = False, 0
    for keyword, index, value in _entries(lines):
        if keyword == _TYPE_OF_DATA:
            known = known or _standard(value) == "pet"
        elif keyword == _OFFSET and index in (None, 1) and (offset := _int(value)) is not None:
            skipped = 0 if known else offset
        elif (keyword == _MODALITY and _standard(value) in _SPECT) or (keyword == _SIEMENS and value):
            return 0  # STIR knows the keyword from the start
    return skipped


def _scaling_factors(lines: list[str]) -> tuple[float, ...]:
    """The scaling factors of the first data set, which can have one for each part of the data. The index in
    brackets is the data set. Also those in a list that STIR reads only the first number of (``{1 10}``)."""
    factors: tuple[float, ...] = ()
    for keyword, index, value in _entries(lines):
        if keyword == _SCALING_FACTORS and index == 1 and value:
            numbers = re.findall(r"[^\s,]+", value.removeprefix("{").partition("}")[0])
            found = tuple(float(number) for number in itertools.takewhile(_NUMBER.fullmatch, numbers))
            factors = found or factors  # STIR ignores a line without a number
    return factors


def _missing_matrix_sizes(lines: list[str]) -> tuple[int, ...]:
    """The axes without a matrix size where STIR needs them all: at the first line with ring differences. Empty if
    there is no such line (as in SPECT and Siemens headers) or if STIR stops there for the number of dimensions."""
    dimensions = 2  # what STIR starts with
    known: set[int] = set()
    for keyword, axis, value in _entries(lines):
        if keyword == _DIMENSIONS:
            number, _ = _c_int(value)
            dimensions = dimensions if number is None else number
            known = {axis for axis in known if axis <= dimensions}
        elif keyword == _MATRIX_SIZE:
            has_size = _has_size(value)
            if axis is not None and has_size is not None:
                (known.add if has_size else known.discard)(axis)
        elif keyword in _RING_DIFFERENCES:
            return tuple(axis for axis in range(1, dimensions + 1) if axis not in known) if dimensions in (4, 5) else ()
    return ()


@dataclass(frozen=True)
class InterfileHeader:
    path: Path
    values: dict[str, str]
    filename: str  # as STIR gets it: ``path`` leaves out repeated slashes
    data_file_names: tuple[str, ...]
    missing_matrix_sizes: tuple[int, ...]  # the axes, counted from 1
    skipped_offset: int  # see ``_skipped_offset``
    scaling_factors: tuple[float, ...]  # of the first data set
    never_ends: bool  # see ``_never_ends``

    @classmethod
    def read(cls, filename: str) -> InterfileHeader | None:
        """The header in ``filename``, or None if there is no such file or it is of another kind. Raises
        ``HeaderMismatchError`` if it names a file on another computer, or cannot be checked for that."""
        path = Path(filename)
        if not path.is_file():
            return None  # STIR reports it
        if _WINDOWS:
            _refuse_name(filename)
        with path.open("rb") as file:
            data = file.read(_MAX_HEADER_BYTES)
            is_whole = not file.read(1)
        if _WINDOWS:
            data = data.replace(b"\r\n", b"\n")  # as STIR gets it there
            data = data.rstrip(b"\0") if is_whole else data  # padding does no harm
        first = _text(data.partition(b"\n")[0]).partition(":")[0]
        if _standard(first) != "interfile" and not (_WINDOWS and _may_be("interfile", first)):
            return None
        _refuse_unchecked(data, is_whole, filename)
        raw = _lines(data)
        if _WINDOWS:
            _refuse_other_computer(raw, filename)
        lines = [_text(line) for line in raw]
        return cls(
            path,
            _parse(lines),
            filename,
            _data_file_names(lines),
            _missing_matrix_sizes(lines),
            _skipped_offset(lines),
            _scaling_factors(lines),
            _never_ends(data, lines),
        )

    @property
    def data_file_id(self) -> int:
        """Tells the data file from another one of the same name; writing to it keeps the number. ``OSError`` if it is gone."""
        return self.data_path.stat().st_ino

    @property
    def data_path(self) -> Path:
        return self.path.parent / self.values.get(_DATA_FILE, "")

    @property
    def _bytes_per_value(self) -> int | None:
        return _int(self.values.get(_BYTES_PER_VALUE))

    @property
    def _number_format(self) -> str:
        return _standard(self.values.get(_NUMBER_FORMAT, _DEFAULT_NUMBER_FORMAT))

    @property
    def _byte_order_keyword(self) -> str:
        siemens = any(keyword.startswith("%sms-mi") for keyword in self.values)
        return "image data byte order" if siemens else "imagedata byte order"

    @property
    def _different_scaling_factors(self) -> tuple[float, float] | None:
        """The first scaling factor, which STIR uses for all of the data, and one that differs from it by more than
        the rounding of the float32 values. None if there is none."""
        first, *others = self.scaling_factors or (1.0,)
        other = next((factor for factor in others if not math.isclose(factor, first, rel_tol=1e-6)), None)
        return None if other is None else (first, other)

    def _offset(self, data_set: int) -> int | None:
        """Where a data set (counted from 1) starts in the data file, or None if the header does not say."""
        return _int(self.values.get(f"{_OFFSET}[{data_set}]"))

    @property
    def _data_sets(self) -> int:
        """The number of data sets in the header (Siemens prompts and randoms, time frames, energy windows). STIR
        shows the first."""
        counts = math.prod(max(1, _int(self.values.get(count)) or 1) for count in _COUNTS)
        with_offset = (int(found[1]) for key in self.values if (found := re.fullmatch(rf"{_OFFSET}\[(\d+)\]", key)))
        return max(counts, *with_offset, 1)

    def refuse_too_long_path(self) -> None:
        """Raises ``PathTooLongError`` for a path that does not fit in STIR's buffer: STIR writes beyond it, which
        ends the program. It copies the folder, and the data file's name with the folder in front."""
        folder = self.filename.removesuffix(os.path.basename(self.filename))  # noqa: PTH119 - Path changes the slashes
        paths = [folder, *(name if Path(name).is_absolute() else folder + name for name in self.data_file_names)]
        size = max(len(os.fsencode(path)) for path in paths)
        if size > MAX_PATH_BYTES:
            raise PathTooLongError(
                f"the path of {_shown(self.path.name)} or its data file is {size:,} bytes long, and STIR can only read "
                f"up to {MAX_PATH_BYTES}. Move the files to a folder with a shorter path, or give the data file a "
                f"shorter name, also in the '{_DATA_FILE}' line of the header"
            )

    def refuse_endless_line(self) -> None:
        """Raises ``HeaderMismatchError`` if STIR would never finish reading the header, and use up all memory."""
        if self.never_ends:
            raise HeaderMismatchError(
                f"the header {_shown(self.path.name)} ends in a backslash, which says that the line goes on. The end of "
                "the header may be missing. If it is complete, remove the backslash"
            )

    def refuse_compressed(self) -> None:
        """Raises ``CompressedDataError`` for compressed data: STIR opens it with only a warning on the console,
        and then reads the compressed bytes as if they were the values."""
        if _standard(self.values.get(_COMPRESSION, "")) == "on":
            raise CompressedDataError(
                f"the header {_shown(self.path.name)} says that its data file is compressed, which STIR "
                "cannot read. Uncompress it first with the scanner's software. If it is uncompressed "
                f"already, change '{_COMPRESSION}' to 'off' in the header"
            )

    def refuse_missing_matrix_size(self) -> None:
        """Raises ``HeaderMismatchError`` if an axis has no matrix size: STIR uses it without a check, which ends the
        program."""
        if self.missing_matrix_sizes:
            keys = ", ".join(f"'!matrix size [{axis}]'" for axis in self.missing_matrix_sizes)
            raise HeaderMismatchError(
                f"the header {_shown(self.path.name)} does not give {keys}, or not before the lines with the ring "
                "differences, where STIR needs it. Add the number of bins along each axis to the header"
            )

    def refuse_no_file(self) -> None:
        """Raises ``HeaderMismatchError`` if the data file is a pipe or a device, where STIR can wait or read without
        end, or a folder, as it is when the header names none: on Linux STIR opens a folder too, and only reading the
        data fails."""
        for name in self.data_file_names:  # all of them: STIR may read a line that this reader does not
            path = self.path.parent / name
            if _is_pipe_or_device(path):
                raise self._not_opened(path, "is not a file", "is not a file")
        if _DATA_FILE not in self.values and any(self.data_file_names):
            return  # STIR may read a line that this reader does not, such as one with the index [0]
        is_folder = os.path.isdir(self.data_path)  # noqa: PTH112 - Path raises for a name that is too long
        if is_folder and (why := self.why_not_opened()) is not None:
            raise why

    def why_not_opened(self) -> HeaderMismatchError | None:
        """What STIR refused the file for, where it says no more than "unsupported file format"."""
        header = _shown(self.path.name)
        if _DATA_FILE not in self.values:
            return UnreadableDataFileError(
                f"the header {header} has no '{_DATA_FILE}' line with a file name",
                "The header does not name a data file.",
            )
        if _BYTES_PER_VALUE not in self.values:
            return HeaderMismatchError(f"the header {header} has no '{_BYTES_PER_VALUE}' line")
        data = self.data_path
        try:
            if stat.S_ISREG(data.stat().st_mode):
                with data.open("rb"):
                    return None
            problem, why = "is not a file", "is not a file"
        # guardlint: ignore[exceptions/no-silent-fallback] the result says so
        except ValueError:  # a zero byte in the name
            problem, why = "is missing", "does not exist"
        except OSError as exc:
            if exc.errno in _NO_SUCH_FILE:
                problem, why = "is missing", "does not exist"
            else:
                problem, why = "cannot be read", f"cannot be read ({exc.strerror})"
        return self._not_opened(data, problem, why)

    def _not_opened(self, data: Path, problem: str, why: str) -> UnreadableDataFileError:
        return UnreadableDataFileError(
            f"the header {_shown(self.path.name)} names the data file '{_shown(data)}', which {why}",
            f"The data file {_short(_shown(data.name))} {problem}.",
        )

    def check(self, total_bins: int) -> HeaderReport:
        """Compare with the data file, for data of ``total_bins`` values. Raises ``HeaderMismatchError`` when
        the file is shorter by more than ``SIZE_TOLERANCE``. A smaller difference and a longer file are only reported: a
        header may describe the first part of a file on purpose (as in STIR's own SPECT test data)."""
        size_difference = self._size_difference(total_bins)
        # STIR also writes the number of time frames of the scan in the header of a file with only one of them
        only_one = self._offset(2) is None and size_difference is not None and size_difference <= 0
        return HeaderReport(
            self._guesses(),
            size_difference,
            integer_bytes=self._bytes_per_value if self._number_format.endswith("integer") else None,
            data_sets=1 if only_one else self._data_sets,
            skipped_offset=0 if self._starts_at_zero(total_bins) else self.skipped_offset,
            scaling_factors=self._different_scaling_factors,
        )

    def _guesses(self) -> tuple[HeaderGuess, ...]:
        guesses: list[HeaderGuess] = []
        if _NUMBER_FORMAT not in self.values:
            guesses.append(HeaderGuess(_NUMBER_FORMAT, _DEFAULT_NUMBER_FORMAT))
        byte_order = self.values.get(self._byte_order_keyword, "")
        if _standard(byte_order) not in _BYTE_ORDERS and self._bytes_per_value != 1:  # one byte has no order
            guesses.append(HeaderGuess(self._byte_order_keyword, _DEFAULT_BYTE_ORDER, _shown(byte_order)))
        return tuple(guesses)

    def _starts_at_zero(self, total_bins: int) -> bool:
        """Is the data file exactly as long as the data, so that there is no room for an offset?"""
        return self.data_path.is_file() and self.data_path.stat().st_size == total_bins * (self._bytes_per_value or 0)

    def _size_difference(self, total_bins: int) -> float | None:
        """See ``HeaderReport.size_difference``."""
        data, bytes_per_value = self.data_path, self._bytes_per_value
        start = self._offset(1)
        if start is None:
            start = _int(self.values.get(_OFFSET, "0"))
        if not data.is_file() or not bytes_per_value or bytes_per_value < 0 or start is None or total_bins <= 0:
            return None
        expected = total_bins * bytes_per_value
        actual = max(0, data.stat().st_size - start)
        following = self._offset(2)
        if following is not None and following > start:  # the first data set ends where the second starts
            actual = min(actual, following - start)
        elif actual > expected and self._data_sets > 1:
            return None
        difference = (actual - expected) / expected
        if difference < -SIZE_TOLERANCE:
            raise HeaderMismatchError(
                f"the data file {_shown(data.name)} is too short for its header {_shown(self.path.name)}: the header "
                f"describes {expected:,} bytes and the file has {actual:,} for them. Check the matrix sizes, "
                f"'{_BYTES_PER_VALUE}' and '{_OFFSET}' in the header, and that the data file is complete"
            )
        return difference


def file_identity(filename: str) -> tuple[InterfileHeader | None, int]:
    """Equal as long as ``filename`` is the same scan: the header says the same, and the data file (or
    ``filename``, if it is of another kind) is the same one on the disk. Raises ``OSError`` if a file is gone."""
    header = InterfileHeader.read(filename)
    return header, Path(filename).stat().st_ino if header is None else header.data_file_id


class FileWatch:
    """Notices that a scan was written to: STIR reads it part by part, so the parts would be of two scans."""

    def __init__(self, filename: str) -> None:
        """Raises ``OSError`` if there is no such file."""
        header = InterfileHeader.read(filename)
        paths = [Path(filename)] if header is None else [Path(filename), header.data_path]
        self._stamps = {path.absolute(): self._stamp(path) for path in paths}

    @staticmethod
    def _stamp(path: Path) -> tuple[int, int]:
        """Not the file's number: it changes by itself on some network drives."""
        found = path.stat()
        return found.st_size, found.st_mtime_ns

    def refuse_changed(self) -> None:
        """Raises ``OSError`` if a file is not as it was at the start, or is gone."""
        if any(self._stamp(path) != stamp for path, stamp in self._stamps.items()):
            raise OSError(FILE_CHANGED)
