# SPDX-License-Identifier: Apache-2.0
"""STIR lookup, the saved setting, the Test import and the restart, all without real STIR (fake ``stir``
packages in ``tmp_path``)."""

import importlib
import json
import os
import re
import subprocess
import sys
import types
import warnings
from collections.abc import Sequence
from pathlib import Path

import pytest

from helpers import NEEDS_LIB, Exec, fake_install, fake_stir, need, run_test
from pet_projection_data_visualization._library_path import (
    RESTART_MARKER,
    restart_command,
    restart_without_library_path,
)
from pet_projection_data_visualization.model import StirCheck, StirNotFoundError
from pet_projection_data_visualization.stir_interface import stir_config, swig_gateway
from pet_projection_data_visualization.stir_interface.child_runs import ChildRuns
from pet_projection_data_visualization.stir_interface.start_mark import MARK_FILE_NAME, remove_mark
from pet_projection_data_visualization.stir_interface.stir_config import (
    CONFIG_DIR_ENV_VAR,
    ENV_VAR,
    STIR_CONFIG_ENV_VAR,
    StirLocation,
    StirPathSource,
    StirSetupActions,
    build_library_env,
    can_restart,
    check_stir,
    config_dir,
    config_file_path,
    current_python,
    expand_home,
    extension_python_versions,
    find_stir_tables,
    load_saved_path,
    locate_stir,
    restart_for_saved_path,
    restart_viewer,
    save_path,
    saved_path_needs_library_path,
    stir_candidates,
    windows_dll_dirs,
)


# ---- config folder and file ----------------------------------------------------------------
def test_config_dir_follows_each_platform(tmp_path):
    home = tmp_path / "home"
    assert config_dir({}, "linux", home) == home / ".config" / "PETProjectionDataVisualization"
    assert config_dir({"XDG_CONFIG_HOME": "/x/cfg"}, "linux", home) == Path("/x/cfg/PETProjectionDataVisualization")
    assert config_dir({"XDG_CONFIG_HOME": "rel"}, "linux", home) == home / ".config" / "PETProjectionDataVisualization"
    assert config_dir({}, "darwin", home) == home / "Library" / "Application Support" / "PETProjectionDataVisualization"
    assert (
        config_dir({"APPDATA": str(tmp_path / "roam")}, "win32", home)
        == tmp_path / "roam" / "PETProjectionDataVisualization"
    )
    assert config_dir({}, "win32", home) == home / "AppData" / "Roaming" / "PETProjectionDataVisualization"
    assert config_dir({CONFIG_DIR_ENV_VAR: str(tmp_path / "o")}, "darwin", home) == tmp_path / "o"


def test_config_dir_checks_xdg_with_posix_rules_on_any_host(tmp_path):
    # The platform argument decides, not the host: on Windows, ntpath.isabs("/x") is False since Python 3.13
    # and ntpath.isabs("C:\\cfg") is True; XDG_CONFIG_HOME follows POSIX rules either way.
    home = tmp_path / "home"
    assert config_dir({"XDG_CONFIG_HOME": "/x/cfg"}, "linux", home) == Path("/x/cfg") / "PETProjectionDataVisualization"
    assert (
        config_dir({"XDG_CONFIG_HOME": "C:\\cfg"}, "linux", home) == home / ".config" / "PETProjectionDataVisualization"
    )


