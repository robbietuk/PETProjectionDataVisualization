# SPDX-License-Identifier: Apache-2.0
"""What the profile plots read (#36, phase 5), in every image type and TOF mode, without Qt: the TOF
profile (and its context mode while TOF is collapsed), the Row | Column | Free line profile with its
per-TOF-bin overlay, and click to freeze, Esc to release."""

import gc
import weakref
from dataclasses import replace

import numpy as np
import pytest

from fakes import CountingSource, SinogramCountingSource, non_tof_source, small_demo
from helpers import lock_global_range, need
from pet_projection_data_visualization.model import ProjDataset, SliceMode, TofMode
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import (
    ImageType,
    LevelMode,
    LineMode,
    ProjectionPaneViewModel,
    TofDisplay,
)
from pet_projection_data_visualization.viewmodel.profiles import (
    TofProfile,
    default_free_line,
    fit_free_line,
    keep_free_line_inside,
    line_axis_names,
)

MODES = list(SliceMode)
TOF_MODES = list(TofMode)


def _pane(source=None):
    status = []
    pane = ProjectionPaneViewModel(on_status=status.append)
    pane.show_dataset(ProjDataset(source or small_demo()))
    return pane, status


def _centre(pane: ProjectionPaneViewModel):
    """Axis coordinates of a pixel inside the image, and its (row, col)."""
    im = pane.image
    rows, cols = need(pane._dataset).slice(need(pane._selection)).shape
    row, col = rows // 3, cols // 2
    return (need(im).x0 + 0.5 + col, need(im).y0 + 0.5 + row), (row, col)


def _lor(pane: ProjectionPaneViewModel, row, col):
    image = need(pane._dataset).slice(need(pane._selection))
    lor = {d: need(pane._selection).get(d) for d in ("segment", "view", "axial", "tangential")}
    lor.update(image.indices_at(row, col))
    return lor


def _tof_counts(pane: ProjectionPaneViewModel, lor: dict[str, int]) -> tuple[float, ...]:
    return tuple(need(pane._dataset).tof_profile(lor["segment"], lor["view"], lor["axial"], lor["tangential"]))


