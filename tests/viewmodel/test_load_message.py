# SPDX-License-Identifier: Apache-2.0
"""What the view model says about a header that does not match its data: a short message, and the rest in the log."""

import dataclasses
import logging
from pathlib import Path

import numpy as np
import pytest

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import (
    CompressedDataError,
    HeaderGuess,
    HeaderMismatchError,
    HeaderReport,
    PathTooLongError,
    TofTooLargeError,
    UnreadableDataFileError,
)
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import LoadMessage, ViewerViewModel

GUESSES = (HeaderGuess("number format", "unsigned integer"), HeaderGuess("imagedata byte order", "BIGENDIAN", "small"))


def with_header(source: ArraySource, header: HeaderReport) -> ArraySource:
    source.info = dataclasses.replace(source.info, header=header)
    return source


def vm_opening(source: ArraySource) -> ViewerViewModel:
    return ViewerViewModel(lambda _path: source, log_path="/logs/viewer.log")


def test_a_good_file_has_no_message(caplog: pytest.LogCaptureFixture):
    vm = ViewerViewModel(as_is)
    assert vm.load(with_header(small_demo(), HeaderReport())) and vm.load_message is None
    assert vm.load(small_demo()) and vm.load_message is None
    assert "Data file:" not in vm.pane.info_text and "header" not in vm.status
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


def test_guessed_lines_open_with_a_short_message_and_are_explained_in_the_log(caplog: pytest.LogCaptureFixture):
    vm = vm_opening(with_header(small_demo(), HeaderReport(GUESSES)))
    assert vm.load("scan.hs") and vm.loaded and vm.error is None
    path = str(Path("scan.hs").absolute())
    text = "Data opened with warnings"
    assert vm.load_message == LoadMessage(text, path, "/logs/viewer.log")
    assert path in caplog.text
    assert "'number format' is missing: STIR read the data as unsigned integer" in caplog.text
    assert "'imagedata byte order' has the value 'small'" in caplog.text


def test_a_refused_file_says_error_loading_data_and_why_in_the_log(caplog: pytest.LogCaptureFixture):
    def refuse(_path: object) -> ArraySource:
        raise HeaderMismatchError("4,000 bytes and the file has 10")

    vm = ViewerViewModel(refuse, log_path="/logs/viewer.log")
    assert not vm.load("scan.hs")
    message = need(vm.load_message)
    assert message.text == "Error loading data" and message.path == str(Path("scan.hs").absolute())
    assert vm.error == "Could not load scan.hs. The log says why." and "4,000 bytes" in caplog.text
    vm = ViewerViewModel(refuse)  # without a log file the reason stays on screen
    vm.load("scan.hs")
    assert "4,000 bytes" in need(vm.error)


@pytest.mark.parametrize("log_path", ["/logs/viewer.log", ""])
def test_compressed_data_is_named_on_screen_and_explained_in_the_log(caplog: pytest.LogCaptureFixture, log_path: str):
    def refuse(_path: object) -> ArraySource:
        raise CompressedDataError("uncompress it with the scanner's software")

    vm = ViewerViewModel(refuse, log_path=log_path)
    assert not vm.load("scan.hs") and not vm.loaded
    path = str(Path("scan.hs").absolute())
    assert vm.load_message == LoadMessage("Error loading data", path, log_path, "The data is compressed.")
    why = "The data is compressed." if log_path else "uncompress it with the scanner's software"
    assert vm.error == f"Could not load scan.hs. {why}"  # without a log the explanation has to be on screen
    assert "scanner's software" in caplog.text


@pytest.mark.parametrize("log_path", ["/logs/viewer.log", ""])
def test_too_large_tof_data_is_named_on_screen_and_explained_in_the_log(
    caplog: pytest.LogCaptureFixture, log_path: str
):
    def refuse(_path: object) -> ArraySource:
        raise TofTooLargeError("STIR 6.5 reads the wrong values")

    vm = ViewerViewModel(refuse, log_path=log_path)
    assert not vm.load("scan.hs") and not vm.loaded
    path = str(Path("scan.hs").absolute())
    short = "The TOF data is too large for this version of STIR."
    assert vm.load_message == LoadMessage("Error loading data", path, log_path, short)
    assert vm.error == f"Could not load scan.hs. {short if log_path else 'STIR 6.5 reads the wrong values'}"
    assert "STIR 6.5 reads the wrong values" in caplog.text


