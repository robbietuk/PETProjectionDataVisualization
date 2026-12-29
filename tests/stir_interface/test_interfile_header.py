# SPDX-License-Identifier: Apache-2.0
"""The header check, without STIR."""

import logging
import os
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from fakes import FakeGateway
from helpers import need
from pet_projection_data_visualization.model import (
    CompressedDataError,
    HeaderGuess,
    HeaderMismatchError,
    HeaderReport,
    UnreadableDataFileError,
)
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.interfile_header import InterfileHeader
from pet_projection_data_visualization.viewmodel import ViewerViewModel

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
    assert h.why_not_opened() is None and h.check(BINS) == HeaderReport()


@pytest.mark.parametrize("percent", [-5, -3, 3, 5])
def test_within_five_percent_opens_and_is_reported(tmp_path: Path, percent: int):
    report = header(write(tmp_path, size=40 * (100 + percent))).check(BINS)
    assert report.size_difference == pytest.approx(percent / 100)


@pytest.mark.parametrize("percent", [6, 100])
def test_a_longer_file_opens_and_is_reported(tmp_path: Path, percent: int):
    report = header(write(tmp_path, size=40 * (100 + percent))).check(BINS)
    assert report.size_difference == pytest.approx(percent / 100)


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
    "line",
    [
        "data offset in bytes[2] := 4000",
        "number of time frames := 2",
        "number of energy windows := 2",
        "number of scan data types := 2",
        "number of scan data types := 1",
    ],
)
def test_several_data_sets_in_one_file_may_be_longer(tmp_path: Path, line: str):
    path = write(tmp_path, size=8 * BINS)
    Path(path).write_text(Path(path).read_text("utf-8").replace("!END", f"{line}\n!END"), "utf-8")
    assert bool(header(path).check(BINS).size_difference) == line.endswith("1")  # only one data set


