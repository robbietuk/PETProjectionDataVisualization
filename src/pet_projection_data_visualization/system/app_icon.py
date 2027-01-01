# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""The pictures of the app's icon, and how the taskbar of Windows tells the viewer from other Python programs."""

from __future__ import annotations

import ctypes
import sys
from importlib import resources

APP_ID = "io.github.robbietuk.petprojectiondatavisualization"  # also in packaging/: the menu entry on Linux has it


def icon_pictures() -> list[bytes]:
    """The icon as PNG files of several sizes. Drawn by ``packaging/icon/draw_icon.py``."""
    folder = resources.files("pet_projection_data_visualization") / "icons"
    return [file.read_bytes() for file in folder.iterdir() if file.name.endswith(".png")]


def separate_from_python() -> None:
    """Windows shows one taskbar button, with Python's icon, for all that python.exe runs, unless a program gives
    itself a name. Not for the installed app: it has its own .exe, and with a name its window would not match its pinned shortcut."""
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(APP_ID))
