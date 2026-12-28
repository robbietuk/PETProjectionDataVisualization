# SPDX-License-Identifier: Apache-2.0
"""A STIR that needs its library folder, tested in a viewer whose user has already set the library path (#329)."""

import os
import sys

import pytest

from helpers import NEEDS_LIB, fake_install
from pet_projection_data_visualization.stir_interface import stir_config
from pet_projection_data_visualization.stir_interface.stir_config import (
    StirSetupActions,
    check_stir,
    restart_for_saved_path,
    save_path,
)

pytestmark = pytest.mark.skipif(sys.platform.startswith("win"), reason="Windows does not use a library path")


@pytest.fixture(autouse=True)
def no_viewer_modules(monkeypatch):
    monkeypatch.setattr(stir_config, "VIEWER_MODULES", ())  # quicker: they are not what is tested here


@pytest.mark.parametrize("tail", ["", "/"])  # typed with a slash at the end, too
def test_check_says_that_a_library_path_the_user_has_set_is_needed(tmp_path, monkeypatch, tail):
    var = stir_config.library_path_var()
    needs_anywhere = NEEDS_LIB.replace("if lib not in", "if lib not in [p.rstrip('/') for p in").replace(
        "split(os.pathsep):", "split(os.pathsep)]:"
    )
    for name, body, needed in (("needs", needs_anywhere, True), ("plain", "", False)):
        inst = fake_install(tmp_path / name, body)
        (inst / "lib64").mkdir()  # often there as well; the user has set only lib
        r = check_stir(str(inst), {**os.environ, var: os.pathsep.join(["/own", f"{inst / 'lib'}{tail}"])})
        assert r.ok and r.needs_library_path is needed and r.library_path_is_set is needed


def test_a_stir_saved_with_the_users_library_path_works_now_and_at_a_later_start(tmp_path, monkeypatch):
    inst, file, run = fake_install(tmp_path / "inst", NEEDS_LIB), tmp_path / "c.json", list[object]()
    (inst / "lib64").mkdir()
    monkeypatch.setenv(stir_config.library_path_var(), str(inst / "lib"))
    actions = StirSetupActions(config_file=file, restart=lambda *_: pytest.fail("no restart needed"), restartable=True)
    assert actions.test(str(inst)).ok
    actions.save(str(inst))
    assert actions.apply(str(inst), "a.hs") is None  # it loads in this process
    assert (
        restart_for_saved_path([], None, {}, None, file, lambda *call: run.append(call)) and len(run) == 1
    )  # e.g. from an icon


def test_a_library_path_that_a_later_start_cannot_use_is_not_saved_as_needed(tmp_path, monkeypatch):
    inst = fake_install(tmp_path / "inst", NEEDS_LIB)
    environ = {**os.environ, stir_config.library_path_var(): str(inst / "lib")}
    monkeypatch.setattr(stir_config, "build_library_env", lambda _location, env, _platform: env)  # does not help
    r = check_stir(str(inst), environ)
    assert r.ok and not r.needs_library_path  # it works in this process


def test_no_restart_at_start_for_a_stir_that_works_with_the_users_library_path(tmp_path):
    saved, inst, file = fake_install(tmp_path / "saved"), fake_install(tmp_path / "env", NEEDS_LIB), tmp_path / "c.json"
    (inst / "lib64").mkdir()
    save_path(str(saved), file, needs_library_path=True)
    environ = {**os.environ, stir_config.ENV_VAR: str(inst), stir_config.library_path_var(): str(inst / "lib")}
    assert not restart_for_saved_path([], None, environ, None, file, lambda *_: pytest.fail("no restart needed"))
