# SPDX-License-Identifier: Apache-2.0
"""scripts/measure_memory.py, on data small enough for the test suite."""

import mmap
import sys

import numpy as np
import pytest

from helpers import load_script

mm = load_script("measure_memory")


def small_source():
    return mm.SyntheticTofSource(tof_bins=5, views=8, tangential=9, rings=6, max_segment=2)


def test_synthetic_source_has_the_requested_shape_and_known_values():
    src = small_source()
    i = src.info
    assert i.num_tof_bins == 5 and i.num_views == 8 and i.num_tangential == 9 and list(i.segments) == [-2, -1, 0, 1, 2]
    assert i.num_axial(0) == 6 and i.num_axial(-2) == 4
    seg = src.get_segment(-1, i.min_tof)
    assert seg.shape == i.expected_shape(-1) and seg.dtype == np.float32 and np.all(seg == 2.0)
    assert src.get_sinogram(0, 3, i.max_tof).shape == (8, 9)


def test_run_reports_every_step_and_no_rereads_of_a_cached_slice():
    lines = []
    seg = 8 * 6 * 9 * 4
    rows = mm.run(small_source(), cache_bytes=3 * seg, report=lines.append)
    assert rows[0]["step"] == "open (first slice)" and len(rows) == 8
    assert rows[-1]["rereads"] == 0
    assert all(r["cached_mib"] * mm.MIB <= 3 * seg for r in rows)
    assert any("re-reads" in line for line in lines)


def test_main_parses_the_options(capsys):
    assert (
        mm.main(
            [
                "--tof-bins",
                "3",
                "--views",
                "4",
                "--tangential",
                "5",
                "--rings",
                "3",
                "--max-segment",
                "1",
                "--cache-size",
                "-1",
            ]
        )
        == 0
    )
    assert "cache budget: unlimited" in capsys.readouterr().out


def test_a_file_can_be_measured(tmp_path, capsys):
    """Also a STIR file: it goes through the loader of the viewer."""
    path = tmp_path / "scan.npy"
    np.save(path, np.ones((4, 3, 5), dtype=np.float32))
    assert mm.main([str(path), "--cache-size", "1"]) == 0
    out = capsys.readouterr().out
    assert "1 TOF bins, 4 views, 5 tangential, segments 0..0" in out and "global range, Sum" in out


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux can reset the peak")
def test_each_step_has_a_peak_of_its_own():
    """A large array of one step does not count for the next one."""
    if not mm.reset_peak_rss():
        pytest.skip("this system does not allow a reset of the peak")
    rows, ds, mib = [], mm.ProjDataset(small_source()), 64
    with mm.step("large", ds, rows):
        # new pages from the system: an array may get memory that earlier tests have freed and the process still holds
        big = mmap.mmap(-1, mib * mm.MIB)
        big.write(b"1" * mm.MIB * mib)
    big.close()
    with mm.step("small", ds, rows):
        pass
    assert rows[0]["peak_rss_mib"] - rows[1]["peak_rss_mib"] > mib / 2


def test_data_without_segment_0_can_be_measured(tmp_path, capsys):
    path = tmp_path / "scan.npz"
    np.savez(path, segment_1=np.ones((4, 3, 5), np.float32), segment_2=np.ones((4, 2, 5), np.float32))
    assert mm.main([str(path)]) == 0
    assert "segments 1..2; segment 1 is" in capsys.readouterr().out


def test_no_summary_where_the_peak_cannot_be_reset(monkeypatch):
    """The peak of loading the file would count as the start."""
    monkeypatch.setattr(mm, "reset_peak_rss", lambda: False)
    lines = []
    mm.run(small_source(), cache_bytes=0, report=lines.append)
    assert any("peak RSS so far" in line for line in lines) and not any("above the start" in line for line in lines)


def test_a_missing_file_is_a_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit):
        mm.main([str(tmp_path / "none.hs")])
    assert "no such file" in capsys.readouterr().err
