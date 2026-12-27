# SPDX-License-Identifier: Apache-2.0
"""STIR uses the matrix sizes without a check at the first line with ring differences, and a missing one ends the program."""

from pathlib import Path

import pytest

from fakes import FakeGateway
from pet_projection_data_visualization.model import HeaderMismatchError
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.viewmodel import ViewerViewModel

SIZES = {5: "5", 4: "3", 3: "36", 2: "{ 23,24,23}", 1: "101"}
RINGS = "minimum ring difference per segment := { -1,0,1}"


def lines(sizes: dict[int, str]) -> list[str]:
    return [f"!matrix size [{axis}] := {size}" for axis, size in sizes.items()]


def write(folder: Path, *body: str, dimensions: int = 5) -> str:
    path = folder / "scan.hs"
    first = ["!INTERFILE :=", "name of data file := scan.s", f"number of dimensions := {dimensions}"]
    path.write_text("\n".join([*first, *body, "!END OF INTERFILE :=", ""]), "utf-8")
    return str(path)


def assert_refused(path: str, *axes: int) -> None:
    gateway = FakeGateway()
    with pytest.raises(HeaderMismatchError, match=r"scan\.hs does not give") as caught:
        open_stir_source(path, gateway=gateway)
    assert [axis for axis in range(1, 9) if f"'!matrix size [{axis}]'" in str(caught.value)] == list(axes)
    assert gateway.opened == []  # STIR must not see it


def assert_left_to_stir(path: str) -> None:
    gateway = FakeGateway()
    open_stir_source(path, gateway=gateway)
    assert gateway.opened == [path]


@pytest.mark.parametrize("axis", SIZES)
def test_a_missing_size_is_refused(tmp_path: Path, axis: int):
    without = {a: size for a, size in SIZES.items() if a != axis}
    assert_refused(write(tmp_path, *lines(without), RINGS), axis)
    assert_refused(write(tmp_path, *lines(without), RINGS.replace("minimum", "Maximum")), axis)
    assert_refused(write(tmp_path, *lines(without), RINGS, *lines({axis: SIZES[axis]})), axis)  # too late for STIR


@pytest.mark.parametrize("value", ["", "abc", "{}", "{ abc }", "{5", "{5,", "{5,6", "99999999999", "\u00a036"])
def test_a_size_that_stir_cannot_read_is_missing(tmp_path: Path, value: str):
    assert_refused(write(tmp_path, *lines({**SIZES, 3: value}), RINGS), 3)


def test_a_no_break_space_in_the_keyword_hides_the_line_from_stir(tmp_path: Path):
    text = [line.replace("size [3]", "size\u00a0[3]") for line in lines(SIZES)]
    assert_refused(write(tmp_path, *text, RINGS), 3)


def test_all_missing_sizes_are_named(tmp_path: Path):
    assert_refused(write(tmp_path, RINGS, dimensions=4), 1, 2, 3, 4)


def test_fewer_dimensions_forget_the_sizes_beyond(tmp_path: Path):
    assert_refused(write(tmp_path, *lines(SIZES), "number of dimensions := 4", "number of dimensions := 5", RINGS), 5)


def test_complete_headers_open(tmp_path: Path):
    assert_left_to_stir(write(tmp_path, *lines(SIZES), RINGS))
    without_tof = {axis: size for axis, size in SIZES.items() if axis < 5}
    assert_left_to_stir(write(tmp_path, *lines(without_tof), RINGS, dimensions=4))


@pytest.mark.parametrize(
    "line",
    [
        "Matrix_Size[3]:=36",
        "matrix size [ 3 ] = 36",
        "!matrix size [03] := +36 views",
        "!matrix size [3] := {36}",
        "!matrix size \\\n[3] := 36",
        "!matrix size [3] := {36, x}",
        "!matrix size [3] := 36\n!matrix size [3] :=",
        "!matrix size [3] := 36\n!matrix size [3] := {99999999999",
    ],
)
def test_any_spelling_that_stir_reads_counts(tmp_path: Path, line: str):
    without = {axis: size for axis, size in SIZES.items() if axis != 3}
    assert_left_to_stir(write(tmp_path, *lines(without), line, RINGS))


def test_headers_that_stir_does_not_crash_on_are_left_to_it(tmp_path: Path):
    assert_left_to_stir(write(tmp_path))  # no ring differences, as in SPECT and Siemens headers
    assert_left_to_stir(write(tmp_path, RINGS, dimensions=3))
    assert_left_to_stir(write(tmp_path, "!END OF INTERFILE :=", RINGS))


def test_the_window_gets_the_message(tmp_path: Path):
    vm = ViewerViewModel(lambda path: open_stir_source(path, gateway=FakeGateway()))
    assert not vm.load(write(tmp_path, RINGS, dimensions=4))
    assert "!matrix size [1]" in (vm.error or "")
