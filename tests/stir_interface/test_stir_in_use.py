# SPDX-License-Identifier: Apache-2.0
"""Which STIR reads the data, and why it is not the one the user chose (``stir_in_use``), with fake ``stir`` packages."""

import sys
import warnings
from pathlib import Path

import pytest

from fakes import FakeGateway
from helpers import fake_install, fake_stir
from pet_projection_data_visualization.model import StirInUse
from pet_projection_data_visualization.stir_interface import stir_config, swig_gateway
from pet_projection_data_visualization.stir_interface.source import open_stir_source
from pet_projection_data_visualization.stir_interface.stir_config import ENV_VAR, STIR_CONFIG_ENV_VAR, save_path
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway

BROKEN = "raise ImportError('broken build')\n"
VERSION = "def get_STIR_doc_dir(): return '/share/doc/STIR-6.5'\n"

pytestmark = pytest.mark.filterwarnings("ignore::RuntimeWarning")  # the console says it too


@pytest.fixture(autouse=True)
def clean_stir(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.delenv(ENV_VAR, raising=False)
    monkeypatch.delenv("STIR_DOC_DIR", raising=False)
    # some CI jobs have the real STIR installed
    monkeypatch.setattr(sys, "path", [p for p in sys.path if not stir_config.has_stir(Path(p))])
    monkeypatch.setattr(swig_gateway, "_failed", {})
    monkeypatch.setenv(STIR_CONFIG_ENV_VAR, "")  # import_stir may set it: restored afterwards


def test_the_chosen_stir_is_named_with_nothing_to_explain(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env", VERSION)))
    save_path(str(tmp_path / "gone"))  # not needed, so not worth a word
    for _ in range(2):  # imported now, and already imported
        used = SwigStirGateway().stir_in_use
        assert (used.folder, used.version, used.not_used) == (str(tmp_path / "env" / "python"), (6, 5), ())


def test_a_plain_import_without_any_choice_has_nothing_to_explain(tmp_path):
    sys.path.insert(0, str(fake_stir(tmp_path / "site")))
    for _ in range(2):
        used = SwigStirGateway().stir_in_use
        assert used.folder == str(tmp_path / "site") and used.not_used == ()


@pytest.mark.parametrize("env", ["broken", "missing"])
def test_every_better_choice_that_is_not_used_is_explained_for_every_file(tmp_path, monkeypatch, env):
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env", BROKEN) if env == "broken" else tmp_path / "gone"))
    save_path(str(fake_install(tmp_path / "saved", BROKEN)))
    sys.path.insert(0, str(fake_stir(tmp_path / "site")))
    for _ in range(2):
        used = SwigStirGateway().stir_in_use
        assert used.folder == str(tmp_path / "site")
        first, second = used.not_used
        assert "$STIR_PYTHON_PATH" in first and ("broken build" if env == "broken" else "not a directory") in first
        assert "the saved setting" in second and "broken build" in second


def test_the_saved_stir_replaces_a_broken_one_from_the_environment(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env", BROKEN)))
    save_path(str(fake_install(tmp_path / "saved")))
    for _ in range(2):
        used = SwigStirGateway().stir_in_use
        assert used.folder == str(tmp_path / "saved" / "python")
        assert len(used.not_used) == 1 and "$STIR_PYTHON_PATH" in used.not_used[0]


def test_a_stir_that_is_already_imported_is_used_instead_of_an_explicit_one(tmp_path):
    first, second = fake_install(tmp_path / "first"), fake_install(tmp_path / "second")
    SwigStirGateway(stir_path=str(first))
    used = SwigStirGateway(stir_path=str(second)).stir_in_use
    assert used.folder == str(first / "python")
    assert len(used.not_used) == 1 and "already imported from" in used.not_used[0]
    assert SwigStirGateway(stir_path=str(first)).stir_in_use.not_used == ()


def test_a_new_choice_after_a_fallback_is_explained(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env", BROKEN)))
    sys.path.insert(0, str(fake_stir(tmp_path / "site")))
    SwigStirGateway()
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "other")))
    with pytest.warns(RuntimeWarning, match="already imported"):
        (why,) = SwigStirGateway().stir_in_use.not_used
    assert str(tmp_path / "other") in why and "broken" not in why


def test_a_link_to_the_stir_in_use_is_the_same_stir(tmp_path):
    inst = fake_install(tmp_path / "stir-6.5")
    try:
        (tmp_path / "stir").symlink_to(inst, target_is_directory=True)
    except OSError:
        pytest.skip("links cannot be made here")
    SwigStirGateway(stir_path=str(inst))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert SwigStirGateway(stir_path=str(tmp_path / "stir")).stir_in_use.not_used == ()


@pytest.mark.parametrize("obj", ["scan.hs", object()])
def test_the_data_set_carries_the_stir_that_read_it(obj):
    gateway = FakeGateway()
    assert open_stir_source(obj, gateway=gateway).info.stir == gateway.stir_in_use


def test_an_object_of_the_callers_own_stir_has_nothing_to_explain():
    gateway = FakeGateway()
    gateway.stir_in_use = StirInUse("/conda", (6, 4), ("already imported",))
    assert open_stir_source(object(), gateway=gateway).info.stir == StirInUse("/conda", (6, 4))
    # unless the caller asked for another one, or it is a file
    assert open_stir_source(object(), "/mine", gateway).info.stir == gateway.stir_in_use
    assert open_stir_source("scan.hs", gateway=gateway).info.stir == gateway.stir_in_use


def test_the_log_names_another_stir_that_could_not_read_the_file(caplog: pytest.LogCaptureFixture):
    gateway = FakeGateway()
    with pytest.raises(OSError, match="cannot read"):
        open_stir_source("missing.hs", gateway=gateway)
    assert not caplog.records
    gateway.stir_in_use = StirInUse("/conda", (6, 4), ("broken build",))
    with pytest.raises(OSError, match="cannot read"):
        open_stir_source("missing.hs", gateway=gateway)
    assert "Another STIR was used" in caplog.text and "broken build" in caplog.text


def test_only_the_choice_that_would_have_been_used_is_explained_when_stir_is_already_imported(tmp_path, monkeypatch):
    SwigStirGateway(stir_path=str(fake_install(tmp_path / "loaded")))
    monkeypatch.setenv(ENV_VAR, str(fake_install(tmp_path / "env")))
    save_path(str(fake_install(tmp_path / "saved")))
    (why,) = SwigStirGateway().stir_in_use.not_used
    assert str(tmp_path / "env") in why


def test_an_explicit_folder_warns_at_every_call(tmp_path):
    SwigStirGateway(stir_path=str(fake_install(tmp_path / "loaded")))
    other = str(fake_install(tmp_path / "other"))
    for _ in range(2):
        with pytest.warns(RuntimeWarning, match="already imported"):
            SwigStirGateway(stir_path=other)
