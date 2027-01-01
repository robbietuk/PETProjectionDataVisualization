# SPDX-License-Identifier: Apache-2.0
"""GE raw data (HDF5) that refers to other files is refused, with the HDF5 library of the real STIR."""

import sys
from collections.abc import Callable
from pathlib import Path

import pytest

stir = pytest.importorskip("stir")

from hdf5_writer import (  # noqa: E402 - only where stir is there
    Hdf5Writer,
    change_link_counts,
    use_library_of_stir,
    write_ge_sinograms,
)
from pet_projection_data_visualization.model import UnreadableDataFileError  # noqa: E402 - only where stir is there
from pet_projection_data_visualization.stir_interface import open_stir_source  # noqa: E402 - only where stir is there
from pet_projection_data_visualization.stir_interface.hdf5_links import refuse_references  # noqa: E402 - as above

Reference = Callable[[Hdf5Writer, str, str], None]
REFERENCES = [Hdf5Writer.link_to_file, Hdf5Writer.values_in_file, Hdf5Writer.virtual]


@pytest.fixture(autouse=True)
def as_on_windows(monkeypatch: pytest.MonkeyPatch) -> None:
    use_library_of_stir(monkeypatch)


@pytest.mark.skipif(sys.platform == "darwin", reason="conda-forge's STIR for macOS is built without HDF5")
@pytest.mark.parametrize("user_block", [0, 1024])
def test_ge_raw_data_in_one_file_opens(tmp_path: Path, user_block: int):
    path = tmp_path / "scan.rdf"
    with Hdf5Writer(path, user_block) as file:
        write_ge_sinograms(file)
    assert open_stir_source(path).info.num_views == 16


@pytest.mark.parametrize("user_block", [0, 1024])
@pytest.mark.parametrize("add", REFERENCES)
def test_ge_raw_data_that_refers_to_another_file_is_refused(tmp_path: Path, add: Reference, user_block: int):
    path = tmp_path / "scan.rdf"
    with Hdf5Writer(path, user_block) as file:
        write_ge_sinograms(file)
        add(file, "/SegmentData/Segment4/more", "other.h5")
    with pytest.raises(UnreadableDataFileError, match="refers to other files") as error:
        open_stir_source(path)
    assert error.value.short == "The file refers to other files."


@pytest.mark.parametrize("new_format", [False, True])
@pytest.mark.parametrize("add", REFERENCES)
def test_a_reference_in_a_large_group_is_found(tmp_path: Path, add: Reference, new_format: bool):
    """HDF5 stores the links of a large group in another way than those of a small one."""
    path = tmp_path / "scan.rdf"
    with Hdf5Writer(path, new_format=new_format) as file:
        for number in range(300):
            file.dataset(f"/many/{number}", number)
        add(file, "/many/150a", "other.h5")
    with pytest.raises(UnreadableDataFileError, match="refers to other files"):
        refuse_references(str(path))


@pytest.mark.parametrize("count", [0, 1, 5000])
def test_a_wrong_number_of_links_hides_no_reference(tmp_path: Path, count: int):
    path = tmp_path / "scan.rdf"
    with Hdf5Writer(path, new_format=True) as file:
        for number in range(12):
            file.dataset(f"/many/{number}", number)
        file.link_to_file("/many/more", "other.h5")
    assert change_link_counts(path, count) == 1
    # HDF5 2.1.1 and later see the wrong number themselves
    with pytest.raises(UnreadableDataFileError, match=r"refers to other files|could not be checked"):
        refuse_references(str(path))


@pytest.mark.parametrize("new_format", [False, True])
def test_links_inside_the_file_are_no_reference(tmp_path: Path, new_format: bool):
    path = tmp_path / "scan.rdf"
    with Hdf5Writer(path, new_format=new_format) as file:
        for number in range(20):
            file.dataset(f"/many/{number}", number)
        file.dataset("/a/b/data", 1)
        file.hard_link("/a/b/round", "/a")
        file.hard_link("/a/root", "/")
        file.soft_link("/a/soft", "/a/b/data")
        file.soft_link("/a/nowhere", "/not/there")
    refuse_references(str(path))


@pytest.mark.parametrize("damage", ["cut", "zeros"])
def test_a_damaged_file_is_refused_without_messages(tmp_path: Path, damage: str, capfd: pytest.CaptureFixture[str]):
    path = tmp_path / "scan.rdf"
    with Hdf5Writer(path) as file:
        write_ge_sinograms(file)
    data = path.read_bytes()
    path.write_bytes(data[:3000] if damage == "cut" else data[:900] + bytes(len(data) - 900))
    with pytest.raises(UnreadableDataFileError, match="could not be checked"):
        refuse_references(str(path))
    assert capfd.readouterr() == ("", "")


def test_nothing_stays_open(tmp_path: Path):
    path = tmp_path / "scan.rdf"
    for add in REFERENCES:
        with Hdf5Writer(path) as file:  # HDF5 does not replace a file that is open
            write_ge_sinograms(file)
            add(file, "/SegmentData/more", "other.h5")
        with pytest.raises(UnreadableDataFileError):
            refuse_references(str(path))
    path.unlink()
