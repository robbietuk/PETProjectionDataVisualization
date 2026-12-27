# SPDX-License-Identifier: Apache-2.0
import numpy as np
import pytest

from fakes import small_demo
from pet_projection_data_visualization.sources import ArraySource, make_demo_source


def test_demo_info():
    i = small_demo(num_tangential=21, axial_base=10).info
    assert (i.min_segment, i.max_segment) == (-1, 1)
    assert i.num_views == 12 and i.num_tangential == 21 and i.num_tof_bins == 5 and i.is_tof
    assert (i.min_tangential, i.max_tangential) == (-10, 10)  # centred like STIR
    assert i.num_axial(0) == 10 and i.num_axial(1) == 6


def test_demo_is_deterministic_and_seed_dependent():
    a, b, c = small_demo(), small_demo(), small_demo(seed=3)
    np.testing.assert_array_equal(a.get_segment(0, 2), b.get_segment(0, 2))
    assert not np.array_equal(a.get_segment(0, 2), c.get_segment(0, 2))


def test_demo_arrays_are_float32_nonnegative_and_correct_shape():
    src = small_demo()
    for s in src.info.segments:
        for k in src.info.tof_bins:
            a = src.get_segment(s, k)
            assert a.dtype == np.float32 and a.shape == src.info.expected_shape(s) and a.min() >= 0


def test_demo_tof_bins_sum_to_non_tof_ridge():
    """Collapsing TOF bins of a spot gives a bin-independent total: the TOF kernel only redistributes."""
    src = make_demo_source(num_segments=1, num_views=8, num_tangential=41, axial_base=10, tof_bins=15, seed=0)
    total = np.sum([src.get_segment(0, k) for k in src.info.tof_bins], axis=0)
    # with the TOF centre grid wide enough, each view carries (almost) the same total counts
    per_view = total.sum(axis=(1, 2))
    assert per_view.std() / per_view.mean() < 0.35


def test_demo_rejects_even_segment_count():
    with pytest.raises(ValueError, match="must be odd"):
        make_demo_source(num_segments=4)


def test_array_source_accepts_3d_and_4d():
    a3 = np.zeros((6, 3, 5))
    a4 = np.zeros((2, 6, 3, 5))
    assert ArraySource({0: a3}).info.num_tof_bins == 1
    assert ArraySource({0: a4}).info.num_tof_bins == 2


@pytest.mark.parametrize(
    ("segments", "message"),
    [
        ({}, "at least one segment"),
        ({0: np.zeros((4, 4))}, "got 2D"),
        ({0: np.zeros((4, 3, 5)), 1: np.zeros((4, 3, 6))}, "inconsistent with segment 0"),  # tangential mismatch
        ({0: np.zeros((4, 3, 5)), 1: np.zeros((5, 3, 5))}, "inconsistent with segment 0"),  # view mismatch
        ({0: np.zeros((4, 3, 5)), 1: np.zeros((2, 4, 3, 5))}, "inconsistent with segment 0"),  # TOF bin mismatch
        ({0: np.zeros((4, 3, 5)), 2: np.zeros((4, 3, 5))}, "must be contiguous"),  # gap in segment numbers
    ],
)
def test_array_source_validation(segments, message):
    with pytest.raises(ValueError, match=message):
        ArraySource(segments)


def test_array_source_returns_float32_and_respects_tof_offset():
    arr = np.arange(2 * 3 * 2 * 4, dtype=np.float64).reshape(2, 3, 2, 4)
    src = ArraySource({0: arr})
    np.testing.assert_array_equal(src.get_segment(0, 1), arr[1].astype(np.float32))
    assert src.get_segment(0, 0).dtype == np.float32


def test_npy_and_npz_roundtrip(tmp_path):
    arr = small_demo().get_segment(0, 0)
    np.save(tmp_path / "a.npy", arr)
    s = ArraySource.from_file(tmp_path / "a.npy")
    assert s.info.num_views == 12 and s.info.name == "a.npy"
    np.savez(tmp_path / "b.npz", segment_0=arr, segment_1=arr[:, :4, :], **{"segment_-1": arr[:, :4, :]})
    s = ArraySource.from_file(tmp_path / "b.npz")
    assert (s.info.min_segment, s.info.max_segment) == (-1, 1) and s.info.num_axial(1) == 4


def test_npz_with_bad_key_and_unknown_suffix(tmp_path):
    np.savez(tmp_path / "c.npz", foo=np.zeros((4, 3, 5)))
    with pytest.raises(ValueError, match="segment_<n>"):
        ArraySource.from_file(tmp_path / "c.npz")
    with pytest.raises(ValueError, match="unsupported"):
        ArraySource.from_file(tmp_path / "d.txt")


def _with_values(values, dtype):
    arr = np.zeros((2, 4, 3, 5), dtype=dtype)
    arr[1, 3, 2, : len(values)] = values
    return arr


