# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""View model of the STIR setup window, shown when a STIR file is opened and ``stir`` cannot be imported.

The real work (testing an import, writing the config file, restarting) is injected as a
``StirSetupService``, so this file knows nothing about STIR, the file system or Qt.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from ..model import StirCheck
from .formatting import clean_path
from .observable import ObservableObject, Observed


class StirSetupService(Protocol):
    """Each ``path`` may start with ``~``, for the home folder."""

    @property
    def python_version(self) -> str:
        """The Python that STIR has to be built for, such as "3.12"."""
        ...

    def initial_path(self) -> str:
        """The path to show first (the one tried, if any), or ""."""
        ...

    def test(self, path: str) -> StirCheck:
        """Try to import STIR from ``path`` without affecting this process."""
        ...

    def save(self, path: str) -> str:
        """Store ``path`` for every later start; returns where it was stored."""
        ...

    def apply(self, path: str, file: str) -> str | None:
        """Use ``path`` from now on. May restart the viewer with ``file`` (then it does not return). Returns
        what the user has to do first if ``path`` cannot be used in this process, else None."""
        ...


EXPLANATION = (
    "The viewer uses STIR to open {name}, but couldn't load it. Choose the folder where STIR is installed. "
    "The viewer remembers it for next time."
)


def _how_to(python_version: str) -> tuple[tuple[str, str], ...]:
    """(question, answer) pairs shown under the path."""
    return (
        (
            "Installed with conda?",
            (
                "Choose the environment's folder, for example ~/miniforge3/envs/stir. "
                "To see where yours is, run: conda env list"
            ),
        ),
        ("Built it yourself?", "Choose the folder you installed STIR to (CMAKE_INSTALL_PREFIX)."),
        (
            "Don't have STIR yet?",
            (
                f"Install it for Python {python_version}, which this viewer uses: "
                f"conda create -n stir -c conda-forge python={python_version} stir"
            ),
        ),
    )


@dataclass(frozen=True)
class StirSetupResult:
    """What the window shows about the last Test or Save."""

    ok: bool
    message: str


class StirSetupViewModel(ObservableObject):
    path: Observed[str] = Observed("")
    result: Observed[StirSetupResult | None] = Observed(None)  # the last Test (or failed Save) result
    testing: Observed[bool] = Observed(False)  # Test or Save is at work; ``result`` is still the previous one
    saved_path: Observed[str | None] = Observed(None)  # set by a successful Save

    def __init__(self, service: StirSetupService, file: str, problem: str | None = None) -> None:
        """``problem``: why a STIR that was found did not load, shown until the user tests or edits the path."""
        super().__init__()
        self._service = service
        self.file = file
        self.explanation = EXPLANATION.format(name=Path(file).name or file)
        self.how_to = _how_to(service.python_version)
        self.path = service.initial_path()
        if problem is not None:
            self.result = StirSetupResult(False, f"STIR didn't load. Details: {problem}")

    def set_path(self, text: str) -> None:
        """The user typed or browsed; an old Test result no longer applies."""
        with self.transaction():
            self.path = text
            self.result = None

    @contextmanager
    def _test_running(self) -> Generator[None, None, None]:
        """``testing`` is announced before the work starts, and its end together with the new result."""
        self.testing = True
        with self.transaction():
            try:
                yield
            finally:
                self.testing = False

    def test(self) -> StirSetupResult:
        path = clean_path(self.path)
        with self._test_running():
            check = self._service.test(path)
            result = self.result = StirSetupResult(check.ok, check.message)
        return result

    def save(self) -> bool:
        """Test, then store the path if STIR imports from it. Returns True when saved (the window closes)."""
        path = clean_path(self.path)
        with self._test_running():
            check = self._service.test(path)
            if not check.ok:
                self.result = StirSetupResult(False, f"Not saved. {check.message}")
                return False
            try:
                where = self._service.save(path)
            except OSError as exc:
                self.result = StirSetupResult(False, f"STIR works, but your choice couldn't be saved: {exc}")
                return False
            self.result = StirSetupResult(True, f"Saved in {where}.")
            self.saved_path = path
        return True

    def apply(self) -> str | None:
        """After a successful Save: make the path take effect (may restart the viewer). Returns what the user
        has to do first, if it cannot take effect now."""
        return None if self.saved_path is None else self._service.apply(self.saved_path, self.file)
