# SPDX-License-Identifier: Apache-2.0
import dataclasses
import io
import re
from typing import Any

import numpy as np
import pytest

from fakes import non_tof_source, shifted_tof_source, small_demo
from helpers import need
from pet_projection_data_visualization.model import DataFormat, GeometryNote, ProjDataset, Selection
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


@pytest.mark.parametrize(
    ("shape", "missing"),
    [
        ((4, 0, 5), "0 axial positions"),
        ((0, 3, 5), "0 views"),
        ((4, 3, 0), "0 tangential positions"),
        ((0, 4, 3, 5), "0 TOF bins"),
        ((4, 0, 0), "0 axial positions and 0 tangential positions"),
    ],
)
def test_an_empty_array_is_refused_with_the_name_of_the_empty_axis(shape, missing):
    with pytest.raises(ValueError, match=rf"^segment 0 is empty: its array has {missing}$"):
        ArraySource({0: np.zeros(shape)})


def test_the_empty_segment_is_named_among_full_ones():
    with pytest.raises(ValueError, match=r"^segment 1 is empty: its array has 0 views$"):
        ArraySource({0: np.zeros((4, 3, 5)), 1: np.zeros((0, 3, 5))})


def test_an_empty_stir_export_names_the_axis_in_its_own_layout():
    with pytest.raises(ValueError, match=r"^segment 0 is empty: its array has 0 views$"):
        ArraySource.from_stir_as_array(np.zeros((1, 3, 0, 5)), [3])  # (tof, sinograms, views, tangential)


def test_array_source_returns_float32_and_respects_tof_offset():
    arr = np.arange(2 * 3 * 2 * 4, dtype=np.float64).reshape(2, 3, 2, 4)
    src = ArraySource({0: arr})
    np.testing.assert_array_equal(src.get_segment(0, 1), arr[1].astype(np.float32))
    assert src.get_segment(0, 0).dtype == np.float32


@pytest.mark.parametrize("dtype", [np.float32, np.float64])
@pytest.mark.parametrize("shape", [(4, 3, 5), (2, 4, 3, 5)])
def test_changing_the_array_later_does_not_change_the_data(shape, dtype):
    arr = np.ones(shape, dtype=dtype)
    for src in (ArraySource({0: arr}), ArraySource.from_stir_as_array(arr, [shape[-3]])):
        arr[...] = 7
        assert np.all(src.get_segment(0, 0) == 1)
        arr[...] = 1


def test_the_picture_agrees_with_its_statistics_after_the_array_is_changed():
    arr = np.ones((4, 3, 5), dtype=np.float32)
    dataset = ProjDataset(ArraySource({0: arr}))
    image = dataset.slice(Selection.initial(dataset.info))
    stats = dataset.stats(image)
    arr[...] = 7
    assert stats.maximum == image.data.max() == 1


def test_an_array_can_be_used_without_a_copy():
    arr = np.ones((4, 3, 5), dtype=np.float32)
    assert np.shares_memory(ArraySource({0: arr}, copy=False).get_segment(0, 0), arr)


def test_files_that_are_read_whole_are_not_held_in_memory_twice(tmp_path, monkeypatch):
    arr = np.ones((2, 4, 3, 5), dtype=np.float32)
    np.save(tmp_path / "a.npy", np.asfortranarray(arr))
    np.savez_compressed(tmp_path / "b.npz", segment_0=arr)
    np.savez_compressed(tmp_path / "c.npz", as_array=arr, axial_counts=[4])
    read = []
    read_array = np.lib.format.read_array

    def remember(*args, **kwargs):
        read.append(read_array(*args, **kwargs))
        return read[-1]

    monkeypatch.setattr(np.lib.format, "read_array", remember)
    for name in ("a.npy", "b.npz", "c.npz"):
        data = ArraySource.from_file(tmp_path / name).get_segment(0, 0)
        assert any(np.shares_memory(data, a) for a in read), name


