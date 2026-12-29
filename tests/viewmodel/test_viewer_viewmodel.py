# SPDX-License-Identifier: Apache-2.0
import numpy as np
import pytest

from fakes import CountingSource, FakeGateway, non_tof_source, shifted_tof_source, small_demo
from helpers import as_is, lock_global_range, need
from pet_projection_data_visualization.model import ProjDataset, TofMode
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.viewmodel import COLORMAPS, ImageType, LevelMode, TofDisplay, ViewerViewModel
from pet_projection_data_visualization.viewmodel.pane_viewmodel import MAX_FPS, MIN_FPS


def make_vm(source=None, load=True):
    vm = ViewerViewModel(source_factory=as_is)
    notes = []
    vm.subscribe(notes.append)  # the window's notifications ...
    vm.pane.subscribe(notes.append)  # ... and its pane's, in one list
    if load:
        assert vm.load(source or small_demo())
        notes.clear()
    return vm, notes


# ---- before anything is loaded -------------------------------------------------------------
def test_initial_state_is_empty_and_commands_are_harmless():
    vm, notes = make_vm(load=False)
    assert not vm.loaded and vm.pane.image is None and vm.pane.axis_rows == () and vm.pane._selection is None
    assert vm.pane.play_target is None
    vm.pane.set_value("axial", 3)
    vm.pane.step_active(1)
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    vm.pane.set_tof_mode(TofDisplay.SUM)
    vm.pane.tick()
    vm.pane.hover_at(0, 0)
    vm.pane.set_playing(True)
    assert notes == [] and not vm.pane.playing


# ---- loading ---------------------------------------------------------------------------------
def test_load_publishes_a_complete_state_in_one_notification():
    vm = ViewerViewModel(source_factory=as_is)
    window_notes, pane_notes = [], []
    vm.subscribe(window_notes.append)
    vm.pane.subscribe(pane_notes.append)
    assert vm.load(small_demo())
    assert len(window_notes) == 1 and len(pane_notes) == 1  # one notification from each
    assert {"loaded", "window_title", "source_label"} <= window_notes[0]
    assert {"image", "levels", "axis_rows", "info_text", "title"} <= pane_notes[0]
    assert vm.loaded and "demo" in vm.window_title and vm.error is None
    assert [d.name for d in vm.pane.axis_rows] == ["segment", "axial", "tof"]
    assert vm.pane.tof_available and vm.pane.can_play and vm.pane.tof_marker == 2
    assert "Source:" in vm.pane.info_text and "Current slice" in vm.pane.info_text


def test_image_rect_is_pixel_centred_in_bin_numbers():
    vm, _ = make_vm()
    im = vm.pane.image
    assert (need(im).x0, need(im).y0, need(im).width, need(im).height) == (-7 - 0.5, 0 - 0.5, 15.0, 12.0)
    assert (need(im).row_label, need(im).col_label) == ("view", "tangential") and need(im).data.dtype == np.float32


def test_every_successful_load_announces_the_source_path():
    """Also when it is the file already shown: the path box may hold another path, typed for a load that failed."""

    def factory(obj):
        if obj == "bad.npy":
            raise OSError("no such file")
        return small_demo()

    vm = ViewerViewModel(factory)
    assert vm.load("a.npy")
    notes = []
    vm.subscribe(notes.append)
    assert not vm.load("bad.npy")
    assert vm.source_path == "a.npy" and not any("source_path" in n for n in notes)
    notes.clear()
    assert vm.load("a.npy")
    assert len(notes) == 1 and "source_path" in notes[0]


def test_load_failure_reports_and_keeps_previous_data():
    def factory(obj):
        if obj == "bad":
            raise OSError("no such file")
        return obj

    vm = ViewerViewModel(factory)
    notes = []
    vm.load(small_demo())
    vm.subscribe(notes.append)
    before = vm.pane.image
    assert vm.load("bad") is False
    assert "no such file" in need(vm.error) and need(vm.error) in vm.status
    assert vm.loaded and vm.pane.image is before
    assert any("error" in n for n in notes)
    notes.clear()
    assert vm.load("bad") is False
    assert any("error" in n for n in notes)  # the same message is announced again


def test_load_resets_selection_playback_and_profile():
    vm, _ = make_vm()
    vm.pane.set_value("segment", 1)
    vm.pane.set_playing(True)
    vm.pane.hover_at(0, 0)
    assert vm.pane.tof_profile is not None
    vm.load(small_demo(num_views=20))
    assert (
        need(vm.pane._selection).segment == 0
        and not vm.pane.playing
        and vm.pane.tof_profile is None
        and vm.pane.pixel_text == ""
    )


