# SPDX-License-Identifier: Apache-2.0
"""When GE raw data (HDF5) is checked for references to other files, without STIR and its HDF5 library."""

from pathlib import Path

import pytest

from fakes import FakeProjData, make_fake_stir
from pet_projection_data_visualization.model import UnreadableDataFileError
from pet_projection_data_visualization.stir_interface import hdf5_links
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway

SIGNATURE = b"\x89HDF\r\n\x1a\n"


class FakeLibrary:
    refers = True

    def refers_to_other_files(self, filename: str) -> bool:
        return self.refers


@pytest.fixture
def library(monkeypatch: pytest.MonkeyPatch) -> FakeLibrary:
    fake = FakeLibrary()
    monkeypatch.setattr(hdf5_links, "_WINDOWS", True)
    monkeypatch.setattr(hdf5_links, "_loaded_libraries", lambda: [fake])
    return fake


@pytest.fixture
def opened(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The files that STIR was asked to open."""
    names: list[str] = []
    stir = make_fake_stir(FakeProjData())
    read = stir.ProjData.read_from_file

    def read_from_file(name: str) -> object:
        names.append(name)
        return read(name)

    monkeypatch.setattr(stir.ProjData, "read_from_file", staticmethod(read_from_file))
    monkeypatch.setitem(__import__("sys").modules, "stir", stir)
    return names


def write(folder: Path, start: bytes = b"") -> str:
    path = folder / "scan.rdf"
    path.write_bytes(start + SIGNATURE + bytes(100))
    return str(path)


# the last one starts as a header does, which STIR tries first
@pytest.mark.parametrize("start", [b"", bytes(512), bytes(1024), bytes(1 << 20), b"!INTERFILE :=\n".ljust(2048)])
def test_stir_does_not_see_a_file_that_refers_to_others(
    tmp_path: Path, library: FakeLibrary, opened: list[str], start: bytes
):
    with pytest.raises(UnreadableDataFileError, match=r"scan\.rdf refers to other files"):
        SwigStirGateway().open(write(tmp_path, start))
    assert opened == []


def test_a_file_is_checked_again_before_it_is_read_again(tmp_path: Path, library: FakeLibrary, opened: list[str]):
    library.refers = False
    handle = SwigStirGateway().open(write(tmp_path))
    library.refers = True
    assert handle._reopen is not None
    with pytest.raises(UnreadableDataFileError):
        handle._reopen()
    assert len(opened) == 1


@pytest.mark.parametrize("start", [b"x", bytes(511), bytes(1536)])
def test_a_file_that_hdf5_does_not_know_is_left_to_stir(tmp_path: Path, library: FakeLibrary, start: bytes):
    hdf5_links.refuse_references(write(tmp_path, start))


def test_the_file_that_stir_finds_before_a_comma_is_checked(tmp_path: Path, library: FakeLibrary):
    with pytest.raises(UnreadableDataFileError):
        hdf5_links.refuse_references(f"{write(tmp_path)},1")


def test_a_missing_file_is_left_to_stir(tmp_path: Path, library: FakeLibrary):
    hdf5_links.refuse_references(str(tmp_path / "missing.rdf"))


def test_a_file_that_cannot_be_checked_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(hdf5_links, "_WINDOWS", True)
    monkeypatch.setattr(hdf5_links, "_loaded_libraries", list)
    with pytest.raises(UnreadableDataFileError, match="could not be checked"):
        hdf5_links.refuse_references(write(tmp_path))


def test_only_windows_needs_the_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, library: FakeLibrary):
    monkeypatch.setattr(hdf5_links, "_WINDOWS", False)
    hdf5_links.refuse_references(write(tmp_path))
