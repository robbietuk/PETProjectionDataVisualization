# SPDX-License-Identifier: Apache-2.0
"""A restart with the library folder of the saved STIR that ends the viewer, and the starts after it (#131)."""

import dataclasses
import os
import sys
import types

import pytest

from helpers import Exec, fake_install, need
from pet_projection_data_visualization._library_path import RESTART_MARKER
from pet_projection_data_visualization.model import StirCheck
from pet_projection_data_visualization.stir_interface import start_mark, stir_config
from pet_projection_data_visualization.stir_interface.start_mark import (
    MARK_FILE_NAME,
    read_mark,
    write_mark,
)
from pet_projection_data_visualization.stir_interface.stir_config import (
    StirSetupActions,
    finish_restart,
    load_saved_path,
    locate_stir,
    restart_for_saved_path,
    restart_viewer,
    save_path,
)

NEEDS = StirCheck(True, "STIR works.", needs_library_path=True)
ABORTS = StirCheck(False, "It didn't load.")


@pytest.fixture
def failed_start(tmp_path, monkeypatch):
    """The saved STIR needs its library folder, and the last restart with that ended without a word. Returns a
    function that starts again and gives what the user is told and the restarts; ``checks`` are the test results."""
    inst, file = fake_install(tmp_path / "inst"), tmp_path / "c.json"
    save_path(str(inst), file, needs_library_path=True)
    results: list[StirCheck] = []

    def check(*_args, **_kwargs):
        return results.pop(0)

    monkeypatch.setattr(stir_config, "check_stir", check)

    def start(*checks: StirCheck, environ: dict[str, str] | None = None, cli_path: str | None = None):
        results[:] = checks
        run = Exec()
        problem = restart_for_saved_path([], cli_path, environ or {}, "linux", file, run)
        assert not results  # each test was needed
        return problem, run.calls

    problem, calls = start()  # the first time, without a test: it would slow down every start
    assert problem is None and len(calls) == 1
    return types.SimpleNamespace(
        start=start, file=file, mark=file.with_name(MARK_FILE_NAME), inst=inst, env=calls[0][2]
    )


def test_a_start_after_a_failed_one_does_not_restart_and_says_why(failed_start):
    for _ in range(2):  # and every later one
        problem, calls = failed_start.start(ABORTS)
        assert not calls and str(failed_start.inst / "lib") in need(problem) and "It didn't load." in need(problem)
    problem, calls = failed_start.start(NEEDS)  # repaired
    assert problem is None and len(calls) == 1


def test_a_start_that_fails_although_the_test_passes_is_not_repeated(failed_start):
    assert len(failed_start.start(NEEDS)[1]) == 1  # the first start may have been ended with Ctrl-C
    problem, calls = failed_start.start(NEEDS)
    assert not calls and str(failed_start.mark) in need(problem)
    failed_start.mark.unlink()  # what the message says
    assert len(failed_start.start()[1]) == 1


def test_a_stir_that_works_without_the_folder_needs_no_restart_from_then_on(failed_start):
    assert failed_start.start(StirCheck(True, "STIR works.")) == (None, [])
    assert not failed_start.mark.exists() and load_saved_path(failed_start.file) == str(failed_start.inst)
    assert failed_start.start() == (None, [])  # and no test


def test_a_setting_that_cannot_be_changed_does_not_bring_the_restart_back(failed_start, monkeypatch):
    def refuse(*_args, **_kwargs):
        raise PermissionError

    monkeypatch.setattr(stir_config, "save_path", refuse)
    for _ in range(2):
        assert failed_start.start(StirCheck(True, "STIR works.")) == (None, [])


def test_no_restart_after_a_failure_where_the_user_has_set_the_library_path(failed_start):
    check = StirCheck(True, "STIR works.", needs_library_path=True, library_path_is_set=True)
    assert failed_start.start(check) == (None, [])
    assert failed_start.mark.exists()  # a start without that path must not fail again


def test_the_mark_goes_when_the_restarted_viewer_works(failed_start):
    finish_restart({}, failed_start.file, "linux")  # a viewer that was not restarted
    assert failed_start.mark.exists()
    finish_restart(failed_start.env, failed_start.file, "linux")
    assert not failed_start.mark.exists()
    assert len(failed_start.start()[1]) == 1