def test_loading_non_tof_data_has_no_tof_row_and_space_plays_the_fixed_axis():
    vm, _ = make_vm(non_tof_source())
    assert not vm.pane.tof_available and vm.pane.tof_marker is None
    assert "tof" not in [r.name for r in vm.pane.axis_rows]
    with pytest.raises(KeyError):
        vm.pane.dimension("tof")
    assert vm.pane.play_target == "axial" and vm.pane.can_play
    axial = need(vm.pane._selection).axial
    vm.pane.set_playing(True)
    vm.pane.tick()
    assert vm.pane.play_axis == "axial" and need(vm.pane._selection).axial == axial + 1


# ---- toolbar rows ------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "rows"),
    [
        (ImageType.SINOGRAM, ["segment", "axial", "tof"]),
        (ImageType.VIEWGRAM, ["segment", "view", "tof"]),
        (ImageType.TANGENTIAL, ["segment", "tangential", "tof"]),
    ],
)
def test_one_toolbar_row_per_axis_not_shown_in_the_image(mode, rows):
    vm, _ = make_vm()
    vm.pane.set_slice_mode(mode)
    assert [d.name for d in vm.pane.axis_rows] == rows
    assert all(d.enabled and d.can_play for d in vm.pane.axis_rows)
    assert vm.pane.slice_mode is mode


@pytest.mark.parametrize(
    ("mode", "rows"),
    [
        (ImageType.SINOGRAM, ["segment", "axial"]),
        (ImageType.VIEWGRAM, ["segment", "view"]),
        (ImageType.TANGENTIAL, ["segment", "tangential"]),
    ],
)
def test_non_tof_data_has_no_tof_row_in_any_image_type(mode, rows):
    vm, _ = make_vm(non_tof_source())
    vm.pane.set_slice_mode(mode)
    assert [d.name for d in vm.pane.axis_rows] == rows


def test_set_value_updates_slice_and_clamps():
    vm, _ = make_vm()
    vm.pane.set_value("axial", 3)
    assert need(vm.pane._selection).axial == 3 and "axial 3" in need(vm.pane.image).title
    vm.pane.set_value("axial", 999)
    assert vm.pane.dimension("axial").value == vm.pane.dimension("axial").hi == 7


def test_changing_segment_changes_the_axial_range_shown():
    vm, _ = make_vm()
    assert vm.pane.dimension("axial").hi == 7
    vm.pane.set_value("segment", 1)
    assert vm.pane.dimension("axial").hi == 3


def test_step_and_step_active():
    vm, _ = make_vm()
    a = need(vm.pane._selection).axial
    vm.pane.step_active(1)
    assert need(vm.pane._selection).axial == a + 1
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    v = need(vm.pane._selection).view
    vm.pane.step_active(-1)
    assert need(vm.pane._selection).view == v - 1 and need(vm.pane._selection).axial == a + 1
    vm.pane.step("segment", +99)
    assert need(vm.pane._selection).segment == 1


def test_rows_with_a_single_value_are_disabled_and_cannot_play():
    vm, _ = make_vm(non_tof_source())
    assert vm.pane.dimension("segment").enabled
    one_segment, _ = make_vm(small_demo(num_segments=1))
    seg = one_segment.pane.dimension("segment")
    assert seg.lo == seg.hi and not seg.enabled and not seg.can_play  # always a row, but nothing to scroll
    assert "only one segment" in seg.play_tip.lower()
    one_segment.pane.toggle_play_axis("segment")
    assert not one_segment.pane.playing


# ---- slice and TOF modes ------------------------------------------------------------------------------
def test_slice_modes_change_shape_and_labels():
    vm, _ = make_vm()
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    assert need(vm.pane.image).data.shape == (8, 15) and need(vm.pane.image).row_label == "axial"
    vm.pane.set_slice_mode(ImageType.TANGENTIAL)
    assert need(vm.pane.image).data.shape == (12, 8) and need(vm.pane.image).col_label == "axial"


