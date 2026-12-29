# SPDX-License-Identifier: Apache-2.0
"""Phase 3 of #36: the slice toolbar's rows and per-axis playback, without Qt."""

import numpy as np
import pytest

from fakes import CountingSource, non_tof_source, shifted_tof_source, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceMode, TofMode
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import (
    ImageType,
    PlayMode,
    TofDisplay,
    ViewerViewModel,
    next_play_value,
)
from pet_projection_data_visualization.viewmodel.toolbar_axes import play_blocker, toolbar_axes


def make_vm(source=None):
    vm = ViewerViewModel(source_factory=as_is)
    assert vm.load(source or small_demo())
    return vm


def ticks(vm, n, dim):
    seen = []
    for _ in range(n):
        vm.pane.tick()
        seen.append(vm.pane._selection.get(dim))
    return seen


# ---- one step ------------------------------------------------------------------------------------------
def test_loop_wraps_round_in_both_directions():
    assert next_play_value(3, 0, 4, 1, PlayMode.LOOP) == (4, 1)
    assert next_play_value(4, 0, 4, 1, PlayMode.LOOP) == (0, 1)
    assert next_play_value(0, 0, 4, -1, PlayMode.LOOP) == (4, -1)
    assert next_play_value(-3, -3, 3, 1, PlayMode.LOOP) == (-2, 1)


def test_bounce_turns_round_at_each_end():
    assert next_play_value(3, 0, 4, 1, PlayMode.BOUNCE) == (4, 1)
    assert next_play_value(4, 0, 4, 1, PlayMode.BOUNCE) == (3, -1)
    assert next_play_value(0, 0, 4, -1, PlayMode.BOUNCE) == (1, 1)
    assert next_play_value(0, 0, 1, 1, PlayMode.BOUNCE) == (1, 1)
    assert next_play_value(1, 0, 1, 1, PlayMode.BOUNCE) == (0, -1)


@pytest.mark.parametrize("mode", list(PlayMode))
def test_a_single_value_stays_and_out_of_range_values_are_clamped_first(mode):
    assert next_play_value(5, 2, 2, 1, mode) == (2, 1)
    assert next_play_value(99, 0, 4, 1, mode)[0] == (0 if mode is PlayMode.LOOP else 3)


# ---- which rows, and what can play ----------------------------------------------------------------------
@pytest.mark.parametrize(
    ("mode", "fixed"),
    [(SliceMode.SINOGRAM, "axial"), (SliceMode.VIEWGRAM, "view"), (SliceMode.TANGENTIAL, "tangential")],
)
@pytest.mark.parametrize(("source", "tof"), [(small_demo, True), (non_tof_source, False)], ids=["tof", "non-tof"])
def test_toolbar_axes_per_image_type(mode, fixed, source, tof):
    info = source().info
    sel = Selection.initial(info).with_slice_mode(mode)
    assert toolbar_axes(info, sel) == ("segment", fixed) + (("tof",) if tof else ())
    image_axes = {"axial", "view", "tangential"} - {fixed}
    for dim in image_axes:
        assert "axis of the image" in need(play_blocker(info, sel, dim))


@pytest.mark.parametrize("tof_mode", [TofMode.SUM, TofMode.MEAN, TofMode.MAX])
def test_tof_cannot_play_while_collapsed_and_the_reason_names_the_mode(tof_mode):
    info = small_demo().info
    sel = Selection.initial(info).with_tof_mode(tof_mode)
    reason = play_blocker(info, sel, "tof")
    assert reason is not None and tof_mode.name.capitalize() in reason and "Bin" in reason
    assert play_blocker(info, sel, "segment") is None and play_blocker(info, sel, "axial") is None
    assert play_blocker(info, sel.with_tof_mode(TofMode.BIN), "tof") is None


def test_collapsing_tof_keeps_the_tof_row_with_its_play_disabled():
    vm = make_vm()
    vm.pane.set_tof_mode(TofDisplay.MEAN)
    tof = vm.pane.dimension("tof")
    assert not tof.can_play and not tof.enabled and "Mean" in tof.play_tip
    vm.pane.toggle_play_axis("tof")
    assert not vm.pane.playing


# ---- one axis at a time ------------------------------------------------------------------------------------
def test_a_rows_play_button_plays_its_axis_and_pressing_it_again_pauses():
    vm = make_vm()
    vm.pane.toggle_play_axis("segment")
    assert vm.pane.playing and vm.pane.play_axis == "segment"
    assert [r.name for r in vm.pane.axis_rows if r.playing] == ["segment"]
    assert ticks(vm, 3, "segment") == [1, -1, 0]  # segments -1..1, from 0, looping
    vm.pane.toggle_play_axis("segment")
    assert not vm.pane.playing and vm.pane.play_axis is None


