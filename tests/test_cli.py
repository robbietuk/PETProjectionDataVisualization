# SPDX-License-Identifier: Apache-2.0
import pytest

from pet_projection_data_visualization.cli import build_parser


def test_positional_and_old_style_filename_options():
    p = build_parser()
    assert p.parse_args(["a.hs"]).path == "a.hs"
    assert p.parse_args(["-f", "b.hs"]).filename == "b.hs"          # the old tool's option
    assert p.parse_args(["--filename", "c.hs"]).filename == "c.hs"


def test_flags():
    a = build_parser().parse_args(["--demo", "--stir-path", "/opt/stir/python"])
    assert a.demo and a.stir_path == "/opt/stir/python" and a.path is None


def test_help_works_without_qt(capsys):
    with pytest.raises(SystemExit) as e:
        build_parser().parse_args(["-h"])
    assert e.value.code == 0 and "pet-projection-data-visualization" in capsys.readouterr().out


def test_theme_option():
    p = build_parser()
    assert p.parse_args([]).theme == "dark" and p.parse_args(["--theme", "light"]).theme == "light"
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
    assert re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?(\.dev\d+)?(\+[0-9A-Za-z.]+)?|\d+\.\d+(\.dev\d+)?(\+[0-9A-Za-z.]+)?",
                        __version__), __version__


def test_main_launches_with_restart_on_save(monkeypatch):
    """Only a viewer started from the command line may restart itself after the STIR setup."""
    import pet_projection_data_visualization.app as app
    from pet_projection_data_visualization.cli import main
    seen = {}
    monkeypatch.setattr(app, "launch", lambda *a, **k: seen.update(k, args=a) or 0)
    assert main(["--stir-path", "/s", "a.hs"]) == 0
    assert seen["args"] == ("a.hs",) and seen["stir_path"] == "/s" and seen["restart_on_save"] is True


def test_build_wires_the_stir_setup_into_the_view_model(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.app import build
    from pet_projection_data_visualization.stir_interface.stir_config import StirSetupActions
    _ = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    vm, win = build("/cli/stir", restart_on_save=True)
    try:
        service = vm._stir_service
        assert isinstance(service, StirSetupActions)
        assert service.stir_path == "/cli/stir" and service._restartable and service.initial_path() == "/cli/stir"
    finally:
        win.close()


@pytest.mark.parametrize("broken", ["app", "stir_interface.stir_config"])       # Qt, or already numpy
def test_main_undoes_a_restart_whose_library_path_breaks_the_viewer(monkeypatch, broken):
    import sys

    from pet_projection_data_visualization import cli
    from pet_projection_data_visualization.cli import main
    undone = []
    monkeypatch.setattr(cli, "restart_without_library_path", undone.append)
    monkeypatch.setitem(sys.modules, f"pet_projection_data_visualization.{broken}", None)     # its import fails
    with pytest.raises(ImportError):
        main(["a.hs"])
    assert undone == [["a.hs"]]


def test_the_packaged_app_has_no_setup_window(monkeypatch):
    pytest.importorskip("PySide6")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    import sys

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
    import subprocess
    import sys
    code = ("import sys\nsys.modules['numpy'] = sys.modules['PySide6'] = None\n"
            "import pet_projection_data_visualization.cli")
    subprocess.run([sys.executable, "-c", code], check=True)
