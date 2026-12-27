# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""What STIR writes to the console. Its Python module offers no other way to get at its warnings."""

from __future__ import annotations

import contextlib
import locale
import os
import re
import sys
import tempfile
import threading
from collections.abc import Generator
from dataclasses import dataclass
from typing import IO

_STDERR = 2
_RESERVED = 1 << 16  # bytes; STIR writes a few kB at most
_lock = threading.RLock()  # two captures at a time would restore each other's stderr


@dataclass
class ConsoleOutput:
    """Filled when the capture ends; stays empty where capturing does not work."""

    text: str = ""

    def messages(self) -> tuple[str, ...]:
        """STIR's warnings and errors, one line each, without repeats. STIR starts each with ``WARNING:`` or
        ``ERROR:`` on a new line, and puts an empty line before the next."""
        found: list[list[str]] = []
        inside = False
        for line in self.text.splitlines():
            start = re.match(r"(?:WARNING|ERROR): (.*)", line)
            if start:
                found.append([start[1]])
            elif inside and line.strip():
                found[-1].append(line)
            inside = bool(start) or (inside and bool(line.strip()))
        joined = (" ".join(" ".join(lines).split()) for lines in found)
        return tuple(dict.fromkeys(message for message in joined if message))


def _flush() -> None:
    if sys.stderr is not None:  # None in a windowed Windows app
        with contextlib.suppress(OSError, ValueError, AttributeError):  # closed, or a stand-in without it
            sys.stderr.flush()


def _redirect() -> tuple[int, IO[bytes]] | None:
    """Send stderr to a temporary file. Returns a copy of the real stderr and the file, or None if that fails, as
    in a windowed Windows app, which has no stderr."""
    with contextlib.ExitStack() as undo:
        try:
            real = os.dup(_STDERR)
            undo.callback(os.close, real)
            file = undo.enter_context(tempfile.TemporaryFile(buffering=0))
            # take the space first: after one failed write, on a full disk, C++ writes nothing to stderr ever again
            if file.write(bytes(_RESERVED)) < _RESERVED:
                return None
            file.seek(0)
            _flush()
            os.dup2(file.fileno(), _STDERR)
        # guardlint: ignore[exceptions/no-silent-fallback] STIR's messages then go to the console only
        except OSError:
            return None
        undo.pop_all()
        return real, file


def _restore(real: int, file: IO[bytes]) -> str:
    """Undo ``_redirect``, and write what was captured to the real stderr after all."""
    _flush()
    os.dup2(real, _STDERR)
    os.close(real)
    with file:
        size = file.tell()  # stderr moved this position along
        file.seek(0)
        data = file.read(size)
    with contextlib.suppress(OSError), open(_STDERR, "wb", closefd=False) as stderr:
        stderr.write(data)
    try:
        return data.decode("utf-8")  # as Python passes file names to STIR
    # guardlint: ignore[exceptions/no-silent-fallback] the other encoding gives the text, so nothing is lost
    except UnicodeDecodeError:  # names from a header are in the system's encoding
        return data.decode(locale.getencoding(), "replace")


@contextlib.contextmanager
def capture_console(output: ConsoleOutput) -> Generator[None]:
    """Collect in ``output`` what is written to the process's stderr, also by C++ code, in the block. It still reaches the
    console, when the block ends."""
    with _lock:
        redirected = _redirect()
        try:
            yield
        finally:
            if redirected is not None:
                output.text = _restore(*redirected)
