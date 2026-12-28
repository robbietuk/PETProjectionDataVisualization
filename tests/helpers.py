# SPDX-License-Identifier: Apache-2.0
"""Small functions that keep the tests short and typed. No Qt, no STIR."""

from __future__ import annotations

import gc
import importlib.util
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import TypeVar, cast

from pet_projection_data_visualization.model import ProjDataSource, StirCheck
from pet_projection_data_visualization.stir_interface.stir_config import StirSetupActions
from pet_projection_data_visualization.viewmodel import ProjectionPaneViewModel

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


def lock_global_range(pane: ProjectionPaneViewModel) -> None:
    """The *Global range* button, and the wait until it is done: the work the view's timer does."""
    pane.lock_global_range()
    while pane.global_range_progress is not None:
        pane.advance_global_range()


def load_script(name: str, folder: str = "scripts") -> ModuleType:
    """``<folder>/<name>.py`` as a new module: the folder is not a package."""
    spec = need(importlib.util.spec_from_file_location(name, ROOT / folder / f"{name}.py"))
    module = importlib.util.module_from_spec(spec)
    need(spec.loader).exec_module(module)
    return module


def fake_stir(folder: Path, body: str = "MARK = 'fake'\n") -> Path:
    """A ``stir`` package (with the ``ProjData`` that makes it STIR) in ``folder``; returns ``folder``."""
    (folder / "stir").mkdir(parents=True)
    (folder / "stir" / "__init__.py").write_text("class ProjData: pass\n" + body, encoding="utf-8")
    return folder


# for ``fake_install``: a STIR that loads only with its library folder on the loader's path
NEEDS_LIB = """import os, sys
var = "DYLD_LIBRARY_PATH" if sys.platform == "darwin" else "LD_LIBRARY_PATH"
lib = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "lib")
if lib not in os.environ.get(var, "").split(os.pathsep):
    raise ImportError("libstir.so: cannot open shared object file")
"""


def fake_install(root: Path, body: str = "MARK = 'fake'\n") -> Path:
    """A source-build install prefix: ``<root>/python/stir`` and ``<root>/lib``; returns ``root``."""
    fake_stir(root / "python", body)
    (root / "lib").mkdir()
    return root


def run_test(actions: StirSetupActions, path: str) -> StirCheck:
    """What the Test button of the STIR setup window does, waiting for the end."""
    actions.start_test(path)
    end = time.monotonic() + 60
    while (check := actions.finished_test()) is None:
        assert time.monotonic() < end, "the test did not end"
        time.sleep(0.01)
    return check


class Exec:
    """Stands in for os.execve."""

    def __init__(self):
        self.calls = []

    def __call__(self, exe, argv, env):
        self.calls.append((exe, argv, env))


@contextmanager
def without_garbage_collection() -> Iterator[None]:
    """Put this around ``app.setStyle``, ``setPalette``, ``setStyleSheet`` and ``setFont``.

    Qt then goes through a list of all widgets, those of closed windows that earlier tests left behind too, and calls
    Python on the way. A garbage collection at that moment deletes such widgets, and Qt crashes on one of them."""
    was_on = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was_on:
            gc.enable()
