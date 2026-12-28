# SPDX-License-Identifier: Apache-2.0
"""A STIR that ends the process while it is imported, and the imports of it after that (#389)."""

import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from helpers import fake_install, need
from pet_projection_data_visualization.model import StirNotFoundError
from pet_projection_data_visualization.stir_interface import import_mark, start_mark, stir_config, swig_gateway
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
        import_stir(str(stir.inst))  # not the saved path: it would go on to an installed STIR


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
        import_stir(str(stir.inst))  # not the saved path: it would go on to an installed STIR
    assert str(stir.mark) in str(error.value)


def test_another_library_path_gets_its_own_two_tries(stir, monkeypatch):
    stir.body(ABORTS_IN_VIEWER)
    assert stir.ends() and stir.ends() and not stir.ends()
    with monkeypatch.context() as other:
        other.setenv(stir_config.library_path_var(), str(stir.inst / "lib"))
        assert stir.ends() and stir.ends() and not stir.ends()
    assert not stir.ends()
    StirSetupActions().save(str(stir.inst))
    assert not list(stir.mark.parent.glob("stir-import-*"))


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


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (WORKS, None),
        ("raise RuntimeError('broken')\n", StirNotFoundError),
        ("raise KeyboardInterrupt\n", KeyboardInterrupt),
    ],
)
def test_an_import_that_returns_needs_no_test_and_leaves_no_mark(stir, no_test, tmp_path, body, error):
    seen = tmp_path / "seen"
    stir.body(f"import pathlib, shutil\nshutil.copy({str(stir.mark)!r}, {str(seen)!r})\n{body}")
    if error is None:
        import_stir(str(stir.inst))  # not the saved path: it would go on to an installed STIR
    else:
        with pytest.raises(error):
            import_stir(str(stir.inst))
    assert need(read_mark(seen)).pid == os.getpid()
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


def test_the_packaged_app_counts_without_a_test(stir, monkeypatch, no_test):
    for module in (import_mark, swig_gateway):
        monkeypatch.setattr(module, "is_frozen", lambda: True)
    stir.body(ABORTS_IN_VIEWER)  # not the app itself, but it leaves the same marks
    assert stir.ends() and stir.ends()
    with pytest.raises(StirNotFoundError, match=r"the last two times\. To try again, delete"):
        import_stir(str(stir.inst))  # not the saved path: it would go on to an installed STIR


def test_the_packaged_app_does_not_watch_its_own_stir(stir, monkeypatch):
    monkeypatch.setattr(import_mark, "is_frozen", lambda: True)
    with import_mark.import_marked(stir_config.locate_stir(str(stir.inst)), chosen=False):
        assert not stir.mark.exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no signals to name")
def test_a_library_that_says_nothing_is_reported_by_its_signal(stir):
    assert not (check := stir_config.check_stir(str(stir.inst))).ok
    assert "SIGABRT" in check.message


def test_a_test_that_does_not_end_says_nothing_about_stir(stir, monkeypatch):
    def hang(*args):
        raise subprocess.TimeoutExpired("python", args[-1])

    assert stir.ends()
    stir.body(WORKS)
    monkeypatch.setattr(stir_config, "_run_import", hang)
    import_stir()


def test_the_test_looks_where_this_process_looks(stir, tmp_path, monkeypatch):
    (tmp_path / "extra").mkdir()
    (tmp_path / "extra" / "stir_needs_this.py").write_text("", encoding="utf-8")
    assert stir.ends()
    stir.body("import stir_needs_this\n" + WORKS)
    monkeypatch.syspath_prepend(str(tmp_path / "extra"))
    import_stir()


def test_the_test_uses_the_numpy_of_the_viewer(stir, tmp_path):
    assert stir.ends()
    stir.body(WORKS)
    (stir.inst / "python" / "numpy.py").write_text("raise RuntimeError('of the conda environment')", encoding="utf-8")
    sys.path.append(tmp_path)  # scripts do this, and Python ignores it
    assert import_stir(str(stir.inst)).MARK == "fake"


def test_a_process_that_has_ended_is_not_running():
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as process:
        assert start_mark._is_running(process.pid)
        need(process.stdin).close()
        deadline = time.monotonic() + 30
        while start_mark._is_running(process.pid) and time.monotonic() < deadline:  # not waited for: a zombie on Linux
            if sys.platform == "darwin":  # which has no /proc to tell
                process.wait()
            time.sleep(0.02)
        assert not start_mark._is_running(process.pid)
