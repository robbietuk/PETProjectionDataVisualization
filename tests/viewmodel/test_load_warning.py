# SPDX-License-Identifier: Apache-2.0
"""What the view model says about a header that does not match its data."""

import dataclasses

import numpy as np

from fakes import small_demo
from helpers import as_is
from pet_projection_data_visualization.model import HeaderGuess, HeaderReport
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import ViewerViewModel

GUESSES = (HeaderGuess("number format", "unsigned integer"), HeaderGuess("imagedata byte order", "BIGENDIAN", "small"))


def with_header(source: ArraySource, header: HeaderReport) -> ArraySource:
    source.info = dataclasses.replace(source.info, header=header)
    return source


def test_a_good_file_has_no_warning():
    vm = ViewerViewModel(as_is)
    assert vm.load(with_header(small_demo(), HeaderReport())) and vm.load_warning == ""
    assert vm.load(small_demo()) and vm.load_warning == ""
    assert "Data file:" not in vm.pane.info_text and "header" not in vm.status


def test_guessed_lines_are_listed_and_the_data_is_shown():
    vm = ViewerViewModel(as_is)
    assert vm.load(with_header(small_demo(), HeaderReport(GUESSES)))
    assert vm.loaded and vm.error is None
    assert "number format: missing, read as unsigned integer" in vm.load_warning
    assert "imagedata byte order: 'small' is not recognised, read as BIGENDIAN" in vm.load_warning
    assert "far too large" not in vm.load_warning


def test_impossible_values_warn():
    vm = ViewerViewModel(as_is)
    source = ArraySource({0: np.full((6, 4, 7), 1e-40, dtype=np.float32)})
    assert vm.load(with_header(source, HeaderReport())) and "far too large or too small" in vm.load_warning


def test_the_warning_is_dismissed_replaced_and_repeated():
    vm = ViewerViewModel(as_is)
    source = with_header(small_demo(), HeaderReport(GUESSES))
    vm.load(source)
    notes: list[frozenset[str]] = []
    vm.subscribe(lambda names: notes.append(frozenset(names)))
    vm.load(source)
    assert "load_warning" in notes[-1]  # the same file again: warned again
    vm.dismiss_load_warning()
    assert vm.load_warning == ""
    vm.load(source)
    vm.load(small_demo())
    assert vm.load_warning == ""


def test_a_much_longer_file_warns():
    vm = ViewerViewModel(as_is)
    assert vm.load(with_header(small_demo(), HeaderReport(size_difference=1.0, too_long=True)))
    assert "The data file is 2.0 times as long as the header says." in vm.load_warning


def test_a_small_size_difference_is_named_without_a_pop_up():
    vm = ViewerViewModel(as_is)
    vm.load(with_header(small_demo(), HeaderReport(size_difference=-0.028)))
    assert vm.load_warning == ""
    assert "Data file:   2.8% shorter than the header says" in vm.pane.info_text
    assert "2.8% shorter than the header says" in vm.status
    vm.load(with_header(small_demo(), HeaderReport(size_difference=1e-6)))
    assert "less than 0.1% longer" in vm.status
