# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""Whether there is a display to open a window on."""

from __future__ import annotations

import ctypes
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager


class NoDisplayError(RuntimeError):
    """There is no display to open a window on."""


def _display_library(name: str) -> ctypes.CDLL | None:
    """The system library ``name``, or None when it is missing. Qt then names what it misses itself."""
    try:
        return ctypes.CDLL(name)
    except OSError:  # guardlint: ignore[exceptions/no-silent-fallback] only the check is skipped, and Qt reports it
        return None


@contextmanager
def _x11_connection() -> Generator[bool]:
    """Whether the X server that ``DISPLAY`` names lets the viewer in, asked with the library that Qt uses."""
    xcb = _display_library("libxcb.so.1")
    if xcb is None:
        yield True  # cannot tell
        return
    xcb.xcb_connect.argtypes, xcb.xcb_connect.restype = [ctypes.c_char_p, ctypes.c_void_p], ctypes.c_void_p
    xcb.xcb_connection_has_error.argtypes = xcb.xcb_disconnect.argtypes = [ctypes.c_void_p]
    connection = xcb.xcb_connect(None, None)  # never null, also when it fails
    try:
        yield not xcb.xcb_connection_has_error(connection)
    finally:
        xcb.xcb_disconnect(connection)


@contextmanager
def _wayland_connection() -> Generator[bool]:
    """Whether a Wayland compositor answers, asked with the library that Qt uses."""
    if "WAYLAND_SOCKET" in os.environ:  # an open connection that works only once: leave it to Qt
        yield True
        return
    wayland = _display_library("libwayland-client.so.0")
    if wayland is None:
        yield True  # cannot tell
        return
    wayland.wl_display_connect.argtypes, wayland.wl_display_connect.restype = [ctypes.c_char_p], ctypes.c_void_p
    wayland.wl_display_disconnect.argtypes = [ctypes.c_void_p]
    connection = wayland.wl_display_connect(None)
    try:
        yield connection is not None
    finally:
        if connection is not None:
            wayland.wl_display_disconnect(connection)


@contextmanager
def require_display() -> Generator[None]:
    """Raise ``NoDisplayError`` on Linux when no display is named, or none that Qt would try answers: Qt would abort
    the whole Python process, which no ``except`` catches. An empty variable counts as unset, as for Qt.

    Create the ``QApplication`` inside the ``with`` block. The connection made here stays open until its end, because
    some X servers quit when their last program disconnects."""
    if sys.platform != "linux":
        yield
        return
    named = [name for name in ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM") if os.environ.get(name)]
    wayland_session = os.environ.get("XDG_SESSION_TYPE") == "wayland"  # Qt then tries the default Wayland socket
    if not named and not wayland_session:
        raise NoDisplayError(
            "The viewer cannot open a window, because there is no display: DISPLAY and WAYLAND_DISPLAY are not set. "
            "Start it on a computer with a desktop, or connect with 'ssh -X' to show the window on your own screen."
        )
    if requested := os.environ.get("QT_QPA_PLATFORM"):  # such as "wayland;xcb" or "offscreen:size=800x600"
        platforms = [entry.partition(":")[0].lower() for entry in requested.split(";") if entry]
    else:
        platforms = ["wayland", "xcb"] if "WAYLAND_DISPLAY" in named or wayland_session else ["xcb"]
    if not all(platform == "xcb" or platform.startswith("wayland") for platform in platforms):
        yield  # one that needs no display, or that is unknown here
        return
    for connect in [_x11_connection if platform == "xcb" else _wayland_connection for platform in platforms]:
        with connect() as answers:
            if answers:
                yield
                return
    if "xcb" not in platforms and "DISPLAY" in named:
        named.remove("DISPLAY")  # not tried, so not to blame
    if platforms == ["xcb"] and "WAYLAND_DISPLAY" in named:
        named.remove("WAYLAND_DISPLAY")
    values = ", ".join(f"{name}={os.environ[name]}" for name in named or ["XDG_SESSION_TYPE"])
    raise NoDisplayError(
        f"The viewer cannot open a window, because the display does not answer or refuses the connection ({values}). "
        "The setting may be left over from a connection that has closed, such as an SSH session in tmux. Connect "
        "again, and set the variable to the value that a new terminal has."
    )
