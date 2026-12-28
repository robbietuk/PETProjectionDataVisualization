# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Where to look for STIR, the saved setting, and the helpers behind the STIR setup window.

No Qt and no ``import stir`` here (the import itself is in ``swig_gateway``; a test import runs in a
child process, because a compiled extension cannot be unloaded again).

Lookup order (``stir_candidates``):

1. ``--stir-path`` on the command line;
2. ``$STIR_PYTHON_PATH``;
3. the path saved by the setup window in the per-user config file (``config_file_path``);
4. nothing: plain ``import stir`` (e.g. conda-forge's ``stir`` in the active environment).

``--stir-path`` is final. For the others, ``swig_gateway.import_stir`` goes on to the next one when the
import fails. The packaged app has its own STIR and ignores the saved path.

A path may be the folder holding the ``stir`` module (``<install prefix>/python`` of a source build),
the install prefix itself, or a conda environment; ``locate_stir`` works out which.
"""

from __future__ import annotations

import enum
import errno
import hashlib
import json
import logging
import os
import posixpath
import re
import signal
import subprocess
import sys
import threading
import time
import uuid
import warnings
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Final, cast

from .._library_path import (
    RESTART_MARKER,
    ExecFn,
    has_restart_library_path,
    library_path_var,
    restart,
    restart_without_library_path,
    split_path,
    without_restart_library_path,
)
from ..model.stir_setup import StirCheck
from .child_runs import ChildRuns
from .start_mark import MARK_FILE_NAME, StartMark, read_mark, remove_mark, write_mark

_log = logging.getLogger(__name__)
ENV_VAR: Final = "STIR_PYTHON_PATH"
CONFIG_DIR_ENV_VAR: Final = "PET_PDV_CONFIG_DIR"  # overrides the config folder (tests, portable setups)
STIR_CONFIG_ENV_VAR: Final = "STIR_CONFIG_DIR"  # read by STIR itself: the folder with its tables
_STIR_CONFIG_TABLE: Final = "radionuclide_info.json"  # STIR cannot open a .hs file without it
NO_CONFIG_DIR: Final = f"there is no home folder; set {CONFIG_DIR_ENV_VAR} to the full path of a folder"
APP_DIR_NAME: Final = "PETProjectionDataVisualization"
CONFIG_FILE_NAME: Final = "config.json"
_STIR_PATH_KEY: Final = "stir_path"
_NEEDS_LIBRARY_PATH_KEY: Final = "stir_needs_library_path"
_PYTHON_FOLDER = re.compile(r"python(3\.\d+)")
_PYTHON_TAG = re.compile(r"(?:cpython-|cp)3(\d+)")
# what the dynamic loader or Python say when an extension was built for another Python version. Each one names
# Python: other libraries, such as HDF5, report version mismatches of their own
_MISMATCH_HINTS = re.compile(
    r"compiled for Python|Python version mismatch|conflicts with this version of Python|"
    r"undefined symbol: _?Py[A-Z_]|PyInit__stir|(?i:python3\d+\.dll)"
)
_TRACEBACK: Final = "Traceback (most recent call last):"
_START_TEST_TIMEOUT: Final = 20.0  # seconds: nothing is on screen during a test at start-up
_REASON_START: Final = 500  # characters of a very long error to show: its start, which names the problem...
_REASON_END: Final = 200  # ... and its end...
_REASON_LAST_LINE: Final = 500  # ... or its whole last line, up to this: numpy names the cause only there


class StirPathSource(enum.Enum):
    CLI = "--stir-path"
    ENV = f"${ENV_VAR}"
    CONFIG = "the saved setting"


@dataclass(frozen=True)
class StirLocation:
    """``python_dir`` goes on ``sys.path``; ``prefix`` holds the ``lib`` and ``bin`` folders."""

    python_dir: str
    prefix: str


@dataclass(frozen=True)
class ResolvedStirPath:
    location: StirLocation
    source: StirPathSource


# Paths the user gives. pathlib would change what these do: Path.resolve() follows links, so another folder would be
# used and saved; Path.expanduser() raises for an unknown user, and also rewrites the rest of the path; Path.is_dir()
# and is_file() raise for a folder that may not be read and for a path that is too long (before Python 3.14).
def expand_home(path: str) -> str:
    return os.path.expanduser(path)  # noqa: PTH111 - see above


def absolute_path(path: str) -> str:
    return os.path.abspath(expand_home(path))  # noqa: PTH100 - see above


def is_dir(path: str) -> bool:
    return os.path.isdir(path)  # noqa: PTH112 - see above


def is_file(path: Path) -> bool:
    return os.path.isfile(path)  # noqa: PTH113 - see above


def is_too_long(path: str) -> bool:
    """Whether the file system refuses ``path`` for its length (Windows reports it as a missing folder)."""
    try:
        os.stat(path)  # noqa: PTH116 - see above
    except OSError as exc:
        return exc.errno == errno.ENAMETOOLONG
    # guardlint: ignore[exceptions/no-silent-fallback] the caller then reports a missing folder
    except ValueError:  # a null character in the path
        return False
    return False


def current_python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def is_frozen() -> bool:
    """Running as the packaged app, which carries its own STIR and has no separate Python interpreter."""
    return bool(getattr(sys, "frozen", False))


# ---- the config file -------------------------------------------------------------------------
def _home_dir() -> Path | None:
    try:
        return Path.home()
    # guardlint: ignore[exceptions/no-silent-fallback] the callers say what does not work without one
    except RuntimeError:  # e.g. a container that runs as an unknown user, without $HOME
        return None


def config_dir(
    environ: Mapping[str, str] | None = None, platform: str | None = None, home: Path | None = None
) -> Path | None:
    """The per-user config folder of the platform (what ``QStandardPaths.AppConfigLocation`` gives). None if it
    would be in the home folder and the user has none."""
    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform
    if env.get(CONFIG_DIR_ENV_VAR):
        try:
            return Path(env[CONFIG_DIR_ENV_VAR]).expanduser()
        # guardlint: ignore[exceptions/no-silent-fallback] the callers say what does not work without a folder
        except RuntimeError:  # "~" without a home folder
            return None
    xdg = env.get("XDG_CONFIG_HOME", "")
    if plat.startswith("win") and env.get("APPDATA"):
        return Path(env["APPDATA"]) / APP_DIR_NAME
    # XDG: relative values are invalid; POSIX rules, not the host's: ntpath.isabs("/x") is False since Python 3.13
    if not plat.startswith("win") and plat != "darwin" and posixpath.isabs(xdg):
        return Path(xdg) / APP_DIR_NAME
    home = _home_dir() if home is None else home  # only now: the user may have none
    if home is None:
        return None
    if plat.startswith("win"):
        return home / "AppData" / "Roaming" / APP_DIR_NAME
    if plat == "darwin":
        return home / "Library" / "Application Support" / APP_DIR_NAME
    return home / ".config" / APP_DIR_NAME


def config_file_path(environ: Mapping[str, str] | None = None, platform: str | None = None) -> Path | None:
    folder = config_dir(environ, platform)
    return None if folder is None else folder / CONFIG_FILE_NAME


def _mark_path(config_file: Path | None = None) -> Path | None:
    """The mark of a restart (see ``start_mark``) is next to the config file."""
    file = config_file_path() if config_file is None else config_file
    return None if file is None else file.with_name(MARK_FILE_NAME)


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def _import_mark_start(python_dir: str) -> str:
    return f"stir-import-{_short_hash(os.path.normcase(os.path.realpath(python_dir)))}-"


def import_mark_path(python_dir: str, config_file: Path | None = None) -> Path | None:
    """The mark of an import of the STIR in ``python_dir`` with the library path of this process (see
    ``import_mark``) is there too."""
    file = config_file_path() if config_file is None else config_file
    if file is None:
        return None
    libraries = _short_hash(os.environ.get(library_path_var(), ""))
    return file.with_name(f"{_import_mark_start(python_dir)}{libraries}.json")


def _remove_import_marks(python_dir: str, config_file: Path | None) -> None:
    """Those of every library path."""
    file = config_file_path() if config_file is None else config_file
    if file is not None:
        for mark in file.parent.glob(f"{_import_mark_start(python_dir)}*.json"):
            remove_mark(mark)


def _read_config(file: Path | None) -> dict[str, object]:
    if file is None:  # no config folder, so nothing was saved
        return {}
    try:
        text = file.read_text(encoding="utf-8-sig")  # some Windows editors add a byte order mark
    # guardlint: ignore[exceptions/no-silent-fallback] nothing has been saved yet, which is normal
    except FileNotFoundError:
        return {}
    except (OSError, UnicodeDecodeError) as exc:
        warnings.warn(f"cannot read the settings file {file}: {exc}", RuntimeWarning, stacklevel=3)
        return {}
    try:
        data: object = json.loads(text)
    except ValueError as exc:
        warnings.warn(f"ignoring the settings file {file}: it is not valid JSON ({exc})", RuntimeWarning, stacklevel=3)
        return {}
    if not isinstance(data, dict):
        warnings.warn(f"ignoring the settings file {file}: it is not a JSON object", RuntimeWarning, stacklevel=3)
        return {}
    # json.loads gives str keys; the values are only ever inspected with isinstance
    return cast(dict[str, object], data)


def load_saved_path(file: Path | None = None) -> str | None:
    """The STIR path saved by the setup window, or None."""
    value = _read_config(config_file_path() if file is None else file).get(_STIR_PATH_KEY)
    return value if isinstance(value, str) and value.strip() else None


def saved_path_needs_library_path(file: Path | None = None) -> bool:
    """Whether the saved STIR imports only with its library folder on the loader's path (see ``check_stir``)."""
    return _read_config(config_file_path() if file is None else file).get(_NEEDS_LIBRARY_PATH_KEY) is True


def save_path(stir_path: str, file: Path | None = None, needs_library_path: bool = False) -> Path:
    """Store ``stir_path`` (made absolute) in the config file, keeping any other settings. Returns the file."""
    file = config_file_path() if file is None else file
    if file is None:
        raise FileNotFoundError(NO_CONFIG_DIR)
    data = _read_config(file)
    data[_STIR_PATH_KEY] = absolute_path(stir_path)
    data[_NEEDS_LIBRARY_PATH_KEY] = needs_library_path
    # write to the file that a link points to; replacing the link would cut it off from, say, a dotfiles folder
    target = Path(os.path.realpath(file))
    target.parent.mkdir(parents=True, exist_ok=True)
    # a name of its own: another viewer may be saving at the same moment
    tmp = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        tmp.replace(target)  # atomic: a crash never leaves half a file
    finally:
        tmp.unlink(missing_ok=True)  # still there only if the save failed
    return file


# ---- where STIR is ---------------------------------------------------------------------------
def has_stir(folder: Path) -> bool:
    """Whether ``import stir`` with ``folder`` on ``sys.path`` finds a ``stir`` module there."""
    # a bare directory called "stir" (e.g. a conda environment) would import as an empty namespace package
    return is_file(folder / "stir" / "__init__.py") or is_file(folder / "stir.py")


def locate_stir(path: str) -> StirLocation:
    """Find the folder holding the ``stir`` module from what the user gave: that folder itself, an install
    prefix (``<prefix>/python``) or a conda environment (``lib/python3.X/site-packages``, ``Lib/site-packages``).
    A conda environment of another Python version is found too, so that the mismatch can be reported.
    If none of them has ``stir``, the path is taken as the module folder (the import reports what is wrong)."""
    p = Path(absolute_path(path))
    if has_stir(p):
        if p.name.lower() == "site-packages":  # chosen inside a conda environment: find its root
            up = 2 if p.parent.name.lower().startswith("python") else 1
            return StirLocation(str(p), str(p.parents[up]))
        return StirLocation(str(p), str(p.parent))
    site = f"python{current_python()}"
    lib = p / "lib"
    # glob() raises for a path that is too long (before Python 3.13)
    other_pythons = sorted(lib.glob("python3.*/site-packages")) if is_dir(str(lib)) else []
    for candidate in (
        p / "python",
        p / "lib" / site / "site-packages",
        p / "Lib" / "site-packages",
        *other_pythons,
    ):
        if has_stir(candidate):
            return StirLocation(str(candidate), str(p))
    return StirLocation(str(p), str(p.parent))


def stir_candidates(cli: str | None, environ: Mapping[str, str], saved: str | None) -> list[ResolvedStirPath]:
    """The places to import STIR from, best first (see the module); empty for a plain ``import stir``.

    The command line is an explicit request: it is the only candidate, even if it does not exist (the
    import reports it). The environment variable and the saved setting are defaults: one that is not a
    folder is skipped with a warning."""
    choices = chosen_stir_paths(cli, environ, saved)
    for _, problem in choices:
        if problem is not None:
            warnings.warn(f"{problem}; ignoring it", RuntimeWarning, stacklevel=2)
    return [choice for choice, problem in choices if problem is None]


def chosen_stir_paths(
    cli: str | None, environ: Mapping[str, str], saved: str | None
) -> list[tuple[ResolvedStirPath, str | None]]:
    """The places that the user chose, best first, each with the reason why ``stir_candidates`` skips it, or None."""
    if cli and cli.strip():
        return [(ResolvedStirPath(locate_stir(cli.strip()), StirPathSource.CLI), None)]
    found: list[tuple[ResolvedStirPath, str | None]] = []
    for value, source in ((environ.get(ENV_VAR), StirPathSource.ENV), (saved, StirPathSource.CONFIG)):
        if not value or not value.strip():
            continue
        location = locate_stir(value.strip())
        missing = f"the STIR path from {source.value} ({value!r}) is not a directory"
        found.append((ResolvedStirPath(location, source), None if is_dir(location.python_dir) else missing))
    return found


def find_stir_tables(prefix: str) -> str | None:
    """The folder with STIR's own tables under an install prefix or conda environment (newest version), or
    None. conda-forge's STIR does not find it by itself, and then cannot open any ``.hs`` file."""

    def version(folder: Path) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", folder.parent.name)]

    root = Path(prefix)
    folders = [
        f
        for pattern in ("share/STIR-*/config", "Library/share/STIR-*/config")
        for f in root.glob(pattern)
        if (f / _STIR_CONFIG_TABLE).is_file()
    ]
    return str(max(folders, key=version)) if folders else None


def set_stir_tables(location: StirLocation) -> None:
    """Point ``$STIR_CONFIG_DIR`` at the tables of the STIR in ``location``, unless it already names a folder
    that has them."""
    current = os.environ.get(STIR_CONFIG_ENV_VAR)
    if current and os.path.isfile(Path(current) / _STIR_CONFIG_TABLE):  # noqa: PTH113 - see absolute_path
        return
    tables = find_stir_tables(location.prefix)
    if tables is not None:
        os.environ[STIR_CONFIG_ENV_VAR] = tables


def library_dirs(location: StirLocation) -> list[str]:
    """STIR's shared-library folders under the install prefix that exist."""
    return [d for d in (str(Path(location.prefix) / sub) for sub in ("lib", "lib64")) if is_dir(d)]


def windows_dll_dirs(location: StirLocation) -> list[str]:
    """Python >= 3.8 on Windows ignores PATH for extension-module dependencies: these folders must be
    registered with ``os.add_dll_directory`` (``<prefix>/bin``, ``<prefix>/lib``, and conda's ``Library/bin``)."""
    subs = ("bin", "lib", "Library/bin")
    return [d for d in (str(Path(location.prefix) / sub) for sub in subs) if is_dir(d)]


def _prepend(env: dict[str, str], var: str, dirs: Sequence[str]) -> None:
    old = [p for p in env.get(var, "").split(os.pathsep) if p]
    env[var] = os.pathsep.join([*dirs, *(p for p in old if p not in dirs)])


def build_library_env(
    location: StirLocation, environ: Mapping[str, str] | None = None, platform: str | None = None
) -> dict[str, str]:
    """A copy of ``environ`` in which a new process on Linux or macOS finds STIR's shared libraries.

    Not ``PYTHONPATH``: a conda environment's ``site-packages`` would replace the viewer's own numpy and
    PySide6. ``import_stir`` puts STIR's folder on ``sys.path`` once those are loaded."""
    env = dict(os.environ if environ is None else environ)
    libs = library_dirs(location)
    if libs:
        _prepend(env, library_path_var(platform), libs)
    return env


def _without_library_path(location: StirLocation, environ: Mapping[str, str], platform: str) -> dict[str, str]:
    """A copy of ``environ`` without STIR's own library folders on its path, however they are written there."""
    env, var = dict(environ), library_path_var(platform)
    own = {os.path.realpath(d) for d in library_dirs(location)}
    env[var] = os.pathsep.join(p for p in split_path(env.get(var, "")) if os.path.realpath(p) not in own)
    if not env[var]:
        del env[var]
    return env


def has_library_path(
    location: StirLocation, environ: Mapping[str, str] | None = None, platform: str | None = None
) -> bool:
    """Whether the process with ``environ`` was started with all of STIR's library folders on its path."""
    env = os.environ if environ is None else environ
    present = split_path(env.get(library_path_var(platform), ""))
    return all(d in present for d in library_dirs(location))


# ---- the Test button -------------------------------------------------------------------------
def extension_python_versions(python_dir: str) -> set[str]:
    """Python versions (``"3.12"``) the ``_stir`` extension in ``python_dir`` was built for, from its file
    name (``_stir.cpython-312-x86_64-linux-gnu.so``, ``_stir.cp312-win_amd64.pyd``). Empty if untagged."""
    found: set[str] = set()
    for folder in (Path(python_dir), Path(python_dir) / "stir"):
        if folder.is_dir():
            for f in folder.glob("_stir*"):
                found.update(f"3.{m.group(1)}" for m in _PYTHON_TAG.finditer(f.name))
    # conda's extension has no tag. The real folder: conda also makes a link to it called python3.1
    parent = Path(python_dir).parent
    folder = _PYTHON_FOLDER.fullmatch(parent.name)
    if folder is not None:
        folder = _PYTHON_FOLDER.fullmatch(Path(os.path.realpath(parent)).name) or folder
    if not found and folder is not None:
        found.add(folder.group(1))
    return found


def python_mismatch(location: StirLocation) -> str | None:
    """Why the STIR in ``location`` cannot work with this Python version, or None if nothing says so."""
    versions = extension_python_versions(location.python_dir)
    if not versions or current_python() in versions:
        return None
    return (
        f"This STIR is for Python {', '.join(sorted(versions))}, but the viewer uses Python {current_python()}. "
        f"Choose a STIR for Python {current_python()}."
    )


# What the viewer has loaded before it imports stir. The child does the same, so STIR is tested next to the
# viewer's own numpy and Qt, and a library path that breaks those is noticed before the viewer restarts.
VIEWER_MODULES: Final = ("numpy", "PySide6.QtWidgets", "pyqtgraph")
_VIEWER_RUNS: Final = "viewer modules loaded"  # printed by the script below

# run in the child process: argv = [python_dir, "strict" or "", viewer modules (comma separated), dll dirs...]
_IMPORT_SCRIPT: Final = """\
import importlib, importlib.util, os, sys
for name in filter(None, sys.argv[3].split(",")):
    if importlib.util.find_spec(name.split(".")[0]) is None:
        continue
    try:
        importlib.import_module(name)
    except ImportError as exc:
        if sys.argv[2]:
            sys.exit(str(exc))
    if sys.argv[2] and name == "PySide6.QtWidgets":
        # an unsuitable library may only show now: Qt then ends the process
        app = sys.modules[name].QApplication([])
print("viewer modules loaded", flush=True)
sys.path.insert(0, sys.argv[1])
for d in sys.argv[4:]:
    os.add_dll_directory(d)
os.chdir(sys.argv[1])  # like the viewer, see own_folder
import stir
if not hasattr(stir, "ProjData"):
    sys.exit("the 'stir' module found there is not STIR (it has no ProjData)")
print(getattr(stir, "__file__", "") or "")
"""


def _run_import(
    python: str,
    location: StirLocation,
    dll_dirs: Sequence[str],
    env: Mapping[str, str],
    strict: bool,
    timeout: float,
    runs: ChildRuns | None = None,
) -> subprocess.CompletedProcess[str]:
    # -P: never import from the current folder. UTF-8: a path may not fit the system's code page
    return (runs or ChildRuns()).run(
        [
            python,
            "-P",
            "-c",
            _IMPORT_SCRIPT,
            location.python_dir,
            "strict" if strict else "",
            ",".join(VIEWER_MODULES),
            *dll_dirs,
        ],
        env={**env, "PYTHONIOENCODING": "utf-8"},
        timeout=timeout,
    )


def check_stir(
    path: str,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    python: str = sys.executable,
    timeout: float = 60.0,
    runs: ChildRuns | None = None,
) -> StirCheck:
    """Try ``import stir`` from ``path`` in a child Python, the way the viewer would do it.

    On Linux and macOS a failed import is tried again with STIR's library folder on the loader's path; if
    only that works, the result says so (``needs_library_path``). If the user has already set that path, a
    second test finds out whether a later start without it, such as from an icon, needs it.

    Another thread can end this with ``runs.stop()``: it then raises ``StoppedError``."""
    text = path.strip()
    if not text:
        return StirCheck(False, "Choose the folder where STIR is installed.")
    plat = sys.platform if platform is None else platform
    location = locate_stir(text)
    if is_too_long(location.python_dir):
        return StirCheck(False, "This path is too long. Choose the folder where STIR is installed.")
    if not is_dir(location.python_dir):
        return StirCheck(False, f"This folder doesn't exist: {location.python_dir}")
    if not has_stir(Path(location.python_dir)):
        return StirCheck(
            False,
            f"STIR isn't in this folder: {location.python_dir}. Choose the conda "
            "environment's own folder, or the folder that contains python/stir.",
        )
    mismatch = python_mismatch(location)
    if mismatch is not None:
        return StirCheck(False, mismatch, version_mismatch=True)
    windows = plat.startswith("win")
    # what a new viewer starts with: a restarted one must not hide that the library path is needed
    env = without_restart_library_path(os.environ if environ is None else environ, plat)
    needs_library_path = False
    retry_problem = ""
    try:
        result = _run_import(python, location, windows_dll_dirs(location) if windows else [], env, False, timeout, runs)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return StirCheck(False, f"Couldn't test STIR. Details: {_test_problem(exc)}")
    if result.returncode != 0 and not windows and library_dirs(location):
        try:
            retry = _run_import(python, location, [], build_library_env(location, env, plat), True, timeout, runs)
        except (OSError, subprocess.TimeoutExpired) as exc:
            retry_problem = f"\nA second test, with STIR's own library folder, didn't finish: {_test_problem(exc)}"
        else:
            if _VIEWER_RUNS in retry.stdout.splitlines():
                needs_library_path = retry.returncode == 0
                result = retry
            else:  # says nothing about STIR: the first error is still the reason
                retry_problem = (
                    "\nSTIR's own library folder might help, but the viewer can't run with that folder: "
                    f"{_reason(retry)}"
                )
    if result.returncode == 0:
        where = _last_line(result.stdout) or location.python_dir
        is_set = (
            not windows
            and not needs_library_path
            and _needs_the_path_it_has(python, location, env, plat, timeout, runs)
        )
        return StirCheck(
            True,
            f"STIR works. Found in {Path(where).parent}",
            needs_library_path=needs_library_path or is_set,
            library_path_is_set=is_set,
        )
    reason = _reason(result)
    if _MISMATCH_HINTS.search(result.stderr):
        return StirCheck(
            False,
            f"This STIR doesn't match the viewer's Python, {current_python()}. Details: {reason}{retry_problem}",
            version_mismatch=True,
        )
    return StirCheck(False, f"STIR is in this folder, but it didn't load. Details: {reason}{retry_problem}")


def _needs_the_path_it_has(
    python: str,
    location: StirLocation,
    env: Mapping[str, str],
    platform: str,
    timeout: float,
    runs: ChildRuns | None,
) -> bool:
    """Whether STIR, which loads with ``env``, does not load without its own library folders in it, but does in a
    viewer that adds them itself."""
    without = _without_library_path(location, env, platform)
    if split_path(without.get(library_path_var(platform), "")) == split_path(env.get(library_path_var(platform), "")):
        return False
    try:
        if _run_import(python, location, [], without, False, timeout, runs).returncode == 0:
            return False
        added = build_library_env(location, without, platform)
        return _run_import(python, location, [], added, True, timeout, runs).returncode == 0
    # guardlint: ignore[exceptions/no-silent-fallback] not known: a later start then does not restart for it
    except (OSError, subprocess.TimeoutExpired):
        return False


def why_import_fails(location: StirLocation, chosen: bool) -> str | None:
    """Why ``import stir`` from ``location`` fails in a child process with the environment and ``sys.path`` of this
    one. None if it works, or if the test itself does not work or takes too long, which says nothing about STIR.
    ``chosen``: see ``import_marked``. ``check_stir`` also tries what a restart could change; this says what an
    import here would do."""
    # a chosen folder is first on sys.path now, but was not when the viewer loaded its numpy and Qt, which a conda
    # environment's folder has too; the script adds it after those. Python ignores entries that are not text
    folders = [p for p in (sys.path[1:] if chosen else sys.path) if isinstance(p, str) and p]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(folders)}
    dll_dirs: list[str] = windows_dll_dirs(location) if chosen and sys.platform == "win32" else []
    try:
        result = _run_import(sys.executable, location, dll_dirs, env, False, _START_TEST_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        _log.info("cannot test STIR: %s", _test_problem(exc))
        return None
    return None if result.returncode == 0 else _reason(result)


def _test_problem(exc: OSError | subprocess.TimeoutExpired) -> str:
    # its own text holds the whole command, with the script
    return f"timed out after {exc.timeout:g} seconds" if isinstance(exc, subprocess.TimeoutExpired) else str(exc)


def _reason(result: subprocess.CompletedProcess[str]) -> str:
    return _final_message(result.stderr) or _exit_status(result.returncode)


def _exit_status(code: int) -> str:
    try:
        return f"ended by {signal.Signals(-code).name}"  # how subprocess reports a signal; never on Windows
    # guardlint: ignore[exceptions/no-silent-fallback] this is the answer: the process was not ended by a signal
    except ValueError:
        return f"exit status {code}"


def _final_message(stderr: str) -> str:
    """The whole message of the exception that ended the child, or, without a traceback (a library ended the
    process), all it printed. The loader's messages have several lines, and the first names the missing library."""
    lines = [ln.rstrip() for ln in stderr.splitlines() if ln.strip()]
    if _TRACEBACK in lines:
        start = len(lines) - lines[::-1].index(_TRACEBACK)
        # below the header, the stack is indented and the exception is not
        message = next((i for i in range(start, len(lines)) if not lines[i][0].isspace()), start)
        lines = lines[message:]
    text = " ".join(ln.strip() for ln in lines)  # not one per line: the window would get too high
    end = max(_REASON_END, min(len(lines[-1].strip()), _REASON_LAST_LINE)) if lines else 0
    if len(text) <= _REASON_START + end:
        return text
    return f"{text[:_REASON_START].rstrip()} ... {text[-end:].lstrip()}"


def _last_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1].strip() if lines else ""


