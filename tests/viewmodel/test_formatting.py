# SPDX-License-Identifier: Apache-2.0
from dataclasses import replace

import numpy as np
import pytest

from fakes import non_tof_source, small_demo
from pet_projection_data_visualization.model import (
    FILE_TYPES,
    DataFormat,
    ProjDataInfo,
    ProjDataset,
    Selection,
    SliceMode,
    TofMode,
    compute_stats,
)
from pet_projection_data_visualization.sources import ArraySource
from pet_projection_data_visualization.viewmodel import formatting
from pet_projection_data_visualization.viewmodel.pane_viewmodel import ProjectionPaneViewModel


def test_the_texts_about_opening_a_file():
    assert formatting.PATH_PLACEHOLDER == "path to .hs / .npy / .npz"
    assert formatting.EMPTY_PAGE_HINT == (
        "Open an Interfile header (.hs), a .npy/.npz array, or try the synthetic TOF demo."
    )


@pytest.mark.parametrize("text", [formatting.PATH_PLACEHOLDER, formatting.EMPTY_PAGE_HINT])
def test_the_texts_about_opening_a_file_name_every_type(text):
    assert [suffix for suffix in FILE_TYPES if suffix not in text] == []


@pytest.mark.parametrize(
    ("paths", "names"),
    [
        (["/a/x.hs", "/a/y.hs"], ["x.hs", "y.hs"]),
        (["/a/x.hs", "/a/y.hs", "/b/x.hs"], ["a/x.hs", "y.hs", "b/x.hs"]),
        (["/p1/recon/x.hs", "/p2/recon/x.hs", "/c/x.hs"], ["p1/recon/x.hs", "p2/recon/x.hs", "c/x.hs"]),
        (["/p/a/x.hs", "/q/a/x.hs", "/p/b/x.hs", "/q/b/x.hs"], ["p/a/x.hs", "q/a/x.hs", "p/b/x.hs", "q/b/x.hs"]),
        (["/x.hs", "/a/x.hs"], ["/x.hs", "a/x.hs"]),  # the first has no folder to name but the root
        (["a/x.hs", "/b/a/x.hs"], ["a/x.hs", "b/a/x.hs"]),
        (["/"], ["/"]),
        ([], []),
    ],
)
def test_files_with_the_same_name_are_told_apart_by_their_folders(paths: list[str], names: list[str]):
    assert [name.replace("\\", "/") for name in formatting.file_names(paths)] == names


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


def test_describe_dataset_non_tof():
    info = non_tof_source().info
    text = formatting.describe_dataset(info)
    assert "(non-TOF)" in text
    assert "format" not in text  # ArraySource without extra


def _details(info: ProjDataInfo) -> list[str]:
    """The lines of the information panel between the source and the sizes."""
    lines = formatting.describe_dataset(info).splitlines()
    return lines[1 : next(n for n, line in enumerate(lines) if line.startswith("Segments:"))]


@pytest.mark.parametrize(
    ("data_format", "expected"),
    [
        (None, []),
        (DataFormat.NUMPY_ARRAY, ["format: numpy .npy (treated as segment 0)"]),
        (DataFormat.NUMPY_SEGMENTS, ["format: numpy .npz"]),
        (DataFormat.NUMPY_STIR_LAYOUT, ["format: numpy .npz (STIR ProjData.as_array layout)"]),
        (DataFormat.DEMO, ["format: synthetic", "note: 3 hot spots, Gaussian TOF kernel"]),
    ],
)
def test_the_format_is_shown_in_words(data_format, expected):
    info = replace(non_tof_source().info, data_format=data_format)
    assert _details(info) == expected
    said = formatting.describe_format(info)
    assert said == (expected[0].removeprefix("format: ") if expected else "in-memory data")


def test_what_stir_says_about_the_scanner_is_shown():
    info = replace(small_demo().info, data_format=None, scanner="mMR", timing_resolution=550.0)
    assert _details(replace(info, tof_mash_factor=11)) == _details(info)  # a source that does not ask for the line
    assert _details(info) == ["scanner: mMR", "timing resolution (ps): 550.0"]
    tof, non_tof = (replace(info, tof_mash_factor=n, tof_mash_factor_known=True) for n in (11, 0))
    assert _details(tof) == [*_details(info), "TOF mashing factor: 11"]
    assert _details(non_tof) == [*_details(info), "TOF mashing factor: 0"]


