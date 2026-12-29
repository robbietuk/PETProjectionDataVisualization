# SPDX-License-Identifier: Apache-2.0
"""``SwigStirGateway`` against a fake ``stir`` module (adapter logic only: real bindings are
exercised by test_real_stir_integration.py where STIR is installed)."""

import sys
import warnings
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from fakes import FakeGeProjData, FakeProjData, FakeSegment, make_fake_stir
from pet_projection_data_visualization.stir_interface import StirNotFoundError
from pet_projection_data_visualization.stir_interface.source import StirProjDataSource
from pet_projection_data_visualization.stir_interface.swig_gateway import ENV_VAR, SwigStirGateway, import_stir


def gateway(pd=None):
    pd = pd or FakeProjData()
    return SwigStirGateway(stir_module=make_fake_stir(pd)), pd


def test_layout_from_stir_calls():
    gw, pd = gateway()
    lay = gw.wrap(pd).layout()
    assert (lay.min_segment, lay.max_segment, lay.min_tof, lay.max_tof) == (-1, 1, -1, 1)
    assert (lay.min_view, lay.max_view, lay.min_tangential, lay.max_tangential) == (0, 3, -3, 2)
    assert lay.axial_ranges == {-1: (0, 2), 0: (0, 3), 1: (0, 2)}


def test_read_segment_matches_stir_data_and_is_float32():
    gw, pd = gateway()
    h = gw.wrap(pd)
    out = h.read_segment(1, -1)
    assert out.dtype == np.float32
    np.testing.assert_array_equal(out, pd.data[(1, -1)])


def test_open_reads_through_stir_and_names_the_handle():
    gw, _ = gateway()
    assert gw.open("ok.hs").name == "ok.hs"
    assert gw.wrap(FakeProjData()).name == "ProjData object"


@pytest.mark.parametrize(
    ("doc_dir", "version"),
    [
        ("/opt/stir/share/doc/STIR-6.5", (6, 5)),
        ("/env/share/doc/STIR-6.10" + "\0" * 40, (6, 10)),  # as conda-forge's STIR gives it
        ("C:\\STIR-7.0-build\\documentation\\doc\\STIR-6.6", (6, 6)),  # the folder of STIR itself is the last
        ("/usr/share/doc", None),
    ],
    ids=["install", "padded", "windows", "no version"],
)
def test_stir_version_is_read_from_the_folder_compiled_into_stir(
    monkeypatch: pytest.MonkeyPatch, doc_dir: str, version: tuple[int, int] | None
):
    monkeypatch.delenv("STIR_DOC_DIR", raising=False)
    stir = make_fake_stir(FakeProjData())
    stir.get_STIR_doc_dir = lambda: doc_dir
    assert SwigStirGateway(stir).stir_version == version


