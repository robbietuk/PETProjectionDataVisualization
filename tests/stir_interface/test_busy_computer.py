# SPDX-License-Identifier: Apache-2.0
"""How STIR's threads wait for each other while other programs keep the processor busy (#437)."""

import os
import sys

import pytest

from helpers import fake_install
from pet_projection_data_visualization.stir_interface.swig_gateway import ENV_VAR, import_stir

SPIN, POLICY = "GOMP_SPINCOUNT", "OMP_WAIT_POLICY"


@pytest.fixture
def seen_by_stir(tmp_path, monkeypatch):
    """Imports a STIR that notes its environment, as an OpenMP library does while it is loaded."""
    for name in (ENV_VAR, SPIN, POLICY):
        monkeypatch.setenv(name, "")  # so that the one from before the test comes back, also if there was none
        monkeypatch.delenv(name)
    monkeypatch.delitem(sys.modules, "stir", raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    body = f"import os\nclass ProjData: pass\nSEEN = [os.environ.get(n) for n in ({SPIN!r}, {POLICY!r})]\n"
    folder = fake_install(tmp_path / "inst", body)
    return lambda: import_stir(str(folder)).SEEN


def test_stirs_threads_wait_only_briefly_for_each_other(seen_by_stir):
    assert seen_by_stir() == ["1000", None]


@pytest.mark.parametrize(("name", "value"), [(SPIN, "5"), (POLICY, "ACTIVE")])
def test_the_users_own_choice_is_kept(seen_by_stir, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    assert seen_by_stir() == [value if name == SPIN else None, value if name == POLICY else None]


def test_nothing_is_set_for_a_stir_that_is_already_imported(seen_by_stir, monkeypatch):
    seen_by_stir()
    monkeypatch.delenv(SPIN)
    seen_by_stir()
    assert SPIN not in os.environ
