# SPDX-License-Identifier: Apache-2.0
"""The projection data pane's view model on its own: no window view model, no Qt (#36, phase 1)."""

import dataclasses
import inspect
from collections.abc import Iterator, Mapping

import numpy as np
import pytest

from fakes import non_tof_source, small_demo
from helpers import as_is, lock_global_range, need
from pet_projection_data_visualization.model import DIMENSIONS, ProjDataset, SliceMode, TofMode
from pet_projection_data_visualization.viewmodel import (
    TOOLBAR_DIMENSIONS,
    DisplayImage,
    ImageType,
    LevelMode,
    ProjectionPaneViewModel,
    TofDisplay,
    ViewerViewModel,
)


class Broken:
    """A source whose slices cannot be read."""

    def __init__(self, inner):
        self.info = inner.info

    def get_segment(self, segment, tof_bin):
        raise OSError("unreadable")


def make_pane():
    status, errors = [], []
    pane = ProjectionPaneViewModel(on_status=status.append, on_error=errors.append)
    return pane, status, errors


def test_a_pane_works_without_a_window():
    pane, _, errors = make_pane()
    assert pane.image is None and pane._dataset is None and pane.title == ""
    was_locked = pane.show_dataset(ProjDataset(small_demo()))
    assert was_locked is False and errors == []
    assert pane.image is not None and pane.levels is not None and "demo" in pane.title
    assert pane.tof_available and pane.tof_range == (0, 4)
    pane.set_slice_mode(ImageType.VIEWGRAM)
    assert pane.slice_mode is ImageType.VIEWGRAM


def test_default_callbacks_do_nothing():
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_manual_levels(2.0, 1.0)  # rejected: a status message nobody listens to
    pane.set_level_mode(LevelMode.LOCKED)
    assert pane.level_mode is LevelMode.LOCKED


def test_status_and_errors_go_to_the_callbacks():
    pane, status, errors = make_pane()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_level_mode(LevelMode.LOCKED)
    assert status and status[-1].startswith("Colour levels locked")
    pane.set_manual_levels(2.0, 1.0)
    assert status[-1].startswith("Ignored level range")
    pane.hover_at(0.0, 3.0)
    assert errors == []


def test_show_dataset_returns_whether_a_lock_was_dropped():
    pane, _, _ = make_pane()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_level_mode(LevelMode.LOCKED)
    assert pane.show_dataset(ProjDataset(non_tof_source())) is True
    assert pane.level_mode is LevelMode.ADAPTIVE and not pane.tof_available and pane.tof_range is None
    assert pane.show_dataset(ProjDataset(small_demo())) is False


def test_show_dataset_that_cannot_be_read_raises_and_changes_nothing():
    pane, _, _ = make_pane()
    pane.show_dataset(ProjDataset(small_demo()))
    before = (pane.image, pane._selection, pane.title, pane.levels)
    notes = []
    pane.subscribe(notes.append)
    with pytest.raises(OSError, match="unreadable"):
        pane.show_dataset(ProjDataset(Broken(non_tof_source())))
    assert (pane.image, pane._selection, pane.title, pane.levels) == before and notes == []


def test_the_window_view_model_owns_one_pane_and_relays_its_messages():
    vm = ViewerViewModel(as_is)
    assert isinstance(vm.pane, ProjectionPaneViewModel)
    assert vm.load(small_demo())
    vm.pane.set_level_mode(LevelMode.LOCKED)
    assert vm.status.startswith("Colour levels locked")
    lock_global_range(vm.pane)
    need(vm.pane._dataset).global_range = lambda sel: (_ for _ in ()).throw(OSError("disk"))
    lock_global_range(vm.pane)
    assert vm.error and "disk" in vm.error and vm.status == vm.error


