# SPDX-License-Identifier: Apache-2.0
"""Event filters on the whole application while Python deletes windows (#361). Real PySide6, offscreen."""

import re
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import ROOT

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

SCRIPT = """
import faulthandler, gc, os

faulthandler.enable()
from PySide6 import QtCore, QtWidgets

from pet_projection_data_visualization.view.application_filter import install_application_filter


class Filter(QtCore.QObject):
    collecting = []  # for each event: was the garbage collection on?

    def eventFilter(self, watched, event):
        self.collecting.append(gc.isenabled())
        return False


app = QtWidgets.QApplication([])
gc.disable()
for number in range(300):  # windows that only the garbage collector can delete
    window = QtWidgets.QWidget()
    window.child, window.itself = QtWidgets.QLabel("x", window), window
    if number < 3:
        window.show()  # Qt sends more events when it deletes one that is on screen
del window
box = QtWidgets.QTextEdit()
event_filter = Filter()
gc.set_threshold(1)  # as often as possible, so also while PySide creates a class
gc.enable()
install_application_filter(app, event_filter)
# only the first event: a collection right after the installation sends events too
assert event_filter.collecting[:1] == [False]
assert gc.isenabled(), "the caller's garbage collection was switched off"
box.show()
app.processEvents()
assert any(event_filter.collecting)
gc.disable()
install_application_filter(app, event_filter)
assert not gc.isenabled(), "the caller's garbage collection was switched on"
print("no crash", flush=True)
os._exit(0)  # PySide6 can crash while Python shuts down (see conftest.py), which is not what is tested
"""


def test_windows_deleted_while_the_application_is_filtered_do_not_crash_qt(tmp_path: Path):
    """In a process of its own: PySide creates each of its classes once, and only that can crash (here on Python 3.15)."""
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0 and "no crash" in done.stdout, done.stderr


def test_every_filter_on_the_application_is_installed_this_way():
    package = ROOT / "src" / "pet_projection_data_visualization"
    direct = re.compile(
        r"\b\w*app(lication)?(\(\))?\.installEventFilter|instance\(\)\.installEventFilter", re.IGNORECASE
    )
    found = {path.name for path in package.rglob("*.py") if direct.search(path.read_text("utf-8"))}
    assert found == {"application_filter.py"}