@pytest.mark.parametrize(("bins", "numbers"), [(1, [0]), (2, [-1, 0]), (4, [-2, -1, 0, 1]), (5, [-2, -1, 0, 1, 2])])
def test_a_stir_export_has_the_tof_bin_numbers_of_stir(tmp_path, bins, numbers):
    exported = np.arange(bins * 3 * 4 * 5).reshape(bins, 3, 4, 5)  # (tof, sinograms, views, tangential)
    np.savez(tmp_path / "export.npz", as_array=exported, axial_counts=[3])
    src = ArraySource.from_file(tmp_path / "export.npz")
    assert list(src.info.tof_bins) == numbers
    for index, tof_bin in enumerate(numbers):
        np.testing.assert_array_equal(src.get_segment(0, tof_bin), exported[index].transpose(1, 0, 2))
        np.testing.assert_array_equal(src.get_sinogram(0, 2, tof_bin), exported[index, 2])
        np.testing.assert_array_equal(src.get_viewgram(0, 1, tof_bin), src.get_segment(0, tof_bin)[1])


def test_tof_bins_of_other_arrays_are_numbered_from_0(tmp_path):
    np.savez(tmp_path / "segments.npz", segment_0=np.zeros((5, 4, 3, 5)))
    assert list(ArraySource.from_file(tmp_path / "segments.npz").info.tof_bins) == [0, 1, 2, 3, 4]


def test_npy_and_npz_roundtrip(tmp_path):
    arr = small_demo().get_segment(0, 0)
    np.save(tmp_path / "a.npy", arr)
    s = ArraySource.from_file(tmp_path / "a.npy")
    assert s.info.num_views == 12 and s.info.name == "a.npy"
    np.savez(tmp_path / "b.npz", segment_0=arr, segment_1=arr[:, :4, :], **{"segment_-1": arr[:, :4, :]})
    s = ArraySource.from_file(tmp_path / "b.npz")
    assert (s.info.min_segment, s.info.max_segment) == (-1, 1) and s.info.num_axial(1) == 4


def _saved(save, *args, **arrays) -> bytes:
    file = io.BytesIO()
    save(file, *args, **arrays)
    return file.getvalue()


_NPY = _saved(np.save, np.ones((2, 3, 4), np.float32))
_NPZ = _saved(np.savez, segment_0=np.ones((2, 3, 4), np.float32))


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("page.npy", b"<!DOCTYPE html><html></html>"),
        ("page.npz", b"<!DOCTYPE html><html></html>"),
        ("empty.npy", b""),
        ("empty.npz", b""),
        ("cut.npy", _NPY[:4]),
        ("cut.npz", _NPZ[:-30]),
        ("archive.npy", _NPZ),
        ("array.npz", _NPY),
    ],
)
def test_a_file_that_is_not_what_its_name_says_is_called_that(tmp_path, name, content):
    """numpy says "pickled data" for some of these, and how to load it unsafely."""
    (tmp_path / name).write_bytes(content)
    with pytest.raises(ValueError, match=rf"^{name} is not a numpy {name[-4:]} file, or it is damaged$"):
        ArraySource.from_file(tmp_path / name)


def test_an_incomplete_array_keeps_numpys_reason(tmp_path):
    (tmp_path / "a.npy").write_bytes(_NPY[:-20])
    with pytest.raises(ValueError, match="could only read"):
        ArraySource.from_file(tmp_path / "a.npy")


def test_npz_with_bad_key_and_unknown_suffix(tmp_path):
    np.savez(tmp_path / "c.npz", foo=np.zeros((4, 3, 5)))
    with pytest.raises(ValueError, match="segment_<n>"):
        ArraySource.from_file(tmp_path / "c.npz")
    with pytest.raises(ValueError, match="unsupported"):
        ArraySource.from_file(tmp_path / "d.txt")


@pytest.mark.parametrize(
    ("again", "message"),
    [
        ("segment_01", r"segment 1 more than once \('segment_1' and 'segment_01'\)"),
        ("segment_00", r"segment 0 more than once \('segment_0' and 'segment_00'\)"),
    ],
)
def test_npz_with_two_entries_for_one_segment_is_refused(tmp_path, again, message):
    """Different names can mean the same segment; neither entry may win silently."""
    arr = np.zeros((4, 3, 5))
    entries: dict[str, Any] = {"segment_0": arr, "segment_1": arr, again: arr}
    np.savez(tmp_path / "twice.npz", **entries)
    with pytest.raises(ValueError, match=r"twice\.npz has " + message):
        ArraySource.from_file(tmp_path / "twice.npz")