# ---- line profile: Row and Column ------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
@pytest.mark.parametrize("tof_mode", TOF_MODES)
def test_row_and_column_read_the_displayed_image_through_the_cursor(slice_mode, tof_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(tof_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    image = need(pane._dataset).slice(need(pane._selection))  # the image as displayed (bin or Sum/Mean/Max)
    prof = pane.line_profile
    assert pane.line_mode is LineMode.ROW
    assert need(prof).x_label == image.col_axis and np.allclose(need(prof).y, image.data[row, :])
    assert need(prof).x == tuple(float(image.col_origin + i) for i in range(image.shape[1]))
    pane.set_line_mode(LineMode.COLUMN)
    prof = pane.line_profile
    assert need(prof).x_label == image.row_axis and np.allclose(need(prof).y, image.data[:, col])
    assert need(prof).overlay == ()


@pytest.mark.parametrize(
    ("slice_mode", "row_name", "column_name"),
    [
        (SliceMode.SINOGRAM, "along tangential", "along view"),
        (SliceMode.VIEWGRAM, "along tangential", "along axial"),
        (SliceMode.TANGENTIAL, "along axial", "along view"),
    ],
)
def test_row_and_column_are_named_for_the_image_type(slice_mode, row_name, column_name):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    assert pane.line_axis_names == (row_name, column_name)
    assert line_axis_names(need(pane._dataset).slice(need(pane._selection))) == (row_name, column_name)


def test_the_default_line_profile_runs_along_tangential():
    pane, _ = _pane()
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    assert pane.line_mode is LineMode.ROW and need(pane.line_profile).x_label == "tangential"
    assert "along tangential at view" in need(pane.line_profile).title


@pytest.mark.parametrize("slice_mode", MODES)
def test_the_profile_says_where_its_line_lies_on_the_image(slice_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    image = need(pane._dataset).slice(need(pane._selection))
    rows, cols = image.shape
    left, top = image.col_origin - 0.5, image.row_origin - 0.5  # the image's edges, in axis coordinates
    centre_x, centre_y = float(image.col_origin + col), float(image.row_origin + row)
    assert need(pane.line_profile).path == (left, centre_y, left + cols, centre_y)  # Row: across, through the pixel
    pane.set_line_mode(LineMode.COLUMN)
    assert need(pane.line_profile).path == (centre_x, top, centre_x, top + rows)  # Column: down, through the pixel
    pane.hover_at(x + 2, y + 1)  # it follows the cursor
    assert need(pane.line_profile).path == (centre_x + 2, top, centre_x + 2, top + rows)
    pane.click_at(x + 2, y + 1)
    pane.hover_at(x, y)  # frozen: it stays
    assert need(pane.line_profile).path == (centre_x + 2, top, centre_x + 2, top + rows)
    pane.set_line_mode(LineMode.FREE)
    assert need(pane.line_profile).path == pane.free_line


def test_no_cursor_no_row_profile_and_off_image_keeps_the_last_one():
    pane, _ = _pane()
    assert pane.line_profile is None and pane.tof_profile is None
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    shown = pane.line_profile
    pane.hover_at(1e6, 1e6)  # off the image (e.g. over the axes)
    assert pane.line_profile is shown


# ---- line profile: Free -------------------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
def test_free_starts_with_a_line_across_the_image_and_reads_along_it(slice_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_line_mode(LineMode.FREE)
    image = need(pane._dataset).slice(need(pane._selection))
    assert pane.free_line == default_free_line(image)
    prof = pane.line_profile  # no cursor needed
    assert (
        need(prof).x_label == "distance (bins)"
        and need(prof).x[0] == 0.0
        and len(need(prof).x) == len(need(prof).y) >= 2
    )
    x0, y0, x1, y1 = pane.free_line
    assert need(prof).x[-1] == pytest.approx(np.hypot(x1 - x0, y1 - y0))


def test_a_free_line_along_a_row_gives_the_row_values():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    image = need(pane._dataset).slice(need(pane._selection))
    row = 4
    y = image.row_origin + row
    pane.set_free_line(image.col_origin, y, image.col_origin + image.shape[1] - 1, y)
    prof = pane.line_profile
    assert np.allclose(need(prof).y, image.data[row, :]) and np.allclose(need(prof).x, range(image.shape[1]))


def test_the_free_line_is_ignored_outside_free_mode_and_reset_for_another_image_type():
    pane, _ = _pane()
    pane.set_free_line(0, 0, 3, 3)
    assert pane.free_line is None  # Row mode: no free line
    pane.set_line_mode(LineMode.FREE)
    pane.set_free_line(-5.0, 1.0, 5.0, 9.0)
    pane.set_value("axial", need(pane._selection).axial + 1)  # same image axes: the line stays
    assert pane.free_line == (-5.0, 1.0, 5.0, 9.0)
    pane.set_slice_mode(ImageType.VIEWGRAM)  # other axes: a line across the new image
    assert pane.free_line == default_free_line(need(pane._dataset).slice(need(pane._selection)))
    pane.set_free_line(float("nan"), 0, 1, 1)  # rejected
    assert pane.free_line == default_free_line(need(pane._dataset).slice(need(pane._selection)))
    pane.set_line_mode(LineMode.ROW)
    assert pane.free_line is None


# ---- per-TOF-bin overlay --------------------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
@pytest.mark.parametrize("line_mode", list(LineMode))
def test_the_overlay_has_one_curve_per_tof_bin_along_the_same_line(slice_mode, line_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(TofDisplay.SUM)
    pane.set_line_mode(line_mode)
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    pane.set_show_tof_overlay(True)
    prof = pane.line_profile
    info = need(pane._dataset).info
    assert need(prof).overlay_bins == tuple(info.tof_bins) and len(need(prof).overlay) == info.num_tof_bins
    assert all(len(curve) == len(need(prof).x) for curve in need(prof).overlay)
    assert np.allclose(
        np.nansum(need(prof).overlay, axis=0), np.nan_to_num(need(prof).y), rtol=1e-4
    )  # the bins sum to Sum
    sel = need(pane._selection)
    one_bin = need(pane._dataset).slice(replace(sel, tof_mode=TofMode.BIN, tof=info.min_tof + 1))
    if line_mode is not LineMode.FREE:
        _, (row, col) = _centre(pane)
        expected = one_bin.data[row, :] if line_mode is LineMode.ROW else one_bin.data[:, col]
        assert np.allclose(need(prof).overlay[1], expected)


def test_no_overlay_for_non_tof_data():
    pane, _ = _pane(non_tof_source())
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    pane.set_show_tof_overlay(True)
    assert pane.line_profile is not None and pane.line_profile.overlay == () and pane.tof_profile is None


# ---- TOF profile and its context mode ---------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
def test_a_single_bin_marks_the_bin_and_has_no_context(slice_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    lor = _lor(pane, row, col)
    prof = pane.tof_profile
    expected = need(pane._dataset).tof_profile(lor["segment"], lor["view"], lor["axial"], lor["tangential"])
    assert np.allclose(need(prof).y, expected) and need(prof).context == "" and need(prof).reference is None
    assert pane.tof_marker == need(pane._selection).tof


@pytest.mark.parametrize("slice_mode", MODES)
@pytest.mark.parametrize(
    ("tof_mode", "reduce"), [(TofMode.SUM, np.sum), (TofMode.MEAN, np.mean), (TofMode.MAX, np.max)]
)
def test_collapsed_tof_shows_the_bins_as_context_with_the_collapsed_value(slice_mode, tof_mode, reduce):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(tof_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    prof = pane.tof_profile
    assert pane.tof_marker is None
    assert need(prof).reference == pytest.approx(float(reduce(need(prof).y)))
    shown = need(pane._dataset).slice(need(pane._selection)).data[row, col]
    assert need(prof).reference == pytest.approx(float(shown), rel=1e-5)  # the value the image shows
    how = tof_mode.name.capitalize()
    assert (
        need(prof).context.startswith("TOF bins at this LOR") and f"the image shows their {how}" in need(prof).context
    )


# ---- click to freeze, Esc to release -------------------------------------------------------------------------
def test_a_click_freezes_both_profiles_while_the_cursor_moves():
    pane, status = _pane()
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    pane.click_at(x, y)
    assert pane.frozen_at == (x, y) and "frozen" in status[-1]
    tof, line = pane.tof_profile, pane.line_profile
    pane.hover_at(x + 3, y + 2)
    assert pane.tof_profile == tof and pane.line_profile == line
    assert pane.readout and dict(pane.readout)["Tangential"] == str(int(x + 3))  # the readout still follows


def test_the_frozen_lor_is_named_until_it_is_released():
    pane, status = _pane()
    assert pane.frozen_text == ""
    pane.toggle_freeze()
    assert pane.frozen_text == status[-1] and pane.frozen_text.startswith("Profiles frozen at segment 0, view ")
    pane.release_freeze()
    assert pane.frozen_text == "" and status[-1] == "Profiles follow the cursor"
    pane.toggle_freeze()
    pane.show_dataset(ProjDataset(small_demo()))
    assert pane.frozen_text == ""


def test_frozen_profiles_keep_their_lor_while_the_slice_changes():
    pane, _ = _pane()
    (x, y), (row, col) = _centre(pane)
    pane.click_at(x, y)
    lor = _lor(pane, row, col)
    tof = pane.tof_profile
    pane.set_value("axial", need(pane._selection).axial + 1)  # another sinogram
    assert need(pane.tof_profile).y == need(tof).y and pane.frozen_at == (x, y)  # the same LOR
    image = need(pane._dataset).slice(need(pane._selection))
    assert np.allclose(need(pane.line_profile).y, image.data[row, :])  # the same row, in the new slice
    pane.set_slice_mode(ImageType.VIEWGRAM)  # x tangential, y axial
    assert pane.frozen_at == (float(lor["tangential"]), float(lor["axial"]))
    assert need(pane.tof_profile).y == need(tof).y


def _pane_without_cache_room():
    source = SinogramCountingSource(small_demo())
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source, cache_bytes=0))
    return pane, source


@pytest.mark.parametrize("frozen", [False, True])
@pytest.mark.parametrize("slice_mode", list(ImageType))
def test_playing_the_tof_bins_reads_nothing_for_the_profile(slice_mode, frozen):
    pane, source = _pane_without_cache_room()
    pane.set_slice_mode(slice_mode)
    (x, y), (row, col) = _centre(pane)
    (pane.click_at if frozen else pane.hover_at)(x, y)
    lor, tof = _lor(pane, row, col), pane.tof_profile
    planes = source.sinogram_reads, source.viewgram_reads
    pane.toggle_play_axis("tof")
    for _ in range(source.info.num_tof_bins + 1):
        reads = source.reads
        pane.tick()
        # a tangential slice needs the segment of its bin; the others are among the planes of the profile
        assert source.reads == reads + (slice_mode is ImageType.TANGENTIAL)
        assert pane.tof_profile == tof and pane.tof_marker == need(pane._selection).tof
        assert need(pane.line_profile).y  # still follows the image
    assert pane.playing and (source.sinogram_reads, source.viewgram_reads) == planes
    assert need(tof).y == _tof_counts(pane, lor)


def test_moving_over_a_viewgram_reads_each_tof_bin_once():
    pane, source = _pane_without_cache_room()
    pane.set_slice_mode(ImageType.VIEWGRAM)
    dataset, view = need(pane._dataset), need(pane._selection).view
    reads, (first, last), bins = source.reads, source.info.axial_range(0), source.info.tof_bins
    sinograms, viewgrams = source.sinogram_reads, source.viewgram_reads
    for axial in range(first, last + 1):
        pane.hover_at(axial % 3, axial)
        column = axial % 3 - source.info.min_tangential
        want = tuple(source.inner.get_segment(0, k)[view, axial - first, column] for k in bins)
        assert need(pane.tof_profile).y == want
    assert last - first > 3 and dataset.info.is_tof
    assert (source.reads, source.sinogram_reads) == (reads, sinograms)
    assert source.viewgram_reads - viewgrams <= source.info.num_tof_bins


def test_the_kept_tof_profile_is_replaced_when_what_it_shows_changes():
    pane, _ = _pane_without_cache_room()
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    first = need(pane.tof_profile)
    pane.set_tof_mode(TofDisplay.SUM)
    assert need(pane.tof_profile).reference == pytest.approx(sum(first.y))
    pane.set_tof_mode(TofDisplay.BIN)
    assert pane.tof_profile == first
    pane.step("axial", 1)
    assert need(pane.tof_profile).y == _tof_counts(pane, _lor(pane, row, col))
    pane.show_dataset(ProjDataset(small_demo(seed=7), cache_bytes=0))
    assert pane.tof_profile is None
    pane.hover_at(x, y)
    assert need(pane.tof_profile).y == _tof_counts(pane, _lor(pane, row, col)) != first.y


def test_the_tof_profile_comes_back_when_it_is_shown_again():
    pane, _ = _pane_without_cache_room()
    pane.hover_at(*_centre(pane)[0])
    before = need(pane.tof_profile)
    pane.set_show_tof_profile(False)
    assert pane.tof_profile is None
    pane.set_show_tof_profile(True)
    assert pane.tof_profile == before


def test_a_frozen_tof_profile_says_when_the_image_moves_to_another_slice():
    pane, _ = _pane_without_cache_room()
    pane.set_tof_mode(TofDisplay.SUM)
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    assert "another slice" not in need(pane.tof_profile).context
    pane.step("axial", 1)
    assert "another slice" in need(pane.tof_profile).context


def test_esc_or_another_click_releases_the_profiles():
    pane, status = _pane()
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    pane.release_freeze()
    assert pane.frozen_at is None and "follow the cursor" in status[-1]
    pane.hover_at(x + 1, y)
    assert need(pane.line_profile).title != "" and pane.tof_profile is not None
    pane.click_at(x, y)
    pane.click_at(x + 5, y + 5)  # another click releases
    assert pane.frozen_at is None
    pane.release_freeze()  # nothing frozen: nothing happens


def test_a_click_off_the_image_freezes_nothing():
    pane, _ = _pane()
    pane.click_at(1e6, 1e6)
    assert pane.frozen_at is None


def test_toggle_freeze_is_the_keyboard_click():
    pane, _ = _pane()
    pane.toggle_freeze()  # no cursor: the centre of the image
    im = pane.image
    assert pane.frozen_at is not None
    fx, fy = pane.frozen_at
    assert need(im).x0 < fx < need(im).x0 + need(im).width and need(im).y0 < fy < need(im).y0 + need(im).height
    assert pane.line_profile is not None
    pane.toggle_freeze()
    assert pane.frozen_at is None


def test_toggle_freeze_takes_the_lor_under_the_cursor():
    pane, _ = _pane()
    (x, y), _ = _centre(pane)
    pane.hover_at(x + 2, y)  # not the centre of the image, where it freezes without a cursor
    pane.toggle_freeze()
    assert pane.frozen_at == (x + 2, y)


def test_a_new_data_set_releases_the_freeze_and_the_free_line():
    pane, _ = _pane()
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    pane.set_line_mode(LineMode.FREE)
    pane.set_free_line(-3.0, 0.0, 3.0, 4.0)
    pane.show_dataset(ProjDataset(small_demo()))
    assert pane.frozen_at is None and pane.line_mode is LineMode.FREE
    assert pane.free_line == default_free_line(need(pane._dataset).slice(need(pane._selection)))


def test_frozen_profiles_follow_the_slice_with_the_cursor_on_the_image():
    """Review finding: a cursor resting on the image kept the previous slice's line profile on screen."""
    pane, _ = _pane()
    (x, y), (row, _col) = _centre(pane)
    pane.hover_at(x, y)
    pane.click_at(x, y)
    pane.set_value("axial", need(pane._selection).axial + 1)
    assert np.allclose(need(pane.line_profile).y, need(pane._dataset).slice(need(pane._selection)).data[row, :])
    pane.toggle_play_axis("axial")
    pane.tick()
    assert np.allclose(need(pane.line_profile).y, need(pane._dataset).slice(need(pane._selection)).data[row, :])
    pane.set_tof_mode(TofDisplay.SUM)
    assert "Sum" in need(pane.tof_profile).context and need(pane.tof_profile).reference is not None
    assert np.allclose(need(pane.line_profile).y, need(pane._dataset).slice(need(pane._selection)).data[row, :])


def _fail_tof_profiles(monkeypatch, failures):
    """The next ``failures`` TOF profile reads fail; returns the list of all reads."""
    reads: list[tuple] = []
    read = ProjDataset.tof_profile

    def flaky(self, *lor):
        reads.append(lor)
        if len(reads) <= failures:
            raise OSError("disk went away")
        return read(self, *lor)

    monkeypatch.setattr(ProjDataset, "tof_profile", flaky)
    return reads


def test_a_tof_profile_that_failed_is_read_again_on_the_same_pixel(monkeypatch):
    pane, _ = _pane()
    reads = _fail_tof_profiles(monkeypatch, failures=1)
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    assert pane.tof_profile is None
    pane.hover_at(x + 0.1, y)  # still the same pixel
    assert pane.tof_profile is not None and len(reads) == 2 and reads[0] == reads[1]
    pane.hover_at(x, y)  # it is there now: not read again
    assert len(reads) == 2


def test_a_tof_profile_that_failed_for_a_new_slice_is_reported_once_and_read_again_on_hover(monkeypatch):
    errors: list[str] = []
    pane = ProjectionPaneViewModel(on_error=errors.append)
    pane.show_dataset(ProjDataset(small_demo()))
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    reads = _fail_tof_profiles(monkeypatch, failures=1)
    pane.set_value("axial", need(pane._selection).axial + 1)  # the cursor rests on the image
    assert pane.tof_profile is None and len(reads) == 1 and len(errors) == 1
    pane.hover_at(x, y)
    assert pane.tof_profile is not None and len(reads) == 2 and len(errors) == 1


def test_hovering_does_not_read_a_failed_tof_profile_again_while_frozen(monkeypatch):
    pane, _ = _pane()
    reads = _fail_tof_profiles(monkeypatch, failures=1)
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    pane.hover_at(x, y)
    pane.hover_at(x, y)
    assert len(reads) == 1 and pane.tof_profile is None
    pane.release_freeze()  # reads them again itself
    assert pane.tof_profile is not None


# ---- the plot's controls are off the image: the cursor has left it when they are used -------------------------
def test_changing_the_line_or_overlay_after_the_cursor_left_keeps_the_lor():
    pane, _ = _pane()
    (x, y), (_row, col) = _centre(pane)
    pane.hover_at(x, y)
    pane.hover_leave()
    pane.set_line_mode(LineMode.COLUMN)
    assert np.allclose(need(pane.line_profile).y, need(pane._dataset).slice(need(pane._selection)).data[:, col])
    pane.set_show_tof_overlay(True)
    assert len(need(pane.line_profile).overlay) == 5
    pane.set_value("axial", need(pane._selection).axial + 1)  # no cursor and nothing frozen: no LOR in the new slice
    assert pane.line_profile is None and pane.tof_profile is None


# ---- what the overlay reads -----------------------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
def test_the_overlay_reads_each_bin_once_per_image(slice_mode):
    source = SinogramCountingSource(small_demo())
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source, cache_bytes=1))  # nothing stays cached
    pane.set_slice_mode(slice_mode)
    pane.set_show_line_profile(False)
    pane.set_show_tof_overlay(True)
    (x, y), _ = _centre(pane)
    reads = source.reads
    pane.hover_at(x, y)
    assert source.reads == reads and pane.line_profile is None  # hidden: nothing is read for it
    pane.set_show_line_profile(True)
    assert len(need(pane.line_profile).overlay) == 5
    if slice_mode is SliceMode.SINOGRAM:
        assert source.reads == reads  # single sinograms, not whole segments
    reads = source.reads
    for dx in (1, 2, 3):
        pane.hover_at(x + dx, y + 1)
    assert source.reads == reads and len(need(pane.line_profile).overlay) == 5
    before = need(pane.line_profile).overlay
    pane.set_value(
        need(pane._selection).active_dimension, need(pane._selection).get(need(pane._selection).active_dimension) + 1
    )
    assert need(pane.line_profile).overlay != before  # another image: its own curves


def test_the_overlay_follows_a_new_data_set_of_the_same_shape():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    before = need(pane.line_profile).overlay
    other = small_demo()
    other._data = {segment: 2 * data for segment, data in other._data.items() if isinstance(data, np.ndarray)}
    pane.show_dataset(ProjDataset(other))
    assert np.allclose(need(pane.line_profile).overlay, 2 * np.asarray(before), equal_nan=True)


def test_the_context_does_not_claim_the_image_shows_a_frozen_lor_of_another_slice():
    pane, _ = _pane()
    pane.set_tof_mode(TofDisplay.SUM)
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    assert "the image shows their Sum" in need(pane.tof_profile).context
    pane.set_value("axial", need(pane._selection).axial + 1)
    assert "the image shows" not in need(pane.tof_profile).context and "another slice" in need(pane.tof_profile).context
    pane.set_value("axial", need(pane._selection).axial - 1)
    assert "the image shows their Sum" in need(pane.tof_profile).context


def test_the_context_says_that_a_frozen_lor_is_on_another_segment():
    pane, _ = _pane()
    pane.set_tof_mode(TofDisplay.SUM)
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    axial = need(pane._selection).axial
    pane.set_value("segment", 1)
    assert need(pane._selection).axial == axial  # only the segment differs
    assert "the image shows" not in need(pane.tof_profile).context and "another slice" in need(pane.tof_profile).context


def test_a_free_line_is_cut_along_its_own_direction():
    pane, _ = _pane()
    image = need(pane._dataset).slice(need(pane._selection))  # 12 views x 15 tangential positions, from -7
    left, top = image.col_origin - 0.5, image.row_origin - 0.5
    rows, _cols = image.shape
    inside = (left + 1, top + 1, left + 4, top + 5)
    assert fit_free_line(inside, image) == inside
    assert fit_free_line((left + 2, top + 2, left + 2 + 2 * rows, top + 2 + 2 * rows), image) == pytest.approx(
        (left + 2, top + 2, left + 2 + rows - 2, top + rows)
    )  # at 45 degrees, still at 45 degrees
    for outside in (
        (left + 1, top + rows + 2, left + 1, top + rows + 9),
        (left - 9, top + 1, left - 3, top + 4),
        (left + 1, top + rows - 0.1, left + 1, top + rows + 9),
    ):  # beside it, or all but
        assert fit_free_line(outside, image) == default_free_line(image)


def test_the_free_line_stays_within_a_shorter_segment_and_comes_back():
    pane, _ = _pane()
    pane.set_slice_mode(ImageType.VIEWGRAM)  # y is axial: segments differ in length
    pane.set_value("segment", 0)
    pane.set_line_mode(LineMode.FREE)
    drawn = (-3.0, 0.0, 3.0, float(need(pane._dataset).info.axial_range(0)[1]))
    pane.set_free_line(*drawn)
    pane.set_value("segment", 1)
    im = pane.image
    _, y0, _, y1 = need(pane.free_line)
    assert (
        need(im).y0 <= y0 <= need(im).y0 + need(im).height
        and y1 == pytest.approx(need(im).y0 + need(im).height)
        and y1 < drawn[3]
    )
    assert np.isfinite(need(pane.line_profile).y).all()
    pane.set_value("view", need(pane._selection).view + 1)  # the same size: the line does not move
    assert need(pane.free_line)[3] == y1
    pane.set_value("segment", 0)
    assert pane.free_line == drawn


def test_a_dragged_free_line_stops_at_the_edge_of_the_image():
    pane, _ = _pane()
    image = need(pane._dataset).slice(need(pane._selection))
    left, top = image.col_origin - 0.5, image.row_origin - 0.5
    right, bottom = left + image.shape[1], top + image.shape[0]
    line = (left + 1, top + 2, left + 4, top + 3)
    assert keep_free_line_inside(line, line, image) == line
    far = (line[0] + 500, line[1] + 500, line[2] + 500, line[3] + 500)  # the whole line: it keeps its length
    assert keep_free_line_inside(far, line, image) == pytest.approx((right - 3, bottom - 1, right, bottom))
    assert keep_free_line_inside((*line[:2], right + 9, top - 9), line, image) == pytest.approx(
        (*line[:2], right, top)
    )  # one handle: the other one stays


def test_a_free_line_dragged_off_the_image_is_drawn_back_inside():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    drawn = []
    pane.subscribe(lambda names: drawn.append(pane.free_line) if "free_line" in names else None)
    for _ in range(2):  # the second time it is already at the edge
        pane.set_free_line(*(c + 500 for c in need(pane.free_line)))
        im = pane.image
        x0, y0, x1, y1 = need(pane.free_line)
        assert need(im).x0 <= min(x0, x1) and max(x0, x1) <= need(im).x0 + need(im).width
        assert need(im).y0 <= min(y0, y1) and max(y0, y1) <= need(im).y0 + need(im).height
        assert np.isfinite(need(pane.line_profile).y).any()
    assert len(drawn) == 2
    pane.set_free_line(*need(pane.free_line)[:2], *need(pane.free_line)[:2])  # both handles on one spot
    assert pane.line_profile is not None


def test_profiles_come_back_on_the_pixel_the_cursor_left_before_the_release():
    pane, _ = _pane()
    im = pane.image
    p, q = (need(im).x0 + 1.5, need(im).y0 + 1.5), (need(im).x0 + 3.5, need(im).y0 + 2.5)
    pane.hover_at(*p)
    pane.click_at(*p)
    pane.hover_at(*q)
    pane.hover_leave()
    pane.release_freeze()
    pane.hover_at(*q)
    assert pane.readout and pane.tof_profile is not None and pane.line_profile is not None


def test_a_resting_cursor_reads_the_bin_under_it_when_the_image_changes_size():
    pane, _ = _pane()
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_value("segment", 0)
    for fx, fy in ((0.5, 0.97), (0.3, 0.4)):
        im = pane.image
        pane.hover_at(need(im).x0 + fx * need(im).width, need(im).y0 + fy * need(im).height)
        for change in (
            lambda: pane.set_value("segment", 1),
            lambda: pane.set_slice_mode(ImageType.SINOGRAM),
            lambda: pane.set_slice_mode(ImageType.VIEWGRAM),
            lambda: pane.set_value("segment", 0),
        ):
            change()
            image, im = need(pane._dataset).slice(need(pane._selection)), pane.image
            row, col = int(fy * need(im).height), int(fx * need(im).width)  # the pixel at the same place on the screen
            assert pane.readout and pane.line_profile is not None
            assert np.allclose(pane.line_profile.y, image.data[row, :], equal_nan=True)
            assert need(pane._profile_lor)[image.col_axis] == image.col_origin + col


def test_an_unreadable_tof_bin_costs_only_the_curves_per_bin(monkeypatch):
    from pet_projection_data_visualization.model import ProjDataset

    errors, calls = [], []
    pane, _ = _pane()
    pane._on_error = errors.append

    def unreadable(self, sel, image):
        calls.append(sel)
        raise OSError("bad TOF bin")

    good = ProjDataset.tof_slices
    monkeypatch.setattr(ProjDataset, "tof_slices", unreadable)
    im = pane.image
    pane.hover_at(need(im).x0 + 1.5, need(im).y0 + 1.5)
    pane.set_show_tof_overlay(True)
    for i in range(2, 5):
        pane.hover_at(need(im).x0 + i + 0.5, need(im).y0 + 1.5 + i)
        assert pane.line_profile is not None and pane.line_profile.overlay == ()
    assert len(calls) == len(errors) == 1 and "bad TOF bin" in errors[0]  # not again on every pixel
    monkeypatch.setattr(ProjDataset, "tof_slices", good)
    pane.set_show_tof_overlay(False)
    pane.set_show_tof_overlay(True)  # switching it on again retries
    assert len(need(pane.line_profile).overlay) == 5


def test_a_hidden_tof_profile_is_not_read(monkeypatch):
    from pet_projection_data_visualization.model import ProjDataset

    reads = []
    read = ProjDataset.tof_profile
    monkeypatch.setattr(ProjDataset, "tof_profile", lambda self, *a, **k: (reads.append(a), read(self, *a, **k))[1])
    pane, _ = _pane()
    im = pane.image
    pane.set_show_tof_profile(False)
    reads.clear()
    for i in range(4):
        pane.hover_at(need(im).x0 + i + 0.5, need(im).y0 + 1.5)
    assert reads == [] and pane.tof_profile is None and pane.line_profile is not None
    pane.set_show_tof_profile(True)  # shown again: at once, for the same LOR
    assert len(reads) == 1 and f"tangential {need(pane._profile_lor)['tangential']}" in need(pane.tof_profile).title


def test_the_free_line_follows_a_segment_whose_axial_positions_start_elsewhere():
    from dataclasses import replace

    pane, _ = _pane()
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_line_mode(LineMode.FREE)
    image = pane._slice
    pane._slice = replace(need(image), row_origin=need(image).row_origin + 100)  # as many positions, other numbers
    pane._update_free_line()
    _, y0, _, y1 = need(pane.free_line)
    top = need(image).row_origin + 100 - 0.5
    assert top <= min(y0, y1) and max(y0, y1) <= top + need(image).shape[0]


def test_the_log_display_is_named_on_screen_with_and_without_locked_levels():
    pane, _ = _pane()
    assert not any("log" in chip for chip in pane.context)
    pane.set_log_display(True)
    assert pane.context[-1] == "log(1 + x)"
    pane.set_level_mode(LevelMode.LOCKED)
    assert "(log)" in pane.context[-1]
    pane.set_level_mode(LevelMode.ADAPTIVE)
    pane.set_log_display(False)
    assert not any("log" in chip for chip in pane.context)


@pytest.mark.parametrize(
    "change",
    [
        lambda pane: pane.set_log_display(True),
        lambda pane: pane.toggle_level_lock(),
        lambda pane: pane.set_manual_levels(0.0, 1.0),
        lambda pane: lock_global_range(pane),
    ],
)
def test_changing_only_the_display_keeps_the_profiles(change):
    """The mouse has left the image to reach the control."""
    pane, _ = _pane()
    im = pane.image
    pane.hover_at(need(im).x0 + 2.5, need(im).y0 + 3.5)
    pane.hover_leave()
    before = pane.tof_profile, pane.line_profile
    change(pane)
    assert None not in before and (pane.tof_profile, pane.line_profile) == before


@pytest.mark.parametrize("bins_cached", [2, 100])
def test_playback_does_not_read_every_tof_bin_for_the_overlay_at_each_step(bins_cached):
    source = CountingSource(small_demo())
    info = source.info
    pane = ProjectionPaneViewModel()
    dataset = ProjDataset(source, cache_bytes=bins_cached * 4 * int(np.prod(info.expected_shape(0))))
    pane.show_dataset(dataset)
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    assert len(need(pane.line_profile).overlay) == info.num_tof_bins
    pane.toggle_play_axis("view")
    reads = source.reads
    for _ in range(4):
        pane.tick()
        assert pane.line_profile is not None
        assert len(pane.line_profile.overlay) == (0 if bins_cached == 2 else info.num_tof_bins)
    assert source.reads <= reads + 1  # at most the bin on screen
    pane.toggle_play()
    assert len(need(pane.line_profile).overlay) == info.num_tof_bins  # paused: all of them again


def test_playing_the_segments_with_the_overlay_reads_each_segment_once():
    source = CountingSource(small_demo())
    info = source.info
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source))
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    pane.toggle_play_axis("segment")
    for _ in range(3 * info.num_segments):
        pane.tick()
        assert len(need(pane.line_profile).overlay) == info.num_tof_bins
    assert source.reads == info.num_segments * info.num_tof_bins


def test_stopping_for_a_close_reads_nothing_where_a_pause_reads_every_tof_bin():
    source = CountingSource(small_demo())
    info = source.info
    pane = _pane_with_overlay(source, SliceMode.VIEWGRAM, TofMode.BIN, cache_bytes=1)  # nothing is kept
    pane.toggle_play_axis("view")
    pane.tick()
    assert not need(pane.line_profile).overlay  # playback leaves the curves out
    reads = source.reads
    pane.stop_playing()
    assert source.reads == reads and not pane.playing
    pane.step_active(1)  # shown again: the next slice has them
    assert len(need(pane.line_profile).overlay) == info.num_tof_bins
    pane.toggle_play_axis("view")
    pane.tick()
    reads = source.reads
    pane.toggle_play()
    assert source.reads >= reads + info.num_tof_bins - 1


def test_the_free_line_comes_back_after_a_look_at_a_row():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    pane.set_free_line(-5.0, 1.0, 5.0, 9.0)
    pane.set_line_mode(LineMode.ROW)
    assert pane.free_line is None
    pane.step_active(1)
    pane.set_line_mode(LineMode.FREE)
    assert pane.free_line == (-5.0, 1.0, 5.0, 9.0)
    pane.set_line_mode(LineMode.ROW)
    pane.set_slice_mode(ImageType.VIEWGRAM)  # other axes: the line means nothing there
    pane.set_line_mode(LineMode.FREE)
    assert pane.free_line == default_free_line(need(pane._dataset).slice(need(pane._selection)))


# ---- the overlay within the memory budget ------------------------------------------------------------------------
def _pane_with_overlay(source, slice_mode, tof_mode, cache_bytes):
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source, cache_bytes=cache_bytes))
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(TofDisplay.MAX)  # results that are not needed any more
    pane.set_tof_mode(tof_mode)
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    return pane


