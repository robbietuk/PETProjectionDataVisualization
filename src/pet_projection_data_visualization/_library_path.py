# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Starting the viewer again with, or without, STIR's folders on the dynamic loader's path.

Linux and macOS read that path only when a process starts. This file uses only the standard library: it also
has to work in a viewer whose numpy or Qt does not load because of such a folder.
"""

from __future__ import annotations

import contextlib
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final

RESTART_MARKER: Final = "PET_PDV_STIR_RESTARTED"  # the library folders a restarted viewer was given
_PACKAGE: Final = __name__.split(".")[0]

ExecFn = Callable[[str, list[str], dict[str, str]], object]


def library_path_var(platform: str | None = None) -> str:
    """The variable the dynamic loader of Linux or macOS reads at process start-up."""
    return "DYLD_LIBRARY_PATH" if (sys.platform if platform is None else platform) == "darwin" else "LD_LIBRARY_PATH"


def split_path(value: str) -> list[str]:
    return [p for p in value.split(os.pathsep) if p]


def without_restart_library_path(environ: Mapping[str, str], platform: str | None = None) -> dict[str, str]:
    """A copy of ``environ`` without the library folders that a restart of the viewer added to it."""
    env, var = dict(environ), library_path_var(platform)
    given = split_path(env.get(RESTART_MARKER, ""))
    kept = [d for d in split_path(env.get(var, "")) if d not in given]
    if kept:
        env[var] = os.pathsep.join(kept)
    else:
        env.pop(var, None)
    return env


def has_restart_library_path(environ: Mapping[str, str], platform: str | None = None) -> bool:
    """Whether this process still has library folders that a restart added."""
    present = split_path(environ.get(library_path_var(platform), ""))
    return any(d in present for d in split_path(environ.get(RESTART_MARKER, "")))


def _runs_from_source_folder() -> bool:
    return Path(__file__).resolve().parents[1] == Path.cwd()


def drop_current_folder() -> None:
    """Undo what ``python -m`` does: it puts the current folder, which may hold any downloaded files, first on
    ``sys.path``, so a ``stir.py`` there would be run. A viewer run from its own source folder keeps it."""
    with contextlib.suppress(OSError):  # the current folder was deleted: Python did not add it either
        added = os.getcwd()  # noqa: PTH109 - the text Python added; Path changes that of a Windows network share
        if not sys.flags.safe_path and sys.path[:1] == [added] and not _runs_from_source_folder():
            del sys.path[0]


def restart_command(args: Sequence[str], python: str = sys.executable) -> list[str]:
    """The command line that starts the viewer again with ``args``. ``-P`` keeps the current folder, which may
    hold any downloaded files, off ``sys.path``; only a viewer run from its own source folder needs it."""
    return [python, *([] if _runs_from_source_folder() else ["-P"]), "-m", _PACKAGE, *args]


def restart(
    args: Sequence[str], env: dict[str, str], python: str = sys.executable, exec_fn: ExecFn = os.execve
) -> None:
    """Replace this process with a new viewer; with the real ``os.execve`` this does not return."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, OSError, ValueError):  # no console (GUI launch) or already closed
            stream.flush()
    command = restart_command(args, python)
    exec_fn(command[0], command, env)


def restart_without_library_path(
    args: Sequence[str],
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    exec_fn: ExecFn = os.execve,
) -> bool:
    """If this process was restarted with STIR's library folders, start again without them. The marker stays,
    so the same folders are not tried again. Returns False if there is nothing to undo."""
    env = os.environ if environ is None else environ
    if not has_restart_library_path(env, platform):
        return False
    restart(args, without_restart_library_path(env, platform), exec_fn=exec_fn)
    return True
