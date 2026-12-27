# SPDX-License-Identifier: Apache-2.0
"""When the viewer refuses to start because there is no display (#297)."""

import sys

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("pyqtgraph")

from pet_projection_data_visualization.app import NoDisplayError, require_display

VARIABLES = ("DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM", "XDG_SESSION_TYPE")


@pytest.fixture(autouse=True)
def linux_without_display(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "platform", "linux")
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("session", [None, "tty", "x11"])
def test_no_display_is_an_error(monkeypatch: pytest.MonkeyPatch, session: str | None):
    if session is not None:
        monkeypatch.setenv("XDG_SESSION_TYPE", session)
    with pytest.raises(NoDisplayError, match="no display"):
        require_display()


def test_empty_variables_count_as_unset(monkeypatch: pytest.MonkeyPatch):
    """Qt aborts for them too."""
    for name in VARIABLES:
        monkeypatch.setenv(name, "")
    with pytest.raises(NoDisplayError):
        require_display()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DISPLAY", ":0"),
        ("WAYLAND_DISPLAY", "wayland-0"),
        ("QT_QPA_PLATFORM", "offscreen"),
        ("XDG_SESSION_TYPE", "wayland"),  # Qt then finds the default Wayland socket by itself
    ],
)
def test_one_variable_is_enough(monkeypatch: pytest.MonkeyPatch, name: str, value: str):
    monkeypatch.setenv(name, value)
    require_display()


@pytest.mark.parametrize("platform", ["win32", "darwin"])
def test_other_systems_need_no_variable(monkeypatch: pytest.MonkeyPatch, platform: str):
    monkeypatch.setattr(sys, "platform", platform)
    require_display()