@pytest.mark.parametrize("tof_mode", TOF_MODES)
@pytest.mark.parametrize(
    ("slice_mode", "axis"),
    [(SliceMode.SINOGRAM, "axial"), (SliceMode.VIEWGRAM, "view"), (SliceMode.TANGENTIAL, "tangential")],
)
def test_the_overlay_is_played_from_the_cache_when_it_just_fits(slice_mode, axis, tof_mode):
    source = CountingSource(small_demo())
    info = source.info
    segment = 4 * int(np.prod(info.expected_shape(0)))
    budget = (info.num_tof_bins + (tof_mode is not TofMode.BIN)) * segment
    budget += 4 * info.num_tof_bins * info.num_views * info.num_tangential
    pane = _pane_with_overlay(source, slice_mode, tof_mode, budget)
    pane.toggle_play_axis(axis)
    pane.tick()
    reads = source.reads
    for _ in range(4):
        pane.tick()
        assert len(need(pane.line_profile).overlay) == info.num_tof_bins
    assert source.reads == reads and need(pane._dataset).cached_bytes <= budget


@pytest.mark.parametrize("make_source", [CountingSource, SinogramCountingSource])
@pytest.mark.parametrize("slice_mode", MODES)
def test_an_overlay_too_large_for_the_cache_keeps_what_is_on_screen(slice_mode, make_source):
    source = make_source(small_demo())
    info = source.info
    pane = _pane_with_overlay(source, slice_mode, TofMode.SUM, 4 * int(np.prod(info.expected_shape(0))))
    dataset = pane._dataset
    assert len(need(pane.line_profile).overlay) == info.num_tof_bins
    reads = source.reads
    need(dataset).slice(need(pane._selection))
    assert source.reads == reads
    whole = ProjDataset(small_demo())
    for plane, k in zip(
        need(dataset).tof_slices(need(pane._selection), need(dataset).slice(need(pane._selection))),
        info.tof_bins,
        strict=True,
    ):
        expected = whole.slice(replace(need(pane._selection), tof_mode=TofMode.BIN, tof=k)).data
        np.testing.assert_array_equal(plane.data, expected)


