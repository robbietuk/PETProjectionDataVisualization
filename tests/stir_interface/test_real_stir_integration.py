# SPDX-License-Identifier: Apache-2.0
"""Runs only where the real ``stir`` module is importable, on a non-TOF and a TOF file.

* non-TOF: ``STIR_TEST_PROJDATA=/path/file.hs`` (default: STIR's own recon_demo/smalllong.hs);
  skipped when there is no such file.
* TOF: ``STIR_TEST_PROJDATA_TOF=/path/file.hs``; when it is not set, a small TOF file is written for the
  session with ``scripts/make_tof_projdata.py`` (STIR's test data has no TOF file). Never skipped: if that
  fails, the tests fail. A second file, with an even number of TOF bins, is always written
  (STIR before 6.5 refuses that and gets an odd number).
"""

import locale
import os
import pathlib
import re
import sys
import textwrap
import weakref

import numpy as np
import pytest

stir = pytest.importorskip("stir")

from helpers import ROOT, load_script, need  # noqa: E402 - only where stir is there
from pet_projection_data_visualization.model import (  # noqa: E402 - only where stir is there
    PathTooLongError,
    ProjDataset,
    Selection,
    SliceMode,
    TofMode,
)
from pet_projection_data_visualization.sources import ArraySource  # noqa: E402 - only where stir is there
from pet_projection_data_visualization.stir_interface import open_stir_source  # noqa: E402
from pet_projection_data_visualization.stir_interface.interfile_header import MAX_PATH_BYTES  # noqa: E402 - for stir
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway  # noqa: E402
from pet_projection_data_visualization.viewmodel import ViewerViewModel  # noqa: E402
from round_trip import check_round_trip  # noqa: E402 - only where stir is there
from test_fake_is_like_stir import check_reads_like_stir  # noqa: E402 - only where stir is there
from test_gateway_contract import check_handle_contract  # noqa: E402
from test_other_computer import ENDS  # noqa: E402 - only where stir is there


def _non_tof_path() -> str:
    env = os.environ.get("STIR_TEST_PROJDATA")
    if env:
        return env
    try:
        return str(pathlib.Path(stir.get_STIR_examples_dir()) / "recon_demo" / "smalllong.hs")
    # guardlint: ignore[exceptions/no-silent-fallback] the tests that need the file are then reported as skipped
    except Exception:  # noqa: BLE001 - no example data: the tests that need it are skipped
        return ""


@pytest.fixture(scope="session")
def tof_file(tmp_path_factory) -> tuple[str, bool]:
    """(path, generated): ``generated`` is True when the file was written here, with known fill values."""
    env = os.environ.get("STIR_TEST_PROJDATA_TOF")
    if env:
        return env, False
    path = str(tmp_path_factory.mktemp("tof") / "tof_small.hs")
    load_script("make_tof_projdata").make_tof_projdata(stir, path)
    return path, True


@pytest.fixture(scope="session")
def even_tof_file(tmp_path_factory) -> tuple[str, bool]:
    """As ``tof_file``, with 4 TOF bins, -2 to 1, so that 0 is not the middle one. STIR before 6.5 refuses an even
    number, so there the file has an odd one: CI does not let these tests be skipped."""
    path = str(tmp_path_factory.mktemp("even_tof") / "even_tof.hs")
    pd = load_script("make_tof_projdata").make_tof_projdata(
        stir, path, ("Vision 600",), tof_bins=4, view_mash=21, num_tangential=21
    )
    if pd.get_max_tof_pos_num() - pd.get_min_tof_pos_num() + 1 != 4:
        scanner = stir.Scanner.get_scanner_from_name("Vision 600")
        with pytest.raises(RuntimeError, match="odd number"):
            stir.ProjDataInfo.construct_proj_data_info(scanner, 1, 1, 19, 21, False, 66)
    return path, True


@pytest.fixture(params=["tof_file", "even_tof_file"])
def any_tof_file(request) -> tuple[str, bool]:
    return request.getfixturevalue(request.param)


