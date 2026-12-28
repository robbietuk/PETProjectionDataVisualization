# SPDX-License-Identifier: Apache-2.0
"""STIR is loaded from its own folder, so that files in the user's current folder have no say in it."""

import signal
import subprocess
import sys
from pathlib import Path

import pytest

from helpers import fake_install
from pet_projection_data_visualization.model import StirNotFoundError
from pet_projection_data_visualization.stir_interface import swig_gateway
from pet_projection_data_visualization.stir_interface.own_folder import in_stirs_folder
from pet_projection_data_visualization.stir_interface.stir_config import StirLocation, check_stir, why_import_fails
from pet_projection_data_visualization.stir_interface.swig_gateway import ENV_VAR, import_stir

STIR = "import os\nclass ProjData: pass\nFOLDER = os.getcwd()\n"
# fails when it runs in the data folder
REFUSES_DATA_FOLDER = STIR + "if os.path.exists('scan.hs'): raise ImportError('ran in the data folder')\n"


@pytest.fixture
def data(tmp_path, monkeypatch):
    """The user's current folder, in a viewer that has not imported STIR yet."""
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    folder = tmp_path / "data"
    folder.mkdir()
    (folder / "scan.hs").touch()
    monkeypatch.chdir(folder)
    yield folder
    sys.modules.pop("stir", None)


def test_a_chosen_stir_is_loaded_from_its_own_folder(data, tmp_path):
    inst = fake_install(tmp_path / "inst", STIR)
    assert Path(import_stir(str(inst)).FOLDER).samefile(inst / "python")
    assert Path.cwd().samefile(data)


def test_a_relative_stir_path_still_works(data, tmp_path):
    inst = fake_install(tmp_path / "inst", STIR)
    assert Path(import_stir("../inst").FOLDER).samefile(inst / "python")


def test_the_stir_of_the_environment_is_loaded_from_its_own_folder(data, tmp_path):
    inst = fake_install(tmp_path / "inst", STIR)
    sys.path.insert(0, str(inst / "python"))
    assert Path(import_stir().FOLDER).samefile(inst / "python")
    assert Path.cwd().samefile(data)


def test_a_relative_entry_of_the_module_path_keeps_its_meaning(data, tmp_path):
    inst = fake_install(tmp_path / "inst", STIR)
    entry = str(Path("..") / "inst" / "python")
    sys.path.insert(0, entry)
    assert Path(import_stir().FOLDER).samefile(inst / "python")
    assert sys.path[0] == entry


def test_a_stir_that_is_nowhere_to_be_seen_is_not_loaded_from_the_users_folder(data, tmp_path, monkeypatch):
    sys.path.insert(0, str(fake_install(tmp_path / "inst", STIR) / "python"))
    monkeypatch.setattr(swig_gateway, "_plain_location", lambda: None)
    assert Path(import_stir().FOLDER).samefile(sys.prefix)


def test_the_users_folder_is_back_after_a_failed_import(data, tmp_path):
    inst = fake_install(tmp_path / "inst", "raise ImportError('broken')\n")
    before = list(sys.path)
    with pytest.raises(StirNotFoundError, match="broken"):
        import_stir(str(inst))
    assert Path.cwd().samefile(data)
    assert sys.path == before


def test_a_test_import_runs_in_stirs_own_folder_too(data, tmp_path):
    inst = fake_install(tmp_path / "inst", REFUSES_DATA_FOLDER)
    result = check_stir(str(inst))
    assert result.ok, result.message
    assert why_import_fails(StirLocation(str(inst / "python"), str(inst)), chosen=True) is None


def test_the_marks_of_a_relative_config_folder_stay_in_the_users_folder(data, tmp_path, monkeypatch):
    monkeypatch.setenv("PET_PDV_CONFIG_DIR", "settings-folder")
    inst = fake_install(tmp_path / "inst", STIR)
    import_stir(str(inst))
    assert (data / "settings-folder").is_dir()
    assert not list((data / "settings-folder").glob("stir-import-*"))
    assert not (inst / "python" / "settings-folder").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not delete the current folder")
def test_a_deleted_current_folder_does_not_stop_the_import(data, tmp_path):
    inst = fake_install(tmp_path / "inst", STIR)
    (data / "scan.hs").unlink()
    data.rmdir()
    assert Path(import_stir(str(inst)).FOLDER).samefile(inst / "python")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not delete the current folder")
def test_a_folder_that_is_deleted_meanwhile_is_logged(data, tmp_path, caplog):
    with in_stirs_folder(str(tmp_path)):
        (data / "scan.hs").unlink()
        data.rmdir()
    assert "cannot go back" in caplog.text


def test_nothing_runs_when_the_folder_cannot_be_entered(data, tmp_path):
    with pytest.raises(FileNotFoundError), in_stirs_folder(str(tmp_path / "missing")):
        pytest.fail("ran in the user's folder")
    assert Path.cwd().samefile(data)


# a library sets its handlers in C, where Python's signal module does not see them
SETS_HANDLERS = (
    STIR
    + """
import ctypes, signal
handler = ctypes.CFUNCTYPE(None, ctypes.c_int)(lambda number: None)
c_signal = ctypes.CDLL(None).signal
c_signal.argtypes, c_signal.restype = [ctypes.c_int, ctypes.c_void_p], ctypes.c_void_p
for number in SIGNALS:
    c_signal(number, ctypes.cast(handler, ctypes.c_void_p))
"""
)
SIGNALS = [signal.SIGSEGV, signal.SIGILL, signal.SIGFPE, signal.SIGABRT]
if sys.platform != "win32":
    SIGNALS.append(signal.SIGBUS)
_CRASH = """
import signal, sys
from pet_projection_data_visualization.stir_interface.swig_gateway import import_stir
if sys.argv[3] == "faulthandler":
    import faulthandler
    faulthandler.enable()
try:
    import_stir(sys.argv[1])
except ImportError:
    print("failed", flush=True)  # the crash loses what is not written yet
signal.raise_signal(int(sys.argv[2]))
print("survived")
"""


def _crash(inst: Path, number: int, faulthandler: str = "") -> subprocess.CompletedProcess[str]:
    command = [sys.executable, "-c", _CRASH, str(inst), str(int(number)), faulthandler]
    return subprocess.run(command, capture_output=True, text=True, check=False)


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
@pytest.mark.parametrize("number", SIGNALS)
def test_a_crash_after_the_import_is_not_handled_by_stirs_libraries(tmp_path, number):
    inst = fake_install(tmp_path / "inst", SETS_HANDLERS.replace("SIGNALS", str([int(n) for n in SIGNALS])))
    done = _crash(inst, number)
    assert (done.returncode, done.stdout) == (-number, ""), done.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_handlers_are_put_back_after_a_failed_import_too(tmp_path):
    body = SETS_HANDLERS.replace("SIGNALS", str([int(signal.SIGSEGV)])) + "raise ImportError('broken')\n"
    done = _crash(fake_install(tmp_path / "inst", body), signal.SIGSEGV)
    assert (done.returncode, done.stdout) == (-signal.SIGSEGV, "failed\n"), done.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals")
def test_the_programs_own_crash_report_keeps_working(tmp_path):
    inst = fake_install(tmp_path / "inst", SETS_HANDLERS.replace("SIGNALS", str([int(signal.SIGSEGV)])))
    done = _crash(inst, signal.SIGSEGV, "faulthandler")
    assert done.returncode == -signal.SIGSEGV
    assert "Segmentation fault" in done.stderr