@pytest.mark.parametrize("log_path", ["/logs/viewer.log", ""])
def test_a_too_long_path_is_named_on_screen_and_explained_in_the_log(caplog: pytest.LogCaptureFixture, log_path: str):
    def refuse(_path: object) -> ArraySource:
        raise PathTooLongError("move the files")

    vm = ViewerViewModel(refuse, log_path=log_path)
    assert not vm.load("scan.hs") and not vm.loaded
    short = "The path of the data file is too long for STIR."
    assert need(vm.load_message).detail == short
    assert vm.error == f"Could not load scan.hs. {short if log_path else 'move the files'}"
    assert "move the files" in caplog.text


@pytest.mark.parametrize(
    ("report", "short", "explanation"),
    [
        (
            HeaderReport(skipped_offset=3200),
            "The values are wrong: STIR skipped the data offset in the header.",
            "written as 'data offset in bytes[1] := 3200'",
        ),
        (
            HeaderReport(scaling_factors=(1.0, 0.5)),
            "Some values are wrong: STIR used one scaling factor for all of the data.",
            "such as 1 and 0.5.",
        ),
    ],
)
def test_wrong_values_open_with_a_pop_up_that_says_so(
    caplog: pytest.LogCaptureFixture, report: HeaderReport, short: str, explanation: str
):
    vm = vm_opening(with_header(small_demo(), report))
    assert vm.load("scan.hs") and vm.loaded and vm.error is None
    path = str(Path("scan.hs").absolute())
    assert vm.load_message == LoadMessage("Data opened with warnings", path, "/logs/viewer.log", short)
    assert vm.status.endswith("(values are wrong)")  # still there when the pop-up is closed
    assert f"Warning:     {short}" in vm.pane.info_text
    assert "may be shown wrongly" in caplog.text and explanation in caplog.text


def test_the_pop_up_names_wrong_values_before_the_size():
    vm = vm_opening(with_header(small_demo(), HeaderReport(size_difference=1.0, skipped_offset=32)))
    assert vm.load("scan.hs")
    detail = need(vm.load_message).detail
    assert detail.startswith("The values are wrong") and detail.endswith("2.0 times as long as the header says.")


def test_the_first_of_several_data_sets_is_named_without_a_pop_up(caplog: pytest.LogCaptureFixture):
    vm = vm_opening(with_header(small_demo(), HeaderReport(size_difference=None, data_sets=3)))
    assert vm.load("scan.hs") and vm.load_message is None
    assert vm.status.endswith("(data set 1 of 3)")
    assert "Data set:    1 of 3  (only the first is read)" in vm.pane.info_text
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    vm = vm_opening(with_header(small_demo(), HeaderReport()))
    assert vm.load("scan.hs") and "data set" not in (vm.status + vm.pane.info_text).lower()
    assert "wrong" not in vm.status and "Warning:" not in vm.pane.info_text


@pytest.mark.parametrize("log_path", ["/logs/viewer.log", ""])
def test_a_missing_data_file_is_named_on_screen(caplog: pytest.LogCaptureFixture, log_path: str):
    def refuse(_path: object) -> ArraySource:
        raise UnreadableDataFileError("the header names '/data/scan.s'", "The data file scan.s is missing.")

    vm = ViewerViewModel(refuse, log_path=log_path)
    assert not vm.load("scan.hs") and not vm.loaded
    assert need(vm.load_message).detail == "The data file scan.s is missing."
    why = "The data file scan.s is missing." if log_path else "the header names '/data/scan.s'"
    assert vm.error == f"Could not load scan.hs. {why}"
    assert "'/data/scan.s'" in caplog.text


