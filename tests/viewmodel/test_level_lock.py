# SPDX-License-Identifier: Apache-2.0
"""Lockable colour levels: Adaptive (follow each slice) versus Locked (constant across all navigation)."""

import numpy as np
import pytest

from fakes import CountingSource, non_tof_source, one_value_at_axial_0, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import (
    LEVEL_MODE_OPTIONS,
    ImageType,
    LevelMode,
    TofDisplay,
    ViewerViewModel,
)
from pet_projection_data_visualization.viewmodel.formatting import format_level_lock


def make_vm(source=None):
    vm = ViewerViewModel(source_factory=as_is)
    assert vm.load(source if source is not None else small_demo())
    return vm


def drop_caches(vm: ViewerViewModel):
    """Forget every cached read so the next slice has to come from the (failing) source."""
    for cache in (need(vm.pane._dataset)._raw, need(vm.pane._dataset)._reduced, need(vm.pane._dataset)._sinograms):
        cache.clear()


def slice_range(vm: ViewerViewModel):
    return float(need(vm.pane.image).data.min()), float(need(vm.pane.image).data.max())


def every_navigation(vm: ViewerViewModel):
    """Each step a user can take while looking at the data, as (description, command)."""
    return [
        ("axial", lambda: vm.pane.set_value("axial", 0)),
        ("axial step", lambda: vm.pane.step("axial", 2)),
        ("segment", lambda: vm.pane.set_value("segment", 1)),
        ("segment back", lambda: vm.pane.step("segment", -2)),
        ("TOF bin", lambda: vm.pane.set_value("tof", 0)),
        ("TOF step", lambda: vm.pane.step("tof", 3)),
        ("viewgram", lambda: vm.pane.set_slice_mode(ImageType.VIEWGRAM)),
        ("view", lambda: vm.pane.set_value("view", 0)),
        ("view step", lambda: vm.pane.step_active(5)),
        ("tangential mode", lambda: vm.pane.set_slice_mode(ImageType.TANGENTIAL)),
        ("tangential", lambda: vm.pane.set_value("tangential", -6)),
        ("TOF sum", lambda: vm.pane.set_tof_mode(TofDisplay.SUM)),
        ("TOF mean", lambda: vm.pane.set_tof_mode(TofDisplay.MEAN)),
        ("TOF max", lambda: vm.pane.set_tof_mode(TofDisplay.MAX)),
        ("TOF bin mode", lambda: vm.pane.set_tof_mode(TofDisplay.BIN)),
        ("sinogram", lambda: vm.pane.set_slice_mode(ImageType.SINOGRAM)),
        (
            "play",
            lambda: (
                vm.pane.set_playing(True),
                vm.pane.tick(),
                vm.pane.tick(),
                vm.pane.tick(),
                vm.pane.set_playing(False),
            ),
        ),
        ("colour map", lambda: vm.pane.set_colormap("magma")),
        ("hover", lambda: vm.pane.hover_at(0.0, 3.0)),
    ]


# ---- the two choices -------------------------------------------------------------------------------
def test_two_level_modes_with_labels_from_one_choice_list():
    assert list(LevelMode) == [LevelMode.ADAPTIVE, LevelMode.LOCKED]
    assert LEVEL_MODE_OPTIONS.labels == ("Adaptive", "Locked")


def test_starts_adaptive_and_levels_follow_each_slice():
    vm = make_vm()
    assert vm.pane.level_mode is LevelMode.ADAPTIVE
    seen = set()
    for _, cmd in every_navigation(vm):
        cmd()
        assert vm.pane.levels == slice_range(vm)
        seen.add(vm.pane.levels)
    assert len(seen) > 3  # the problem the lock solves: the window keeps moving


# ---- locking ---------------------------------------------------------------------------------------
def test_locking_freezes_the_levels_currently_shown():
    vm = make_vm()
    vm.pane.set_value("axial", 2)
    shown = vm.pane.levels
    vm.pane.set_level_mode(LevelMode.LOCKED)
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == shown


@pytest.mark.parametrize("log", [False, True], ids=["linear", "log"])
def test_locked_levels_are_constant_across_every_navigation(log):
    vm = make_vm()
    vm.pane.set_log_display(log)
    vm.pane.set_level_mode(LevelMode.LOCKED)
    locked = vm.pane.levels
    for name, cmd in every_navigation(vm):
        cmd()
        assert vm.pane.levels == locked, name
        assert vm.pane.level_mode is LevelMode.LOCKED, name
    assert vm.error is None


