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
import json
import os
import posixpath
import re
import subprocess
import sys
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Final, Mapping, Sequence, cast

from ..model.stir_setup import StirCheck

ENV_VAR: Final = "STIR_PYTHON_PATH"
CONFIG_DIR_ENV_VAR: Final = "PET_PDV_CONFIG_DIR"         # overrides the config folder (tests, portable setups)
RESTART_MARKER: Final = "PET_PDV_STIR_RESTARTED"         # the library folders a restarted viewer was given
STIR_CONFIG_ENV_VAR: Final = "STIR_CONFIG_DIR"           # read by STIR itself: the folder with its tables
_STIR_CONFIG_TABLE: Final = "radionuclide_info.json"     # STIR cannot open a .hs file without it
APP_DIR_NAME: Final = "PETProjectionDataVisualization"
CONFIG_FILE_NAME: Final = "config.json"
_STIR_PATH_KEY: Final = "stir_path"
_NEEDS_LIBRARY_PATH_KEY: Final = "stir_needs_library_path"
_PACKAGE: Final = __name__.split(".")[0]
_PYTHON_FOLDER = re.compile(r"python(3\.\d+)")
_PYTHON_TAG = re.compile(r"(?:cpython-|cp)3(\d+)")
# what the dynamic loader or Python say when an extension was built for another Python version
_MISMATCH_HINTS = re.compile(r"compiled for|version mismatch|conflicts with this version of Python|"
                             r"undefined symbol: _?Py|PyInit__stir|python3\d+\.dll", re.IGNORECASE)

ExecFn = Callable[[str, list[str], dict[str, str]], object]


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


def current_python() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def is_frozen() -> bool:
    """Running as the packaged app, which carries its own STIR and has no separate Python interpreter."""
    return bool(getattr(sys, "frozen", False))


# ---- the config file -------------------------------------------------------------------------
def config_dir(environ: Mapping[str, str] | None = None, platform: str | None = None,
               home: Path | None = None) -> Path:
    """The per-user config folder of the platform (what ``QStandardPaths.AppConfigLocation`` gives)."""
    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform
    if env.get(CONFIG_DIR_ENV_VAR):
        return Path(env[CONFIG_DIR_ENV_VAR]).expanduser()
    home = Path.home() if home is None else home
    if plat.startswith("win"):
        base = Path(env["APPDATA"]) if env.get("APPDATA") else home / "AppData" / "Roaming"
    elif plat == "darwin":
        base = home / "Library" / "Application Support"
    else:
        xdg = env.get("XDG_CONFIG_HOME", "")
        base = Path(xdg) if xdg and posixpath.isabs(xdg) else home / ".config"   # XDG: relative values are invalid;
        # POSIX rules, not the host's: ntpath.isabs("/x") is False since Python 3.13
    return base / APP_DIR_NAME


def config_file_path(environ: Mapping[str, str] | None = None, platform: str | None = None) -> Path:
    return config_dir(environ, platform) / CONFIG_FILE_NAME


def _read_config(file: Path) -> dict[str, object]:
    try:
        text = file.read_text(encoding="utf-8")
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
    data = _read_config(file)
    data[_STIR_PATH_KEY] = os.path.abspath(os.path.expanduser(stir_path))
    data[_NEEDS_LIBRARY_PATH_KEY] = needs_library_path
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(file.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, file)     # atomic: a crash never leaves half a file
    return file


# ---- where STIR is ---------------------------------------------------------------------------
def _has_stir(folder: Path) -> bool:
    # a bare directory called "stir" (e.g. a conda environment) would import as an empty namespace package
    return (folder / "stir" / "__init__.py").is_file() or (folder / "stir.py").is_file()