def test_pressing_another_rows_play_switches_to_that_axis():
    vm = make_vm()
    vm.pane.toggle_play_axis("tof")
    tof = need(vm.pane._selection).tof
    vm.pane.toggle_play_axis("axial")
    assert vm.pane.play_axis == "axial" and [r.name for r in vm.pane.axis_rows if r.playing] == ["axial"]
    axial = need(vm.pane._selection).axial
    vm.pane.tick()
    assert (
        need(vm.pane._selection).axial == axial + 1 and need(vm.pane._selection).tof == tof
    )  # only the playing axis moves


def test_space_plays_and_pauses_the_axis_played_last():
    vm = make_vm()
    assert vm.pane.play_target == "tof"  # TOF data: TOF first, as before
    vm.pane.toggle_play_axis("segment")
    vm.pane.toggle_play()  # Space pauses ...
    assert not vm.pane.playing
    vm.pane.toggle_play()  # ... and plays the segment again, not TOF
    assert vm.pane.play_axis == "segment"
    assert vm.pane.playing and vm.pane.play_noun == "segment"


def test_space_falls_back_when_the_last_axis_became_an_image_axis():
    vm = make_vm()
    vm.pane.toggle_play_axis("axial")
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)  # axial is now an axis of the image
    assert not vm.pane.playing and vm.pane.play_target == "tof"
    vm = make_vm(non_tof_source())
    vm.pane.toggle_play_axis("axial")
    vm.pane.set_slice_mode(ImageType.TANGENTIAL)
    assert not vm.pane.playing and vm.pane.play_target == "tangential"
    assert vm.pane.play_noun == "tangential position"


def test_changing_the_image_type_keeps_tof_and_segment_playing():
    vm = make_vm()
    vm.pane.toggle_play_axis("segment")
    vm.pane.set_slice_mode(ImageType.TANGENTIAL)
    assert vm.pane.play_axis == "segment"
    vm.pane.toggle_play_axis("tof")
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    assert vm.pane.play_axis == "tof"


def test_collapsing_tof_stops_tof_but_not_another_axis():
    vm = make_vm()
    vm.pane.toggle_play_axis("tof")
    vm.pane.set_tof_mode(TofDisplay.SUM)
    assert not vm.pane.playing
    vm.pane.toggle_play_axis("axial")
    vm.pane.set_tof_mode(TofDisplay.MAX)
    assert vm.pane.play_axis == "axial" and vm.pane.can_play


def test_space_plays_the_fixed_axis_while_tof_is_summed():
    """The toolbar said "Space plays the TOF bin", and Space did nothing (#513)."""
    vm = make_vm()
    for last in (None, "tof"):
        if last is not None:
            vm.pane.toggle_play_axis(last)
        vm.pane.set_tof_mode(TofDisplay.SUM)
        assert vm.pane.can_play and vm.pane.play_target == "axial" and vm.pane.play_noun == "axial position"
        vm.pane.toggle_play()
        assert vm.pane.play_axis == "axial"
        vm.pane.toggle_play()
        vm.pane._last_play_axis = last
        vm.pane.set_tof_mode(TofDisplay.BIN)
        assert vm.pane.play_target == "tof" and vm.pane.play_noun == "TOF bin"


def test_playing_the_segment_keeps_the_axial_position_in_range():
    vm = make_vm()
    vm.pane.set_value("axial", 7)  # the last axial position of segment 0
    vm.pane.toggle_play_axis("segment")
    for _ in range(6):
        vm.pane.tick()
        lo, hi = vm.pane.dimension("axial").lo, vm.pane.dimension("axial").hi
        assert lo <= need(vm.pane._selection).axial <= hi


def test_bounce_plays_back_and_forth():
    vm = make_vm()
    vm.pane.set_play_mode(PlayMode.BOUNCE)
    vm.pane.toggle_play_axis("tof")  # TOF bins 0..4, from 2
    assert ticks(vm, 8, "tof") == [3, 4, 3, 2, 1, 0, 1, 2]


