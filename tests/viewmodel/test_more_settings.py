# SPDX-License-Identifier: Apache-2.0
"""The choices of the Settings window (#561), without Qt: the size of the cache, what a file opens with, the reversed
colour map, clearing the recent files and the defaults."""

import json

import numpy as np
import pytest

from fakes import small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import ProjDataset
from pet_projection_data_visualization.model.dataset import DEFAULT_CACHE_BYTES
from pet_projection_data_visualization.viewmodel import ImageType, PlayMode, ViewerViewModel

MIB = 1 << 20


def _viewer(stored: str = "", **kwargs) -> ViewerViewModel:
    vm = ViewerViewModel(lambda _path: small_demo(), **kwargs)
    vm.restore_settings_text(stored)
    return vm


def _dataset(vm: ViewerViewModel) -> ProjDataset:
    return need(vm.pane._dataset)


def test_a_new_cache_size_applies_to_the_open_file_and_the_next_one():
    vm = _viewer()
    vm.load("/d/a.hs")
    for tof in range(*need(vm.pane.tof_range)):
        vm.pane.set_value("tof", tof)
    dataset = _dataset(vm)
    before, shown = dataset.cached_bytes, need(vm.pane.image).data.copy()
    vm.set_cache_bytes(0)
    assert dataset.cache_bytes == 0 and dataset.cached_bytes < before
    np.testing.assert_array_equal(need(vm.pane.image).data, shown)
    vm.pane.step_active(1)  # still reads
    assert vm.error is None
    vm.load("/d/b.hs")
    assert _dataset(vm).cache_bytes == 0
    vm.set_cache_bytes(None)
    assert _dataset(vm).cache_bytes is None
    with pytest.raises(ValueError, match="cache_bytes"):
        vm.set_cache_bytes(-1)
    assert vm.cache_bytes is None


@pytest.mark.parametrize("size", [0, 512 * MIB, None])
def test_the_cache_size_is_remembered(size: int | None):
    vm = _viewer()
    vm.set_cache_bytes(size)
    assert _viewer(vm.settings_text_to_save("")).cache_bytes == size


def test_a_size_never_chosen_is_not_stored_so_a_later_default_reaches_the_user():
    assert "cache_bytes" not in json.loads(_viewer().settings_text_to_save(""))


def test_the_defaults_drop_the_stored_size_so_a_later_default_reaches_the_user():
    chosen = _viewer()
    chosen.set_cache_bytes(512 * MIB)
    stored = chosen.settings_text_to_save("")
    vm = _viewer(stored)
    vm.restore_defaults()
    assert vm.cache_bytes == DEFAULT_CACHE_BYTES
    assert "cache_bytes" not in json.loads(vm.settings_text_to_save(stored))


def test_a_negative_size_is_refused_before_a_file_is_open():
    vm = _viewer()
    with pytest.raises(ValueError, match="cache_bytes"):
        vm.set_cache_bytes(-1)
    assert vm.cache_bytes == DEFAULT_CACHE_BYTES
    assert "cache_bytes" not in json.loads(vm.settings_text_to_save(""))


def test_a_size_given_at_the_start_wins_and_is_not_stored():
    chosen = _viewer()
    chosen.set_cache_bytes(512 * MIB)
    stored = chosen.settings_text_to_save("")
    vm = _viewer(stored, cache_bytes=300 * MIB, cache_bytes_given=True)
    assert vm.cache_bytes == 300 * MIB
    assert "300 MiB" in vm.cache_options.labels  # the list can show it
    assert _viewer(vm.settings_text_to_save(stored, all_choices=True)).cache_bytes == 512 * MIB
    vm.set_cache_bytes(256 * MIB)  # chosen now: this one is stored
    assert _viewer(vm.settings_text_to_save(stored)).cache_bytes == 256 * MIB


@pytest.mark.parametrize("bad", ["big", -1, True, 1.5, [1]])
def test_a_damaged_cache_size_is_skipped(bad: object):
    assert _viewer(json.dumps({"cache_bytes": bad})).cache_bytes == DEFAULT_CACHE_BYTES


def test_another_viewers_cache_size_stays_unless_it_was_chosen_here_too():
    first, last = _viewer(), _viewer()
    first.set_cache_bytes(512 * MIB)
    stored = last.settings_text_to_save(first.settings_text_to_save(""))
    assert _viewer(stored).cache_bytes == 512 * MIB
    last.set_cache_bytes(None)
    assert _viewer(last.settings_text_to_save(stored)).cache_bytes is None


def test_cache_sizes_as_text():
    options = _viewer(cache_bytes=0).cache_options
    assert options.labels[:2] == ("Only what is on screen", "256 MiB") and options.labels[-1] == "No limit"
    assert options.label_of(DEFAULT_CACHE_BYTES) == "1 GiB (default)"


@pytest.mark.parametrize("kind", list(ImageType))
def test_a_file_opens_with_the_chosen_image(kind: ImageType):
    vm = _viewer()
    vm.load("/d/a.hs")
    vm.pane.set_first_image(kind)
    assert vm.pane.slice_mode is ImageType.SINOGRAM  # the open one stays
    later = _viewer(vm.settings_text_to_save(""))
    later.load("/d/a.hs")
    assert later.pane.slice_mode is kind and later.error is None


def test_reopened_data_keeps_its_own_image():
    vm = _viewer()
    vm.load("/d/a.hs")
    vm.pane.set_first_image(ImageType.VIEWGRAM)
    position = vm.pane.position()  # a sinogram
    vm.load("/d/a.hs")
    assert vm.pane.slice_mode is ImageType.VIEWGRAM
    assert vm.pane.restore_position(position) and vm.pane.slice_mode is ImageType.SINOGRAM


def test_reversed_colours_are_remembered_and_named():
    vm = _viewer()
    vm.pane.set_reverse_colours(True)
    again = _viewer(vm.settings_text_to_save(""))
    assert again.pane.reverse_colours and "viridis, reversed" in again.display_summary


def test_cleared_recent_files_do_not_come_back():
    vm = _viewer()
    vm.load("/d/a.hs")
    stored = vm.settings_text_to_save("")
    vm.load("/d/b.hs")
    vm.clear_recent_files()
    assert vm.recent_files == ()
    vm.load("/d/c.hs")
    saved = _viewer(vm.settings_text_to_save(stored)).recent_files
    assert len(saved) == 1 and saved[0].endswith("c.hs")


def test_the_defaults_replace_every_choice_but_not_the_files_or_the_place():
    vm = _viewer()
    vm.load("/d/a.hs")
    vm.pane.step_active(1)
    place = vm.pane.position()
    vm.pane.set_colormap("magma")
    vm.pane.set_reverse_colours(True)
    vm.pane.set_log_display(True)
    vm.pane.set_play_mode(PlayMode.BOUNCE)
    vm.pane.set_first_image(ImageType.TANGENTIAL)
    vm.pane.set_show_line_profile(False)
    vm.set_reopen_at_start(False)
    vm.set_cache_bytes(0)
    vm.updates.set_check_at_start(False)
    stored = vm.settings_text_to_save("")
    vm.restore_defaults()
    fresh = ViewerViewModel(as_is)
    assert vm.pane.settings() == fresh.pane.settings() and vm.reopen_at_start and vm.updates.check_at_start
    assert vm.cache_bytes == DEFAULT_CACHE_BYTES and len(vm.recent_files) == 1 and vm.pane.position() == place
    again = _viewer(vm.settings_text_to_save(stored))
    assert again.pane.settings() == fresh.pane.settings() and again.cache_bytes == DEFAULT_CACHE_BYTES
