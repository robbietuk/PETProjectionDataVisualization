# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: the window-level state and commands, with no widget code.

The window owns what is not about one data set: opening files and the demo, the window title, the
status line and the error banner. Everything about the data set on screen lives in its projection
data pane (``ProjectionPaneViewModel``), reached as ``pane``. The data source comes from an injected
``source_factory``, so this never imports Qt, pyqtgraph or STIR.
"""

from __future__ import annotations

import contextlib
import functools
import json
import logging
import os
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Concatenate, ParamSpec, TypeVar, cast

from ..model import (
    CompressedDataError,
    HeaderMismatchError,
    PathTooLongError,
    ProjDataset,
    ProjDataSource,
    StirInUse,
    StirNotFoundError,
    TofTooLargeError,
    UnreadableDataFileError,
)
from ..model.dataset import DEFAULT_CACHE_BYTES
from . import cache_sizes, formatting, last_session
from .camera import Camera
from .error_log import log_error
from .formatting import EMPTY_PAGE_HINT, clean_path
from .last_session import LastSession
from .observable import ObservableObject, Observed
from .options import PLAY_MODE_OPTIONS, ChoiceOptions
from .pane_viewmodel import ProjectionPaneViewModel
from .stir_setup import StirSetupService, StirSetupViewModel
from .updates import UpdatesViewModel

DEFAULT_STATUS = "Open a file or load the demo data"
DEFAULT_TITLE = "STIR projection data viewer"
NO_STIR_PROBE = "STIR status not checked in this configuration"
MAX_RECENT_FILES = 8
PICTURE_NAME = "slice.png"  # suggested in the save dialog

_log = logging.getLogger(__name__)

# what ``load`` accepts: a path, a ``stir.ProjData`` or a ``ProjDataSource``; only the factory looks inside
SourceFactory = Callable[[object], ProjDataSource]
# () -> (STIR can be used, one line saying where it is or why not); the composition root supplies it
StirProbe = Callable[[], tuple[bool, str]]

# data that is refused with a pop-up, and the reason in one line ("": only the log says why). The first match counts
_REFUSALS: tuple[tuple[type[Exception], str], ...] = (
    (CompressedDataError, "The data is compressed."),
    (TofTooLargeError, "The TOF data is too large for this version of STIR."),
    (PathTooLongError, "The path of the data file is too long for STIR."),
    (HeaderMismatchError, ""),
)

_P = ParamSpec("_P")
_R = TypeVar("_R")


@dataclass(frozen=True)
class LoadMessage:
    """A pop-up about a file. It is short on purpose: the log has the explanation."""

    text: str
    path: str
    log_path: str  # "" when there is no log file
    detail: str = ""  # one line at most


@dataclass(frozen=True)
class PictureFile:
    """The file to save the image in."""

    path: str
    name: str
    format: str  # one of the endings that ``picture_file`` was given
    question: str = ""  # to ask before writing it: a file would be replaced


def _cannot_write(_path: str, _data: bytes) -> None:
    raise OSError("no way to write files in this configuration")


def _absolute(path: str) -> str:
    # not Path.resolve(), which follows links: the list shows the path as it was opened
    return os.path.abspath(path)  # noqa: PTH100 - see above


def _recent(paths: Iterable[str]) -> tuple[str, ...]:
    """The first ``MAX_RECENT_FILES`` of ``paths``; the same file (also typed differently) is listed once."""
    first: dict[str, str] = {}
    for path in paths:
        first.setdefault(os.path.normcase(_absolute(path)), path)
    return tuple(first.values())[:MAX_RECENT_FILES]


def _parsed_settings(text: str) -> dict[str, object]:
    """The settings in ``text``, or none if it is damaged."""
    try:
        saved: object = json.loads(text)
    # guardlint: ignore[exceptions/no-silent-fallback] a damaged settings file must not stop the viewer
    except ValueError:
        return {}
    return {str(k): v for k, v in cast(dict[object, object], saved).items()} if isinstance(saved, dict) else {}


def _stored_files(saved: Mapping[str, object]) -> tuple[str, ...]:
    files = saved.get("recent_files")
    names = cast(list[object], files) if isinstance(files, list) else []  # parsed JSON: anything may be in it
    return tuple(f for f in names if isinstance(f, str) and f)


def _stored_pane(saved: Mapping[str, object]) -> dict[str, object]:
    pane = saved.get("pane")
    return {str(k): v for k, v in cast(dict[object, object], pane).items()} if isinstance(pane, dict) else {}


def _why_stir_failed(exc: Exception) -> str | None:
    """The reason in one sentence, or None when there simply is no ``stir`` module (nothing to add then)."""
    cause = exc.__cause__ or exc
    if isinstance(cause, ModuleNotFoundError) and cause.name == "stir":
        return None
    return str(cause)


def _command(fn: Callable[Concatenate[ViewerViewModel, _P], _R]) -> Callable[Concatenate[ViewerViewModel, _P], _R]:
    """Run a window command as one transaction of the window and its pane: subscribers of each are
    notified once at the end."""

    @functools.wraps(fn)
    def wrapper(self: ViewerViewModel, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        with contextlib.ExitStack() as stack:
            stack.enter_context(self.transaction())
            stack.enter_context(self.pane.transaction())
            return fn(self, *args, **kwargs)

    return wrapper


class ViewerViewModel(ObservableObject):
    # ---- observable state (read-only for the view) --------------------------------
    loaded: Observed[bool] = Observed(False)
    window_title: Observed[str] = Observed(DEFAULT_TITLE)
    source_label: Observed[str] = Observed("")  # name of the loaded data set (file name for files)
    source_path: Observed[str] = Observed("")  # path of the loaded file, "" for in-memory or demo data
    status: Observed[str] = Observed(DEFAULT_STATUS)
    error: Observed[str | None] = Observed(None)  # last error message; re-notified on every failure
    data_summary: Observed[str] = Observed(formatting.data_summary(None))  # where the data comes from, its format
    recent_files: Observed[tuple[str, ...]] = Observed(())  # most recent first; remembered between sessions
    stir_available: Observed[bool] = Observed(False)
    stir_status: Observed[str] = Observed(NO_STIR_PROBE)
    # a STIR file that could not be opened because ``stir`` is missing: the view opens the setup window
    stir_setup_file: Observed[str | None] = Observed(None)
    # the last file does not match its header: it was refused, or may be shown wrongly. For a pop-up
    load_message: Observed[LoadMessage | None] = Observed(None)
    reopen_at_start: Observed[bool] = Observed(True)  # the user's choice, remembered between sessions
    cache_bytes: Observed[int | None] = Observed(DEFAULT_CACHE_BYTES)  # memory for the caches (None: unlimited)
    start_hint: Observed[str] = Observed(EMPTY_PAGE_HINT)  # on the page shown before any data
    can_reopen: Observed[bool] = Observed(False)  # that page offers to open the last session's data
    reopened_camera: Observed[Camera | None] = Observed(None)  # where the last session saw the scanner from

    def __init__(
        self,
        source_factory: SourceFactory,
        demo_factory: Callable[[], ProjDataSource] | None = None,
        stir_probe: StirProbe | None = None,
        stir_setup: StirSetupService | None = None,
        cache_bytes: int | None = DEFAULT_CACHE_BYTES,
        log_path: str = "",
        expand_home: Callable[[str], str] = str,
        file_exists: Callable[[str], bool] = lambda _path: False,
        write_file: Callable[[str, bytes], None] = _cannot_write,
        working_folder: Callable[[], str] = lambda: "",
        updates: UpdatesViewModel | None = None,
        cache_bytes_given: bool = False,
    ) -> None:
        """``stir_probe`` reports whether STIR can be used and where it is (see ``refresh_stir_status``);
        ``stir_setup`` is what the STIR setup window works with (None: no such window). ``cache_bytes`` is
        the memory budget of each loaded data set's caches (None: unlimited). ``log_path`` is the file that
        this package's log messages go to, for pointing the user to it ("": there is none).
        ``expand_home`` replaces a ``~`` at the start of a typed path (the default keeps it).
        ``file_exists`` tells whether a typed path exists as it is (see ``load_path``), whether saving the
        image would replace a file (see ``picture_file``), and whether a folder is still there (see ``picture_start``),
        and ``write_file`` writes the image, or raises ``OSError`` with the reason (the default always does).
        ``working_folder`` returns the folder the viewer was started from ("": not known).
        ``updates`` tells when a new version is out (the default never does).
        ``cache_bytes_given``: ``cache_bytes`` was asked for at this start, so it is used instead of the stored size,
        and not stored."""
        super().__init__()
        if cache_bytes is not None and cache_bytes < 0:
            raise ValueError("cache_bytes must be >= 0")
        self._factory = source_factory
        self.cache_bytes = cache_bytes
        self._cache_given = cache_bytes_given
        self._cache_choice: dict[str, int | None] = {}  # to store: what the user chose, now or earlier
        self._cache_chosen = False  # since the settings were last saved
        self._files_cleared = False  # the same
        self._dataset: ProjDataset | None = None  # on screen
        self._log_path = log_path
        self._expand_home = expand_home
        self._file_exists = file_exists
        self._write_file = write_file
        self._working_folder = working_folder
        self._save_error: str | None = None  # what the last failed save of the image reported
        self._data_folder = ""  # of the loaded file; "" for in-memory or demo data
        self._picture_folder = ""  # where the last image was saved in this session
        self._demo_factory = demo_factory
        self._stir_probe = stir_probe
        self._stir_service = stir_setup
        self._stir_setup: StirSetupViewModel | None = None
        self._stir_problem: str | None = None
        self._stir_not_used: tuple[str, ...] = ()  # what the user has been told about another STIR being used
        self.updates = updates or UpdatesViewModel()
        # the pane logs its errors itself
        self.pane = ProjectionPaneViewModel(
            on_status=self._set_status, on_error=self._show_error, on_recovered=self._end_error
        )
        self._opened: tuple[str, ...] = ()  # the files opened since the settings were last saved, latest first
        self._pane_as_saved = self.pane.settings()  # to tell what the user has changed since then
        self._reopen_as_saved = self.reopen_at_start  # the same
        self._last_session: LastSession | None = None
        self._other_asked = False  # to open something, since the last session was found
        self._shows_demo = False
        self._restarting = False
        self.refresh_stir_status()

    # ---- read access ------------------------------------------------------------------
    @property
    def recent_file_names(self) -> tuple[str, ...]:
        """A short name for each of ``recent_files``, all different."""
        return formatting.file_names(self.recent_files)

    # the rail's summaries are not observable themselves: they change with the pane's state and ``loaded``
    @property
    def info_summary(self) -> str:
        """The Data set rail button's hover peek."""
        return self.pane.summary if self.loaded else formatting.data_summary(None)

    @property
    def display_summary(self) -> str:
        """The Display rail button's hover peek: the colour map and the log display."""
        reversed_ = ", reversed" if self.pane.reverse_colours else ""
        return f"Colour map: {self.pane.colormap}{reversed_}\nLog display: {'on' if self.pane.log_display else 'off'}"

    @property
    def settings_summary(self) -> str:
        """The Settings rail button's hover peek: which plots are shown, and the animation."""
        pane = self.pane
        collapsed = pane.tof_available and pane.collapse_tof
        tof_profile = "hidden, TOF is collapsed" if collapsed else "shown" if pane.show_tof_profile else "hidden"
        return (
            f"Scanner view: {'shown' if pane.show_scanner_view else 'hidden'}\n"
            f"TOF profile: {tof_profile}\n"
            f"Line profile: {'shown' if pane.show_line_profile else 'hidden'}\n"
            f"Animation: {pane.fps} fps, {PLAY_MODE_OPTIONS.label_of(pane.play_mode).lower()}"
        )

    def settings(self) -> dict[str, object]:
        """What to remember for the next session, as plain JSON-able values: the recent files, whether to reopen the
        last data, the size of the cache if the user has chosen one, and the pane's display, profile and animation
        choices (see ``restore_settings``)."""
        return {
            "recent_files": list(self.recent_files),
            "reopen_at_start": self.reopen_at_start,
            **self._cache_choice,
            "pane": self.pane.settings(),
        }

    def settings_text(self) -> str:
        """``settings`` as one line of text, for the view to store."""
        return json.dumps(self.settings())

    # ---- commands --------------------------------------------------------------------
    @_command
    def restore_settings(self, saved: Mapping[str, object]) -> None:
        """Restore what ``settings`` returned in an earlier session; anything missing or malformed is
        skipped. Recent files are listed again even if they have gone (opening one then says so)."""
        if isinstance(saved.get("recent_files"), list):
            self.recent_files = _stored_files(saved)[:MAX_RECENT_FILES]
        if isinstance(reopen := saved.get("reopen_at_start"), bool):
            self.reopen_at_start = reopen
        self._reopen_as_saved = self.reopen_at_start
        if choice := cache_sizes.stored_choice(saved):
            self._cache_choice = choice
            if not self._cache_given:
                self._limit_cache(choice[cache_sizes.KEY])
        self.pane.restore_settings(_stored_pane(saved))
        self._pane_as_saved = self.pane.settings()

    @_command
    def restore_settings_text(self, text: str) -> None:
        """Restore what ``settings_text`` returned in an earlier session. A damaged text changes nothing."""
        saved = _parsed_settings(text)
        if saved:
            self.restore_settings(saved)

    def settings_text_to_save(self, stored: str, all_choices: bool = False) -> str:
        """The text to replace ``stored`` with, which another viewer may have saved since this one started. It
        keeps the other viewer's recent files, after the ones opened here, and each of its choices that was not
        changed here (with ``all_choices``, none of them). The next call counts what is opened and changed from
        now on."""
        saved = _parsed_settings(stored)
        own = self.pane.settings()
        merged = ProjectionPaneViewModel()  # skips damaged values, like the next start
        merged.restore_settings(own)
        merged.restore_settings(_stored_pane(saved))
        merged.restore_settings({k: v for k, v in own.items() if all_choices or v != self._pane_as_saved[k]})
        stored_files = () if self._files_cleared else _stored_files(saved)
        files = _recent((*self._opened, *stored_files, *self.recent_files))
        self._opened, self._files_cleared = (), False
        cache = self._cache_choice
        if not (all_choices or self._cache_chosen):
            cache = cache_sizes.stored_choice(saved) or cache
        self._cache_chosen = False
        self._pane_as_saved = own
        reopen, stored_reopen = self.reopen_at_start, saved.get("reopen_at_start")
        if isinstance(stored_reopen, bool) and not all_choices and reopen is self._reopen_as_saved:
            reopen = stored_reopen
        self._reopen_as_saved = self.reopen_at_start
        return json.dumps({"recent_files": list(files), "reopen_at_start": reopen, **cache, "pane": merged.settings()})

    def session_text_to_save(self, stored: str, camera: Camera | None = None) -> str:
        """The data on screen and where the user is in it, as text for ``find_last_session`` in the next session.
        ``stored`` is what is saved now: it stays if there is nothing on screen that can be opened again.
        ``camera`` is where the scanner is seen from."""
        path = _absolute(self.source_path) if self.source_path else ""
        if not self.loaded or not (path or self._shows_demo):
            return stored
        return LastSession(self.source_label, path, self.pane.position(), camera, self._restarting).text()

    @_command
    def set_reopen_at_start(self, reopen: bool) -> None:
        """Whether a start without a file opens the data that was open when the viewer was closed."""
        self.reopen_at_start = bool(reopen)

    @property
    def cache_options(self) -> ChoiceOptions[int | None]:
        """The sizes that ``set_cache_bytes`` is offered with."""
        return cache_sizes.cache_options(self.cache_bytes)

    @_command
    def set_cache_bytes(self, size: int | None) -> None:
        """The user's choice of the memory for the caches (None: unlimited), from now on and in later sessions. What
        does not fit any more is dropped at once, except for what is on screen."""
        self._limit_cache(size)
        self._cache_choice = {cache_sizes.KEY: size}
        self._cache_chosen = True

    def _limit_cache(self, size: int | None) -> None:
        if size is not None and size < 0:
            raise ValueError("cache_bytes must be >= 0")
        if self._dataset is not None:
            self._dataset.budget.set_limit(size)
        self.cache_bytes = size

    @_command
    def clear_recent_files(self) -> None:
        """Empty the list, also the stored one when the settings are saved."""
        self.recent_files = self._opened = ()
        self._files_cleared = True

    @_command
    def restore_defaults(self) -> None:
        """Every choice of ``settings`` as in a new installation, except for the recent files, and the check for
        updates at the start. Where the user is in the data stays."""
        self.pane.restore_settings(ProjectionPaneViewModel().settings())
        self.reopen_at_start = True
        self._limit_cache(DEFAULT_CACHE_BYTES)
        self._cache_choice.clear()
        self._cache_chosen = True  # drops the stored size, so a later default applies
        self.updates.set_check_at_start(True)

    def reopen_after_restart(self) -> None:
        """The viewer is about to close and start again, such as for an update: the next start opens this data again,
        whatever ``reopen_at_start`` says."""
        self._restarting = True

    @_command
    def find_last_session(self, stored: str, interrupted: bool) -> bool:
        """Take what ``session_text_to_save`` returned in the last session. Returns whether to open that data now,
        without asking (``reopen_last_session``); otherwise the start page offers it. ``interrupted``: the viewer ended
        while it was opening it, so opening it again might end this one too."""
        last = self._last_session = LastSession.from_text(stored)
        if last is None:
            return False
        by_itself = not interrupted and (self.reopen_at_start or last.after_restart)
        if by_itself:
            self.start_hint = last_session.opening(last.name)
        elif interrupted:
            self.start_hint = last_session.not_finished(last.name)
        self.can_reopen = not by_itself
        self._other_asked = False
        return by_itself

    @_command
    def reopen_last_session(self, by_itself: bool = False) -> bool:
        """Open the last session's data where the user left off. ``by_itself``: the user did not ask for it now, so
        this does not ask for STIR either, keeps the error on screen, and only offers it if something else was to be
        opened meanwhile. Returns whether it loaded; if not, the start page offers it again."""
        last = self._last_session
        if last is None:
            return False
        self.can_reopen = True  # unless it loads
        if by_itself and self._other_asked:
            self.start_hint = EMPTY_PAGE_HINT
            return False
        said = self.error if by_itself else None  # such as a problem at the start
        if last.path and not self._file_exists(last.path):
            self.start_hint = last_session.not_there(last.name)
            return False
        opened = self.load(last.path) if last.path else self.load_demo()
        restored = opened and self.pane.restore_position(last.position)
        if said is not None:
            self.error = f"{said} {self.error}" if self.error else said
        if not opened:
            self.start_hint = last_session.could_not_open(last.name)
            if by_itself:
                self.stir_setup_file = None
            return False
        self.can_reopen = False
        if restored:
            self.status += "  (where you left off)"
        self.reopened_camera = last.camera
        return True

    @_command
    def load(self, obj: object) -> bool:
        """Load a path, ``stir.ProjData`` or ``ProjDataSource`` through the injected factory into the pane.
        On failure the previous data stays, ``error`` is set and False is returned."""
        self._other_asked = True
        self.load_message = None  # it was about the previous file
        path = str(Path(obj).absolute()) if isinstance(obj, (str, os.PathLike)) else ""
        try:
            dataset = ProjDataset(self._factory(obj), cache_bytes=self.cache_bytes)
            self.error = None  # before showing it: a profile that cannot be read reports an error
            was_locked = self.pane.show_dataset(dataset)
            self._dataset = dataset
        except Exception as exc:  # noqa: BLE001 - any loader failure is reported, not raised
            shown = path or type(obj).__name__
            log_error(_log, f"Could not load {shown}: {exc}", exc)
            self.refresh_stir_status()  # another STIR than expected may have been loaded for it
            detail = next((reason for kind, reason in _REFUSALS if isinstance(exc, kind)), None)
            if isinstance(exc, UnreadableDataFileError):
                detail = exc.short
            if detail is not None:
                self._show_load_message("Error loading data", shown, detail)
                why = (detail or "The log says why.") if self._log_path else str(exc)
                self._show_error(f"Could not load {Path(shown).name}. {why}")
                return False
            ask_for_stir = (
                isinstance(exc, StirNotFoundError)
                and isinstance(obj, (str, os.PathLike))
                and self._stir_service is not None
            )
            # the pane stays as it was. The setup window says why STIR did not load
            self._show_error(
                f"Couldn't open {Path(obj).name} because STIR isn't set up yet. Open "
                "the file again to choose where STIR is installed."
                if ask_for_stir
                else f"Could not load projection data: {exc}"
            )
            if ask_for_stir:
                self._stir_problem = _why_stir_failed(exc)
                self.stir_setup_file = os.fspath(obj)
                self._mark_changed("stir_setup_file")  # ask again after every such failure
            return False
        self.loaded = True
        self._shows_demo = False
        self.window_title = f"{DEFAULT_TITLE} - {dataset.info.name}"
        self.source_label = dataset.info.name
        self.source_path = os.fspath(obj) if isinstance(obj, (str, os.PathLike)) else ""
        self._data_folder = str(Path(path).parent) if path else ""
        self._mark_changed("source_path")  # the path box may hold a path that failed to load
        self.data_summary = formatting.data_summary(dataset.info, self.source_path)
        if self.source_path:
            self._remember(self.source_path)
        self.status = f"Loaded {dataset.info.name}" + ("  (colour levels unlocked)" if was_locked else "")
        if data_set := formatting.describe_data_set(dataset.info.header):
            self.status += f"  (data set {data_set})"
        if size := formatting.describe_size_difference(dataset.info.header):
            self.status += f"  (the data file is {size})"
        wrong_values = formatting.describe_wrong_values(dataset.info.header)
        if wrong_values:
            self.status += "  (values are wrong)"
        if warned := dataset.info.warnings:
            count = "a warning" if len(warned) == 1 else f"{len(warned)} warnings"
            self.status += f"  (STIR gave {count}, listed in the data set information)"
            _log.warning(
                "STIR's warnings about %s:\n%s", path or dataset.info.name, "\n".join(f"- {w}" for w in warned)
            )
        other_stir = self._note_stir(dataset.info.stir)
        misread = self.pane.looks_misread()
        _log.info("Loaded %s", path or dataset.info.name)
        if notes := formatting.describe_header_check(dataset.info.header, misread):
            _log.warning("%s may be shown wrongly.\n%s", path or dataset.info.name, notes)
        header_warning = formatting.needs_attention(dataset.info.header, misread)
        if header_warning or other_stir:
            details = (wrong_values, f"The data file is {size}." if size else "", other_stir)
            shown = path or dataset.info.name
            self._show_load_message("Data opened with warnings", shown, " ".join(d for d in details if d))
        return True

    @property
    def status_says_frozen(self) -> bool:
        """The status line names the LOR the profiles are frozen at; the view adds how to release them."""
        return bool(self.pane.frozen_text) and self.status == self.pane.frozen_text

    @_command
    def refresh_stir_status(self) -> None:
        """Ask the injected probe whether STIR can be used. Without a probe the status says so."""
        if self._stir_probe is None:
            self.stir_available, self.stir_status = False, NO_STIR_PROBE
            return
        try:
            self.stir_available, self.stir_status = self._stir_probe()
        except Exception as exc:  # noqa: BLE001 - a status line, never fatal
            self.stir_available, self.stir_status = False, f"Could not check for STIR: {exc}"

    @_command
    def load_path(self, text: str) -> bool:
        """Load a path typed or pasted by the user. If there is no such file, surrounding whitespace and quotes (e.g.
        from Windows "Copy as path") are removed, a ``file:`` address becomes a path and ``~`` is expanded. Blank input
        does nothing."""
        for typed in (text.rstrip(), text):  # Windows also finds a file with spaces after its name, but not its type
            if self._file_exists(typed):
                return self.load(typed)
        path = clean_path(text)
        if not path:
            return False
        return self.load(self._expand_home(path))

    @_command
    def open_documents(self, paths: Sequence[str]) -> bool:
        """Load what the operating system asked to open together. The window shows one data set, so only the
        last file is read. Returns whether it loaded."""
        return bool(paths) and self.load(paths[-1])

    @_command
    def refuse_remote_document(self, address: str) -> None:
        """Say that a document the operating system asked to open is not a local file."""
        self._report_error(f"Cannot open {address or 'the document'}: only local files are supported")

    @_command
    def load_demo(self) -> bool:
        """Load the injected demo data set (the view must not know where demo data comes from)."""
        if self._demo_factory is None:
            self._report_error("No demo data is available in this configuration")
            return False
        if not self.load(self._demo_factory()):
            return False
        self._shows_demo = True
        return True

    def open_stir_setup(self) -> StirSetupViewModel | None:
        """The view model of the STIR setup window for ``stir_setup_file`` (None if nothing asks for one)."""
        file = self.stir_setup_file
        if file is None or self._stir_service is None:
            return None
        if self._stir_setup is None or self._stir_setup.file != file:
            self._stir_setup = StirSetupViewModel(self._stir_service, file, self._stir_problem)
        return self._stir_setup

    @_command
    def finish_stir_setup(self) -> bool:
        """The setup window closed. After a Save the new path is applied (this may restart the viewer, which
        does not return) and the file is opened again. Returns whether it loaded."""
        setup, self._stir_setup = self._stir_setup, None
        self.stir_setup_file = None
        if setup is None or setup.saved_path is None:
            return False
        todo = setup.apply()
        self.refresh_stir_status()
        if todo is not None:  # opening the file now would only ask for the setup again
            self._report_error(todo)
            return False
        last = self._last_session
        # the user asked to reopen it on the start page, which also says what goes wrong
        if not self.loaded and self.can_reopen and last is not None and setup.file == last.path:
            return self.reopen_last_session()
        return self.load(setup.file)

    @_command
    def dismiss_load_message(self) -> None:
        """The user closed the pop-up."""
        self.load_message = None

    @_command
    def clear_error(self) -> None:
        """The user dismissed the error banner."""
        self.error = None

    @_command
    def report_error(self, message: str, exc: Exception | None = None) -> None:
        """Let the view report a failure it caused itself (e.g. a failed image export) through the same
        channel as every other error, so the banner state lives in one place. The next image that is saved ends it.
        ``exc`` is the reason, for the log."""
        self._save_error = message
        self._report_error(message, exc)

    @_command
    def report_start_problem(self, message: str) -> None:
        """Say what went wrong before the window opened: the first line of ``message``, and the rest too if there is
        no log for it. An error of the file given at the start stays, before it."""
        _log.warning("%s", message)
        summary, _, details = message.partition("\n")
        if details:
            message = f"{summary} The log says why." if self._log_path else f"{summary} {details}"
        self.error = f"{self.error} {message}" if self.error else message
        self._mark_changed("error")

    def picture_start(self) -> str:
        """The path that the save dialog starts with: in the folder of the last image saved, else in that of the data
        file. Without either, or if it has gone, a bare name, which means the working folder. That is no use if it is
        ``/``, as for a macOS app that was opened from the Finder: then in the home folder."""
        here = Path(self._working_folder())
        home = self._expand_home("~") if here.anchor and here == here.parent else ""
        for folder in (self._picture_folder, self._data_folder, home):
            if folder and self._file_exists(folder):
                return str(Path(folder) / PICTURE_NAME)
        return PICTURE_NAME

    def picture_file(self, chosen: str, endings: Collection[str]) -> PictureFile:
        """The file to save the image in, for the name ``chosen`` in the save dialog. It gets ``.png`` unless it
        ends in one of ``endings``, the picture formats that can be written (``"png"``)."""
        path = Path(chosen)
        ending = path.name.rpartition(".")[2].lower()
        if ending in endings and "." in path.name:
            return PictureFile(str(path), path.name, ending)
        path = path.with_name(f"{path.name}.png")
        # the dialog only asked about the name without the ending
        exists = self._file_exists(str(path))
        return PictureFile(str(path), path.name, "png", f"{path.name} already exists. Replace it?" if exists else "")

    @_command
    def save_picture(self, file: PictureFile, data: bytes) -> bool:
        """Write ``data``, the encoded image, to ``file`` and say whether that worked. A save that works ends the
        error of an earlier one; any other error stays on screen. Returns whether it worked."""
        try:
            self._write_file(file.path, data)
        except OSError as exc:
            self.report_error(f"Could not save the image to {file.name}: {exc}", exc)
            return False
        self._picture_folder = str(Path(file.path).absolute().parent)
        if self.error == self._save_error:
            self.error = None
        self.status = f"Saved {file.path}"
        self._mark_changed("status")  # say so again for the same file
        return True

    # ---- internals ---------------------------------------------------------------------
    def _note_stir(self, stir: StirInUse | None) -> str:
        """Say which STIR read the data, if it is not the one that is set to be used first. The status line says so for every
        file, and the log and the pop-up, whose line this returns, only when there is something new to say."""
        if stir is None:
            return ""
        self.refresh_stir_status()  # it named the STIR that was expected
        if stir.not_used:
            self.status += "  (read with another STIR than the one set to be used first)"
        known, self._stir_not_used = self._stir_not_used, stir.not_used
        if not stir.not_used or stir.not_used == known:
            return ""
        reasons = "".join(f"\n- {why}" for why in stir.not_used)
        _log.warning("The data was read with another STIR (%s).%s", formatting.describe_stir(stir), reasons)
        return "It was read with another STIR than the one set to be used first."

    def _show_load_message(self, text: str, path: str, detail: str = "") -> None:
        self.load_message = LoadMessage(text, path, self._log_path, detail)
        self._mark_changed("load_message")  # show it again when the same file is opened again

    def _remember(self, path: str) -> None:
        """Put ``path`` first in ``recent_files``; the same file (also typed differently) is listed once.
        A relative path is made absolute: the list outlives this session and its working folder."""
        path = _absolute(path)
        self.recent_files = _recent((path, *self.recent_files))
        self._opened = _recent((path, *self._opened))

    def _end_error(self, start: str) -> None:
        """What failed with an error that starts with ``start`` works again. Any other error stays."""
        with self.transaction():
            if (self.error or "").startswith(start):
                self.error = None
            if self.status.startswith(start):  # also after the user dismissed the banner
                self.status = f"Loaded {self.source_label}"

    def _set_status(self, message: str) -> None:
        self.status = message

    def _report_error(self, message: str, exc: Exception | None = None) -> None:
        log_error(_log, message, exc)
        self._show_error(message)

    def _show_error(self, message: str) -> None:
        """Show an error that is in the log already."""
        self.error = message
        self._mark_changed("error")  # notify even if the text repeats
        self.status = message
