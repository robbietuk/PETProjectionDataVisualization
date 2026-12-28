# SPDX-License-Identifier: Apache-2.0
"""The test of a STIR that runs beside the setup window, and how it is stopped, with fake ``stir`` packages."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import fake_install, need, run_test
from pet_projection_data_visualization.model import StirCheck
from pet_projection_data_visualization.stir_interface import stir_config
from pet_projection_data_visualization.stir_interface.child_runs import ChildRuns, StoppedError
from pet_projection_data_visualization.stir_interface.stir_config import StirSetupActions, check_stir

# this STIR notes each start and each end of its import, which takes long
SLOW = """import pathlib, time
notes = pathlib.Path(__file__).parents[2] / "notes"
with notes.open("a") as f:
    f.write("start ")
time.sleep({seconds})
with notes.open("a") as f:
    f.write("end ")
"""


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ())


def wait_for_start(install: Path) -> None:
    end = time.monotonic() + 30
    notes = install / "notes"
    while not (notes.exists() and notes.read_text(encoding="utf-8")):
        assert time.monotonic() < end, "the test import did not start"
        time.sleep(0.01)


def test_the_test_runs_beside_the_caller(tmp_path: Path):
    inst = fake_install(tmp_path / "inst", SLOW.format(seconds=0.5))
    actions = StirSetupActions(config_file=tmp_path / "c.json")
    assert actions.finished_test() is None  # none was started
    actions.start_test(str(inst))
    assert actions.finished_test() is None
    wait_for_start(inst)
    assert run_test(actions, str(inst)).ok  # a new test takes the place of the one that runs
    assert actions.finished_test() is None  # each result is given once


def test_a_cancelled_test_ends_its_process_and_has_no_result(tmp_path: Path):
    inst = fake_install(tmp_path / "inst", SLOW.format(seconds=60))
    actions = StirSetupActions(config_file=tmp_path / "c.json")
    actions.start_test(str(inst))
    wait_for_start(inst)
    thread = need(actions._test)._thread
    actions.cancel_test()
    thread.join(20)  # it waits for the process to end
    assert not thread.is_alive() and actions.finished_test() is None
    assert (inst / "notes").read_text(encoding="utf-8") == "start "  # not tried a second time, with the library folder
    actions.cancel_test()  # nothing runs any more


def test_a_cancelled_test_leaves_the_result_of_the_one_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    good, slow = fake_install(tmp_path / "good"), fake_install(tmp_path / "slow", SLOW.format(seconds=60))
    actions = StirSetupActions(config_file=tmp_path / "c.json")
    with monkeypatch.context() as m:
        m.setattr(stir_config, "check_stir", lambda _path, **_: StirCheck(True, "fine", needs_library_path=True))
        run_test(actions, str(good))
    actions.start_test(str(slow))
    actions.cancel_test()
    actions.save(str(good))
    assert stir_config.saved_path_needs_library_path(tmp_path / "c.json")


def test_an_error_in_the_test_reaches_the_caller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def broken(_path: str, **_: object) -> StirCheck:
        raise RuntimeError("a bug")

    monkeypatch.setattr(stir_config, "check_stir", broken)
    actions = StirSetupActions(config_file=tmp_path / "c.json")
    with pytest.raises(RuntimeError, match="a bug"):
        run_test(actions, str(tmp_path))
    assert actions.finished_test() is None


def test_a_check_that_was_stopped_starts_no_process(tmp_path: Path):
    inst, runs = fake_install(tmp_path / "inst", SLOW.format(seconds=0)), ChildRuns()
    runs.stop()
    with pytest.raises(StoppedError):
        check_stir(str(inst), runs=runs)
    assert not (inst / "notes").exists()


def test_a_child_that_takes_too_long_is_ended():
    begin = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        ChildRuns().run([sys.executable, "-c", "import time; time.sleep(60)"], env=os.environ, timeout=0.5)
    assert time.monotonic() - begin < 20


def test_a_child_that_prints_much_does_not_hang():
    done = ChildRuns().run(
        [sys.executable, "-c", "print('\\u00e9' * 300_000)"],
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        timeout=60,
    )
    assert done.returncode == 0 and done.stdout == "\u00e9" * 300_000 + "\n"
