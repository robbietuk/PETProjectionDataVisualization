# SPDX-License-Identifier: Apache-2.0
import os
import signal
import subprocess
import sys
import time
import types
from pathlib import Path

import numpy as np
import pytest

from fakes import small_demo
from helpers import fake_stir, need
from pet_projection_data_visualization import _library_path
from pet_projection_data_visualization.cli import build_parser


def test_positional_and_old_style_filename_options():
    p = build_parser()
    assert p.parse_args(["a.hs"]).path == "a.hs"
    assert p.parse_args(["-f", "b.hs"]).filename == "b.hs"  # the old tool's option
    assert p.parse_args(["--filename", "c.hs"]).filename == "c.hs"


def test_flags():
    a = build_parser().parse_args(["--demo", "--stir-path", "/opt/stir/python"])
    assert a.demo and a.stir_path == "/opt/stir/python" and a.path is None


def test_help_works_without_qt(capsys):
    with pytest.raises(SystemExit) as e:
        build_parser().parse_args(["-h"])
    assert e.value.code == 0 and "pet-projection-data-visualization" in capsys.readouterr().out


def test_help_names_every_file_type():
    from pet_projection_data_visualization.model import FILE_TYPES

    text = build_parser().format_help()
    assert [suffix for suffix in FILE_TYPES if suffix not in text] == []


def test_theme_option():
    p = build_parser()
    assert p.parse_args([]).theme is None  # the theme of the last session (dark the first time)
    assert p.parse_args(["--theme", "light"]).theme == "light"
    with pytest.raises(SystemExit):
        p.parse_args(["--theme", "neon"])


def test_version_option_prints_the_package_version(capsys):
    import re

    from pet_projection_data_visualization import __version__

    with pytest.raises(SystemExit) as e:
        build_parser().parse_args(["--version"])
    out = capsys.readouterr().out.strip()
    assert e.value.code == 0 and out.endswith(__version__)
    # PEP 440, as produced by hatch-vcs from a vX.Y.Z tag (plus .devN+g<hash> between tags)
    assert re.fullmatch(
        r"\d+\.\d+\.\d+((a|b|rc)\d+)?(\.dev\d+)?(\+[0-9A-Za-z.]+)?|\d+\.\d+(\.dev\d+)?(\+[0-9A-Za-z.]+)?", __version__
    ), __version__


def test_cache_size_option_in_mib():
    p = build_parser()
    assert p.parse_args([]).cache_size == 1024 and p.parse_args(["--cache-size", "256"]).cache_size == 256
    assert p.parse_args(["--cache-size", "0"]).cache_size == 0
    for bad in ("-1", "lots", "1.5"):
        with pytest.raises(SystemExit):
            p.parse_args(["--cache-size", bad])


def test_cli_default_cache_size_is_the_model_default():
    from pet_projection_data_visualization.cli import DEFAULT_CACHE_MIB
    from pet_projection_data_visualization.model.dataset import DEFAULT_CACHE_BYTES

    assert DEFAULT_CACHE_MIB * (1 << 20) == DEFAULT_CACHE_BYTES


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (
            [],
            {"path": None, "stir_path": None, "demo": False, "theme": None, "cache_bytes": 1024 << 20},
        ),
        (
            ["a.hs", "--stir-path", "/s", "--demo", "--theme", "light", "--cache-size", "3"],
            {"path": "a.hs", "stir_path": "/s", "demo": True, "theme": "light", "cache_bytes": 3 << 20},
        ),
    ],
)
def test_main_passes_every_option_to_launch(monkeypatch, argv, expected):
    from pet_projection_data_visualization import cli

    seen = {}
    fake_app = types.SimpleNamespace(
        NoDisplayError=RuntimeError, launch=lambda path, **kwargs: seen.update(kwargs, path=path) or 0
    )
    monkeypatch.setitem(sys.modules, "pet_projection_data_visualization.app", fake_app)
    assert cli.main(argv) == 0
    # only a viewer started from the command line may restart itself after the STIR setup
    assert seen == {**expected, "restart_on_save": True, "start_problem": None, "reopen_last": True}


