# SPDX-License-Identifier: Apache-2.0
"""Header lines that STIR skips or uses only a part of, with no more than a note on the console."""

from pathlib import Path

import pytest

from fakes import FakeGateway
from helpers import need
from pet_projection_data_visualization.model import HeaderReport
from pet_projection_data_visualization.stir_interface import open_stir_source

PET = "!type of data := PET"
OFFSET = "data offset in bytes[1] := 32"


def write(folder: Path, *body: str, extra: int = 0) -> str:
    """A header, and data that is ``extra`` bytes longer than ``FakeGateway`` needs."""
    size = 4 * FakeGateway().source.info.total_bins
    lines = ["!INTERFILE :=", "name of data file := scan.s", "number format := float", "number of bytes per pixel := 4"]
    lines += ["imagedata byte order := LITTLEENDIAN", *body, "!END OF INTERFILE :=", ""]
    (folder / "scan.hs").write_text("\n".join(lines), "utf-8")
    (folder / "scan.s").write_bytes(bytes(size + extra))
    return str(folder / "scan.hs")


def report(path: str) -> HeaderReport:
    return need(open_stir_source(path, gateway=FakeGateway()).info.header)


def data_sets(path: str) -> int:
    """For a header with nothing that makes values wrong."""
    found = report(path)
    assert found.skipped_offset == 0 and found.scaling_factors is None
    return found.data_sets


# ---- the data offset ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "body",
    [
        (OFFSET, PET),
        ("!Data_Offset in bytes [ 1 ] = 32", PET),
        ("data offset in bytes := 32", PET),
        ("data offset in bytes[2] := 0", OFFSET, PET),
        (PET.replace("PET", "Static"), OFFSET, PET),
        (OFFSET,),
        (OFFSET, "!END OF INTERFILE :=", PET),
        ("imaging modality := PT", OFFSET, PET),
        ("%sms-mi version number :=", OFFSET, PET),
    ],
)
def test_an_offset_that_stir_skips_is_reported(tmp_path: Path, body: tuple[str, ...]):
    assert report(write(tmp_path, *body, extra=32)).skipped_offset == 32


@pytest.mark.parametrize(
    "body",
    [
        (PET, OFFSET),
        ("type_of_data:=pet", OFFSET),
        (PET, OFFSET, "type of data := Static"),  # STIR still knows the keyword
        (OFFSET.replace("32", "64"), PET, OFFSET),  # the second line is the one that counts
        ("%SMS-MI version number := 3.4", "image data byte order := LITTLEENDIAN", OFFSET, PET),
        ("data offset in bytes := 32", "!imaging modality := nucmed", "!type of data := Tomographic"),
    ],
)
def test_an_offset_that_stir_uses_is_not_reported(tmp_path: Path, body: tuple[str, ...]):
    assert data_sets(write(tmp_path, *body, extra=32)) == 1


@pytest.mark.parametrize("line", ["data offset in bytes[1] := 0", "data offset in bytes[1] :=", "; " + OFFSET])
def test_a_skipped_line_that_changes_nothing_is_not_reported(tmp_path: Path, line: str):
    assert data_sets(write(tmp_path, line, PET)) == 1


def test_a_skipped_offset_without_room_in_the_file_is_only_a_size_difference(tmp_path: Path):
    """The data starts at the beginning of the file, so the values are right."""
    found = report(write(tmp_path, OFFSET, PET))
    assert found.skipped_offset == 0 and need(found.size_difference) < 0


# ---- the scaling factors --------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("{1,10,100}", (1, 10)),
        ("{ 1.0, 1e1 }", (1, 10)),
        ("{2,2,.5}", (2, 0.5)),
        ("{1 10 100}", (1, 10)),
        ("1,10,100", (1, 10)),
        ("{1,10", (1, 10)),
        ("{0,0,1}", (0, 1)),
        ("{-1,1}", (-1, 1)),
        ("{1,1.00001}", (1, 1.00001)),
    ],
)
def test_different_scaling_factors_are_reported(tmp_path: Path, value: str, expected: tuple[float, float]):
    line = f"!Image_Scaling factor [1] := {value}"
    assert report(write(tmp_path, line)).scaling_factors == expected
    ignored = "image scaling factor[1] := none"  # by STIR, as it has no number
    assert report(write(tmp_path, line, ignored)).scaling_factors == expected


@pytest.mark.parametrize(
    "lines",
    [
        ("image scaling factor[1] := 0.5",),
        ("image scaling factor[1] := {2, 2.0, 2e0}",),
        ("image scaling factor[1] := {1,1,1.0000000001}",),  # the same as float32
        ("image scaling factor[1] := 2 ; was 10",),
        ("image scaling factor[1] := {1,10}", "image scaling factor[1] := {2,2}"),
        ("image scaling factor[1] := {2,2} was {1,10}",),
        ("image scaling factor[1] :=",),
    ],
)
def test_equal_scaling_factors_are_not_reported(tmp_path: Path, lines: tuple[str, ...]):
    assert data_sets(write(tmp_path, *lines)) == 1


def test_each_time_frame_may_have_its_own_scaling_factor(tmp_path: Path):
    """The index is the data set: STIR uses the factor of the first one for the first one."""
    factors = ("image scaling factor[1] := 2", "image scaling factor[2] := {3,4}")
    assert data_sets(write(tmp_path, "number of time frames := 2", *factors, extra=4)) == 2


# ---- several data sets ----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("lines", "expected"),
    [
        ((), 1),
        (("!number of time frames := 1", "number of energy windows := 0"), 1),
        (("!number of time frames := 24",), 24),
        (("number of energy windows := 2",), 2),
        (("number of scan data types := 2",), 2),
        (("number of time frames := 3", "number of energy windows := 2"), 6),
        ((PET, "data offset in bytes[1] := 0", "data offset in bytes[2] := 1000000"), 2),
        (("number of time frames := 3", PET, "data offset in bytes[2] := 1000000"), 3),
        (("number of time frames := many",), 1),
    ],
)
def test_the_data_sets_are_counted(tmp_path: Path, lines: tuple[str, ...], expected: int):
    assert data_sets(write(tmp_path, *lines, extra=4)) == expected


def test_the_second_data_set_may_start_right_after_the_first(tmp_path: Path):
    """The usual file: the first data set has exactly the size that the header describes."""
    size = 4 * FakeGateway().source.info.total_bins
    offsets = "data offset in bytes[1] := 0", f"data offset in bytes[2] := {size}"
    assert data_sets(write(tmp_path, "number of time frames := 2", PET, *offsets, extra=size)) == 2


@pytest.mark.parametrize("extra", [0, -4])
def test_a_file_with_the_data_of_one_set_has_one(tmp_path: Path, extra: int):
    """STIR writes the number of time frames of the scan also when it writes one of them."""
    path = write(tmp_path, "number of time frames := 2")
    with (tmp_path / "scan.s").open("r+b") as data:
        data.truncate((tmp_path / "scan.s").stat().st_size + extra)
    assert data_sets(path) == 1
