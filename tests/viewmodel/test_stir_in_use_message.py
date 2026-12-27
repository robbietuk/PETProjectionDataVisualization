# SPDX-License-Identifier: Apache-2.0
"""What the view model says about the STIR that read the data."""

import dataclasses
import logging

import pytest

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import HeaderReport, StirInUse
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import ViewerViewModel

DETAIL = "It was read with another STIR than the one set to be used first."
CHOSEN = StirInUse("/opt/stir/python", (6, 5))
OTHER = StirInUse("/conda", (6, 4), ("could not import 'stir' from /mine:\n  broken build",))


def read_by(stir: StirInUse | None, header: HeaderReport | None = None) -> ArraySource:
    source = small_demo()
    source.info = dataclasses.replace(source.info, stir=stir, header=header)
    return source


def test_the_expected_stir_is_named_in_the_data_set_panel_only(caplog: pytest.LogCaptureFixture):
    vm = ViewerViewModel(as_is)
    assert vm.load(read_by(CHOSEN)) and vm.load_message is None and "STIR" not in vm.status
    assert "STIR:        6.5, from /opt/stir/python\n" in vm.pane.info_text and "not used" not in vm.pane.info_text
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize(
    ("stir", "line"),
    [
        (StirInUse("/conda", None), "STIR:        from /conda\n"),
        (StirInUse("", (6, 4)), "STIR:        6.4\n"),
        (StirInUse("", None), None),
        (None, None),
    ],
)
def test_what_is_not_known_is_left_out(stir: StirInUse | None, line: str | None):
    vm = ViewerViewModel(as_is)
    assert vm.load(read_by(stir)) and vm.load_message is None
    assert "STIR:" not in vm.pane.info_text if line is None else line in vm.pane.info_text


def test_another_stir_is_announced_once_and_named_for_every_file(caplog: pytest.LogCaptureFixture):
    vm = ViewerViewModel(as_is, log_path="/logs/viewer.log")
    assert vm.load(read_by(OTHER)) and vm.error is None
    message = need(vm.load_message)
    assert message.text == "Data opened with warnings" and message.detail == DETAIL and message.path
    assert "6.4, from /conda" in caplog.text and "broken build" in caplog.text
    caplog.clear()
    assert vm.load(read_by(OTHER)) and vm.load_message is None  # no pop-up at every file
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
    assert "another STIR" in vm.status
    assert "not used: could not import 'stir' from /mine: broken build\n" in vm.pane.info_text
    assert vm.load(read_by(dataclasses.replace(OTHER, not_used=("another reason",))))
    assert need(vm.load_message).detail == DETAIL


def test_a_numpy_file_in_between_does_not_repeat_the_message():
    vm = ViewerViewModel(as_is)
    vm.load(read_by(OTHER))
    vm.load(small_demo())
    assert vm.load_message is None and "another STIR" not in vm.status
    vm.load(read_by(OTHER))
    assert vm.load_message is None


def test_a_header_warning_is_kept_next_to_it():
    vm = ViewerViewModel(as_is)
    vm.load(read_by(OTHER, HeaderReport(size_difference=1.0)))
    size = "The data file is 2.0 times as long as the header says."
    assert need(vm.load_message).detail == f"{size} {DETAIL}"
    vm.load(read_by(OTHER, HeaderReport(size_difference=1.0)))
    assert need(vm.load_message).detail == size


def test_the_stir_status_names_the_stir_in_use_after_loading():
    answers = iter([(True, "STIR found in /mine; loaded when a file needs it"), (True, "STIR loaded from /conda")])
    vm = ViewerViewModel(as_is, stir_probe=lambda: next(answers))
    vm.load(small_demo())  # STIR did not read this
    assert "/mine" in vm.stir_status
    vm.load(read_by(OTHER))
    assert vm.stir_status == "STIR loaded from /conda"


def test_the_stir_status_is_right_after_a_file_that_does_not_open_too():
    def refuse(_path: object) -> ArraySource:
        raise OSError("STIR could not read it")

    answers = iter([(True, "STIR found in /mine; loaded when a file needs it"), (True, "STIR loaded from /conda")])
    vm = ViewerViewModel(refuse, stir_probe=lambda: next(answers))
    assert not vm.load("scan.hs") and vm.stir_status == "STIR loaded from /conda"