@pytest.mark.parametrize(
    ("values", "dtype"),
    [
        ([2**24 + 1], np.int32),
        ([-(2**24) - 1], np.int64),
        ([2**24 + 1], np.uint32),
        ([2**24 + 1], ">i8"),
        ([2**24 + 1], np.float64),
        ([2**60 + 1], np.int64),  # float64 would round it to the same number as float32
        ([2**63 - 1], np.int64),  # rounds to 2**63, which int64 does not hold
        ([2**64 - 1], np.uint64),
        ([np.nan, np.inf, 2**24 + 1], np.float64),
    ],
)
def test_info_says_when_large_counts_are_rounded(values, dtype):
    info = ArraySource({0: np.zeros((2, 4, 3, 5)), 1: _with_values(values, dtype)}).info
    assert info.extra["rounded"] == "some counts above 16,777,216"


@pytest.mark.parametrize(
    ("values", "dtype"),
    [
        ([2**24, -(2**24), 2**24 + 2, 2**62], np.int64),
        ([2**63], np.uint64),
        ([2**24 + 2, 0.1, np.nan, np.inf, -np.inf], np.float64),  # 0.1 is not exact either, but is no count
        ([2.0**24 - 0.5], np.float64),
        ([2**24 + 1], np.float32),  # rounded before the viewer got it
        ([255], np.uint8),
    ],
)
def test_info_says_nothing_when_no_large_count_is_rounded(values, dtype):
    assert "rounded" not in ArraySource({0: _with_values(values, dtype)}).info.extra


def test_every_file_layout_says_when_counts_are_rounded(tmp_path):
    arr = np.full((2, 4, 3, 5), 2**24 + 1)
    np.save(tmp_path / "a.npy", arr)
    np.savez(tmp_path / "b.npz", segment_0=arr)
    np.savez(tmp_path / "c.npz", as_array=arr, axial_counts=[4])
    for name in ("a.npy", "b.npz", "c.npz"):
        extra = ArraySource.from_file(tmp_path / name).info.extra
        assert "rounded" in extra, name
        assert "format" in extra, name


def test_a_rounded_segment_is_reported_when_the_next_one_is_exact():
    segments = {0: np.full((4, 3, 5), 2**24 + 1), 1: np.zeros((4, 3, 5))}
    assert "rounded" in ArraySource(segments).info.extra


def test_lists_of_counts_are_checked_and_complex_ones_refused():
    assert "rounded" in ArraySource({0: [[[2**24 + 1]]]}).info.extra
    assert "rounded" in ArraySource.from_stir_as_array([[[2**24 + 1]]], [1]).info.extra
    with pytest.raises(TypeError, match="complex"):
        ArraySource({0: [[[1 + 2j]]]})
    with pytest.raises(TypeError, match="complex"):
        ArraySource.from_stir_as_array([[[1 + 2j]]], [1])


@pytest.mark.parametrize(
    ("dtype", "what"),
    [
        (np.complex64, "complex numbers"),
        (np.complex128, "complex numbers"),
        ("M8[D]", "dates or times"),
        ("m8[s]", "dates or times"),
        ("U3", "text"),
        ("S3", "text"),
        ([("counts", np.float64)], "values of type void64"),
        (object, "values of type object"),
    ],
)
def test_values_that_are_not_real_numbers_are_refused(dtype, what):
    """float32 would take them all: a complex number without its imaginary part, a date as a day count."""
    arr = np.zeros((4, 3, 5), dtype=dtype)
    message = f"segment 1: holds {what}, but only true/false, whole and real numbers can be shown"
    with pytest.raises(TypeError, match=message):
        ArraySource({0: np.zeros((4, 3, 5)), 1: arr})
    with pytest.raises(TypeError, match=message.replace("segment 1", "segment 0")):
        ArraySource.from_stir_as_array(arr, [4])


@pytest.mark.parametrize("dtype", [bool, np.uint8, ">i2", np.uint64, np.float16, ">f4", np.float64, np.longdouble])
def test_every_real_number_type_is_shown(dtype):
    arr = np.ones((4, 3, 5), dtype=dtype)
    np.testing.assert_array_equal(ArraySource({0: arr}).get_segment(0, 0), np.ones((4, 3, 5), np.float32))


@pytest.mark.filterwarnings("error")  # no numpy warning on the terminal either
@pytest.mark.parametrize("value", [1e300, -1e300, 3.5e38])
def test_values_beyond_the_float32_range_are_refused(value):
    with pytest.raises(ValueError, match=r"segment 1: holds values beyond ±3\.4e\+38"):
        ArraySource({0: np.zeros((2, 4, 3, 5)), 1: _with_values([np.nan, 1, value], np.float64)})


def test_infinite_values_and_the_largest_float32_are_shown():
    values = [np.inf, -np.inf, np.nan, float(np.finfo(np.float32).max)]
    source = ArraySource({0: _with_values(values, np.float64)})
    np.testing.assert_array_equal(source.get_sinogram(0, 2, 1)[3, :4], np.array(values, np.float32))


def test_every_file_layout_refuses_values_that_cannot_be_shown(tmp_path):
    for arr, error in ((np.full((2, 4, 3, 5), 1 + 2j), TypeError), (np.full((2, 4, 3, 5), 1e300), ValueError)):
        np.save(tmp_path / "a.npy", arr)
        np.savez(tmp_path / "b.npz", segment_0=arr)
        np.savez(tmp_path / "c.npz", as_array=arr, axial_counts=[4])
        for name in ("a.npy", "b.npz", "c.npz"):
            with pytest.raises(error, match="segment 0: holds"):
                ArraySource.from_file(tmp_path / name)
