# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEWMODEL layer: one projection data pane, the self-contained display of one data set.

A pane owns everything about the data set it shows: the selection (slice mode, indices, TOF mode),
the display (colour map, log display, colour levels and their lock), the hover readout, the profiles
(the TOF profile and the Row | Column | Free line profile, see ``profiles``;
a click freezes them at one LOR, ``release_freeze`` lets them follow the cursor again), the shapes of the
3D scanner view (``scanner_scene``, with the LOR the profiles read) and playback.

The slice toolbar has one row (``axis_rows``) per axis not shown in the image: the segment, the fixed
axis of the image type and, for TOF data, the TOF bin. Each row can play its axis; only one plays at a
time (``play_axis``), and ``toggle_play`` plays or pauses the axis played last. It knows nothing about
files or the window; the window-level view model hands it a ``ProjDataset`` with ``show_dataset`` and
receives its status and error messages through the ``on_status``/``on_error``/``on_recovered`` callbacks. Several panes
can later share one window (#20).
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from typing import Concatenate, ParamSpec, TypeVar

import numpy as np
import numpy.typing as npt

from ..model import ProjDataInfo, ProjDataset, Selection, SliceImage, SliceMode, SliceStats, TofMode, finite_range
from . import formatting
from .display_image import DisplayImage, display_values, same_place
from .error_log import log_error
from .levels import LARGEST_VALUE, GlobalRangeReader, LevelLock, has_range, min_span
from .observable import ObservableObject, Observed
from .options import COLORMAPS, ImageType, LevelMode, TofDisplay
from .playback import PlayMode, next_play_value
from .profiles import (
    TOF_PROFILE_ERROR,
    FreeLine,
    LineMode,
    LineProfile,
    Lor,
    TofProfile,
    default_free_line,
    fit_free_line,
    image_position,
    keep_free_line_inside,
    line_axis_names,
    line_profile_for,
    lor_at,
    other_slice,
    tof_profile,
)
from .saved_position import DrawnLine, Position, position_to_save, saved_position
from .scanner_boxes import DetectorBoxes
from .scanner_card import NO_CARD, SCANNER_TITLE, scanner_card, view_angle
from .scanner_scene import ScannerScene, build_slice, with_lor
from .toolbar_axes import DIM_NOUNS, AxisRow, axis_rows, play_blocker, toolbar_axes

_log = logging.getLogger(__name__)

MIN_FPS, MAX_FPS = 1, 30

# how these errors start (as ``TOF_PROFILE_ERROR``)
SLICE_ERROR = "Could not read the slice"
GLOBAL_RANGE_ERROR = "Could not compute the global range"

MessageSink = Callable[[str], None]

_P = ParamSpec("_P")
_R = TypeVar("_R")


@dataclass(frozen=True)
class _Rendered:
    image: SliceImage
    display: npt.NDArray[np.float32]
    levels: tuple[float, float]
    stats: SliceStats


def _command(
    fn: Callable[Concatenate[ProjectionPaneViewModel, _P], _R],
) -> Callable[Concatenate[ProjectionPaneViewModel, _P], _R]:
    """Run a view-model method as one transaction: subscribers are notified once at the end."""

    @functools.wraps(fn)
    def wrapper(self: ProjectionPaneViewModel, *args: _P.args, **kwargs: _P.kwargs) -> _R:
        with self.transaction():
            return fn(self, *args, **kwargs)

    return wrapper


class ProjectionPaneViewModel(ObservableObject):
    # ---- observable state (read-only for the view) --------------------------------
    title: Observed[str] = Observed("")  # name of the data set shown in this pane
    title_path: Observed[str] = Observed("")  # the path of its file, if ``title`` is only the file's name
    axis_rows: Observed[tuple[AxisRow, ...]] = Observed(())  # the slice toolbar's rows, in order
    slice_mode: Observed[ImageType] = Observed(ImageType.SINOGRAM)
    tof_mode: Observed[TofDisplay] = Observed(TofDisplay.BIN)
    tof_available: Observed[bool] = Observed(False)
    tof_range: Observed[tuple[int, int] | None] = Observed(None)  # (first, last) TOF bin; None for non-TOF data
    can_play: Observed[bool] = Observed(False)  # ``toggle_play`` can play the axis played last
    playing: Observed[bool] = Observed(False)
    play_axis: Observed[str | None] = Observed(None)  # the axis playing; only one plays at a time
    play_mode: Observed[PlayMode] = Observed(PlayMode.LOOP)
    play_noun: Observed[str] = Observed("")  # the axis ``toggle_play`` pauses or plays now, e.g. "TOF bin"
    fps: Observed[int] = Observed(4)
    tof_marker: Observed[int | None] = Observed(None)  # TOF bin to mark in the profile plot, or None
    colormap: Observed[str] = Observed(COLORMAPS[0])
    level_mode: Observed[LevelMode] = Observed(LevelMode.ADAPTIVE)  # LOCKED: ``levels`` stay constant while navigating
    # Part of the global range that is done (0 to 1), or None: while it is not None the view calls
    # ``advance_global_range`` again and again, from its event loop
    global_range_progress: Observed[float | None] = Observed(None)
    log_display: Observed[bool] = Observed(False)
    image: Observed[DisplayImage | None] = Observed(None)
    levels: Observed[tuple[float, float] | None] = Observed(None)  # (lo, hi)
    info_text: Observed[str] = Observed("")
    info_warnings: Observed[tuple[str, ...]] = Observed(())  # the lines of ``info_text`` that can be long sentences
    summary: Observed[str] = Observed("")  # scanner, dimensions and TOF yes/no, in a few lines
    show_tof_profile: Observed[bool] = Observed(True)  # the user's choice; shown only for TOF data
    pixel_text: Observed[str] = Observed("")
    readout: Observed[tuple[tuple[str, str], ...]] = Observed(())  # (label, value) of the bin under the cursor
    tof_profile: Observed[TofProfile | None] = Observed(None)
    show_line_profile: Observed[bool] = Observed(True)
    line_mode: Observed[LineMode] = Observed(LineMode.ROW)  # the default reads along tangential (sinogram, viewgram)
    line_axis_names: Observed[tuple[str, str]] = Observed(("", ""))  # what ROW and COLUMN read, e.g. "along tangential"
    free_line: Observed[FreeLine | None] = Observed(None)  # the FREE line on the image; None in other modes
    show_tof_overlay: Observed[bool] = Observed(False)  # one faint line-profile curve per TOF bin
    line_profile: Observed[LineProfile | None] = Observed(None)
    frozen_at: Observed[tuple[float, float] | None] = Observed(None)  # where the frozen LOR is on the image
    frozen_elsewhere: Observed[bool] = Observed(False)  # it is in another slice: only the TOF profile is still its own
    show_scanner_view: Observed[bool] = Observed(True)
    scanner_title: Observed[str] = Observed(SCANNER_TITLE)  # says so if the scanner is invented (the demo)
    scanner_note: Observed[str] = Observed("")  # why there is no 3D view of this data; "" if there is
    scanner_boxes: Observed[DetectorBoxes | None] = Observed(None)  # the detectors; None without a geometry
    scanner_scene: Observed[ScannerScene | None] = Observed(None)  # the slice and the LOR; None while hidden
    metrics: Observed[tuple[tuple[str, str], ...]] = Observed(())  # (label, value) for the current slice
    context: Observed[tuple[str, ...]] = Observed(())  # chips describing the current selection

    def __init__(
        self,
        on_status: MessageSink | None = None,
        on_error: MessageSink | None = None,
        on_recovered: MessageSink | None = None,
    ) -> None:
        """``on_status`` receives status-bar messages, ``on_error`` failures to show to the user (once per
        failure, also when the text repeats). ``on_recovered`` receives the start of the errors that are over, each
        time that something which can fail with them has worked. All default to doing nothing."""
        super().__init__()
        self._on_status: MessageSink = on_status or (lambda _message: None)
        self._on_error: MessageSink = on_error or (lambda _message: None)
        self._on_recovered: MessageSink = on_recovered or (lambda _error: None)
        self._dataset: ProjDataset | None = None
        self._selection: Selection | None = None
        self._slice: SliceImage | None = None
        self._lock: LevelLock | None = None  # set exactly when level_mode is LOCKED
        self._global_range: GlobalRangeReader | None = None  # while it is being read
        self._last_pixel: tuple[int, int] | None = None
        self._cursor: tuple[float, float] | None = None  # last hover position in axis coordinates
        self._frozen: Lor | None = None  # the LOR the profiles keep while frozen (a click)
        self.data_number = 0  # counts the data sets shown: tells the view one from the next
        self._profile_lor: Lor | None = None  # the LOR the profiles on screen read
        self._tof_profile_of: tuple[Lor, Selection | None] | None = None  # what ``tof_profile`` was worked out for
        self._tof_profile_failed = False  # the TOF profile of that LOR could not be read: the next hover tries again
        self._logged_profile_errors: set[str] = set()  # of the data on screen
        self._bin_images: tuple[SliceImage, ...] | None = None  # the image in every TOF bin, once the overlay needed it
        self._free_line_axes: tuple[str, str] | None = None  # the image axes the free line was drawn on
        self._free_line_drawn: FreeLine | None = None  # the free line as drawn, before a smaller image cut it
        self._scanner_slice: tuple[Selection, ScannerScene] | None = None  # the slice's shapes, without an LOR
        self._free_line_extent: tuple[int, int, int, int] | None = None  # the image extent it was fitted to
        self._last_play_axis: str | None = None  # the axis whose play button was pressed last
        self._wanted_axial: int | None = None  # the axial position to go back to after a shorter segment
        self._play_direction = 1  # +1 or -1; turns round at the ends in BOUNCE mode

    # ---- read access ------------------------------------------------------------------
    @property
    def scanner_image(self) -> DisplayImage | None:
        """The image to paint into the 3D scanner view: a viewgram, while that view is shown."""
        shown = self.show_scanner_view and not self.scanner_note and self.slice_mode is ImageType.VIEWGRAM
        return self.image if shown else None

    @property
    def tof_plot_shown(self) -> bool:
        """Whether the TOF profile has a place on screen: only for TOF data, while the user has it switched on."""
        return self.tof_available and self.show_tof_profile

    @property
    def frozen_off_image(self) -> bool:
        """Whether the line plot is empty because the frozen LOR is not on this image. Only for the plot's caption:
        also True while there is no line profile for another reason (its plot is hidden, or it could not be read)."""
        return self.frozen_at is not None and self.line_profile is None

    @property
    def global_range_percent(self) -> int | None:
        """``global_range_progress`` in whole percent."""
        return None if self.global_range_progress is None else int(100 * self.global_range_progress)

    @property
    def view_angle(self) -> float | None:
        """The angle phi of the view on screen, in radians; None without one, or without a 3D view."""
        current = self._current()
        if current is None or self.scanner_boxes is None:
            return None
        return view_angle(current[0].info, current[1], self._frozen)

    @property
    def frame_ms(self) -> int:
        """How long one step of the playback stays on screen (milliseconds)."""
        return int(1000 / self.fps)

    def dimension(self, name: str) -> AxisRow:
        """The toolbar row of axis ``name``; KeyError if it has none (an axis of the image, or no TOF)."""
        for row in self.axis_rows:
            if row.name == name:
                return row
        raise KeyError(name)

    @property
    def play_target(self) -> str | None:
        """The axis ``toggle_play`` plays: the one played last while it still has a toolbar row; otherwise TOF for
        TOF data, else the fixed axis of the image type, also while TOF can't play. None before data is loaded."""
        current = self._current()
        if current is None:
            return None
        dataset, sel = current
        axes = toolbar_axes(dataset.info, sel)
        target = self._last_play_axis if self._last_play_axis in axes else axes[-1]
        if target == "tof" and play_blocker(dataset.info, sel, target) is not None:
            return sel.active_dimension
        return target

    @property
    def frozen_text(self) -> str:
        """The bins of the LOR the profiles are frozen at, as the status line gives them; "" if they are not frozen."""
        return formatting.frozen_at_text(self._frozen) if self._frozen is not None else ""

    def settings(self) -> dict[str, object]:
        """The user's display, profile and animation choices, as plain JSON-able values, to restore in a
        later session with ``restore_settings`` (nothing about the data set itself)."""
        return {
            "colormap": self.colormap,
            "log_display": self.log_display,
            "fps": self.fps,
            "play_mode": self.play_mode.name,
            "show_tof_profile": self.show_tof_profile,
            "show_line_profile": self.show_line_profile,
            "line_mode": self.line_mode.name,
            "show_tof_overlay": self.show_tof_overlay,
            "show_scanner_view": self.show_scanner_view,
        }

    def position(self) -> dict[str, object]:
        """Where the user is in the data set, as plain JSON-able values for ``restore_position``: the slice, locked
        colour levels, frozen profiles and the free line. Empty before data is loaded."""
        current = self._current()
        if current is None:
            return {}
        line, axes = self._free_line_drawn, self._free_line_axes
        drawn = DrawnLine(line, axes) if line is not None and axes is not None else None
        return position_to_save(Position(current[1], self._lock, self._frozen, drawn), current[0].info)

    def looks_misread(self) -> bool:
        """Do the values on screen look as if the header gives a wrong number format or byte order?"""
        current = self._current()
        return current is not None and current[0].looks_misread(current[1])

    # ---- commands --------------------------------------------------------------------
    @_command
    def restore_settings(self, saved: Mapping[str, object]) -> None:
        """Restore what ``settings`` returned. Unknown keys and values of the wrong kind (an old or
        hand-edited settings file) are skipped, each on its own."""

        def flag(key: str) -> bool | None:
            value = saved.get(key)
            return value if isinstance(value, bool) else None

        colormap = saved.get("colormap")
        if isinstance(colormap, str) and colormap in COLORMAPS:
            self.set_colormap(colormap)
        fps = saved.get("fps")
        if isinstance(fps, int) and not isinstance(fps, bool):
            self.set_fps(fps)
        play_mode = saved.get("play_mode")
        if isinstance(play_mode, str) and play_mode in PlayMode.__members__:
            self.set_play_mode(PlayMode[play_mode])
        line_mode = saved.get("line_mode")
        if isinstance(line_mode, str) and line_mode in LineMode.__members__:
            self.set_line_mode(LineMode[line_mode])
        if (value := flag("log_display")) is not None:
            self.set_log_display(value)
        if (value := flag("show_tof_profile")) is not None:
            self.set_show_tof_profile(value)
        if (value := flag("show_line_profile")) is not None:
            self.set_show_line_profile(value)
        if (value := flag("show_tof_overlay")) is not None:
            self.set_show_tof_overlay(value)
        if (value := flag("show_scanner_view")) is not None:
            self.set_show_scanner_view(value)

    @_command
    def show_dataset(self, dataset: ProjDataset) -> bool:
        """Show ``dataset`` from its initial selection. Raises if its first slice cannot be read, and then
        nothing changes on screen. Returns True if colour levels locked on the previous data set were unlocked.

        The previous data set keeps only what is on screen from here on, so that its cache is not in memory
        together with the segments read from ``dataset``."""
        if self._dataset is not None:
            self._dataset.drop_unused()
        selection = Selection.initial(dataset.info)
        rendered = self._render(dataset, selection, None)  # first slice must be readable
        # A new data set starts adaptive: limits locked on another data set (other units, other scale)
        # would show it saturated or black without saying why.
        was_locked = self._lock is not None
        self._lock = None
        self.level_mode = LevelMode.ADAPTIVE
        self._set_play_axis(None)
        self._last_play_axis = None
        self._wanted_axial = None
        self.data_number += 1
        self.title = dataset.info.name
        self.title_path = dataset.info.path
        self.summary = formatting.dataset_summary(dataset.info)
        self.tof_available = dataset.info.is_tof
        self.tof_range = (dataset.info.min_tof, dataset.info.max_tof) if dataset.info.is_tof else None
        self.tof_profile = None
        self.pixel_text = ""
        self.readout = ()
        self._cursor = None
        self._frozen = None
        self._free_line_axes = None
        self.free_line = None
        self._load_scanner(dataset.info)
        self._logged_profile_errors.clear()
        self._commit(dataset, selection, rendered)
        if self.scanner_scene is None:  # the same data set again: for _commit nothing has changed
            self._update_scanner_scene()
        return was_locked

    @_command
    def restore_position(self, saved: Mapping[str, object]) -> bool:
        """Go to what ``position`` returned, in the data set just shown. Returns False, and stays, if that was for
        data of other dimensions, or if the slice cannot be read."""
        current = self._current()
        position = None if current is None else saved_position(saved, current[0].info)
        if position is None:
            return False
        before = self._lock, self._frozen, self._free_line_drawn, self._free_line_axes
        self._lock, self._frozen = position.lock, position.frozen
        if (drawn := position.drawn_line) is not None:
            self.free_line = None  # drawn again from this one
            self._free_line_drawn, self._free_line_axes = drawn.line, drawn.axes
        shown = self._show(position.selection)
        if not shown:
            self._lock, self._frozen, self._free_line_drawn, self._free_line_axes = before
            self._update_free_line()
        self.level_mode = LevelMode.ADAPTIVE if self._lock is None else LevelMode.LOCKED
        self._update_profiles()  # ``_commit`` leaves them for a slice that is on screen already
        return shown

    @_command
    def set_value(self, dim: str, value: int) -> None:
        if (current := self._current()) is not None:
            dataset, sel = current
            if dim == "segment":
                new, self._wanted_axial = sel.with_segment(dataset.info, value, self._wanted_axial)
                self._show(new)
            elif self._show(sel.with_value(dataset.info, dim, value)) and dim == "axial":
                self._wanted_axial = None  # the user's choice replaces the one kept for longer segments

    @_command
    def step(self, dim: str, delta: int) -> None:
        if (current := self._current()) is not None:
            _, sel = current
            self.set_value(dim, sel.get(dim) + delta)

    @_command
    def step_active(self, delta: int) -> None:
        if (current := self._current()) is not None:
            _, sel = current
            self.step(sel.active_dimension, delta)

    @_command
    def set_slice_mode(self, mode: ImageType) -> None:
        if (current := self._current()) is not None:
            _, sel = current
            self._show(sel.with_slice_mode(SliceMode[mode.name]))

    @_command
    def set_tof_mode(self, mode: TofDisplay) -> None:
        if (current := self._current()) is not None:
            _, sel = current
            self._show(sel.with_tof_mode(TofMode[mode.name]))

    @_command
    def set_playing(self, playing: bool) -> None:
        """Play ``play_target``, or pause whatever plays."""
        if not playing:
            self._pause()
        elif (target := self.play_target) is not None:
            self._start_playing(target)

    @_command
    def toggle_play(self) -> None:
        """Pause, or play the axis played last."""
        self.set_playing(not self.playing)

    @_command
    def toggle_play_axis(self, dim: str) -> None:
        """A row's play button: pause ``dim`` if it plays, otherwise play it instead of any other axis."""
        if self.play_axis == dim:
            self._pause()
        else:
            self._start_playing(dim)

    @_command
    def stop_playing(self) -> None:
        """End playback without reading anything, for a window that closes. A pause may read every TOF bin, for the
        line profile's curves that playback left out; here they come back with the next slice."""
        self._set_play_axis(None)

    @_command
    def set_play_mode(self, mode: PlayMode) -> None:
        """LOOP wraps round at the ends of the axis, BOUNCE turns round."""
        self.play_mode = PlayMode(mode)
        if self.play_mode is PlayMode.LOOP:
            self._play_direction = 1  # Loop always runs forwards, also when chosen on Bounce's way back

    @_command
    def set_show_tof_profile(self, shown: bool) -> None:
        """Show or hide the TOF profile plot (it is never shown for non-TOF data). While it is hidden
        nothing is read for it."""
        self.show_tof_profile = bool(shown)
        if self._ready():
            self._update_tof_profile()

    @_command
    def set_show_line_profile(self, shown: bool) -> None:
        """Show or hide the line profile plot. While it is hidden nothing is read for it."""
        self.show_line_profile = bool(shown)
        if self._ready():
            self._update_line_profile()

    @_command
    def set_show_scanner_view(self, shown: bool) -> None:
        """Show or hide the 3D scanner view. While it is hidden nothing is computed for it."""
        self.show_scanner_view = bool(shown)
        if self._ready():
            self._update_scanner_scene()

    @_command
    def set_line_mode(self, mode: LineMode) -> None:
        """ROW or COLUMN through the LOR the profiles show (the last one under the cursor, or the frozen
        one), or FREE along a line drawn on the image."""
        self.line_mode = LineMode(mode)
        if self._ready():
            self._update_free_line()
            self._update_line_profile()

    @_command
    def set_free_line(self, x0: float, y0: float, x1: float, y1: float) -> None:
        """The user moved the free line (axis coordinates of the image)."""
        line = (float(x0), float(y0), float(x1), float(y1))
        if self.line_mode is not LineMode.FREE or not all(np.isfinite(line)) or not self._ready():
            return
        assert self._slice is not None and self.free_line is not None, "Free mode always has a line"
        inside = keep_free_line_inside(line, self.free_line, self._slice)
        self.free_line = self._free_line_drawn = inside
        if inside != line:
            self._mark_changed("free_line")  # draw it back inside, also if it has not changed here
        self._update_line_profile()

    @_command
    def set_show_tof_overlay(self, shown: bool) -> None:
        """Add one faint curve per TOF bin to the line profile (TOF data only)."""
        self.show_tof_overlay = bool(shown)
        if not self._bin_images:
            self._bin_images = None  # they could not be read: try again
        if self._ready():
            self._update_line_profile()

    @_command
    def click_at(self, x: float, y: float) -> None:
        """A click on the image: freeze the profiles at the LOR there, or release them if they are frozen."""
        if self._frozen is not None:
            self.release_freeze()
        elif self._slice is not None and self._ready():
            row, col = self._slice.pixel_from_axes(x, y)
            if self._slice.value_at(row, col) is not None:
                self._freeze(lor_at(self._loaded()[1], self._slice, row, col))

    @_command
    def toggle_freeze(self) -> None:
        """As a click, without a mouse: release, or freeze at the cursor (the centre of the image without one)."""
        if self._frozen is not None:
            self.release_freeze()
        elif (im := self.image) is not None:
            x, y = self._cursor if self._cursor is not None else (im.x0 + im.width / 2, im.y0 + im.height / 2)
            self.click_at(x, y)

    @_command
    def release_freeze(self) -> None:
        """The profiles follow the cursor again."""
        if self._frozen is None:
            return
        self._frozen = None
        self.frozen_at, self.frozen_elsewhere = None, False
        self._last_pixel = None  # the next hover redraws the profiles, also on the pixel it left
        self._on_status("Profiles follow the cursor")
        if self._ready():
            self._update_profiles()

    @_command
    def set_fps(self, fps: int) -> None:
        self.fps = int(min(max(fps, MIN_FPS), MAX_FPS))

    @_command
    def tick(self) -> None:
        """One playback step; the view calls this from its timer. Ignored unless ``playing``,
        so a stale timer event after pause/error/collapse does nothing."""
        current = self._current()
        dim = self.play_axis
        if current is None or dim is None:
            return
        dataset, sel = current
        info = dataset.info
        if play_blocker(info, sel, dim) is not None:
            self._set_play_axis(None)
            return
        lo, hi = sel.range(info, dim)
        value, direction = next_play_value(sel.get(dim), lo, hi, self._play_direction, self.play_mode)
        if dim == "segment":
            new, self._wanted_axial = sel.with_segment(info, value, self._wanted_axial)
        else:
            new = sel.with_value(info, dim, value)
        if self._show(new):
            self._play_direction = direction
            if dim == "axial":
                self._wanted_axial = None  # the segments start from here

    @_command
    def set_colormap(self, name: str) -> None:
        if name not in COLORMAPS:
            raise ValueError(f"unknown colour map {name!r}; choose from {COLORMAPS}")
        self.colormap = name

    @_command
    def set_level_mode(self, mode: LevelMode) -> None:
        """ADAPTIVE: levels follow every slice. LOCKED: freeze the levels shown now, so they stay constant
        across every navigation (index, slice mode, TOF bin or reduction, playback, log toggle) until
        edited or unlocked. Ignored while nothing is loaded, and refused on a slice of one value (an empty
        one, say): it has no range, and any made-up one would show the other slices saturated or black."""
        mode = LevelMode(mode)
        if not self._ready() or mode is self.level_mode:
            return
        if mode is LevelMode.LOCKED:
            if self.image is None or not has_range(self.image.data):
                self._on_status(
                    "Colour levels not locked: every bin was shown with the same value. "
                    "Lock on a slice with counts, or use Global range"
                )
                self._mark_changed("level_mode")  # snap the switch back
                return
            lo, hi = self._shown_levels()
            self._lock_at(LevelLock(lo, hi, self.log_display))
        else:
            self._apply_lock(None)

    @_command
    def toggle_level_lock(self) -> None:
        """Adaptive <-> Locked."""
        self.set_level_mode(LevelMode.ADAPTIVE if self.level_mode is LevelMode.LOCKED else LevelMode.LOCKED)

    @_command
    def lock_global_range(self) -> None:
        """Lock the levels at the range of the whole data set as displayed in the current TOF mode
        (every segment and, for single bins, every TOF bin). Reads everything once; on failure nothing changes.

        This only starts it: ``advance_global_range`` does the work, a little at a time, and locks at the end.
        Other slices can be looked at meanwhile. Choosing other levels, another TOF mode or data set ends it."""
        current = self._current()
        if current is None or self._global_range is not None:
            return
        self._global_range = GlobalRangeReader(*current)
        self.global_range_progress = 0.0
        self._on_status("Reading the whole data set for its global range")

    @_command
    def advance_global_range(self, go_on: Callable[[], bool] = lambda: False) -> None:
        """Read on for the global range, for one step and more while ``go_on()``; the view, which has the clock, calls
        this while ``global_range_progress`` is not None. Ignored otherwise, so a stale timer event does nothing."""
        if self._global_range is None:
            return
        try:
            lock = self._global_range.advance(go_on)
        except Exception as exc:  # noqa: BLE001 - keep the current levels, tell the user why
            self._end_global_range()
            self._report_error(f"{GLOBAL_RANGE_ERROR}: {exc}", exc)
            self._mark_changed("level_mode", "levels")  # snap the widgets back
            return
        if lock is None:
            self.global_range_progress = self._global_range.progress
            return
        self._end_global_range()
        self._on_recovered(GLOBAL_RANGE_ERROR)
        self._lock_at(lock)

    @_command
    def cancel_global_range(self) -> None:
        """Stop reading for the global range; the levels stay as they are."""
        if self._global_range is not None:
            self._end_global_range()
            self._on_status("Global range cancelled: the colour levels were not changed")

    @_command
    def toggle_global_range(self) -> None:
        """The *Global range* button: start, or cancel while it is being read."""
        if self._global_range is None:
            self.lock_global_range()
        else:
            self.cancel_global_range()

    def _end_global_range(self) -> None:
        self._global_range = None
        self.global_range_progress = None

    @_command
    def set_log_display(self, enabled: bool) -> None:
        """Adaptive levels are recomputed in the new scale; locked levels stay locked and are mapped
        through the same transform as the pixels (see ``LevelLock``)."""
        old = self.log_display
        self.log_display = bool(enabled)
        if (current := self._current()) is not None and not self._show(current[1]):
            self.log_display = old

    @_command
    def set_manual_levels(self, lo: float, hi: float) -> None:
        """The user dragged the histogram region or typed a limit: lock the levels at (lo, hi) in the
        displayed scale (this locks them if they were adaptive). A range that is empty, inverted or not
        finite, or that marks values beyond float32, is rejected; ``levels`` is then re-announced so the
        view puts its widgets back."""
        if not (np.isfinite(lo) and np.isfinite(hi)) or hi <= lo:
            self._on_status(f"Ignored level range {lo:g} .. {hi:g}: the minimum must be below the maximum")
            self._mark_changed("levels")
            return
        # No pixel is beyond float32, and switching the log display off would make such a level infinite
        largest = float(np.log1p(LARGEST_VALUE)) if self.log_display else LARGEST_VALUE
        if hi > largest or lo < -LARGEST_VALUE:
            self._on_status(formatting.level_too_large(lo, hi, largest, self.log_display))
            self._mark_changed("levels")
            return
        if self._ready():
            self._lock_at(LevelLock(float(lo), float(hi), self.log_display))

    @_command
    def set_level_bounds(self, low: float | None = None, high: float | None = None) -> None:
        """Type in one or both colour-scale limits (locks the levels). Ignored if it would
        make the range empty or inverted."""
        cur_lo, cur_hi = self.levels if self.levels is not None else (0.0, 1.0)
        lo = cur_lo if low is None else float(low)
        hi = cur_hi if high is None else float(high)
        self.set_manual_levels(lo, hi)

    @_command
    def set_level_text(self, key: str, text: str) -> None:
        """What the user typed as the ``low`` or ``high`` limit. If it is not a number, a message says so and
        ``levels`` is re-announced, so the view puts its box back. An emptied box only goes back."""
        value = formatting.parse_number(text)
        if value is not None:
            self.set_level_bounds(**{key: value})
            return
        if text.strip():
            self._on_status(formatting.level_not_a_number({"low": "Min", "high": "Max"}[key], text.strip()))
        self._mark_changed("levels")

    @_command
    def hover_at(self, x: float, y: float) -> None:
        """Cursor at axis coordinates (x = column axis, y = row axis) of the displayed image."""
        if self._slice is None or self._dataset is None:
            return
        self._cursor = (x, y)
        self._hover(x, y)

    @_command
    def hover_leave(self) -> None:
        self._cursor = None
        self.pixel_text = ""
        self.readout = ()

    def _hover(self, x: float, y: float) -> None:
        image, (dataset, sel) = self._slice, self._loaded()
        assert image is not None, "a slice is shown whenever data is loaded"
        row, col = image.pixel_from_axes(x, y)
        value = image.value_at(row, col)
        if value is None:
            self.pixel_text = ""
            self.readout = ()
            return
        self.pixel_text = formatting.format_pixel(image, row, col, value)
        self.readout = formatting.format_readout(dataset.info, sel, image, row, col, value)
        if (row, col) != self._last_pixel or self._tof_profile_failed:
            self._last_pixel = (row, col)
            if self._frozen is None:  # frozen profiles keep their LOR while the cursor moves
                self._update_profiles()

    # ---- internals ---------------------------------------------------------------------
    def _ready(self) -> bool:
        return self._current() is not None

    def _current(self) -> tuple[ProjDataset, Selection] | None:
        """The loaded data set and the current selection, or None before the first successful load."""
        if self._dataset is None or self._selection is None:
            return None
        return self._dataset, self._selection

    def _loaded(self) -> tuple[ProjDataset, Selection]:
        """``_current()`` for the internals that only run once data is loaded."""
        current = self._current()
        assert current is not None, "no data loaded"
        return current

    def _shown_levels(self) -> tuple[float, float]:
        """The levels on screen; there always are some once data is loaded."""
        levels = self.levels
        assert levels is not None, "no data loaded"
        return levels

    def _report_error(self, message: str, exc: Exception) -> None:
        log_error(_log, message, exc)
        self._on_error(message)

    def _lock_at(self, lock: LevelLock) -> None:
        if self._apply_lock(lock):
            lo, hi = self._shown_levels()
            self._on_status(f"Colour levels locked at {formatting.format_number(lo)} .. {formatting.format_number(hi)}")

    def _apply_lock(self, lock: LevelLock | None) -> bool:
        """Switch to ``lock`` (None: adaptive) and redraw the current slice. All or nothing, like ``_show``."""
        old = self._lock
        self._lock = lock
        self.level_mode = LevelMode.ADAPTIVE if lock is None else LevelMode.LOCKED
        if self._show(self._loaded()[1]):
            self._end_global_range()  # it would replace the levels just chosen
            if lock is None:
                self._on_status("Colour levels follow each slice")
            return True
        self._lock = old
        self.level_mode = LevelMode.ADAPTIVE if old is None else LevelMode.LOCKED
        return False

    def _show(self, selection: Selection) -> bool:
        """Display ``selection`` of the current data set. All or nothing: if the slice cannot be read the
        previous selection, picture and controls stay (the view is told to repaint the controls)."""
        try:
            dataset, _ = self._loaded()
            rendered = self._render(dataset, selection, self._lock)
        except Exception as exc:  # noqa: BLE001 - keep the previous picture, tell the user why
            self._set_play_axis(None)  # never keep playing into a stream of identical errors
            self._report_error(f"{SLICE_ERROR}: {exc}", exc)
            self._mark_changed("axis_rows", "slice_mode", "tof_mode", "level_mode", "log_display")  # snap back
            return False
        self._commit(dataset, selection, rendered)
        self._on_recovered(SLICE_ERROR)
        return True

    def _commit(self, dataset: ProjDataset, sel: Selection, rendered: _Rendered) -> None:
        """Make ``dataset``/``sel`` current and publish everything derived from them (cannot fail)."""
        if self._bin_images is not None and (
            dataset is not self._dataset
            or self._selection is None
            or replace(self._selection, tof=sel.tof, tof_mode=sel.tof_mode) != sel
        ):
            self._bin_images = None  # another slice; another TOF bin or reduction shows the same one
        if self._global_range is not None and (
            dataset is not self._dataset or self._selection is None or sel.tof_mode is not self._selection.tof_mode
        ):
            self._end_global_range()  # it is the range of what was shown before
            self._on_status("Global range cancelled: the TOF mode or the data set changed")
        redrawn = dataset is self._dataset and sel == self._selection  # only the levels or the log display changed
        self._dataset, self._selection = dataset, sel
        info = dataset.info
        self.slice_mode = ImageType[sel.slice_mode.name]
        self.tof_mode = TofDisplay[sel.tof_mode.name]
        self.tof_marker = sel.tof if info.is_tof and sel.tof_mode is TofMode.BIN else None
        if self.play_axis is not None and play_blocker(info, sel, self.play_axis) is not None:
            self._set_play_axis(None)  # e.g. TOF collapsed, or the playing axis is now an image axis
        self._refresh_rows()
        image = rendered.image
        self._slice = image
        old = self.image
        rows, cols = image.shape
        new = DisplayImage(
            rendered.display,
            image.col_origin - 0.5,
            image.row_origin - 0.5,
            float(cols),
            float(rows),
            image.row_axis,
            image.col_axis,
            formatting.slice_title(info, sel),
        )
        self.image = new
        if self._cursor is not None and old is not None:
            self._cursor = same_place(self._cursor, old, new)  # the mouse rests while the axes change
        self.levels = rendered.levels
        self.metrics = formatting.format_metrics(rendered.stats)
        self.context = (
            *formatting.context_chips(info, sel),
            *formatting.level_chips(rendered.levels if self._lock is not None else None, self.log_display),
            *formatting.nonfinite_chips(rendered.stats),
        )
        self.info_text = (
            formatting.describe_dataset(info) + "\n\n" + formatting.describe_slice(new.title, image, rendered.stats)
        )
        self.info_warnings = formatting.warning_lines(info)
        self.line_axis_names = line_axis_names(image)
        self._update_free_line()
        self.frozen_at = image_position(image, self._frozen) if self._frozen is not None else None
        self.frozen_elsewhere = self._frozen is not None and bool(other_slice(self._frozen, sel))
        # the LOR under a resting cursor changes with the selection: recompute readout and profiles
        self._last_pixel = None
        if self._cursor is not None:
            self._hover(*self._cursor)
        # frozen, or no cursor on the image: not updated by _hover. Redrawn: the profiles still hold, and stay
        if not redrawn and (self._frozen is not None or self._last_pixel is None):
            self._update_profiles()

    def _set_play_axis(self, dim: str | None) -> None:
        self.play_axis = dim
        self.playing = dim is not None
        if self._current() is not None:
            self._refresh_rows()  # each row shows whether it plays

    def _pause(self) -> None:
        self._set_play_axis(None)
        if self._ready() and self.show_tof_overlay and self._bin_images is None:
            self._update_line_profile()  # with the curves per TOF bin that playback left out

    def _start_playing(self, dim: str) -> None:
        """Play ``dim`` (instead of any other axis) if it can be played; remember it for ``toggle_play``."""
        current = self._current()
        if current is None or play_blocker(current[0].info, current[1], dim) is not None:
            return
        self._last_play_axis = dim
        self._play_direction = 1
        self._set_play_axis(dim)

    def _refresh_rows(self) -> None:
        dataset, sel = self._loaded()
        info = dataset.info
        self.axis_rows = axis_rows(info, sel, self.play_axis)
        target = self.play_target
        self.can_play = target is not None and play_blocker(info, sel, target) is None
        if (dim := self.play_axis or target) is not None:
            self.play_noun = DIM_NOUNS[dim]

    def _render(self, dataset: ProjDataset, sel: Selection, lock: LevelLock | None) -> _Rendered:
        """Everything needed to show ``sel``, computed without touching any observable state (may raise).
        Locked levels depend only on ``lock`` and the display scale, never on the slice."""
        image = dataset.slice(sel)
        disp = display_values(image.data, self.log_display)
        lo, hi = lock.shown(self.log_display) if lock is not None else (finite_range(disp) or (0.0, 1.0))
        if hi <= lo:
            hi = lo + min_span(lo)
        return _Rendered(image, disp, (float(lo), float(hi)), dataset.stats(image))

    def _probe(self) -> Lor | None:
        """The LOR the profiles read: the frozen one, else the one under the cursor (None if off the image)."""
        if self._frozen is not None:
            return self._frozen
        image, (_, sel) = self._slice, self._loaded()
        if image is None or self._cursor is None:
            return None
        row, col = image.pixel_from_axes(*self._cursor)
        return lor_at(sel, image, row, col) if image.value_at(row, col) is not None else None

    def _update_profiles(self) -> None:
        self._profile_lor = self._probe()
        self._update_tof_profile()
        self._update_line_profile()
        self._update_scanner_scene()

    def _update_tof_profile(self) -> None:
        dataset, sel = self._loaded()
        lor = self._profile_lor
        self._tof_profile_failed = False
        if not dataset.info.is_tof or lor is None or not self.show_tof_profile:
            self.tof_profile = None
        else:
            # The counts depend on the LOR alone; the rest on the selection, but only while TOF is collapsed.
            # So it stays while the TOF bins play: with a small cache every bin would be read again for each frame.
            shows = (lor, None if sel.tof_mode is TofMode.BIN else sel)
            if self.tof_profile is not None and self._tof_profile_of == shows:
                return
            try:
                self.tof_profile = tof_profile(dataset, sel, lor)
                self._tof_profile_of = shows
                self._on_recovered(TOF_PROFILE_ERROR)
            except Exception as exc:  # noqa: BLE001 - the image stays, tell the user why
                self.tof_profile = None  # not the previous LOR's counts
                self._tof_profile_failed = True
                self._profile_failed(f"{TOF_PROFILE_ERROR}: {exc}", exc)

    def _load_scanner(self, info: ProjDataInfo) -> None:
        self._scanner_slice = None
        self.scanner_scene = None
        self.scanner_boxes, self.scanner_title, self.scanner_note = scanner_card(info)

    def _update_scanner_scene(self) -> None:
        dataset, sel = self._loaded()
        geometry, boxes = dataset.info.geometry, self.scanner_boxes
        if geometry is None or boxes is None or not self.show_scanner_view:
            self.scanner_scene = None
            return
        # the slice's shapes do not depend on TOF, nor on the LOR, which changes with every mouse move
        key = replace(sel, tof=0, tof_mode=TofMode.BIN)
        try:
            if self._scanner_slice is None or self._scanner_slice[0] != key:
                self._scanner_slice = key, build_slice(geometry, boxes, sel)
            self.scanner_scene = with_lor(self._scanner_slice[1], geometry, sel, self._profile_lor)
        except Exception:  # noqa: BLE001 - as in _load_scanner; not an error banner for every slice
            _log.warning("%s: no 3D view", dataset.info.path or dataset.info.name, exc_info=True)
            self.scanner_scene = None
            self.scanner_boxes, self.scanner_title, self.scanner_note = NO_CARD

    def _update_line_profile(self) -> None:
        if not self.show_line_profile:
            self.line_profile = None
            return
        dataset, sel = self._loaded()
        image = self._slice
        assert image is not None, "a slice is shown whenever data is loaded"
        try:
            reads = self.free_line if self.line_mode is LineMode.FREE else self._profile_lor
            overlay = self.show_tof_overlay and dataset.info.is_tof and reads is not None
            if overlay and self._bin_images is None and self.play_axis is not None:
                # playback leaves the curves out if each step would read every TOF bin's segment from the source
                overlay = dataset.tof_slices_are_cheap(sel, all_segments=self.play_axis == "segment")
            if overlay and self._bin_images is None:
                self._bin_images = self._read_bin_images(dataset, sel, image)
            profile = line_profile_for(
                dataset,
                image,
                self.line_mode,
                self._profile_lor,
                self.free_line,
                (self._bin_images or ()) if overlay else (),
            )
            if profile is not None and self._frozen is not None and self.line_mode is not LineMode.FREE:
                profile = replace(profile, title=profile.title + other_slice(self._frozen, sel))
            self.line_profile = profile
        except Exception as exc:  # noqa: BLE001 - the image stays, tell the user why
            self.line_profile = None
            self._profile_failed(f"Line profile unavailable: {exc}", exc)

    def _profile_failed(self, message: str, exc: Exception) -> None:
        """The image can be read but a profile cannot: report it, once. Playback would repeat it at each step.
        The log has it once for each data set: a moving mouse tries again all the time."""
        self._set_play_axis(None)
        if message not in self._logged_profile_errors:
            self._logged_profile_errors.add(message)
            log_error(_log, message, exc)
        self._on_error(message)

    def _read_bin_images(self, dataset: ProjDataset, sel: Selection, image: SliceImage) -> tuple[SliceImage, ...]:
        """The image in every TOF bin; none (so the profile is drawn without them) if one cannot be read."""
        try:
            return dataset.tof_slices(sel, image)
        except Exception as exc:  # noqa: BLE001 - the profile is shown without them
            self._profile_failed(f"Profiles per TOF bin unavailable: {exc}", exc)
            return ()

    def _update_free_line(self) -> None:
        """A free line is shown in FREE mode only; it starts across the image, and again when the image
        axes change (a line drawn on a sinogram means nothing on a viewgram). On a smaller image (a segment
        with fewer axial positions) it is cut to the part inside, within reach; a larger one gives it back."""
        image = self._slice
        if self.line_mode is not LineMode.FREE or image is None:
            self.free_line = None  # the line drawn is kept for the next time Free is chosen
            return
        axes = (image.row_axis, image.col_axis)
        extent = (*image.shape, image.row_origin, image.col_origin)
        if self._free_line_drawn is None or self._free_line_axes != axes:
            self.free_line = self._free_line_drawn = default_free_line(image)
            self._free_line_axes = axes
        elif self.free_line is None or extent != self._free_line_extent:
            self.free_line = fit_free_line(self._free_line_drawn, image)
        self._free_line_extent = extent

    def _freeze(self, lor: Lor) -> None:
        image = self._slice
        assert image is not None, "a slice is shown whenever data is loaded"
        self._frozen = lor
        self.frozen_at, self.frozen_elsewhere = image_position(image, lor), False
        self._on_status(self.frozen_text)
        self._update_profiles()