@pytest.fixture
def no_home(monkeypatch):
    """A user without a home folder, such as an unknown user in a container without ``$HOME``."""

    def fail(*_args):
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", fail)
    monkeypatch.setattr(Path, "expanduser", fail)
    for name in (CONFIG_DIR_ENV_VAR, "XDG_CONFIG_HOME", "APPDATA"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.usefixtures("no_home")
def test_the_config_folder_without_a_home_folder():
    assert config_dir({"XDG_CONFIG_HOME": "/x/cfg"}, "linux") == Path("/x/cfg/PETProjectionDataVisualization")
    assert config_dir({"APPDATA": "/roam"}, "win32") == Path("/roam/PETProjectionDataVisualization")
    for platform in ("linux", "darwin", "win32"):
        assert config_dir({}, platform) is None
    assert config_dir({CONFIG_DIR_ENV_VAR: "~/settings"}, "linux") is None


@pytest.mark.usefixtures("no_home")
def test_without_a_home_folder_nothing_is_saved():
    assert load_saved_path() is None
    assert not saved_path_needs_library_path()
    with pytest.raises(OSError, match="no home folder; set PET_PDV_CONFIG_DIR"):  # the setup window shows OSErrors
        save_path("/opt/stir")


def test_tests_use_a_private_config_folder(tmp_path):
    assert os.environ[CONFIG_DIR_ENV_VAR] in str(config_file_path())  # conftest: never the user's real file


def test_save_then_load_round_trip_keeps_other_settings(tmp_path):
    file = tmp_path / "sub" / "config.json"
    assert load_saved_path(file) is None
    file.parent.mkdir()
    file.write_text(json.dumps({"other": 1}), encoding="utf-8")
    assert save_path(str(tmp_path / "stir"), file) == file
    assert load_saved_path(file) == str(tmp_path / "stir")
    assert json.loads(file.read_text(encoding="utf-8"))["other"] == 1
    assert not list(file.parent.glob("*.tmp"))


def test_save_makes_the_path_absolute_and_creates_the_folder(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    file = tmp_path / "new" / "deeper" / "config.json"
    save_path("relative", file)
    assert load_saved_path(file) == str(tmp_path / "relative")


def test_default_config_file_is_used_without_an_argument():
    save_path("/opt/stir")
    assert load_saved_path() == str(Path("/opt/stir").absolute())


@pytest.mark.parametrize(("text", "match"), [("{not json", "not valid JSON"), ("[1, 2]", "not a JSON object")])
def test_a_broken_config_file_is_ignored_with_a_warning(tmp_path, text, match):
    file = tmp_path / "config.json"
    file.write_text(text, encoding="utf-8")
    with pytest.warns(RuntimeWarning, match=match):
        assert load_saved_path(file) is None
    with pytest.warns(RuntimeWarning):
        save_path("/opt/stir", file)  # overwritten with a valid file
    assert load_saved_path(file) == str(Path("/opt/stir").absolute())


def test_a_config_file_with_a_byte_order_mark_is_read(tmp_path):
    file = tmp_path / "config.json"
    file.write_text(json.dumps({"stir_path": "/opt/stír", "other": 1}, ensure_ascii=False), encoding="utf-8-sig")
    assert load_saved_path(file) == "/opt/stír"
    save_path("/opt/new", file)
    assert json.loads(file.read_text(encoding="utf-8"))["other"] == 1


def symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target)
    except OSError as exc:  # Windows without the right to make links
        pytest.skip(f"cannot make a symbolic link: {exc}")


@pytest.mark.parametrize("exists", [True, False])
def test_saving_through_a_link_writes_the_file_it_points_to(tmp_path, exists):
    target = tmp_path / "dotfiles" / "viewer.json"
    if exists:
        target.parent.mkdir()
        target.write_text(json.dumps({"other": 1}), encoding="utf-8")
    link = tmp_path / "config.json"
    symlink(link, Path("dotfiles") / "viewer.json")
    assert save_path("/opt/stir", link) == link
    assert link.is_symlink()
    saved = json.loads(target.read_text(encoding="utf-8"))
    assert saved["stir_path"] == str(Path("/opt/stir").absolute())
    assert saved.get("other") == (1 if exists else None)
    assert not list(tmp_path.rglob("*.tmp"))


def test_two_saves_at_the_same_moment_do_not_share_a_temporary_file(tmp_path, monkeypatch):
    file = tmp_path / "config.json"
    real_replace = Path.replace
    seen = []

    def replace_after_another_save(self, target):
        monkeypatch.setattr(Path, "replace", real_replace)
        save_path("/opt/second", file)  # another viewer saves between this one's write and swap
        seen.append(load_saved_path(file))
        return real_replace(self, target)

    monkeypatch.setattr(Path, "replace", replace_after_another_save)
    save_path("/opt/first", file)
    assert seen == [str(Path("/opt/second").absolute())]
    assert load_saved_path(file) == str(Path("/opt/first").absolute())
    assert [f.name for f in tmp_path.iterdir()] == ["config.json"]


def test_a_failed_save_keeps_the_old_file_and_leaves_no_temporary_file(tmp_path, monkeypatch):
    file = tmp_path / "config.json"
    save_path("/opt/old", file)

    def refuse(self, target):
        raise PermissionError("in use")

    monkeypatch.setattr(Path, "replace", refuse)
    with pytest.raises(PermissionError, match="in use"):  # the setup window shows it
        save_path("/opt/new", file)
    assert load_saved_path(file) == str(Path("/opt/old").absolute())
    assert [f.name for f in tmp_path.iterdir()] == ["config.json"]


def test_non_string_saved_value_is_ignored(tmp_path):
    file = tmp_path / "config.json"
    file.write_text(json.dumps({"stir_path": 3}), encoding="utf-8")
    assert load_saved_path(file) is None


# ---- locating stir in what the user gave -----------------------------------------------------
def test_locate_the_module_folder_itself(tmp_path):
    fake_install(tmp_path / "inst")
    assert locate_stir(str(tmp_path / "inst" / "python")) == StirLocation(
        str(tmp_path / "inst" / "python"), str(tmp_path / "inst")
    )


def test_locate_from_the_install_prefix(tmp_path):
    fake_install(tmp_path / "inst")
    assert locate_stir(str(tmp_path / "inst")) == StirLocation(
        str(tmp_path / "inst" / "python"), str(tmp_path / "inst")
    )


def test_locate_in_a_conda_environment(tmp_path):
    env = tmp_path / "envs" / "stir"
    site = env / "lib" / f"python{current_python()}" / "site-packages"
    fake_stir(site)
    assert locate_stir(str(env)) == StirLocation(str(site), str(env))
    assert locate_stir(str(site)) == StirLocation(str(site), str(env))  # site-packages chosen directly


def test_locate_in_a_windows_conda_environment(tmp_path):
    site = tmp_path / "env" / "Lib" / "site-packages"
    fake_stir(site)
    assert locate_stir(str(tmp_path / "env")) == StirLocation(str(site), str(tmp_path / "env"))
    assert locate_stir(str(site)).prefix == str(tmp_path / "env")


def test_locate_without_stir_takes_the_path_as_is(tmp_path):
    assert locate_stir(str(tmp_path / "x")) == StirLocation(str(tmp_path / "x"), str(tmp_path))


# ---- precedence ---------------------------------------------------------------------------
def test_candidates_are_the_env_var_then_the_saved_path(tmp_path):
    cli, env, saved = (fake_install(tmp_path / n) for n in ("cli", "env", "saved"))
    environ = {ENV_VAR: str(env)}
    assert [(c.location.prefix, c.source) for c in stir_candidates(None, environ, str(saved))] == [
        (str(env), StirPathSource.ENV),
        (str(saved), StirPathSource.CONFIG),
    ]
    assert [(c.location.prefix, c.source) for c in stir_candidates(str(cli), environ, str(saved))] == [
        (str(cli), StirPathSource.CLI)
    ]  # explicit: nothing else is tried
    assert stir_candidates(None, {}, None) == []


def test_blank_values_count_as_unset(tmp_path):
    saved = fake_install(tmp_path / "saved")
    assert [c.source for c in stir_candidates("  ", {ENV_VAR: ""}, str(saved))] == [StirPathSource.CONFIG]
    assert stir_candidates("", {ENV_VAR: " "}, " ") == []


def test_a_missing_cli_path_is_kept_so_the_import_can_report_it(tmp_path):
    (c,) = stir_candidates(str(tmp_path / "nope"), {}, None)
    assert c.source is StirPathSource.CLI and c.location.python_dir == str(tmp_path / "nope")


def test_missing_env_and_saved_paths_are_skipped_with_a_warning(tmp_path):
    saved = fake_install(tmp_path / "saved")
    with pytest.warns(RuntimeWarning, match=r"\$STIR_PYTHON_PATH"):
        (c,) = stir_candidates(None, {ENV_VAR: str(tmp_path / "gone")}, str(saved))
    assert c.source is StirPathSource.CONFIG
    with pytest.warns(RuntimeWarning, match="saved setting"):
        assert stir_candidates(None, {}, str(tmp_path / "gone")) == []


# ---- import_stir reads the saved setting ----------------------------------------------------
@pytest.fixture
def clean_stir(monkeypatch):
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.delenv(ENV_VAR, raising=False)
    # some CI jobs have the real STIR installed
    monkeypatch.setattr(sys, "path", [p for p in sys.path if not stir_config.has_stir(Path(p))])
    monkeypatch.setattr(swig_gateway, "_failed", {})
    monkeypatch.setenv(STIR_CONFIG_ENV_VAR, "")  # import_stir may set it: restored afterwards


def test_import_stir_uses_the_saved_path(tmp_path, clean_stir):
    save_path(str(fake_install(tmp_path / "inst", "MARK = 'saved'\n")))  # the prefix, not python/
    assert swig_gateway.import_stir().MARK == "saved"


def test_env_var_beats_the_saved_path(tmp_path, clean_stir, monkeypatch):
    save_path(str(fake_install(tmp_path / "saved", "MARK = 'saved'\n")))
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env", "MARK = 'env'\n")))
    assert swig_gateway.import_stir().MARK == "env"


def test_import_failure_names_where_it_looked(tmp_path, clean_stir):
    save_path(str(fake_install(tmp_path / "inst", "raise ImportError('libSTIR.so: cannot open')\n")))
    with pytest.raises(StirNotFoundError, match="saved setting") as e:
        swig_gateway.import_stir()
    assert "libSTIR.so" in str(e.value)


class DllHandle:
    """What os.add_dll_directory returns."""

    def __init__(self, folder, closed):
        self.close = lambda: closed.append(folder)


def test_windows_dll_folders_of_a_failed_stir_are_unregistered(tmp_path, clean_stir, monkeypatch):
    bad = fake_install(tmp_path / "bad", "raise ImportError('bad')\n")
    good = fake_install(tmp_path / "good")
    closed = []
    monkeypatch.setattr(swig_gateway.os, "add_dll_directory", lambda d: DllHandle(d, closed), raising=False)
    monkeypatch.setenv(ENV_VAR, str(bad))
    save_path(str(good))
    with pytest.warns(RuntimeWarning, match="bad"):
        swig_gateway.import_stir()
    assert closed == [str(bad / "lib")]


@pytest.mark.parametrize("source", ["cli", "env", "saved"])
def test_windows_dll_folders_are_registered_for_every_source(tmp_path, clean_stir, monkeypatch, source):
    inst = fake_install(tmp_path / "inst")
    (inst / "bin").mkdir()
    added = []
    monkeypatch.setattr(
        swig_gateway.os, "add_dll_directory", lambda d: added.append(d) or DllHandle(d, []), raising=False
    )
    cli = None
    if source == "cli":
        cli = str(inst / "python")
    elif source == "env":
        monkeypatch.setenv(ENV_VAR, str(inst))
    else:
        save_path(str(inst))
    swig_gateway.import_stir(cli)
    assert added == [str(inst / "bin"), str(inst / "lib")]


def test_windows_dll_dirs_include_condas_library_bin(tmp_path):
    (tmp_path / "Library" / "bin").mkdir(parents=True)
    assert windows_dll_dirs(StirLocation(str(tmp_path / "Lib" / "site-packages"), str(tmp_path))) == [
        str(tmp_path / "Library" / "bin")
    ]


# ---- a STIR that does not work gives way to one that does -------------------------------------
BROKEN = "raise ImportError('broken build')\n"


def test_a_broken_saved_path_does_not_block_the_environments_stir(tmp_path, clean_stir):
    save_path(str(fake_install(tmp_path / "saved", BROKEN)))
    sys.path.insert(0, str(fake_stir(tmp_path / "site", "MARK = 'environment'\n")))
    with pytest.warns(RuntimeWarning, match="saved setting.*broken build"):
        assert swig_gateway.import_stir().MARK == "environment"
    with warnings.catch_warnings():
        warnings.simplefilter("error")  # said once, not at every file
        assert swig_gateway.import_stir().MARK == "environment"


def test_a_stir_that_fails_in_another_way_gives_way_too(tmp_path, clean_stir):
    save_path(str(fake_install(tmp_path / "saved", "raise SystemError('bad ABI')\n")))
    sys.path.insert(0, str(fake_stir(tmp_path / "site", "MARK = 'environment'\n")))
    with pytest.warns(RuntimeWarning, match="bad ABI"):
        assert swig_gateway.import_stir().MARK == "environment"


def test_a_broken_env_var_does_not_block_the_saved_path(tmp_path, clean_stir, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env", BROKEN)))
    save_path(str(fake_install(tmp_path / "saved", "MARK = 'saved'\n")))
    with pytest.warns(RuntimeWarning, match=r"\$STIR_PYTHON_PATH.*broken build"):
        assert swig_gateway.import_stir().MARK == "saved"


def test_a_failed_import_does_not_shadow_the_next_one(tmp_path, clean_stir):
    bad, good = fake_install(tmp_path / "bad", BROKEN), fake_install(tmp_path / "good", "MARK = 'good'\n")
    sys.path.append(str(good / "python"))  # already there, behind the bad one
    before = list(sys.path)
    with pytest.raises(StirNotFoundError, match="broken build"):
        swig_gateway.import_stir(str(bad))
    assert sys.path == before and "stir" not in sys.modules
    assert swig_gateway.import_stir(str(good)).MARK == "good"


def test_stirs_folder_goes_behind_the_viewers_own_packages(tmp_path, clean_stir):
    before = list(sys.path)
    inst = fake_install(tmp_path / "inst")
    swig_gateway.import_stir(str(inst))
    assert sys.path == [*before, str(inst / "python")]


def test_a_stir_module_without_projdata_is_not_stir(tmp_path, clean_stir):
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "stir.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(StirNotFoundError, match="no ProjData"):
        swig_gateway.import_stir(str(tmp_path / "other"))
    assert "stir" not in sys.modules
    sys.path.insert(0, str(tmp_path / "other"))  # found by a plain ``import stir``: the message says where
    with pytest.raises(StirNotFoundError, match=re.escape(str(tmp_path / "other")) + ".*not the STIR library"):
        swig_gateway.import_stir()


@pytest.mark.parametrize("kind", ["file", "package", "bare folder", "made in memory"])
def test_another_module_called_stir_that_is_already_imported_is_explained(tmp_path, clean_stir, monkeypatch, kind):
    if kind == "file":
        (tmp_path / "stir.py").write_text("x = 1\n", encoding="utf-8")
    elif kind != "made in memory":
        (tmp_path / "stir").mkdir()
        if kind == "package":
            (tmp_path / "stir" / "__init__.py").write_text("x = 1\n", encoding="utf-8")
    sys.path.insert(0, str(tmp_path))
    other = types.ModuleType("stir") if kind == "made in memory" else importlib.import_module("stir")
    sys.modules.pop("stir", None)  # so that monkeypatch leaves nothing behind
    monkeypatch.setitem(sys.modules, "stir", other)
    with pytest.raises(ImportError, match="not the STIR library") as e:
        swig_gateway.import_stir()
    assert "Restart Python" in str(e.value)
    assert (str(tmp_path) in str(e.value)) == (kind != "made in memory")
    # no setup window for this: another STIR folder cannot replace the imported module
    assert not isinstance(e.value, StirNotFoundError)
    assert sys.modules["stir"] is other


def test_an_explicit_folder_without_stir_never_uses_another_stir(tmp_path, clean_stir):
    (tmp_path / "envs" / "stir").mkdir(parents=True)  # only a folder that is called stir
    sys.path.insert(0, str(fake_stir(tmp_path / "site")))
    with pytest.raises(StirNotFoundError, match="STIR isn't in this folder"):
        swig_gateway.import_stir(str(tmp_path / "envs"))


def test_a_stir_for_another_python_is_not_imported(tmp_path, clean_stir):
    fake_stir(tmp_path / "env" / "lib" / "python3.9" / "site-packages")
    with pytest.raises(StirNotFoundError, match=r"for Python 3\.9"):
        swig_gateway.import_stir(str(tmp_path / "env"))


def test_the_packaged_app_ignores_the_saved_path(tmp_path, clean_stir, monkeypatch):
    save_path(str(fake_install(tmp_path / "saved", "MARK = 'saved'\n")))
    sys.path.insert(0, str(fake_stir(tmp_path / "bundle", "MARK = 'bundled'\n")))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert swig_gateway.import_stir().MARK == "bundled"


def test_a_config_file_that_is_not_utf8_is_ignored(tmp_path, clean_stir):
    need(config_file_path()).write_bytes(json.dumps({"stir_path": "x"}).encode("utf-16"))
    sys.path.insert(0, str(fake_stir(tmp_path / "site", "MARK = 'environment'\n")))
    with pytest.warns(RuntimeWarning, match="cannot read the settings file"):
        assert swig_gateway.import_stir().MARK == "environment"


# ---- STIR's own tables --------------------------------------------------------------------
def tables(prefix: Path, version: str) -> Path:
    folder = prefix / "share" / f"STIR-{version}" / "config"
    folder.mkdir(parents=True)
    (folder / "radionuclide_info.json").write_text("{}", encoding="utf-8")
    return folder


def test_find_stir_tables_takes_the_newest_version(tmp_path):
    assert find_stir_tables(str(tmp_path)) is None
    tables(tmp_path, "6.5")
    newest = tables(tmp_path, "6.10")
    (tmp_path / "share" / "STIR-7.0" / "config").mkdir(parents=True)  # no tables in it
    assert find_stir_tables(str(tmp_path)) == str(newest)


def test_find_stir_tables_looks_in_condas_library_folder_on_windows(tmp_path):
    older = tables(tmp_path / "Library", "6.4")
    assert find_stir_tables(str(tmp_path)) == str(older)
    newest = tables(tmp_path / "Library", "6.5")
    tables(tmp_path, "6.3")
    assert find_stir_tables(str(tmp_path)) == str(newest)


def test_import_stir_points_stir_at_its_tables(tmp_path, clean_stir, monkeypatch):
    inst = fake_install(tmp_path / "inst")
    folder = tables(inst, "6.5")
    monkeypatch.chdir(folder)  # unset, and a table in the current folder
    for value in ("", str(tmp_path / "stale")):
        monkeypatch.setenv(STIR_CONFIG_ENV_VAR, value)
        swig_gateway.import_stir(str(inst))
        assert os.environ[STIR_CONFIG_ENV_VAR] == str(folder)


def test_tables_are_found_for_a_stir_that_is_a_single_module(tmp_path, clean_stir):
    site = tmp_path / "env" / "lib" / f"python{current_python()}" / "site-packages"  # older conda-forge STIR
    site.mkdir(parents=True)
    (site / "stir.py").write_text("class ProjData: pass\n", encoding="utf-8")
    folder = tables(tmp_path / "env", "6.3")
    swig_gateway.import_stir(str(tmp_path / "env"))
    assert os.environ[STIR_CONFIG_ENV_VAR] == str(folder)


def test_a_valid_stir_config_dir_of_the_user_is_kept(tmp_path, clean_stir, monkeypatch):
    own = tables(tmp_path / "own", "6.5")
    monkeypatch.setenv(STIR_CONFIG_ENV_VAR, str(own))
    inst = fake_install(tmp_path / "inst")
    tables(inst, "6.6")
    swig_gateway.import_stir(str(inst))
    assert os.environ[STIR_CONFIG_ENV_VAR] == str(own)


# ---- environment for a new process -----------------------------------------------------------
@pytest.mark.parametrize(("platform", "var"), [("linux", "LD_LIBRARY_PATH"), ("darwin", "DYLD_LIBRARY_PATH")])
def test_build_library_env_sets_only_the_library_path(tmp_path, platform, var):
    inst = fake_install(tmp_path / "inst")
    environ = {var: os.pathsep.join(["/old", str(inst / "lib")]), "PYTHONPATH": "/pp", "X": "1"}
    given = dict(environ)
    env = build_library_env(locate_stir(str(inst)), environ, platform)
    # first, and not twice; PYTHONPATH untouched: STIR's folder may hold another numpy and PySide6
    assert env == {var: os.pathsep.join([str(inst / "lib"), "/old"]), "PYTHONPATH": "/pp", "X": "1"}
    assert environ == given


# ---- the Test button -------------------------------------------------------------------------
def test_check_reports_success_with_where_stir_was_found(tmp_path):
    inst = fake_install(tmp_path / "inst")
    r = check_stir(str(inst))
    assert r.ok and not r.version_mismatch and str(inst / "python" / "stir") in r.message


@pytest.mark.parametrize(("path", "match"), [("", "Choose the folder"), ("   ", "Choose the folder")])
def test_check_needs_a_path(path, match):
    r = check_stir(path)
    assert not r.ok and match in r.message


def test_check_reports_a_missing_folder_and_a_folder_without_stir(tmp_path):
    assert "doesn't exist" in check_stir(str(tmp_path / "nope")).message
    assert "doesn't exist" in check_stir(str(tmp_path / "null\0character")).message
    r = check_stir(str(tmp_path))
    assert not r.ok and "STIR isn't in this folder" in r.message


@pytest.mark.parametrize("tail", ["x" * 300, "/".join(["folder"] * 1000)], ids=["name", "whole path"])
def test_a_path_that_is_too_long_is_reported(tmp_path, tail):
    path = f"{tmp_path}/{tail}"
    actions = StirSetupActions(config_file=tmp_path / "config.json")
    r = run_test(actions, path)
    # Windows does not tell such a path from a missing folder
    assert not r.ok and ("doesn't exist" if sys.platform == "win32" else "This path is too long") in r.message
    assert actions.apply(path, "scan.hs") is None
    with pytest.warns(RuntimeWarning, match="is not a directory"):
        assert stir_candidates(None, {}, path) == []


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="every folder can be read")
def test_a_folder_that_may_not_be_read_is_reported(tmp_path):
    folder = tmp_path / "private"
    folder.mkdir(mode=0)
    try:
        r = check_stir(str(folder))
    finally:
        folder.chmod(0o700)  # so that pytest can remove it
    assert not r.ok and "STIR isn't in this folder" in r.message


def test_check_reports_the_import_error(tmp_path):
    inst = fake_install(tmp_path / "inst", "raise ImportError('libstir_buildblock.so: cannot open shared object')\n")
    r = check_stir(str(inst))
    assert not r.ok and not r.version_mismatch and "libstir_buildblock.so" in r.message


def test_check_detects_a_python_version_mismatch_from_the_extension_name(tmp_path):
    inst = fake_install(tmp_path / "inst")
    other = "3.9" if current_python() != "3.9" else "3.10"
    (inst / "python" / "stir" / f"_stir.cpython-{other.replace('.', '')}-x86_64-linux-gnu.so").write_bytes(b"")
    assert extension_python_versions(str(inst / "python")) == {other}
    r = check_stir(str(inst))
    assert not r.ok and r.version_mismatch and f"Python {other}" in r.message and current_python() in r.message


def test_a_matching_extension_tag_is_not_a_mismatch(tmp_path):
    inst = fake_install(tmp_path / "inst")
    tag = current_python().replace(".", "")
    (inst / "python" / f"_stir.cp{tag}-win_amd64.pyd").write_bytes(b"")
    assert check_stir(str(inst)).ok


def test_check_detects_a_python_version_mismatch_from_the_error(tmp_path):
    inst = fake_install(
        tmp_path / "inst", "raise ImportError('Module use of python39.dll conflicts with this version of Python.')\n"
    )
    r = check_stir(str(inst))
    assert not r.ok and r.version_mismatch and "doesn't match the viewer's Python" in r.message


def test_check_reports_a_test_that_cannot_run(tmp_path):
    r = check_stir(str(fake_install(tmp_path / "inst")), python=str(tmp_path / "no-python"))
    assert not r.ok and "Couldn't test STIR" in r.message


def test_check_does_not_import_stir_here(tmp_path, clean_stir):
    check_stir(str(fake_install(tmp_path / "inst")))
    assert "stir" not in sys.modules


def test_check_refuses_a_folder_that_only_contains_one_called_stir(tmp_path):
    fake_stir(tmp_path / "envs" / "stir" / "lib" / f"python{current_python()}" / "site-packages")
    r = check_stir(str(tmp_path / "envs"))  # the parent of a conda environment named stir
    assert not r.ok and "STIR isn't in this folder" in r.message
    assert check_stir(str(tmp_path / "envs" / "stir")).ok


def test_check_refuses_a_module_that_is_not_stir(tmp_path):
    (tmp_path / "stir.py").write_text("x = 1\n", encoding="utf-8")
    r = check_stir(str(tmp_path))
    assert not r.ok and "no ProjData" in r.message


def test_check_reports_a_conda_environment_of_another_python(tmp_path):
    fake_stir(tmp_path / "env" / "lib" / "python3.9" / "site-packages")
    r = check_stir(str(tmp_path / "env"))
    assert not r.ok and r.version_mismatch and "Python 3.9" in r.message


def test_condas_short_link_to_its_python_folder_is_not_taken_for_a_version(tmp_path):
    other = "3.12" if current_python() != "3.12" else "3.13"
    fake_stir(tmp_path / "env" / "lib" / f"python{other}" / "site-packages")
    link = tmp_path / "env" / "lib" / "python3.1"
    symlink(link, Path(f"python{other}"))
    for chosen in (tmp_path / "env", link / "site-packages"):
        r = check_stir(str(chosen))
        assert r.version_mismatch and f"This STIR is for Python {other}," in r.message


def test_a_link_to_an_install_prefix_named_after_a_python_says_nothing_about_the_version(tmp_path):
    fake_install(tmp_path / "python3.9")
    symlink(tmp_path / "stir", tmp_path / "python3.9")
    assert check_stir(str(tmp_path / "stir")).ok


def test_check_works_for_a_folder_outside_the_code_page(tmp_path):
    inst = fake_install(tmp_path / "\u0141ukasz")
    r = check_stir(str(inst), {**os.environ, "PYTHONIOENCODING": "cp1252"})
    assert r.ok and "\u0141ukasz" in r.message


def test_check_does_not_import_from_the_current_folder(tmp_path, monkeypatch):
    (tmp_path / "numpy.py").write_text("raise SystemExit('ran numpy.py from the current folder')\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert check_stir(str(fake_install(tmp_path / "inst"))).ok


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")
def test_check_says_when_the_library_path_is_needed(tmp_path, monkeypatch):
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ())
    r = check_stir(str(fake_install(tmp_path / "needs", NEEDS_LIB)))
    assert r.ok and r.needs_library_path
    # a viewer that was itself restarted with that path must still say so, for the next start
    lib = str(tmp_path / "needs" / "lib")
    var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
    r = check_stir(str(tmp_path / "needs"), {**os.environ, var: lib, RESTART_MARKER: lib})
    assert r.ok and r.needs_library_path
    r = check_stir(str(fake_install(tmp_path / "plain")))
    assert r.ok and not r.needs_library_path


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")
@pytest.mark.parametrize(
    ("failure", "shown"),
    [
        ("raise ImportError('undefined symbol: qt')", "undefined symbol: qt"),
        ("os._exit(134)", "exit status 134"),  # Qt aborts like this
    ],
)
def test_check_refuses_a_library_path_that_breaks_the_viewer(tmp_path, monkeypatch, failure, shown):
    inst = fake_install(tmp_path / "inst", NEEDS_LIB)
    (tmp_path / "mods").mkdir()
    # a module of the viewer that does not load with STIR's library folder, like Qt with another Qt's libraries
    (tmp_path / "mods" / "viewer_part.py").write_text(
        # the exact folder: the user's own library path may hold another STIR, such as .../stir-install/lib
        f"import os\nlib = {str(inst / 'lib')!r}\n"
        "if lib in os.environ.get('LD_LIBRARY_PATH', '') + os.environ.get('DYLD_LIBRARY_PATH', ''):\n"
        f"    {failure}\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ("viewer_part",))
    r = check_stir(str(inst), {**os.environ, "PYTHONPATH": str(tmp_path / "mods")})
    assert not r.ok and "viewer can't run with that folder" in r.message and shown in r.message
    assert "libstir.so: cannot open shared object file" in r.message  # why STIR did not load in the first place


def test_check_registers_the_dll_folders_of_a_windows_conda_environment(tmp_path, monkeypatch):
    env = tmp_path / "env"
    (env / "Library" / "bin").mkdir(parents=True)
    # like Windows, this STIR loads only once the folder with its DLLs is registered
    fake_stir(
        env / "Lib" / "site-packages",
        "import os\nif not any(d.endswith(os.path.join('Library', 'bin')) for d in os.dll_folders):\n"
        "    raise ImportError('DLL load failed while importing _stir')\n",
    )
    # a viewer module that gives the child process, on every system, a stand-in for Windows' function
    (tmp_path / "mods").mkdir()
    (tmp_path / "mods" / "stand_in.py").write_text(
        "import os\nos.dll_folders = []\nos.add_dll_directory = os.dll_folders.append\n", encoding="utf-8"
    )
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ("stand_in",))
    r = check_stir(str(env), {**os.environ, "PYTHONPATH": str(tmp_path / "mods")}, "win32")
    assert r.ok, r.message


def test_check_does_not_try_a_library_path_on_windows(tmp_path, monkeypatch):
    commands = []

    def failed(command, **_):
        commands.append(command)
        return subprocess.CompletedProcess(command, 1, "", "ImportError: DLL load failed while importing _stir")

    monkeypatch.setattr(ChildRuns, "run", staticmethod(failed))
    r = check_stir(str(fake_install(tmp_path / "inst")), {}, "win32")
    assert not r.ok and not r.needs_library_path and "DLL load failed" in r.message
    assert len(commands) == 1  # a new viewer with another library path would not help there


# ---- restart ---------------------------------------------------------------------------------
def test_restart_only_on_linux_and_macos_and_only_once_per_library_folder(tmp_path, monkeypatch):
    a, b = (locate_stir(str(fake_install(tmp_path / n))) for n in "ab")
    assert can_restart(a, {}, "linux") and can_restart(a, {}, "darwin")
    assert not can_restart(a, {}, "win32")
    restarted = {RESTART_MARKER: str(tmp_path / "a" / "lib")}
    assert not can_restart(a, restarted, "linux")
    assert can_restart(b, restarted, "linux")  # another STIR may still need its own restart
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert not can_restart(a, {}, "linux")


def test_restart_command(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert restart_command(["--", "a.hs"], "/py") == [
        "/py",
        "-P",
        "-m",
        "pet_projection_data_visualization",
        "--",
        "a.hs",
    ]
    monkeypatch.chdir(Path(stir_config.__file__).resolve().parents[2])  # run from the source folder
    assert restart_command([], "/py") == ["/py", "-m", "pet_projection_data_visualization"]


def test_the_restart_command_ignores_python_files_in_the_current_folder(tmp_path, monkeypatch):
    for name in ("numpy", "argparse"):
        (tmp_path / f"{name}.py").write_text(
            "raise SystemExit('ran a file from the current folder')\n", encoding="utf-8"
        )
    monkeypatch.chdir(tmp_path)
    out = subprocess.run(restart_command(["--version"]), check=False, capture_output=True, text=True, cwd=tmp_path)
    assert out.returncode == 0 and "current folder" not in out.stdout + out.stderr


@pytest.mark.parametrize(("platform", "var"), [("linux", "LD_LIBRARY_PATH"), ("darwin", "DYLD_LIBRARY_PATH")])
def test_restart_execs_once_with_the_library_path(tmp_path, monkeypatch, platform, var):
    monkeypatch.chdir(tmp_path)
    inst = fake_install(tmp_path / "inst")
    run = Exec()
    assert restart_viewer(locate_stir(str(inst)), ["--", "a.hs"], {"HOME": "/h"}, platform, python="/py", exec_fn=run)
    ((exe, argv, env),) = run.calls
    assert exe == "/py" and argv == restart_command(["--", "a.hs"], "/py")
    assert env == {"HOME": "/h", var: str(inst / "lib"), RESTART_MARKER: str(inst / "lib")}
    # the restarted viewer has the marker: it does not restart for the same folders again
    assert not restart_viewer(locate_stir(str(inst)), ["a.hs"], env, platform, exec_fn=run)
    assert len(run.calls) == 1


def test_no_restart_on_windows(tmp_path):
    run = Exec()
    assert not restart_viewer(locate_stir(str(fake_install(tmp_path / "i"))), [], {}, "win32", exec_fn=run)
    assert run.calls == []


def test_a_later_start_restarts_for_a_saved_path_that_needs_the_library_path(tmp_path):
    inst, file, run = fake_install(tmp_path / "inst"), tmp_path / "c.json", Exec()
    save_path(str(inst), file)
    assert not saved_path_needs_library_path(file)
    restart_for_saved_path(["a.hs"], None, {}, "linux", file, run)
    assert not run.calls  # not needed
    save_path(str(inst), file, needs_library_path=True)
    assert restart_for_saved_path(["a.hs"], None, {}, "linux", file, run) is None
    ((_, argv, env),) = run.calls
    assert argv[-1] == "a.hs" and env["LD_LIBRARY_PATH"] == str(inst / "lib")
    # not again in the restarted viewer, not on Windows, and not when another STIR is asked for
    other = fake_install(tmp_path / "other")
    assert not restart_for_saved_path([], None, env, "linux", file, run)
    assert not restart_for_saved_path([], None, {"LD_LIBRARY_PATH": str(inst / "lib")}, "linux", file, run)
    assert not restart_for_saved_path([], None, {}, "win32", file, run)
    assert not restart_for_saved_path([], str(other), {}, "linux", file, run)
    # (the whole environment: this one is tried in a child, and Python needs more than that on Windows)
    assert not restart_for_saved_path([], None, {**os.environ, ENV_VAR: str(other)}, "linux", file, run)
    assert len(run.calls) == 1


def test_a_later_start_restarts_although_the_env_var_is_set(tmp_path):
    inst, file = fake_install(tmp_path / "inst"), tmp_path / "c.json"
    save_path(str(inst), file, needs_library_path=True)
    broken = fake_install(tmp_path / "broken", BROKEN)
    for value in (inst / "python", broken):  # the same STIR, and one that does not work
        run = Exec()
        remove_mark(file.with_name(MARK_FILE_NAME))  # as the restarted viewer does
        restart_for_saved_path([], None, {**os.environ, ENV_VAR: str(value)}, "linux", file, run)
        assert run.calls[0][2]["LD_LIBRARY_PATH"].split(os.pathsep)[0] == str(inst / "lib")


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")
def test_a_later_start_restarts_for_the_env_vars_stir_if_that_needs_it(tmp_path, monkeypatch):
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ())
    saved, env, file = fake_install(tmp_path / "saved"), fake_install(tmp_path / "env", NEEDS_LIB), tmp_path / "c.json"
    save_path(str(saved), file, needs_library_path=True)
    run = Exec()
    restart_for_saved_path([], None, {**os.environ, ENV_VAR: str(env)}, None, file, run)
    assert run.calls[0][2][RESTART_MARKER] == str(env / "lib")


def test_a_restart_for_another_stir_drops_the_folders_of_the_first(tmp_path):
    a, b = (fake_install(tmp_path / n) for n in "ab")
    run = Exec()
    environ = {"LD_LIBRARY_PATH": os.pathsep.join([str(a / "lib"), "/own"]), RESTART_MARKER: str(a / "lib")}
    assert restart_viewer(locate_stir(str(b)), [], environ, "linux", exec_fn=run)
    assert run.calls[0][2] == {
        "LD_LIBRARY_PATH": os.pathsep.join([str(b / "lib"), "/own"]),
        RESTART_MARKER: str(b / "lib"),
    }


def test_a_restart_that_breaks_the_viewer_is_undone_once(tmp_path):
    lib = str(tmp_path / "lib")
    run = Exec()
    broken = {"LD_LIBRARY_PATH": os.pathsep.join([lib, "/own"]), RESTART_MARKER: lib}
    assert restart_without_library_path(["a.hs"], broken, "linux", run)
    ((_, argv, env),) = run.calls
    assert argv[-1] == "a.hs" and env == {"LD_LIBRARY_PATH": "/own", RESTART_MARKER: lib}
    assert not restart_without_library_path(["a.hs"], env, "linux", run)
    assert not restart_without_library_path(["a.hs"], {"LD_LIBRARY_PATH": lib}, "linux", run)  # the user's own
    assert len(run.calls) == 1


# ---- the actions behind the setup window ---------------------------------------------------
def test_actions_initial_path_follows_the_precedence(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV_VAR, raising=False)
    file = tmp_path / "c.json"
    assert StirSetupActions(config_file=file).initial_path() == ""
    save_path("/saved", file)
    assert StirSetupActions(config_file=file).initial_path() == str(Path("/saved").absolute())
    monkeypatch.setenv(ENV_VAR, "/env")
    assert StirSetupActions(config_file=file).initial_path() == "/env"
    assert StirSetupActions("/cli", config_file=file).initial_path() == "/cli"


def needs_library_path(monkeypatch):
    monkeypatch.setattr(stir_config, "check_stir", lambda path, **_: StirCheck(True, "fine", needs_library_path=True))


def test_actions_test_save_and_apply_with_restart(tmp_path, monkeypatch):
    needs_library_path(monkeypatch)
    inst = fake_install(tmp_path / "inst")
    restarts = []
    actions = StirSetupActions(
        "/wrong",
        theme="light",
        restartable=True,
        config_file=tmp_path / "c.json",
        restart=lambda loc, args: restarts.append((loc, args)) or True,
    )
    assert run_test(actions, str(inst)).ok
    assert actions.save(str(inst)) == str(tmp_path / "c.json")
    assert load_saved_path(tmp_path / "c.json") == str(inst)
    assert saved_path_needs_library_path(tmp_path / "c.json")
    assert actions.apply(str(inst), "-odd name.hs") is None
    assert actions.stir_path == str(inst)  # used from now on, above the wrong --stir-path
    ((loc, args),) = restarts
    assert loc == locate_stir(str(inst))
    assert args == ["--stir-path", str(inst), "--theme", "light", "--", "-odd name.hs"]


def test_actions_take_a_path_in_the_home_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    needs_library_path(monkeypatch)
    monkeypatch.setenv("HOME", str(tmp_path))  # POSIX
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
    inst = str(fake_install(tmp_path / "inst"))
    restarts = list[Sequence[str]]()
    actions = StirSetupActions(
        restartable=True, config_file=tmp_path / "c.json", restart=lambda _loc, args: restarts.append(args) or True
    )
    typed = str(Path("~") / "inst")
    assert run_test(actions, typed).ok
    actions.save(typed)
    assert load_saved_path(tmp_path / "c.json") == inst and saved_path_needs_library_path(tmp_path / "c.json")
    assert actions.apply(typed, "a.hs") is None
    assert actions.stir_path == inst and restarts == [["--stir-path", inst, "--", "a.hs"]]


def test_expand_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HOME", str(tmp_path))  # POSIX
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows
    assert Path(expand_home("~/a b.hs")) == tmp_path / "a b.hs"
    assert expand_home("~no-such-user-here/x.hs") == "~no-such-user-here/x.hs"  # kept, not an error
    assert expand_home("data/../x.hs") == "data/../x.hs"


def test_a_restart_keeps_the_cache_size(tmp_path, monkeypatch):
    from pet_projection_data_visualization.cli import build_parser

    needs_library_path(monkeypatch)
    inst = fake_install(tmp_path / "inst")
    for mib in (0, 256):
        restarts = []
        actions = StirSetupActions(
            None,
            restartable=True,
            config_file=tmp_path / "c.json",
            cache_mib=mib,
            restart=lambda loc, args, restarts=restarts: restarts.append(args) or True,
        )
        assert run_test(actions, str(inst)).ok
        assert actions.apply(str(inst), "a.hs") is None
        parsed = build_parser().parse_args(restarts[0])
        assert parsed.cache_size == mib and parsed.path == "a.hs"


def test_actions_apply_does_not_restart_when_the_library_path_is_not_needed(tmp_path):
    inst, restarts = fake_install(tmp_path / "inst"), []
    actions = StirSetupActions(
        None, restartable=True, restart=lambda *a: restarts.append(a) or True, config_file=tmp_path / "c.json"
    )
    assert run_test(actions, str(inst)).ok
    actions.save(str(inst))
    assert actions.apply(str(inst), "a.hs") is None
    assert actions.stir_path == str(inst) and restarts == []
    assert not saved_path_needs_library_path(tmp_path / "c.json")


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")
def test_actions_apply_loads_directly_when_the_library_path_is_already_set(tmp_path, monkeypatch):
    needs_library_path(monkeypatch)
    inst = fake_install(tmp_path / "inst")
    monkeypatch.setenv(stir_config.library_path_var(), str(inst / "lib"))
    actions = StirSetupActions(None, restartable=True, restart=lambda *a: pytest.fail("no restart needed"))
    run_test(actions, str(inst))
    assert actions.apply(str(inst), "a.hs") is None


@pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")
def test_actions_apply_restarts_without_the_folders_of_the_stir_used_before(tmp_path, monkeypatch):
    inst, undone = fake_install(tmp_path / "inst"), []
    actions = StirSetupActions(None, restartable=True, restart_without=lambda args: undone.append(args) or True)
    actions.apply(str(inst), "a.hs")
    assert undone == []  # not a restarted viewer
    monkeypatch.setenv(stir_config.library_path_var(), "/a/lib")
    monkeypatch.setenv(RESTART_MARKER, "/a/lib")
    actions.apply(str(inst), "a.hs")
    assert undone == [["--stir-path", str(inst), "--", "a.hs"]]


def test_actions_apply_says_what_to_do_where_a_restart_is_not_possible(tmp_path, monkeypatch):
    needs_library_path(monkeypatch)
    inst = fake_install(tmp_path / "inst")
    for restartable in (False, True):  # launch(), and a viewer that restarted before
        actions = StirSetupActions(None, restartable=restartable, restart=lambda *a: False)
        run_test(actions, str(inst))
        todo = need(actions.apply(str(inst), "a.hs"))
        assert "LIBRARY_PATH" in todo and str(inst / "lib") in todo


def test_restarted_args_parse_back_to_the_same_launch(tmp_path):
    from pet_projection_data_visualization.cli import build_parser

    a = build_parser().parse_args(["--stir-path", "/s", "--theme", "light", "--", "-odd.hs"])
    assert (a.path, a.stir_path, a.theme) == ("-odd.hs", "/s", "light")