# ---- restarting with the library path --------------------------------------------------------
def can_restart(location: StirLocation, environ: Mapping[str, str] | None = None, platform: str | None = None) -> bool:
    """Linux and macOS read the library path only at start-up, so a STIR that needs it needs a new process.
    Not on Windows (the DLL folders are registered in-process), not in the packaged app, and not twice for
    the same library folders."""
    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform
    libs = library_dirs(location)
    return (
        bool(libs)
        and not plat.startswith("win")
        and not is_frozen()
        and env.get(RESTART_MARKER) != os.pathsep.join(libs)
    )


def restart_viewer(
    location: StirLocation,
    args: Sequence[str],
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    python: str = sys.executable,
    exec_fn: ExecFn = os.execve,
    config_file: Path | None = None,
    tested: bool = False,
) -> bool:
    """Replace this process with a new viewer that has STIR's library path set, instead of what an earlier
    restart added. Returns False, without doing anything, where that is not possible (see ``can_restart``);
    with the real ``os.execve`` it does not return otherwise. ``tested`` is for the mark (see ``StartMark``)."""
    if not can_restart(location, environ, platform):
        return False
    before = without_restart_library_path(os.environ if environ is None else environ, platform)
    env = build_library_env(location, before, platform)
    libraries = env[RESTART_MARKER] = os.pathsep.join(library_dirs(location))
    write_mark(_mark_path(config_file), StartMark(location.python_dir, libraries, os.getpid(), tested, time.time()))
    restart(args, env, python, exec_fn)
    return True


