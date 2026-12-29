# SPDX-License-Identifier: Apache-2.0
"""The 3D scanner view in the pane's view model: when its shapes are built, and what happens without a geometry."""

import dataclasses

import numpy as np
import pytest

from fakes import non_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.model import (
    GeometryNote,
    ProjDataset,
)
from pet_projection_data_visualization.viewmodel import (
    ImageType,
    ProjectionPaneViewModel,
    Role,
    TofDisplay,
    pane_viewmodel,
    scanner_card,
    scanner_scene,
)
from pet_projection_data_visualization.viewmodel.formatting import describe_geometry_note

MISSING = describe_geometry_note(GeometryNote.MISSING)
UNREADABLE = describe_geometry_note(GeometryNote.UNREADABLE)
NOT_CYLINDRICAL = describe_geometry_note(GeometryNote.NOT_CYLINDRICAL)


def pane_with(source, vm=None):
    vm = vm or ProjectionPaneViewModel()
    vm.show_dataset(ProjDataset(source))
    return vm


def demo_with(**info):
    source = small_demo()
    source.info = dataclasses.replace(source.info, **info)
    return source


@pytest.fixture
def vm():
    return pane_with(small_demo())


def markers(vm):
    return [line.points for line in vm.scanner_scene.lines if line.role is Role.MARKER]


def ends(vm, **lor):
    return vm._dataset.info.geometry.lor_ends(**lor)


def test_scene_follows_the_slice_and_the_cursor(vm):
    assert not markers(vm)
    before = vm.scanner_scene
    vm.step("axial", 1)
    assert vm.scanner_scene is not before and vm.scanner_scene.fills[0][0, 2] != before.fills[0][0, 2]
    vm.hover_at(2, 4)  # tangential 2, view 4
    sel = vm._selection
    np.testing.assert_array_equal(markers(vm), [ends(vm, segment=0, view=4, axial=sel.axial, tangential=2)])
    vm.set_slice_mode(ImageType.VIEWGRAM)
    assert vm.scanner_scene.panel is not None


def test_frozen_lor_stays_in_the_scene_when_the_slice_changes(vm):
    vm.click_at(2, 4)
    frozen = markers(vm)
    vm.step("axial", 1)
    vm.step("segment", 1)
    vm.set_slice_mode(ImageType.TANGENTIAL)
    np.testing.assert_array_equal(markers(vm), frozen)
    vm.release_freeze()
    assert not np.array_equal(markers(vm), frozen)


def test_loading_another_file_drops_the_old_lor_and_scanner(vm):
    vm.click_at(2, 4)
    boxes = vm.scanner_boxes
    pane_with(small_demo(axial_base=16), vm)
    assert vm.scanner_boxes is not boxes and not markers(vm)
    pane_with(non_tof_source(), vm)
    assert vm.scanner_boxes is None and vm.scanner_scene is None


def test_loading_while_hidden_then_showing_uses_the_new_scanner(vm):
    vm.set_show_scanner_view(False)
    assert vm.scanner_scene is None
    pane_with(small_demo(axial_base=16), vm)
    assert vm.scanner_scene is None
    vm.set_show_scanner_view(True)
    assert len(need(vm.scanner_scene).lit) == len(vm.scanner_boxes)
    assert vm.scanner_boxes.cell_edges[-1] == vm._dataset.info.geometry.axial_length / 2


def test_data_without_geometry_shows_its_note(vm):
    assert vm.scanner_note == "" and vm.scanner_title == "Scanner view (invented scanner)"
    pane_with(non_tof_source(), vm)
    assert vm.scanner_note == MISSING and vm.scanner_title == "Scanner view"
    pane_with(demo_with(geometry=None, geometry_note=GeometryNote.NOT_CYLINDRICAL), vm)
    assert vm.scanner_note == NOT_CYLINDRICAL
    pane_with(small_demo(), vm)
    assert vm.scanner_note == "" and vm.scanner_scene is not None


def counting(monkeypatch, module, name, real):
    calls = []
    monkeypatch.setattr(module, name, lambda *args: calls.append(1) or real(*args))
    return calls


def test_hidden_view_builds_nothing(vm, monkeypatch):
    calls = counting(monkeypatch, pane_viewmodel, "build_slice", pane_viewmodel.build_slice)
    vm.set_show_scanner_view(False)
    vm.step("axial", 1)
    vm.hover_at(2, 4)
    assert not calls


def test_boxes_are_built_once_per_data_set_and_the_slice_once_per_slice(monkeypatch):
    boxes, slices = (
        counting(monkeypatch, scanner_card, "build_boxes", scanner_card.build_boxes),
        counting(monkeypatch, pane_viewmodel, "build_slice", pane_viewmodel.build_slice),
    )
    vm = pane_with(small_demo())
    for view in range(10):
        vm.set_slice_mode(ImageType.VIEWGRAM)
        vm.set_value("view", view)
    assert len(boxes) == 1
    slices.clear()
    for x in range(-3, 4):
        vm.hover_at(x, 2)
    vm.set_tof_mode(TofDisplay.SUM)
    assert not slices  # neither the cursor nor TOF changes the slice's shapes


