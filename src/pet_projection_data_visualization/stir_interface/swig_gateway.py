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

import contextlib
import functools
import importlib
import importlib.machinery
import importlib.util
import logging
import math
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

from ..model.file_types import FILE_CHANGED
from ..model.geometry import GeometryNote, ScannerGeometry
from ..model.header import HeaderMismatchError
from ..model.stir_setup import StirInUse
from .gateway import ProjDataLayout, StirNotFoundError
from .hdf5_links import refuse_references
from .import_mark import import_marked
from .interfile_header import FileWatch, file_identity
from .leaked_arrays import ArrayReader, check_memory
from .one_thread import one_thread
from .own_folder import in_stirs_folder
from .stir_config import (
    ENV_VAR,
    ResolvedStirPath,
    StirLocation,
    chosen_stir_paths,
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
from .stir_messages import ConsoleOutput, capture_console
from .tof_limit import GE_TOF_REFUSED

__all__ = ["ENV_VAR", "SwigProjData", "SwigStirGateway", "import_stir"]

# The SWIG-generated ``stir`` module ships no type information, so the module and every object it returns
# (ProjData, segments, sinograms, ...) are dynamic. This alias is the one place in the package where ``Any``
# is allowed; everything this file hands to other layers is converted to plain Python / numpy types first.
StirObject: TypeAlias = Any  # pyrefly: ignore[explicit-any]  # SWIG has no types, see above

_T = TypeVar("_T")
_log = logging.getLogger(__name__)
_UNKNOWN_KEYWORD = "unrecognized keyword"
_MAX_MESSAGES, _MAX_MESSAGE = 3, 300  # of STIR in one error: how many, and how long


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


def _why_not_stir(module: ModuleType) -> str | None:
    """What to tell the user if ``module`` is another module that is also called ``stir``, else None."""
    # guardlint: ignore[attributes/no-dynamic-access] asks whether an unknown module is STIR, which has no types
    if hasattr(module, "ProjData"):
        return None
    where = _module_dir(module)
    if where is None and module.__spec__ is not None:  # a bare folder called "stir" imports without a __file__
        where = next((str(Path(p).parent) for p in module.__spec__.submodule_search_locations or ()), None)
    origin = "" if where is None else f", imported from {where},"
    return f"The Python module 'stir'{origin} is not the STIR library (it has no ProjData)"


# the places that were tried before the STIR in use, and why each failed: later calls need not warn about them again
_failed: dict[ResolvedStirPath, str] = {}


def _plain_location() -> StirLocation | None:
    """Where plain ``import stir`` would find it. None if nowhere: that import cannot end the process."""
    try:
        spec = importlib.util.find_spec("stir")
    # guardlint: ignore[exceptions/no-silent-fallback] the import that follows says why
    except (ImportError, ValueError):
        return None
    if spec is None or not spec.has_location or spec.origin is None:
        return None
    file = Path(os.path.abspath(spec.origin))  # noqa: PTH100 - see _module_dir
    return locate_stir(str(file.parent.parent if spec.submodule_search_locations is not None else file.parent))


def _import_from(location: StirLocation | None, config_file: Path | None = None) -> ModuleType:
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
        found = _plain_location() if location is None else location
        folder = sys.prefix if found is None else found.python_dir
        with (
            contextlib.nullcontext() if found is None else import_marked(found, location is not None, config_file),
            in_stirs_folder(folder),  # after the mark, whose path may be relative
        ):
            module = importlib.import_module("stir")
        problem = _why_not_stir(module)
        if problem is not None:
            raise ImportError(problem)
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


def _same_folder(a: str, b: str) -> bool:
    """Also when one of the two is a link to the other."""
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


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
      somewhere else than the requested path a warning says which one is used. If it is another module of that
      name, this is a plain ``ImportError``: choosing a STIR folder, which the viewer offers after a
      ``StirNotFoundError``, would not help.
    """
    return _find_stir(extra_path, environ, config_file)[0]


def _find_stir(
    extra_path: str | None = None, environ: Mapping[str, str] | None = None, config_file: Path | None = None
) -> tuple[ModuleType, tuple[str, ...]]:
    """``import_stir``, and why each better place that the user chose is not used (see ``StirInUse.not_used``)."""
    global _failed
    explicit = bool(extra_path and extra_path.strip())
    saved = None if explicit or is_frozen() else load_saved_path(config_file)
    env = os.environ if environ is None else environ
    candidates = stir_candidates(extra_path, env, saved)
    choices = chosen_stir_paths(extra_path, env, saved)
    if explicit and not is_dir(candidates[0].location.python_dir):
        raise StirNotFoundError(f"STIR python path does not exist: {candidates[0].location.python_dir}")
    loaded = sys.modules.get("stir")
    if loaded is not None:
        problem = _why_not_stir(loaded)
        if problem is not None:
            raise ImportError(f"{problem}. Restart Python and open the file without importing that module first.")
        where = _module_dir(loaded)
        not_used: list[str] = []
        for choice, missing in choices:
            path = choice.location.python_dir
            if missing is None and (where is None or _same_folder(where, path)):
                break
            known = missing or _failed.get(choice)
            if known is not None:
                not_used.append(known)
                continue
            why = (
                f"'stir' is already imported from {where}; it cannot be replaced by the one in "
                f"{path} in this Python session, so the already imported one is used"
            )
            warnings.warn(why, RuntimeWarning, stacklevel=3)
            not_used.append(why)
            break  # this one would have been used, so the others do not matter
        _use_tables_of(loaded)
        return loaded, tuple(not_used)
    attempts: list[ResolvedStirPath | None] = [*candidates]
    if not explicit:
        attempts.append(None)  # plain ``import stir``
    failures: list[tuple[str, Exception]] = []
    for attempt in attempts:
        try:
            module = _import_from(None if attempt is None else attempt.location, config_file)
        except Exception as exc:  # noqa: BLE001 - a build that does not fit can fail in any way
            failures.append((_origin(attempt), exc))
            continue
        for origin, exc in failures:
            warnings.warn(
                f"could not import 'stir'{origin}, so another STIR is used: {exc}", RuntimeWarning, stacklevel=3
            )
        _failed = {
            tried: f"could not import 'stir'{origin}: {exc}"
            for tried, (origin, exc) in zip(candidates, failures, strict=False)
        }
        _use_tables_of(module)
        before = choices if attempt is None else choices[: [choice for choice, _ in choices].index(attempt)]
        return module, tuple(missing or _failed[choice] for choice, missing in before)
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
        wrong = _why_not_stir(loaded)
        if wrong is not None:
            return False, wrong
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
    # guardlint: ignore[exceptions/no-silent-fallback] used where the caller can do without the value
    except Exception:  # noqa: BLE001 - optional values only, never fatal
        return None


def _why_not_read(exc: RuntimeError, messages: tuple[str, ...]) -> str:
    """STIR's reason, short enough for the window. The exception often says only "unsupported file format"; the
    warnings before it then tell what is wrong, the last ones best. Unknown keywords do not stop STIR."""
    said = " ".join(str(exc).removeprefix("\nERROR: ").split())
    warned = [message for message in messages if message not in said and _UNKNOWN_KEYWORD not in message]
    if not warned:
        return said
    shown = [m if len(m) <= _MAX_MESSAGE else f"{m[:_MAX_MESSAGE]}…" for m in warned[-_MAX_MESSAGES:]]
    if len(warned) > _MAX_MESSAGES:
        shown.append(f"the log has {len(warned) - _MAX_MESSAGES} more")
    if "Unsupported file format" not in said:
        shown.insert(0, said)
    return "; ".join(shown)


def _ring_differences(info: StirObject, h: dict[int, float]) -> dict[int, tuple[int, int]]:
    """The lowest and highest ring difference merged in each segment, with the sign of ``h``. Fails with older
    versions of STIR (6.3, for one), whose Python class for the data of an opened file has no such methods."""
    result: dict[int, tuple[int, int]] = {}
    for seg, half in h.items():
        low, high = int(info.get_min_ring_difference(seg)), int(info.get_max_ring_difference(seg))
        result[seg] = (-high, -low) if (low + high) * half < 0 else (low, high)
    return result


def _axial_positions(
    info: StirObject, new_bin: Callable[..., StirObject], ranges: dict[int, tuple[int, int]], ring_spacing: float
) -> dict[int, tuple[float, ...]] | None:
    """``get_m`` of every axial position, by segment, worked out as STIR does: each segment is centred in the
    scanner. None if that puts compressed data where no pair of rings is. Uncompressed data that is not centred
    on the rings gets positions half a ring off, as in STIR, which only warns about it.

    ``get_m`` itself must not be called for such data, for example compressed data with one axial position
    trimmed off: STIR then throws where Python cannot catch it, which ends the process."""
    result: dict[int, tuple[float, ...]] = {}
    for seg, (first, last) in ranges.items():
        step = float(info.get_sampling_in_m(new_bin(seg, 0, first, 0)))
        two_per_ring = step < 0.75 * ring_spacing
        if two_per_ring and (first + last) % 2:
            return None
        result[seg] = tuple((axial - (first + last) / 2) * step for axial in range(first, last + 1))
    return result


def _is_out_of_memory(exc: Exception) -> bool:
    """STIR passes on C++'s own message, which differs between compilers, in a ``RuntimeError``."""
    return re.search("bad.alloc", str(exc)) is not None


class SwigProjData:
    """Handle for one ``stir.ProjData``. If there is a file, ``reopen`` gives a new one for it and ``watch``
    notices that it was written to."""

    def __init__(
        self,
        stir_module: StirObject,
        projdata: StirObject,
        name: str,
        reopen: Callable[[], StirObject] | None = None,
        watch: FileWatch | None = None,
        warnings: tuple[str, ...] = (),
    ) -> None:
        self._stir = stir_module
        self._pd = projdata
        self._reopen = reopen
        self._watch = watch
        self.name = name
        self.warnings = warnings
        self._layout = self._read_layout(projdata)
        self._layout_checked = False
        self._has_single_sinograms = True  # until STIR says otherwise, see _sinogram
        self._arrays = ArrayReader()  # frees what as_array() returns, where STIR itself does not

    @staticmethod
    def _read_layout(pd: StirObject) -> ProjDataLayout:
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
            tof_mash_factor=_try(lambda: int(pd.get_proj_data_info().get_tof_mash_factor())) or 0,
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

    def geometry(self) -> ScannerGeometry | GeometryNote:
        try:
            return self._read_geometry()
        except Exception:  # noqa: BLE001 - an extra: whatever goes wrong, the data can still be viewed
            _log.warning("%s: the scanner geometry could not be read", self.name, exc_info=True)
            return GeometryNote.UNREADABLE

    def _read_geometry(self) -> ScannerGeometry | GeometryNote:
        """Read the position of every bin. On a cylindrical scanner phi, s, m and h each depend only on the
        bin numbers they are read for here, which is not so for the other scanner types.

        Depending on the version of STIR and on where the data came from, ``get_proj_data_info`` may return
        STIR's base class in Python, which has no methods for detector and ring pairs.

        Two STIR methods can end the process, which cannot be caught, so do not call them: ``get_m`` (see
        ``_axial_positions``) and the scanner's ``get_num_transaxial_blocks``, which divides by zero for an
        unknown scanner."""
        info = self._pd.get_proj_data_info()
        if type(info).__name__.startswith(("ProjDataInfoBlocksOnCylindrical", "ProjDataInfoGeneric")):
            return GeometryNote.NOT_CYLINDRICAL  # STIR 6.5 has these types, but no ``get_scanner`` for them in Python
        scanner = info.get_scanner()
        try:
            kind = str(scanner.get_scanner_geometry())
        # guardlint: ignore[exceptions/no-silent-fallback] an old STIR has no such method, and cylindrical scanners only
        except AttributeError:
            kind = "Cylindrical"
        if kind != "Cylindrical":
            return GeometryNote.NOT_CYLINDRICAL
        radius, spacing = float(scanner.get_effective_ring_radius()), float(scanner.get_ring_spacing())
        rings, detectors = int(scanner.get_num_rings()), int(scanner.get_num_detectors_per_ring())
        if min(radius, spacing, rings, detectors) <= 0:
            return GeometryNote.MISSING

        lay, new_bin = self._layout, self._stir.Bin
        # far more bins than detectors: a wrong header, and reading the position of each could take minutes
        if max(lay.max_view - lay.min_view, lay.max_tangential - lay.min_tangential) > 10 * detectors:
            return GeometryNote.UNREADABLE
        segments = range(lay.min_segment, lay.max_segment + 1)
        view, segment = lay.min_view, 0 if 0 in segments else lay.min_segment
        axial = lay.axial_ranges[segment][0]
        m = _axial_positions(info, new_bin, {seg: lay.axial_ranges[seg] for seg in segments}, spacing)
        if m is None:
            return GeometryNote.UNREADABLE
        tangentials = range(lay.min_tangential, lay.max_tangential + 1)
        centre = min(tangentials, key=abs)
        s = tuple(float(info.get_s(new_bin(segment, view, axial, t))) for t in tangentials)
        half_chord = math.sqrt(radius**2 - s[centre - lay.min_tangential] ** 2)
        k = None
        if lay.max_tof > lay.min_tof:
            k = tuple(
                float(info.get_k(new_bin(segment, view, axial, centre, tof)))
                for tof in range(lay.min_tof, lay.max_tof + 1)
            )
        h = {
            seg: float(info.get_tantheta(new_bin(seg, view, lay.axial_ranges[seg][0], centre))) * half_chord
            for seg in segments
        }
        crystals_around = _try(lambda: int(scanner.get_num_transaxial_crystals_per_block())) or 0
        crystals_along = _try(lambda: int(scanner.get_num_axial_crystals_per_block())) or 0
        return ScannerGeometry(
            radius=radius,
            ring_spacing=spacing,
            num_rings=rings,
            detectors_per_ring=detectors,
            tilt=float(_try(lambda: scanner.get_intrinsic_azimuthal_tilt()) or 0.0),
            crystals_per_block=(crystals_around, crystals_along),
            min_view=lay.min_view,
            phi=tuple(
                float(info.get_phi(new_bin(segment, v, axial, centre))) for v in range(lay.min_view, lay.max_view + 1)
            ),
            min_tangential=lay.min_tangential,
            s=s,
            min_axial={seg: lay.axial_ranges[seg][0] for seg in segments},
            m=m,
            h=h,
            min_tof=lay.min_tof,
            k=k,
            ring_differences=_try(lambda: _ring_differences(info, h)),
        )

    def _check_exists(self, segment: int, tof_bin: int, axial: int | None = None, view: int | None = None) -> None:
        """Raise ``IndexError`` for a bin the data does not have. STIR does not check: it reads beyond its
        tables, and with what it finds there it may allocate many GB before it fails."""
        lay = self._layout
        if segment not in lay.axial_ranges:
            raise IndexError(f"segment {segment} is outside {lay.min_segment}..{lay.max_segment}")
        if not lay.min_tof <= tof_bin <= lay.max_tof:
            raise IndexError(f"TOF bin {tof_bin} is outside {lay.min_tof}..{lay.max_tof}")
        lo, hi = lay.axial_ranges[segment]
        if axial is not None and not lo <= axial <= hi:
            raise IndexError(f"axial position {axial} is outside {lo}..{hi} of segment {segment}")
        if view is not None and not lay.min_view <= view <= lay.max_view:
            raise IndexError(f"view {view} is outside {lay.min_view}..{lay.max_view}")

    def _read(self, read: Callable[[], StirObject], segment: int, tof_bin: int, axial: int | None = None) -> StirObject:
        """``read()``, but only while the file is the one that was opened: what was read before is still in use, and
        must not be mixed with another scan. Checked afterwards too, for a file written to during the read."""
        self._refuse_changed(segment, tof_bin, axial)
        part = self._read_or_reopen(read, segment, tof_bin, axial)
        self._refuse_changed(segment, tof_bin, axial)
        return part

    def _refuse_changed(self, segment: int, tof_bin: int, axial: int | None) -> None:
        if self._watch is None:
            return
        try:
            self._watch.refuse_changed()
        except OSError as exc:
            raise self._unreadable(exc, segment, tof_bin, axial) from exc

    def _read_or_reopen(
        self, read: Callable[[], StirObject], segment: int, tof_bin: int, axial: int | None
    ) -> StirObject:
        """``read()``, which asks ``self._pd`` for this part. STIR never clears the error of its file stream, so
        after one failed read that object cannot read anything any more: open the file again and retry once."""
        try:
            return read()
        except RuntimeError as exc:
            if _is_out_of_memory(exc):  # the file is fine
                raise
            if self._reopen is None:
                raise self._unreadable(exc, segment, tof_bin, axial) from exc
        try:
            pd = self._reopen()
            if self._read_layout(pd) != self._layout:  # STIR does not check bin numbers, see _check_exists
                raise OSError(FILE_CHANGED)
            self._pd = pd
            return read()
        except (RuntimeError, OSError) as exc:
            if _is_out_of_memory(exc):
                raise
            raise self._unreadable(exc, segment, tof_bin, axial) from exc

    def _unreadable(self, reason: Exception, segment: int, tof_bin: int, axial: int | None) -> RuntimeError:
        part = f"segment {segment}" if axial is None else f"axial position {axial} of segment {segment}"
        if self._layout.max_tof > self._layout.min_tof:
            part += f", TOF bin {tof_bin}"
        # an OSError is not from STIR but from opening the file again, and says enough
        hint = "" if isinstance(reason, OSError) else ". The data file may be incomplete"
        return RuntimeError(f"{part} of {Path(self.name).name} cannot be read ({str(reason).strip()}){hint}")

    def _segment_by_view(self, segment: int, tof_bin: int) -> StirObject:
        # The (segment, timing_pos) overload is declared on ProjData *and* overridden by every subclass
        # (ProjDataInMemory, ProjDataFromStream, ...). The SegmentIndices overload is an inline on ProjData
        # only, which C++ name hiding (and so SWIG) does not carry over to the subclasses; it is the fallback.
        try:
            return self._pd.get_segment_by_view(segment, tof_bin)
        # guardlint: ignore[exceptions/no-silent-fallback] the other overload; if that fails too, it raises
        except TypeError:
            return self._pd.get_segment_by_view(self._stir.SegmentIndices(segment, tof_bin))

    def _sinogram(self, segment: int, axial: int, tof_bin: int) -> StirObject:
        """``ProjData.get_sinogram``, or that part of the segment for GE raw data (RDF9): STIR reads its segments,
        but its ``get_sinogram`` only raises this error. Not with TOF, which can end the program: see ``tof_limit``.
        Files with it are refused before, but not objects from a script."""
        if self._has_single_sinograms:
            try:
                return self._pd.get_sinogram(axial, segment, False, tof_bin)
            except RuntimeError as exc:
                if "get_sinogram not implemented" not in str(exc):
                    raise
                if self._layout.max_tof > self._layout.min_tof:
                    raise RuntimeError(GE_TOF_REFUSED) from exc
            self._has_single_sinograms = False
        return self._segment_by_view(segment, tof_bin).get_sinogram(axial)

    @one_thread()
    def read_sinogram(self, segment: int, axial: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """One sinogram (views, tangential), see ``_sinogram``."""
        self._check_exists(segment, tof_bin, axial)
        sino = self._read(lambda: self._sinogram(segment, axial, tof_bin), segment, tof_bin, axial)
        lay = self._layout
        expected = (lay.max_view - lay.min_view + 1, lay.max_tangential - lay.min_tangential + 1)
        arr = self._arrays.read(sino.as_array, shape=expected)
        if arr.shape != expected:
            raise RuntimeError(
                f"unexpected sinogram shape {arr.shape} for segment {segment}, axial {axial}, "
                f"expected {expected} (views, tangential)"
            )
        return arr

    @one_thread()
    def read_viewgram(self, segment: int, view: int, tof_bin: int) -> npt.NDArray[np.float32]:
        """One viewgram (axial, tangential), via ``ProjData.get_viewgram(view, segment, False, timing_pos)``."""
        self._check_exists(segment, tof_bin, view=view)
        viewgram = self._read(lambda: self._pd.get_viewgram(view, segment, False, tof_bin), segment, tof_bin)
        lay = self._layout
        a_lo, a_hi = lay.axial_ranges[segment]
        expected = (a_hi - a_lo + 1, lay.max_tangential - lay.min_tangential + 1)
        arr = self._arrays.read(viewgram.as_array, shape=expected)
        if arr.shape != expected:
            raise RuntimeError(
                f"unexpected viewgram shape {arr.shape} for segment {segment}, view {view}, "
                f"expected {expected} (axial, tangential)"
            )
        return arr

    @one_thread()
    def read_segment(self, segment: int, tof_bin: int) -> npt.NDArray[np.float32]:
        self._check_exists(segment, tof_bin)
        seg = self._read(lambda: self._segment_by_view(segment, tof_bin), segment, tof_bin)
        lay = self._layout
        a_lo, a_hi = lay.axial_ranges[segment]
        # read at most once: a cheap stand-in for the segment in the reader's trial, and for the axis check
        first_sinogram = functools.cache(lambda: seg.get_sinogram(a_lo))
        expected = (lay.max_view - lay.min_view + 1, a_hi - a_lo + 1, lay.max_tangential - lay.min_tangential + 1)

        def trial() -> Callable[[], object]:
            as_array: Callable[[], object] = first_sinogram().as_array
            check_memory((2, expected[0], expected[2]))  # more than the segment itself, if that is very short
            return as_array

        arr = self._arrays.read(seg.as_array, trial=trial, shape=expected)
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
            ref = self._arrays.read(first_sinogram().as_array, shape=arr[:, 0, :].shape)
        except Exception as exc:  # noqa: BLE001 - the data may still be right, so it is shown, with a warning
            why = f"could not check the axis order of the STIR data: {exc}"
            warnings.warn(why, RuntimeWarning, stacklevel=4)  # the caller of read_segment, past its decorator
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
        self._stir, self._not_used = (stir_module, ()) if stir_module is not None else _find_stir(stir_path)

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

    @property
    def stir_in_use(self) -> StirInUse:
        return StirInUse(_module_dir(self._stir) or "", self.stir_version, self._not_used)

    def open(self, filename: str) -> SwigProjData:
        name = os.fspath(filename)
        try:
            watch = FileWatch(name)  # before STIR reads the header
        except HeaderMismatchError:  # the header is not the one of the first check
            raise
        # guardlint: ignore[exceptions/no-silent-fallback] STIR says what is wrong with the file
        except (OSError, ValueError):
            watch = None
        refuse_references(name)
        console = ConsoleOutput()
        try:
            with capture_console(console):
                pd = self._stir.ProjData.read_from_file(name)
        except RuntimeError as exc:  # STIR reports I/O problems as RuntimeError
            if messages := console.messages():
                _log.warning("STIR could not open %s and said:\n%s", name, "\n".join(f"- {m}" for m in messages))
            why = _why_not_read(exc, messages)
            if "," in name and Path(name).exists():
                raise OSError(
                    f"STIR could not read '{name}'. It looks for a file named by the part before the first comma, "
                    f"so rename the file or folder without the comma. STIR's message: {why}"
                ) from exc
            raise OSError(f"STIR could not read '{name}': {why}") from exc
        identity = _try(lambda: file_identity(name))

        def reopen() -> StirObject:
            if file_identity(name) != identity:  # another scan must not be mixed with what was read before
                raise OSError(FILE_CHANGED)
            refuse_references(name)
            return self._stir.ProjData.read_from_file(name)

        can_reopen = reopen if identity is not None else None
        return SwigProjData(self._stir, pd, name, can_reopen, watch, console.messages())

    def wrap(self, projdata: StirObject) -> SwigProjData:
        return SwigProjData(self._stir, projdata, "ProjData object")
