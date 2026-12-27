# SPDX-License-Identifier: Apache-2.0
"""A file that is written to while it is open: what was read before must not be mixed with what is in it now."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from fakes import FakeProjData, make_fake_stir
from helpers import need
from pet_projection_data_visualization.model import ProjDataset, SliceMode, TofMode
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway
from pet_projection_data_visualization.viewmodel import TofDisplay, ViewerViewModel

HEADER = "!INTERFILE :=\n!name of data file := scan.s\n"
CHANGED = "the file has changed since it was opened; open it again when it is completely written"


class Scan:
    """``scan.hs`` and ``scan.s``. The values are in the fake ``pd``; ``rewrite`` changes them and the file."""

    def __init__(self, folder: Path) -> None:
        self.header, self.data = folder / "scan.hs", folder / "scan.s"
        self.header.write_text(HEADER, encoding="utf-8")
        self.data.write_bytes(b"data")
        for path in (self.header, self.data):
            os.utime(path, (1e9, 1e9))  # a while ago: a write changes the time also where clocks are coarse
        self.pd = FakeProjData()
        self.gateway = SwigStirGateway(stir_module=make_fake_stir(self.pd))

    def rewrite(self) -> None:
        for part, values in self.pd.data.items():
            self.pd.data[part] = np.ones_like(values)
        self.data.write_bytes(b"atad")

    def dataset(self) -> ProjDataset:
        return ProjDataset(open_stir_source(self.header, gateway=self.gateway))


@pytest.fixture
def scan(tmp_path: Path) -> Scan:
    return Scan(tmp_path)


READS: dict[str, Callable[[ProjDataset], object]] = {
    "sum": lambda ds: ds.segment_array(0, TofMode.SUM),
    "mean": lambda ds: ds.segment_array(0, TofMode.MEAN),
    "max": lambda ds: ds.segment_array(0, TofMode.MAX),
    "another TOF bin": lambda ds: ds.segment_array(0, TofMode.BIN, 1),
    "TOF profile": lambda ds: ds.tof_profile(0, 0, 0, ds.info.min_tangential),
    "TOF profile in a viewgram": lambda ds: ds.tof_profile(0, 0, 0, ds.info.min_tangential, SliceMode.VIEWGRAM),
}


@pytest.mark.parametrize("read", READS.values(), ids=READS)
def test_old_and_new_values_are_not_mixed(scan: Scan, read: Callable[[ProjDataset], object]):
    dataset = scan.dataset()
    old = dataset.segment_array(0, TofMode.BIN, 0).copy()
    scan.rewrite()
    for _ in range(2):
        with pytest.raises(RuntimeError, match=CHANGED):
            read(dataset)
    np.testing.assert_array_equal(dataset.segment_array(0, TofMode.BIN, 0), old)


def test_a_file_written_to_during_a_read_is_noticed(scan: Scan, monkeypatch: pytest.MonkeyPatch):
    handle = scan.gateway.open(str(scan.header))
    read = scan.pd.get_segment_by_view

    def written_to_meanwhile(segment: int, tof: int = 0) -> object:
        scan.rewrite()
        return read(segment, tof)

    monkeypatch.setattr(scan.pd, "get_segment_by_view", written_to_meanwhile)
    with pytest.raises(RuntimeError, match=CHANGED):
        handle.read_segment(0, 0)


def test_a_file_written_to_while_it_is_opened_is_noticed(scan: Scan, monkeypatch: pytest.MonkeyPatch):
    layout = scan.pd.get_min_segment_num

    def written_to_meanwhile() -> int:
        scan.rewrite()
        return layout()

    monkeypatch.setattr(scan.pd, "get_min_segment_num", written_to_meanwhile)
    handle = scan.gateway.open(str(scan.header))
    with pytest.raises(RuntimeError, match=CHANGED):
        handle.read_segment(0, 0)


def test_a_file_that_is_still_being_written_does_not_open_until_that_is_done(
    scan: Scan, monkeypatch: pytest.MonkeyPatch
):
    vm = ViewerViewModel(lambda path: open_stir_source(path, gateway=scan.gateway))
    layout = scan.pd.get_min_segment_num

    def written_to_meanwhile() -> int:
        with scan.data.open("ab") as data:
            data.write(b"more")
        return layout()

    monkeypatch.setattr(scan.pd, "get_min_segment_num", written_to_meanwhile)
    assert not vm.load(str(scan.header)) and CHANGED in need(vm.error)
    monkeypatch.undo()
    assert vm.load(str(scan.header)) and vm.error is None


def test_a_changed_header_is_noticed(scan: Scan):
    handle = scan.gateway.open(str(scan.header))
    scan.header.write_text(HEADER + "imagedata byte order := BIGENDIAN\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match=CHANGED):
        handle.read_sinogram(0, 0, 0)


def test_a_longer_file_is_a_changed_one_until_it_is_opened_again(scan: Scan):
    """It may be the same scan that is still being copied, or a new one: nothing tells which."""
    handle = scan.gateway.open(str(scan.header))
    with scan.data.open("ab") as data:
        data.write(b"more")
    with pytest.raises(RuntimeError, match=CHANGED):
        handle.read_segment(0, 0)
    scan.gateway.open(str(scan.header)).read_segment(0, 0)


def test_a_file_of_another_kind_is_watched_itself(scan: Scan):
    scan.header.write_bytes(b"not an Interfile header")
    os.utime(scan.header, (1e9, 1e9))
    handle = scan.gateway.open(str(scan.header))
    scan.rewrite()  # not a part of it
    handle.read_segment(0, 0)
    scan.header.write_bytes(b"not an Interfile header")
    with pytest.raises(RuntimeError, match=CHANGED):
        handle.read_segment(0, 0)


def test_a_relative_path_is_watched_from_any_folder(scan: Scan, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.chdir(tmp_path)
    handle = scan.gateway.open("scan.hs")
    (tmp_path / "other").mkdir()
    monkeypatch.chdir(tmp_path / "other")
    handle.read_segment(0, 0)
    scan.rewrite()
    with pytest.raises(RuntimeError, match=CHANGED):
        handle.read_segment(0, 0)


def test_the_user_is_told_and_opening_the_file_again_shows_the_new_data(scan: Scan):
    vm = ViewerViewModel(lambda path: open_stir_source(path, gateway=scan.gateway))
    assert vm.load(str(scan.header))
    before = need(vm.pane.image)
    scan.rewrite()
    vm.pane.set_tof_mode(TofDisplay.SUM)
    assert CHANGED in need(vm.error)
    assert vm.pane.image is before and vm.pane.tof_mode is TofDisplay.BIN
    assert vm.load(vm.source_path) and vm.error is None
    vm.pane.set_tof_mode(TofDisplay.SUM)
    assert np.all(need(vm.pane.image).data == scan.dataset().info.num_tof_bins)