def test_the_filename_option_wins_over_the_positional_path(monkeypatch):
    from pet_projection_data_visualization.cli import main

    opened = []
    fake_app = types.SimpleNamespace(
        NoDisplayError=RuntimeError, launch=lambda path, **kwargs: opened.append(path) or 0
    )
    monkeypatch.setitem(sys.modules, "pet_projection_data_visualization.app", fake_app)
    assert main(["positional.hs", "-f", "option.hs"]) == 0
    assert opened == ["option.hs"]


def test_build_wires_the_stir_setup_and_the_home_folder_into_the_view_model(monkeypatch, tmp_path: Path):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.app import build
    from pet_projection_data_visualization.stir_interface.stir_config import StirSetupActions

    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    vm, win = build("/cli/stir", restart_on_save=True, cache_bytes=5 << 20)
    try:
        service = vm._stir_service
        assert isinstance(service, StirSetupActions)
        assert service.stir_path == "/cli/stir" and service._restartable and service.initial_path() == "/cli/stir"
        assert service._cache_mib == 5 and vm._cache_bytes == 5 << 20
        assert service.python_version == "{}.{}".format(*sys.version_info)
        monkeypatch.setenv("HOME", str(tmp_path))  # POSIX
        monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
        np.save(tmp_path / "a.npy", np.zeros((4, 3, 5), dtype=np.float32))
        assert vm.load_path("~/a.npy") and Path(vm.source_path) == tmp_path / "a.npy"
        assert vm.picture_file(str(tmp_path / "b"), {"png"}).question == ""
        (tmp_path / "b.png").touch()
        assert "b.png already exists" in vm.picture_file(str(tmp_path / "b"), {"png"}).question
    finally:
        win.close()


def test_build_takes_the_stir_path_as_a_path_object_too(monkeypatch, tmp_path: Path):
    """The loader and the STIR status in the window strip the path as text (#185)."""
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.delitem(sys.modules, "stir", raising=False)  # a loaded STIR is used whatever the path
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.app import build
    from pet_projection_data_visualization.stir_interface import StirNotFoundError

    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    missing, file = tmp_path / "no_stir", tmp_path / "a.hs"
    file.touch()
    vm, win = build(missing)
    try:
        assert vm._stir_service is not None and vm._stir_service.initial_path() == str(missing)
        with pytest.raises(StirNotFoundError, match="does not exist"):
            vm._factory(str(file))
        vm.refresh_stir_status()
        assert "does not exist" in vm.stir_status
    finally:
        win.close()


def test_a_stir_path_saved_in_the_setup_window_is_used_for_the_next_file(monkeypatch, tmp_path: Path):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pet_projection_data_visualization import app
    from pet_projection_data_visualization.stir_interface import StirNotFoundError

    good = str(fake_stir(tmp_path / "good"))
    paths = []

    def make_source(obj, stir_path=None):
        paths.append(stir_path)
        if stir_path != good:
            raise StirNotFoundError("no stir")
        return small_demo()

    monkeypatch.setattr(app, "make_source", make_source)
    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    vm, win = app.build("/old/stir")
    try:
        assert not vm.load("a.hs") and paths == ["/old/stir"]
        setup = need(vm.open_stir_setup())
        setup.set_path(good)
        setup.save()
        end = time.monotonic() + 60
        while setup.testing and time.monotonic() < end:
            time.sleep(0.01)
            setup.poll()
        assert setup.saved_path == good, setup.result
        assert vm.finish_stir_setup() and vm.loaded  # opens the file again
        assert vm.load("b.hs")
        assert paths == ["/old/stir", good, good]
    finally:
        win.close()


@pytest.mark.parametrize("broken", ["app", "stir_interface.stir_config"])  # Qt, or already numpy
def test_main_undoes_a_restart_whose_library_path_breaks_the_viewer(monkeypatch, broken):
    from pet_projection_data_visualization import cli
    from pet_projection_data_visualization.cli import main

    undone = []
    monkeypatch.setattr(cli, "restart_without_library_path", undone.append)
    monkeypatch.setitem(sys.modules, f"pet_projection_data_visualization.{broken}", None)  # its import fails
    with pytest.raises(ImportError):
        main(["a.hs"])
    assert undone == [["a.hs"]]