@pytest.mark.parametrize(("bins", "difference"), [(BINS, 0), (BINS // 2, 1)])
def test_the_first_data_set_ends_where_the_second_starts(tmp_path: Path, bins: int, difference: float):
    offsets = {"data offset in bytes[1]": "100", "data offset in bytes[2]": str(100 + 4 * BINS)}
    path = write(tmp_path, size=100 + 8 * BINS, **offsets)
    assert header(path).check(bins).size_difference == difference
    with pytest.raises(HeaderMismatchError, match="too short"):
        header(path).check(2 * BINS)  # the file is long enough, the first data set is not


@pytest.mark.parametrize("value", ["on", "ON", " _On! "])  # all of them are "on" for STIR
def test_a_compressed_file_is_refused_before_stir_opens_it(tmp_path: Path, value: str):
    gateway = FakeGateway()
    size = 4 * gateway.source.info.total_bins  # nothing else is wrong
    with pytest.raises(CompressedDataError, match=r"scan\.hs says that its data file is compressed"):
        open_stir_source(write(tmp_path, size=size, **{"%compression": value}), gateway=gateway)
    assert gateway.opened == []


@pytest.mark.parametrize("value", ["off", "", None])
def test_a_file_that_is_not_compressed_opens(tmp_path: Path, value: str | None):
    gateway = FakeGateway()
    path = write(tmp_path, size=4 * gateway.source.info.total_bins, **{"%compression": value})
    assert open_stir_source(path, gateway=gateway).info.header == HeaderReport()
    assert gateway.opened == [path]


@pytest.mark.parametrize("value", ["4 ; float32", "+4", "4 bytes"])
def test_numbers_are_read_as_stir_reads_them(tmp_path: Path, value: str):
    path = write(tmp_path, size=2 * BINS, number_of_bytes_per_pixel=value, **{"data offset in bytes": "0 bytes"})
    with pytest.raises(HeaderMismatchError, match="too short"):
        header(path).check(BINS)


def test_a_size_that_cannot_be_checked_is_unknown_not_equal(tmp_path: Path):
    report = header(write(tmp_path, **{"data offset in bytes": "none"})).check(BINS)
    assert report.size_difference is None


@pytest.mark.skipif(sys.platform != "linux", reason="other systems do not store file names as UTF-8 bytes")
@pytest.mark.parametrize("name", ["M\u00fcller.s", "scan_\u00c5.s", "\u6771\u4eac.s"])
def test_a_data_file_name_may_have_any_letters(tmp_path: Path, name: str):
    (tmp_path / name).write_bytes(bytes(4 * BINS))
    h = header(write(tmp_path, size=None, name_of_data_file=name))
    assert h.why_not_opened() is None and h.check(BINS) == HeaderReport()


@pytest.mark.parametrize(("number_format", "expected"), [("float", None), ("signed integer", 4), (None, 4)])
def test_integers_are_told_from_floats(tmp_path: Path, number_format: str | None, expected: int | None):
    assert header(write(tmp_path, number_format=number_format)).check(BINS).integer_bytes == expected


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
    h = header(write(tmp_path, 4 * BINS, "!INTERFILE :=", **changes))
    assert f"no '{keyword}' line" in str(need(h.why_not_opened()))


def test_a_missing_data_file_is_named(tmp_path: Path):
    why = need(header(write(tmp_path, size=None)).why_not_opened())
    assert "scan.s" in str(why) and "does not exist" in str(why)
    assert isinstance(why, UnreadableDataFileError) and why.short == "The data file scan.s is missing."


def test_a_data_file_that_cannot_be_read_is_named(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    h = header(write(tmp_path))

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "open", refuse)  # chmod does not stop an administrator, nor Windows
    why = need(h.why_not_opened())
    assert isinstance(why, UnreadableDataFileError) and why.short == "The data file scan.s cannot be read."
    assert "scan.s" in str(why) and "Permission denied" in str(why)


@pytest.mark.parametrize(
    "name",
    [
        pytest.param(
            "a\0b.s", marks=pytest.mark.skipif(sys.platform == "win32", reason="every zero byte is refused there")
        ),
        "n" * 300 + ".s",
    ],
)
def test_a_name_that_no_file_can_have_is_missing(tmp_path: Path, name: str):
    why = need(header(write(tmp_path, name_of_data_file=name)).why_not_opened())
    assert "does not exist" in str(why)


def test_a_folder_is_no_data_file(tmp_path: Path):
    (tmp_path / "scan.s").mkdir()
    why = need(header(write(tmp_path, size=None)).why_not_opened())
    assert isinstance(why, UnreadableDataFileError) and why.short == "The data file scan.s is not a file."


@pytest.mark.parametrize(
    ("name", "short"),
    [
        (None, "The header does not name a data file."),
        ("", "The header does not name a data file."),
        ("${PET_TEST_UNSET}", "The header does not name a data file."),
        ("folder", "The data file folder is not a file."),
    ],
)
def test_a_header_that_leads_to_a_folder_is_refused_before_stir_opens_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str | None, short: str
):
    """STIR opens a folder on Linux, and says "error reading data" for each slice."""
    monkeypatch.delenv("PET_TEST_UNSET", raising=False)
    (tmp_path / "folder").mkdir()
    gateway = FakeGateway()
    with pytest.raises(UnreadableDataFileError) as refused:
        open_stir_source(write(tmp_path, name_of_data_file=name), gateway=gateway)
    assert refused.value.short == short and gateway.opened == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no such files")
@pytest.mark.parametrize("keyword", ["name of data file", "name of data file[0]"])
@pytest.mark.parametrize("name", ["pipe", "/dev/zero", "pipe\0x", "/dev/zero\0"])
def test_a_pipe_or_device_is_refused_before_stir_opens_it(tmp_path: Path, keyword: str, name: str):
    """STIR waits for ever for the other end of a pipe, and the window with it."""
    if sys.platform != "win32":  # Pyrefly checks this file for Windows too
        os.mkfifo(tmp_path / "pipe")
    gateway = FakeGateway()
    changes: dict[str, Any] = {"name of data file": None, keyword: name}
    path = write(tmp_path, **changes)
    with pytest.raises(UnreadableDataFileError, match=r"names the data file .* is not a file") as refused:
        open_stir_source(path, gateway=gateway)
    assert (
        refused.value.short == f"The data file {Path(name.partition(chr(0))[0]).name} is not a file."
        and gateway.opened == []
    )


def test_a_data_file_name_that_is_too_long_is_still_named(tmp_path: Path):
    class Refusing(FakeGateway):
        def open(self, filename: str):
            raise OSError("STIR could not read it")

    with pytest.raises(UnreadableDataFileError, match="does not exist"):
        open_stir_source(write(tmp_path, name_of_data_file="n" * 300 + ".s"), gateway=Refusing())


def test_a_data_file_line_that_only_stir_understands_is_left_to_stir(tmp_path: Path):
    path = write(tmp_path, **{"name of data file": None, "name of data file[0]": "scan.s"})
    gateway = FakeGateway()
    open_stir_source(path, gateway=gateway)
    assert gateway.opened == [path]


def test_a_long_data_file_name_is_shortened_for_the_window(tmp_path: Path):
    name = "a" * 100 + "z.s"
    why = need(header(write(tmp_path, size=None, name_of_data_file=name)).why_not_opened())
    assert isinstance(why, UnreadableDataFileError) and name in str(why)
    assert "aaa…aaa" in why.short and "z.s is missing" in why.short and len(why.short) < 100


def test_what_this_reader_does_not_know_is_left_to_stir(tmp_path: Path):
    assert InterfileHeader.read(write(tmp_path, first="ECAT 7")) is None
    assert InterfileHeader.read(str(tmp_path / "gone.hs")) is None
    (tmp_path / "empty.hs").write_text("", "utf-8")
    assert InterfileHeader.read(str(tmp_path / "empty.hs")) is None


def test_environment_variables_are_filled_in(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PET_TEST_NAME", "scan")
    monkeypatch.delenv("PET_TEST_UNSET", raising=False)
    path = write(tmp_path, size=1, name_of_data_file="${PET_TEST_NAME}${PET_TEST_UNSET}.s")
    with pytest.raises(HeaderMismatchError, match="too short"):
        header(path).check(BINS)


def test_comments_and_continued_lines(tmp_path: Path):
    path = write(tmp_path)
    text = (
        Path(path)
        .read_text("utf-8")
        .replace("!END", "; number format := bit\nnumber \\\nformat := unsigned integer\n!END")
    )
    Path(path).write_text(text, "utf-8")
    assert header(path).values["number format"] == "unsigned integer"


def test_a_line_without_a_value_does_not_replace_an_earlier_one(tmp_path: Path):
    path = write(tmp_path)
    Path(path).write_text(Path(path).read_text("utf-8").replace("!END", "name of data file :=\n!END"), "utf-8")
    assert header(path).check(BINS) == HeaderReport()


def test_open_stir_source_checks_the_file(tmp_path: Path):
    gateway = FakeGateway()
    bins = gateway.source.info.total_bins
    path = write(tmp_path, size=4 * bins, number_format=None)
    source = open_stir_source(path, gateway=gateway)
    assert source.info.header == HeaderReport((HeaderGuess("number format", "unsigned integer"),), integer_bytes=4)
    with pytest.raises(HeaderMismatchError):
        open_stir_source(write(tmp_path, size=2 * bins), gateway=gateway)


@pytest.mark.parametrize("size", [2, 4])
@pytest.mark.parametrize(("byte_order", "code", "warned"), [("LITTLEENDIAN", "<", False), ("BIGENDIAN", ">", True)])
def test_integers_in_the_wrong_byte_order_give_a_warning_in_the_window(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, size: int, byte_order: str, code: str, warned: bool
):
    """All the way: the header's integer size must reach the check of the values, and that the view model."""
    counts = np.random.default_rng(0).poisson(5, (6, 4, 7)).astype(f"<i{size}")
    path = write(
        tmp_path,
        size=counts.nbytes,
        number_format="signed integer",
        number_of_bytes_per_pixel=str(size),
        imagedata_byte_order=byte_order,
    )
    as_read = ArraySource({0: counts.view(f"{code}i{size}")})  # what STIR makes of the file with this header
    vm = ViewerViewModel(lambda name: open_stir_source(name, gateway=FakeGateway(as_read)))
    assert vm.load(path)
    assert (vm.load_message is not None) == warned
    assert ("The values do not look like projection data" in caplog.text) == warned
    if warned:
        assert need(vm.load_message).text == "Data opened with warnings"
    else:
        assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


class RefusingGateway(FakeGateway):
    def open(self, filename: str):
        raise OSError("Unsupported file format? Aborting.")


def test_the_reason_is_named_only_when_stir_refuses_the_file(tmp_path: Path):
    path = write(tmp_path, size=None)
    with pytest.raises(HeaderMismatchError, match="does not exist"):
        open_stir_source(path, gateway=RefusingGateway())
    assert need(open_stir_source(path, gateway=FakeGateway()).info.header).size_difference is None
    with pytest.raises(OSError, match="Unsupported"):  # nothing wrong that this reader can see
        open_stir_source(write(tmp_path), gateway=RefusingGateway())