@pytest.mark.parametrize(
    ("segment_numbers", "message"),
    [
        ([0, 1, 1], r"segment 1 is given more than once in the segment numbers \[0, 1, 1\]"),  # a lost minus sign
        ([0, 0, 0], r"segment 0 is given more than once in the segment numbers \[0, 0, 0\]"),
    ],
)
def test_as_array_npz_with_a_repeated_segment_number_is_refused(tmp_path, segment_numbers, message):
    np.savez(
        tmp_path / "export.npz",
        as_array=np.zeros((1, 7, 4, 5)),
        axial_counts=[3, 2, 2],
        segment_numbers=segment_numbers,
    )
    with pytest.raises(ValueError, match=message):
        ArraySource.from_file(tmp_path / "export.npz")


@pytest.mark.parametrize("numbers", [[0, 1, 2], [0, 1, -1, 2], [1, 0, -1]])
def test_the_segment_numbers_of_an_as_array_npz_say_which_segment_is_which(tmp_path, numbers):
    counts = [4, 3, 2, 1][: len(numbers)]
    exported = np.arange(sum(counts) * 6 * 5).reshape(1, sum(counts), 6, 5)  # (tof, sinograms, views, tangential)
    np.savez(tmp_path / "export.npz", as_array=exported, axial_counts=counts, segment_numbers=numbers)
    src = ArraySource.from_file(tmp_path / "export.npz")
    assert list(src.info.segments) == sorted(numbers)
    start = 0
    for segment, count in zip(numbers, counts, strict=True):
        part = exported[0, start : start + count].transpose(1, 0, 2)
        np.testing.assert_array_equal(src.get_segment(segment, 0), part)
        start += count


def test_an_as_array_npz_without_the_tof_axis_is_one_tof_bin(tmp_path):
    """As old STIR versions return it."""
    exported = np.arange(7 * 4 * 5).reshape(7, 4, 5)
    np.savez(tmp_path / "export.npz", as_array=exported, axial_counts=[3, 2, 2])
    src = ArraySource.from_file(tmp_path / "export.npz")
    assert list(src.info.segments) == [-1, 0, 1] and list(src.info.tof_bins) == [0]
    for segment, part in ((0, exported[:3]), (1, exported[3:5]), (-1, exported[5:])):
        np.testing.assert_array_equal(src.get_segment(segment, 0), part.transpose(1, 0, 2))


def test_an_as_array_npz_with_an_unexpected_key_is_refused(tmp_path):
    entries: dict[str, Any] = {"as_array": np.zeros((1, 3, 4, 5)), "axial_counts": [3], "segment_number": [0]}
    np.savez(tmp_path / "export.npz", **entries)
    with pytest.raises(ValueError, match=r"^unexpected keys \['segment_number'\] in export\.npz$"):
        ArraySource.from_file(tmp_path / "export.npz")


@pytest.mark.parametrize("counts", [[3, 0], [4, -1], [0]])
def test_an_axial_count_below_1_is_refused(tmp_path, counts):
    np.savez(tmp_path / "export.npz", as_array=np.zeros((1, 3, 4, 5)), axial_counts=counts)
    with pytest.raises(ValueError, match="axial counts must be positive, got " + re.escape(str(counts))):
        ArraySource.from_file(tmp_path / "export.npz")


@pytest.mark.parametrize(("count", "first", "last"), [(1, 0, 0), (4, -2, 1), (5, -2, 2)])
def test_tangential_positions_are_numbered_as_in_stir(count, first, last):
    info = ArraySource({0: np.zeros((4, 3, count))}).info
    assert (info.min_tangential, info.max_tangential) == (first, last)


# ---- scanner geometry (#54) ---------------------------------------------------------------------------
def test_numpy_data_has_no_geometry():
    info = non_tof_source().info
    assert info.geometry is None and info.geometry_note == GeometryNote.MISSING


def test_demo_geometry_covers_every_bin():
    info = make_demo_source().info
    g = need(info.geometry)
    assert g.invented
    for seg in info.segments:
        lo, hi = info.axial_range(seg)
        for axial in range(lo, hi + 1):
            for view in (info.min_view, info.max_view):
                for tangential in (info.min_tangential, info.max_tangential):
                    ends = need(g.lor_ends(seg, view, axial, tangential))
                    np.testing.assert_allclose(np.hypot(ends[:, 0], ends[:, 1]), 410)
                    assert np.abs(ends[:, 2]).max() <= g.axial_length / 2


