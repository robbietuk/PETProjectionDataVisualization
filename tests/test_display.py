# SPDX-License-Identifier: Apache-2.0
"""When the viewer refuses to start because there is no display (#297), or none that answers (#381)."""

import ctypes
import socket
import sys
import tempfile
from collections.abc import Generator
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from pet_projection_data_visualization.app import NoDisplayError, require_display

VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "WAYLAND_SOCKET", "QT_QPA_PLATFORM", "XDG_SESSION_TYPE", "XDG_RUNTIME_DIR")


@pytest.fixture(autouse=True)
def linux_without_display(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "platform", "linux")
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("session", [None, "tty", "x11"])
def test_no_display_is_an_error(monkeypatch: pytest.MonkeyPatch, session: str | None):
    if session is not None:
        monkeypatch.setenv("XDG_SESSION_TYPE", session)
    with pytest.raises(NoDisplayError, match="no display"), require_display():
        pass


def test_empty_variables_count_as_unset(monkeypatch: pytest.MonkeyPatch):
    """Qt aborts for them too."""
    for name in VARIABLES:
        monkeypatch.setenv(name, "")
    with pytest.raises(NoDisplayError), require_display():
        pass


def _library(name: str) -> bool:
    try:
        ctypes.CDLL(name)
    except OSError:  # guardlint: ignore[exceptions/no-silent-fallback] the skipped test says so
        return False
    return True


needs_xcb = pytest.mark.skipif(not _library("libxcb.so.1"), reason="needs libxcb")
needs_wayland = pytest.mark.skipif(not _library("libwayland-client.so.0"), reason="needs libwayland-client")
DEAD_X11 = ":4321"  # nobody uses such a high number
NO_ANSWER = "does not answer"


@pytest.fixture
def compositor(monkeypatch: pytest.MonkeyPatch) -> Generator[Path]:
    """The folder of a socket ``wayland-0`` that accepts connections, which is all that is asked of a compositor."""
    with tempfile.TemporaryDirectory() as folder, socket.socket(socket.AF_UNIX) as server:  # a short path
        server.bind(f"{folder}/wayland-0")
        server.listen()
        monkeypatch.setenv("XDG_RUNTIME_DIR", folder)
        yield Path(folder)


def _refusal() -> str:
    with pytest.raises(NoDisplayError) as error, require_display():
        pass
    return str(error.value)


@needs_xcb
@pytest.mark.parametrize("display", [DEAD_X11, "not a display"])
@pytest.mark.parametrize("platform", ["", "xcb"])
def test_an_x_server_that_does_not_answer_is_an_error(monkeypatch: pytest.MonkeyPatch, display: str, platform: str):
    monkeypatch.setenv("DISPLAY", display)
    monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    message = _refusal()
    assert NO_ANSWER in message and f"DISPLAY={display}" in message


@needs_xcb
@needs_wayland
@pytest.mark.parametrize(
    ("name", "value"), [("WAYLAND_DISPLAY", "gone"), ("XDG_SESSION_TYPE", "wayland"), ("QT_QPA_PLATFORM", "wayland")]
)
def test_a_wayland_session_without_a_compositor_is_an_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str, value: str
):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    monkeypatch.setenv(name, value)
    message = _refusal()
    assert NO_ANSWER in message and f"{name}={value}" in message


@needs_wayland
@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("WAYLAND_DISPLAY", "wayland-0"),
        ("XDG_SESSION_TYPE", "wayland"),  # Qt then finds the default Wayland socket by itself
        ("QT_QPA_PLATFORM", "wayland"),
        ("QT_QPA_PLATFORM", "xcb;Wayland-egl"),
    ],
)
def test_one_display_that_answers_is_enough(monkeypatch: pytest.MonkeyPatch, compositor: Path, name: str, value: str):
    monkeypatch.setenv("DISPLAY", DEAD_X11)
    monkeypatch.setenv(name, value)
    with require_display():
        pass


@needs_xcb
def test_a_wayland_socket_that_qt_would_not_try_does_not_count(monkeypatch: pytest.MonkeyPatch, compositor: Path):
    monkeypatch.setenv("DISPLAY", DEAD_X11)
    assert NO_ANSWER in _refusal()


@pytest.mark.parametrize("platform", ["offscreen", "offscreen:size=800x600", "xcb;offscreen", "vnc"])
def test_a_platform_that_needs_no_display_is_not_checked(monkeypatch: pytest.MonkeyPatch, platform: str):
    monkeypatch.setenv("DISPLAY", DEAD_X11)
    monkeypatch.setenv("QT_QPA_PLATFORM", platform)
    with require_display():
        pass


def test_the_connection_stays_open_until_qt_has_its_own(monkeypatch: pytest.MonkeyPatch):
    """An X server started with ``-terminate`` quits when its last program disconnects."""
    calls: list[str] = []

    class Function:
        def __init__(self, name: str, result: int | None):
            self.name, self.result = name, result

        def __call__(self, *_arguments: object) -> int | None:
            calls.append(self.name)
            return self.result

    class Xcb:
        xcb_connect = Function("connect", 1)
        xcb_connection_has_error = Function("has_error", 0)
        xcb_disconnect = Function("disconnect", None)

    monkeypatch.setattr(ctypes, "CDLL", lambda _name: Xcb)
    monkeypatch.setenv("DISPLAY", ":0")
    with require_display():
        calls.append("qt")
    assert calls == ["connect", "has_error", "qt", "disconnect"]


@pytest.mark.parametrize(("name", "value"), [("DISPLAY", ":0"), ("WAYLAND_DISPLAY", "wayland-0")])
def test_a_missing_library_is_not_a_missing_display(monkeypatch: pytest.MonkeyPatch, name: str, value: str):
    def missing(name: str):
        raise OSError(name)

    monkeypatch.setattr(ctypes, "CDLL", missing)
    monkeypatch.setenv(name, value)
    with require_display():
        pass


def test_a_connection_handed_over_by_the_compositor_is_left_to_qt(monkeypatch: pytest.MonkeyPatch):
    """It works only once."""
    monkeypatch.setenv("WAYLAND_DISPLAY", "gone")
    monkeypatch.setenv("WAYLAND_SOCKET", "123456")
    with require_display():
        pass


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_other_systems_need_no_variable(monkeypatch: pytest.MonkeyPatch, platform: str):
    monkeypatch.setattr(sys, "platform", platform)
    with require_display():
        pass
