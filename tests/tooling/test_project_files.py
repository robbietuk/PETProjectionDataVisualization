# SPDX-License-Identifier: Apache-2.0
"""Licence and header hygiene for the standalone project."""

import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
PY_FILES = [
    p
    for d in ("src", "tests", "scripts", "packaging", "lint")
    for p in (ROOT / d).rglob("*.py")
    if p.name != "_version.py"
]


def test_every_python_file_has_an_spdx_line_and_no_stir_header():
    assert PY_FILES
    for p in PY_FILES:
        head = "\n".join(p.read_text(encoding="utf-8").splitlines()[:5])
        assert "SPDX-License-Identifier: Apache-2.0" in head, p
        assert "Part of STIR" not in head, p


def test_licence_files_exist_and_are_declared():
    assert "Apache License" in (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert (ROOT / "NOTICE").is_file()
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'license = "Apache-2.0"' in pyproject and '"LICENSE"' in pyproject


def test_package_is_marked_as_typed():
    """PEP 561: ``py.typed`` makes type checkers use the package's own annotations (the wheel ships it)."""
    assert (ROOT / "src" / "pet_projection_data_visualization" / "py.typed").is_file()


def test_version_stub_is_not_shipped_in_the_wheel():
    """``_version.pyi`` is for checkouts without the generated ``_version.py``. In the wheel it would shadow the
    real, fully typed ``_version.py`` for type checkers (``py.typed``), hiding ``version_tuple``, ``commit_id``..."""
    import tomllib

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    wheel = pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert "/src/pet_projection_data_visualization/_version.pyi" in wheel.get("exclude", [])


@pytest.mark.skipif(not (ROOT / "uv.lock").is_file(), reason="the sdist does not ship uv.lock")
def test_lock_file_never_gives_python_311_the_pyside6_that_aborts_it():
    """PySide6 6.12 and Python < 3.12: see _refcount_guard.py."""
    import tomllib

    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    package = next(p for p in lock["package"] if p["name"] == "petprojectiondatavisualization")
    pyside6 = {d["marker"]: d["version"] for d in package["dependencies"] if d["name"] == "pyside6"}
    assert set(pyside6) == {"python_full_version < '3.12'", "python_full_version >= '3.12'"}
    assert not pyside6["python_full_version < '3.12'"].startswith("6.12.")


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="the sdist does not ship .vscode/")
class TestVSCodeLauncher:
    @staticmethod
    def _read(name):
        return json.loads((ROOT / ".vscode" / name).read_text(encoding="utf-8"))

    def test_configurations_run_the_viewer_and_pytest(self):
        configs = {c["name"]: c for c in self._read("launch.json")["configurations"]}
        viewer = "pet_projection_data_visualization"
        assert {name: (c["module"], c["args"]) for name, c in configs.items()} == {
            "Viewer: demo data": (viewer, ["--demo"]),
            "Viewer: pick a file": (viewer, ["${input:projDataFile}"]),
            "Pytest: current file": ("pytest", ["-q", "${file}"]),
        }
        assert {c["type"] for c in configs.values()} == {"debugpy"}

    def test_only_pytest_runs_offscreen(self):
        """The viewer configurations have to open real windows."""
        envs = {c["name"]: c.get("env") for c in self._read("launch.json")["configurations"]}
        assert envs.pop("Pytest: current file") == {"QT_QPA_PLATFORM": "offscreen"}
        assert set(envs.values()) == {None}

    def test_the_selected_interpreter_is_used(self):
        """A fixed path such as ``.venv/bin/python`` does not exist on Windows or in a conda set-up."""
        for config in self._read("launch.json")["configurations"]:
            assert not {"python", "pythonPath"} & config.keys(), config["name"]

    def test_the_file_prompt_is_defined_and_names_the_file_types(self):
        (prompt,) = self._read("launch.json")["inputs"]
        assert prompt["id"] == "projDataFile" and prompt["type"] == "promptString"
        assert all(suffix in prompt["description"] for suffix in (".hs", ".npy", ".npz"))

    def test_the_python_extensions_are_recommended(self):
        assert self._read("extensions.json")["recommendations"] == ["ms-python.python", "ms-python.debugpy"]


@pytest.mark.skipif(not (ROOT / "recipe").is_dir(), reason="the sdist does not ship recipe/")
def test_conda_recipe_asks_for_the_same_versions_as_pyproject():
    """The recipe has one list for all Python versions, so it needs every limit that pyproject.toml sets on a
    dependency for any of them (the Python version itself is not compared). Otherwise conda installs a version
    that the recipe's own ``pip check`` refuses."""
    import tomllib

    from packaging.requirements import Requirement
    from packaging.specifiers import SpecifierSet

    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    wanted: dict[str, SpecifierSet] = {}
    for requirement in map(Requirement, pyproject["project"]["dependencies"]):
        name = requirement.name.lower()
        wanted[name] = wanted.get(name, SpecifierSet()) & requirement.specifier

    recipe = (ROOT / "recipe" / "recipe.yaml").read_text(encoding="utf-8")
    run = recipe.split("\n  run:\n", 1)[1].split("\ntests:", 1)[0]
    lines = [line.strip().removeprefix("- ") for line in run.splitlines() if line.strip().startswith("- ")]
    listed = {name: limits for name, _, limits in (line.partition(" ") for line in lines)}
    assert set(listed) == {*wanted, "python", "stir"}
    assert {name: SpecifierSet(listed[name]) for name in wanted} == wanted
