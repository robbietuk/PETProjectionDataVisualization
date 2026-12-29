# SPDX-License-Identifier: Apache-2.0
import sys
from dataclasses import replace

import numpy as np
import pytest

from fakes import FakeProjData, small_demo
from pet_projection_data_visualization.model import ARRAY_FILE_TYPES
from pet_projection_data_visualization.sources.loader import make_source
from pet_projection_data_visualization.stir_interface import StirNotFoundError
from pet_projection_data_visualization.viewmodel.formatting import describe_format


def test_npy_path(tmp_path):
    np.save(tmp_path / "x.npy", np.zeros((4, 3, 5), dtype=np.float32))
    assert make_source(str(tmp_path / "x.npy")).info.num_tangential == 5


@pytest.mark.parametrize("suffix", ARRAY_FILE_TYPES)
def test_every_array_file_type_opens_without_stir(monkeypatch, tmp_path, suffix):
    monkeypatch.setitem(sys.modules, "stir", None)
    path = tmp_path / f"x{suffix}"
    segment = np.zeros((4, 3, 5), dtype=np.float32)
    with path.open("wb") as f:
        if suffix == ".npz":
            np.savez(f, segment_0=segment)
        else:
            np.save(f, segment)
    info = make_source(path).info
    # without it, the view model describes the format by the file name, in the same words
    without = replace(info, data_format=None)
    assert info.data_format is not None
    assert describe_format(info, str(path)).startswith(describe_format(without, str(path)))


def test_suffix_check_is_case_insensitive(tmp_path):
    np.save(tmp_path / "x.npy", np.zeros((4, 3, 5), dtype=np.float32))
    (tmp_path / "x.npy").rename(tmp_path / "X.NPY")
    assert make_source(tmp_path / "X.NPY").info.num_views == 4


def test_existing_source_passes_through():
    src = small_demo()
    assert make_source(src) is src


def test_hs_without_stir_gives_helpful_error(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "stir", None)  # makes `import stir` fail
    monkeypatch.delenv("STIR_PYTHON_PATH", raising=False)
    hs = tmp_path / "some.hs"
    hs.write_text("!INTERFILE :=\n", encoding="utf-8")
    with pytest.raises(StirNotFoundError, match="--stir-path"):
        make_source(hs)


def test_missing_file_is_reported_as_missing_not_as_missing_stir(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "stir", None)
    with pytest.raises(FileNotFoundError, match="No such file"):
        make_source(tmp_path / "typo.hs")


@pytest.mark.parametrize(
    ("obj", "kind"),
    [(5, "int"), (object(), "object"), (np.zeros((4, 3, 5)), "ndarray"), ({0: np.zeros((4, 3, 5))}, "dict")],
)
def test_an_unsupported_object_is_refused_with_what_is_accepted(monkeypatch, obj, kind):
    monkeypatch.setitem(sys.modules, "stir", None)  # the answer must not be to install STIR
    with pytest.raises(TypeError, match=rf"type '{kind}'.*file path.*stir\.ProjData.*ArraySource"):
        make_source(obj)


def test_projection_data_information_is_not_projection_data():
    class ProjDataInfo:  # STIR's has the ranges of the data too, but no counts
        def get_min_segment_num(self):
            return 0

    with pytest.raises(TypeError, match="type 'ProjDataInfo'"):
        make_source(ProjDataInfo())


def test_a_stir_object_goes_to_the_stir_interface(monkeypatch):
    monkeypatch.setitem(sys.modules, "stir", None)
    with pytest.raises(StirNotFoundError):
        make_source(FakeProjData())


def test_a_wrapper_that_forwards_to_a_stir_object_goes_to_the_stir_interface(monkeypatch):
    class Wrapper:
        def __getattr__(self, name):
            # guardlint: ignore[attributes/no-dynamic-access] forwarding any name is what is tested
            return getattr(FakeProjData(), name)

    monkeypatch.setitem(sys.modules, "stir", None)
    with pytest.raises(StirNotFoundError):
        make_source(Wrapper())


@pytest.mark.parametrize("name", ["folder", "folder.npy", "folder.hs"])
def test_a_folder_is_refused_as_a_folder_not_as_missing_stir(monkeypatch, tmp_path, name):
    monkeypatch.setitem(sys.modules, "stir", None)
    (tmp_path / name).mkdir()
    with pytest.raises(IsADirectoryError, match=f"{name} is a folder, not a projection data file"):
        make_source(tmp_path / name)
