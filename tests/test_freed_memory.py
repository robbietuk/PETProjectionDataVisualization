# SPDX-License-Identifier: Apache-2.0
"""The memory of a data set goes back to the system once another one is shown (#136). Real PySide6, offscreen."""

import os
import subprocess
import sys

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from pet_projection_data_visualization.model.freed_memory import return_freed_memory

# The blocks of 25 MB are below the size (32 MiB) from which the C library always gives freed memory back. A small
# block that stays in use after each of them keeps it from doing so by itself, as STIR's and Qt's do in the viewer.
SCRIPT = """
import os, sys
from pathlib import Path
import numpy as np
from PySide6 import QtCore, QtWidgets
from pet_projection_data_visualization.app import build, launch
from pet_projection_data_visualization.model import ProjDataInfo
from pet_projection_data_visualization.view.window import ViewerWindow

BINS, SHAPE = 12, (250, 100, 250)
stay = []


class Source:
    def __init__(self):
        self.info = ProjDataInfo("large", 0, 0, 0, SHAPE[0] - 1, 0, SHAPE[2] - 1, {0: (0, SHAPE[1] - 1)}, 0, BINS - 1)

    def get_segment(self, segment, tof_bin):
        out = np.ones(SHAPE, dtype=np.float32)
        stay.append(np.ones(5000, dtype=np.float32))
        return out


class Broken(Source):
    def get_segment(self, segment, tof_bin):
        raise OSError("cannot be read")


def mib():
    line = next(li for li in Path("/proc/self/status").read_text().splitlines() if li.startswith("VmRSS:"))
    return int(line.split()[1]) / 1024


def play(vm):
    before = mib()
    for tof_bin in range(BINS):
        vm.pane.set_value("tof", tof_bin)
    assert mib() - before > 200, "the data are not in memory"


app = QtWidgets.QApplication([])
np.ones(SHAPE, dtype=np.float32)  # from the first freed block of this size on, the C library keeps such blocks
small = np.ones((2, 3, 4), dtype=np.float32)
how = sys.argv[1]
if how != "close":
    np.save(sys.argv[2], small)
    vm, window = build()
    window.show()
    app.processEvents()
    start = mib()
    assert vm.load(Source()), vm.error
    app.processEvents()
    play(vm)
    assert vm.load(sys.argv[2] if how == "load" else Broken()) == (how == "load"), vm.error
    app.processEvents()
else:
    def play_and_close():
        (window,) = (w for w in app.topLevelWidgets() if isinstance(w, ViewerWindow))
        play(window.vm)
        window.close()

    start = mib()
    QtCore.QTimer.singleShot(50, play_and_close)
    launch(Source())
print("kept", round(mib() - start), flush=True)
os._exit(0)  # PySide6 can crash while Python shuts down (see conftest.py), which is not what is tested
"""


@pytest.mark.parametrize("how", ["load", "failed load", "close"])
def test_the_memory_of_large_data_goes_back_to_linux(how, tmp_path):
    if not return_freed_memory():
        pytest.skip("only the GNU C library keeps such memory and can give it back")
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    done = subprocess.run(
        [sys.executable, str(script), how, str(tmp_path / "small.npy")],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PET_PDV_CONFIG_DIR": str(tmp_path)},
    )
    assert done.returncode == 0, done.stderr
    kept = int(done.stdout.split("kept")[1])
    assert kept < 60, f"{kept} MiB stay with the process"  # without giving it back: 290, or 95 for close


def test_a_c_library_that_cannot_give_memory_back_is_no_error(monkeypatch):
    monkeypatch.setattr("ctypes.CDLL", lambda _name: object())
    assert not return_freed_memory()
