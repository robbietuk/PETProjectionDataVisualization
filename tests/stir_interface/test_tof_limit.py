# SPDX-License-Identifier: Apache-2.0
"""TOF data that STIR would read from the wrong place in the file (UCL/STIR issue 1838), without STIR."""

from pathlib import Path

import pytest

from fakes import FakeGateway, huge_source, small_demo
from pet_projection_data_visualization.model import HeaderMismatchError, TofTooLargeError
from pet_projection_data_visualization.stir_interface import open_stir_source

LIMIT = 2**31 - 1  # the largest number that fits in STIR's int


@pytest.mark.parametrize("version", [(5, 2), (6, 5), (6, 6), None])
@pytest.mark.parametrize("obj", ["scan.hs", object()])
def test_too_large_tof_data_is_refused(obj: object, version: tuple[int, int] | None):
    with pytest.raises(TofTooLargeError, match=r"2,147,483,648 values in each TOF bin.* 2,147,483,647"):
        open_stir_source(obj, gateway=FakeGateway(huge_source(LIMIT + 1), stir_version=version))


def test_the_message_names_the_version_of_stir():
    with pytest.raises(TofTooLargeError, match=r"STIR 6\.5 "):
        open_stir_source("scan.hs", gateway=FakeGateway(huge_source(LIMIT + 1), stir_version=(6, 5)))


def test_the_largest_tof_data_that_stir_can_read_opens():
    source = open_stir_source("scan.hs", gateway=FakeGateway(huge_source(LIMIT)))
    assert source.info.total_bins == 3 * LIMIT  # the limit is for one TOF bin, not for all of them


def test_data_without_tof_has_no_limit():
    source = open_stir_source("scan.hs", gateway=FakeGateway(huge_source(LIMIT + 1, tof_bins=1)))
    assert source.info.total_bins == LIMIT + 1


@pytest.mark.parametrize("version", [(6, 7), (7, 0)])
def test_a_newer_stir_has_no_limit(version: tuple[int, int]):
    source = open_stir_source("scan.hs", gateway=FakeGateway(huge_source(LIMIT + 1), stir_version=version))
    assert source.info.num_tof_bins == 3


def test_a_file_that_is_too_short_for_its_header_is_reported_as_that(tmp_path: Path):
    header = tmp_path / "scan.hs"
    header.write_text("!INTERFILE :=\nname of data file := scan.s\nnumber of bytes per pixel := 4\n", "utf-8")
    (tmp_path / "scan.s").write_bytes(bytes(100))
    with pytest.raises(HeaderMismatchError, match="too short"):  # the sizes in the header may be the mistake
        open_stir_source(header, gateway=FakeGateway(huge_source(LIMIT + 1)))


@pytest.mark.parametrize("tof_bins", [1, 3])
def test_ge_raw_data_is_refused_only_with_tof(tmp_path: Path, tof_bins: int):
    raw = tmp_path / "scan.rdf"
    raw.write_bytes(b"\x89HDF\r\n\x1a\n" + bytes(100))
    gateway = FakeGateway(huge_source(5, tof_bins))
    if tof_bins > 1:
        with pytest.raises(OSError, match=r"GE raw data \(RDF9\) with TOF"):
            open_stir_source(raw, gateway=gateway)
    else:
        assert open_stir_source(raw, gateway=gateway).info.num_tof_bins == 1


def test_other_tof_files_are_not_taken_for_ge_raw_data(tmp_path: Path):
    header = tmp_path / "scan.hs"
    header.write_text("!INTERFILE :=\nname of data file := scan.s\n", "utf-8")
    assert open_stir_source(header, gateway=FakeGateway(small_demo())).info.num_tof_bins > 1