def locate_stir(path: str) -> StirLocation:
    """Find the folder holding the ``stir`` module from what the user gave: that folder itself, an install
    prefix (``<prefix>/python``) or a conda environment (``lib/python3.X/site-packages``, ``Lib/site-packages``).
    A conda environment of another Python version is found too, so that the mismatch can be reported.
    If none of them has ``stir``, the path is taken as the module folder (the import reports what is wrong)."""
    p = Path(os.path.abspath(os.path.expanduser(path)))
    if _has_stir(p):
        if p.name.lower() == "site-packages":       # chosen inside a conda environment: find its root
            up = 2 if p.parent.name.lower().startswith("python") else 1
            return StirLocation(str(p), str(p.parents[up]))
        return StirLocation(str(p), str(p.parent))
    site = f"python{current_python()}"
    for candidate in (p / "python", p / "lib" / site / "site-packages", p / "Lib" / "site-packages",
                      *sorted(p.glob("lib/python3.*/site-packages"))):
        if _has_stir(candidate):
            return StirLocation(str(candidate), str(p))
    return StirLocation(str(p), str(p.parent))


def stir_candidates(cli: str | None, environ: Mapping[str, str], saved: str | None) -> list[ResolvedStirPath]:
    """The places to import STIR from, best first (see the module); empty for a plain ``import stir``.

    The command line is an explicit request: it is the only candidate, even if it does not exist (the
    import reports it). The environment variable and the saved setting are defaults: one that is not a
    folder is skipped with a warning."""
    if cli and cli.strip():
        return [ResolvedStirPath(locate_stir(cli.strip()), StirPathSource.CLI)]
    found: list[ResolvedStirPath] = []
    for value, source in ((environ.get(ENV_VAR), StirPathSource.ENV), (saved, StirPathSource.CONFIG)):
        if not value or not value.strip():
            continue
        location = locate_stir(value.strip())
        if os.path.isdir(location.python_dir):
            found.append(ResolvedStirPath(location, source))
        else:
            warnings.warn(f"the STIR path from {source.value} ({value!r}) is not a directory; ignoring it",
                          RuntimeWarning, stacklevel=2)
    return found


def find_stir_tables(prefix: str) -> str | None:
    """The folder with STIR's own tables under an install prefix or conda environment (newest version), or
    None. conda-forge's STIR does not find it by itself, and then cannot open any ``.hs`` file."""
    def version(folder: Path) -> list[int]:
        return [int(n) for n in re.findall(r"\d+", folder.parent.name)]
    root = Path(prefix)
    folders = [f for pattern in ("share/STIR-*/config", "Library/share/STIR-*/config") for f in root.glob(pattern)
               if (f / _STIR_CONFIG_TABLE).is_file()]
    return str(max(folders, key=version)) if folders else None


def set_stir_tables(location: StirLocation) -> None:
    """Point ``$STIR_CONFIG_DIR`` at the tables of the STIR in ``location``, unless it already names a folder
    that has them."""
    if os.path.isfile(os.path.join(os.environ.get(STIR_CONFIG_ENV_VAR, ""), _STIR_CONFIG_TABLE)):
        return
    tables = find_stir_tables(location.prefix)
    if tables is not None:
        os.environ[STIR_CONFIG_ENV_VAR] = tables


def library_dirs(location: StirLocation) -> list[str]:
    """STIR's shared-library folders under the install prefix that exist."""
    return [d for d in (os.path.join(location.prefix, sub) for sub in ("lib", "lib64")) if os.path.isdir(d)]


def windows_dll_dirs(location: StirLocation) -> list[str]:
    """Python >= 3.8 on Windows ignores PATH for extension-module dependencies: these folders must be
    registered with ``os.add_dll_directory`` (``<prefix>/bin``, ``<prefix>/lib``, and conda's ``Library/bin``)."""
    subs = ("bin", "lib", os.path.join("Library", "bin"))
    return [d for d in (os.path.join(location.prefix, sub) for sub in subs) if os.path.isdir(d)]


def _prepend(env: dict[str, str], var: str, dirs: Sequence[str]) -> None:
    old = [p for p in env.get(var, "").split(os.pathsep) if p]
    env[var] = os.pathsep.join([*dirs, *(p for p in old if p not in dirs)])


