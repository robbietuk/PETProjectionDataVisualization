# SPDX-License-Identifier: Apache-2.0
"""How the real STIR reads headers and paths on Windows, where the check of the file names in a header relies on it."""

import os
import sys
from pathlib import Path

import numpy as np
import pytest

stir = pytest.importorskip("stir")
if sys.platform != "win32":
    pytest.skip("only for Windows", allow_module_level=True)

from helpers import load_script, need  # noqa: E402 - only where stir is there
from pet_projection_data_visualization.model import UnreadableDataFileError  # noqa: E402 - only where stir is there
from pet_projection_data_visualization.stir_interface import open_stir_source  # noqa: E402 - only where stir is there


@pytest.fixture
def scan(tmp_path: Path) -> Path:
    path = tmp_path / "scan.hs"
    load_script("make_tof_projdata").make_tof_projdata(stir, str(path))
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n"))
    return path


def data_line(header: Path) -> bytes:
    return next(line for line in header.read_bytes().split(b"\n") if b"name of data file" in line)


@pytest.mark.parametrize("newline", [b"\n", b"\r\n", b"\r\r\n"])
def test_stir_joins_the_lines_that_the_viewer_joins(scan: Path, newline: bytes):
    line = data_line(scan)
    scan.write_bytes(scan.read_bytes().replace(line, line[:-3] + b"\\" + newline + line[-3:]))
    assert need(open_stir_source(str(scan)).info.header).size_difference == 0


def test_a_header_with_zero_bytes_after_it_opens(scan: Path):
    scan.write_bytes(scan.read_bytes() + bytes(1000))
    assert need(open_stir_source(str(scan)).info.header).size_difference == 0


def test_stir_cannot_open_a_path_with_other_letters(scan: Path):
    """So refusing them takes nothing away."""
    other = scan.rename(scan.with_name("sc\u00e4n.hs"))
    with pytest.raises(RuntimeError):
        stir.ProjData.read_from_file(str(other))
    with pytest.raises(UnreadableDataFileError, match="letters that STIR cannot use"):
        open_stir_source(str(other))


def test_a_scan_in_a_network_folder_opens(scan: Path):
    """The header and its data are on one server: this computer, through the share that Windows makes of a drive."""
    drive, rest = os.path.splitdrive(scan.parent)
    folder = Path(rf"\\localhost\{drive[0]}${rest}")
    if not folder.is_dir():
        pytest.skip("this computer does not share its drives")
    near = open_stir_source(str(scan)).get_segment(0, 0)
    np.testing.assert_array_equal(open_stir_source(str(folder / scan.name)).get_segment(0, 0), near)
    line = data_line(scan)
    data = os.fsencode(folder / line.partition(b":=")[2].strip().decode())
    scan.write_bytes(scan.read_bytes().replace(line, b"name of data file := " + data))
    np.testing.assert_array_equal(open_stir_source(str(folder / scan.name)).get_segment(0, 0), near)
    with pytest.raises(UnreadableDataFileError, match="another computer"):
        open_stir_source(str(scan))
