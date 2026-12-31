# SPDX-License-Identifier: Apache-2.0
"""The last session's data opened again where the user left off (#522), without Qt."""

import json
import math
from pathlib import Path

import pytest

from fakes import CountingSource, non_tof_source, shifted_source, small_demo
from helpers import as_is, need
from pet_projection_data_visualization.model import StirNotFoundError
from pet_projection_data_visualization.viewmodel import (
    EMPTY_PAGE_HINT,
    Camera,
    ImageType,
    LevelMode,
    LineMode,
    TofDisplay,
    ViewerViewModel,
)

FILE = str(Path("/data/scan.hs").absolute())  # with a drive letter on Windows


def _viewer(factory=lambda _obj: small_demo(), exists=lambda _path: True) -> ViewerViewModel:
    return ViewerViewModel(factory, demo_factory=small_demo, file_exists=exists)


def _moved_viewer() -> ViewerViewModel:
    """A viewer whose user has changed everything that is brought back."""
    vm = _viewer()
    assert vm.load(FILE)
    pane = vm.pane
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_value("segment", 1)
    pane.set_value("axial", 2)
    pane.set_value("view", 3)
    pane.set_value("tangential", -4)
    pane.set_value("tof", 1)
    pane.set_line_mode(LineMode.FREE)
    pane.set_free_line(-2.0, 1.0, 3.0, 3.0)
    pane.click_at(2.0, 3.0)
    pane.set_manual_levels(0.5, 7.25)
    assert pane.frozen_at is not None and pane.free_line == (-2.0, 1.0, 3.0, 3.0)
    return vm


def _next(vm: ViewerViewModel, stored: str) -> ViewerViewModel:
    """``vm`` after it has opened the data of ``stored`` by itself."""
    assert vm.find_last_session(stored, interrupted=False)
    assert vm.reopen_last_session(by_itself=True)
    return vm


def test_everything_comes_back():
    before = _moved_viewer()
    camera = Camera(30.0, -10.0, 2.0)
    stored = before.session_text_to_save("", camera)
    after = _viewer()
    after.restore_settings_text(before.settings_text())
    _next(after, stored)
    a, b = after.pane, before.pane
    assert after.source_path == before.source_path == FILE and after.reopened_camera == camera
    assert a.position() == b.position()
    assert (a.slice_mode, a.level_mode, a.levels) == (ImageType.VIEWGRAM, LevelMode.LOCKED, (0.5, 7.25))
    assert a.axis_rows == b.axis_rows and a.context == b.context
    assert (a.frozen_at, a.free_line, a.line_profile, a.tof_profile) == (
        b.frozen_at,
        b.free_line,
        b.line_profile,
        b.tof_profile,
    )
    assert "where you left off" in after.status and not after.can_reopen
    a.release_freeze()  # works as after a click
    assert a.frozen_at is None


def test_frozen_profiles_come_back_on_the_slice_the_data_opens_with():
    before = _viewer()
    assert before.load(FILE)
    before.pane.click_at(2.0, 3.0)
    assert before.pane.tof_profile is not None
    after = _next(_viewer(), before.session_text_to_save(""))
    assert after.pane.tof_profile == before.pane.tof_profile and after.pane.line_profile == before.pane.line_profile


def test_a_reduction_and_numbers_that_do_not_start_at_0_come_back():
    vm = _viewer(lambda _obj: shifted_source())
    assert vm.load(FILE)
    vm.pane.set_tof_mode(TofDisplay.MAX)
    vm.pane.set_value("segment", 1)
    vm.pane.set_value("axial", -4)
    after = _next(_viewer(lambda _obj: shifted_source()), vm.session_text_to_save(""))
    assert after.pane.position() == vm.pane.position() and after.pane.tof_mode is TofDisplay.MAX


def test_the_demo_comes_back():
    vm = _viewer()
    assert vm.load_demo()
    vm.pane.set_value("tof", 0)
    after = _next(_viewer(), vm.session_text_to_save(""))
    assert after.source_path == "" and after.loaded and after.pane.dimension("tof").value == 0


def test_data_without_a_file_or_no_data_leaves_what_is_stored():
    vm = _viewer(as_is)
    assert vm.session_text_to_save("stored") == "stored"
    assert vm.load_demo()
    assert vm.load(small_demo())  # from a program: not the demo, though it was open before
    assert vm.session_text_to_save("stored") == "stored"


def test_a_failed_load_keeps_what_is_on_screen_as_the_last_data():
    def factory(obj):
        if obj == "/bad.hs":
            raise OSError("damaged")
        return small_demo()

    vm = _viewer(factory)
    assert vm.load_demo()
    assert not vm.load("/bad.hs")
    assert json.loads(vm.session_text_to_save(""))["path"] == ""


def test_data_of_other_dimensions_opens_at_its_start():
    stored = _moved_viewer().session_text_to_save("")
    fresh = _viewer(lambda _obj: non_tof_source())
    assert fresh.load(FILE)
    after = _next(_viewer(lambda _obj: non_tof_source()), stored)
    assert after.pane.position() == fresh.pane.position() and "left off" not in after.status


