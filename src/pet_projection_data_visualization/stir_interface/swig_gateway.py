# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Gateway to the real ``stir`` SWIG module. This is the ONLY file that touches ``stir`` objects.

``stir`` is a compiled extension that is not on PyPI, so it is imported lazily. Lookup order,
see ``import_stir``:

1. an explicit directory (``--stir-path``, ``STIR_PYTHON_PATH``, or the path saved by the setup window;
   see ``stir_config``), e.g. the ``<CMAKE_INSTALL_PREFIX>/python`` of a source build;
2. whatever ``import stir`` finds in the active environment (e.g. conda-forge ``stir``).
"""

from __future__ import annotations

import functools
import importlib
import importlib.machinery
import importlib.util
import os
import re
import sys
import warnings
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any, TypeAlias, TypeVar

import numpy as np
import numpy.typing as npt

from .gateway import ProjDataLayout, StirNotFoundError
from .leaked_arrays import ArrayReader
from .stir_config import (
    ENV_VAR,
    ResolvedStirPath,
    StirLocation,
    has_stir,
    is_dir,
    is_frozen,
    load_saved_path,
    locate_stir,
    python_mismatch,
    set_stir_tables,
    stir_candidates,
    windows_dll_dirs,
)

__all__ = ["ENV_VAR", "SwigProjData", "SwigStirGateway", "import_stir"]

# The SWIG-generated ``stir`` module ships no type information, so the module and every object it returns
# (ProjData, segments, sinograms, ...) are dynamic. This alias is the one place in the package where ``Any``
# is allowed; everything this file hands to other layers is converted to plain Python / numpy types first.
StirObject: TypeAlias = Any  # pyrefly: ignore[explicit-any]  # SWIG has no types, see above

_T = TypeVar("_T")


def _add_windows_dll_dirs(location: StirLocation) -> list[Callable[[], object]]:
    """Python >= 3.8 on Windows ignores PATH for extension-module dependencies, so register the
    install prefix's bin/lib directories explicitly (see ``stir_config.windows_dll_dirs``). Returns what
    unregisters them again."""
    add = getattr(os, "add_dll_directory", None)
    if add is None:
        return []
    return [add(d).close for d in windows_dll_dirs(location)]


def _module_dir(module: ModuleType) -> str | None:
    """The folder that holds ``module`` (a ``stir`` package, or ``stir.py`` in older STIR versions)."""
    f = getattr(module, "__file__", None)
    if not f:
        return None
    file = Path(os.path.abspath(f))  # noqa: PTH100 - Path.resolve() would follow links
    return str(file.parent.parent if file.name.startswith("__init__.") else file.parent)


# where stir came from after a better candidate failed: later calls need not warn about that again
_fallback_dir: str | None = None


def _import_from(location: StirLocation | None) -> ModuleType:
    """``import stir``, looking in ``location`` first. ``sys.path`` and ``sys.modules`` are left as they were
    after a failure, so the next attempt starts clean."""
    before_path, before_modules = list(sys.path), set(sys.modules)
    path = None if location is None else location.python_dir
    unregister: list[Callable[[], object]] = []
    if location is not None:
        if not has_stir(Path(location.python_dir)):  # or another STIR would be used without a word
            raise ImportError(f"STIR isn't in this folder: {location.python_dir}")
        mismatch = python_mismatch(location)
        if mismatch is not None:
            raise ImportError(mismatch)
        sys.path.insert(0, location.python_dir)
        unregister = _add_windows_dll_dirs(location)
    try:
        module = importlib.import_module("stir")
        if not hasattr(module, "ProjData"):
            raise ImportError("the 'stir' module found is not STIR (it has no ProjData)")
    except Exception:
        for name in set(sys.modules) - before_modules:
            if name.split(".")[0] in ("stir", "_stir"):
                del sys.modules[name]
        sys.path[:] = before_path
        for close in unregister:  # a DLL of this STIR must not end up in the next one
            close()
        raise
    # last, not first: a conda environment's site-packages must not replace the viewer's own packages
    sys.path[:] = before_path if path is None or path in before_path else [*before_path, path]
    return module


def _use_tables_of(module: ModuleType) -> None:
    where = _module_dir(module)
    if where is not None:
        set_stir_tables(locate_stir(where))


def import_stir(
    extra_path: str | None = None, environ: Mapping[str, str] | None = None, config_file: Path | None = None
) -> ModuleType:
    """Import and return the ``stir`` module, looked for as ``stir_config`` says: ``extra_path``
    (``--stir-path``), ``$STIR_PYTHON_PATH``, the saved setting, then plain ``import stir``.

    * ``extra_path`` is an explicit request: it must exist and work.
    * The environment variable and the saved setting are defaults: one that does not exist or does not
      import is skipped with a warning.
    * The packaged app has its own STIR, so it ignores the saved setting.
    * A ``stir`` that is already imported cannot be replaced (it is a compiled extension); if it comes from
      somewhere else than the requested path a warning says which one is used.
    """
    global _fallback_dir
    explicit = bool(extra_path and extra_path.strip())
    saved = None if explicit or is_frozen() else load_saved_path(config_file)
    candidates = stir_candidates(extra_path, os.environ if environ is None else environ, saved)
    if explicit and not is_dir(candidates[0].location.python_dir):
        raise StirNotFoundError(f"STIR python path does not exist: {candidates[0].location.python_dir}")
    loaded = sys.modules.get("stir")
    if loaded is not None:
        where = _module_dir(loaded)
        if candidates and where is not None and (explicit or where != _fallback_dir):
            path = candidates[0].location.python_dir
            if os.path.normcase(where) != os.path.normcase(path):
                warnings.warn(
                    f"'stir' is already imported from {where}; it cannot be replaced by the one in "
                    f"{path} in this Python session, so the already imported one is used",
                    RuntimeWarning,
                    stacklevel=2,
                )
        _use_tables_of(loaded)
        return loaded
    attempts: list[ResolvedStirPath | None] = [*candidates]
    if not explicit:
        attempts.append(None)  # plain ``import stir``
    failures: list[tuple[str, Exception]] = []
    for attempt in attempts:
        try:
            module = _import_from(None if attempt is None else attempt.location)
        except Exception as exc:  # noqa: BLE001 - a build that does not fit can fail in any way
            failures.append((_origin(attempt), exc))
            continue
        for origin, exc in failures:
            warnings.warn(
                f"could not import 'stir'{origin}, so another STIR is used: {exc}", RuntimeWarning, stacklevel=2
            )
        _fallback_dir = _module_dir(module) if failures else None
        _use_tables_of(module)
        return module
    origin, first = failures[0]  # the place the user asked for, not the last resort
    raise StirNotFoundError(
        f"Could not import the 'stir' module{origin}.\n"
        "  * conda:        conda install -c conda-forge stir   (then run inside that environment)\n"
        "  * source build: pass --stir-path <install prefix>/python (or set STIR_PYTHON_PATH) and make\n"
        "                  sure the STIR shared libraries are on LD_LIBRARY_PATH / DYLD_LIBRARY_PATH / PATH.\n"
        f"  Original error: {first}"
    ) from first


def _origin(attempt: ResolvedStirPath | None) -> str:
    return "" if attempt is None else f" from {attempt.location.python_dir} (given by {attempt.source.value})"


STIR_MISSING_HINT = (
    "Interfile (.hs) files need it. Open one to choose where STIR is installed, or start the viewer "
    "with --stir-path. To install STIR: conda install -c conda-forge stir"
)


def probe_stir(
    extra_path: str | None = None, environ: Mapping[str, str] | None = None, config_file: Path | None = None
) -> tuple[bool, str]:
    """Can ``import_stir`` find ``stir``, and where? Looks in the same places in the same order, without
    importing it (importing the compiled module is slow), so (True, ...) means found, loaded when a file needs it."""
    loaded = sys.modules.get("stir")
    if loaded is not None:
        return True, f"STIR loaded from {_module_dir(loaded) or 'an unknown location'}"
    explicit = bool(extra_path and extra_path.strip())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # import_stir warns about places that do not exist
        saved = None if explicit or is_frozen() else load_saved_path(config_file)
        candidates = stir_candidates(extra_path, os.environ if environ is None else environ, saved)
    problem = None
    for candidate in candidates:
        folder, origin = candidate.location.python_dir, candidate.source.value
        if not is_dir(folder):
            reason: str | None = f"STIR python path from {origin} does not exist: {folder}"
        elif not has_stir(Path(folder)):
            reason = f"STIR not found in {folder} ({origin})"
        else:
            reason = python_mismatch(candidate.location)
        if reason is None:
            return True, f"STIR found in {folder} ({origin}); loaded when a file needs it"
        problem = problem or reason
    if explicit:  # an explicit request: import_stir looks nowhere else
        return False, problem or f"STIR not found. {STIR_MISSING_HINT}"
    try:
        spec = importlib.util.find_spec("stir")
    # guardlint: ignore[exceptions/no-silent-fallback] the status line then says that STIR was not found
    except (ImportError, ValueError):
        spec = None
    if spec is None or spec.origin is None:  # no origin: only a folder of that name, not a Python package
        return False, problem or f"STIR not found. {STIR_MISSING_HINT}"
    return True, f"STIR found in {Path(spec.origin).parent}; loaded when a file needs it"


def _try(fn: Callable[[], _T]) -> _T | None:
    """Best-effort call for optional metadata; STIR API details vary between versions."""
    try:
        return fn()
    # guardlint: ignore[exceptions/no-silent-fallback] only metadata() uses it: the line is left out of the details
    except Exception:  # noqa: BLE001 - metadata only, never fatal
        return None


class SwigProjData:
    """Handle for one ``stir.ProjData``."""

    def __init__(self, stir_module: StirObject, projdata: StirObject, name: str) -> None:
        self._stir = stir_module
        self._pd = projdata
        self.name = name
        self._layout = self._read_layout()
        self._layout_checked = False
        self._arrays = ArrayReader()  # frees what as_array() returns, where STIR itself does not

    def _read_layout(self) -> ProjDataLayout:
        pd = self._pd
        lo, hi = pd.get_min_segment_num(), pd.get_max_segment_num()
        return ProjDataLayout(
            min_segment=lo,
            max_segment=hi,
            min_view=pd.get_min_view_num(),
            max_view=pd.get_max_view_num(),
            min_tangential=pd.get_min_tangential_pos_num(),
            max_tangential=pd.get_max_tangential_pos_num(),
            min_tof=pd.get_min_tof_pos_num(),
            max_tof=pd.get_max_tof_pos_num(),
            axial_ranges={s: (pd.get_min_axial_pos_num(s), pd.get_max_axial_pos_num(s)) for s in range(lo, hi + 1)},
        )

    def layout(self) -> ProjDataLayout:
        return self._layout

    def metadata(self) -> dict[str, str]:
        pd = self._pd
        extra: dict[str, str] = {}
        # every attribute access happens inside the lambda, so a missing method is also tolerated
        info = _try(lambda: pd.get_proj_data_info())
        scanner = _try(lambda: info.get_scanner()) if info is not None else None
        if scanner is not None:
            for label, getter in (("scanner", "get_name"), ("timing resolution (ps)", "get_timing_resolution")):
                value = _try(lambda g=getter: getattr(scanner, g)())
                if value not in (None, "", 0, 0.0):
                    extra[label] = str(value)
        mash = _try(lambda: info.get_tof_mash_factor()) if info is not None else None
        if mash is not None:
            extra["TOF mashing factor"] = str(mash)
        return extra

    def _segment_by_view(self, segment: int, tof_bin: int) -> StirObject:
        # The (segment, timing_pos) overload is declared on ProjData *and* overridden by every subclass
        # (ProjDataInMemory, ProjDataFromStream, ...). The SegmentIndices overload is an inline on ProjData
        # only, which C++ name hiding (and so SWIG) does not carry over to the subclasses; it is the fallback.
        try:
            return self._pd.get_segment_by_view(segment, tof_bin)
        # guardlint: ignore[exceptions/no-silent-fallback] the other overload; if that fails too, it raises
        except TypeError:
            return self._pd.get_segment_by_view(self._stir.SegmentIndices(segment, tof_bin))

    def read_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """One sinogram (views, tangential), via ``ProjData.get_sinogram(ax_pos, segment, False, timing_pos)``."""
        sino = self._pd.get_sinogram(axial, segment, False, tof_bin)
        arr = self._arrays.read(sino.as_array)
        lay = self._layout
        expected = (lay.max_view - lay.min_view + 1, lay.max_tangential - lay.min_tangential + 1)
        if arr.shape != expected:
            raise RuntimeError(
                f"unexpected sinogram shape {arr.shape} for segment {segment}, axial {axial}, "
                f"expected {expected} (views, tangential)"
            )
        return arr

    def read_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        seg = self._segment_by_view(segment, tof_bin)
        lay = self._layout
        a_lo, a_hi = lay.axial_ranges[segment]
        # read at most once: a cheap stand-in for the segment in the reader's trial, and for the axis check
        first_sinogram = functools.cache(lambda: seg.get_sinogram(a_lo))
        arr = self._arrays.read(seg.as_array, trial=lambda: first_sinogram().as_array())
        expected = (lay.max_view - lay.min_view + 1, a_hi - a_lo + 1, lay.max_tangential - lay.min_tangential + 1)
        if arr.shape != expected:
            raise RuntimeError(
                f"unexpected array shape {arr.shape} for segment {segment}, expected {expected} "
                "(views, axial, tangential). The STIR array layout may have changed."
            )
        if not self._layout_checked:
            self._check_axis_order(first_sinogram, arr)
        return arr

    def _check_axis_order(self, first_sinogram: Callable[[], StirObject], arr: npt.NDArray[np.float32]) -> None:
        """Compare against STIR's own sinogram accessor once, to catch axis-order surprises
        that the shape check cannot see (e.g. when views == axial positions)."""
        try:
            ref = self._arrays.read(first_sinogram().as_array)
        except Exception as exc:  # noqa: BLE001 - the data may still be right, so it is shown, with a warning
            warnings.warn(f"could not check the axis order of the STIR data: {exc}", RuntimeWarning, stacklevel=3)
            self._layout_checked = True  # warn once
            return
        if ref.shape == arr[:, 0, :].shape and not np.array_equal(ref, arr[:, 0, :], equal_nan=True):
            raise RuntimeError(
                "segment.as_array() does not match segment.get_sinogram(); "
                "assumed axis order (view, axial, tangential) is wrong for this STIR version."
            )
        self._layout_checked = True


class SwigStirGateway:
    """``StirGateway`` backed by the real ``stir`` module (or a stand-in passed as ``stir_module``)."""

    def __init__(self, stir_module: StirObject = None, stir_path: str | None = None) -> None:
        self._stir = stir_module if stir_module is not None else import_stir(stir_path)

    @property
    def stir_version(self) -> tuple[int, int] | None:
        """STIR's Python module has no version number, but the name of its documentation folder, which is compiled
        in, ends with it (``.../doc/STIR-6.5``; conda-forge's is followed by NUL characters).
        ``$STIR_DOC_DIR`` replaces that folder, and then says nothing about the version."""
        if "STIR_DOC_DIR" in os.environ:
            return None
        try:
            doc_dir = str(self._stir.get_STIR_doc_dir())
        # guardlint: ignore[exceptions/no-silent-fallback] older STIR lacks it: None says that the version is unknown
        except AttributeError:
            return None
        found = re.findall(r"STIR-(\d+)\.(\d+)", doc_dir)
        return (int(found[-1][0]), int(found[-1][1])) if found else None

    def open(self, filename: str) -> SwigProjData:
        name = os.fspath(filename)
        try:
            pd = self._stir.ProjData.read_from_file(name)
        except RuntimeError as exc:  # STIR reports I/O problems as RuntimeError
            raise OSError(f"STIR could not read '{name}': {exc}") from exc
        return SwigProjData(self._stir, pd, name)

    def wrap(self, projdata: StirObject) -> SwigProjData:
        return SwigProjData(self._stir, projdata, "ProjData object")