def test_tof_collapse_disables_tof_play_and_marker():
    vm, _ = make_vm()
    vm.pane.set_playing(True)
    assert vm.pane.playing
    vm.pane.set_tof_mode(TofDisplay.SUM)
    assert not vm.pane.playing and vm.pane.tof_marker is None
    tof = vm.pane.dimension("tof")
    assert not tof.enabled and not tof.can_play and "sum over" in need(vm.pane.image).title.lower()
    assert "Sum" in tof.play_tip and "Bin" in tof.play_tip  # the tooltip says why, and what to do
    vm.pane.set_tof_mode(TofDisplay.BIN)
    assert vm.pane.can_play and vm.pane.tof_marker == need(vm.pane._selection).tof and vm.pane.dimension("tof").enabled


def test_collapsed_image_equals_sum_of_bins():
    src = small_demo()
    vm, _ = make_vm(src)
    vm.pane.set_tof_mode(TofDisplay.SUM)
    whole = np.sum([src.get_segment(0, k) for k in src.info.tof_bins], axis=0)
    expect = whole[:, need(vm.pane._selection).axial, :]
    np.testing.assert_allclose(need(vm.pane.image).data, expect, rtol=1e-5)


# ---- playback -----------------------------------------------------------------------------------------
def test_play_toggle_and_tick_advance_with_wraparound():
    vm, _ = make_vm()
    vm.pane.toggle_play()
    assert vm.pane.playing
    seen = []
    for _ in range(need(vm.pane._dataset).info.num_tof_bins):
        vm.pane.tick()
        seen.append(need(vm.pane._selection).tof)
    assert seen == [3, 4, 0, 1, 2]  # started at the centre bin 2
    vm.pane.toggle_play()
    assert not vm.pane.playing


def test_tick_changes_the_image_and_marker():
    vm, _ = make_vm()
    before = vm.pane.image
    vm.pane.set_playing(True)
    vm.pane.tick()
    assert vm.pane.image is not before and not np.array_equal(need(vm.pane.image).data, need(before).data)
    assert vm.pane.tof_marker == need(vm.pane._selection).tof


def test_tick_when_play_became_impossible_stops_playback():
    vm, _ = make_vm()
    vm.pane.set_playing(True)
    vm.pane._selection = need(vm.pane._selection).with_tof_mode(TofMode.MAX)  # simulate a stale timer firing
    vm.pane.tick()
    assert not vm.pane.playing


def test_fps_is_clamped_and_unchanged_value_is_silent():
    vm, notes = make_vm()
    vm.pane.set_fps(1000)
    assert vm.pane.fps == MAX_FPS
    vm.pane.set_fps(-5)
    assert vm.pane.fps == MIN_FPS
    notes.clear()
    vm.pane.set_fps(MIN_FPS)
    assert notes == []


# ---- display options -----------------------------------------------------------------------------------
def test_colormap_validation():
    vm, _ = make_vm()
    for name in COLORMAPS:
        vm.pane.set_colormap(name)
        assert vm.pane.colormap == name
    with pytest.raises(ValueError, match="unknown colour map"):
        vm.pane.set_colormap("jet")
    assert vm.pane.colormap == COLORMAPS[-1]


def test_auto_levels_follow_the_slice():
    vm, _ = make_vm()
    assert vm.pane.levels == (float(need(vm.pane.image).data.min()), float(need(vm.pane.image).data.max()))
    vm.pane.set_value("axial", 5)
    assert vm.pane.levels == (float(need(vm.pane.image).data.min()), float(need(vm.pane.image).data.max()))


def test_fixed_levels_are_the_global_range_and_do_not_move_between_slices():
    vm, _ = make_vm()
    lock_global_range(vm.pane)
    lo, hi = need(vm.pane._dataset).global_range(need(vm.pane._selection))
    assert vm.pane.levels == (lo, hi)
    vm.pane.set_value("axial", 0)
    vm.pane.set_value("segment", 1)
    assert vm.pane.levels == (lo, hi)


def test_log_display_transforms_values_and_levels():
    src = small_demo()
    vm, _ = make_vm(src)
    raw = need(vm.pane._dataset).slice(need(vm.pane._selection)).data
    vm.pane.set_log_display(True)
    np.testing.assert_allclose(need(vm.pane.image).data, np.log1p(raw), rtol=1e-6)
    lock_global_range(vm.pane)
    lo, hi = need(vm.pane._dataset).global_range(need(vm.pane._selection))
    assert vm.pane.levels == pytest.approx((np.log1p(lo), np.log1p(hi)))


def test_log_display_handles_negative_values():
    arr = np.full((4, 2, 5), -3.0, dtype=np.float32)
    arr[1, 1, 1] = 7.0
    from pet_projection_data_visualization.sources import ArraySource

    vm, _ = make_vm(ArraySource({0: arr}))
    vm.pane.set_log_display(True)
    assert np.isfinite(need(vm.pane.image).data).all() and need(vm.pane.image).data.min() == 0.0