def test_demo_tof_positions_agree_with_the_phantom():
    """The brightest TOF bin on a hot spot's LOR covers the spot."""
    # the spot at (-12, 4) in tangential units of 8 mm: view 0 has phi = 0, so its LOR has s = -12 * 8 and u = 4 * 8
    src = make_demo_source()
    axial, tangential = 8, -12
    profile = [src.get_segment(0, k)[0, axial, tangential - src.info.min_tangential] for k in src.info.tof_bins]
    part = need(need(src.info.geometry).tof_part(0, 0, axial, tangential, int(np.argmax(profile))))
    assert part[:, 1].min() <= 32 <= part[:, 1].max()


def test_info_with_geometry_can_be_compared_and_replaced():
    a, b = make_demo_source().info, make_demo_source().info
    assert a == b and dataclasses.replace(a, name="x").geometry == a.geometry


def test_a_very_wide_demo_still_fits_its_scanner():
    g = need(make_demo_source(num_tangential=201).info.geometry)
    assert max(map(abs, g.s)) == pytest.approx(300)


def test_a_demo_with_one_tof_bin_has_no_tof_positions():
    assert need(make_demo_source(tof_bins=1).info.geometry).k is None


def test_shifted_tof_bins_keep_their_positions():
    g = need(shifted_tof_source(-2).info.geometry)
    expected = need(small_demo().info.geometry).tof_part(0, 0, 0, 0, 0)
    np.testing.assert_allclose(need(g.tof_part(0, 0, 0, 0, -2)), need(expected))


def test_geometry_fits_only_the_data_it_was_made_for():
    info = make_demo_source().info
    g = need(info.geometry)
    assert info.geometry_fits()
    changes: tuple[dict[str, Any], ...] = (
        {"phi": g.phi[:3]},
        {"min_view": 5},
        {"min_tangential": 0},
        {"s": g.s[1:]},
        {"k": None},
        {"min_tof": 2},
        {"min_axial": dict.fromkeys(g.m, 1)},
    )
    for wrong in changes:
        assert not dataclasses.replace(info, geometry=dataclasses.replace(g, **wrong)).geometry_fits(), wrong
    assert not dataclasses.replace(info, geometry=None).geometry_fits()


@pytest.mark.parametrize("size", [{}, {"axial_base": 4}, {"num_segments": 13}])
def test_every_demo_lor_ends_inside_the_invented_scanner(size):
    g = need(make_demo_source(**size).info.geometry)
    assert max(abs(m) + abs(g.h[seg]) for seg, row in g.m.items() for m in row) < g.axial_length / 2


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
    assert info.found.rounded_counts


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
    assert not ArraySource({0: _with_values(values, dtype)}).info.found.rounded_counts


def test_every_file_layout_says_when_counts_are_rounded(tmp_path):
    arr = np.full((2, 4, 3, 5), 2**24 + 1)
    np.save(tmp_path / "a.npy", arr)
    np.savez(tmp_path / "b.npz", segment_0=arr)
    np.savez(tmp_path / "c.npz", as_array=arr, axial_counts=[4])
    for name, data_format in (
        ("a.npy", DataFormat.NUMPY_ARRAY),
        ("b.npz", DataFormat.NUMPY_SEGMENTS),
        ("c.npz", DataFormat.NUMPY_STIR_LAYOUT),
    ):
        source = ArraySource.from_file(tmp_path / name)
        source.get_segment(0, source.info.min_tof)
        assert source.info.found.rounded_counts, name
        assert source.info.data_format is data_format, name


def test_a_rounded_segment_is_reported_when_the_next_one_is_exact():
    segments = {0: np.full((4, 3, 5), 2**24 + 1), 1: np.zeros((4, 3, 5))}
    assert ArraySource(segments).info.found.rounded_counts


def _masked(dtype=np.float32, hidden=1e6):
    """Two TOF bins that count 0 to 3, with one bin of the last one masked."""
    arr = np.ma.masked_array(np.arange(2 * 4 * 3 * 5).reshape(2, 4, 3, 5) % 4, dtype=dtype)
    arr[1, 3, 2, 4] = hidden
    arr[1, 3, 2, 4] = np.ma.masked
    return arr


