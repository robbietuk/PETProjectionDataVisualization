# SPDX-License-Identifier: Apache-2.0
"""Check for a display before Qt does: without one, Qt aborts the whole Python process, which no ``except`` catches."""

from __future__ import annotations

import os
import sys


class NoDisplayError(RuntimeError):
    """There is no display to open a window on."""


def require_display() -> None:
    """Raise ``NoDisplayError`` on Linux when nothing in the environment names a display or a Qt platform. An empty
    variable counts as unset, as for Qt. A display that is named but does not answer is not noticed."""
    if sys.platform != "linux":
        return
    if any(os.environ.get(name) for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")):
        return
    if os.environ.get("XDG_SESSION_TYPE") == "wayland":  # Qt then tries the default Wayland socket
        return
    raise NoDisplayError(
        "The viewer cannot open a window, because there is no display: DISPLAY and WAYLAND_DISPLAY are not set. "
        "Start it on a computer with a desktop, or connect with 'ssh -X' to show the window on your own screen."
    )
