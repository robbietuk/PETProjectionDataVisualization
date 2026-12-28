# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""View model of the STIR setup window, shown when a STIR file is opened and ``stir`` cannot be imported.

The real work (testing an import, writing the config file, restarting) is injected as a
``StirSetupService``, so this file knows nothing about STIR, the file system or Qt.
"""

from __future__ import annotations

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

    def start_test(self, path: str) -> None:
        """Start to import STIR from ``path``, without affecting this process and without waiting for it. Ends a
        test that still runs."""
        ...

    def finished_test(self) -> StirCheck | None:
        """The result of the test that was started, once: None while it runs and if there is none."""
        ...

    def cancel_test(self) -> None:
        """End the test that runs, if any. It has no result then."""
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
    """``test`` and ``save`` only start a test of the path: while ``testing``, the view calls ``poll`` regularly."""

    path: Observed[str] = Observed("")
    result: Observed[StirSetupResult | None] = Observed(None)  # the last Test (or failed Save) result
    testing: Observed[bool] = Observed(False)  # a Test or Save runs; ``result`` is still the previous one
    saved_path: Observed[str | None] = Observed(None)  # set by a successful Save

    def __init__(self, service: StirSetupService, file: str, problem: str | None = None) -> None:
        """``problem``: why a STIR that was found did not load, shown until the user tests or edits the path."""
        super().__init__()
        self._service = service
        self.file = file
        self._tested = ""  # the path of the latest test
        self._save_after_test = False
        self._works = False  # ``_tested`` passed its test, and the path was not edited since
        self.explanation = EXPLANATION.format(name=Path(file).name or file)
        self.how_to = _how_to(service.python_version)
        self.path = service.initial_path()
        if problem is not None:
            self.result = StirSetupResult(False, f"STIR didn't load. Details: {problem}")

    def set_path(self, text: str) -> None:
        """The user typed or browsed; this drops an old Test result and ends a test that still runs."""
        with self.transaction():
            self.cancel()
            self._works = False
            self.path = text
            self.result = None

    def test(self) -> None:
        self._start_test(save_after=False)

    def save(self) -> None:
        """Store the path if STIR imports from it; ``saved_path`` then says so (and the window closes)."""
        if self._works and not self.testing:  # tested a moment ago
            with self.transaction():
                self._store()
        else:
            self._start_test(save_after=True)

    def _start_test(self, save_after: bool) -> None:
        if self.testing:
            return
        self._tested, self._save_after_test, self._works = clean_path(self.path), save_after, False
        self._service.start_test(self._tested)
        self.testing = True

    def poll(self) -> None:
        """Take the result of the test that runs, if it has ended."""
        if not self.testing:
            return
        with self.transaction():  # the end of ``testing`` is announced together with the new result
            try:
                check = self._service.finished_test()
            except Exception:
                self.testing = False
                raise
            if check is None:
                return
            self.testing = False
            self._works = check.ok
            if not self._save_after_test:
                self.result = StirSetupResult(check.ok, check.message)
            elif check.ok:
                self._store()
            else:
                self.result = StirSetupResult(False, f"Not saved. {check.message}")

    def cancel(self) -> None:
        """End the test that runs, if any. A Save then stores nothing."""
        if self.testing:
            self._service.cancel_test()
            self.testing = False

    def _store(self) -> None:
        try:
            where = self._service.save(self._tested)
        except OSError as exc:
            self.result = StirSetupResult(False, f"STIR works, but your choice couldn't be saved: {exc}")
            return
        self.result = StirSetupResult(True, f"Saved in {where}.")
        self.saved_path = self._tested

    def apply(self) -> str | None:
        """After a successful Save: make the path take effect (may restart the viewer). Returns what the user
        has to do first, if it cannot take effect now."""
        return None if self.saved_path is None else self._service.apply(self.saved_path, self.file)
