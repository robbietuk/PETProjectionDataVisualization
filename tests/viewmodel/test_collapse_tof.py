# SPDX-License-Identifier: Apache-2.0
"""*Collapse TOF* (#493): TOF data shown as if it were non-TOF, and back again."""

import numpy as np
import pytest

from fakes import CountingSource, non_tof_source, small_demo
from helpers import as_is, lock_global_range, need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.viewmodel import ImageType, ProjectionPaneViewModel, TofDisplay, ViewerViewModel


class SumFails:
    """A source with one TOF bin that cannot be read: the other bins can be shown, the sum cannot."""

    def __init__(self, bad_bin: int):
        self._inner = small_demo()
        self.info = self._inner.info
        self._bad_bin: int | None = bad_bin

    def repair(self):
        self._bad_bin = None

    def get_segment(self, segment, tof_bin):
        if tof_bin == self._bad_bin:
            raise OSError("unreadable")
        return self._inner.get_segment(segment, tof_bin)


def _pane(source=None):
    errors: list[str] = []
    pane = ProjectionPaneViewModel(on_error=errors.append)
    pane.show_dataset(ProjDataset(source or small_demo()))
    return pane, errors


def _row_names(pane: ProjectionPaneViewModel):
    return [row.name for row in pane.axis_rows]


def _point_at_image(pane: ProjectionPaneViewModel):
    im = need(pane.image)
    pane.hover_at(im.x0 + im.width / 2, im.y0 + im.height / 2)


@pytest.mark.parametrize("image_type", list(ImageType))
def test_every_image_type_shows_the_sum_without_anything_of_tof(image_type):
    pane, errors = _pane()
    pane.set_slice_mode(image_type)
    pane.set_tof_mode(TofDisplay.SUM)
    total = need(pane.image).data
    pane.set_tof_mode(TofDisplay.BIN)
    pane.set_show_tof_overlay(True)
    _point_at_image(pane)
    assert pane.tof_profile is not None and need(pane.line_profile).overlay

    pane.set_collapse_tof(True)
    np.testing.assert_array_equal(need(pane.image).data, total)
    assert "tof" not in _row_names(pane) and not pane.tof_shown and not pane.tof_plot_shown
    assert pane.tof_profile is None and need(pane.line_profile).overlay == ()
    assert "TOF sum" in pane.context  # still says what the image is
    assert errors == []


@pytest.mark.parametrize("before", list(TofDisplay))
def test_switching_it_off_goes_back_to_what_was_shown(before):
    pane, _ = _pane()
    pane.set_value("tof", 1)
    pane.set_tof_mode(before)
    _point_at_image(pane)
    image, profile = need(pane.image).data, need(pane.tof_profile)
    pane.set_collapse_tof(True)
    assert pane.tof_profile is None
    pane.set_collapse_tof(True)  # again: must not forget what was shown
    pane.set_collapse_tof(False)
    assert pane.tof_mode is before and pane.dimension("tof").value == 1
    np.testing.assert_array_equal(need(pane.image).data, image)
    assert pane.tof_profile == profile


def test_hovering_reads_nothing_for_the_hidden_plots():
    source = CountingSource(small_demo())
    pane, _ = _pane(source)
    pane.set_show_tof_overlay(True)
    pane.set_collapse_tof(True)
    pane.step_active(1)
    pane.step_active(-1)  # the whole segment is read now
    reads = source.reads
    _point_at_image(pane)
    assert pane.readout and source.reads == reads


def test_playback_leaves_the_tof_bins_for_the_fixed_axis():
    pane, _ = _pane()
    pane.toggle_play()
    assert pane.play_axis == "tof"
    pane.set_collapse_tof(True)
    assert not pane.playing and pane.play_target == "axial" and pane.play_noun == "axial position"
    pane.toggle_play()
    assert pane.play_axis == "axial"