def library_path_var(platform: str | None = None) -> str:
    """The variable the dynamic loader of Linux or macOS reads at process start-up."""
    return "DYLD_LIBRARY_PATH" if (sys.platform if platform is None else platform) == "darwin" else "LD_LIBRARY_PATH"


def build_library_env(location: StirLocation, environ: Mapping[str, str] | None = None,
                      platform: str | None = None) -> dict[str, str]:
    """A copy of ``environ`` in which a new process on Linux or macOS finds STIR's shared libraries.

    Not ``PYTHONPATH``: a conda environment's ``site-packages`` would replace the viewer's own numpy and
    PySide6. ``import_stir`` puts STIR's folder on ``sys.path`` once those are loaded."""
    env = dict(os.environ if environ is None else environ)
    libs = library_dirs(location)
    if libs:
        _prepend(env, library_path_var(platform), libs)
    return env


def has_library_path(location: StirLocation, environ: Mapping[str, str] | None = None,
                     platform: str | None = None) -> bool:
    """Whether the process with ``environ`` was started with all of STIR's library folders on its path."""
    env = os.environ if environ is None else environ
    present = env.get(library_path_var(platform), "").split(os.pathsep)
    return all(d in present for d in library_dirs(location))


def without_restart_library_path(environ: Mapping[str, str], platform: str | None = None) -> dict[str, str]:
    """A copy of ``environ`` without the library folders that a restart of the viewer added to it."""
    env, var = dict(environ), library_path_var(platform)
    given = env.get(RESTART_MARKER, "").split(os.pathsep)
    kept = [d for d in env.get(var, "").split(os.pathsep) if d and d not in given]
    if kept:
        env[var] = os.pathsep.join(kept)
    else:
        env.pop(var, None)
    return env


# ---- the Test button -------------------------------------------------------------------------
def extension_python_versions(python_dir: str) -> set[str]:
    """Python versions (``"3.12"``) the ``_stir`` extension in ``python_dir`` was built for, from its file
    name (``_stir.cpython-312-x86_64-linux-gnu.so``, ``_stir.cp312-win_amd64.pyd``). Empty if untagged."""
    found: set[str] = set()
    for folder in (Path(python_dir), Path(python_dir) / "stir"):
        if folder.is_dir():
            for f in folder.glob("_stir*"):
                found.update(f"3.{m.group(1)}" for m in _PYTHON_TAG.finditer(f.name))
    folder = _PYTHON_FOLDER.fullmatch(Path(python_dir).parent.name)      # conda's extension has no tag
    if not found and folder is not None:
        found.add(folder.group(1))
    return found


def python_mismatch(location: StirLocation) -> str | None:
    """Why the STIR in ``location`` cannot work with this Python version, or None if nothing says so."""
    versions = extension_python_versions(location.python_dir)
    if not versions or current_python() in versions:
        return None
    return (f"This STIR was built for Python {', '.join(sorted(versions))}, but the viewer runs Python "
            f"{current_python()}. Use a STIR built for Python {current_python()}, or run the viewer with the "
            "Python STIR was built for.")


# What the viewer has loaded before it imports stir. The child does the same, so STIR is tested next to the
# viewer's own numpy and Qt, and a library path that breaks those is noticed before the viewer restarts.
VIEWER_MODULES: Final = ("numpy", "PySide6.QtWidgets", "pyqtgraph")
_VIEWER_BROKEN: Final = 3        # exit status of the script below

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
            print(exc, file=sys.stderr)
            sys.exit(3)
sys.path.insert(0, sys.argv[1])
for d in sys.argv[4:]:
    os.add_dll_directory(d)
import stir
if not hasattr(stir, "ProjData"):
    sys.exit("the 'stir' module found there is not STIR (it has no ProjData)")
