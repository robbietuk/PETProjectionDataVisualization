# SPDX-License-Identifier: Apache-2.0
"""The reason that the STIR setup window gives when STIR does not load (``check_stir``), with fake ``stir`` packages."""

import subprocess
import sys

import pytest

from helpers import fake_install
from pet_projection_data_visualization.stir_interface import stir_config
from pet_projection_data_visualization.stir_interface.child_runs import ChildRuns
from pet_projection_data_visualization.stir_interface.stir_config import check_stir

HDF5_MISMATCH = """import os, sys
print("Warning! ***HDF5 library version mismatched error***", file=sys.stderr)
print("The HDF5 header files used to compile this application do not match", file=sys.stderr)
for n in range(80):
    print(f"    HDF5 build setting {n}", file=sys.stderr)
print("Bye...", file=sys.stderr, flush=True)
os._exit(134)
"""


def test_check_does_not_take_an_hdf5_mismatch_for_a_python_mismatch(tmp_path):
    r = check_stir(str(fake_install(tmp_path / "inst", HDF5_MISMATCH)))  # HDF5 prints this and ends the process
    assert not r.ok and not r.version_mismatch and "HDF5 library version mismatched" in r.message
    assert "viewer's Python" not in r.message
    assert len(r.message) < 1000 and "\n" not in r.message  # the window has to fit on the screen


@pytest.mark.parametrize(
    ("error", "mismatch"),
    [
        ("Python version mismatch: module was compiled for Python 3.9, but the interpreter is 3.13", True),
        ("_stir.so: undefined symbol: _PyUnicode_Ready", True),
        ("_stir.so: undefined symbol: PyCObject_Type", True),
        ("dynamic module does not define module export function (PyInit__stir)", True),
        ("_stir.so: undefined symbol: pyramid_level", False),
        ("libomp.dylib was compiled for macOS 15.0", False),
        ("libfoo.so: version mismatch", False),
    ],
)
def test_only_an_error_about_python_is_a_python_mismatch(tmp_path, error, mismatch):
    r = check_stir(str(fake_install(tmp_path / "inst", f"raise ImportError({error!r})\n")))
    assert not r.ok and r.version_mismatch == mismatch and error in r.message


def test_check_shows_every_line_of_the_error(tmp_path):
    error = (
        "dlopen(/opt/stir/_stir.so, 0x0002): Library not loaded: @rpath/libhdf5.310.dylib\n"
        "  Referenced from: <0A1B> /opt/stir/_stir.so\n"
        "  Reason: tried: '/opt/stir/lib/libhdf5.310.dylib' (no such file)"
    )
    body = f"import sys\nprint('an earlier warning', file=sys.stderr)\nraise ImportError({error!r})\n"
    r = check_stir(str(fake_install(tmp_path / "inst", body)))
    assert not r.ok
    for part in ("Details: ImportError: dlopen", "libhdf5.310.dylib Referenced from", "Reason: tried"):
        assert part in r.message
    assert "Traceback" not in r.message and "an earlier warning" not in r.message


def test_a_very_long_error_keeps_its_start_and_its_end(tmp_path, monkeypatch):
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ())
    body = "raise ImportError('Library not loaded: libhdf5' + ' tried this folder' * 500 + ' the end')\n"
    r = check_stir(str(fake_install(tmp_path / "inst", body)))
    assert "Library not loaded: libhdf5" in r.message and r.message.endswith("the end") and len(r.message) < 1200


def test_the_whole_last_line_of_a_long_error_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ())
    cause = f"Original error was: /opt/{'folder/' * 40}libstdc++.so.6: version 'CXXABI_1.3.9' not found"
    advice = "IMPORTANT: PLEASE READ THIS FOR ADVICE\n" + "* Check your numpy installation.\n" * 40
    r = check_stir(str(fake_install(tmp_path / "inst", f"raise ImportError({advice + cause!r})\n")))  # like numpy's
    assert "PLEASE READ THIS" in r.message and r.message.endswith(cause)


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")
@pytest.mark.parametrize("version_mismatch", [False, True])
def test_the_first_error_is_kept_when_the_second_try_does_not_end(tmp_path, monkeypatch, version_mismatch):
    error = "ImportError: undefined symbol: PyCObject_Type" if version_mismatch else "ImportError: first reason"
    commands = []

    def run(command, **_):
        commands.append(command)
        if len(commands) == 2:
            raise subprocess.TimeoutExpired(command, 60)
        return subprocess.CompletedProcess(command, 1, "viewer modules loaded\n", error)

    monkeypatch.setattr(ChildRuns, "run", staticmethod(run))
    r = check_stir(str(fake_install(tmp_path / "inst")), {})
    assert len(commands) == 2 and "import importlib" not in r.message  # not the script that ran
    assert (
        not r.ok
        and error in r.message
        and "timed out after 60 seconds" in r.message
        and r.version_mismatch == version_mismatch
    )