def test_manual_levels_stick_across_slices_and_switch_the_mode():
    vm, _ = make_vm()
    vm.pane.set_manual_levels(1.0, 2.0)
    assert vm.pane.level_mode is LevelMode.LOCKED and vm.pane.levels == (1.0, 2.0)
    vm.pane.set_value("axial", 1)
    vm.pane.tick()
    assert vm.pane.levels == (1.0, 2.0)
    vm.pane.set_level_mode(LevelMode.ADAPTIVE)
    assert vm.pane.levels != (1.0, 2.0)


def test_manual_levels_reject_empty_range():
    vm, _ = make_vm()
    before = vm.pane.levels
    vm.pane.set_manual_levels(3.0, 3.0)
    vm.pane.set_manual_levels(5.0, 1.0)
    assert vm.pane.levels == before and vm.pane.level_mode is LevelMode.ADAPTIVE


def test_toggling_log_keeps_locked_levels_mapped_to_the_same_data_values():
    """Changed on purpose: manual levels used to be dropped on a log toggle. Locked levels now stay locked
    and are shown through the same log(1 + x) transform as the pixels."""
    vm, _ = make_vm()
    vm.pane.set_manual_levels(1.0, 2.0)
    vm.pane.set_log_display(True)
    assert vm.pane.level_mode is LevelMode.LOCKED
    assert vm.pane.levels == pytest.approx((np.log1p(1.0), np.log1p(2.0)))
    vm.pane.set_log_display(False)
    assert vm.pane.levels == (1.0, 2.0)  # exactly: no drift from converting back and forth


def test_unlocking_after_a_scale_change_recomputes_from_the_slice():
    vm, _ = make_vm()
    vm.pane.set_manual_levels(1.0, 2.0)
    vm.pane.set_log_display(True)
    vm.pane.set_level_mode(LevelMode.ADAPTIVE)
    assert vm.pane.levels == (float(need(vm.pane.image).data.min()), float(need(vm.pane.image).data.max()))


def test_constant_slice_still_gets_a_valid_level_range():
    from pet_projection_data_visualization.sources import ArraySource

    vm, _ = make_vm(ArraySource({0: np.full((4, 2, 5), 3.0)}))
    lo, hi = need(vm.pane.levels)
    assert hi > lo


# ---- hover --------------------------------------------------------------------------------------------------
def test_hover_reports_value_and_real_indices():
    vm, _ = make_vm()
    vm.pane.hover_at(-7, 0)  # first column, first row
    assert vm.pane.pixel_text.startswith("view 0, tangential -7:")
    value = float(need(vm.pane._dataset).slice(need(vm.pane._selection)).data[0, 0])
    assert f"{value:.6g}" in vm.pane.pixel_text


def test_hover_rounds_to_the_pixel_under_the_cursor():
    vm, _ = make_vm()
    vm.pane.hover_at(-7 + 0.4, 0.4)
    assert vm.pane.pixel_text.startswith("view 0, tangential -7:")
    vm.pane.hover_at(-7 + 0.6, 0.6)
    assert vm.pane.pixel_text.startswith("view 1, tangential -6:")


def test_hover_outside_clears_and_leave_clears():
    vm, _ = make_vm()
    vm.pane.hover_at(0, 0)
    assert vm.pane.pixel_text
    vm.pane.hover_at(1000, 0)
    assert vm.pane.pixel_text == ""
    vm.pane.hover_at(0, 0)
    vm.pane.hover_leave()
    assert vm.pane.pixel_text == ""


def test_hover_builds_tof_profile_once_per_pixel(monkeypatch):
    vm, _ = make_vm()
    calls = []
    real = need(vm.pane._dataset).tof_profile
    monkeypatch.setattr(need(vm.pane._dataset), "tof_profile", lambda *a: (calls.append(a), real(*a))[1])
    vm.pane.hover_at(0, 3)
    p1 = vm.pane.tof_profile
    assert need(p1).x == (0, 1, 2, 3, 4) and len(need(p1).y) == 5 and "view 3" in need(p1).title
    vm.pane.hover_at(0.2, 3.1)  # same pixel
    assert len(calls) == 1 and vm.pane.tof_profile is p1
    vm.pane.hover_at(1, 3)
    assert len(calls) == 2
    assert calls[0][:4] == (0, 3, need(vm.pane._selection).axial, 0)  # segment, view, axial, tangential