def test_locked_levels_do_not_change_during_playback():
    vm = make_vm()
    vm.pane.set_level_mode(LevelMode.LOCKED)
    locked = vm.pane.levels
    vm.pane.set_playing(True)
    bins = set()
    for _ in range(2 * need(vm.pane._dataset).info.num_tof_bins):
        vm.pane.tick()
        bins.add(need(vm.pane._selection).tof)
        assert vm.pane.levels == locked
    assert len(bins) == need(vm.pane._dataset).info.num_tof_bins


def test_toggle_flips_between_adaptive_and_locked():
    vm = make_vm()
    vm.pane.toggle_level_lock()
    assert vm.pane.level_mode is LevelMode.LOCKED
    vm.pane.set_value("axial", 0)
    vm.pane.toggle_level_lock()
    assert vm.pane.level_mode is LevelMode.ADAPTIVE and vm.pane.levels == slice_range(vm)


def test_locking_twice_keeps_the_first_lock():
    vm = make_vm()
    vm.pane.set_level_mode(LevelMode.LOCKED)
    locked = vm.pane.levels
    vm.pane.set_value("axial", 0)
    vm.pane.set_level_mode(LevelMode.LOCKED)
    assert vm.pane.levels == locked


def test_lock_commands_are_harmless_before_anything_is_loaded():
    vm = ViewerViewModel(as_is)
    notes = []
    vm.subscribe(notes.append)
    vm.pane.set_level_mode(LevelMode.LOCKED)
    vm.pane.toggle_level_lock()
    vm.pane.lock_global_range()
    vm.pane.set_manual_levels(1.0, 2.0)
    assert vm.pane.level_mode is LevelMode.ADAPTIVE and vm.pane.levels is None and vm.error is None


# ---- editing while locked ---------------------------------------------------------------------------
def test_dragging_or_typing_while_locked_keeps_the_lock_at_the_new_values():
    vm = make_vm()
    vm.pane.set_level_mode(LevelMode.LOCKED)
    vm.pane.set_manual_levels(0.5, 1.5)  # histogram drag
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (0.5, 1.5)
    vm.pane.set_level_bounds(high=3.0)  # typed Max
    assert vm.pane.levels == (0.5, 3.0)
    for name, cmd in every_navigation(vm):
        cmd()
        assert vm.pane.levels == (0.5, 3.0), name


def test_editing_while_adaptive_locks_at_the_edited_values():
    vm = make_vm()
    vm.pane.set_level_bounds(low=0.25)
    assert vm.pane.level_mode is LevelMode.LOCKED and need(vm.pane.levels)[0] == 0.25
    edited = vm.pane.levels
    vm.pane.set_value("axial", 0)
    assert vm.pane.levels == edited


def test_rejected_edit_while_locked_keeps_lock_and_values():
    vm = make_vm()
    vm.pane.set_level_mode(LevelMode.LOCKED)
    locked = vm.pane.levels
    vm.pane.set_manual_levels(5.0, 1.0)
    vm.pane.set_level_bounds(low=need(locked)[1] + 1)
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == locked


def test_lock_to_global_range_locks_and_stays_put_across_tof_modes():
    vm = make_vm()
    vm.pane.lock_global_range()
    lo, hi = need(vm.pane._dataset).global_range(need(vm.pane._selection))
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (lo, hi)
    for name, cmd in every_navigation(vm):  # includes Sum, whose own global range is larger
        cmd()
        assert vm.pane.levels == (lo, hi), name


def test_global_range_while_locked_replaces_the_lock():
    vm = make_vm()
    vm.pane.set_manual_levels(1.0, 2.0)
    vm.pane.lock_global_range()
    assert (
        vm.pane.levels == need(vm.pane._dataset).global_range(need(vm.pane._selection))
        and vm.pane.level_mode is LevelMode.LOCKED
    )


# ---- log display -------------------------------------------------------------------------------------
def test_log_toggle_maps_locked_levels_through_the_pixel_transform():
    vm = make_vm()
    vm.pane.lock_global_range()
    lo, hi = need(vm.pane.levels)
    vm.pane.set_log_display(True)
    assert vm.pane.level_mode is LevelMode.LOCKED
    assert vm.pane.levels == pytest.approx((np.log1p(max(lo, 0.0)), np.log1p(hi)))
    vm.pane.set_value("axial", 0)
    vm.pane.set_log_display(False)
    assert vm.pane.levels == (lo, hi)


