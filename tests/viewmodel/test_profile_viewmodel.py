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
from pet_projection_data_visualization.model import ProjDataset, SliceMode, TofMode
from pet_projection_data_visualization.viewmodel import LevelMode, LineMode, ProjectionPaneViewModel
from pet_projection_data_visualization.viewmodel.profiles import (default_free_line, fit_free_line, keep_free_line_inside,
                                                                    line_axis_names)

MODES = list(SliceMode)
TOF_MODES = list(TofMode)


def _pane(source=None):
    status = []
    pane = ProjectionPaneViewModel(on_status=status.append)
    pane.show_dataset(ProjDataset(source or small_demo()))
    return pane, status


def _centre(pane):
    """Axis coordinates of a pixel inside the image, and its (row, col)."""
    im = pane.image
    rows, cols = pane.dataset.slice(pane.selection).shape
    row, col = rows // 3, cols // 2
    return (im.x0 + 0.5 + col, im.y0 + 0.5 + row), (row, col)


def _lor(pane, row, col):
    image = pane.dataset.slice(pane.selection)
    lor = {d: pane.selection.get(d) for d in ("segment", "view", "axial", "tangential")}
    lor.update(image.indices_at(row, col))
    return lor


# ---- line profile: Row and Column ------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
@pytest.mark.parametrize("tof_mode", TOF_MODES)
def test_row_and_column_read_the_displayed_image_through_the_cursor(slice_mode, tof_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(tof_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    image = pane.dataset.slice(pane.selection)            # the image as displayed (bin or Sum/Mean/Max)
    prof = pane.line_profile
    assert pane.line_mode is LineMode.ROW
    assert prof.x_label == image.col_axis and np.allclose(prof.y, image.data[row, :])
    assert prof.x == tuple(float(image.col_origin + i) for i in range(image.shape[1]))
    pane.set_line_mode(LineMode.COLUMN)
    prof = pane.line_profile
    assert prof.x_label == image.row_axis and np.allclose(prof.y, image.data[:, col])
    assert prof.overlay == ()


@pytest.mark.parametrize("slice_mode, row_name, column_name", [
    (SliceMode.SINOGRAM, "along tangential", "along view"),
    (SliceMode.VIEWGRAM, "along tangential", "along axial"),
    (SliceMode.TANGENTIAL, "along axial", "along view"),
])
def test_row_and_column_are_named_for_the_image_type(slice_mode, row_name, column_name):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    assert pane.line_axis_names == (row_name, column_name)
    assert line_axis_names(pane.dataset.slice(pane.selection)) == (row_name, column_name)


def test_the_default_line_profile_runs_along_tangential():
    pane, _ = _pane()
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    assert pane.line_mode is LineMode.ROW and pane.line_profile.x_label == "tangential"
    assert "along tangential at view" in pane.line_profile.title


@pytest.mark.parametrize("slice_mode", MODES)
def test_the_profile_says_where_its_line_lies_on_the_image(slice_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    image = pane.dataset.slice(pane.selection)
    rows, cols = image.shape
    left, top = image.col_origin - 0.5, image.row_origin - 0.5         # the image's edges, in axis coordinates
    centre_x, centre_y = float(image.col_origin + col), float(image.row_origin + row)
    assert pane.line_profile.path == (left, centre_y, left + cols, centre_y)       # Row: across, through the pixel
    pane.set_line_mode(LineMode.COLUMN)
    assert pane.line_profile.path == (centre_x, top, centre_x, top + rows)         # Column: down, through the pixel
    pane.hover_at(x + 2, y + 1)                                                    # it follows the cursor
    assert pane.line_profile.path == (centre_x + 2, top, centre_x + 2, top + rows)
    pane.click_at(x + 2, y + 1)
    pane.hover_at(x, y)                                                            # frozen: it stays
    assert pane.line_profile.path == (centre_x + 2, top, centre_x + 2, top + rows)
    pane.set_line_mode(LineMode.FREE)
    assert pane.line_profile.path == pane.free_line


def test_no_cursor_no_row_profile_and_off_image_keeps_the_last_one():
    pane, _ = _pane()
    assert pane.line_profile is None and pane.tof_profile is None
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    shown = pane.line_profile
    pane.hover_at(1e6, 1e6)                               # off the image (e.g. over the axes)
    assert pane.line_profile is shown


# ---- line profile: Free -------------------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
def test_free_starts_with_a_line_across_the_image_and_reads_along_it(slice_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_line_mode(LineMode.FREE)
    image = pane.dataset.slice(pane.selection)
    assert pane.free_line == default_free_line(image)
    prof = pane.line_profile                               # no cursor needed
    assert prof.x_label == "distance (bins)" and prof.x[0] == 0.0 and len(prof.x) == len(prof.y) >= 2
    x0, y0, x1, y1 = pane.free_line
    assert prof.x[-1] == pytest.approx(np.hypot(x1 - x0, y1 - y0))


def test_a_free_line_along_a_row_gives_the_row_values():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    image = pane.dataset.slice(pane.selection)
    row = 4
    y = image.row_origin + row
    pane.set_free_line(image.col_origin, y, image.col_origin + image.shape[1] - 1, y)
    prof = pane.line_profile
    assert np.allclose(prof.y, image.data[row, :]) and np.allclose(prof.x, range(image.shape[1]))


def test_the_free_line_is_ignored_outside_free_mode_and_reset_for_another_image_type():
    pane, _ = _pane()
    pane.set_free_line(0, 0, 3, 3)
    assert pane.free_line is None                          # Row mode: no free line
    pane.set_line_mode(LineMode.FREE)
    pane.set_free_line(-5.0, 1.0, 5.0, 9.0)
    pane.set_value("axial", pane.selection.axial + 1)      # same image axes: the line stays
    assert pane.free_line == (-5.0, 1.0, 5.0, 9.0)
    pane.set_slice_mode(SliceMode.VIEWGRAM)                # other axes: a line across the new image
    assert pane.free_line == default_free_line(pane.dataset.slice(pane.selection))
    pane.set_free_line(float("nan"), 0, 1, 1)              # rejected
    assert pane.free_line == default_free_line(pane.dataset.slice(pane.selection))
    pane.set_line_mode(LineMode.ROW)
    assert pane.free_line is None


# ---- per-TOF-bin overlay --------------------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
@pytest.mark.parametrize("line_mode", list(LineMode))
def test_the_overlay_has_one_curve_per_tof_bin_along_the_same_line(slice_mode, line_mode):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(TofMode.SUM)
    pane.set_line_mode(line_mode)
    (x, y), _ = _centre(pane)
    pane.hover_at(x, y)
    pane.set_show_tof_overlay(True)
    prof = pane.line_profile
    info = pane.dataset.info
    assert prof.overlay_bins == tuple(info.tof_bins) and len(prof.overlay) == info.num_tof_bins
    assert all(len(curve) == len(prof.x) for curve in prof.overlay)
    assert np.allclose(np.nansum(prof.overlay, axis=0), np.nan_to_num(prof.y), rtol=1e-4)   # the bins sum to Sum
    sel = pane.selection
    one_bin = pane.dataset.slice(replace(sel, tof_mode=TofMode.BIN, tof=info.min_tof + 1))
    if line_mode is not LineMode.FREE:
        _, (row, col) = _centre(pane)
        expected = one_bin.data[row, :] if line_mode is LineMode.ROW else one_bin.data[:, col]
        assert np.allclose(prof.overlay[1], expected)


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
    expected = pane.dataset.tof_profile(lor["segment"], lor["view"], lor["axial"], lor["tangential"])
    assert np.allclose(prof.y, expected) and prof.context == "" and prof.reference is None
    assert pane.tof_marker == pane.selection.tof


@pytest.mark.parametrize("slice_mode", MODES)
@pytest.mark.parametrize("tof_mode, reduce", [(TofMode.SUM, np.sum), (TofMode.MEAN, np.mean), (TofMode.MAX, np.max)])
def test_collapsed_tof_shows_the_bins_as_context_with_the_collapsed_value(slice_mode, tof_mode, reduce):
    pane, _ = _pane()
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(tof_mode)
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    prof = pane.tof_profile
    assert pane.tof_marker is None
    assert prof.reference == pytest.approx(float(reduce(prof.y)))
    shown = pane.dataset.slice(pane.selection).data[row, col]
    assert prof.reference == pytest.approx(float(shown), rel=1e-5)      # the value the image shows
    how = tof_mode.name.capitalize()
    assert prof.context.startswith("TOF bins at this LOR") and f"the image shows their {how}" in prof.context


# ---- click to freeze, Esc to release -------------------------------------------------------------------------
def test_a_click_freezes_both_profiles_while_the_cursor_moves():
    pane, status = _pane()
    (x, y), (row, col) = _centre(pane)
    pane.hover_at(x, y)
    pane.click_at(x, y)
    assert pane.frozen_at == (x, y) and "frozen" in status[-1]
    tof, line = pane.tof_profile, pane.line_profile
    pane.hover_at(x + 3, y + 2)
    assert pane.tof_profile == tof and pane.line_profile == line
    assert pane.readout and dict(pane.readout)["Tangential"] == str(int(x + 3))    # the readout still follows


def test_frozen_profiles_keep_their_lor_while_the_slice_changes():
    pane, _ = _pane()
    (x, y), (row, col) = _centre(pane)
    pane.click_at(x, y)
    lor = _lor(pane, row, col)
    tof = pane.tof_profile
    pane.set_value("axial", pane.selection.axial + 1)                    # another sinogram
    assert pane.tof_profile.y == tof.y and pane.frozen_at == (x, y)      # the same LOR
    image = pane.dataset.slice(pane.selection)
    assert np.allclose(pane.line_profile.y, image.data[row, :])          # the same row, in the new slice
    pane.set_slice_mode(SliceMode.VIEWGRAM)                              # x tangential, y axial
    assert pane.frozen_at == (float(lor["tangential"]), float(lor["axial"]))
    assert pane.tof_profile.y == tof.y


def test_esc_or_another_click_releases_the_profiles():
    pane, status = _pane()
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    pane.release_freeze()
    assert pane.frozen_at is None and "follow the cursor" in status[-1]
    pane.hover_at(x + 1, y)
    assert pane.line_profile.title != "" and pane.tof_profile is not None
    pane.click_at(x, y)
    pane.click_at(x + 5, y + 5)                                          # another click releases
    assert pane.frozen_at is None
    pane.release_freeze()                                                # nothing frozen: nothing happens


def test_a_click_off_the_image_freezes_nothing():
    pane, _ = _pane()
    pane.click_at(1e6, 1e6)
    assert pane.frozen_at is None


def test_toggle_freeze_is_the_keyboard_click():
    pane, _ = _pane()
    pane.toggle_freeze()                                                 # no cursor: the centre of the image
    im = pane.image
    assert pane.frozen_at is not None
    fx, fy = pane.frozen_at
    assert im.x0 < fx < im.x0 + im.width and im.y0 < fy < im.y0 + im.height
    assert pane.line_profile is not None
    pane.toggle_freeze()
    assert pane.frozen_at is None


def test_a_new_data_set_releases_the_freeze_and_the_free_line():
    pane, _ = _pane()
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    pane.set_line_mode(LineMode.FREE)
    pane.set_free_line(-3.0, 0.0, 3.0, 4.0)
    pane.show_dataset(ProjDataset(small_demo()))
    assert pane.frozen_at is None and pane.line_mode is LineMode.FREE
    assert pane.free_line == default_free_line(pane.dataset.slice(pane.selection))


def test_frozen_profiles_follow_the_slice_with_the_cursor_on_the_image():
    """Review finding: a cursor resting on the image kept the previous slice's line profile on screen."""
    pane, _ = _pane()
    (x, y), (row, _col) = _centre(pane)
    pane.hover_at(x, y)
    pane.click_at(x, y)
    pane.set_value("axial", pane.selection.axial + 1)
    assert np.allclose(pane.line_profile.y, pane.dataset.slice(pane.selection).data[row, :])
    pane.toggle_play_axis("axial")
    pane.tick()
    assert np.allclose(pane.line_profile.y, pane.dataset.slice(pane.selection).data[row, :])
    pane.set_tof_mode(TofMode.SUM)
    assert "Sum" in pane.tof_profile.context and pane.tof_profile.reference is not None
    assert np.allclose(pane.line_profile.y, pane.dataset.slice(pane.selection).data[row, :])


# ---- the plot's controls are off the image: the cursor has left it when they are used -------------------------
def test_changing_the_line_or_overlay_after_the_cursor_left_keeps_the_lor():
    pane, _ = _pane()
    (x, y), (_row, col) = _centre(pane)
    pane.hover_at(x, y)
    pane.hover_leave()
    pane.set_line_mode(LineMode.COLUMN)
    assert np.allclose(pane.line_profile.y, pane.dataset.slice(pane.selection).data[:, col])
    pane.set_show_tof_overlay(True)
    assert len(pane.line_profile.overlay) == 5
    pane.set_value("axial", pane.selection.axial + 1)      # no cursor and nothing frozen: no LOR in the new slice
    assert pane.line_profile is None and pane.tof_profile is None


# ---- what the overlay reads -----------------------------------------------------------------------------------
@pytest.mark.parametrize("slice_mode", MODES)
def test_the_overlay_reads_each_bin_once_per_image(slice_mode):
    source = SinogramCountingSource(small_demo())
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source, cache_bytes=1))      # nothing stays cached
    pane.set_slice_mode(slice_mode)
    pane.set_show_line_profile(False)
    pane.set_show_tof_overlay(True)
    (x, y), _ = _centre(pane)
    reads = source.reads
    pane.hover_at(x, y)
    assert source.reads == reads and pane.line_profile is None       # hidden: nothing is read for it
    pane.set_show_line_profile(True)
    assert len(pane.line_profile.overlay) == 5
    if slice_mode is SliceMode.SINOGRAM:
        assert source.reads == reads                                 # single sinograms, not whole segments
    reads = source.reads
    for dx in (1, 2, 3):
        pane.hover_at(x + dx, y + 1)
    assert source.reads == reads and len(pane.line_profile.overlay) == 5
    before = pane.line_profile.overlay
    pane.set_value(pane.selection.active_dimension, pane.selection.get(pane.selection.active_dimension) + 1)
    assert pane.line_profile.overlay != before                       # another image: its own curves


def test_the_overlay_follows_a_new_data_set_of_the_same_shape():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    before = pane.line_profile.overlay
    other = small_demo()
    other._data = {segment: 2 * data for segment, data in other._data.items()}
    pane.show_dataset(ProjDataset(other))
    assert np.allclose(pane.line_profile.overlay, 2 * np.asarray(before), equal_nan=True)


def test_the_context_does_not_claim_the_image_shows_a_frozen_lor_of_another_slice():
    pane, _ = _pane()
    pane.set_tof_mode(TofMode.SUM)
    (x, y), _ = _centre(pane)
    pane.click_at(x, y)
    assert "the image shows their Sum" in pane.tof_profile.context
    pane.set_value("axial", pane.selection.axial + 1)
    assert "the image shows" not in pane.tof_profile.context and "another slice" in pane.tof_profile.context
    pane.set_value("axial", pane.selection.axial - 1)
    assert "the image shows their Sum" in pane.tof_profile.context


def test_a_free_line_is_cut_along_its_own_direction():
    pane, _ = _pane()
    image = pane.dataset.slice(pane.selection)                    # 12 views x 15 tangential positions, from -7
    left, top = image.col_origin - 0.5, image.row_origin - 0.5
    rows, _cols = image.shape
    inside = (left + 1, top + 1, left + 4, top + 5)
    assert fit_free_line(inside, image) == inside
    assert fit_free_line((left + 2, top + 2, left + 2 + 2 * rows, top + 2 + 2 * rows), image) == pytest.approx(
        (left + 2, top + 2, left + 2 + rows - 2, top + rows))     # at 45 degrees, still at 45 degrees
    for outside in ((left + 1, top + rows + 2, left + 1, top + rows + 9), (left - 9, top + 1, left - 3, top + 4),
                    (left + 1, top + rows - 0.1, left + 1, top + rows + 9)):       # beside it, or all but
        assert fit_free_line(outside, image) == default_free_line(image)


def test_the_free_line_stays_within_a_shorter_segment_and_comes_back():
    pane, _ = _pane()
    pane.set_slice_mode(SliceMode.VIEWGRAM)                       # y is axial: segments differ in length
    pane.set_value("segment", 0)
    pane.set_line_mode(LineMode.FREE)
    drawn = (-3.0, 0.0, 3.0, float(pane.dataset.info.axial_range(0)[1]))
    pane.set_free_line(*drawn)
    pane.set_value("segment", 1)
    im = pane.image
    _, y0, _, y1 = pane.free_line
    assert im.y0 <= y0 <= im.y0 + im.height and y1 == pytest.approx(im.y0 + im.height) and y1 < drawn[3]
    assert np.isfinite(pane.line_profile.y).all()
    pane.set_value("view", pane.selection.view + 1)               # the same size: the line does not move
    assert pane.free_line[3] == y1
    pane.set_value("segment", 0)
    assert pane.free_line == drawn


def test_a_dragged_free_line_stops_at_the_edge_of_the_image():
    pane, _ = _pane()
    image = pane.dataset.slice(pane.selection)
    left, top = image.col_origin - 0.5, image.row_origin - 0.5
    right, bottom = left + image.shape[1], top + image.shape[0]
    line = (left + 1, top + 2, left + 4, top + 3)
    assert keep_free_line_inside(line, line, image) == line
    far = tuple(c + 500 for c in line)                            # the whole line: it keeps its length
    assert keep_free_line_inside(far, line, image) == pytest.approx((right - 3, bottom - 1, right, bottom))
    assert keep_free_line_inside((*line[:2], right + 9, top - 9), line, image) == pytest.approx(
        (*line[:2], right, top))                                  # one handle: the other one stays


def test_a_free_line_dragged_off_the_image_is_drawn_back_inside():
    pane, _ = _pane()
    pane.set_line_mode(LineMode.FREE)
    drawn = []
    pane.subscribe(lambda names: drawn.append(pane.free_line) if "free_line" in names else None)
    for _ in range(2):                                            # the second time it is already at the edge
        pane.set_free_line(*(c + 500 for c in pane.free_line))
        im = pane.image
        x0, y0, x1, y1 = pane.free_line
        assert im.x0 <= min(x0, x1) and max(x0, x1) <= im.x0 + im.width
        assert im.y0 <= min(y0, y1) and max(y0, y1) <= im.y0 + im.height
        assert np.isfinite(pane.line_profile.y).any()
    assert len(drawn) == 2
    pane.set_free_line(*pane.free_line[:2], *pane.free_line[:2])  # both handles on one spot
    assert pane.line_profile is not None


def test_profiles_come_back_on_the_pixel_the_cursor_left_before_the_release():
    pane, _ = _pane()
    im = pane.image
    p, q = (im.x0 + 1.5, im.y0 + 1.5), (im.x0 + 3.5, im.y0 + 2.5)
    pane.hover_at(*p)
    pane.click_at(*p)
    pane.hover_at(*q)
    pane.hover_leave()
    pane.release_freeze()
    pane.hover_at(*q)
    assert pane.readout and pane.tof_profile is not None and pane.line_profile is not None


def test_a_resting_cursor_reads_the_bin_under_it_when_the_image_changes_size():
    pane, _ = _pane()
    pane.set_slice_mode(SliceMode.VIEWGRAM)
    pane.set_value("segment", 0)
    for fx, fy in ((0.5, 0.97), (0.3, 0.4)):
        im = pane.image
        pane.hover_at(im.x0 + fx * im.width, im.y0 + fy * im.height)
        for change in (lambda: pane.set_value("segment", 1), lambda: pane.set_slice_mode(SliceMode.SINOGRAM),
                       lambda: pane.set_slice_mode(SliceMode.VIEWGRAM), lambda: pane.set_value("segment", 0)):
            change()
            image, im = pane.dataset.slice(pane.selection), pane.image
            row, col = int(fy * im.height), int(fx * im.width)    # the pixel at the same place on the screen
            assert pane.readout and pane.line_profile is not None
            assert np.allclose(pane.line_profile.y, image.data[row, :], equal_nan=True)
            assert pane._profile_lor[image.col_axis] == image.col_origin + col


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
    pane.hover_at(im.x0 + 1.5, im.y0 + 1.5)
    pane.set_show_tof_overlay(True)
    for i in range(2, 5):
        pane.hover_at(im.x0 + i + 0.5, im.y0 + 1.5 + i)
        assert pane.line_profile is not None and pane.line_profile.overlay == ()
    assert len(calls) == len(errors) == 1 and "bad TOF bin" in errors[0]        # not again on every pixel
    monkeypatch.setattr(ProjDataset, "tof_slices", good)
    pane.set_show_tof_overlay(False)
    pane.set_show_tof_overlay(True)                                             # switching it on again retries
    assert len(pane.line_profile.overlay) == 5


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
        pane.hover_at(im.x0 + i + 0.5, im.y0 + 1.5)
    assert reads == [] and pane.tof_profile is None and pane.line_profile is not None
    pane.set_show_tof_profile(True)                               # shown again: at once, for the same LOR
    assert len(reads) == 1 and f"tangential {pane._profile_lor['tangential']}" in pane.tof_profile.title


def test_the_free_line_follows_a_segment_whose_axial_positions_start_elsewhere():
    from dataclasses import replace
    pane, _ = _pane()
    pane.set_slice_mode(SliceMode.VIEWGRAM)
    pane.set_line_mode(LineMode.FREE)
    image = pane._slice
    pane._slice = replace(image, row_origin=image.row_origin + 100)     # as many positions, other numbers
    pane._update_free_line()
    _, y0, _, y1 = pane.free_line
    top = image.row_origin + 100 - 0.5
    assert top <= min(y0, y1) and max(y0, y1) <= top + image.shape[0]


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


@pytest.mark.parametrize("change", [
    lambda pane: pane.set_log_display(True), lambda pane: pane.toggle_level_lock(),
    lambda pane: pane.set_manual_levels(0.0, 1.0), lambda pane: pane.lock_global_range()])
def test_changing_only_the_display_keeps_the_profiles(change):
    """The mouse has left the image to reach the control."""
    pane, _ = _pane()
    im = pane.image
    pane.hover_at(im.x0 + 2.5, im.y0 + 3.5)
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
    pane.set_slice_mode(SliceMode.VIEWGRAM)
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    assert len(pane.line_profile.overlay) == info.num_tof_bins
    pane.toggle_play_axis("view")
    reads = source.reads
    for _ in range(4):
        pane.tick()
        assert pane.line_profile is not None
        assert len(pane.line_profile.overlay) == (0 if bins_cached == 2 else info.num_tof_bins)
    assert source.reads <= reads + 1                              # at most the bin on screen
    pane.toggle_play()
    assert len(pane.line_profile.overlay) == info.num_tof_bins    # paused: all of them again


def test_playing_the_segments_with_the_overlay_reads_each_segment_once():
    source = CountingSource(small_demo())
    info = source.info
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source))
    pane.set_slice_mode(SliceMode.VIEWGRAM)
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    pane.toggle_play_axis("segment")
    for _ in range(3 * info.num_segments):
        pane.tick()
        assert len(pane.line_profile.overlay) == info.num_tof_bins
    assert source.reads == info.num_segments * info.num_tof_bins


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
    pane.set_slice_mode(SliceMode.VIEWGRAM)                       # other axes: the line means nothing there
    pane.set_line_mode(LineMode.FREE)
    assert pane.free_line == default_free_line(pane.dataset.slice(pane.selection))


