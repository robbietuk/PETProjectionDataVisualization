# SPDX-License-Identifier: Apache-2.0
"""Write HDF5 files with the library that STIR brings along, as the tests have no h5py."""

import ctypes
import struct
import sys
from pathlib import Path
from typing import Self

import numpy as np

from pet_projection_data_visualization.stir_interface import hdf5_links

_ID = ctypes.c_int64
_TYPES = {
    "u4": "H5T_NATIVE_UINT32_g",
    "i4": "H5T_NATIVE_INT32_g",
    "f4": "H5T_NATIVE_FLOAT_g",
    "u1": "H5T_NATIVE_UINT8_g",
}


def library() -> ctypes.PyDLL:
    """STIR's own HDF5 library. ``stir`` must be imported."""
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetModuleHandleW.restype = ctypes.c_void_p
        return ctypes.PyDLL("hdf5", handle=kernel.GetModuleHandleW("hdf5.dll"))
    return ctypes.PyDLL(str(Path(sys.prefix) / "lib" / ("libhdf5.dylib" if sys.platform == "darwin" else "libhdf5.so")))


class Hdf5Writer:
    """A new file, open for writing until the end of the ``with`` block."""

    def __init__(self, path: Path, user_block: int = 0, new_format: bool = False) -> None:
        self._lib = library()
        self._call("H5open")
        creation = self._call("H5Pcreate", self._constant("H5P_CLS_FILE_CREATE_ID_g"))
        self._call("H5Pset_userblock", creation, ctypes.c_uint64(user_block))
        access = self._call("H5Pcreate", self._constant("H5P_CLS_FILE_ACCESS_ID_g"))
        if new_format:  # of HDF5 1.8 to 1.10
            self._call("H5Pset_libver_bounds", access, 1, 2)
        self._file = self._call("H5Fcreate", str(path).encode(), ctypes.c_uint(2), creation, access)
        self._parents = self._call("H5Pcreate", self._constant("H5P_CLS_LINK_CREATE_ID_g"))
        self._call("H5Pset_create_intermediate_group", self._parents, ctypes.c_uint(1))

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._call("H5Pclose", self._parents)
        self._call("H5Fclose", self._file)

    def _constant(self, name: str) -> ctypes.c_int64:
        return _ID.in_dll(self._lib, name)

    def _call(self, name: str, *arguments: object) -> ctypes.c_int64:
        function = self._lib[name]
        function.restype = _ID if name.startswith(("H5Pcreate", "H5F", "H5S", "H5D", "H5G", "H5T")) else ctypes.c_int
        result = function(*arguments)
        assert result >= 0, name
        return _ID(result)

    def _space(self, count: int) -> ctypes.c_int64:
        return self._call("H5Screate_simple", 1, (ctypes.c_uint64 * 1)(count), None)

    def _create(self, name: str, kind: ctypes.c_int64, space: ctypes.c_int64, layout: ctypes.c_int64) -> ctypes.c_int64:
        return self._call("H5Dcreate2", self._file, name.encode(), kind, space, self._parents, layout, _ID(0))

    def dataset(self, name: str, value: object, kind: str = "u4") -> None:
        data = np.ascontiguousarray(value, kind)
        shape = (ctypes.c_uint64 * data.ndim)(*data.shape)
        space = self._call("H5Screate_simple", data.ndim, shape, None) if data.ndim else self._call("H5Screate", 0)
        self._write(name, self._constant(_TYPES[kind]), space, data.tobytes())

    def text(self, name: str, value: str) -> None:
        kind = self._call("H5Tcopy", self._constant("H5T_C_S1_g"))
        self._call("H5Tset_size", kind, ctypes.c_size_t(len(value)))
        self._write(name, kind, self._call("H5Screate", 0), value.encode())

    def _write(self, name: str, kind: ctypes.c_int64, space: ctypes.c_int64, data: bytes) -> None:
        dataset = self._create(name, kind, space, _ID(0))
        self._call("H5Dwrite", dataset, kind, _ID(0), _ID(0), _ID(0), data)
        self._call("H5Dclose", dataset)

    def link_to_file(self, name: str, other: str) -> None:
        self._call("H5Lcreate_external", other.encode(), b"/data", self._file, name.encode(), self._parents, _ID(0))

    def values_in_file(self, name: str, other: str) -> None:
        layout = self._call("H5Pcreate", self._constant("H5P_CLS_DATASET_CREATE_ID_g"))
        self._call("H5Pset_external", layout, other.encode(), ctypes.c_long(0), ctypes.c_uint64(8))
        self._call("H5Dclose", self._create(name, self._constant(_TYPES["u1"]), self._space(8), layout))

    def virtual(self, name: str, other: str) -> None:
        layout, space = self._call("H5Pcreate", self._constant("H5P_CLS_DATASET_CREATE_ID_g")), self._space(8)
        self._call("H5Pset_virtual", layout, space, other.encode(), b"/data", space)
        self._call("H5Dclose", self._create(name, self._constant(_TYPES["u1"]), space, layout))

    def hard_link(self, name: str, target: str) -> None:
        self._call("H5Lcreate_hard", self._file, target.encode(), self._file, name.encode(), self._parents, _ID(0))

    def soft_link(self, name: str, target: str) -> None:
        self._call("H5Lcreate_soft", target.encode(), self._file, name.encode(), self._parents, _ID(0))