def test_the_lit_sectors_are_kept_until_another_data_set_is_shown(vm, monkeypatch):
    calls = counting(monkeypatch, scanner_scene, "_lit_sectors", scanner_scene._lit_sectors)
    before = need(vm.scanner_scene)
    for _ in range(3):
        vm.step("axial", 1)
    assert not calls and need(vm.scanner_scene) is not before
    pane_with(small_demo(axial_base=16), vm)
    assert len(calls) == 1


@pytest.mark.parametrize("name", ["build_boxes", "build_slice"])
def test_a_failing_scene_does_not_stop_the_slice_and_is_logged(monkeypatch, caplog, name):
    def fail(*_args):
        raise ValueError("no")

    monkeypatch.setattr(scanner_card if name == "build_boxes" else pane_viewmodel, name, fail)
    errors = []
    vm = pane_with(small_demo(), ProjectionPaneViewModel(on_error=errors.append))
    vm.step("axial", 1)
    assert vm.image is not None and not errors
    assert vm.scanner_scene is None and vm.scanner_note == UNREADABLE
    assert "ValueError: no" in caplog.text


def test_a_file_whose_first_slice_fails_keeps_the_old_scanner(vm, monkeypatch):
    source, boxes = small_demo(axial_base=16), vm.scanner_boxes

    def fail(*_args):
        raise OSError("disk went away")

    monkeypatch.setattr(source, "get_sinogram", fail)
    with pytest.raises(OSError, match="disk went away"):
        pane_with(source, vm)
    assert vm.scanner_boxes is boxes and vm.scanner_scene is not None


def test_the_choice_is_saved_and_a_bad_value_is_skipped(vm):
    vm.set_show_scanner_view(False)
    saved = vm.settings()
    assert saved["show_scanner_view"] is False
    other = ProjectionPaneViewModel()
    other.restore_settings(saved)
    assert other.show_scanner_view is False
    other.restore_settings({"show_scanner_view": "yes"})
    assert other.show_scanner_view is False


def test_the_tof_part_follows_the_tof_bin(vm):
    def part():
        return [line.points for line in vm.scanner_scene.lines if line.role is Role.TOF]

    vm.hover_at(2, 4)
    first = part()
    vm.step("tof", 1)
    assert len(first) == len(part()) == 1 and not np.array_equal(first, part())
    vm.set_tof_mode(TofDisplay.SUM)
    assert not part()


def test_view_angle_comes_from_the_geometry_not_the_view_number():
    vm = ProjectionPaneViewModel()
    assert vm.view_angle is None
    source = small_demo()
    geometry = need(source.info.geometry)
    shifted = dataclasses.replace(geometry, phi=tuple(phi - 0.07 for phi in geometry.phi))
    source.info = dataclasses.replace(source.info, geometry=shifted)
    pane_with(source, vm).set_slice_mode(ImageType.VIEWGRAM)
    vm.set_value("view", 3)
    assert vm.view_angle == pytest.approx(3 * np.pi / 12 - 0.07)
    assert pane_with(non_tof_source(), vm).view_angle is None


def test_a_slice_with_every_view_has_only_the_frozen_lors_angle(vm):
    vm.set_slice_mode(ImageType.VIEWGRAM)
    vm.set_value("view", 3)
    vm.set_slice_mode(ImageType.SINOGRAM)
    assert vm.view_angle is None  # not the one left over from the viewgram
    vm.click_at(2, 4)
    assert vm.view_angle == pytest.approx(4 * np.pi / 12)
    vm.release_freeze()
    assert vm.view_angle is None


def test_a_geometry_of_other_bins_is_refused_at_once(caplog):
    geometry = need(small_demo().info.geometry)
    vm = pane_with(demo_with(geometry=dataclasses.replace(geometry, phi=geometry.phi[:3])))
    assert vm.scanner_boxes is None and vm.scanner_note == UNREADABLE and vm.view_angle is None
    assert "not that of the data's bins" in caplog.text


def test_the_same_data_set_shown_again_keeps_its_scene(vm):
    vm.show_dataset(vm._dataset)
    assert vm.scanner_scene is not None


def test_another_segment_at_the_same_position_gets_its_own_shapes(vm):
    vm.set_value("axial", 1)
    before = vm.scanner_scene
    vm.set_value("segment", 1)
    vm.set_value("axial", 1)
    assert before.fills and not vm.scanner_scene.fills


def test_the_cursor_outside_the_ring_marks_nothing():
    geometry = need(small_demo().info.geometry)
    s = tuple(
        2.0 * geometry.radius * t / abs(geometry.min_tangential)
        for t in range(geometry.min_tangential, geometry.min_tangential + len(geometry.s))
    )
    vm = pane_with(demo_with(geometry=dataclasses.replace(geometry, s=s)))
    vm.hover_at(0, 2)
    assert markers(vm)
    vm.hover_at(geometry.min_tangential, 2)
    assert vm.readout and not markers(vm)
    vm.set_slice_mode(ImageType.TANGENTIAL)
    vm.set_value("tangential", geometry.min_tangential)
    outside = need(vm.scanner_scene)
    assert not outside.lines and not outside.lit.any()
    vm.set_value("tangential", 0)
    inside = need(vm.scanner_scene)
    assert inside.lines and inside.lit.any()