@pytest.mark.parametrize(("bins", "expected"), [(1, "1 bin"), (2400, "2,400 bins")])
def test_changed_values_are_listed_after_what_the_caller_says(bins, expected):
    info = replace(non_tof_source().info, extra={"tracer": "FDG"}, masked_bins=bins)
    info.found.rounded_counts = True
    assert _details(info) == [
        "tracer: FDG",
        "rounded: some counts above 16,777,216",
        f"masked: {expected}, shown as NaN",
    ]


def test_a_caller_can_name_the_scanner_and_the_format_in_extra():
    extra = {"note": "test 3", "format": "list mode", "scanner": "Biograph"}
    info = ArraySource({0: np.zeros((2, 3, 4))}, extra=extra).info
    assert _details(info) == ["note: test 3", "format: list mode", "scanner: Biograph"]
    assert formatting.describe_format(info, "scan.npy") == "list mode"
    assert formatting.dataset_summary(info).startswith("Scanner: Biograph\n")


def test_a_label_of_the_caller_that_the_viewer_uses_too_is_shown_once():
    data = np.ma.masked_equal([[[1, 2**24 + 1]]], 1)
    info = ArraySource({0: data}, extra={"rounded": "no", "tracer": "FDG", "masked": "no"}).info
    assert _details(info) == [
        "rounded: some counts above 16,777,216",
        "tracer: FDG",
        "masked: 1 bin, shown as NaN",
    ]


class _Renamed:
    """A source of a caller around another one, with its own copy of what that says about the data."""

    def __init__(self, inner: ArraySource) -> None:
        self.info = replace(inner.info, name="mine")
        self.get_segment, self.get_sinogram = inner.get_segment, inner.get_sinogram


@pytest.mark.parametrize("wrap", [lambda source: source, _Renamed], ids=["file", "wrapped"])
def test_rounded_counts_are_shown_with_the_slice_that_has_them(tmp_path, wrap):
    """They are found when the slice is read, long after the file was opened."""
    counts = np.zeros((2, 3, 4), np.int64)
    counts[:, 2] = 2**24 + 1
    np.save(tmp_path / "a.npy", counts)
    pane = ProjectionPaneViewModel()
    pane.show_dataset(ProjDataset(wrap(ArraySource.from_file(tmp_path / "a.npy"))))
    assert "rounded:" not in pane.info_text
    pane.set_value("axial", 2)
    assert "rounded: some counts above 16,777,216\n" in pane.info_text


def test_describe_dataset_gives_the_size_in_megabytes():
    info = ProjDataInfo("n", 0, 0, 0, 99, -50, 49, {0: (0, 24)}, min_tof=0, max_tof=9)  # 2.5 million bins of 4 bytes
    assert "Total bins:  2,500,000  (~10.0 MB as float32)" in formatting.describe_dataset(info)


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


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1,000", 1000.0),
        ("-12,500", -12500.0),
        ("+1,234,567", 1234567.0),
        (" 1,000.5 ", 1000.5),
    ],
)
def test_commas_between_groups_of_three_digits_are_thousands_separators(text: str, value: float):
    assert formatting.parse_number(text) == value


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("1,5", 1.5),
        ("1,0000", 1.0),
        ("0,125", 0.125),  # no thousands group starts with 0
        ("-0,125", -0.125),
        (",125", 0.125),
        ("1234,567", 1234.567),  # four digits before the comma: not a group
        ("1,234e-5", 1.234e-5),
    ],
)
def test_any_other_single_comma_is_a_decimal_comma(text: str, value: float):
    assert formatting.parse_number(text) == value


@pytest.mark.parametrize("text", ["1,000,00", "1,00,000", "1.000,5", "0,000,000", "1,000,", "1,2,3"])
def test_numbers_with_misplaced_commas_are_refused(text: str):
    assert formatting.parse_number(text) is None


def test_tof_data_with_a_single_bin_is_not_called_non_tof():
    """TOF data whose bins were all added into one: STIR still counts it as TOF."""
    info = replace(non_tof_source().info, tof_mash_factor=27)
    assert "TOF bins:    1  (TOF, all in one bin)" in formatting.describe_dataset(info)
    assert "TOF: yes, 1 bin" in formatting.dataset_summary(info).splitlines()
    assert "TOF: no" in formatting.dataset_summary(non_tof_source().info).splitlines()