@pytest.mark.parametrize(
    ("slice_mode", "tof_mode"),
    [(SliceMode.VIEWGRAM, TofMode.BIN), (SliceMode.VIEWGRAM, TofMode.SUM), (SliceMode.SINOGRAM, TofMode.SUM)],
)
def test_stepping_with_the_overlay_and_the_mouse_on_the_image_reads_nothing_the_second_time(slice_mode, tof_mode):
    source = SinogramCountingSource(small_demo(num_views=40, axial_base=40))  # more than the profiles kept
    pane = _pane_with_overlay(source, slice_mode, tof_mode, None)
    pane.hover_at(*_centre(pane)[0])
    lo, hi = need(pane._selection).range(source.info, slice_mode.fixed_dimension)
    seen = []
    for _ in range(2):
        for value in range(lo, hi + 1):
            pane.set_value(slice_mode.fixed_dimension, value)
            assert len(need(pane.line_profile).overlay) == source.info.num_tof_bins
        seen.append((source.reads, source.sinogram_reads, source.viewgram_reads))
    assert seen[0] == seen[1] and seen[0][0] <= source.info.num_tof_bins


def test_a_replaced_dataset_is_freed_while_the_overlay_and_a_profile_are_shown():
    pane = _pane_with_overlay(small_demo(), SliceMode.SINOGRAM, TofMode.SUM, None)
    pane.hover_at(*_centre(pane)[0])
    old = weakref.ref(pane._dataset)
    gc.disable()
    try:
        pane.show_dataset(ProjDataset(small_demo()))
        assert old() is None
    finally:
        gc.enable()


