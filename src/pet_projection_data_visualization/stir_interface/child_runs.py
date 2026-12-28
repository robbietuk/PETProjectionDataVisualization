# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Child processes that another thread can stop, for the test of a STIR beside the setup window."""

from __future__ import annotations

import subprocess
import threading
from collections.abc import Mapping, Sequence


class StoppedError(Exception):
    """``ChildRuns.stop`` ended the process, or came before it."""


class ChildRuns:
    """Runs one child process after another, until ``stop``."""

    def __init__(self) -> None:
        self._lock = threading.Lock()  # so that stop() cannot fall between the check and the start of a process
        self._stopped = False
        self._process: subprocess.Popen[str] | None = None

    def run(self, command: Sequence[str], env: Mapping[str, str], timeout: float) -> subprocess.CompletedProcess[str]:
        """Like ``subprocess.run`` with the output as UTF-8 text. Raises ``StoppedError`` once stopped."""
        with self._lock:
            if self._stopped:
                raise StoppedError
            process = self._process = subprocess.Popen(
                command,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        with process:
            try:
                stdout, stderr = process.communicate(timeout=timeout)
            finally:
                process.kill()  # does nothing if it has ended
        with self._lock:
            if self._stopped:
                raise StoppedError
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def stop(self) -> None:
        """End the process that runs, and start no other. Does not wait for its end."""
        with self._lock:
            self._stopped = True
            if self._process is not None:
                self._process.kill()