def _checksum(data: bytes | bytearray) -> int:
    """Bob Jenkins' lookup3 (public domain), which HDF5 uses for its own records."""

    def turned(value: int, by: int) -> int:
        return (value << by | value >> (32 - by)) & 0xFFFFFFFF

    a = b = c = (0xDEADBEEF + len(data)) & 0xFFFFFFFF
    blocks = [data[start : start + 12].ljust(12, b"\0") for start in range(0, len(data), 12)]
    for number, block in enumerate(blocks, 1):
        a, b, c = ((old + new) & 0xFFFFFFFF for old, new in zip((a, b, c), struct.unpack("<3I", block), strict=True))
        if number < len(blocks):
            for by in (4, 6, 8, 16, 19, 4):
                a = ((a - c) & 0xFFFFFFFF) ^ turned(c, by)
                c = (c + b) & 0xFFFFFFFF
                a, b, c = b, c, a
    for by in (14, 11, 25, 16, 4, 14, 24):
        c = ((c ^ b) - turned(b, by)) & 0xFFFFFFFF
        a, b, c = b, c, a
    return b


def change_link_counts(path: Path, count: int) -> int:
    """Make every large group of the new format state another number of links. Returns how many there are."""
    data, found, start = bytearray(path.read_bytes()), 0, -1
    while (start := data.find(b"BTHD", start + 1)) >= 0:
        assert struct.unpack_from("<I", data, start + 34)[0] == _checksum(data[start : start + 34])
        if data[start + 5] == 5:  # links by name
            struct.pack_into("<Q", data, start + 26, count)
            struct.pack_into("<I", data, start + 34, _checksum(data[start : start + 34]))
            found += 1
    path.write_bytes(data)
    return found


def write_ge_sinograms(file: Hdf5Writer) -> None:
    """What STIR looks for in GE raw data (RDF9) without TOF, for a small scanner of 4 rings with 32 detectors."""
    exam, geometry, acquisition = "/HeaderData/ExamData/", "/HeaderData/SystemGeometry/", "/HeaderData/AcqParameters/"
    file.text(f"{exam}scannerDesc", "GE Signa PET/MR")
    file.text(f"{exam}manufacturer", "GE MEDICAL SYSTEMS")
    file.text(f"{exam}radionuclideName", "18F")
    numbers: dict[str, float] = {
        f"{exam}positronFraction": 0.967,
        f"{exam}halfLife": 6586.2,
        f"{geometry}effectiveRingDiameter": 640.6,
        f"{geometry}detectorAxialSize": 22.24,
        f"{geometry}transaxial_crystal_0_offset": -5.23,
        f"{geometry}timingResolutionInPico": 0.0,
        f"{acquisition}EDCATParameters/coincTimingPrecision": 0.01302,
    }
    for name, value in numbers.items():
        file.dataset(name, value, "f4")
    signed = {
        "EDCATParameters/posCoincidenceWindow": 175,
        "EDCATParameters/negCoincidenceWindow": 175,
        "LandmarkParameters/absTableLongitude": 0,
        "LandmarkParameters/tableElevation": 0,
    }
    for name, count in signed.items():
        file.dataset(acquisition + name, count, "i4")
    unsigned = {
        "RDFConfiguration/fileVersion/majorVersion": 9,
        "RDFConfiguration/isListFile": 0,
        "SystemGeometry/axialBlocksPerModule": 2,
        "SystemGeometry/radialBlocksPerModule": 2,
        "SystemGeometry/axialBlocksPerUnit": 1,
        "SystemGeometry/radialBlocksPerUnit": 1,
        "SystemGeometry/axialUnitsPerModule": 1,
        "SystemGeometry/radialUnitsPerModule": 1,
        "SystemGeometry/axialModulesPerSystem": 1,
        "SystemGeometry/radialModulesPerSystem": 4,
        "SystemGeometry/axialCrystalsPerBlock": 2,
        "SystemGeometry/radialCrystalsPerBlock": 4,
        "Sorter/dimension1Size": 11,
        "Sorter/dimension2Size": 11,
        "Sorter/numTOF_bins": 1,
        "Sorter/Segment2/compDataSegSize": 0,
        "AcqParameters/EDCATParameters/lower_energy_limit": 425,
        "AcqParameters/EDCATParameters/upper_energy_limit": 650,
        "AcqParameters/LandmarkParameters/patientEntry": 0,
        "AcqParameters/LandmarkParameters/patientPosition": 0,
        "AcqStats/scanStartTime": 1000,
        "AcqStats/frameStartTime": 1000,
        "AcqStats/frameDuration": 1000,
    }
    for name, count in unsigned.items():
        file.dataset(f"/HeaderData/{name}", count)
    for view in range(1, 17):
        file.dataset(f"/SegmentData/Segment2/3D_Sinogram/view{view}", np.ones((13, 1, 11)), "u1")


def use_library_of_stir(monkeypatch) -> None:
    """Check files here as on Windows, where the library is found among the loaded ones."""
    if sys.platform != "win32":
        monkeypatch.setattr(hdf5_links, "_WINDOWS", True)
        monkeypatch.setattr(hdf5_links, "_loaded_libraries", lambda: [hdf5_links.Hdf5Library(library())])