@pytest.fixture(params=["non-tof", "tof_file", "even_tof_file"])
def projdata(request) -> str:
    if request.param != "non-tof":
        return request.getfixturevalue(request.param)[0]
    path = _non_tof_path()
    if not path or not pathlib.Path(path).exists():  # Path("") is the current folder
        pytest.skip("no non-TOF projection data file available")
    return path


def _stir_segment(pd, segment: int, tof_bin: int):
    try:
        return pd.get_segment_by_view(segment, tof_bin)
    # guardlint: ignore[exceptions/no-silent-fallback] the other overload; if that fails too, it raises
    except TypeError:
        return pd.get_segment_by_view(stir.SegmentIndices(segment, tof_bin))


def test_real_handle_satisfies_the_contract(projdata: str):
    check_handle_contract(SwigStirGateway(stir_module=stir).open(projdata))


@pytest.mark.parametrize("num_tangential", [20, 21])
def test_stir_reads_as_the_stand_in_of_the_other_tests_does(tmp_path: pathlib.Path, num_tangential: int):
    path = str(tmp_path / "scan.hs")
    load_script("make_tof_projdata").make_tof_projdata(stir, path, num_tangential=num_tangential)
    check_reads_like_stir(stir.ProjData.read_from_file(path))


def test_axis_order_matches_stirs_own_accessors(projdata: str):
    """The assumption the whole viewer rests on: as_array() is (view, axial, tangential), in every TOF bin."""
    pd = stir.ProjData.read_from_file(projdata)
    for tof in sorted({pd.get_min_tof_pos_num(), pd.get_max_tof_pos_num()}):
        seg = _stir_segment(pd, 0, tof)
        arr = np.asarray(seg.as_array())
        lo, hi = pd.get_min_axial_pos_num(0), pd.get_max_axial_pos_num(0)
        for ax in (lo, (lo + hi) // 2, hi):
            np.testing.assert_array_equal(arr[:, ax - lo, :], np.asarray(seg.get_sinogram(ax).as_array()))
        for view in (pd.get_min_view_num(), pd.get_max_view_num()):
            np.testing.assert_array_equal(
                arr[view - pd.get_min_view_num()], np.asarray(seg.get_viewgram(view).as_array())
            )


def test_each_sinogram_and_viewgram_is_that_part_of_the_segment(projdata: str):
    """The hover profile reads single sinograms or viewgrams, the slices whole segments."""
    src = open_stir_source(projdata, gateway=SwigStirGateway(stir_module=stir))
    for s in src.info.segments:
        first, last = src.info.axial_range(s)
        for k in src.info.tof_bins:
            segment = src.get_segment(s, k)
            for axial in {first, (first + last) // 2, last}:
                np.testing.assert_array_equal(src.get_sinogram(s, axial, k), segment[:, axial - first])
            for index in {0, src.info.num_views // 2, src.info.num_views - 1}:
                np.testing.assert_array_equal(src.get_viewgram(s, src.info.min_view + index, k), segment[index])


def test_viewer_stack_on_real_data(projdata: str):
    src = open_stir_source(projdata, gateway=SwigStirGateway(stir_module=stir))
    ds = ProjDataset(src)
    for mode in SliceMode:
        img = ds.slice(Selection.initial(ds.info).with_slice_mode(mode))
        assert img.data.size > 0 and np.isfinite(img.data).all()
    summed = ds.segment_array(0, TofMode.SUM)
    assert summed.shape == ds.info.expected_shape(0)


def test_view_model_loads_a_real_file(projdata: str):
    from pet_projection_data_visualization.sources.loader import make_source

    vm = ViewerViewModel(make_source)
    assert vm.load(projdata) and vm.pane.image is not None and vm.error is None


def test_the_program_started_again_shows_the_same_data_at_the_same_place(projdata: str, tmp_path: pathlib.Path):
    """Open, move, close and start again (#522). What is shown is compared with what STIR itself reads."""
    pd = stir.ProjData.read_from_file(projdata)

    def viewgram(segment: int, view: int, tof_bin: int) -> np.ndarray:
        by_view = _stir_segment(pd, segment, tof_bin)
        return by_view.as_array()[view - by_view.get_min_view_num()]

    check_round_trip(projdata, tmp_path, viewgram)


def test_a_comma_in_the_path_is_named_as_the_cause(tmp_path: pathlib.Path):
    """If this fails because the file opens, this STIR reads such paths and the message can go."""
    path = tmp_path / "a,b.hs"
    load_script("make_tof_projdata").make_tof_projdata(stir, str(path))
    with pytest.raises(OSError, match="before the first comma"):
        SwigStirGateway(stir_module=stir).open(str(path))


def test_arrays_read_from_stir_are_freed(projdata):
    """STIR's as_array() keeps a reference that nobody owns; without the workaround nothing is freed."""
    handle = SwigStirGateway(stir_module=stir).open(projdata)
    lay = handle.layout()
    for _ in range(3):
        for read in (
            lambda: handle.read_segment(0, lay.min_tof),
            lambda: handle.read_sinogram(0, lay.axial_ranges[0][0], lay.min_tof),
            lambda: handle.read_viewgram(0, lay.min_view, lay.min_tof),
        ):
            arr = read()
            total = float(arr.sum())
            assert float(arr.sum()) == total  # still alive and intact while in use
            freed = weakref.ref(arr)
            del arr
            assert freed() is None


# ---- TOF only ------------------------------------------------------------------------------------------
def test_tof_info_and_shapes_match_stir(any_tof_file: tuple[str, bool]):
    path, _ = any_tof_file
    pd = stir.ProjData.read_from_file(path)
    ds = ProjDataset(open_stir_source(path, gateway=SwigStirGateway(stir_module=stir)))
    i = ds.info
    assert i.is_tof
    assert (i.min_tof, i.max_tof) == (pd.get_min_tof_pos_num(), pd.get_max_tof_pos_num())
    assert i.num_tof_bins == pd.get_max_tof_pos_num() - pd.get_min_tof_pos_num() + 1 > 1
    for s in i.segments:
        assert i.expected_shape(s) == (pd.get_num_views(), pd.get_num_axial_poss(s), pd.get_num_tangential_poss())


def test_each_tof_bin_matches_stirs_own_segment(any_tof_file: tuple[str, bool]):
    path, generated = any_tof_file
    pd = stir.ProjData.read_from_file(path)
    handle = SwigStirGateway(stir_module=stir).open(path)
    lay = handle.layout()
    fill_values = load_script("make_tof_projdata").fill_values
    for s in range(lay.min_segment, lay.max_segment + 1):
        for k in range(lay.min_tof, lay.max_tof + 1):
            ours = handle.read_segment(s, k)
            np.testing.assert_array_equal(ours, np.asarray(_stir_segment(pd, s, k).as_array(), dtype=np.float32))
            if generated:  # every bin holds its own number: nothing is mixed up along any axis
                np.testing.assert_array_equal(ours, fill_values(pd, s, k))


def test_the_export_example_of_the_readme_shows_what_stir_does(
    projdata: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
):
    """The example as it is printed, with another input file. It does not store STIR's TOF bin numbers."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    (example,) = (
        c for c in re.findall(r"^ *```python\n(.*?)^ *```", readme, re.MULTILINE | re.DOTALL) if "as_array=" in c
    )
    assert example.count('"my_sinogram.hs"') == 1
    path = str(pathlib.Path(projdata).resolve())
    monkeypatch.chdir(tmp_path)
    exec(textwrap.dedent(example).replace('"my_sinogram.hs"', repr(path)), {})

    pd = stir.ProjData.read_from_file(path)
    exported = ArraySource.from_file(tmp_path / "my_sinogram.npz")
    original = open_stir_source(path, gateway=SwigStirGateway(stir_module=stir))
    assert exported.info.segments == original.info.segments
    assert list(exported.info.tof_bins) == list(range(pd.get_min_tof_pos_num(), pd.get_max_tof_pos_num() + 1))
    for s in original.info.segments:
        for k in original.info.tof_bins:
            np.testing.assert_array_equal(exported.get_segment(s, k), original.get_segment(s, k))


def test_tof_sum_is_the_sum_over_bins_and_the_profile_has_one_value_per_bin(any_tof_file: tuple[str, bool]):
    path, generated = any_tof_file
    ds = ProjDataset(open_stir_source(path, gateway=SwigStirGateway(stir_module=stir)))
    i = ds.info
    for s in i.segments:
        by_bin = np.sum([ds.segment_array(s, TofMode.BIN, k).astype(np.float64) for k in i.tof_bins], axis=0)
        np.testing.assert_allclose(ds.segment_array(s, TofMode.SUM), by_bin, rtol=1e-6)
    a_lo, a_hi = i.axial_range(0)
    view, axial, tang = (i.min_view + i.max_view) // 2, (a_lo + a_hi) // 2, (i.min_tangential + i.max_tangential) // 2
    prof = ds.tof_profile(0, view, axial, tang)
    assert prof.shape == (i.num_tof_bins,)
    if generated:
        fill_values = load_script("make_tof_projdata").fill_values
        at = (view - i.min_view, axial - a_lo, tang - i.min_tangential)
        pd = stir.ProjData.read_from_file(path)
        np.testing.assert_array_equal(prof, [fill_values(pd, 0, k)[at] for k in i.tof_bins])


@pytest.mark.parametrize("slice_mode", list(SliceMode))
def test_tof_profile_read_by_plane_equals_the_one_from_whole_segments(
    any_tof_file: tuple[str, bool], slice_mode: SliceMode
):
    src = open_stir_source(any_tof_file[0], gateway=SwigStirGateway(stir_module=stir))
    i = src.info
    view, tang = (i.min_view + i.max_view) // 2, (i.min_tangential + i.max_tangential) // 2
    for s in i.segments:
        axial = i.axial_range(s)[1]
        from_segments = [src.get_segment(s, k)[view - i.min_view, -1, tang - i.min_tangential] for k in i.tof_bins]
        fresh = ProjDataset(src)  # nothing cached: a data set that has read the segments takes the profile from them
        np.testing.assert_array_equal(fresh.tof_profile(s, view, axial, tang, slice_mode), from_segments)


def test_the_rest_of_a_cut_file_can_be_read_after_a_failed_read(tof_file: tuple[str, bool], tmp_path: pathlib.Path):
    path = _edited(tof_file, tmp_path, "number format", "number format")
    data = next(tmp_path.glob("*.s"))
    os.truncate(data, data.stat().st_size - 1000)
    handle = SwigStirGateway(stir_module=stir).open(path)
    lay = handle.layout()
    before = handle.read_segment(0, 0)
    messages: list[str] = []
    for s in range(lay.min_segment, lay.max_segment + 1):
        for k in range(lay.min_tof, lay.max_tof + 1):
            try:
                handle.read_segment(s, k)
            except RuntimeError as exc:
                messages.append(str(exc))
    assert len(messages) == 1 and "TOF bin" in messages[0]  # only the part with the missing end
    np.testing.assert_array_equal(handle.read_segment(0, 0), before)
    np.testing.assert_array_equal(handle.read_sinogram(0, 0, 0), before[:, 0])


# ---- headers that do not match their data file ---------------------------------------------------
def _edited(tof_file: tuple[str, bool], folder: pathlib.Path, old: str, new: str) -> str:
    """A copy of the generated file with one change in its header."""
    path, generated = tof_file
    if not generated:
        pytest.skip("needs the generated file")
    header = pathlib.Path(path).read_text(encoding="latin-1")
    assert old in header
    (folder / "scan.hs").write_text(header.replace(old, new), encoding="latin-1")
    data = pathlib.Path(path).with_suffix(".s")
    (folder / data.name).write_bytes(data.read_bytes())
    return str(folder / "scan.hs")


def test_the_unchanged_header_matches(tof_file, tmp_path):
    source = open_stir_source(_edited(tof_file, tmp_path, "number format", "number format"))
    assert need(source.info.header).guesses == () and need(source.info.header).size_difference == 0
    dataset = ProjDataset(source)
    assert not dataset.looks_misread(Selection.initial(source.info))


@pytest.mark.parametrize(
    ("old", "new", "keyword"),
    [
        ("!number format := float\n", "", "number format"),
        ("imagedata byte order := LITTLEENDIAN\n", "", "imagedata byte order"),
        (":= LITTLEENDIAN", ":= little endian", "imagedata byte order"),
    ],
)
def test_stir_really_assumes_what_the_warning_says(tof_file, tmp_path, old, new, keyword):
    guessed = open_stir_source(_edited(tof_file, tmp_path, old, new))
    (guess,) = need(guessed.info.header).guesses
    assert guess.keyword == keyword
    spelled_out = f"{keyword} := {guess.assumed}"
    (tmp_path / "same").mkdir()
    explicit = open_stir_source(
        _edited(tof_file, tmp_path / "same", old if not new else f"{keyword} {old}", spelled_out + "\n" * (not new))
    )
    np.testing.assert_array_equal(guessed.get_segment(0, 0), explicit.get_segment(0, 0))


def test_a_wrong_byte_order_looks_misread(tof_file, tmp_path):
    source = open_stir_source(_edited(tof_file, tmp_path, ":= LITTLEENDIAN", ":= BIGENDIAN"))
    assert ProjDataset(source).looks_misread(Selection.initial(source.info))


def test_a_wrong_number_size_is_noticed(tof_file, tmp_path):
    path = _edited(tof_file, tmp_path, "bytes per pixel := 4", "bytes per pixel := 2")
    text = (
        pathlib.Path(path)
        .read_text(encoding="latin-1")
        .replace("number format := float", "number format := signed integer")
    )
    pathlib.Path(path).write_text(text, encoding="latin-1")
    assert need(open_stir_source(path).info.header).size_difference == 1
    text = text.replace("bytes per pixel := 2", "bytes per pixel := 4").replace("signed integer", "float")
    pathlib.Path(path).write_text(text, encoding="latin-1")
    data = next(tmp_path.glob("*.s"))
    data.write_bytes(data.read_bytes()[: data.stat().st_size // 2])
    with pytest.raises(OSError, match="too short"):
        open_stir_source(path)


def test_the_longest_path_that_is_let_through_does_not_end_the_program(tof_file, tmp_path):
    """One byte more is refused before STIR sees it: STIR would write beyond its buffer."""
    name = pathlib.Path(tof_file[0]).with_suffix(".s").name
    room = MAX_PATH_BYTES - len(os.fsencode(tmp_path)) - 1
    path = _edited(tof_file, tmp_path, name, "x" * room)
    with pytest.raises(OSError, match=r"does not exist|too long") as caught:  # no file has such a name
        open_stir_source(path)
    assert not isinstance(caught.value, PathTooLongError)
    with pytest.raises(PathTooLongError):
        open_stir_source(_edited(tof_file, tmp_path, name, "x" * (room + 1)))


def test_a_file_written_to_while_open_is_not_mixed_with_the_old_one(tof_file, tmp_path):
    path = _edited(tof_file, tmp_path, "number format", "number format")
    data = next(tmp_path.glob("*.s"))
    os.utime(data, (1e9, 1e9))  # a while ago: the write changes the time also where clocks are coarse
    dataset = ProjDataset(open_stir_source(path))
    old = dataset.segment_array(0, TofMode.BIN, 0).copy()
    np.ones(data.stat().st_size // 4, np.float32).tofile(data)
    with pytest.raises(RuntimeError, match="changed since it was opened"):
        dataset.segment_array(0, TofMode.SUM)
    np.testing.assert_array_equal(dataset.segment_array(0, TofMode.BIN, 0), old)
    dataset = ProjDataset(open_stir_source(path))
    assert np.all(dataset.segment_array(0, TofMode.SUM) == dataset.info.num_tof_bins)


def test_a_header_without_a_matrix_size_is_refused_and_does_not_end_the_program(tof_file, tmp_path):
    for axis in range(1, 6):
        with pytest.raises(OSError, match=rf"does not give '!matrix size \[{axis}\]'"):
            open_stir_source(_edited(tof_file, tmp_path, f"!matrix size [{axis}] :=", "; :="))
    whole = open_stir_source(tof_file[0]).info
    respelled = _edited(tof_file, tmp_path, "!matrix size [3] := ", "Matrix_size[ 03 ]=+")  # STIR reads this one
    assert open_stir_source(respelled).info.num_views == whole.num_views


def _numbered(path: str, in_front: int = 0) -> None:
    """Replaces the data by 0, 1, 2, ..., with ``in_front`` other bytes before it."""
    data = next(pathlib.Path(path).parent.glob("*.s"))
    data.write_bytes(b"\xff" * in_front + np.arange(data.stat().st_size // 4, dtype="<f4").tobytes())


@pytest.mark.parametrize("end", ENDS)
def test_stir_reads_nothing_after_the_end_of_the_header(tof_file, tmp_path, end: bytes):
    """So the viewer need not check what is there."""
    path = pathlib.Path(_edited(tof_file, tmp_path, "!END OF INTERFILE", "!END OF INTERFILE"))
    header = path.read_bytes().partition(b"!END OF INTERFILE")[0]
    path.write_bytes(header + end + b"\nname of data file := gone.s\n")
    stir.ProjData.read_from_file(str(path))
    path.write_bytes(header + b"; " + end + b"\nname of data file := gone.s\n")
    with pytest.raises(RuntimeError):
        stir.ProjData.read_from_file(str(path))


if sys.platform == "win32":  # on Linux STIR opens no header in Turkish; no skip, which CI does not allow here

    def test_the_end_of_the_header_is_the_same_in_turkish(tof_file, tmp_path):
        """There a small i can be another letter than a capital one."""
        before = locale.setlocale(locale.LC_CTYPE)
        try:
            locale.setlocale(locale.LC_CTYPE, "tr-TR")
            for number, end in enumerate((b"END OF INTERFILE", b"end of interfile")):
                folder = tmp_path / str(number)
                folder.mkdir()
                test_stir_reads_nothing_after_the_end_of_the_header(tof_file, folder, end)
        finally:
            locale.setlocale(locale.LC_CTYPE, before)


def test_a_data_offset_is_used_below_the_type_of_data_and_reported_above(tof_file, tmp_path):
    kind, offset = "!type of data := PET\n", "data offset in bytes[1] := 32\n"
    plain = _edited(tof_file, tmp_path, kind, kind)
    _numbered(plain)
    expected = open_stir_source(plain).get_segment(0, 0)
    below = _edited(tof_file, tmp_path, kind, kind + offset)
    _numbered(below, in_front=32)
    np.testing.assert_array_equal(open_stir_source(below).get_segment(0, 0), expected)
    above = _edited(tof_file, tmp_path, kind, offset + kind)
    _numbered(above, in_front=32)
    skipped = open_stir_source(above)
    assert need(skipped.info.header).skipped_offset == 32
    # if this fails, STIR has learned to use the line, and the viewer must not warn any more
    assert not np.array_equal(skipped.get_segment(0, 0), expected)


def test_one_scaling_factor_is_used_and_different_ones_are_reported(tof_file, tmp_path):
    plain = _edited(tof_file, tmp_path, "!END OF", "!END OF")
    _numbered(plain)
    expected = open_stir_source(plain).get_segment(0, 1)

    def scaled(factors: str) -> str:
        path = _edited(tof_file, tmp_path, "!END OF", f"image scaling factor[1] := {factors}\n!END OF")
        _numbered(path)
        return path

    for factors in ("2", "{2,2,2,2,2}"):
        np.testing.assert_array_equal(open_stir_source(scaled(factors)).get_segment(0, 1), 2 * expected)
    different = open_stir_source(scaled("{1,2,3,4,5}"))
    assert need(different.info.header).scaling_factors == (1, 2)
    # if this fails, STIR has learned to use them all, and the viewer must not warn any more
    np.testing.assert_array_equal(different.get_segment(0, 1), expected)


def test_the_first_of_two_time_frames_is_shown_with_its_own_factor(tof_file, tmp_path):
    lines = "number of time frames := 2\nimage scaling factor[1] := 2\nimage scaling factor[2] := 3\n"
    plain = _edited(tof_file, tmp_path, "!END OF", "!END OF")
    _numbered(plain)
    expected = 2 * open_stir_source(plain).get_segment(0, 0)
    path = _edited(tof_file, tmp_path, "!END OF", f"{lines}!END OF")
    _numbered(path)
    vm = ViewerViewModel(open_stir_source)
    assert vm.load(path) and "data set" not in vm.status  # the file has only one frame
    with next(tmp_path.glob("*.s")).open("r+b") as data:
        data.write(data.read())  # at the end, so the data is there twice
    assert vm.load(path) and "data set 1 of 2" in vm.status
    np.testing.assert_array_equal(open_stir_source(path).get_segment(0, 0), expected)


def test_small_mismatches_open_and_show_the_message(tof_file, tmp_path):
    """The commonest slips are far below 5%: a header one column off, a forgotten offset, an interrupted copy."""
    columns = open_stir_source(tof_file[0]).info.num_tangential
    column = _edited(tof_file, tmp_path, f"!matrix size [1] := {columns}", f"!matrix size [1] := {columns - 1}")
    vm = ViewerViewModel(open_stir_source)
    assert vm.load(column) and "longer than the header says" in need(vm.load_message).detail
    path = _edited(tof_file, tmp_path, "number format", "number format")
    data = next(tmp_path.glob("*.s"))
    whole = data.read_bytes()
    assert vm.load(path) and vm.load_message is None
    data.write_bytes(bytes(512) + whole)
    assert vm.load(path) and "longer than the header says" in need(vm.load_message).detail
    data.write_bytes(whole[: int(len(whole) * 0.97)])
    assert vm.load(path) and "3.0% shorter than the header says" in need(vm.load_message).detail


def test_stirs_warnings_and_reasons_are_passed_on(tof_file: tuple[str, bool], tmp_path: pathlib.Path):
    text = pathlib.Path(tof_file[0]).read_text(encoding="utf-8")
    if "!END OF INTERFILE" not in text or "maximum ring difference per segment := {" not in text:
        pytest.skip("another kind of header than STIR writes")
    data = pathlib.Path(tof_file[0]).with_suffix(".s")
    text = text.replace(data.name, str(data))
    odd = tmp_path / "odd.hs"
    odd.write_text(text.replace("!END OF INTERFILE", "some odd key := 3\n!END OF INTERFILE"), encoding="utf-8")
    assert any("some odd key" in w for w in open_stir_source(str(odd)).info.warnings)
    key = "maximum ring difference per segment := {"
    odd.write_text(text.replace(key, f"{key} 1 }}\n;"), encoding="utf-8")
    with pytest.raises(OSError, match="per-segment information is inconsistent"):
        open_stir_source(str(odd))


def test_reads_use_one_of_stirs_threads():
    """More are slow while other programs keep the processor busy (#437); see also test_busy_computer.py. On Windows
    STIR's OpenMP is not found, and reads are not slow: they work with the threads that STIR has."""
    scanner = stir.Scanner.get_scanner_from_name("Siemens mMR")
    info = stir.ProjDataInfo.construct_proj_data_info(scanner, 1, 1, 63, 21, False)
    data = stir.ProjDataInMemory(stir.ExamInfo(), info)
    seen: list[int] = []

    class Watched:
        """The data, noting STIR's number of threads at each read."""

        def get_segment_by_view(self, *args: object) -> object:
            seen.append(stir.get_max_num_threads())
            return data.get_segment_by_view(*args)

        def get_sinogram(self, *args: object) -> object:
            seen.append(stir.get_max_num_threads())
            return data.get_sinogram(*args)

        def get_viewgram(self, *args: object) -> object:
            seen.append(stir.get_max_num_threads())
            return data.get_viewgram(*args)

    before = stir.get_max_num_threads()
    stir.set_num_threads(3)  # also where there is one core, or OMP_NUM_THREADS=1
    try:
        if stir.get_max_num_threads() != 3:
            pytest.skip("this STIR was built without OpenMP")
        handle = SwigStirGateway(stir_module=stir).wrap(data)
        handle._pd = Watched()
        handle.read_segment(0, 0)
        handle.read_sinogram(0, 1, 0)
        handle.read_viewgram(0, 1, 0)
        assert seen == ([3] * 3 if sys.platform == "win32" else [1] * 3)
        assert stir.get_max_num_threads() == 3
    finally:
        stir.set_num_threads(before)