@pytest.mark.parametrize(("count", "said"), [(1, "a warning"), (7, "7 warnings")])
def test_warnings_from_stir_are_shown_without_a_pop_up(caplog: pytest.LogCaptureFixture, count: int, said: str):
    source = small_demo()
    warnings = tuple(f"unrecognized keyword: k{n}" for n in range(count))
    source.info = dataclasses.replace(source.info, warnings=warnings)
    vm = vm_opening(source)
    assert vm.load("scan.hs") and vm.error is None and vm.load_message is None
    assert f"(STIR gave {said}, listed in the data set information)" in vm.status
    assert "STIR's warnings:\n- unrecognized keyword: k0\n" in vm.pane.info_text
    assert ("and 2 more, in the log" in vm.pane.info_text) == (count == 7) and "k5" not in vm.pane.info_text
    assert all(warning in caplog.text for warning in warnings)


def test_each_warning_from_stir_is_one_line_that_the_view_can_wrap():
    source = small_demo()
    warning = "Interfile warning: 'inner ring diameter (cm)' (99) is expected to be 81.02000122070314."
    source.info = dataclasses.replace(source.info, warnings=(warning, "two\nlines\n", " "))
    vm = vm_opening(source)
    assert vm.load("scan.hs")
    shown = need(vm.pane.info_text.partition("STIR's warnings:\n")[2].partition("\n\n")[0])
    assert shown.split("\n") == ["- " + warning.removeprefix("Interfile warning: "), "- two lines"]
    assert vm.pane.info_warnings == tuple(shown.split("\n"))
    source.info = small_demo().info
    assert vm.load("scan.hs") and vm.pane.info_warnings == ()


def test_a_refused_object_is_named_by_its_type():
    class ProjDataFromStream:
        pass

    def refuse(_obj: object) -> ArraySource:
        raise TofTooLargeError("too large")

    vm = ViewerViewModel(refuse)
    assert not vm.load(ProjDataFromStream())
    assert need(vm.load_message).path == "ProjDataFromStream"
    assert vm.error == "Could not load ProjDataFromStream. too large"


def test_impossible_values_warn(caplog: pytest.LogCaptureFixture):
    source = ArraySource({0: np.full((6, 4, 7), 1e-40, dtype=np.float32)})
    vm = vm_opening(with_header(source, HeaderReport()))
    assert vm.load("scan.hs") and vm.load_message is not None
    assert "do not look like projection data" in caplog.text


def test_a_much_longer_file_warns(caplog: pytest.LogCaptureFixture):
    vm = vm_opening(with_header(small_demo(), HeaderReport(size_difference=1.0)))
    assert vm.load("scan.hs") and vm.load_message is not None
    assert "2.0 times as long as the header says" in caplog.text


def test_the_message_is_dismissed_replaced_and_repeated():
    vm = ViewerViewModel(as_is)
    source = with_header(small_demo(), HeaderReport(GUESSES))
    vm.load(source)
    notes: list[frozenset[str]] = []
    vm.subscribe(lambda names: notes.append(frozenset(names)))
    vm.load(source)
    assert "load_message" in notes[-1]  # the same file again: shown again
    vm.dismiss_load_message()
    assert vm.load_message is None
    vm.load(source)
    vm.load(small_demo())
    assert vm.load_message is None


def test_any_size_difference_shows_the_message(caplog: pytest.LogCaptureFixture):
    vm = ViewerViewModel(as_is)
    vm.load(with_header(small_demo(), HeaderReport(size_difference=-0.028)))
    message = need(vm.load_message)
    assert message.detail == "The data file is 2.8% shorter than the header says." and "2.8% shorter" in caplog.text
    assert "Data file:   2.8% shorter than the header says" in vm.pane.info_text
    assert "2.8% shorter than the header says" in vm.status
    vm.load(with_header(small_demo(), HeaderReport(size_difference=None)))
    assert "size not checked against the header" in vm.pane.info_text and "header" not in vm.status
    assert vm.load_message is None  # not known to be wrong
    vm.load(with_header(small_demo(), HeaderReport(size_difference=1e-6)))
    assert vm.load_message is not None
    assert "less than 0.1% longer" in vm.status