def test_levels_locked_in_log_scale_come_back_exactly():
    vm = make_vm()
    vm.pane.set_log_display(True)
    vm.pane.set_manual_levels(0.2, 1.1)
    vm.pane.set_log_display(False)
    assert vm.pane.levels == pytest.approx((np.expm1(0.2), np.expm1(1.1)))
    vm.pane.set_log_display(True)
    assert vm.pane.levels == (0.2, 1.1)


@pytest.mark.parametrize(
    ("log_display", "low", "high"),
    [
        (True, 0.0, 88.73),  # just beyond float32 in counts
        (True, 0.0, 1000.0),  # beyond float64 too
        (True, -1e308, 1.0),
        (False, 0.0, 1e39),
        (False, -1e39, 1.0),
    ],
)
def test_levels_beyond_any_pixel_value_are_refused(log_display: bool, low: float, high: float):
    vm = make_vm()
    vm.pane.set_log_display(log_display)
    before = vm.pane.levels
    announced: list[frozenset[str]] = []
    vm.pane.subscribe(announced.append)
    vm.pane.set_manual_levels(low, high)
    assert vm.pane.levels == before and vm.pane.level_mode is LevelMode.ADAPTIVE
    assert frozenset({"levels"}) in announced  # the box drops the typed value
    assert vm.status.startswith("Ignored level range") and ("log(1 + x)" in vm.status) is log_display


@pytest.mark.parametrize("log_display", [False, True])
def test_the_largest_levels_stay_finite_and_editable_in_both_scales(log_display: bool):
    largest = float(np.finfo(np.float32).max)
    vm = make_vm()
    vm.pane.set_log_display(log_display)
    vm.pane.set_manual_levels(0.0, float(np.log1p(largest)) if log_display else largest)
    assert vm.pane.level_mode is LevelMode.LOCKED
    for shown in (not log_display, log_display):
        vm.pane.set_log_display(shown)
        assert np.isfinite(np.asarray(need(vm.pane.levels), dtype=np.float32)).all()
    vm.pane.set_log_display(True)
    vm.pane.set_level_bounds(low=0.5)  # the other level is still accepted
    assert need(vm.pane.levels)[0] == 0.5


@pytest.mark.parametrize("constant", [False, True])
@pytest.mark.parametrize("log_display", [False, True])
def test_min_can_be_typed_when_the_data_reaches_the_largest_value(log_display: bool, constant: bool):
    data = np.full((4, 3, 5), np.finfo(np.float32).max if constant else 1.0, dtype=np.float32)
    data[:, 0, 0] = np.finfo(np.float32).max
    vm = make_vm(ArraySource({0: data}))
    vm.pane.set_log_display(log_display)
    vm.pane.set_level_bounds(low=0.5)
    assert need(vm.pane.levels)[0] == 0.5 and vm.pane.level_mode is LevelMode.LOCKED
    vm.pane.set_log_display(not log_display)
    vm.pane.set_level_bounds(low=0.25)  # the other level was mapped, and rounded
    assert need(vm.pane.levels)[0] == 0.25


def test_negative_locked_levels_still_give_a_valid_log_range():
    vm = make_vm()
    vm.pane.set_manual_levels(-3.0, -1.0)
    vm.pane.set_log_display(True)
    lo, hi = need(vm.pane.levels)
    assert lo == 0.0 and hi > lo and vm.pane.level_mode is LevelMode.LOCKED


# ---- slices without a range ----------------------------------------------------------------------------
@pytest.mark.parametrize("log_display", [False, True])
@pytest.mark.parametrize("value", [0.0, 5.0, -5.0, np.nan])
def test_a_slice_of_one_value_has_no_range_to_lock(value, log_display):
    vm = make_vm(one_value_at_axial_0(value))
    vm.pane.set_log_display(log_display)
    vm.pane.set_value("axial", 0)
    notes = []
    vm.pane.subscribe(notes.append)
    vm.pane.toggle_level_lock()
    assert vm.pane.level_mode is LevelMode.ADAPTIVE and "not locked" in vm.status
    assert "level_mode" in notes[-1]  # the Adaptive | Locked switch goes back
    vm.pane.set_value("axial", 1)
    assert need(vm.pane.levels)[1] == slice_range(vm)[1]  # not saturated
    vm.pane.toggle_level_lock()
    assert vm.pane.level_mode is LevelMode.LOCKED


def test_an_empty_slice_is_drawn_from_0_to_1():
    vm = make_vm(one_value_at_axial_0(0.0))
    vm.pane.set_value("axial", 0)
    assert vm.pane.levels == (0.0, 1.0)


