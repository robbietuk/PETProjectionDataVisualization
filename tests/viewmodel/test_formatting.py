# SPDX-License-Identifier: Apache-2.0
import numpy as np
import pytest

from fakes import non_tof_source, small_demo
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceStats, compute_stats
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
    text = formatting.describe_slice(img, compute_stats(img.data))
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
    img = type(img)(img.data * 1e9, img.title, img.row_axis, img.col_axis, img.row_origin, img.col_origin)
    assert "e+" in formatting.describe_slice(img, compute_stats(img.data))
    assert np.isfinite(img.data).all()


def test_level_lock_chip_is_short_and_hides_negligible_limits():
    from pet_projection_data_visualization.viewmodel.formatting import format_level_lock

    assert format_level_lock(0.0, 3.8612) == "Levels locked 0 – 3.861"
    assert format_level_lock(6.9e-32, 52.04) == "Levels locked 0 – 52.04"
    assert format_level_lock(1e-9, 2.5e-8) == "Levels locked 1e-09 – 2.5e-08"
    assert format_level_lock(-2.0, 5.0, True).endswith("(log)")


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0.0, "0"),
        (-1234573.0, "-1234573"),
        (2.0**24, "16777216"),
        (2.0**24 + 2, "1.67772e+07"),  # float32 skips whole numbers up here
        (0.1234567, "0.123457"),
        (2.5e-8, "2.5e-08"),
        (1234573.5, "1.23457e+06"),
        (float("nan"), "nan"),
        (float("inf"), "inf"),
    ],
)
def test_whole_counts_are_exact_and_other_numbers_have_six_digits(value: float, text: str):
    assert formatting.format_count(value) == text


def test_the_sum_of_a_slice_is_exact_only_while_every_pixel_is():
    ds = ProjDataset(small_demo())
    img = ds.slice(Selection.initial(ds.info))
    exact = formatting.describe_slice(img, SliceStats(0.0, 2.0**24, 1.5, 1.0, 123456789.0, 1.0))
    assert "sum:         123456789\n" in exact
    rounded = formatting.describe_slice(img, SliceStats(0.0, 2.0**24 + 2, 1.5, 1.0, 123456789.0, 1.0))
    assert "sum:         1.23457e+08\n" in rounded
