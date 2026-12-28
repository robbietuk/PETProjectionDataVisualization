# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Keep a GE raw data file (HDF5) from choosing which computers Windows connects to.

An HDF5 file can keep a part of itself in other files, and STIR opens those without a word. As with the names in a
header (see ``other_computer``), Windows connects to the server in such a name. GE raw data is complete in one file, so
a file that refers to any other is refused.

The HDF5 library that STIR has loaded does the looking, so nothing is read in another way than STIR reads it. None of
the calls here follows a reference: an object is opened by its place in the file, not through its link, and a dataset
is asked where its values are, not for its values or its size.

The links of a group are read in the order in which they are stored. The other orders rely on the number of links that a
large group states, which need not be right, and which STIR does not use: it finds a link by its name.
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
_READ_ONLY, _DEFAULT, _BY_NAME, _AS_STORED = 0, 0, 0, 2
_HARD_LINK, _SOFT_LINK = 0, 1  # both stay in the file
_GROUP, _DATATYPE, _DATASET = 2, 3, 5
_LAYOUTS_IN_FILE = (0, 1, 2)  # compact, contiguous and chunked; 3 is virtual: made of parts of other files

_Id = ctypes.c_int64


class _LinkInfo(ctypes.Structure):
    """``H5L_info1_t``. ``address`` is only for hard links."""

    _fields_ = (
        ("type", ctypes.c_int),
        ("has_order", ctypes.c_bool),
        ("order", ctypes.c_int64),
        ("character_set", ctypes.c_int),
        ("address", ctypes.c_uint64),
    )


_Visit = ctypes.PYFUNCTYPE(ctypes.c_int, _Id, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p)


class _UncheckedError(Exception):
    """The library could not tell all about the file."""


class Hdf5Library:
    """The few functions of an HDF5 library that the check needs."""

    def __init__(self, library: ctypes.PyDLL) -> None:
        """``library`` keeps Python's lock during a call: STIR may use the same library in another thread, and most
        builds of it allow only one at a time. Raises ``AttributeError`` for a library without these functions."""
        number, address = ctypes.POINTER(ctypes.c_uint), ctypes.c_void_p
        visit = (_Id, ctypes.c_int, ctypes.c_int, address, _Visit, address)
        try:
            self._visit_links = _function(library, "H5Literate1", ctypes.c_int, *visit)
        # guardlint: ignore[exceptions/no-silent-fallback] before 1.12 it has its first name
        except AttributeError:
            self._visit_links = _function(library, "H5Literate", ctypes.c_int, *visit)
        self._open_at = _function(library, "H5Oopen_by_addr", _Id, _Id, ctypes.c_uint64)
        self._version = _function(library, "H5get_libversion", ctypes.c_int, number, number, number)
        self._open_file = _function(library, "H5Fopen", _Id, ctypes.c_char_p, ctypes.c_uint, _Id)
        self._close_file = _function(library, "H5Fclose", ctypes.c_int, _Id)
        self._open_object = _function(library, "H5Oopen", _Id, _Id, ctypes.c_char_p, _Id)
        self._close_object = _function(library, "H5Oclose", ctypes.c_int, _Id)
        self._type = _function(library, "H5Iget_type", ctypes.c_int, _Id)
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
        seen: set[int] = set()  # objects can be linked from several places, also from within themselves
        waiting = [_checked(self._open_object(file, b"/", _DEFAULT))]
        try:
            while waiting:
                with _closing(waiting.pop(), self._close_object) as found:
                    kind = self._type(found)
                    if kind == _DATASET and self._is_elsewhere(found):
                        return True
                    if kind not in (_GROUP, _DATATYPE, _DATASET):
                        raise _UncheckedError
                    links = self._links(found) if kind == _GROUP else []
                    if any(link not in (_HARD_LINK, _SOFT_LINK) for link, _ in links):
                        return True
                    for address in {address for link, address in links if link == _HARD_LINK} - seen:
                        seen.add(address)
                        waiting.append(_checked(self._open_at(file, address)))
            return False
        finally:
            for left in waiting:
                self._close_object(left)

    def _links(self, group: int) -> list[tuple[int, int]]:
        """The type of every link in the group, and the address of what it links to."""
        links: list[tuple[int, int]] = []

        def visit(_group: int, _name: bytes, info: int, _data: int | None) -> int:
            try:
                link = _LinkInfo.from_address(info)
                links.append((link.type, link.address))
            # guardlint: ignore[exceptions/no-silent-fallback] the -1 ends the visit, and the file is refused
            except BaseException:  # noqa: BLE001 - it cannot pass through HDF5, and would be lost
                return -1
            return 0

        _checked(self._visit_links(group, _BY_NAME, _AS_STORED, None, _Visit(visit), None))
        return links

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
    if not _WINDOWS:
        return
    for name in dict.fromkeys((filename, filename.partition(",")[0])):  # STIR opens the part before a comma
        path = Path(name)
        if path.is_file() and _is_hdf5(path):
            _refuse_references(name, path.name.encode("utf-8", "replace").decode("utf-8"))


def _refuse_references(filename: str, name: str) -> None:
    try:
        libraries = _loaded_libraries()
        if not libraries:
            raise _UncheckedError
        refers = any(library.refers_to_other_files(filename) for library in libraries)
    except (_UncheckedError, AttributeError) as exc:
        raise UnreadableDataFileError(
            f"{name} could not be checked for references to other files, which may be on another computer, so it was not "
            "opened. The file may be damaged, or this STIR has no HDF5 library that the viewer can use for this. STIR "
            "from conda-forge has one",
            "The file could not be checked for references to other files.",
        ) from exc
    if refers:
        raise UnreadableDataFileError(
            f"{name} refers to other files, which may be on another computer, so it was not opened. GE raw data is "
            "normally complete in one file: ask for such a copy",
            "The file refers to other files.",
        )