def test_a_viewer_that_is_still_starting_has_not_failed(failed_start, monkeypatch):
    mark = dataclasses.replace(need(read_mark(failed_start.mark)), pid=os.getpid() + 1)
    monkeypatch.setattr(start_mark, "_is_running", lambda _pid: True)
    write_mark(failed_start.mark, mark)
    finish_restart(failed_start.env, failed_start.file, "linux")  # not its mark
    assert failed_start.mark.exists()
    assert len(failed_start.start()[1]) == 1
    # one that hangs, and a process number that is in use again
    write_mark(failed_start.mark, dataclasses.replace(mark, time=mark.time - 100))
    assert failed_start.start(ABORTS)[0]


@pytest.mark.skipif(sys.platform == "win32", reason="it does not use os.kill there, see test_import_mark.py")
def test_whether_a_process_is_running(monkeypatch):
    assert start_mark._is_running(os.getpid())
    for error, running in ((PermissionError, True), (ProcessLookupError, False)):
        monkeypatch.setattr(os, "kill", lambda *_args, error=error: (_ for _ in ()).throw(error()))
        assert start_mark._is_running(4) is running


def test_one_interrupted_start_after_saving_is_forgiven(failed_start):
    StirSetupActions(config_file=failed_start.file).save(str(failed_start.inst))
    save_path(str(failed_start.inst), failed_start.file, needs_library_path=True)
    location = locate_stir(str(failed_start.inst))
    assert restart_viewer(location, [], {}, "linux", exec_fn=Exec(), config_file=failed_start.file)
    problem, calls = failed_start.start(NEEDS)
    assert problem is None and len(calls) == 1


def test_an_undone_restart_is_explained_at_once(failed_start):
    environ = {RESTART_MARKER: failed_start.env[RESTART_MARKER]}
    problem, calls = failed_start.start(ABORTS, environ=environ, cli_path=str(failed_start.inst))
    assert not calls and "It didn't load." in need(problem)
    assert failed_start.start(environ=failed_start.env) == (None, [])  # still has the folders: not known yet


def test_a_failed_start_says_nothing_about_another_stir(failed_start, tmp_path):
    other = fake_install(tmp_path / "other")
    assert failed_start.start(cli_path=str(other)) == (None, [])
    save_path(str(other), failed_start.file, needs_library_path=True)
    assert len(failed_start.start()[1]) == 1


def test_saving_a_tested_path_forgets_the_failed_start(failed_start):
    StirSetupActions(config_file=failed_start.file).save(str(failed_start.inst))
    assert not failed_start.mark.exists()


def test_no_restart_for_a_folder_that_stir_has_left(tmp_path):
    inst, file, run = fake_install(tmp_path / "inst"), tmp_path / "c.json", Exec()
    save_path(str(inst / "python"), file, needs_library_path=True)
    (inst / "python" / "stir").rename(tmp_path / "elsewhere")
    assert restart_for_saved_path([], None, {}, "linux", file, run) is None and not run.calls


def test_no_restart_for_a_stir_that_is_now_for_another_python(tmp_path):
    inst, file, run = fake_install(tmp_path / "inst"), tmp_path / "c.json", Exec()
    save_path(str(inst), file, needs_library_path=True)
    (inst / "python" / "_stir.cpython-39-x86_64-linux-gnu.so").touch()
    assert restart_for_saved_path([], None, {}, "linux", file, run) is None and not run.calls


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"python_dir": 1, "library_dirs": "", "pid": 1}', "\xff"])
def test_a_damaged_mark_is_ignored(tmp_path, text):
    file = tmp_path / MARK_FILE_NAME
    file.write_text(text, encoding="latin-1")
    assert read_mark(file) is None


def test_a_mark_that_cannot_be_written_does_not_stop_the_restart(tmp_path):
    (tmp_path / "file").write_text("", encoding="utf-8")
    location, run = locate_stir(str(fake_install(tmp_path / "inst"))), Exec()
    assert restart_viewer(location, [], {}, "linux", exec_fn=run, config_file=tmp_path / "file" / "c.json")
    assert len(run.calls) == 1
