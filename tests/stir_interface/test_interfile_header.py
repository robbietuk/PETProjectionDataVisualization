# SPDX-License-Identifier: Apache-2.0
"""The header check, without STIR."""

from pathlib import Path

import pytest

from fakes import FakeGateway
from pet_projection_data_visualization.model import HeaderGuess, HeaderReport
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.interfile_header import HeaderMismatchError, InterfileHeader

BINS = 1000
LINES = {
    "name of data file": "scan.s",
    "imagedata byte order": "LITTLEENDIAN",
    "!number format": "float",
    "!number of bytes per pixel": "4",
}


def write(folder: Path, size: int | None = 4 * BINS, first: str = "!INTERFILE  :=", **changes: str | None) -> str:
    """A header and a data file of ``size`` bytes. ``changes``: keyword (with _ for blanks) -> value, None: leave out."""
    lines: dict[str, str | None] = dict(LINES)
    for key, value in changes.items():
        keyword = key.replace("_", " ")
        lines[next((k for k in LINES if k.strip("!") == keyword), keyword)] = value
    body = [f"{k} := {v}" for k, v in lines.items() if v is not None]
    (folder / "scan.hs").write_text("\n".join([first, *body, "!END OF INTERFILE :=", "number format := bit"]), "utf-8")
    if size is not None:
        (folder / "scan.s").write_bytes(bytes(size))
    return str(folder / "scan.hs")


def header(path: str) -> InterfileHeader:
    found = InterfileHeader.read(path)
    assert found is not None
    return found


def test_a_matching_header_has_nothing_to_report(tmp_path: Path):
    h = header(write(tmp_path))
    h.check_before_opening()
    assert h.check(BINS) == HeaderReport()


@pytest.mark.parametrize("percent", [-5, -3, 3, 5])
def test_within_five_percent_passes_and_is_reported(tmp_path: Path, percent: int):
    report = header(write(tmp_path, size=40 * (100 + percent))).check(BINS)
    assert report.size_difference == pytest.approx(percent / 100) and not report.too_long


@pytest.mark.parametrize("percent", [6, 100])
def test_a_longer_file_opens_and_is_reported(tmp_path: Path, percent: int):
    report = header(write(tmp_path, size=40 * (100 + percent))).check(BINS)
    assert report.size_difference == pytest.approx(percent / 100) and report.too_long


@pytest.mark.parametrize("percent", [-6, -50, -100])
def test_a_shorter_file_is_refused_with_both_sizes(tmp_path: Path, percent: int):
    with pytest.raises(HeaderMismatchError, match="too short") as error:
        header(write(tmp_path, size=40 * (100 + percent))).check(BINS)
    assert "4,000 bytes" in str(error.value) and f"{40 * (100 + percent):,}" in str(error.value)


@pytest.mark.parametrize("keyword", ["data offset in bytes", "data offset in bytes[1]", "!data offset in bytes [ 1 ]"])
def test_the_data_offset_does_not_count_as_data(tmp_path: Path, keyword: str):
    path = write(tmp_path, size=4 * BINS + 512)
    text = Path(path).read_text("utf-8").replace("!END", f"{keyword} := 512\n!END")
    Path(path).write_text(text, "utf-8")
    assert header(path).check(BINS).size_difference == 0


@pytest.mark.parametrize(
    "line", ["data offset in bytes[2] := 4000", "number of time frames := 2", "%number of scan data types := 1"]
)
def test_several_data_sets_in_one_file_may_be_longer(tmp_path: Path, line: str):
    path = write(tmp_path, size=8 * BINS)
    Path(path).write_text(Path(path).read_text("utf-8").replace("!END", f"{line}\n!END"), "utf-8")
    assert header(path).check(BINS).too_long == line.endswith("1")  # only one data set


def test_missing_lines_are_reported_with_what_stir_assumes(tmp_path: Path):
    report = header(write(tmp_path, number_format=None, imagedata_byte_order=None)).check(BINS)
    assert report.guesses == (
        HeaderGuess("number format", "unsigned integer"),
        HeaderGuess("imagedata byte order", "BIGENDIAN"),
    )


def test_an_unknown_byte_order_is_a_guess_too(tmp_path: Path):
    report = header(write(tmp_path, imagedata_byte_order="little endian")).check(BINS)
    assert report.guesses == (HeaderGuess("imagedata byte order", "BIGENDIAN", "little endian"),)
    assert header(write(tmp_path, imagedata_byte_order="LittleEndian")).check(BINS).guesses == ()


def test_one_byte_values_need_no_byte_order(tmp_path: Path):
    path = write(tmp_path, size=BINS, imagedata_byte_order=None, number_of_bytes_per_pixel="1")
    assert header(path).check(BINS).guesses == ()


def test_siemens_headers_spell_the_byte_order_differently(tmp_path: Path):
    siemens = {"%SMS-MI version number": "3.4", "imagedata byte order": None}
    path = write(tmp_path, **siemens)
    assert [g.keyword for g in header(path).check(BINS).guesses] == ["image data byte order"]
    path = write(tmp_path, **siemens, **{"image data byte order": "LITTLEENDIAN"})
    assert header(path).check(BINS).guesses == ()


@pytest.mark.parametrize("keyword", ["name of data file", "number of bytes per pixel"])
def test_lines_stir_cannot_do_without_are_named(tmp_path: Path, keyword: str):
    changes: dict[str, str | None] = {keyword: None}
    with pytest.raises(HeaderMismatchError, match=f"no '{keyword}' line"):
        header(write(tmp_path, 4 * BINS, "!INTERFILE :=", **changes)).check_before_opening()


def test_a_missing_data_file_is_named(tmp_path: Path):
    with pytest.raises(HeaderMismatchError, match=r"scan\.s.*does not exist"):
        header(write(tmp_path, size=None)).check_before_opening()


def test_what_this_reader_does_not_know_is_left_to_stir(tmp_path: Path):
    assert InterfileHeader.read(write(tmp_path, first="ECAT 7")) is None
    assert InterfileHeader.read(str(tmp_path / "gone.hs")) is None
    (tmp_path / "empty.hs").write_text("", "utf-8")
    assert InterfileHeader.read(str(tmp_path / "empty.hs")) is None
    variable = header(write(tmp_path, size=1, name_of_data_file="${HOME}/scan.s"))
    variable.check_before_opening()
    assert variable.check(BINS).size_difference == 0


def test_comments_and_continued_lines(tmp_path: Path):
    path = write(tmp_path)
    text = Path(path).read_text("utf-8").replace("!END", "; number format := bit\nnumber \\\nformat := \n!END")
    Path(path).write_text(text, "utf-8")
    assert [g.keyword for g in header(path).check(BINS).guesses] == ["number format"]


def test_open_stir_source_checks_the_file(tmp_path: Path):
    gateway = FakeGateway()
    bins = gateway.source.info.total_bins
    path = write(tmp_path, size=4 * bins, number_format=None)
    source = open_stir_source(path, gateway=gateway)
    assert source.info.header == HeaderReport((HeaderGuess("number format", "unsigned integer"),))
    with pytest.raises(HeaderMismatchError):
        open_stir_source(write(tmp_path, size=2 * bins), gateway=gateway)
    (tmp_path / "scan.s").unlink()
    gateway.opened.clear()
    with pytest.raises(HeaderMismatchError):
        open_stir_source(path, gateway=gateway)
    assert gateway.opened == []  # STIR is not asked