def _assert_masked_bin_is_nan(source, tof_bin=1):
    expected = (np.arange(2 * 4 * 3 * 5).reshape(2, 4, 3, 5) % 4).astype(np.float32)
    expected[1, 3, 2, 4] = np.nan
    np.testing.assert_array_equal(source.get_segment(0, tof_bin - 1), expected[0])
    np.testing.assert_array_equal(source.get_segment(0, tof_bin), expected[1])
    assert source.info.masked_bins == 1


@pytest.mark.parametrize("copy", [True, False])
@pytest.mark.parametrize(
    ("dtype", "hidden"),
    [
        (np.float32, 1e6),
        (np.int16, 9999),
        (np.int64, 2**24 + 1),  # would be reported as rounded
        (np.float64, 1e300),  # would be refused
    ],
)
def test_masked_values_are_shown_as_nan(dtype, hidden, copy):
    arr = _masked(dtype, hidden)
    source = ArraySource({0: arr}, copy=copy)
    _assert_masked_bin_is_nan(source)
    assert not source.info.found.rounded_counts
    assert arr.data[1, 3, 2, 4] == dtype(hidden)  # the caller's array is left alone


def test_masked_values_in_lists_are_shown_as_nan():
    arr = _masked()
    _assert_masked_bin_is_nan(ArraySource({0: [arr[0], arr[1]]}))
    _assert_masked_bin_is_nan(ArraySource({0: [list(tof) for tof in arr]}))
    _assert_masked_bin_is_nan(ArraySource({0: [arr.data[0], arr[1]]}))
    row: Any = [1, np.ma.masked, 3]
    np.testing.assert_array_equal(ArraySource({0: [[row]]}).get_segment(0, 0), [[[1, np.nan, 3]]])


def test_masked_values_in_stirs_layout_are_shown_as_nan():
    _assert_masked_bin_is_nan(ArraySource.from_stir_as_array(_masked().transpose(0, 2, 1, 3), [3]), tof_bin=0)


def test_info_counts_the_masked_bins_of_all_segments():
    masked = np.ma.masked_equal(np.zeros((40, 3, 10)), 0)
    assert ArraySource({0: masked, 1: masked}).info.masked_bins == 2400


def test_an_array_that_masks_nothing_is_like_a_plain_one():
    values = np.ones((4, 3, 5), dtype=np.float32)
    source = ArraySource({0: np.ma.masked_array(values, mask=False)}, copy=False)
    assert source.info.masked_bins == 0
    assert type(source.get_segment(0, 0)) is np.ndarray
    assert np.shares_memory(source.get_segment(0, 0), values)


def test_a_masked_array_of_an_unsupported_type_is_refused():
    fields = np.ma.masked_array(np.zeros((4, 3, 5), dtype=[("a", "f4")]), mask=True)
    for values in (fields, np.ma.masked_equal(np.zeros((4, 3, 5), dtype=complex), 0)):
        with pytest.raises(TypeError, match="only true/false, whole and real numbers"):
            ArraySource({0: values})


def test_lists_of_counts_are_checked_and_complex_ones_refused():
    assert ArraySource({0: [[[2**24 + 1]]]}).info.found.rounded_counts
    assert ArraySource.from_stir_as_array([[[2**24 + 1]]], [1]).info.found.rounded_counts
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
        (object, "Python objects"),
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


def _open_and_read(path):
    source = ArraySource.from_file(path)
    source.get_segment(0, source.info.min_tof)


def test_every_file_layout_refuses_values_that_cannot_be_shown(tmp_path):
    for arr, error in ((np.full((2, 4, 3, 5), 1 + 2j), TypeError), (np.full((2, 4, 3, 5), 1e300), ValueError)):
        np.save(tmp_path / "a.npy", arr)
        np.savez(tmp_path / "b.npz", segment_0=arr)
        np.savez(tmp_path / "c.npz", as_array=arr, axial_counts=[4])
        for name in ("a.npy", "b.npz", "c.npz"):
            with pytest.raises(error, match="segment 0: holds"):
                _open_and_read(tmp_path / name)
