# SPDX-License-Identifier: Apache-2.0
"""The log file that ``app.launch`` starts."""

import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from fakes import small_demo
from pet_projection_data_visualization.app import start_log
from pet_projection_data_visualization.cli import _errors_are_logged
from pet_projection_data_visualization.viewmodel import ViewerViewModel

LOGGER = logging.getLogger("pet_projection_data_visualization")


@pytest.fixture(autouse=True)
def _restore_the_logger():
    handlers, level = LOGGER.handlers[:], LOGGER.level
    yield
    for handler in LOGGER.handlers[:]:
        if handler not in handlers:
            LOGGER.removeHandler(handler)
            handler.close()
    LOGGER.setLevel(level)


def _refuse(_path: object):
    raise OSError("the reason \udce9")  # a file name that is no text ends up like this


def test_failures_are_written_once_even_after_a_second_start(tmp_path: Path):
    start_log(tmp_path / "new")
    path = start_log(tmp_path / "new")
    assert path == tmp_path / "new" / "viewer.log"
    ViewerViewModel(_refuse).load("scan.hs")
    text = path.read_text("utf-8")
    assert text.count("the reason") == 1 and "scan.hs" in text


def test_the_viewer_works_without_a_log(tmp_path: Path):
    (tmp_path / "file").write_text("", "utf-8")
    with pytest.warns(RuntimeWarning, match="cannot write the log"):
        assert start_log(tmp_path / "file") is None


def test_without_a_config_folder_there_is_no_log(tmp_path: Path):
    start_log(tmp_path)
    before = LOGGER.handlers[:]
    with pytest.warns(RuntimeWarning, match="no home folder; set PET_PDV_CONFIG_DIR"):
        assert start_log(None) is None
    assert len(LOGGER.handlers) == len(before) - 1  # the log of an earlier start has ended


def _started_log(folder: Path) -> Path:
    path = start_log(folder)
    assert path is not None
    return path


def _fail(error: Exception):
    def raise_it(*_args: object, **_kwargs: object):
        raise error

    return raise_it


@pytest.mark.parametrize(
    ("error", "traceback"),
    [(OSError("disk gone"), False), (KeyError("x"), True)],  # the reason says it all; the reason says nothing
)
def test_a_failed_read_is_logged_once_with_a_traceback_if_unexpected(tmp_path, monkeypatch, error, traceback):
    path = _started_log(tmp_path)
    vm = ViewerViewModel(lambda _: small_demo())
    assert vm.load("scan.hs")
    monkeypatch.setattr(vm.pane, "_render", _fail(error))
    vm.pane.set_log_display(True)
    assert vm.error == f"Could not read the slice: {error}"
    text = path.read_text("utf-8")
    assert text.count(f"ERROR Could not read the slice: {error}") == 1
    assert ("Traceback" in text and "KeyError" in text) == traceback


def test_an_unexpected_error_of_a_load_is_logged_with_its_traceback(tmp_path: Path):
    path = _started_log(tmp_path)
    ViewerViewModel(_fail(KeyError("x"))).load("scan.hs")
    text = path.read_text("utf-8")
    assert text.count("ERROR") == 1 and "Traceback" in text and "KeyError: 'x'" in text


def test_an_error_that_the_view_reports_is_logged(tmp_path: Path):
    path = _started_log(tmp_path)
    vm = ViewerViewModel(lambda _: small_demo(), write_file=_fail(OSError("disk full")))
    assert not vm.save_picture(vm.picture_file("a.png", ["png"]), b"")
    text = path.read_text("utf-8")
    assert text.count("Could not save the image to a.png: disk full") == 1 and "Traceback" not in text


COMMAND_LINE = """
import os, sys
from PySide6 import QtCore
from pet_projection_data_visualization import cli
from pet_projection_data_visualization.view.window import ViewerWindow

def show(self, show=ViewerWindow.show):
    show(self)
    QtCore.QTimer.singleShot(0, lambda: {}["in a slot"])
    QtCore.QTimer.singleShot(50, self.close)

ViewerWindow.show = show
hook = sys.excepthook
assert cli.main(["--demo"]) == 0
assert sys.excepthook is hook
ViewerWindow.show = lambda self: {}["at the start"]
try:
    cli.main(["--demo"])
except KeyError:
    print("raised", flush=True)
os._exit(0)  # PySide6 can crash while Python shuts down
"""


def test_the_command_line_logs_unexpected_errors(tmp_path: Path):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PET_PDV_CONFIG_DIR=str(tmp_path))
    run = subprocess.run(
        [sys.executable, "-c", COMMAND_LINE], env=env, capture_output=True, text=True, timeout=60, check=False
    )
    assert run.stdout == "raised\n", run.stderr
    assert run.stderr.count("KeyError: 'in a slot'") == 1  # the terminal says it as before
    text = (tmp_path / "viewer.log").read_text("utf-8")
    assert text.count("Traceback") == 2
    assert text.count("KeyError: 'in a slot'") == 1 and text.count("KeyError: 'at the start'") == 1


def test_an_error_before_the_log_starts_is_printed_once(capsys: pytest.CaptureFixture[str]):
    with pytest.raises(KeyError), _errors_are_logged():
        raise KeyError("early")
    assert capsys.readouterr().err == ""  # Python prints it when it leaves the command line
