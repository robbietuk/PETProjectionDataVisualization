# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Keep a GE raw data file (HDF5) from choosing which computers Windows connects to.

An HDF5 file can keep a part of itself in other files, and STIR opens those without a word. As with the names in a
header (see ``other_computer``), Windows connects to the server in such a name. GE raw data is complete in one file, so
a file that refers to any other is refused.

The HDF5 library that STIR has loaded does the looking, so nothing is read in another way than STIR reads it. None of
the calls here follows a reference: a link is opened only after the library said that it stays in the file, and a
dataset is asked where its values are, not for its values or its size.
"""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path

from ..model.header import UnreadableDataFileError

_WINDOWS = sys.platform == "win32"
_SIGNATURE = b"\x89HDF\r\n\x1a\n"
_FIRST_VERSION = (1, 10)  # older ones have 32-bit identifiers

# from HDF5's public headers; the numbers are part of its binary interface
_READ_ONLY, _DEFAULT, _BY_NAME, _INCREASING = 0, 0, 0, 0
_HARD_LINK, _SOFT_LINK = 0, 1  # both stay in the file
_GROUP, _DATATYPE, _DATASET = 2, 3, 5
_LAYOUTS_IN_FILE = (0, 1, 2)  # compact, contiguous and chunked; 3 is virtual: made of parts of other files

_Id = ctypes.c_int64


class _LinkInfo(ctypes.Structure):
    """``H5L_info1_t`` and ``H5L_info2_t``, which differ only in what ``target`` holds."""

    _fields_ = (
        ("type", ctypes.c_int),
        ("has_order", ctypes.c_bool),
        ("order", ctypes.c_int64),
        ("character_set", ctypes.c_int),
        ("target", ctypes.c_uint64 * 2),  # tells the object of a hard link from the others in the file
    )


class _GroupInfo(ctypes.Structure):
    _fields_ = (
        ("storage", ctypes.c_int),
        ("links", ctypes.c_uint64),
        ("last_order", ctypes.c_int64),
        ("mounted", ctypes.c_bool),
    )


class _UncheckedError(Exception):
    """The library could not tell all about the file."""


class Hdf5Library:
    """The few functions of an HDF5 library that the check needs."""

    def __init__(self, library: ctypes.PyDLL) -> None:
        """``library`` keeps Python's lock during a call: STIR may use the same library in another thread, and most
        builds of it allow only one at a time. Raises ``AttributeError`` for a library without these functions."""
        place = (_Id, ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint64)
        try:
            self._link_info = _function(
                library, "H5Lget_info_by_idx1", ctypes.c_int, *place, ctypes.POINTER(_LinkInfo), _Id
            )
        # guardlint: ignore[exceptions/no-silent-fallback] before 1.12 it has its first name
        except AttributeError:
            self._link_info = _function(
                library, "H5Lget_info_by_idx", ctypes.c_int, *place, ctypes.POINTER(_LinkInfo), _Id
            )
        number, address = ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p
        self._open_by_index = _function(library, "H5Oopen_by_idx", _Id, *place, _Id)
        self._version = _function(library, "H5get_libversion", ctypes.c_int, number, number, number)
        self._open_file = _function(library, "H5Fopen", _Id, ctypes.c_char_p, ctypes.c_uint, _Id)
        self._close_file = _function(library, "H5Fclose", ctypes.c_int, _Id)
        self._open_object = _function(library, "H5Oopen", _Id, _Id, ctypes.c_char_p, _Id)
        self._close_object = _function(library, "H5Oclose", ctypes.c_int, _Id)
        self._type = _function(library, "H5Iget_type", ctypes.c_int, _Id)
        self._group_info = _function(library, "H5Gget_info", ctypes.c_int, _Id, ctypes.POINTER(_GroupInfo))
        self._properties = _function(library, "H5Dget_create_plist", _Id, _Id)
        self._close_properties = _function(library, "H5Pclose", ctypes.c_int, _Id)
        self._external_files = _function(library, "H5Pget_external_count", ctypes.c_int, _Id)
        self._layout = _function(library, "H5Pget_layout", ctypes.c_int, _Id)
        self._get_handler = _function(library, "H5Eget_auto2", ctypes.c_int, _Id, address, address)
        self._set_handler = _function(library, "H5Eset_auto2", ctypes.c_int, _Id, address, address)

    def refers_to_other_files(self, filename: str) -> bool:
        """Raises ``_UncheckedError`` if a part of the file cannot be read."""
        numbers = [ctypes.c_uint() for _ in range(3)]
        _checked(self._version(*map(ctypes.byref, numbers)))
        if (numbers[0].value, numbers[1].value) < _FIRST_VERSION:
            raise _UncheckedError
        with (
            self._quiet(),
            _closing(self._open_file(os.fsencode(filename), _READ_ONLY, _DEFAULT), self._close_file) as file,
        ):
            return self._has_reference(file)

    def _has_reference(self, file: int) -> bool:
        seen: set[tuple[int, ...]] = set()  # objects can be linked from several places, also from within themselves
        waiting = [_checked(self._open_object(file, b"/", _DEFAULT))]
        try:
            while waiting:
                with _closing(waiting.pop(), self._close_object) as found:
                    kind = self._type(found)
                    if kind == _DATASET and self._is_elsewhere(found):
                        return True
                    if kind not in (_GROUP, _DATATYPE, _DATASET):
                        raise _UncheckedError
                    if kind != _GROUP:
                        continue
                    group = _GroupInfo()
                    _checked(self._group_info(found, ctypes.byref(group)))
                    for index in range(group.links):
                        place = (found, b".", _BY_NAME, _INCREASING, index)
                        link = _LinkInfo()
                        _checked(self._link_info(*place, ctypes.byref(link), _DEFAULT))
                        if link.type not in (_HARD_LINK, _SOFT_LINK):
                            return True
                        target = tuple(link.target)
                        if link.type == _HARD_LINK and target not in seen:
                            seen.add(target)
                            waiting.append(_checked(self._open_by_index(*place, _DEFAULT)))
            return False
        finally:
            for left in waiting:
                self._close_object(left)

    def _is_elsewhere(self, dataset: int) -> bool:
        with _closing(self._properties(dataset), self._close_properties) as properties:
            in_file = _checked(self._layout(properties)) in _LAYOUTS_IN_FILE
            return _checked(self._external_files(properties)) > 0 or not in_file

    @contextmanager
    def _quiet(self) -> Generator[None]:
        """Without the library's own messages on the console."""
        function, data = ctypes.c_void_p(), ctypes.c_void_p()
        _checked(self._get_handler(_DEFAULT, ctypes.byref(function), ctypes.byref(data)))
        self._set_handler(_DEFAULT, None, None)
        try:
            yield
        finally:
            self._set_handler(_DEFAULT, function, data)