def restart_for_saved_path(
    args: Sequence[str],
    cli_path: str | None = None,
    environ: Mapping[str, str] | None = None,
    platform: str | None = None,
    config_file: Path | None = None,
    exec_fn: ExecFn = os.execve,
) -> str | None:
    """At start-up: restart once if the saved STIR needs its library folder, unless ``$STIR_PYTHON_PATH`` names
    another STIR that works. If that one needs its own library folder, the restart is for that one.

    If the last such restart ended before the viewer worked, the libraries are tested first, and the restart is
    left out if they fail. Returns what to tell the user then, else None."""
    env = os.environ if environ is None else environ
    mark = read_mark(_mark_path(config_file))
    if env.get(RESTART_MARKER):
        # started again without the folders, because Qt or numpy did not load with them
        undone = mark is not None and mark.library_dirs == env[RESTART_MARKER] and mark.failed()
        if mark is None or not undone or has_restart_library_path(env, platform):
            return None
        return _start_problem(mark.library_dirs, _check_at_start(mark.python_dir, env, platform), config_file)
    if (cli_path and cli_path.strip()) or is_frozen() or not saved_path_needs_library_path(config_file):
        return None
    candidates = stir_candidates(None, env, load_saved_path(config_file))
    if not candidates or candidates[-1].source is not StirPathSource.CONFIG:
        return None
    location, first = candidates[-1].location, candidates[0].location
    if not can_restart(location, env, platform):
        return None
    if first != location:
        check = check_stir(first.python_dir, env, platform)
        if check.ok and (not check.needs_library_path or check.library_path_is_set):
            return None
        if check.ok:
            location = first
    if has_library_path(location, env, platform):
        return None
    if not has_stir(Path(location.python_dir)) or python_mismatch(location) is not None:
        return None  # it cannot be used; opening a STIR file says why
    libraries = os.pathsep.join(library_dirs(location))
    failed = mark is not None and mark.library_dirs == libraries and mark.failed()
    if mark is not None and failed:
        check = _check_at_start(location.python_dir, env, platform)
        if check.ok and not check.needs_library_path:
            if location == candidates[-1].location:
                _forget_library_path(config_file)
            return None
        if check.ok and check.library_path_is_set:
            return None
        if not check.ok or mark.tested:
            return _start_problem(libraries, check, config_file)
        # else something else ended that start, such as Ctrl-C, or the libraries have been repaired
    restart_viewer(location, args, env, platform, exec_fn=exec_fn, config_file=config_file, tested=failed)
    return None