print(getattr(stir, "__file__", "") or "")
"""


def _run_import(python: str, location: StirLocation, dll_dirs: Sequence[str], env: Mapping[str, str],
                strict: bool, timeout: float) -> subprocess.CompletedProcess[str]:
    # -P: never import from the current folder. UTF-8: a path may not fit the system's code page
    return subprocess.run([python, "-P", "-c", _IMPORT_SCRIPT, location.python_dir, "strict" if strict else "",
                           ",".join(VIEWER_MODULES), *dll_dirs],
                          env={**env, "PYTHONIOENCODING": "utf-8"}, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, check=False)


def check_stir(path: str, environ: Mapping[str, str] | None = None, platform: str | None = None,
               python: str = sys.executable, timeout: float = 60.0) -> StirCheck:
    """Try ``import stir`` from ``path`` in a child Python, the way the viewer would do it.

    On Linux and macOS a failed import is tried again with STIR's library folder on the loader's path; if
    only that works, the result says so (``needs_library_path``)."""
    text = path.strip()
    if not text:
        return StirCheck(False, "Enter the folder of your STIR installation.")
    plat = sys.platform if platform is None else platform
    location = locate_stir(text)
    if not os.path.isdir(location.python_dir):
        return StirCheck(False, f"The folder {location.python_dir} does not exist.")
    if not _has_stir(Path(location.python_dir)):
        return StirCheck(False, f"There is no 'stir' Python module in {location.python_dir}. Choose the STIR "
                                "install folder (the one containing python/stir) or the conda environment.")
    mismatch = python_mismatch(location)
    if mismatch is not None:
        return StirCheck(False, mismatch, version_mismatch=True)
    windows = plat.startswith("win")
    # what a new viewer starts with: a restarted one must not hide that the library path is needed
    env = without_restart_library_path(os.environ if environ is None else environ, plat)
    needs_library_path = False
    try:
        result = _run_import(python, location, windows_dll_dirs(location) if windows else [], env, False, timeout)
        if result.returncode != 0 and not windows and library_dirs(location):
            retry = _run_import(python, location, [], build_library_env(location, env, plat), True, timeout)
            if retry.returncode == _VIEWER_BROKEN:
                return StirCheck(False, "This STIR needs its library folder on the library path, but the viewer "
                                        f"itself cannot run with that folder: {_last_line(retry.stderr)}")
            needs_library_path = retry.returncode == 0
            result = retry
    except (OSError, subprocess.TimeoutExpired) as exc:
        return StirCheck(False, f"Could not run the test import: {exc}")
    if result.returncode == 0:
        where = _last_line(result.stdout) or location.python_dir
        return StirCheck(True, f"STIR imports correctly ({where}).", needs_library_path=needs_library_path)
    reason = _last_line(result.stderr) or f"exit status {result.returncode}"
    if _MISMATCH_HINTS.search(result.stderr):
        return StirCheck(False, f"STIR does not match this Python ({current_python()}): {reason}",
                         version_mismatch=True)
    return StirCheck(False, f"Importing STIR failed: {reason}")


def _last_line(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()]
    return lines[-1].strip() if lines else ""


# ---- restarting with the library path --------------------------------------------------------
def can_restart(location: StirLocation, environ: Mapping[str, str] | None = None,
                platform: str | None = None) -> bool:
    """Linux and macOS read the library path only at start-up, so a STIR that needs it needs a new process.
    Not on Windows (the DLL folders are registered in-process), not in the packaged app, and not twice for
    the same library folders."""
    env = os.environ if environ is None else environ
    plat = sys.platform if platform is None else platform
    libs = library_dirs(location)
    return bool(libs) and not plat.startswith("win") and not is_frozen() \
        and env.get(RESTART_MARKER) != os.pathsep.join(libs)


def restart_command(args: Sequence[str], python: str = sys.executable) -> list[str]:
    """The command line that starts the viewer again with ``args``. ``-P`` keeps the current folder, which may
    hold any downloaded files, off ``sys.path``; only a viewer run from its own source folder needs it."""
    from_source_folder = Path(__file__).resolve().parents[2] == Path.cwd()
    return [python, *([] if from_source_folder else ["-P"]), "-m", _PACKAGE, *args]


def _exec(args: Sequence[str], env: dict[str, str], python: str, exec_fn: ExecFn) -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (AttributeError, OSError, ValueError):   # no console (GUI launch) or already closed
            pass
    command = restart_command(args, python)
    exec_fn(command[0], command, env)


def restart_viewer(location: StirLocation, args: Sequence[str], environ: Mapping[str, str] | None = None,
                   platform: str | None = None, python: str = sys.executable,
                   exec_fn: ExecFn = os.execve) -> bool:
    """Replace this process with a new viewer that has STIR's library path set. Returns False, without
    doing anything, where that is not possible (see ``can_restart``); with the real ``os.execve`` it does
    not return otherwise."""
    if not can_restart(location, environ, platform):
        return False
    env = build_library_env(location, environ, platform)
    env[RESTART_MARKER] = os.pathsep.join(library_dirs(location))
    _exec(args, env, python, exec_fn)
    return True


def restart_for_saved_path(args: Sequence[str], cli_path: str | None = None,
                           environ: Mapping[str, str] | None = None, platform: str | None = None,
                           config_file: Path | None = None, exec_fn: ExecFn = os.execve) -> bool:
    """At start-up: restart once if the saved STIR is the one to use and needs its library folder."""
    if (cli_path and cli_path.strip()) or is_frozen() or not saved_path_needs_library_path(config_file):
        return False
    env = os.environ if environ is None else environ
    candidates = stir_candidates(None, env, load_saved_path(config_file))
    if not candidates or candidates[0].source is not StirPathSource.CONFIG:
        return False
    location = candidates[0].location
    if has_library_path(location, env, platform):
        return False
    return restart_viewer(location, args, env, platform, exec_fn=exec_fn)


def restart_without_library_path(args: Sequence[str], environ: Mapping[str, str] | None = None,
                                 platform: str | None = None, exec_fn: ExecFn = os.execve) -> bool:
    """The viewer's own modules do not load: if this process was restarted with STIR's library folders, start
    again without them. The marker stays, so the same folders are not tried again."""
    before = os.environ if environ is None else environ
    env = without_restart_library_path(before, platform)
    var = library_path_var(platform)
    if env.get(var, "") == before.get(var, ""):
        return False
    _exec(args, env, sys.executable, exec_fn)
    return True


class StirSetupActions:
    """What the setup window does (the ``StirSetupService`` of the view model), plus the STIR path the
    loader should use now. ``restartable`` is False when the viewer was not started from the command line
    (e.g. ``launch()`` inside an IPython session, which a restart would end)."""

    def __init__(self, cli_path: str | None = None, theme: str | None = None, restartable: bool = False,
                 restart: Callable[[StirLocation, Sequence[str]], bool] = restart_viewer,
                 config_file: Path | None = None) -> None:
        self.stir_path = cli_path
        self._theme = theme
        self._restartable = restartable
        self._restart = restart
        self._config_file = config_file
        self._needs_library_path: str | None = None      # the last tested path that does

    def initial_path(self) -> str:
        return self.stir_path or os.environ.get(ENV_VAR) or load_saved_path(self._config_file) or ""

    def test(self, path: str) -> StirCheck:
        check = check_stir(path)
        self._needs_library_path = path if check.needs_library_path else None
        return check

    def save(self, path: str) -> str:
        return str(save_path(path, self._config_file, needs_library_path=path == self._needs_library_path))

    def apply(self, path: str, file: str) -> str | None:
        """Use ``path`` from now on. If it needs the library path, restart with it (this does not return), or
        return what the user has to do where that is not possible. Otherwise the caller loads ``file`` again."""
        self.stir_path = path          # beats a wrong --stir-path or $STIR_PYTHON_PATH in this session
        if path != self._needs_library_path:
            return None
        location = locate_stir(path)
        if has_library_path(location):
            return None
        if self._restartable:
            args = ["--stir-path", path, *(["--theme", self._theme] if self._theme else []), "--", file]
            if self._restart(location, args):
                return None
        return (f"The STIR path is saved, but this STIR also needs {library_path_var()} to be set before Python "
                f"starts. Set it to {os.pathsep.join(library_dirs(location))}, start Python again and open the "
                "file.")