def test_the_packaged_app_has_no_setup_window(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.app import build

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    vm, win = build()
    try:
        assert vm._stir_service is None
    finally:
        win.close()


def test_the_restart_helpers_need_only_the_standard_library():
    """They must work when the library path of a restart breaks numpy or Qt."""
    code = (
        "import sys\nsys.modules['numpy'] = sys.modules['PySide6'] = None\nimport pet_projection_data_visualization.cli"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def _run_as_module(folder: Path, **env: str) -> subprocess.CompletedProcess[str]:
    clean = {k: v for k, v in os.environ.items() if k not in ("PYTHONSAFEPATH", "PYTHONPATH")}
    return subprocess.run(
        [sys.executable, "-m", "pet_projection_data_visualization", "--version"],
        check=False,
        capture_output=True,
        text=True,
        cwd=folder,
        env=clean | env,
    )


def test_python_m_ignores_python_files_in_the_current_folder(tmp_path):
    """As the installed command does: a stir.py beside the data must not be run. --version ends before STIR is
    imported, so argparse, which the command line imports, stands in for it."""
    (tmp_path / "argparse.py").write_text("raise SystemExit('ran a file from the current folder')\n", encoding="utf-8")
    out = _run_as_module(tmp_path)
    assert out.returncode == 0 and "current folder" not in out.stdout + out.stderr


def test_python_m_keeps_a_current_folder_that_the_user_put_on_the_path(tmp_path):
    (tmp_path / "argparse.py").write_text("raise SystemExit('ran the file')\n", encoding="utf-8")
    assert "ran the file" in _run_as_module(tmp_path, PYTHONPATH=str(tmp_path)).stderr


def test_python_m_from_the_source_folder_keeps_it_on_the_path(monkeypatch):
    source = Path(_library_path.__file__).resolve().parents[1]
    assert _run_as_module(source).returncode == 0
    monkeypatch.chdir(source)
    monkeypatch.setattr(sys, "path", [str(source), "rest"])
    _library_path.drop_current_folder()
    assert sys.path == [str(source), "rest"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot send Ctrl-C to one child process only")
def test_ctrl_c_ends_the_viewer(tmp_path):
    pytest.importorskip("PySide6")
    code = """
import signal
signal.signal(signal.SIGINT, signal.default_int_handler)  # as in a terminal, also if the test run ignores Ctrl-C
from PySide6 import QtCore
from pet_projection_data_visualization import cli
from pet_projection_data_visualization.view.window import ViewerWindow

def show(self, show=ViewerWindow.show):
    show(self)
    QtCore.QTimer.singleShot(0, lambda: print("running", flush=True))

ViewerWindow.show = show
cli.main(["--demo"])
"""
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PET_PDV_CONFIG_DIR=str(tmp_path))
    with subprocess.Popen([sys.executable, "-c", code], env=env, stdout=subprocess.PIPE, text=True) as viewer:
        try:
            assert viewer.stdout is not None and viewer.stdout.readline() == "running\n"
            viewer.send_signal(signal.SIGINT)
            assert viewer.wait(timeout=20) == -signal.SIGINT
        finally:
            viewer.kill()


@pytest.mark.parametrize(
    ("before", "during"),
    [
        (signal.default_int_handler, signal.SIG_DFL),
        (signal.SIG_IGN, signal.SIG_IGN),  # started in the background by a script
    ],
)
def test_main_changes_only_pythons_own_ctrl_c_handler_and_puts_it_back(monkeypatch, before, during):
    pytest.importorskip("PySide6")
    import pet_projection_data_visualization.app as app
    import pet_projection_data_visualization.stir_interface.stir_config as stir_config
    from pet_projection_data_visualization.cli import main

    seen = []

    def note_handler(*args, **kwargs):
        seen.append(signal.getsignal(signal.SIGINT))
        return 0

    # the first step of the start-up, before Qt is imported: an import can swallow a KeyboardInterrupt too
    monkeypatch.setattr(stir_config, "restart_for_saved_path", note_handler)
    monkeypatch.setattr(app, "launch", note_handler)
    original = signal.signal(signal.SIGINT, before)
    try:
        assert main([]) == 0
        assert seen == [during, during] and signal.getsignal(signal.SIGINT) == before
    finally:
        signal.signal(signal.SIGINT, original)