def _forget_library_path(config_file: Path | None) -> None:
    """The saved STIR loads without its library folder now: later starts need no restart, and so no test."""
    saved = load_saved_path(config_file)
    try:
        if saved is not None:
            save_path(saved, config_file)
    except OSError as exc:  # the mark stays then: the setting still asks for the restart that failed
        _log.info("cannot save that STIR no longer needs its library folder: %s", exc)
        return
    remove_mark(_mark_path(config_file))


def _check_at_start(python_dir: str, env: Mapping[str, str], platform: str | None) -> StirCheck:
    return check_stir(python_dir, env, platform, timeout=_START_TEST_TIMEOUT)


def _start_problem(libraries: str, check: StirCheck, config_file: Path | None) -> str:
    """What happened on the first line, and any details below it."""
    text = f"The viewer didn't finish starting with your STIR's libraries ({libraries}), so it opened without them."
    if check.ok:  # the test cannot tell when the libraries fit again
        return (
            f"{text} To try them again, save the folder in the STIR setup window, or delete {_mark_path(config_file)}."
        )
    return f"{text} STIR files may not open.\n{check.message}"


def finish_restart(
    environ: Mapping[str, str] | None = None, config_file: Path | None = None, platform: str | None = None
) -> None:
    """The viewer works with the library folders that a restart gave it, if any: remove the mark of that restart."""
    env = os.environ if environ is None else environ
    file = _mark_path(config_file)
    mark = read_mark(file)
    # not the mark of another viewer that is just starting
    if mark is not None and mark.pid == os.getpid() and has_restart_library_path(env, platform):
        remove_mark(file)