def test_hover_profile_uses_the_correct_lor_in_each_slice_mode():
    vm, _ = make_vm()
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)  # rows: axial, cols: tangential; fixed: view
    vm.pane.set_value("view", 4)
    vm.pane.hover_at(2, 5)
    assert "view 4, axial 5, tangential 2" in need(vm.pane.tof_profile).title
    vm.pane.set_slice_mode(ImageType.TANGENTIAL)  # rows: view, cols: axial; fixed: tangential
    vm.pane.set_value("tangential", -2)
    vm.pane.hover_at(6, 3)
    assert "view 3, axial 6, tangential -2" in need(vm.pane.tof_profile).title


def test_hover_on_non_tof_data_has_no_profile():
    vm, _ = make_vm(non_tof_source())
    vm.pane.hover_at(0, 0)
    assert vm.pane.pixel_text and vm.pane.tof_profile is None


def test_profile_sum_equals_collapsed_pixel():
    vm, _ = make_vm()
    vm.pane.hover_at(0, 3)
    total = sum(need(vm.pane.tof_profile).y)
    vm.pane.set_tof_mode(TofDisplay.SUM)
    vm.pane.hover_at(0, 3)
    assert float(vm.pane.pixel_text.split(":")[1]) == pytest.approx(total, rel=1e-4)


# ---- failure handling ------------------------------------------------------------------------------------------
def test_read_failure_keeps_the_last_good_image_and_reports():
    src = CountingSource(small_demo())
    vm, notes = make_vm(src)
    good = vm.pane.image
    src.fail = True
    vm.pane.set_value("segment", 1)
    assert vm.pane.image is good and "disk went away" in need(vm.error) and any("error" in n for n in notes)
    src.fail = False
    vm.pane.set_value("segment", 1)
    assert vm.pane.image is not good and need(vm.pane._selection).segment == 1


@pytest.mark.parametrize(
    ("control", "shown", "use"),
    [
        ("slice_mode", lambda pane: pane.slice_mode, lambda pane: pane.set_slice_mode(ImageType.VIEWGRAM)),
        ("tof_mode", lambda pane: pane.tof_mode, lambda pane: pane.set_tof_mode(TofDisplay.SUM)),
        ("axis_rows", lambda pane: pane.axis_rows, lambda pane: pane.set_value("segment", 1)),
    ],
)
def test_a_control_goes_back_when_its_slice_cannot_be_read(control, shown, use):
    """The control already shows the user's choice, and the view model's value never changed: it is announced again."""
    src = CountingSource(small_demo())
    vm, notes = make_vm(src)
    before = shown(vm.pane)
    need(vm.pane._dataset)._raw.clear()  # every choice has to read the segment again
    src.fail = True
    use(vm.pane)
    assert "disk went away" in need(vm.error)
    assert shown(vm.pane) == before and any(control in n for n in notes)


@pytest.mark.parametrize("log_display", [False, True])
def test_a_failed_switch_of_the_log_display_is_undone(log_display):
    src = CountingSource(small_demo())
    vm, _ = make_vm(src)
    vm.pane.set_log_display(log_display)
    image, levels = vm.pane.image, vm.pane.levels
    need(vm.pane._dataset)._raw.clear()  # the switch has to read the segment again
    src.fail = True
    vm.pane.set_log_display(not log_display)
    assert "disk went away" in need(vm.error)
    assert vm.pane.log_display is log_display and vm.pane.image is image and vm.pane.levels == levels


def test_profile_failure_is_reported_not_raised():
    src = CountingSource(small_demo())
    vm, _ = make_vm(src)
    vm.pane.hover_at(-3, 5)
    assert vm.pane.tof_profile is not None
    need(vm.pane._dataset)._raw.clear()
    need(vm.pane._dataset)._planes.clear()
    src.fail = True
    vm.pane.hover_at(0, 0)
    assert "TOF profile unavailable" in need(vm.error)
    assert vm.pane.tof_profile is None  # not the counts of the LOR before