def test_levels_can_still_be_typed_on_an_empty_slice_and_a_lock_survives_it():
    vm = make_vm(one_value_at_axial_0(0.0))
    vm.pane.set_value("axial", 0)
    vm.pane.set_level_bounds(high=150.0)
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (0.0, 150.0)
    vm.pane.set_value("axial", 1)
    vm.pane.set_value("axial", 0)
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (0.0, 150.0)


def test_global_range_of_empty_data_is_0_to_1():
    vm = make_vm(one_value_at_axial_0(0.0, others=0.0))
    vm.pane.lock_global_range()
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (0.0, 1.0)


# ---- unlocking -----------------------------------------------------------------------------------------
def test_unlocking_returns_to_per_slice_levels():
    vm = make_vm()
    vm.pane.set_manual_levels(1.0, 2.0)
    vm.pane.set_level_mode(LevelMode.ADAPTIVE)
    assert vm.pane.levels == slice_range(vm)
    for _, cmd in every_navigation(vm):
        cmd()
        assert vm.pane.levels == slice_range(vm)


# ---- status ----------------------------------------------------------------------------------------------
def test_locked_state_is_visible_in_the_context_chips_and_status():
    vm = make_vm()
    assert not any(c.startswith("Levels locked") for c in vm.pane.context)
    vm.pane.set_manual_levels(0.0, 3.86)
    assert vm.pane.context[-1] == "Levels locked 0 – 3.86" and "locked" in vm.status
    vm.pane.set_value("axial", 0)
    assert vm.pane.context[-1] == "Levels locked 0 – 3.86"
    vm.pane.set_log_display(True)
    assert vm.pane.context[-1] == format_level_lock(*need(vm.pane.levels), True) and vm.pane.context[-1].endswith(
        "(log)"
    )
    vm.pane.set_level_mode(LevelMode.ADAPTIVE)
    assert not any(c.startswith("Levels locked") for c in vm.pane.context) and "follow" in vm.status


def test_lock_and_unlock_notify_once_each():
    vm = make_vm()
    notes = []
    vm.pane.subscribe(notes.append)
    for cmd in (
        lambda: vm.pane.set_level_mode(LevelMode.LOCKED),
        vm.pane.toggle_level_lock,
        vm.pane.lock_global_range,
        lambda: vm.pane.set_manual_levels(1, 2),
    ):
        notes.clear()
        cmd()
        assert len(notes) == 1


# ---- failures and new data -------------------------------------------------------------------------------
def test_failed_read_while_locked_keeps_the_lock_and_the_values():
    src = CountingSource(small_demo())
    vm = make_vm(src)
    vm.pane.set_manual_levels(1.0, 2.0)
    drop_caches(vm)
    src.fail = True
    before = vm.pane._selection
    vm.pane.set_value("segment", 1)
    vm.pane.set_tof_mode(TofDisplay.SUM)
    assert vm.error and vm.pane._selection == before
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (1.0, 2.0)
    src.fail = False
    vm.pane.set_value("segment", 1)
    assert need(vm.pane._selection).segment == 1 and vm.pane.levels == (1.0, 2.0)


def test_failed_unlock_stays_locked():
    src = CountingSource(small_demo())
    vm = make_vm(src)
    vm.pane.set_manual_levels(1.0, 2.0)
    drop_caches(vm)
    src.fail = True
    vm.pane.set_level_mode(LevelMode.ADAPTIVE)
    assert vm.error and vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (1.0, 2.0)


def test_failed_global_range_keeps_the_previous_lock():
    src = CountingSource(small_demo())
    vm = make_vm(src)
    vm.pane.set_manual_levels(1.0, 2.0)
    src.fail = True  # the global range must read segments that are not cached
    vm.pane.lock_global_range()
    assert "global range" in need(vm.error) and vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (1.0, 2.0)


def test_failed_load_keeps_the_lock_and_the_values():
    def factory(obj):
        if obj == "bad":
            raise OSError("no such file")
        return obj

    vm = ViewerViewModel(factory)
    vm.load(small_demo())
    vm.pane.set_manual_levels(1.0, 2.0)
    assert vm.load("bad") is False
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (1.0, 2.0)
    vm.pane.set_value("axial", 0)
    assert vm.pane.levels == (1.0, 2.0)


def test_loading_a_new_data_set_unlocks():
    vm = make_vm()
    vm.pane.set_manual_levels(1.0, 2.0)
    assert vm.load(non_tof_source())
    assert vm.pane.level_mode is LevelMode.ADAPTIVE and vm.pane.levels == slice_range(vm)
    assert "unlocked" in vm.status
    assert not any(c.startswith("Levels locked") for c in vm.pane.context)