def test_a_position_that_cannot_be_read_leaves_the_start_position():
    stored = _moved_viewer().session_text_to_save("")
    source = CountingSource(small_demo())
    vm = _viewer(lambda _obj: source)
    first_read = source.get_segment

    def only_the_first(segment, tof_bin):
        if source.reads:
            raise OSError("disk went away")
        return first_read(segment, tof_bin)

    source.get_segment = only_the_first
    vm.report_start_problem("STIR did not start.")
    assert vm.find_last_session(stored, interrupted=False) and vm.reopen_last_session(by_itself=True)
    pane = vm.pane
    assert need(vm.error).startswith("STIR did not start.") and "disk went away" in need(vm.error)
    assert (pane.slice_mode, pane.level_mode, pane.frozen_at) == (ImageType.SINOGRAM, LevelMode.ADAPTIVE, None)
    assert json.loads(vm.session_text_to_save(""))["position"]["levels"] is None


@pytest.mark.parametrize("stored", ["", "{", "[]", "3", '{"name": "a"}', '{"name": "", "path": ""}', "[" * 100_000])
def test_a_damaged_text_opens_nothing(stored):
    vm = _viewer()
    assert not vm.find_last_session(stored, interrupted=False) and not vm.reopen_last_session()
    assert not vm.can_reopen and vm.start_hint == EMPTY_PAGE_HINT


@pytest.mark.parametrize(
    "bad",
    [None, True, "x", [], {}, 10**400, -(10**400), math.nan, math.inf, [1, 2, 3, 4]],
    ids=lambda bad: str(bad)[:8],
)
def test_damaged_parts_are_left_out_one_by_one(bad):
    saved = json.loads(_moved_viewer().session_text_to_save("", Camera()))
    position = saved["position"]
    for key in list(position):
        if key == "bins":
            continue
        damaged = {**saved, "position": {**position, key: bad}}
        vm = _next(_viewer(), json.dumps(damaged))
        assert vm.error is None and vm.pane.image is not None
        if key != "view":
            assert vm.pane.position()["view"] == 3
    for part in ("low", "high", "log"):
        levels = {**position["levels"], part: bad}
        vm = _next(_viewer(), json.dumps({**saved, "position": {**position, "levels": levels}}))
        assert vm.error is None and (vm.pane.level_mode is LevelMode.ADAPTIVE or part == "log")
    assert _next(_viewer(), json.dumps({**saved, "camera": bad})).reopened_camera is None
    assert _next(_viewer(), json.dumps({**saved, "position": bad})).loaded


@pytest.mark.parametrize("camera", [[0, 0, 1000], [0, 0, 0], [0, 100, 1], [200, 0, 1]])
def test_a_camera_that_the_scanner_view_cannot_have_is_left_out(camera):
    saved = json.loads(_moved_viewer().session_text_to_save("", Camera()))
    assert _next(_viewer(), json.dumps({**saved, "camera": camera})).reopened_camera is None


def test_profiles_frozen_at_a_bin_that_is_not_there_are_left_out():
    saved = json.loads(_moved_viewer().session_text_to_save(""))
    for axis in saved["position"]["frozen"]:
        frozen = {**saved["position"]["frozen"], axis: 9999}
        vm = _next(_viewer(), json.dumps({**saved, "position": {**saved["position"], "frozen": frozen}}))
        assert vm.pane.frozen_at is None and vm.pane.slice_mode is ImageType.VIEWGRAM, axis


def test_every_range_of_bins_tells_other_data():
    saved = json.loads(_moved_viewer().session_text_to_save(""))
    bins, info = saved["position"]["bins"], small_demo().info
    fixed = [
        [info.min_view, info.max_view],
        [info.min_tangential, info.max_tangential],
        [info.min_tof, info.max_tof],
    ]
    assert bins == [*fixed, *([segment, *info.axial_range(segment)] for segment in info.segments)]
    for i, limits in enumerate(bins):
        other = [*bins[:i], [*limits[:-1], limits[-1] + 1], *bins[i + 1 :]]
        vm = _next(_viewer(), json.dumps({**saved, "position": {**saved["position"], "bins": other}}))
        assert vm.pane.slice_mode is ImageType.SINOGRAM, i


def test_locked_levels_that_log_display_could_not_undo_are_left_out():
    saved = json.loads(_moved_viewer().session_text_to_save(""))
    saved["position"]["levels"] = {"low": 0.0, "high": 1000.0, "log": True}
    assert _next(_viewer(), json.dumps(saved)).pane.level_mode is LevelMode.ADAPTIVE


def test_an_interrupted_opening_is_only_offered():
    vm = _viewer()
    assert not vm.find_last_session(_moved_viewer().session_text_to_save(""), interrupted=True)
    assert vm.can_reopen and "closed while it was opening" in vm.start_hint and not vm.loaded
    assert vm.reopen_last_session() and vm.pane.slice_mode is ImageType.VIEWGRAM