@pytest.mark.parametrize(
    ("counts", "reference", "fits"),
    [
        ((1.0, 2.0, 1.0), 6.0, True),  # three times the highest bin
        ((1.0, 2.0, 1.0), 6.1, False),
        ((-2.0, 1.0), -6.0, True),
        ((float("nan"), float("inf"), 2.0), 6.0, True),  # a bad bin does not count as the highest
        ((float("nan"),), 1.0, False),
        ((), 0.0, True),
        ((1.0,), None, False),
        ((1.0,), float("inf"), False),
    ],
)
def test_the_reference_fits_unless_it_would_flatten_the_profile(counts, reference, fits):
    assert TofProfile(tuple(range(len(counts))), counts, "", reference=reference).reference_fits is fits


def test_the_tof_plot_is_shown_for_tof_data_unless_it_is_switched_off():
    pane, _ = _pane()
    assert pane.tof_plot_shown
    pane.set_show_tof_profile(False)
    assert not pane.tof_plot_shown
    pane.set_show_tof_profile(True)
    pane.show_dataset(ProjDataset(non_tof_source()))
    assert pane.show_tof_profile and not pane.tof_plot_shown


def test_a_frozen_lor_is_off_the_image_only_where_the_line_profile_cannot_follow_it():
    pane, _ = _pane()
    pane.set_slice_mode(ImageType.VIEWGRAM)
    assert not pane.frozen_off_image  # nothing is frozen
    im = need(pane.image)
    pane.click_at(im.x0 + 0.5, im.y1 - 0.5)  # the last axial position
    assert pane.frozen_at is not None and not pane.frozen_off_image
    pane.set_value("segment", 1)  # fewer axial positions
    assert pane.frozen_off_image
    pane.set_line_mode(LineMode.FREE)  # reads the line on the image, wherever the LOR is
    assert not pane.frozen_off_image
    pane.set_line_mode(LineMode.ROW)
    assert pane.frozen_off_image
    pane.release_freeze()
    assert not pane.frozen_off_image


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_a_collapsed_value_that_is_not_a_number_is_no_reference(bad):
    data = np.tile(np.array([1.0, bad, 2.0], dtype=np.float32)[:, None, None, None], (1, 6, 4, 7))
    pane, _ = _pane(ArraySource({0: data}))
    pane.set_tof_mode(TofDisplay.SUM)
    pane.hover_at(*_centre(pane)[0])
    prof = need(pane.tof_profile)
    assert prof.reference is None and prof.context == f"TOF bins at this LOR (the image shows their Sum: {bad:g})"


@pytest.mark.parametrize(
    ("counts", "floor"),
    [((0.0, 2.0), 0.0), ((3.0, 2.0), 0.0), ((-1.0, 2.0), None), ((1.0, float("nan"), 2.0), None), ((), None)],
)
def test_the_floor_of_a_profile_is_0_when_no_count_is_negative_or_nan(counts, floor):
    assert TofProfile(tuple(range(len(counts))), counts, "").floor == floor
