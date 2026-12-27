# SPDX-License-Identifier: Apache-2.0
"""Header lines that STIR skips or uses only a part of, with no more than a note on the console."""

from pathlib import Path

import pytest

from fakes import FakeGateway
from helpers import need
from pet_projection_data_visualization.model import HeaderMismatchError, ScalingFactorsError, SkippedOffsetError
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


def assert_refused(path: str, error: type[HeaderMismatchError], message: str) -> None:
    gateway = FakeGateway()
    with pytest.raises(error, match=message):
        open_stir_source(path, gateway=gateway)
    assert gateway.opened == []  # before STIR reads anything


def data_sets(path: str) -> int:
    gateway = FakeGateway()
    source = open_stir_source(path, gateway=gateway)
    assert gateway.opened == [path]
    return need(source.info.header).data_sets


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
def test_an_offset_that_stir_skips_is_refused(tmp_path: Path, body: tuple[str, ...]):
    assert_refused(write(tmp_path, *body, extra=32), SkippedOffsetError, r"scan\.hs has a .* \(32\).* := 32'")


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
def test_an_offset_that_stir_uses_opens(tmp_path: Path, body: tuple[str, ...]):
    assert data_sets(write(tmp_path, *body, extra=32)) == 1


@pytest.mark.parametrize("line", ["data offset in bytes[1] := 0", "data offset in bytes[1] :=", "; " + OFFSET])
def test_a_skipped_line_that_changes_nothing_opens(tmp_path: Path, line: str):
    assert data_sets(write(tmp_path, line, PET)) == 1


# ---- the scaling factors --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "value",
    ["{1,10,100}", "{ 1.0, 1e1 }", "{2,2,.5}", "{1 10 100}", "1,10,100", "{1,10", "{0,0,1}", "{-1,1}", "{1,1.00001}"],
)
def test_different_scaling_factors_are_refused(tmp_path: Path, value: str):
    path = write(tmp_path, f"!Image_Scaling factor [1] := {value}")
    assert_refused(path, ScalingFactorsError, r"scan\.hs gives different values")
    text = f"image scaling factor[1] := {value}", "image scaling factor[1] := none"  # STIR ignores the second line
    assert_refused(write(tmp_path, *text), ScalingFactorsError, "different values")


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
def test_equal_scaling_factors_open(tmp_path: Path, lines: tuple[str, ...]):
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