@pytest.mark.parametrize(
    ("lo", "hi", "mode", "expected"),
    [
        (-2, 2, PlayMode.LOOP, [1, 2, -2, -1, 0, 1]),  # from 0
        (-2, 1, PlayMode.LOOP, [0, 1, -2, -1, 0]),  # from -1
        (-2, 2, PlayMode.BOUNCE, [1, 2, 1, 0, -1, -2, -1, 0]),
        (-2, 1, PlayMode.BOUNCE, [0, 1, 0, -1, -2, -1]),
    ],
)
def test_playing_negative_tof_bins_shows_each_bin_in_turn(lo, hi, mode, expected):
    """STIR numbers TOF bins around zero."""
    source = shifted_tof_source(lo, tof_bins=hi - lo + 1)
    vm = make_vm(source)
    pane = vm.pane
    assert pane.tof_range == (lo, hi)
    pane.set_play_mode(mode)
    pane.toggle_play_axis("tof")
    for tof in expected:
        assert ticks(vm, 1, "tof") == [tof]
        sel = need(pane._selection)
        # the demo keeps its segments by position: the first bin is number ``lo``
        data = source._data[sel.segment]
        assert isinstance(data, np.ndarray)
        sinogram = data[tof - lo, :, sel.axial - source.info.axial_range(sel.segment)[0], :]
        np.testing.assert_array_equal(need(pane.image).data, sinogram)


def test_a_new_play_starts_forwards_even_after_bouncing_back():
    vm = make_vm()
    vm.pane.set_play_mode(PlayMode.BOUNCE)
    vm.pane.toggle_play_axis("tof")
    ticks(vm, 3, "tof")  # 3, 4, 3: going down
    vm.pane.toggle_play_axis("tof")
    vm.pane.toggle_play_axis("tof")
    assert ticks(vm, 1, "tof") == [4]


def test_loading_a_new_data_set_stops_playback_and_forgets_the_last_axis():
    vm = make_vm()
    vm.pane.toggle_play_axis("segment")
    vm.load(small_demo())
    assert not vm.pane.playing and vm.pane.play_target == "tof"


def test_choosing_loop_on_the_way_back_plays_forwards():
    vm = make_vm()
    vm.pane.set_play_mode(PlayMode.BOUNCE)
    vm.pane.toggle_play_axis("tof")
    assert ticks(vm, 3, "tof") == [3, 4, 3]
    vm.pane.set_play_mode(PlayMode.LOOP)
    assert ticks(vm, 3, "tof") == [4, 0, 1]


def test_playing_the_segments_gives_the_axial_position_back():
    """Review finding: the shorter segments clamp the axial position; it stayed clamped in the longer ones."""
    vm = make_vm()
    pane = vm.pane
    pane.set_value("segment", 0)
    last = pane.dimension("axial").hi
    pane.set_value("axial", last)
    pane.toggle_play_axis("segment")
    count = pane.dimension("segment").hi - pane.dimension("segment").lo + 1
    assert ticks(vm, count, "segment")[-1] == 0 and need(pane._selection).axial == last
    pane.set_value("axial", 1)  # the user moves it while the segments play
    ticks(vm, count, "segment")
    assert need(pane._selection).axial == 1


def test_stepping_through_the_segments_by_hand_gives_the_axial_position_back():
    pane = make_vm().pane
    pane.set_value("segment", 0)
    last = pane.dimension("axial").hi
    pane.set_value("axial", last)
    pane.step("segment", 1)
    clamped = need(pane._selection).axial
    assert clamped < last
    pane.step("segment", 5)  # already at the last segment: nothing changes
    assert need(pane._selection).axial == clamped
    pane.step("segment", -1)
    assert need(pane._selection).axial == last


def test_an_axial_position_chosen_on_a_short_segment_is_kept():
    pane = make_vm().pane
    pane.set_value("segment", 0)
    pane.set_value("axial", pane.dimension("axial").hi)
    pane.set_value("segment", 1)
    chosen = need(pane._selection).axial - 1
    pane.set_value("axial", chosen)
    pane.set_value("segment", 0)
    assert need(pane._selection).axial == chosen


def test_an_axial_position_chosen_again_on_a_short_segment_is_kept():
    """Away and back to the clamped position: only the user's steps tell it from the remembered one."""
    pane = make_vm().pane
    pane.set_value("segment", 0)
    pane.set_value("axial", pane.dimension("axial").hi)
    pane.set_value("segment", 1)
    clamped = need(pane._selection).axial
    pane.step("axial", -1)
    pane.step("axial", 1)
    pane.set_value("segment", 0)
    assert need(pane._selection).axial == clamped


