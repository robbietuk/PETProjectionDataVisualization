# SPDX-License-Identifier: Apache-2.0
"""The log file that ``app.launch`` starts."""

import logging
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from pet_projection_data_visualization.app import start_log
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