def _function(
    library: ctypes.PyDLL, name: str, result: type[ctypes.c_int | ctypes.c_int64], *arguments: type
) -> Callable[..., int]:
    return ctypes.PYFUNCTYPE(result, *arguments)((name, library))


def _checked(result: int) -> int:
    if result < 0:
        raise _UncheckedError
    return result


@contextmanager
def _closing(identifier: int, close: Callable[..., int]) -> Generator[int]:
    _checked(identifier)
    try:
        yield identifier
    finally:
        close(identifier)


def _loaded_libraries() -> list[Hdf5Library]:
    """Every HDF5 library in this process: STIR's own, and any that a script brought along, as Windows does not tell
    which one is STIR's."""
    if sys.platform != "win32":
        return []
    kernel = ctypes.CDLL("kernel32")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    list_modules = kernel.K32EnumProcessModules
    list_modules.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32)]
    kernel.GetProcAddress.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
    kernel.GetProcAddress.restype = ctypes.c_void_p
    size, needed = 0, ctypes.c_uint32(1 << 13)
    modules = (ctypes.c_void_p * 0)()
    while size < needed.value:  # another thread may load more meanwhile
        size = needed.value
        modules = (ctypes.c_void_p * (size // ctypes.sizeof(ctypes.c_void_p)))()
        if not list_modules(kernel.GetCurrentProcess(), modules, size, ctypes.byref(needed)):
            raise _UncheckedError
    found = modules[: needed.value // ctypes.sizeof(ctypes.c_void_p)]
    return [
        Hdf5Library(ctypes.PyDLL("hdf5", handle=module))
        for module in found
        if module and kernel.GetProcAddress(module, b"H5Fopen")
    ]


def _is_hdf5(path: Path) -> bool:
    """By HDF5's own rule: the signature is at the start, or at 512 bytes, or at twice that, and so on."""
    size, place = path.stat().st_size, 0
    with path.open("rb") as file:
        while place < size:
            file.seek(place)
            if file.read(len(_SIGNATURE)) == _SIGNATURE:
                return True
            place = max(512, 2 * place)
    return False


def refuse_references(filename: str) -> None:
    """Raises ``UnreadableDataFileError`` on Windows for an HDF5 file that refers to another file, or that cannot be
    checked for that. This must come before STIR opens the file, and after STIR was imported."""
    path = Path(filename)
    if not _WINDOWS or not path.is_file() or not _is_hdf5(path):
        return
    name = path.name.encode("utf-8", "replace").decode("utf-8")
    try:
        libraries = _loaded_libraries()
        if not libraries:
            raise _UncheckedError
        refers = any(library.refers_to_other_files(filename) for library in libraries)
    except (_UncheckedError, AttributeError) as exc:
        raise UnreadableDataFileError(
            f"{name} could not be checked for references to other files, which may be on another computer, so it was not "
            "opened. It may be damaged, or this STIR was built with an HDF5 library that the viewer cannot use for this. "
            "STIR from conda-forge can be used",
            "The file could not be checked for references to other files.",
        ) from exc
    if refers:
        raise UnreadableDataFileError(
            f"{name} refers to other files, which may be on another computer, so it was not opened. GE raw data is "
            "normally complete in one file: ask for such a copy",
            "The file refers to other files.",
        )
