# SPDX-License-Identifier: Apache-2.0
from dataclasses import replace

import numpy as np

from fakes import non_tof_source, small_demo
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceMode, TofMode, compute_stats
from pet_projection_data_visualization.viewmodel import formatting


def test_describe_dataset_tof():
    text = formatting.describe_dataset(small_demo().info)
    for expected in (
        "Source:",
        "Segments:    3  (-1 .. 1)",
        "Views:       12",
        "TOF bins:    5  (0 .. 4)",
        "seg -1: 4",
        "seg 0: 8",
        "Total bins:",
    ):
        assert expected in text


def test_describe_dataset_non_tof_and_extra_fields():
    info = non_tof_source().info
    text = formatting.describe_dataset(info)
    assert "(non-TOF)" in text
    assert "format" not in text  # ArraySource without extra
    from pet_projection_data_visualization.model import ProjDataInfo

    with_extra = ProjDataInfo("n", 0, 0, 0, 1, 0, 1, {0: (0, 0)}, extra={"scanner": "Biograph"})
    assert "scanner: Biograph" in formatting.describe_dataset(with_extra)


def test_describe_slice_reports_stats():
    ds = ProjDataset(small_demo())
    img = ds.slice(Selection.initial(ds.info))
    text = formatting.describe_slice("title", img, compute_stats(img.data))
    assert "12 x 15  (view x tangential)" in text and "min / max:" in text and "non-zero:" in text


def test_format_pixel_uses_real_indices():
    ds = ProjDataset(small_demo())
    img = ds.slice(Selection.initial(ds.info))
    assert formatting.format_pixel(img, 2, 3, 1.5).startswith("view 2, tangential -4:")


def test_format_profile_title():
    t = formatting.format_profile_title(0, 1, 2, 3, 4.5)
    assert t == "segment 0, view 1, axial 2, tangential 3   (sum 4.5)"


def test_numbers_use_compact_notation():
    ds = ProjDataset(small_demo())
    img = ds.slice(Selection.initial(ds.info))
    img = type(img)(img.data * 1e9, img.row_axis, img.col_axis, img.row_origin, img.col_origin)
    assert "e+" in formatting.describe_slice("title", img, compute_stats(img.data))
    assert np.isfinite(img.data).all()


def test_level_lock_chip_is_short_and_hides_negligible_limits():
    from pet_projection_data_visualization.viewmodel.formatting import format_level_lock

    assert format_level_lock(0.0, 3.8612) == "Levels locked 0 – 3.861"
    assert format_level_lock(6.9e-32, 52.04) == "Levels locked 0 – 52.04"
    assert format_level_lock(1e-9, 2.5e-8) == "Levels locked 1e-09 – 2.5e-08"
    assert format_level_lock(-2.0, 5.0, True).endswith("(log)")


def test_slice_title_names_the_fixed_position_and_the_tof_state():
    info = small_demo().info
    start = replace(Selection.initial(info), segment=0, axial=3, view=5, tangential=-2, tof=2)
    title = formatting.slice_title
    assert title(info, start) == "Sinogram  segment 0, axial 3, TOF bin 2"
    assert title(info, start.with_slice_mode(SliceMode.VIEWGRAM)) == "Viewgram  segment 0, view 5, TOF bin 2"
    tangential = start.with_slice_mode(SliceMode.TANGENTIAL).with_tof_mode(TofMode.SUM)
    assert title(info, tangential) == "Tangential slice  segment 0, tangential -2, sum over tof bins"


def test_slice_title_leaves_tof_out_for_non_tof_data():
    info = non_tof_source().info
    assert "tof" not in formatting.slice_title(info, Selection.initial(info)).lower()
