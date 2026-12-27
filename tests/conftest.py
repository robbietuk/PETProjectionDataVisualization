# SPDX-License-Identifier: Apache-2.0
"""Session-wide test hooks."""

import os
import sys
from pathlib import Path

import pytest

from pet_projection_data_visualization._refcount_guard import protect_singletons

_exit_status = 0

# Qt's offscreen platform finds no fonts on Windows and draws every character as a wide box, so every label
# and button is far wider than in the application. Point it at the system's fonts before Qt starts.
if sys.platform == "win32" and os.environ.get("QT_QPA_PLATFORM", "offscreen") == "offscreen":
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"))
# a hung test fails with a traceback instead of running into the CI job's timeout (see the module)
pytest_plugins = ["_test_watchdog"]

# PySide6 6.12.0 on Linux over-releases None/True/False; on Python 3.11 (not immortal yet) that aborts the
# run with exit status 134. Same guard as the application uses in app.launch; see _refcount_guard.
protect_singletons()


@pytest.fixture(autouse=True, scope="session")
def _private_settings_folder(tmp_path_factory):
    """``app.launch`` remembers settings in the user's configuration folder: never touch the real one."""
    try:
        from PySide6 import QtCore
    # guardlint: ignore[exceptions/no-silent-fallback] these tests run without Qt too
    except ImportError:  # no Qt: nothing can write settings
        yield
        return
    folder = tmp_path_factory.mktemp("settings")
    for scope in (QtCore.QSettings.Scope.UserScope, QtCore.QSettings.Scope.SystemScope):
        QtCore.QSettings.setPath(QtCore.QSettings.Format.IniFormat, scope, str(folder))
    yield


@pytest.fixture(autouse=True)
def _private_config_dir(tmp_path_factory, monkeypatch):
    """Never read or write the real per-user settings (the saved STIR path) from a test."""
    monkeypatch.setenv("PET_PDV_CONFIG_DIR", str(tmp_path_factory.mktemp("config")))
    monkeypatch.delenv("PET_PDV_STIR_RESTARTED", raising=False)


def _encodable(value):
    """``value`` with each half of a surrogate pair written out (``\\udce9``), in nested lists and dicts too."""
    if isinstance(value, str):
        return value.encode("utf-8", "backslashreplace").decode("utf-8")
    if isinstance(value, dict):
        return {_encodable(k): _encodable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_encodable(v) for v in value)
    return value


@pytest.hookimpl(hookwrapper=True)
def pytest_report_to_serializable():
    """pytest-xdist cannot send such text, which file names that are not UTF-8 have.

    It then stops the run, and sometimes reports success without the failed test.
    """
    outcome = yield
    outcome.force_result(_encodable(outcome.get_result()))


def pytest_sessionfinish(session, exitstatus):
    global _exit_status
    _exit_status = int(exitstatus)


def _skip_interpreter_shutdown(config) -> bool:
    """Only for a command-line pytest run on Linux CI with Qt loaded.

    PySide6/shiboken can crash while the interpreter finalises ("bool_dealloc: deallocating True or False",
    exit code 134), seen on Linux CI with Python 3.11 after every test had passed. That was most likely the
    PySide6 6.12.0 reference-count bug that ``protect_singletons`` above now guards against; this stays as a
    second line of defence for interpreter shutdown. Locally, in IDE runners,
    or when pytest is called in-process (``pytest.main``), normal shutdown is kept.

    ``pytest --cov`` has saved its data by then. ``coverage run -m pytest`` saves only at a normal shutdown, so
    with ``CI`` set it loses everything: measure with ``pytest --cov``.
    """
    return (
        bool(os.environ.get("CI"))
        and sys.platform.startswith("linux")
        and "PySide6.QtCore" in sys.modules
        and Path(sys.argv[0] or "").name in ("pytest", "py.test", "__main__.py")
    )


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    # By now pytest has printed its summary and written the JUnit XML; leave without finalising, keeping
    # pytest's own exit status.
    if _skip_interpreter_shutdown(config):
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(_exit_status)
