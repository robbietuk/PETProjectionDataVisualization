# SPDX-License-Identifier: Apache-2.0
import re
from pathlib import Path

import pytest

from fakes import non_tof_source, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import ProjDataset, Selection, SliceMode
from pet_projection_data_visualization.model.slices import SliceStats
from pet_projection_data_visualization.viewmodel import ImageType, TofDisplay, ViewerViewModel, formatting
from pet_projection_data_visualization.viewmodel.viewer_viewmodel import PictureFile


def make_vm(src=None):
    vm = ViewerViewModel(as_is)
    if src is not None:
        vm.load(src)
    return vm


def test_metrics_cover_the_six_statistics():
    vm = make_vm(small_demo())
    assert [k for k, _ in vm.pane.metrics] == ["Min", "Max", "Mean", "Std", "Sum", "Non-zero"]
    assert all(v for _, v in vm.pane.metrics)


def test_metrics_follow_the_slice():
    vm = make_vm(small_demo())
    before = vm.pane.metrics
    vm.pane.set_value("axial", 0)
    assert vm.pane.metrics != before


def test_metrics_and_context_are_cleared_on_load_of_new_data_then_refilled():
    vm = make_vm(small_demo())
    seen = []
    vm.pane.subscribe(lambda names: seen.append(names))
    vm.load(non_tof_source())
    assert any({"metrics", "context"} <= n for n in seen)
    assert vm.pane.context and not any("TOF" in c for c in vm.pane.context)


def test_context_chips_describe_mode_segment_position_and_tof():
    vm = make_vm(small_demo())
    assert vm.pane.context == ("Sinogram", "segment 0", "axial 3", "TOF bin 2")
    vm.pane.set_slice_mode(ImageType.VIEWGRAM)
    assert vm.pane.context[0] == "Viewgram" and vm.pane.context[2].startswith("view ")
    vm.pane.set_tof_mode(TofDisplay.MEAN)
    assert vm.pane.context[-1] == "TOF mean"


def test_error_can_be_dismissed_and_reappears_on_next_failure():
    vm = ViewerViewModel(lambda o: (_ for _ in ()).throw(OSError("bad")))
    vm.load("x")
    assert "bad" in need(vm.error)
    vm.clear_error()
    assert vm.error is None
    seen = []
    vm.subscribe(seen.append)
    vm.load("x")
    assert any("error" in n for n in seen) and vm.error


def test_clear_error_notifies_once_and_is_harmless_without_error():
    vm = make_vm(small_demo())
    seen = []
    vm.subscribe(seen.append)
    vm.clear_error()
    assert seen == []  # nothing changed, nothing notified


def test_format_metrics_handles_nan_stats():
    nan = float("nan")
    pairs = dict(formatting.format_metrics(SliceStats(nan, nan, nan, nan, 0.0, 0.0)))
    assert pairs["Min"] == "n/a" and pairs["Sum"] == "0" and pairs["Non-zero"] == "0.0 %"


def test_format_metrics_uses_four_significant_digits():
    pairs = dict(formatting.format_metrics(SliceStats(0.123456, 1234.5678, 1.0, 0.5, 99999.0, 0.5)))
    assert pairs["Min"] == "0.1235" and pairs["Max"] == "1235" and pairs["Non-zero"] == "50.0 %"


@pytest.mark.parametrize("value", [-3.4e38, -1.234e-45, -1.234e46, -0.0009444, -0.001234, -1234.5, 99999.0])
@pytest.mark.parametrize("nonzero", [0.0, 0.555, 1.0])
def test_every_metric_is_shorter_than_the_longest_or_looks_like_one(value: float, nonzero: float):
    """In some fonts -0.0009444 is wider than -9.444e-04, though both have as many characters."""

    def look(text: str) -> str:
        return re.sub(r"\d", "8", text)

    looks = {look(text) for text in formatting.LONGEST_METRICS}
    longest = max(map(len, looks))
    metrics = dict(formatting.format_metrics(SliceStats(value, value, value, value, value, nonzero)))
    assert len(look(metrics["Non-zero"])) < len("88.8 %") or look(metrics["Non-zero"]) in looks
    assert len(metrics["Min"]) < longest or look(metrics["Min"]) in looks


def test_context_chips_without_tof():
    src = non_tof_source()
    ds = ProjDataset(src)
    chips = formatting.context_chips(ds.info, Selection.initial(ds.info).with_slice_mode(SliceMode.TANGENTIAL))
    assert chips[0] == "Tangential" and chips[2].startswith("tangential") and len(chips) == 3


def test_a_problem_before_the_window_opened_follows_the_error_of_the_file():
    vm = ViewerViewModel(as_is)
    vm.report_start_problem("the libraries do not fit")
    assert vm.error == "the libraries do not fit"
    vm.report_error("no such file")
    vm.report_start_problem("the libraries do not fit")
    assert vm.error == "no such file the libraries do not fit"
    vm.clear_error()
    assert vm.error is None


@pytest.mark.parametrize(
    ("log_path", "shown"), [("/viewer.log", "It failed. The log says why."), ("", "It failed. Qt")]
)
def test_the_details_of_a_problem_before_the_window_opened_are_in_the_log(caplog, log_path, shown):
    vm = ViewerViewModel(as_is, log_path=log_path)
    vm.report_start_problem("It failed.\nQt")
    assert vm.error == shown and "It failed.\nQt" in caplog.text


def test_report_error_uses_the_same_channel_and_can_be_dismissed():
    vm = make_vm(small_demo())
    seen = []
    vm.subscribe(seen.append)
    vm.report_error("export failed")
    assert vm.error == "export failed" and vm.status == "export failed" and any("error" in n for n in seen)
    vm.clear_error()
    assert vm.error is None