# ---- notification contract -------------------------------------------------------------------------------------
def test_every_command_notifies_at_most_once():
    vm, _ = make_vm()
    notes = []
    vm.pane.subscribe(notes.append)  # the pane's own notifications (status messages go to the window)
    commands = [
        lambda: vm.pane.set_value("view", 5),
        lambda: vm.pane.set_slice_mode(ImageType.VIEWGRAM),
        lambda: vm.pane.set_tof_mode(TofDisplay.MEAN),
        lambda: vm.pane.set_tof_mode(TofDisplay.BIN),
        lambda: vm.pane.tick(),
        lambda: vm.pane.set_log_display(True),
        lambda: vm.pane.hover_at(0, 0),
        lambda: vm.pane.set_manual_levels(0, 1),
        lambda: vm.pane.lock_global_range(),
        lambda: vm.pane.advance_global_range(),
        lambda: vm.pane.cancel_global_range(),
        lambda: vm.pane.lock_global_range(),
        lambda: vm.pane.advance_global_range(lambda: True),
    ]
    for cmd in commands:
        notes.clear()
        cmd()
        assert len(notes) <= 1


def test_view_model_state_is_published_before_notification():
    """A subscriber that reads state in its callback must see the finished command, not a half-way state."""
    vm, _ = make_vm()
    vm.pane.set_playing(True)
    snapshots = []
    vm.pane.subscribe(
        lambda names: snapshots.append((need(vm.pane._selection).tof, vm.pane.tof_marker, need(vm.pane.image).title))
    )
    vm.pane.tick()
    tof, marker, title = snapshots[-1]
    assert marker == tof and f"TOF bin {tof}" in title


def test_levels_of_a_constant_zero_slice_are_python_floats():
    """``levels`` is ``(float, float)``. For an all-zero slice the minimum level width (float32 ``tiny``)
    used to turn the maximum into a numpy float32."""
    from pet_projection_data_visualization.sources.array_source import ArraySource

    vm, _ = make_vm(ArraySource({0: np.zeros((4, 3, 5), dtype=np.float32)}))
    lo, hi = need(vm.pane.levels)
    assert lo == 0.0 < hi and type(lo) is float and type(hi) is float


# ---- TOF bin range for the profile plot -----------------------------------------------------
def test_tof_range_follows_the_loaded_dataset():
    vm, _ = make_vm(load=False)
    assert vm.pane.tof_range is None
    assert vm.load(small_demo(tof_bins=5))
    assert vm.pane.tof_range == (0, 4)


def test_tof_range_with_negative_bins_and_hover():
    vm, notes = make_vm(shifted_tof_source(-3, tof_bins=7))
    assert vm.pane.tof_range == (-3, 3)
    vm.pane.hover_at(0, 3)
    assert vm.pane.tof_range == (-3, 3)
    assert vm.pane.tof_profile is not None and vm.pane.tof_profile.x == tuple(range(-3, 4))
    assert any("tof_profile" in n for n in notes)
    assert not any("tof_range" in n for n in notes)  # hovering never changes the range


def test_tof_range_is_none_for_non_tof_data():
    vm, _ = make_vm()
    assert vm.load(non_tof_source())
    assert vm.pane.tof_range is None


# ---- cache budget ---------------------------------------------------------------------------
def test_cache_budget_is_passed_to_each_loaded_dataset():
    from pet_projection_data_visualization.model.dataset import DEFAULT_CACHE_BYTES

    assert need(make_vm()[0].pane._dataset).cache_bytes == DEFAULT_CACHE_BYTES
    for budget in (0, 12345, None):
        vm = ViewerViewModel(source_factory=as_is, cache_bytes=budget)
        assert vm.load(small_demo()) and need(vm.pane._dataset).cache_bytes == budget
        vm.pane.set_tof_mode(TofDisplay.SUM)
        vm.pane.step("segment", 1)
        dataset = need(vm.pane._dataset)
        in_use = dataset._slices.nbytes + dataset._planes.nbytes  # the slice on screen and its TOF bins
        assert budget is None or (dataset.cached_bytes <= max(budget, in_use) and len(dataset._raw) == 0)


def test_negative_cache_budget_is_rejected():
    with pytest.raises(ValueError, match="cache_bytes"):
        ViewerViewModel(source_factory=as_is, cache_bytes=-1)


def test_of_several_documents_opened_at_once_only_the_last_is_read():
    read: list[object] = []
    vm = ViewerViewModel(lambda obj: read.append(obj) or small_demo())
    assert vm.open_documents(["a.hs", "b.hs", "c.hs"])
    assert read == ["c.hs"] and vm.source_path == "c.hs"


def test_opening_no_documents_does_nothing():
    vm = ViewerViewModel(as_is)
    assert not vm.open_documents([])
    assert not vm.loaded and vm.error is None