def test_switched_off_it_is_only_offered_except_after_a_restart():
    before = _moved_viewer()
    off = _viewer()
    off.set_reopen_at_start(False)
    assert not off.find_last_session(before.session_text_to_save(""), interrupted=False)
    assert off.can_reopen and off.start_hint == EMPTY_PAGE_HINT
    before.reopen_after_restart()
    restarted = _viewer()
    restarted.set_reopen_at_start(False)
    _next(restarted, before.session_text_to_save(""))
    # once: the session after it saves no such wish
    assert not off.find_last_session(restarted.session_text_to_save(""), interrupted=False)


def test_a_file_that_has_gone_is_said_on_the_start_page_and_can_be_tried_again():
    there = False
    vm = _viewer(exists=lambda _path: there)
    stored = _moved_viewer().session_text_to_save("")
    assert vm.find_last_session(stored, interrupted=False) and "Opening" in vm.start_hint
    assert not vm.reopen_last_session(by_itself=True)
    assert "is not there now" in vm.start_hint and vm.can_reopen and vm.error is None
    assert vm.session_text_to_save(stored) == stored  # kept for the next session
    there = True
    assert vm.reopen_last_session() and vm.pane.slice_mode is ImageType.VIEWGRAM


def test_only_a_user_who_asks_is_asked_for_stir():
    def factory(_obj):
        raise StirNotFoundError("no stir")

    class Service:
        """Never used: only its presence counts."""

    vm = ViewerViewModel(factory, stir_setup=Service(), file_exists=lambda _path: True)  # type: ignore[arg-type]  # guardlint: ignore[typing/no-unexplained-ignore] a stand-in
    vm.find_last_session(_moved_viewer().session_text_to_save(""), interrupted=False)
    assert not vm.reopen_last_session(by_itself=True)
    assert vm.stir_setup_file is None and vm.can_reopen and "STIR" in need(vm.error)
    assert not vm.reopen_last_session()
    assert vm.stir_setup_file == FILE


def test_the_switch_is_remembered_and_two_viewers_share_it():
    first, last = _viewer(), _viewer()
    first.set_reopen_at_start(False)
    stored = first.settings_text_to_save("")
    restored = _viewer()
    restored.restore_settings_text(last.settings_text_to_save(stored))  # not changed in the last one
    assert not restored.reopen_at_start
    restored.set_reopen_at_start(True)
    assert json.loads(restored.settings_text_to_save(stored))["reopen_at_start"] is True
    restored.restore_settings({"reopen_at_start": "no"})
    assert restored.reopen_at_start


def test_an_error_said_before_stays_also_if_the_data_cannot_be_opened():
    def factory(_obj):
        raise OSError("damaged")

    for vm, more in ((_viewer(), ""), (_viewer(factory), "damaged")):
        vm.find_last_session(_moved_viewer().session_text_to_save(""), interrupted=False)
        vm.report_start_problem("STIR did not start.")
        assert vm.reopen_last_session(by_itself=True) is not bool(more)
        assert need(vm.error).startswith("STIR did not start.") and more in need(vm.error)
        assert vm.reopen_last_session() is not bool(more)  # asked for: as any other file
        assert "STIR did not start." not in (vm.error or "")


@pytest.mark.parametrize("mode", list(TofDisplay))
@pytest.mark.parametrize("collapsed_then", [True, False])
@pytest.mark.parametrize("collapsed_now", [True, False])
def test_the_tof_mode_comes_back_behind_the_collapse_switch(mode, collapsed_then, collapsed_now):
    before = _viewer()
    assert before.load(FILE)
    before.pane.set_value("tof", 1)
    before.pane.set_tof_mode(mode)
    before.pane.set_collapse_tof(collapsed_then)
    before.pane.set_value("axial", 2)
    after = _viewer()
    after.pane.set_collapse_tof(collapsed_now)  # as the settings say, which are restored first
    _next(after, before.session_text_to_save(""))
    pane = after.pane
    assert pane.collapse_tof is collapsed_now and pane.dimension("axial").value == 2
    assert pane.tof_mode is (TofDisplay.SUM if collapsed_now else mode)
    assert ("tof" in [row.name for row in pane.axis_rows]) is not collapsed_now
    pane.set_collapse_tof(False)
    assert pane.tof_mode is mode and pane.dimension("tof").value == 1


def test_a_position_that_cannot_be_shown_leaves_the_mode_behind_the_switch():
    class OneSegment(CountingSource):
        def get_segment(self, segment, tof_bin):
            if segment != 0:
                raise OSError("disk went away")
            return super().get_segment(segment, tof_bin)

    vm = _viewer(lambda _obj: OneSegment(small_demo()))
    vm.pane.set_collapse_tof(True)
    assert vm.load(FILE)
    other = _viewer()
    assert other.load(FILE)
    other.pane.set_tof_mode(TofDisplay.MAX)
    other.pane.set_value("segment", 1)
    assert not vm.pane.restore_position(other.pane.position())
    assert vm.pane.collapse_tof and vm.pane.tof_mode is TofDisplay.SUM
    vm.pane.set_collapse_tof(False)
    assert vm.pane.tof_mode is TofDisplay.BIN
