# SPDX-License-Identifier: Apache-2.0
"""numpy files are read part by part, so that the memory limit holds for them too (#140)."""

from __future__ import annotations

import os
import tracemalloc
from pathlib import Path

import numpy as np
import pytest

from pet_projection_data_visualization.model import ProjDataset, Selection, SliceMode, TofMode
from pet_projection_data_visualization.sources import ArraySource

LAYOUTS = ("a.npy", "segments.npz", "export.npz")
COUNTS = np.arange(3 * 4 * 6 * 5).reshape(3, 4, 6, 5)  # (tof, views, axial, tangential)


def _save(folder: Path, name: str, arr: np.ndarray) -> Path:
    """``arr``, (tof, views, axial, tangential), as one file; the archives hold it as segments 0, 1 and -1."""
    path = folder / name
    parts = [arr[:, :, :2], arr[:, :, 2:3], arr[:, :, 3:]]
    if name == "a.npy":
        np.save(path, arr)
    elif name == "segments.npz":
        np.savez(path, segment_0=parts[0], segment_1=parts[1], **{"segment_-1": parts[2]})
    else:
        np.savez(path, as_array=arr.transpose(0, 2, 1, 3), axial_counts=[p.shape[2] for p in parts])
    return path


@pytest.mark.parametrize("name", LAYOUTS)
@pytest.mark.parametrize("dtype", ["<f4", "<f8", ">f4", ">i2", "<i8", "f2", "?"])
def test_every_part_of_a_file_is_the_one_asked_for(tmp_path, name, dtype):
    arr = COUNTS.astype(dtype)
    src = ArraySource.from_file(_save(tmp_path, name, arr))
    parts = {0: arr} if name == "a.npy" else {0: arr[:, :, :2], 1: arr[:, :, 2:3], -1: arr[:, :, 3:]}
    assert not src.in_memory and set(src.info.segments) == set(parts)
    for seg, part in parts.items():
        for index, tof in enumerate(src.info.tof_bins):
            expected = part[index].astype(np.float32)
            whole = src.get_segment(seg, tof)
            assert whole.dtype == np.float32 and whole.dtype.isnative
            np.testing.assert_array_equal(whole, expected)
            for axial in range(expected.shape[1]):
                np.testing.assert_array_equal(src.get_sinogram(seg, axial, tof), expected[:, axial])
            for view in range(expected.shape[0]):
                np.testing.assert_array_equal(src.get_viewgram(seg, view, tof), expected[view])


@pytest.mark.parametrize("name", ["a.npy", "segments.npz"])
def test_a_file_without_tof_is_read_in_parts(tmp_path, name):
    path = tmp_path / name
    if name == "a.npy":
        np.save(path, COUNTS[1])
    else:
        np.savez(path, segment_0=COUNTS[1])
    src = ArraySource.from_file(path)
    assert not src.in_memory and not src.info.is_tof
    np.testing.assert_array_equal(src.get_segment(0, 0), COUNTS[1])


@pytest.mark.parametrize("name", LAYOUTS)
def test_the_memory_limit_holds_for_files(tmp_path, name):
    arr = np.ones((16, 64, 64, 64), dtype=np.float64)  # 32 MiB, 1 MiB per TOF bin as float32
    path = _save(tmp_path, name, arr)
    tracemalloc.start()
    try:
        src = ArraySource.from_file(path)
        assert tracemalloc.get_traced_memory()[1] < 1 << 20, "opening reads the values"
        dataset = ProjDataset(src, cache_bytes=2 << 20)
        sel = Selection.initial(dataset.info)
        for mode in SliceMode:
            for tof in dataset.info.tof_bins:
                dataset.slice(sel.with_slice_mode(mode).with_value(dataset.info, "tof", tof))
        for segment in dataset.info.segments:
            dataset.segment_array(segment, TofMode.SUM)
            for tof in dataset.info.tof_bins:
                dataset.segment_array(segment, tof_bin=tof)
        assert tracemalloc.get_traced_memory()[1] < 12 << 20
    finally:
        tracemalloc.stop()


@pytest.mark.parametrize("name", ["fortran.npy", "compressed.npz"])
def test_files_that_cannot_be_read_in_parts_are_read_whole(tmp_path, name):
    path = tmp_path / name
    if name == "fortran.npy":
        np.save(path, np.asfortranarray(COUNTS))
    else:
        np.savez_compressed(path, segment_0=COUNTS)
    src = ArraySource.from_file(path)
    assert src.in_memory
    np.testing.assert_array_equal(src.get_segment(0, 1), COUNTS[1])