def test_a_new_data_set_forgets_the_axial_position_of_the_old_one():
    vm = make_vm()
    pane = vm.pane
    pane.set_value("segment", 0)
    pane.set_value("axial", pane.dimension("axial").hi)
    pane.set_value("segment", 1)
    assert vm.load(small_demo())
    assert pane._wanted_axial is None
    initial = need(pane._selection).axial
    pane.step("segment", 1)
    pane.step("segment", -1)
    assert need(pane._selection).axial == initial


def test_pausing_on_a_short_segment_does_not_lose_the_axial_position():
    vm = make_vm()
    pane = vm.pane
    pane.set_value("segment", 0)
    last = pane.dimension("axial").hi
    pane.set_value("axial", last)
    pane.toggle_play_axis("segment")
    ticks(vm, 1, "segment")
    assert need(pane._selection).axial < last
    pane.toggle_play()
    pane.toggle_play()
    while need(pane._selection).segment != 0:
        pane.tick()
    assert need(pane._selection).axial == last


def test_playing_again_does_not_bring_back_an_axial_position_the_user_replaced():
    """Both positions clamp to the same one on a short segment, which hid the change."""
    vm = make_vm()
    pane = vm.pane
    pane.set_value("segment", 0)
    last = pane.dimension("axial").hi
    pane.set_value("axial", last)
    pane.toggle_play_axis("segment")
    ticks(vm, 1, "segment")
    pane.set_playing(False)
    pane.set_value("segment", 0)
    pane.set_value("axial", last - 1)
    pane.set_value("segment", 1)
    assert need(pane._selection).axial < last - 1
    pane.toggle_play_axis("segment")
    while need(pane._selection).segment != 0:
        pane.tick()
    assert need(pane._selection).axial == last - 1  # not last


def test_a_new_file_does_not_take_over_the_axial_position_of_the_last_one():
    vm = make_vm()
    pane = vm.pane
    pane.set_value("axial", 5)
    pane.toggle_play_axis("segment")
    pane.tick()  # from here on position 5 comes back in every segment that has it
    # position 5 would end up at the only one of segment 0, which hides it until the next segment
    assert vm.load(ArraySource({0: np.ones((4, 1, 5)), 1: np.ones((4, 8, 5))}))
    pane.toggle_play_axis("segment")
    pane.tick()
    assert (need(pane._selection).segment, need(pane._selection).axial) == (1, 0)


def test_playing_the_axial_positions_moves_where_the_segments_start_from():
    vm = make_vm()
    pane = vm.pane
    pane.set_value("segment", 0)
    pane.set_value("axial", pane.dimension("axial").hi)
    pane.toggle_play_axis("segment")
    ticks(vm, 1, "segment")
    clamped, axial = need(pane._selection).axial, pane.dimension("axial")
    pane.toggle_play_axis("axial")
    assert ticks(vm, axial.hi - axial.lo + 1, "axial")[-1] == clamped  # once round, back at the same position
    pane.toggle_play_axis("segment")
    while need(pane._selection).segment != 0:
        pane.tick()
    assert need(pane._selection).axial == clamped


def test_an_unreadable_profile_stops_playback(monkeypatch):
    """The image of the bin on screen reads fine, so nothing else would stop it: the same error at every step."""
    from pet_projection_data_visualization.model import ProjDataset

    def unreadable(self, *args, **kwargs):
        raise OSError("bad bin")

    vm = make_vm()
    vm.pane.hover_at(0, 3)
    vm.pane.toggle_play_axis("axial")
    ticks(vm, 1, "axial")
    assert vm.pane.playing
    monkeypatch.setattr(ProjDataset, "tof_profile", unreadable)
    axial = ticks(vm, 1, "axial")[0]
    assert not vm.pane.playing and "bad bin" in vm.error
    assert not any(row.playing for row in vm.pane.axis_rows)
    vm.clear_error()
    assert ticks(vm, 2, "axial") == [axial, axial] and vm.error is None


def test_playing_the_segments_summed_over_tof_reduces_each_segment_once():
    """The raw bins do not fit in the cache, their sums do."""
    source = CountingSource(small_demo(num_segments=11))
    info = source.info
    vm = make_vm(source)
    pane = vm.pane
    raw = 4 * int(np.prod(info.expected_shape(0))) * info.num_tof_bins * info.num_segments
    pane.show_dataset(ProjDataset(source, cache_bytes=raw // 4))
    pane.set_tof_mode(TofDisplay.SUM)
    pane.toggle_play_axis("segment")
    ticks(vm, info.num_segments, "segment")
    reads = source.reads
    ticks(vm, info.num_segments, "segment")
    assert source.reads == reads