def test_a_document_that_is_not_a_local_file_is_refused_by_name():
    vm = ViewerViewModel(as_is)
    vm.refuse_remote_document("https://example.org/data.hs")
    assert vm.error == "Cannot open https://example.org/data.hs: only local files are supported"
    vm.refuse_remote_document("")
    assert vm.error == "Cannot open the document: only local files are supported"


# ---- the old data set's memory while another one is opened -------------------------------------
def _loaded_with_a_full_cache() -> tuple[ViewerViewModel, CountingSource]:
    source = CountingSource(small_demo())
    vm, _ = make_vm(source)
    vm.pane.step("segment", 1)
    vm.pane.step("segment", -1)
    return vm, source


@pytest.mark.parametrize("mode", [TofDisplay.BIN, TofDisplay.SUM])
def test_only_the_segment_on_screen_is_kept_while_another_file_is_read(mode):
    vm, _ = _loaded_with_a_full_cache()
    vm.pane.set_tof_mode(mode)
    old = need(vm.pane._dataset)
    on_screen = 4 * int(np.prod(old.info.expected_shape(need(vm.pane._selection).segment)))
    assert old.cached_bytes > on_screen
    held = []

    class Watching(CountingSource):
        def get_segment(self, segment, tof_bin):
            held.append(old.cached_bytes)
            return super().get_segment(segment, tof_bin)

    assert vm.load(Watching(non_tof_source()))
    assert held[0] == on_screen


def test_a_file_whose_data_cannot_be_read_leaves_the_old_picture_without_reading_it_again():
    vm, source = _loaded_with_a_full_cache()
    image, reads = vm.pane.image, source.reads
    broken = CountingSource(non_tof_source())
    broken.fail = True
    assert not vm.load(broken)
    assert vm.pane.image is image
    vm.pane.step("axial", 1)  # another slice of the segment on screen
    assert source.reads == reads and vm.error is not None
    vm.pane.step("segment", 1)  # dropped, so read again
    assert source.reads == reads + 1


def test_a_file_that_cannot_be_opened_leaves_the_whole_cache():
    def factory(obj):
        if isinstance(obj, str):
            raise FileNotFoundError(obj)
        return obj

    vm = ViewerViewModel(source_factory=factory)
    assert vm.load(small_demo())
    vm.pane.step("segment", 1)
    cached = need(vm.pane._dataset).cached_bytes
    assert not vm.load("typo.hs")
    assert need(vm.pane._dataset).cached_bytes == cached


@pytest.mark.parametrize(
    ("typed", "files", "opened"),
    [
        ('"a.npy"', (), "a.npy"),
        ('"a.npy"', ('"a.npy"', "a.npy"), '"a.npy"'),  # the quotes are part of the name
        (" a.npy", (" a.npy",), " a.npy"),
        (" a.npy ", ("a.npy",), "a.npy"),
        ("a.npy ", ("a.npy ",), "a.npy "),
        ("a.npy ", ("a.npy", "a.npy "), "a.npy"),  # as Windows answers for a.npy
    ],
)
def test_a_typed_path_that_exists_is_opened_as_typed(typed, files, opened):
    vm = ViewerViewModel(lambda _obj: small_demo(), file_exists=lambda path: path in files)
    assert vm.load_path(typed) and vm.source_path == opened


# ---- the banner about a TOF profile that could not be read (#226) ----------------------------------------------
def _vm_whose_tof_profile_failed(monkeypatch):
    vm, _ = make_vm()
    read = ProjDataset.tof_profile

    def fail(*_args):
        raise OSError("disk went away")

    monkeypatch.setattr(ProjDataset, "tof_profile", fail)
    vm.pane.hover_at(0, 5)
    assert vm.error == vm.status == "TOF profile unavailable: disk went away"
    vm.pane.hover_at(1, 5)  # fails again
    assert vm.pane.tof_profile is None and vm.error is not None
    monkeypatch.setattr(ProjDataset, "tof_profile", read)
    return vm


def test_the_error_about_a_tof_profile_goes_once_one_is_read(monkeypatch):
    vm = _vm_whose_tof_profile_failed(monkeypatch)
    vm.pane.hover_at(1, 5)
    assert vm.pane.tof_profile is not None
    assert vm.error is None and "unavailable" not in vm.status


def test_a_dismissed_error_about_a_tof_profile_leaves_the_status_too(monkeypatch):
    vm = _vm_whose_tof_profile_failed(monkeypatch)
    vm.clear_error()
    vm.pane.hover_at(1, 5)
    assert vm.error is None and vm.status == f"Loaded {vm.source_label}"