class _BackgroundCheck:
    """``check_stir`` in a thread of its own."""

    def __init__(self, path: str) -> None:
        self.path = path
        self._runs = ChildRuns()
        self._outcome: Future[StirCheck] = Future()
        # daemon: it must not keep a viewer that ends
        self._thread = threading.Thread(target=self._run, name="STIR test", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            self._outcome.set_result(check_stir(self.path, runs=self._runs))
        except BaseException as exc:  # noqa: BLE001 - result() raises it, in the thread that asks
            self._outcome.set_exception(exc)

    def done(self) -> bool:
        return self._outcome.done()

    def result(self) -> StirCheck:
        return self._outcome.result()

    def stop(self) -> None:
        self._runs.stop()


class StirSetupActions:
    """What the setup window does (the ``StirSetupService`` of the view model), plus the STIR path the
    loader should use now. ``restartable`` is False when the viewer was not started from the command line
    (e.g. ``launch()`` inside an IPython session, which a restart would end)."""

    def __init__(
        self,
        cli_path: str | None = None,
        theme: str | None = None,
        restartable: bool = False,
        restart: Callable[[StirLocation, Sequence[str]], bool] = restart_viewer,
        config_file: Path | None = None,
        restart_without: Callable[[Sequence[str]], bool] = restart_without_library_path,
        cache_mib: int | None = None,
    ) -> None:
        self.stir_path = cli_path
        self._cache_mib = cache_mib
        self._theme = theme
        self._restartable = restartable
        self._restart = restart
        self._restart_without = restart_without
        self._config_file = config_file
        self._test: _BackgroundCheck | None = None  # the one that runs
        self._needs_library_path: str | None = None  # the last tested path that does
        self._library_path_is_set = False  # by the user, for that path
        self.python_version = current_python()

    def initial_path(self) -> str:
        return self.stir_path or os.environ.get(ENV_VAR) or load_saved_path(self._config_file) or ""

    def start_test(self, path: str) -> None:
        self.cancel_test()
        self._test = _BackgroundCheck(expand_home(path))

    def cancel_test(self) -> None:
        test, self._test = self._test, None
        if test is not None:
            test.stop()

    def finished_test(self) -> StirCheck | None:
        test = self._test
        if test is None or not test.done():
            return None
        self._test = None
        check = test.result()
        self._needs_library_path = test.path if check.needs_library_path else None
        self._library_path_is_set = check.library_path_is_set
        return check

    def save(self, path: str) -> str:
        path = expand_home(path)
        file = save_path(path, self._config_file, needs_library_path=path == self._needs_library_path)
        remove_mark(_mark_path(self._config_file))  # the path has just been tested
        _remove_import_marks(locate_stir(path).python_dir, self._config_file)
        return str(file)

    def apply(self, path: str, file: str) -> str | None:
        """Use ``path`` from now on. Where the library path of this process does not fit it, restart (this does
        not return), or return what the user has to do if that is not possible. Otherwise the caller loads
        ``file`` again."""
        path = expand_home(path)
        self.stir_path = path  # beats a wrong --stir-path or $STIR_PYTHON_PATH in this session
        location = locate_stir(path)
        args = [
            "--stir-path",
            path,
            *(["--theme", self._theme] if self._theme else []),
            *([] if self._cache_mib is None else ["--cache-size", str(self._cache_mib)]),
            "--",
            file,
        ]
        if path != self._needs_library_path or self._library_path_is_set:
            # the folders of the STIR used before could give this one the wrong libraries
            if self._restartable and has_restart_library_path(os.environ):
                self._restart_without(args)
            return None
        if has_library_path(location) or (self._restartable and self._restart(location, args)):
            return None
        return (
            f"Your STIR folder is saved, but this STIR needs one more step. Set {library_path_var()} to "
            f"{os.pathsep.join(library_dirs(location))}, start Python again, and then open the file."
        )