def test_window_state_is_separate_from_the_pane():
    vm = ViewerViewModel(as_is)
    vm.load(small_demo())
    assert vm.source_label == vm.pane.title and vm.loaded
    # guardlint: ignore[attributes/no-dynamic-access] the test is that these attributes do not exist
    assert not hasattr(vm, "levels") and not hasattr(vm.pane, "load")


def test_every_dimension_of_the_model_has_a_place_in_the_toolbar():
    assert TOOLBAR_DIMENSIONS == DIMENSIONS


@pytest.mark.parametrize(("shown", "model"), [(ImageType, SliceMode), (TofDisplay, TofMode)])
def test_the_views_choices_stand_for_the_models(shown, model):
    assert [choice.name for choice in shown] == [mode.name for mode in model]


def test_choices_reach_the_model_and_come_back_as_the_views_own():
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(small_demo()))
    for image_type in ImageType:
        for tof in TofDisplay:
            pane.set_slice_mode(image_type)
            pane.set_tof_mode(tof)
            selection = need(pane._selection)
            assert (selection.slice_mode, selection.tof_mode) == (SliceMode[image_type.name], TofMode[tof.name])
            assert pane.slice_mode is image_type and pane.tof_mode is tof


@pytest.mark.parametrize("log_display", [False, True])
@pytest.mark.parametrize("image_type", list(ImageType))
def test_the_view_cannot_write_into_the_data_set(image_type: ImageType, log_display: bool):
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_slice_mode(image_type)
    pane.set_log_display(log_display)
    data = need(pane.image).data
    with pytest.raises(ValueError, match="read-only"):
        data[0, 0] = 0


def _arrays(value: object, where: str) -> Iterator[tuple[str, np.ndarray]]:
    """Every array that can be reached from ``value``, with the way to it."""
    if isinstance(value, np.ndarray):
        yield where, value
    elif dataclasses.is_dataclass(value) and not isinstance(value, type):
        fields = {field.name for field in dataclasses.fields(value)}
        for name, one in inspect.getmembers(value):
            if name in fields:
                yield from _arrays(one, f"{where}.{name}")
    elif isinstance(value, Mapping):
        for key, one in value.items():
            yield from _arrays(one, f"{where}[{key!r}]")
    elif isinstance(value, (tuple, list, set, frozenset)):
        for index, one in enumerate(value):
            yield from _arrays(one, f"{where}[{index}]")


@pytest.mark.parametrize("segment", [0, 1])
@pytest.mark.parametrize("image_type", list(ImageType))
def test_the_view_can_change_no_array_that_it_is_given(image_type: ImageType, segment: int):
    """Also not one of a property that is added later, or deep inside the shapes of the 3D view."""
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(small_demo()))
    pane.set_slice_mode(image_type)
    pane.set_value("segment", segment)
    pane.hover_at(3.0, 2.0)
    shown = {name: value for name, value in inspect.getmembers(pane) if not name.startswith("_")}
    arrays = [found for name, value in shown.items() for found in _arrays(value, name)]
    assert {"image.data", "scanner_scene.lit", "scanner_scene.lines[0].points", "scanner_boxes.inner"} <= {
        where for where, _ in arrays
    }
    assert [where for where, array in arrays if array.flags.writeable] == []


def test_an_image_knows_its_far_edges_and_where_a_point_lies_on_it():
    image = DisplayImage(np.zeros((4, 10), np.float32), -0.5, 1.5, 10.0, 4.0, "view", "tangential", "")
    assert (image.x1, image.y1) == (9.5, 5.5)
    assert image.part_at(-0.5, 1.5) == (0.0, 0.0)
    assert image.part_at(4.5, 4.5) == (0.5, 0.75)


@pytest.mark.parametrize(("fps", "ms"), [(1, 1000), (3, 333), (30, 33)])
def test_a_frame_of_the_playback_lasts_as_long_as_its_speed_says(fps, ms):
    pane = ProjectionPaneViewModel()
    pane.set_fps(fps)
    assert pane.frame_ms == ms
