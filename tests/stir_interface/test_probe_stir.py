# SPDX-License-Identifier: Apache-2.0
"""``probe_stir``: the STIR status shown in the Data flyout (#36, phase 2). It finds ``stir`` the way
``import_stir`` would, without importing it."""

import importlib.util
import sys
import types

import pytest

from pet_projection_data_visualization.stir_interface import StirNotFoundError, probe_stir
from pet_projection_data_visualization.stir_interface.stir_config import save_path
from pet_projection_data_visualization.stir_interface.swig_gateway import ENV_VAR, import_stir


@pytest.fixture
def no_stir(monkeypatch):
    """No ``stir`` imported, none in the environment and no environment variable."""
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "stir" else real(name, *a))


def fake_stir_install(tmp_path):
    (tmp_path / "stir").mkdir()
    (tmp_path / "stir" / "__init__.py").write_text("raise RuntimeError('must not be imported')\n", encoding="utf-8")
    return tmp_path


def test_not_found_says_how_to_install(no_stir):
    ok, text = probe_stir()
    assert not ok and "not found" in text and "conda" in text and "--stir-path" in text


def test_found_in_the_explicit_path_without_importing_it(no_stir, tmp_path):
    ok, text = probe_stir(str(fake_stir_install(tmp_path)))
    assert ok and str(tmp_path) in text and "--stir-path" in text
    assert "stir" not in sys.modules


def test_found_through_the_environment_variable(no_stir, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(fake_stir_install(tmp_path)))
    ok, text = probe_stir()
    assert ok and f"${ENV_VAR}" in text


def test_a_missing_explicit_path_is_reported(no_stir, tmp_path):
    ok, text = probe_stir(str(tmp_path / "nowhere"))
    assert not ok and "does not exist" in text


def test_a_missing_environment_path_falls_back_like_import_stir(no_stir, tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(tmp_path / "nowhere"))
    ok, text = probe_stir()
    assert not ok and "not found" in text


def test_an_explicit_path_without_stir_is_final_but_the_variable_falls_back(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    package = tmp_path / "env" / "stir"
    spec = types.SimpleNamespace(origin=str(package / "__init__.py"), submodule_search_locations=None)
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: spec if name == "stir" else real(name, *a))
    ok, text = probe_stir(str(tmp_path))
    assert not ok and "--stir-path" in text  # import_stir looks nowhere else either
    monkeypatch.setenv(ENV_VAR, str(tmp_path))
    ok, text = probe_stir()
    assert ok and str(package) in text


def test_an_imported_stir_is_reported_where_it_was_loaded_from(monkeypatch, tmp_path):
    module = types.ModuleType("stir")
    module.__file__ = str(tmp_path / "python" / "stir" / "__init__.py")
    monkeypatch.setattr(module, "ProjData", object, raising=False)
    monkeypatch.setitem(sys.modules, "stir", module)
    ok, text = probe_stir(str(tmp_path / "other"))
    assert ok and f"loaded from {tmp_path / 'python'}" in text


def test_an_imported_module_that_is_not_stir_is_not_available(monkeypatch, tmp_path):
    module = types.ModuleType("stir")
    module.__file__ = str(tmp_path / "stir.py")
    monkeypatch.setitem(sys.modules, "stir", module)
    ok, text = probe_stir()
    assert not ok and "not the STIR library" in text and str(tmp_path) in text


def test_a_folder_named_stir_is_not_stir(tmp_path, monkeypatch):
    """Python finds any folder of that name as an empty namespace package."""
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    (tmp_path / "stir").mkdir()
    monkeypatch.setattr(sys, "path", [str(tmp_path)])
    for extra in (None, str(tmp_path)):
        ok, text = probe_stir(extra)
        assert not ok and "not found" in text
        with pytest.raises(StirNotFoundError, match="Could not import the 'stir' module"):
            import_stir(extra)
        assert "stir" not in sys.modules


def test_the_path_saved_by_the_setup_window_is_found(no_stir, tmp_path):
    prefix = tmp_path / "prefix"
    (prefix / "python").mkdir(parents=True)
    fake_stir_install(prefix / "python")
    save_path(str(prefix))
    ok, text = probe_stir()
    assert ok and str(prefix / "python") in text and "saved" in text


def test_a_stir_for_another_python_is_not_available(no_stir, tmp_path):
    fake_stir_install(tmp_path)
    (tmp_path / "stir" / "_stir.cpython-32-x86_64-linux-gnu.so").touch()
    ok, text = probe_stir(str(tmp_path))
    assert not ok and "for Python 3.2" in text
