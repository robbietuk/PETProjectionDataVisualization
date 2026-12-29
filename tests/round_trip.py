# SPDX-License-Identifier: Apache-2.0
"""The whole way of a user, as ``check_round_trip``: start the program with a file, move to another place, close the
window, start the program again without a file, and find the same data at the same place (#522).

Each start is a Python process of its own, which runs the real command line. This file is also the script of that
process: it uses the window's own controls, writes down what is on screen, and closes the window."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from pet_projection_data_visualization.view.window import ViewerWindow

GIVE_UP_S = 60.0


def check_round_trip(path: str, folder: Path, viewgram: Callable[[int, int, int], np.ndarray]) -> None:
    """``viewgram(segment, view, tof_bin)`` is what the file holds, read without the viewer: ``(axial, tangential)``."""
    before = _start(folder / "before.npz", path)
    elsewhere = folder / "elsewhere"  # the first start may name the file from its own folder
    elsewhere.mkdir()
    after = _start(folder / "after.npz", cwd=elsewhere)
    was, now = json.loads(str(before["place"])), json.loads(str(after["place"]))
    assert was.pop("moved") and not now.pop("moved")  # the second one was not told where to go
    assert now == was, f"before: {was}\nafter: {now}"
    pictures = [name for name in before.files if name != "place"]
    assert pictures and sorted(before.files) == sorted(after.files)
    for name in pictures:
        np.testing.assert_array_equal(after[name], before[name], err_msg=name)
        segment, view, tof_bin = map(int, name.split())
        np.testing.assert_array_equal(after[name], viewgram(segment, view, tof_bin), err_msg=name)


def _start(out: Path, *args: str, cwd: Path | None = None) -> np.lib.npyio.NpzFile:
    command = [sys.executable, str(Path(__file__).absolute()), str(out), *args]
    done = subprocess.run(command, capture_output=True, text=True, timeout=150, check=False, cwd=cwd)
    assert done.returncode == 0, f"{done.stdout}\n{done.stderr}"
    return np.load(out)


# ---- in the program that is started


def _move(window: ViewerWindow) -> None:
    """Choose the last segment, another view and the first TOF bin, lock the levels, and freeze the profiles."""
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.viewmodel import Camera, ImageType, LevelMode

    buttons = {button.text(): button for button in window.mode_control.findChildren(QtWidgets.QAbstractButton)}
    buttons["Viewgram"].click()
    rows = {row.name: row for row in window.vm.pane.axis_rows}
    places = {"segment": rows["segment"].hi, "view": rows["view"].lo + (rows["view"].hi - rows["view"].lo) // 3}
    if "tof" in rows:
        places["tof"] = rows["tof"].lo
    assert places["view"] != rows["view"].value, "the view would not change"
    for axis, place in places.items():
        window.dim_controls[axis].findChildren(QtWidgets.QSlider)[0].setValue(place)
        wait_until(lambda axis=axis, place=place: window.vm.pane.dimension(axis).value == place)
    pane = window.vm.pane
    pane.set_manual_levels(0.25, 3.5)
    pane.toggle_freeze()
    window.pane.scanner_view.set_camera(Camera(30.0, 10.0, 1.25))
    assert (pane.slice_mode, pane.level_mode) == (ImageType.VIEWGRAM, LevelMode.LOCKED) and pane.frozen_at


def _place(window: ViewerWindow) -> dict[str, object]:
    from PySide6 import QtWidgets

    pane, camera = window.vm.pane, window.pane.scanner_view.camera
    sliders = {
        row.name: window.dim_controls[row.name].findChildren(QtWidgets.QSlider)[0].value() for row in pane.axis_rows
    }
    return {
        "file": str(Path(window.vm.source_path).absolute()),  # a path typed at the start may be relative
        "position": pane.position(),
        "sliders": sliders,
        "shown": [pane.slice_mode.name, list(pane.levels or ()), list(pane.frozen_at or ()), list(pane.context)],
        "camera": [camera.azimuth, camera.elevation, camera.zoom],
    }


def _pictures(window: ViewerWindow) -> dict[str, np.ndarray]:
    """The viewgram of every segment and TOF bin, at the view on screen, and at last the one the user was at."""
    pane = window.vm.pane
    rows = {row.name: row for row in pane.axis_rows}
    axes = [axis for axis in ("segment", "tof") if axis in rows]
    at = {axis: rows[axis].value for axis in axes}
    found: dict[str, np.ndarray] = {}
    for segment in range(rows["segment"].lo, rows["segment"].hi + 1):
        for tof_bin in range(rows["tof"].lo, rows["tof"].hi + 1) if "tof" in rows else [0]:
            pane.set_value("segment", segment)
            pane.set_value("tof", tof_bin)
            assert pane.image is not None and window.vm.error is None, window.vm.error
            found[f"{segment} {rows['view'].value} {tof_bin}"] = pane.image.data
    for axis in axes:
        pane.set_value(axis, at[axis])
    return found


def wait_until(done: Callable[[], bool]) -> None:
    from PySide6 import QtWidgets

    give_up = time.monotonic() + GIVE_UP_S
    while not done():
        assert time.monotonic() < give_up, "nothing happened"
        QtWidgets.QApplication.processEvents()
        time.sleep(0.005)


def _run(out: str, args: list[str]) -> int:
    from PySide6 import QtCore, QtWidgets

    from pet_projection_data_visualization import cli
    from pet_projection_data_visualization.view.window import ViewerWindow

    app = QtWidgets.QApplication(sys.argv[:1])  # the viewer takes this one
    seen: list[str] = []
    give_up = time.monotonic() + GIVE_UP_S

    def look() -> None:
        windows = [w for w in app.topLevelWidgets() if isinstance(w, ViewerWindow) and w.isVisible()]
        if not windows or not windows[0].vm.loaded:
            if time.monotonic() > give_up:
                print("no data was opened:", [(w.vm.start_hint, w.vm.error) for w in windows], flush=True)
                os._exit(1)
            return
        timer.stop()
        (window,) = windows
        try:
            if args:
                _move(window)
            place = _place(window)
            pictures = _pictures(window)
            assert _place(window) == place
            pictures["place"] = np.array(json.dumps({**place, "moved": bool(args)}))
            np.savez(out, allow_pickle=False, **pictures)
            seen.append(out)
        finally:
            window.close()

    timer = QtCore.QTimer()
    timer.timeout.connect(look)
    timer.start(20)
    code = cli.main(args)
    return code if seen else 1


if __name__ == "__main__":
    status = _run(sys.argv[1], sys.argv[2:])
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(status)  # PySide6 can crash while Python shuts down (see conftest.py), which is not what is tested