def _rewrite(path: Path, change: str) -> None:
    before = path.stat()
    if change == "shorter":
        with path.open("r+b") as file:
            file.truncate(before.st_size // 2)
    else:
        path.write_bytes(path.read_bytes()[::-1])
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns + (change == "same size") * 10**9))


@pytest.mark.parametrize("name", LAYOUTS)
@pytest.mark.parametrize("change", ["shorter", "same size"])
def test_old_and_new_data_are_not_mixed_when_the_file_is_rewritten(tmp_path, name, change):
    path = _save(tmp_path, name, COUNTS)
    src = ArraySource.from_file(path)
    tof = src.info.min_tof
    src.get_segment(0, tof)
    _rewrite(path, change)
    for read in (src.get_segment, lambda s, t: src.get_sinogram(s, 0, t), lambda s, t: src.get_viewgram(s, 0, t)):
        with pytest.raises(OSError, match="the file has changed since it was opened"):
            read(0, tof)


def test_an_incomplete_file_is_refused_when_it_is_opened(tmp_path):
    path = _save(tmp_path, "a.npy", COUNTS)
    path.write_bytes(path.read_bytes()[:-8])
    with pytest.raises(ValueError, match=r"reshape|read all data"):
        ArraySource.from_file(path)


@pytest.mark.parametrize("shape", [(-3, -4, 6, 5), (True, 4, 6, 5)])
def test_a_header_with_an_impossible_shape_is_refused_when_it_is_opened(tmp_path, shape):
    path = tmp_path / "a.npy"
    with path.open("wb") as file:
        np.lib.format.write_array_header_1_0(file, {"descr": "<i8", "fortran_order": False, "shape": shape})
        file.write(COUNTS.astype("<i8").tobytes())
    with pytest.raises((ValueError, TypeError)):
        ArraySource.from_file(path)


def test_a_relative_path_is_still_found_from_another_folder(tmp_path, monkeypatch):
    _save(tmp_path, "a.npy", COUNTS)
    (tmp_path / "other").mkdir()
    monkeypatch.chdir(tmp_path)
    src = ArraySource.from_file("a.npy")
    monkeypatch.chdir(tmp_path / "other")
    np.testing.assert_array_equal(src.get_segment(0, 2), COUNTS[2])


@pytest.mark.parametrize("name", LAYOUTS)
def test_values_that_cannot_be_shown_are_refused_where_they_are(tmp_path, name):
    arr = COUNTS.astype(np.float64)
    arr[1, 2, 0, 3] = 1e300  # in segment 0
    src = ArraySource.from_file(_save(tmp_path, name, arr))
    src.get_segment(0, src.info.min_tof)
    for read in (src.get_segment, lambda s, t: src.get_sinogram(s, 0, t), lambda s, t: src.get_viewgram(s, 2, t)):
        with pytest.raises(ValueError, match="segment 0: holds values beyond"):
            read(0, src.info.min_tof + 1)


@pytest.mark.parametrize("name", LAYOUTS)
def test_rounded_counts_are_reported_once_they_are_read(tmp_path, name):
    arr = COUNTS.copy()
    arr[1, 2, 0, 3] = 2**24 + 1
    src = ArraySource.from_file(_save(tmp_path, name, arr))
    src.get_segment(0, src.info.min_tof)
    assert "rounded" not in src.info.extra
    src.get_viewgram(0, 2, src.info.min_tof + 1)
    assert src.info.extra["rounded"] == "some counts above 16,777,216"


def test_segments_of_arrays_in_memory_do_not_count_towards_the_limit():
    """The caches only refer to them: dropping them frees nothing, and they must not push out a Sum."""
    src = ArraySource({0: np.ones((3, 4, 6, 5))})
    assert src.in_memory
    dataset = ProjDataset(src, cache_bytes=4 * 6 * 5 * 4)  # one segment
    total = dataset.segment_array(0, TofMode.SUM)
    for tof in dataset.info.tof_bins:
        dataset.segment_array(0, tof_bin=tof)
    assert dataset.cached_bytes == total.nbytes
    assert dataset.segment_array(0, TofMode.SUM) is total