def test_the_choice_holds_for_the_next_data_and_waits_through_non_tof_data():
    pane, _ = _pane(non_tof_source())
    pane.toggle_collapse_tof()  # its switch is not on screen
    assert not pane.collapse_tof
    pane.set_collapse_tof(True)
    assert pane.tof_mode is TofDisplay.BIN and need(pane.image).title.endswith("axial 1")
    pane.show_dataset(ProjDataset(small_demo()))
    assert pane.collapse_tof and pane.tof_mode is TofDisplay.SUM and "tof" not in _row_names(pane)
    pane.set_collapse_tof(False)
    assert pane.tof_mode is TofDisplay.BIN and "tof" in _row_names(pane)


def test_the_mode_of_the_last_data_set_does_not_come_back_with_the_next():
    pane, _ = _pane()
    pane.set_tof_mode(TofDisplay.MAX)
    pane.set_collapse_tof(True)
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_collapse_tof(False)
    assert pane.tof_mode is TofDisplay.BIN


def test_choosing_a_tof_mode_shows_tof_again():
    pane, _ = _pane()
    pane.set_collapse_tof(True)
    pane.set_tof_mode(TofDisplay.MEAN)
    assert not pane.collapse_tof and pane.tof_mode is TofDisplay.MEAN and "tof" in _row_names(pane)


def test_the_global_range_covers_the_sums():
    pane, _ = _pane()
    pane.set_collapse_tof(True)
    lock_global_range(pane)
    source = small_demo()
    sums = [sum(source.get_segment(s, k) for k in source.info.tof_bins) for s in source.info.segments]
    assert need(pane.levels)[1] == pytest.approx(max(float(np.max(s)) for s in sums), rel=1e-5)


def test_a_sum_that_cannot_be_read_changes_nothing():
    pane, errors = _pane(SumFails(bad_bin=0))
    pane.toggle_play()
    image = pane.image
    announced: list[str] = []
    pane.subscribe(announced.extend)
    pane.set_collapse_tof(True)
    assert len(errors) == 1 and "unreadable" in errors[0]
    assert not pane.collapse_tof and pane.image is image and pane.tof_mode is TofDisplay.BIN
    assert "tof" in _row_names(pane) and pane.can_play and pane.play_noun == "TOF bin"
    assert "collapse_tof" in announced  # the switch goes back


def test_a_file_whose_sum_cannot_be_read_still_opens_on_one_bin():
    vm = ViewerViewModel(as_is)
    vm.pane.set_collapse_tof(True)  # from an earlier session: before data is loaded there is no switch to undo it
    assert vm.load(SumFails(bad_bin=0))
    pane = vm.pane
    assert vm.loaded and pane.tof_mode is TofDisplay.BIN and not pane.collapse_tof and "tof" in _row_names(pane)
    assert "TOF is not collapsed" in need(vm.error) and "unreadable" in need(vm.error)


def test_a_file_with_nothing_to_show_leaves_the_choice_and_the_picture():
    pane, _ = _pane()
    pane.set_collapse_tof(True)
    image = pane.image
    with pytest.raises(OSError, match="unreadable"):
        pane.show_dataset(ProjDataset(SumFails(bad_bin=need(pane._selection).tof)))  # the bin shown first
    assert pane.collapse_tof and pane.image is image


def test_the_settings_summary_says_why_the_tof_profile_is_hidden():
    vm = ViewerViewModel(as_is)
    vm.load(small_demo())
    vm.pane.set_collapse_tof(True)
    assert "TOF profile: hidden, TOF is collapsed" in vm.settings_summary
    vm.load(non_tof_source())
    assert "TOF profile: shown" in vm.settings_summary


def test_the_message_about_the_sum_goes_once_tof_is_collapsed():
    vm = ViewerViewModel(as_is)
    vm.pane.set_collapse_tof(True)
    source = SumFails(bad_bin=0)
    vm.load(source)
    assert "TOF is not collapsed" in need(vm.error)
    source.repair()
    vm.pane.toggle_collapse_tof()
    assert vm.pane.collapse_tof and vm.error is None