# ---- the overlay within the memory budget ------------------------------------------------------------------------
def _pane_with_overlay(source, slice_mode, tof_mode, cache_bytes):
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(source, cache_bytes=cache_bytes))
    pane.set_slice_mode(slice_mode)
    pane.set_tof_mode(TofMode.MAX)                                # results that are not needed any more
    pane.set_tof_mode(tof_mode)
    pane.set_line_mode(LineMode.FREE)
    pane.set_show_tof_overlay(True)
    return pane


@pytest.mark.parametrize("tof_mode", TOF_MODES)
@pytest.mark.parametrize("slice_mode, axis", [(SliceMode.SINOGRAM, "axial"), (SliceMode.VIEWGRAM, "view"),
                                              (SliceMode.TANGENTIAL, "tangential")])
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
        assert len(pane.line_profile.overlay) == info.num_tof_bins
    assert source.reads == reads and pane.dataset.cached_bytes <= budget


@pytest.mark.parametrize("make_source", [CountingSource, SinogramCountingSource])
@pytest.mark.parametrize("slice_mode", MODES)
def test_an_overlay_too_large_for_the_cache_keeps_the_segment_on_screen(slice_mode, make_source):
    source = make_source(small_demo())
    info = source.info
    pane = _pane_with_overlay(source, slice_mode, TofMode.SUM, 4 * int(np.prod(info.expected_shape(0))))
    dataset = pane.dataset
    assert len(pane.line_profile.overlay) == info.num_tof_bins
    assert (0, TofMode.SUM) in dataset._reduced
    whole = ProjDataset(small_demo())
    for plane, k in zip(dataset.tof_slices(pane.selection, dataset.slice(pane.selection)), info.tof_bins, strict=True):
        expected = whole.slice(replace(pane.selection, tof_mode=TofMode.BIN, tof=k)).data
        np.testing.assert_array_equal(plane.data, expected)


def test_a_replaced_dataset_is_freed_while_the_overlay_and_a_profile_are_shown():
    pane = _pane_with_overlay(small_demo(), SliceMode.SINOGRAM, TofMode.SUM, None)
    pane.hover_at(*_centre(pane)[0])
    old = weakref.ref(pane.dataset)
    gc.disable()
    try:
        pane.show_dataset(ProjDataset(small_demo()))
        assert old() is None
    finally:
        gc.enable()
