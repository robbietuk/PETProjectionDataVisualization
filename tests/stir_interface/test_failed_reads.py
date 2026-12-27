# SPDX-License-Identifier: Apache-2.0
"""STIR never clears the error of a file stream: after one failed read, that ``ProjData`` cannot read anything."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fakes import FakeProjData, FakeStreamProjData, make_fake_stir
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigProjData, SwigStirGateway


class FakeFile:
    """A file for the gateway: every opening gives a new stream, which starts without an error."""

    def __init__(self, *missing: tuple[int, int]):
        self.missing = set(missing)
        self.opened: list[FakeProjData] = []
        self.next: FakeProjData | Exception | None = None  # what the next opening gives instead

    def _read_from_file(self, _name: str) -> FakeProjData:
        if isinstance(self.next, Exception):
            raise self.next
        self.opened.append(self.next or FakeStreamProjData(self.missing))
        return self.opened[-1]

    def open(self, name: str = "folder/scan.hs") -> SwigProjData:
        stir = make_fake_stir(FakeProjData())
        stir.ProjData.read_from_file = self._read_from_file
        return SwigStirGateway(stir_module=stir).open(name)


def test_intact_parts_can_be_read_after_a_failed_read():
    file = FakeFile((1, 1))
    handle = file.open()
    for _ in range(2):
        with pytest.raises(RuntimeError):
            handle.read_segment(1, 1)
        np.testing.assert_array_equal(handle.read_segment(0, 0), file.opened[0].data[(0, 0)])
        with pytest.raises(RuntimeError):
            handle.read_sinogram(1, 0, 1)
        np.testing.assert_array_equal(handle.read_sinogram(0, 2, 0), file.opened[0].data[(0, 0)][:, 2])


def test_a_read_that_fails_once_is_not_an_error():
    file = FakeFile()
    handle = file.open()
    file.opened[0].broken = True  # pyrefly: ignore[missing-attribute]  # a FakeStreamProjData
    np.testing.assert_array_equal(handle.read_segment(1, 0), file.opened[0].data[(1, 0)])


def test_the_file_is_opened_again_only_after_a_failure_and_once():
    file = FakeFile((1, 1))
    handle = file.open()
    handle.read_segment(0, 0)
    handle.read_sinogram(0, 0, 0)
    assert len(file.opened) == 1
    with pytest.raises(RuntimeError):
        handle.read_segment(1, 1)
    assert len(file.opened) == 2


def test_the_error_names_the_part_and_the_file_and_keeps_stirs_reason():
    handle = FakeFile((1, -1)).open()
    with pytest.raises(RuntimeError) as caught:
        handle.read_segment(1, -1)
    assert str(caught.value) == (
        "segment 1, TOF bin -1 of scan.hs cannot be read (error reading data). The data file may be incomplete"
    )
    with pytest.raises(RuntimeError, match=r"^axial position 2 of segment 1, TOF bin -1 of scan\.hs cannot be read"):
        handle.read_sinogram(1, 2, -1)


def test_the_error_for_data_without_time_of_flight_names_no_tof_bin(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(FakeProjData, "get_min_tof_pos_num", lambda _self: 0)
    monkeypatch.setattr(FakeProjData, "get_max_tof_pos_num", lambda _self: 0)
    with pytest.raises(RuntimeError, match=r"^segment 1 of scan\.hs cannot be read"):
        FakeFile((1, 0)).open().read_segment(1, 0)


def test_an_object_from_a_script_cannot_be_opened_again_but_the_error_names_the_part():
    pd = FakeStreamProjData({(1, 0)})
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    with pytest.raises(RuntimeError, match=r"^segment 1, TOF bin 0 of ProjData object cannot be read \(error reading"):
        handle.read_segment(1, 0)


def test_a_file_that_is_gone_for_a_while_can_be_read_when_it_is_back():
    file = FakeFile((1, 1))
    handle = file.open()
    file.next = RuntimeError("no such file")
    with pytest.raises(RuntimeError, match=r"segment 1.*no such file"):
        handle.read_segment(1, 1)
    file.next = None
    np.testing.assert_array_equal(handle.read_segment(0, 0), file.opened[0].data[(0, 0)])


def test_a_file_with_another_layout_by_now_is_not_read(monkeypatch: pytest.MonkeyPatch):
    """STIR does not check bin numbers, so the old ones must not be used with it."""
    file = FakeFile((1, 1))
    handle = file.open()
    file.next = other = FakeProjData()
    monkeypatch.setattr(other, "get_max_segment_num", lambda: 0)
    for _ in range(2):
        with pytest.raises(RuntimeError, match=r"changed since it was opened"):
            handle.read_segment(1, 1)


def test_a_relative_path_is_not_looked_for_in_another_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    file = FakeFile((1, 1))
    handle = file.open()
    monkeypatch.chdir(tmp_path)
    with pytest.raises(RuntimeError, match=r"current folder has changed"):
        handle.read_segment(1, 1)
    assert len(file.opened) == 1


@pytest.mark.parametrize("message", ["std::bad_alloc", "bad allocation"])
def test_too_little_memory_is_not_blamed_on_the_file(monkeypatch: pytest.MonkeyPatch, message: str):
    file = FakeFile()
    handle = file.open()

    def out_of_memory(*_args: object):
        raise RuntimeError(message)

    monkeypatch.setattr(file.opened[0], "get_segment_by_view", out_of_memory)
    with pytest.raises(RuntimeError, match=f"^{message}$"):
        handle.read_segment(0, 0)
    assert len(file.opened) == 1