def test_stir_version_is_unknown_when_the_user_sets_the_folder(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("STIR_DOC_DIR", "/old/share/doc/STIR-7.0")  # STIR then returns this, whatever its version
    stir = make_fake_stir(FakeProjData())
    stir.get_STIR_doc_dir = lambda: "/old/share/doc/STIR-7.0"
    assert SwigStirGateway(stir).stir_version is None


def test_stir_version_is_unknown_when_stir_does_not_tell():
    assert SwigStirGateway(make_fake_stir(FakeProjData())).stir_version is None


def test_open_error_becomes_oserror_with_filename():
    gw, _ = gateway()
    with pytest.raises(OSError, match=r"missing\.hs"):
        gw.open("missing.hs")


def cutting_gateway() -> SwigStirGateway:
    """Fails as STIR does for a path with a comma: it looks for the part before the first one."""

    def read_from_file(name: str):
        raise RuntimeError(f"Error opening file {name.partition(',')[0]}")

    return SwigStirGateway(stir_module=SimpleNamespace(ProjData=SimpleNamespace(read_from_file=read_from_file)))


@pytest.mark.parametrize("name", ["a,b.hs", "scans, old/b.hs"])
def test_a_path_with_a_comma_is_named_as_the_cause(tmp_path: Path, name: str):
    gw = cutting_gateway()
    path = tmp_path / name
    path.parent.mkdir(exist_ok=True)
    path.touch()
    with pytest.raises(OSError, match="before the first comma") as caught:
        gw.open(str(path))
    assert str(path) in str(caught.value) and "Error opening file" in str(caught.value)  # STIR's own words stay


def test_the_comma_is_not_blamed_for_a_file_that_does_not_exist(tmp_path: Path):
    gw = cutting_gateway()
    with pytest.raises(OSError, match="Error opening file") as caught:
        gw.open(str(tmp_path / "a,b.hs"))
    assert "first comma" not in str(caught.value)


def test_wrong_axis_order_is_detected_by_shape():
    pd = FakeProjData(transpose=True)  # as_array returns (axial, view, tangential)
    gw, _ = gateway(pd)
    with pytest.raises(RuntimeError, match="unexpected array shape"):
        gw.wrap(pd).read_segment(1, 0)  # 4 views vs 3 axial: shapes differ


def test_axis_check_that_cannot_run_warns_once(monkeypatch):
    def broken(self, axial):
        raise RuntimeError("no sinogram")

    monkeypatch.setattr(FakeSegment, "get_sinogram", broken)
    gw, pd = gateway()
    handle = gw.wrap(pd)
    with pytest.warns(RuntimeWarning, match=r"axis order.*no sinogram") as caught:
        handle.read_segment(0, 0)
    assert caught[0].filename == __file__  # the warning names the code that asked for the segment
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        handle.read_segment(1, 0)


def test_wrong_axis_order_with_equal_dimensions_is_detected_by_sinogram_check():
    pd = FakeProjData(transpose=True)
    gw, _ = gateway(pd)
    assert pd.data[(0, 0)].shape[:2] == (4, 4)  # views == axial: shape alone can't tell
    handle = gw.wrap(pd)
    for _ in range(2):  # wrong data is refused every time, not only at first
        with pytest.raises(RuntimeError, match="get_sinogram"):
            handle.read_segment(0, 0)


def test_layout_check_is_done_once_not_per_read(monkeypatch):
    gw, pd = gateway()
    h = gw.wrap(pd)
    calls = {"n": 0}
    orig = pd.get_segment_by_view

    def spy(idx):
        seg = orig(idx)
        real = seg.get_sinogram

        def counted(a):
            calls["n"] += 1
            return real(a)

        monkeypatch.setattr(seg, "get_sinogram", counted)
        return seg

    monkeypatch.setattr(pd, "get_segment_by_view", spy)
    h.read_segment(0, 0)
    h.read_segment(0, 1)
    h.read_segment(1, 1)
    assert calls["n"] == 1


def test_metadata_failures_are_ignored(monkeypatch):
    pd = FakeProjData()
    monkeypatch.setattr(
        pd, "get_proj_data_info", lambda: (_ for _ in ()).throw(RuntimeError("not in this version")), raising=False
    )
    gw, _ = gateway(pd)
    lay = gw.wrap(pd).layout()
    assert (lay.scanner, lay.timing_resolution, lay.tof_mash_factor, lay.tof_mash_factor_known) == ("", None, 0, False)


def test_metadata_is_collected_when_available(monkeypatch):
    pd = FakeProjData()

    class Scanner:
        get_name = lambda self: "FakeScanner"  # noqa: E731
        get_timing_resolution = lambda self: 250  # noqa: E731

    class PDI:
        get_scanner = lambda self: Scanner()  # noqa: E731
        get_tof_mash_factor = lambda self: 2  # noqa: E731

    monkeypatch.setattr(pd, "get_proj_data_info", PDI, raising=False)
    gw, _ = gateway(pd)
    info = StirProjDataSource(gw.wrap(pd)).info
    assert (info.scanner, info.timing_resolution) == ("FakeScanner", 250.0)
    assert (info.tof_mash_factor, info.tof_mash_factor_known) == (2, True)
    assert info.extra == {}  # the view model has the words


def test_without_a_tof_mashing_factor_it_is_0():
    gw, pd = gateway()
    lay = gw.wrap(pd).layout()
    assert (lay.tof_mash_factor, lay.tof_mash_factor_known) == (0, False)


def test_zero_timing_resolution_is_not_reported(monkeypatch):
    pd = FakeProjData()

    class Scanner:
        get_name = lambda self: "S"  # noqa: E731
        get_timing_resolution = lambda self: 0.0  # noqa: E731

    monkeypatch.setattr(pd, "get_proj_data_info", type("P", (), {"get_scanner": lambda s: Scanner()}), raising=False)
    gw, _ = gateway(pd)
    assert (gw.wrap(pd).layout().scanner, gw.wrap(pd).layout().timing_resolution) == ("S", None)


# ---- locating the stir module --------------------------------------------------------------
def test_missing_stir_gives_actionable_error(monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.setitem(sys.modules, "stir", None)  # makes `import stir` fail
    with pytest.raises(StirNotFoundError, match="conda install"):
        import_stir()


def test_nonexistent_path_is_reported(monkeypatch):
    monkeypatch.setitem(sys.modules, "stir", None)
    with pytest.raises(StirNotFoundError, match="does not exist"):
        import_stir("/definitely/not/a/dir")


def test_explicit_path_is_searched_first_and_env_var_is_honoured(tmp_path, monkeypatch):
    (tmp_path / "stir").mkdir()
    (tmp_path / "stir" / "__init__.py").write_text("class ProjData: pass\nMARK = 'from tmp'\n", encoding="utf-8")
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert import_stir(str(tmp_path)).MARK == "from tmp"
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.setenv(ENV_VAR, str(tmp_path))
    assert import_stir().MARK == "from tmp"
    monkeypatch.delitem(sys.modules, "stir", raising=False)


@pytest.mark.parametrize(
    ("segment", "axial", "tof"), [(2, 0, 0), (-2, 0, 0), (0, 0, 2), (0, 0, -2), (0, 4, 0), (1, 3, 0), (0, -1, 0)]
)
def test_bins_that_do_not_exist_never_reach_stir(segment, axial, tof, monkeypatch):
    """STIR does not check them: it reads beyond its tables, and then may allocate many GB before it fails."""
    gw, pd = gateway()
    handle = gw.wrap(pd)

    def reached(*_args):
        raise AssertionError("STIR was asked for a bin that does not exist")

    monkeypatch.setattr(pd, "get_segment_by_view", reached)
    monkeypatch.setattr(pd, "get_sinogram", reached)
    with pytest.raises(IndexError):
        handle.read_sinogram(segment, axial, tof)
    if axial == 0:
        with pytest.raises(IndexError):
            handle.read_segment(segment, tof)
        with pytest.raises(IndexError):
            handle.read_viewgram(segment, 0, tof)


@pytest.mark.parametrize("view", [-1, 4])
def test_views_that_do_not_exist_never_reach_stir(view, monkeypatch):
    gw, pd = gateway()
    monkeypatch.setattr(pd, "get_viewgram", lambda *_args: pytest.fail("STIR was asked for a view that does not exist"))
    with pytest.raises(IndexError, match=f"view {view} is outside 0..3"):
        gw.wrap(pd).read_viewgram(0, view, 0)


def test_a_viewgram_of_an_unexpected_shape_is_refused(monkeypatch):
    gw, pd = gateway()
    monkeypatch.setattr(pd, "get_viewgram", lambda *_args: pd.get_sinogram(0, 0))
    with pytest.raises(RuntimeError, match=r"unexpected viewgram shape \(4, 6\) for segment 1, view 2"):
        gw.wrap(pd).read_viewgram(1, 2, 0)


def test_a_sinogram_of_an_unexpected_shape_is_refused(monkeypatch):
    gw, pd = gateway()
    monkeypatch.setattr(pd, "get_sinogram", lambda *_args: pd.get_viewgram(0, 1))
    with pytest.raises(RuntimeError, match=r"unexpected sinogram shape \(3, 6\) for segment 1, axial 2"):
        gw.wrap(pd).read_sinogram(1, 2, 0)


def test_a_sinogram_stir_cannot_read_on_its_own_is_taken_from_the_segment():
    pd = FakeGeProjData()
    handle = SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd)
    for (segment, tof_bin), data in pd.data.items():
        for axial in range(data.shape[1]):
            out = handle.read_sinogram(segment, 1 + axial, tof_bin)
            np.testing.assert_array_equal(out, data[:, axial])
            assert out.dtype == np.float32
    assert pd.sinograms_asked == 1  # remembered for the file


def test_a_sinogram_is_read_on_its_own_where_stir_can(monkeypatch: pytest.MonkeyPatch):
    gw, pd = gateway()
    monkeypatch.setattr(pd, "get_segment_by_view", lambda *_: pytest.fail("read a whole segment"))
    np.testing.assert_array_equal(gw.wrap(pd).read_sinogram(1, 2, -1), pd.data[(1, -1)][:, 2])


@pytest.mark.parametrize("message", ["std::bad_alloc", "ProjDataFromStream::get_sinogram: error reading data"])
def test_another_failure_of_a_sinogram_does_not_read_the_segment(monkeypatch: pytest.MonkeyPatch, message: str):
    pd = FakeGeProjData()

    def broken(*_: object) -> None:
        raise RuntimeError(message)

    monkeypatch.setattr(pd, "get_sinogram", broken)
    with pytest.raises(RuntimeError, match=message):
        SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd).read_sinogram(0, 1, 0)
    assert pd.segments_read == 0


def test_the_segments_of_ge_raw_data_with_tof_are_left_alone():
    """Reading them can end the program."""
    pd = FakeGeProjData(tof=True)
    with pytest.raises(RuntimeError, match="GE raw data"):
        SwigStirGateway(stir_module=make_fake_stir(pd)).wrap(pd).read_sinogram(0, 1, 0)
    assert pd.segments_read == 0