def test_a_tof_profile_that_is_read_leaves_other_messages(monkeypatch):
    vm = _vm_whose_tof_profile_failed(monkeypatch)
    vm.report_error("Could not save the image")
    vm.pane.hover_at(1, 5)
    assert vm.pane.tof_profile is not None
    assert vm.error == vm.status == "Could not save the image"


def test_a_newer_status_stays_when_the_tof_profile_is_read(monkeypatch):
    vm = _vm_whose_tof_profile_failed(monkeypatch)
    vm.pane.click_at(1, 5)
    assert vm.error is None and vm.status.startswith("Profiles frozen")


def test_a_stir_file_in_a_long_folder_is_headed_with_its_name():
    vm = ViewerViewModel(source_factory=lambda obj: open_stir_source(obj, gateway=FakeGateway()))
    folder = "/archive/" + "reconstruction/" * 8
    for name in ("scan_a.hs", "scan_b.hs"):
        path = folder + name
        assert vm.load(path)
        assert vm.pane.title == vm.source_label == name and vm.window_title.endswith(f" - {name}")
        assert vm.pane.title_path == path and f"Source:      {path}\n" in vm.pane.info_text
    assert vm.load(object()) and vm.pane.title == "wrapped" and vm.pane.title_path == ""


def test_the_path_follows_when_a_file_of_the_same_name_is_opened():
    vm = ViewerViewModel(source_factory=lambda obj: open_stir_source(obj, gateway=FakeGateway()))
    assert vm.load("/patient_1/scan.hs") and vm.load("/patient_2/scan.hs")
    assert vm.pane.title == "scan.hs" and vm.pane.title_path == "/patient_2/scan.hs"


# ---- the banner about a slice or a global range that could not be read (#444) ----------------------------------
def _vm_whose_slice_failed() -> ViewerViewModel:
    src = CountingSource(small_demo())
    vm, _ = make_vm(src)
    src.fail = True
    vm.pane.set_value("segment", 1)
    assert vm.error == vm.status == "Could not read the slice: disk went away"
    vm.pane.set_value("segment", 1)  # fails again
    assert vm.error is not None
    src.fail = False
    return vm


def test_the_error_about_a_slice_goes_once_one_is_read():
    vm = _vm_whose_slice_failed()
    vm.pane.set_value("segment", 1)
    assert vm.error is None and vm.status == f"Loaded {vm.source_label}"


def test_a_dismissed_error_about_a_slice_leaves_the_status_too():
    vm = _vm_whose_slice_failed()
    vm.clear_error()
    vm.pane.set_value("segment", 1)
    assert vm.error is None and vm.status == f"Loaded {vm.source_label}"


def test_a_slice_that_is_read_leaves_other_messages():
    vm = _vm_whose_slice_failed()
    vm.report_error("Could not save the image")
    vm.pane.set_value("segment", 1)
    assert vm.error == vm.status == "Could not save the image"


def test_a_slice_whose_tof_profile_fails_shows_that_error_instead(monkeypatch):
    vm = _vm_whose_slice_failed()
    vm.pane.hover_at(0, 5)

    def fail(*_args):
        raise OSError("disk went away")

    monkeypatch.setattr(ProjDataset, "tof_profile", fail)
    vm.pane.set_value("segment", 1)
    assert vm.error == vm.status == "TOF profile unavailable: disk went away"


def test_the_error_about_the_global_range_goes_once_it_is_read():
    src = CountingSource(small_demo())
    vm, _ = make_vm(src)
    src.fail = True
    lock_global_range(vm.pane)
    assert vm.error == vm.status == "Could not compute the global range: disk went away"
    src.fail = False
    vm.pane.step("view", 1)
    vm.pane.lock_global_range()
    vm.pane.cancel_global_range()
    assert "global range" in need(vm.error)  # neither has shown that the whole data set can be read
    lock_global_range(vm.pane)
    assert vm.error is None and vm.status.startswith("Colour levels locked at")


def test_a_row_says_which_steps_are_possible():
    vm, _ = make_vm()
    pane = vm.pane

    def steps(value: int) -> tuple[bool, bool]:
        pane.set_value("tof", value)
        row = pane.dimension("tof")
        return row.can_step_back, row.can_step_forward

    assert [steps(value) for value in (0, 2, 4)] == [(False, True), (True, True), (True, False)]
    pane.set_tof_mode(TofDisplay.SUM)  # no single bin to step from
    row = pane.dimension("tof")
    assert not row.can_step_back and not row.can_step_forward
