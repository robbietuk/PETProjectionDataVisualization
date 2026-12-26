# SPDX-License-Identifier: Apache-2.0
"""Small functions that keep the tests short and typed. No Qt, no STIR."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import TypeVar, cast

from pet_projection_data_visualization.model import ProjDataSource

T = TypeVar("T")

ROOT = Path(__file__).resolve().parents[1]


def need(value: T | None) -> T:
    """``value``, or a failed test when it is None: for view-model state that is only set once data is loaded."""
    __tracebackhide__ = True  # pytest points at the test, not at this line
    assert value is not None, "expected a value, got None"
    return value


def as_is(source: object) -> ProjDataSource:
    """A view model's ``source_factory`` for tests that load a ready-made source: hands it back unchanged."""
    return cast(ProjDataSource, source)


def load_script(name: str, folder: str = "scripts") -> ModuleType:
    """``<folder>/<name>.py`` as a new module: the folder is not a package."""
    spec = need(importlib.util.spec_from_file_location(name, ROOT / folder / f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    need(spec.loader).exec_module(module)
    return module