def test_a_picture_gets_an_ending_unless_it_has_one_that_can_be_written():
    vm = ViewerViewModel(as_is, file_exists=lambda _path: True)
    for chosen, name, asks in (
        ("slice", "slice.png", True),
        ("png", "png.png", True),
        ("tof_0.5", "tof_0.5.png", True),
        ("scan.hs", "scan.hs.png", True),
        ("slice.PNG", "slice.PNG", False),  # the save dialog asked about this very name
        ("slice.jpg", "slice.jpg", False),
        (".png", ".png", False),
    ):
        file = vm.picture_file(str(Path("pictures") / chosen), {"png", "jpg"})
        assert (file.path, file.name, bool(file.question)) == (str(Path("pictures") / name), name, asks)
        assert file.format == name.rpartition(".")[2].lower()


def _saver(outcomes: list[str]) -> ViewerViewModel:
    """A view model whose saves fail with the reasons in ``outcomes``, or work for ""."""

    def write_file(_path: str, _data: bytes) -> None:
        if reason := outcomes.pop(0):
            raise OSError(reason)

    return ViewerViewModel(as_is, write_file=write_file)


SLICE = PictureFile("/pictures/slice.png", "slice.png", "png")


def test_a_saved_picture_is_announced_every_time():
    vm = _saver(["", ""])
    assert vm.save_picture(SLICE, b"") and vm.status == "Saved /pictures/slice.png" and vm.error is None
    seen = []
    vm.subscribe(seen.append)
    assert vm.save_picture(SLICE, b"")  # the status bar may have been cleared since
    assert any("status" in names for names in seen)


def test_a_save_that_works_ends_the_error_of_an_earlier_one():
    vm = _saver(["disk full", ""])
    assert not vm.save_picture(SLICE, b"")
    assert vm.error == vm.status == "Could not save the image to slice.png: disk full"
    assert vm.save_picture(SLICE, b"") and vm.error is None


def test_a_save_that_works_keeps_an_error_about_something_else():
    vm = _saver(["disk full", ""])
    vm.save_picture(SLICE, b"")
    vm.refuse_remote_document("http://x/a.hs")
    assert vm.save_picture(SLICE, b"")
    assert vm.status == "Saved /pictures/slice.png" and "http://x/a.hs" in (vm.error or "")


def test_a_save_that_works_ends_an_error_that_the_view_reported():
    vm = _saver([""])
    vm.report_error("Could not save the image: no memory")
    assert vm.save_picture(SLICE, b"") and vm.error is None


def test_a_view_model_without_a_way_to_write_says_so():
    vm = ViewerViewModel(as_is)
    assert not vm.save_picture(SLICE, b"") and "no way to write" in (vm.error or "")


# ---- where the save dialog starts (#461) -----------------------------------------------------------------------
def _saver_in(*folders: Path, started_in: Path | None = None) -> ViewerViewModel:
    """A view model that finds only ``folders`` and can load any path."""
    there = {str(folder) for folder in folders}
    return ViewerViewModel(
        lambda obj: small_demo() if isinstance(obj, str) else as_is(obj),
        expand_home=lambda path: path.replace("~", str(HOME)),
        file_exists=lambda path: path in there,
        write_file=lambda _path, _data: None,
        working_folder=lambda: str(started_in or ""),
    )


# absolute on every system
DATA, PICTURES, HOME = (Path(name).absolute() for name in ("data", "pictures", "home"))


def _save_in(vm: ViewerViewModel, folder: Path) -> None:
    assert vm.save_picture(vm.picture_file(str(folder / "view 3.png"), {"png"}), b"")


def test_the_save_dialog_starts_at_the_data_and_then_where_the_last_image_went():
    vm = _saver_in(DATA, PICTURES)
    assert vm.load(str(DATA / "scan.npz"))
    assert vm.picture_start() == str(DATA / "slice.png")
    _save_in(vm, PICTURES)
    assert vm.picture_start() == str(PICTURES / "slice.png")
    assert vm.load(str(DATA / "other.npz"))
    assert vm.picture_start() == str(PICTURES / "slice.png")


def test_the_save_dialog_finds_the_folder_of_a_relative_path():
    vm = _saver_in(DATA)
    assert vm.load(str(Path("data") / "scan.npz"))
    assert vm.picture_start() == str(DATA / "slice.png")


def test_a_folder_that_has_gone_is_not_where_the_save_dialog_starts():
    vm = _saver_in(DATA)
    assert vm.load(str(DATA / "scan.npz"))
    _save_in(vm, PICTURES)
    assert vm.picture_start() == str(DATA / "slice.png")
    vm = _saver_in()
    assert vm.load(str(DATA / "scan.npz"))
    assert vm.picture_start() == "slice.png"


def test_a_save_that_fails_does_not_move_the_save_dialog():
    vm = ViewerViewModel(lambda _obj: small_demo(), file_exists=lambda _path: True)  # cannot write
    assert vm.load(str(DATA / "scan.npz"))
    assert not vm.save_picture(vm.picture_file(str(PICTURES / "slice.png"), {"png"}), b"")
    assert vm.picture_start() == str(DATA / "slice.png")


@pytest.mark.parametrize(
    ("started_in", "start"),
    [(DATA, "slice.png"), (Path(DATA.anchor), str(HOME / "slice.png"))],  # "/": a macOS app opened from the Finder
)
def test_for_the_demo_the_save_dialog_starts_in_the_working_folder_or_at_home(started_in, start):
    vm = _saver_in(DATA, HOME, started_in=started_in)
    assert vm.load(str(DATA / "scan.npz")) and vm.load(small_demo())
    assert vm.picture_start() == start
