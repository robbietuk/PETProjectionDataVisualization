# SPDX-License-Identifier: Apache-2.0
"""A STIR that ends the process while it is imported, and the imports of it after that (#389)."""

import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

from helpers import fake_install, need
from pet_projection_data_visualization.model import StirNotFoundError
from pet_projection_data_visualization.stir_interface import import_mark, stir_config
from pet_projection_data_visualization.stir_interface.start_mark import read_mark
from pet_projection_data_visualization.stir_interface.stir_config import (
    StirSetupActions,
    import_mark_path,
    save_path,
)
from pet_projection_data_visualization.stir_interface.swig_gateway import ENV_VAR, import_stir

WORKS = "class ProjData: pass\nMARK = 'fake'\n"
ABORTS = "import os\nos.abort()\n"
# ends every process but a test: such a library is fine on its own, and not next to what else the viewer has loaded
ABORTS_IN_VIEWER = "import os, sys\nif sys.argv[0] != '-c' or len(sys.argv) < 3: os.abort()\n" + WORKS
_IMPORT = "from pet_projection_data_visualization.stir_interface.swig_gateway import import_stir; import_stir()"


@pytest.fixture
def stir(tmp_path, monkeypatch):
    """A saved STIR, in a viewer that has not imported it yet. ``ends()`` opens a file in a process of its own and
    gives whether that was ended by STIR; ``body`` changes what importing STIR does."""
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    file = Path(os.environ["PET_PDV_CONFIG_DIR"]) / "config.json"
    inst = fake_install(tmp_path / "inst", ABORTS)
    save_path(str(inst), file)

    def ends() -> bool:
        done = subprocess.run([sys.executable, "-c", _IMPORT], capture_output=True, text=True, check=False)
        assert done.returncode == 0 or "Traceback" not in done.stderr or "StirNotFoundError" in done.stderr
        return done.returncode != 0 and "StirNotFoundError" not in done.stderr

    yield types.SimpleNamespace(
        inst=inst,
        ends=ends,
        body=lambda text: (inst / "python" / "stir" / "__init__.py").write_text(text, encoding="utf-8"),
        mark=need(import_mark_path(str(inst / "python"))),
    )
    sys.modules.pop("stir", None)


@pytest.fixture
def no_test(monkeypatch):
    def fail(*_args):
        pytest.fail("STIR was tested in a child process")

    monkeypatch.setattr(import_mark, "why_import_fails", fail)


def test_a_stir_that_ends_the_process_does_so_only_once(stir):
    assert stir.ends()
    assert stir.mark.exists()
    for _ in range(2):  # and at every later start
        assert not stir.ends()
    with pytest.raises(StirNotFoundError, match="closed the viewer last time"):
        import_stir()


def test_a_repaired_stir_is_used_again(stir):
    assert stir.ends()
    stir.body(WORKS)
    assert import_stir().MARK == "fake"
    assert not stir.mark.exists()


def test_a_stir_that_ends_only_the_viewer_is_not_tried_a_third_time(stir):
    stir.body(ABORTS_IN_VIEWER)
    assert stir.ends()
    assert stir.ends()  # the test passed: the first may have been Ctrl-C
    assert not stir.ends()
    with pytest.raises(StirNotFoundError) as error:
        import_stir()
    assert str(stir.mark) in str(error.value)


def test_another_library_path_gets_its_own_two_tries(stir, monkeypatch):
    stir.body(ABORTS_IN_VIEWER)
    assert stir.ends() and stir.ends() and not stir.ends()
    monkeypatch.setenv(stir_config.library_path_var(), str(stir.inst / "lib"))
    assert stir.ends()


def test_another_stir_in_use_does_not_clear_the_mark(stir, tmp_path, monkeypatch):
    other = fake_install(tmp_path / "other", WORKS)
    assert stir.ends()
    monkeypatch.setenv(ENV_VAR, str(stir.inst))
    save_path(str(other), stir.mark.with_name("config.json"))
    for _ in range(2):
        assert not stir.ends()
    assert stir.mark.exists()
    with pytest.warns(RuntimeWarning, match="closed the viewer last time"):
        assert Path(need(import_stir().__file__)).is_relative_to(other)


def test_plain_import_stir_is_marked_too(stir, monkeypatch):
    stir.mark.with_name("config.json").unlink()
    monkeypatch.setenv("PYTHONPATH", str(stir.inst / "python"))
    assert stir.ends()
    assert not stir.ends()


@pytest.mark.parametrize("body", [WORKS, "raise RuntimeError('broken')\n", "raise KeyboardInterrupt\n"])
def test_an_import_that_returns_needs_no_test_and_leaves_no_mark(stir, no_test, body):
    marked = "import pathlib, os\nSEEN = list(pathlib.Path(os.environ['PET_PDV_CONFIG_DIR']).glob('stir-import-*'))\n"
    stir.body(marked + "assert SEEN\n" + body)
    if body == WORKS:
        import_stir()
    else:
        with pytest.raises((StirNotFoundError, KeyboardInterrupt)):
            import_stir()
    assert not stir.mark.exists()


def test_a_viewer_that_is_importing_now_has_not_failed(stir, no_test, monkeypatch):
    assert stir.ends()
    monkeypatch.setattr(import_mark.StartMark, "failed", lambda _mark: False)
    stir.body(WORKS)
    import_stir()


def test_the_mark_of_another_viewer_stays(stir):
    stir.body(
        "import os, json, pathlib\n"
        f"file = pathlib.Path({str(stir.mark)!r})\n"
        "mark = json.loads(file.read_text())\n"
        "file.write_text(json.dumps({**mark, 'pid': os.getpid() + 1}))\n" + WORKS
    )
    import_stir()
    assert need(read_mark(stir.mark)).pid == os.getpid() + 1


def test_saving_the_folder_removes_the_mark(stir):
    assert stir.ends()
    StirSetupActions().save(str(stir.inst))
    assert not stir.mark.exists()


def test_a_mark_that_cannot_be_written_does_not_stop_the_import(stir, tmp_path, monkeypatch, no_test):
    stir.body(WORKS)
    (tmp_path / "file").write_text("", encoding="utf-8")
    monkeypatch.setenv("PET_PDV_CONFIG_DIR", str(tmp_path / "file"))
    assert import_stir(str(stir.inst)).MARK == "fake"


def test_the_packaged_app_has_no_mark(stir, monkeypatch, no_test):
    monkeypatch.setattr(import_mark, "is_frozen", lambda: True)
    stir.body("import pathlib\n" + f"assert not pathlib.Path({str(stir.mark)!r}).exists()\n" + WORKS)
    import_stir(str(stir.inst))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signals to name")
def test_a_library_that_says_nothing_is_reported_by_its_signal(stir):
    assert not (check := stir_config.check_stir(str(stir.inst))).ok
    assert "SIGABRT" in check.message


def test_a_test_that_does_not_end_is_a_failure(stir, monkeypatch):
    def hang(*args):
        raise subprocess.TimeoutExpired("python", args[-1])

    assert stir.ends()
    monkeypatch.setattr(stir_config, "_run_import", hang)
    with pytest.raises(StirNotFoundError, match="timed out after 20 seconds"):
        import_stir()
