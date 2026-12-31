# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the projection data pane, the self-contained display of one data set.

A pane shows what its ``ProjectionPaneViewModel`` holds: the title and context chips, the image with
its colour bar (histogram) and, beside it, the colour level controls (Adaptive | Locked, Max, Min and
the global range), the cursor readout floating in a corner of the image, the slice metrics and, in a
fixed-width column on the right, the 3D scanner view and the profile plots: the TOF profile and the line profile
(Row | Column | Free, with an optional curve per TOF bin, and the line it reads drawn on the image). A click on the
image freezes both profiles at that LOR, marked on the image; another click (or the view model's
``release_freeze``) releases them. It binds only to its own view model and knows nothing about the window, the rail or the toolbar, so a window can later hold several panes (#20).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable, Generator
from dataclasses import replace
from typing import ParamSpec

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import (
    ALONG_AXIS,
    LEVEL_MODE_OPTIONS,
    LINE_MODE_OPTIONS,
    SIDE,
    BindingRegistry,
    Camera,
    LevelMode,
    LineMode,
    ProjectionPaneViewModel,
    facing_view,
    level_caption,
)
from ..viewmodel.formatting import LONGEST_METRICS
from ..viewmodel.scanner_card import SCANNER_TITLE
from ..viewmodel.scanner_picture import colour_image
from . import components as ui
from ._compat import override
from .chips import ChipRow
from .folding import TAB_WIDTH, FoldingPanel
from .keys import BACK_KEY, LOCK_KEY, key_name
from .label_text import hint
from .metric_grid import MetricGrid
from .number_edit import NumberEdit
from .plot_cards import CardSlot, PlotCard, PlotSplitter
from .plot_mouse import ImageArea, ProfilePlot, drag_axis_with_ctrl_only
from .readout import DEFAULT_CORNER, near_for, readout_corner
from .scanner_view import ScannerView
from .styling import (
    HaloLineROI,
    curve_pen,
    disable_gradient_menu,
    draw_in_segments,
    fit_graphics_width,
    hide_title,
    paints_all_of_itself,
    show_title,
    style_graphics_widget,
    style_histogram,
    style_line_roi,
    style_plot,
)
from .theme import DARK, GAP, GUTTER, Palette
from .tof_plot import TofViewBox

COLOUR_STEPS = 512  # in the colour table; what pyqtgraph takes for an image of floats
PLOT_COLUMN_WIDTH = 300 + 2 * GUTTER  # fixed, with room for the shadows of its cards: the plots never resize the image
FOLD_BELOW = 1000  # a pane narrower than this folds the plot column away, so that the image keeps its room
IMAGE_HEIGHT = 160  # the least of the image with its axes, in the lowest window
PROFILE_HEIGHT = 76  # the least of a profile plot: all three plots fit beside the image in the first window size
LAST_MOVE_MS = 10  # a mouse move that pyqtgraph dropped is read this long after it, unless another one comes
NO_PROFILE = "hover over the image"
NO_LINE_PROFILE = "hover over the image, or choose Free and drag the line"
FROZEN_ELSEWHERE = f"the frozen LOR is not on this image ({key_name(BACK_KEY)} releases it)"
FROZEN_TITLE = f"TOF profile, frozen ({key_name(BACK_KEY)} releases)"  # one line: the plots keep their height
OVERLAY_ALPHA = 70  # 0-255: the per-TOF-bin curves are faint, behind the profile of the image
# How long the global range is read before other events get a turn: short enough for a window that answers, long
# enough that repainting costs little next to it
GLOBAL_RANGE_TURN = 50  # ms
READOUT_MARGIN = 8  # between the readout and the edges of the image
LEVEL_LOCK_TIP = hint(
    f"Colour levels ({key_name(LOCK_KEY)}): Adaptive recomputes Min/Max for every slice; Locked keeps Min/Max and the "
    "colour bar constant while you change view, axial position, segment, TOF bin, slice mode or "
    "log display. Typing a level or dragging the histogram locks at the new values."
)

_P = ParamSpec("_P")


def readout_text(lines: tuple[tuple[str, str], ...]) -> str:
    """The readout's (label, value) lines as aligned text (the readout uses a monospace font)."""
    width = max((len(label) for label, _ in lines), default=0)
    return "\n".join(f"{label:<{width}}  {value}" for label, value in lines)


def colormap(name: str, reverse: bool = False) -> pg.ColorMap:
    if reverse:
        stops, colours = colormap(name).getStops()
        return pg.ColorMap(1 - stops[::-1], colours[::-1])  # a new one: pyqtgraph shares those of ``get``
    if name != "grey":
        try:
            return pg.colormap.get(name)
        except Exception:  # noqa: BLE001 - fall through to grey
            pass
    # guardlint: ignore[python/no-fixed-colour] a colour map for data, the same in both themes
    return pg.ColorMap([0.0, 1.0], [(0, 0, 0), (255, 255, 255)])


class ProjectionDataPane(QtWidgets.QWidget):
    """Image, colour bar, readout, metrics and profile plots of one ``ProjectionPaneViewModel``."""

    focusFreed = QtCore.Signal()

    def __init__(
        self, vm: ProjectionPaneViewModel, palette: Palette = DARK, parent: QtWidgets.QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ProjectionDataPane")
        self.vm = vm
        self.palette_tokens = palette
        self._geometry_key: tuple[object, ...] | None = None
        self._readout_corner = DEFAULT_CORNER  # where the readout floats over the image
        self._readout_data = vm.data_number  # the data set the corner was chosen for
        self._applying_levels = False
        self._levels_from_histogram = False  # set while a histogram drag is handed to the view model
        self._painted_levels: tuple[float, float] | None = None
        self._painting_free_line = False  # set while the view model's free line is drawn (no echo)
        self._tof_data = vm.data_number  # the data set the TOF plot's y axis was last fitted to
        self._line_extent: tuple[object, ...] | None = None  # what the line plot's x axis was last fitted to
        self._ignore_press = False  # the press about to reach the image closed a flyout
        self._ignore_click = False  # ... so the click it starts is not a freeze or a release
        self._mouse: QtCore.QPointF | None = None  # where the mouse is on the screen (None: not over the image area)
        self._build()
        for view in (self.glw, self.tof_plot, self.line_plot):
            paints_all_of_itself(view)
        self._restyle_plots()
        self.bindings = BindingRegistry(vm)
        self._declare_bindings()
        self.bindings.start()

    # ------------------------------------------------------------------ construction
    def _build(self) -> None:
        col = QtWidgets.QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        header = self._header = QtWidgets.QHBoxLayout()
        header.setSpacing(GAP)
        self.title_label = ui.YieldingLabel("")  # a long title is elided before the chips are
        self.title_label.setObjectName("Title")
        self.chips = ChipRow()
        header.addWidget(self.title_label, 1)
        header.addWidget(self.chips)
        header.setContentsMargins(0, 0, GUTTER, 0)
        col.addLayout(header)

        body = self._body = QtWidgets.QHBoxLayout()
        body.setSpacing(0)  # the plot column brings its own margins
        self._image_area = self._build_image_area()
        body.addWidget(self._image_area, 1)  # the image takes the extra space
        body.addWidget(self._build_plot_column())
        self.scanner_slot = CardSlot(self.scanner_dock, self.plot_splitter)
        self._image_row.addWidget(self.scanner_slot)
        col.addLayout(body, 1)

    def _fit_body(self) -> None:
        """Dock the plot column, or fold it away in a narrow pane."""
        panel = self.plot_panel
        docked = self.minimumSizeHint().width() + panel.width_saved  # what the pane needs with the column docked
        folded = self.width() < max(FOLD_BELOW, docked)
        scanner = self.vm.show_scanner_view
        beside_image = folded and scanner and not self.vm.scanner_note  # a note alone is not worth the room
        self.scanner_slot.setVisible(beside_image)
        panel.set_folded(folded)
        # no plots: the image takes the room
        panel.set_in_use(self.vm.tof_plot_shown or self.vm.show_line_profile or (scanner and not beside_image))
        self._place_scanner()
        own_margin = panel.isVisibleTo(self) and not panel.folded  # the docked column brings its own
        self._body.setContentsMargins(0, 0, 0 if own_margin else GUTTER, 0)
        self._body.setSpacing(GAP if panel.folded else 0)

    def _place_scanner(self) -> None:
        """The scanner view is always on screen: in the plot column or, while that is put away, beside the image."""
        beside_image = not self.scanner_slot.isHidden() and not self.plot_panel.content_shown
        if beside_image == self.scanner_slot.holds_card:
            return
        self._free_focus(self.scanner_dock)
        if beside_image:
            self.scanner_slot.take()
        else:
            self.scanner_slot.give_back()

    def plot_heights(self) -> QtCore.QByteArray | None:
        """How the plot column shares its height, for ``restore_plot_heights``. None: it was never laid out."""
        return self.scanner_slot.heights()

    def restore_plot_heights(self, state: QtCore.QByteArray) -> None:
        self.scanner_slot.restore_heights(state)

    @override
    def minimumSizeHint(self) -> QtCore.QSize:
        """The least size with the plot column folded, or the window could never get narrow enough to fold it."""
        hint = super().minimumSizeHint()
        if self.plot_panel.isVisibleTo(self):
            # not from the present hint: while the column folds, that is still the one of the docked column
            folded = self._image_area.minimumSizeHint().width() + GAP + TAB_WIDTH + GUTTER
            hint.setWidth(max(folded, self._header.minimumSize().width()))
        return hint

    @override
    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        if event.size().width() != event.oldSize().width():
            self._fit_body()

    def _build_image_area(self) -> QtWidgets.QWidget:
        area = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(area)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)
        self.glw = ImageArea()
        self.glw.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)  # no keys of its own, so Tab skips it
        self.glw.setMinimumHeight(IMAGE_HEIGHT)
        # Repaint all of it for every change. Qt otherwise repaints only where an item was last painted, and takes the
        # new place of a moved line for that when the readout over the image repaints first: the old line then stays
        self.glw.setViewportUpdateMode(QtWidgets.QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.plot = self.glw.addPlot(row=0, col=0)
        self.plot.setAspectLocked(False)
        self.plot.invertY(True)  # like imshow: row 0 on top
        # Shown as a fixed image (axes and ticks kept): no wheel/drag zoom or pan, no context menu,
        # no auto-range button. The range is set to the image extent in _draw_image.
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setMenuEnabled(False)
        self.plot.hideButtons()
        self.img = pg.ImageItem(axisOrder="row-major")  # numpy rows -> screen rows, whatever pyqtgraph's default is
        self.plot.addItem(self.img)
        self.hist = pg.HistogramLUTItem()  # the colour bar
        for curve in self.hist.plots:
            curve.setData(antialias=True)
        self.hist.setImageItem(self.img)
        disable_gradient_menu(self.hist)
        drag_axis_with_ctrl_only(self.hist)
        self.hist.vb.setMenuEnabled(False)  # its Invert would turn the numbers upside down, but not the colours
        self.glw.addItem(self.hist, row=0, col=1)
        self.hist.sigLevelChangeFinished.connect(self._on_user_levels)
        self.hist.sigLevelsChanged.connect(self._on_levels_dragged)
        self.hist.sigLookupTableChanged.connect(self._paint_scanner_image)
        self.plot.scene().sigMouseMoved.connect(self._on_mouse_moved)
        # pyqtgraph drops a move that comes within 10 ms of the one before, also the last one before the mouse rests
        self._last_move_timer = QtCore.QTimer(self)
        self._last_move_timer.setSingleShot(True)
        self._last_move_timer.setInterval(LAST_MOVE_MS)
        self._last_move_timer.timeout.connect(self._read_under_mouse)
        self.glw.moved.connect(self._on_mouse_at)
        self.glw.left.connect(self._on_mouse_left)
        self.plot.scene().sigMouseClicked.connect(self._on_mouse_clicked)
        # the frozen LOR (a click) and the free line of the line profile, drawn on the image
        self.freeze_marker = pg.ScatterPlotItem(symbol="+", size=27, antialias=True)
        self.freeze_marker.setZValue(10)
        self.plot.addItem(self.freeze_marker)
        self.free_roi = HaloLineROI([(0.0, 0.0), (1.0, 1.0)], movable=True, rotatable=False, resizable=False)
        self.free_roi.setZValue(11)
        self.free_roi.setVisible(False)
        self.free_roi.sigRegionChangeFinished.connect(self._on_free_line_moved)
        self.plot.addItem(self.free_roi)
        # the row or column the line profile reads, drawn on the image; it follows the cursor (or the frozen LOR)
        self.line_path = pg.PlotDataItem(antialias=True)
        self.line_path.setZValue(9)
        self.line_path.setVisible(False)
        self.plot.addItem(self.line_path)
        # the value under the cursor floats over a corner of the image, out of the cursor's way
        self.readout = QtWidgets.QLabel("", self.glw)
        self.readout.setObjectName("PixelReadout")
        self.readout.setAccessibleName("Value under the cursor")
        self.readout.setAttribute(
            QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents
        )  # the image still gets the mouse
        self.readout.setVisible(False)
        self.plot.vb.installEventFilter(self)  # the readout follows the size of the image
        self.glw.pressed.connect(self._on_image_pressed)
        self._image_row = QtWidgets.QHBoxLayout()  # with a place for the scanner view while the plot column is folded
        self._image_row.setSpacing(0)
        self._image_row.addWidget(self.glw, 1)  # on the sheet itself, not in a box: the largest thing on the screen
        col.addLayout(self._image_row, 1)
        col.addWidget(self._build_level_panel())
        self.metrics = MetricGrid(columns=6, longest=LONGEST_METRICS)
        col.addWidget(self.metrics)
        return area

    def _build_level_panel(self) -> QtWidgets.QWidget:
        """The colour level controls, in one row under the image: beside it they took a column that was mostly empty."""
        self.level_panel = QtWidgets.QFrame()
        self.level_panel.setObjectName("LevelPanel")
        self.level_panel.setAccessibleName("Colour levels")
        row = QtWidgets.QHBoxLayout(self.level_panel)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.level_edits: dict[str, NumberEdit] = {}
        for key, label in (("low", "Min level"), ("high", "Max level")):
            edit = NumberEdit()  # any magnitude, e.g. 1e-8; commits on Enter/focus-out
            edit.setAccessibleName(label)
            edit.setToolTip(hint(f"{label}: type a value and press Enter to lock the colour levels there"))
            edit.textCommitted.connect(self._level_bound_slot(key))
            self.level_edits[key] = edit
        self.level_control = ui.SegmentedControl(LEVEL_MODE_OPTIONS)  # Adaptive | Locked
        self.level_control.setAccessibleName("Colour levels: adaptive or locked")
        self.level_control.setToolTip(LEVEL_LOCK_TIP)
        self.level_control.choiceChanged.connect(self._on_level_mode)
        self.global_button = QtWidgets.QPushButton()  # its text: _paint_global_button
        self.global_button.setMinimumWidth(126)  # the same while it says Cancel (100%)
        self.global_button.clicked.connect(lambda _=False: self._on_global_button())
        self._press_cancels = False  # see global_button_pressed
        # let go: the press counts for its own click only, which comes first
        self.global_button.released.connect(lambda: ui.soon(self, self._forget_press))
        self._global_range_timer = QtCore.QTimer(self)  # at 0 ms: whenever no other event is waiting
        self._global_range_timer.timeout.connect(self._advance_global_range)
        self.level_captions = {"high": QtWidgets.QLabel("Max"), "low": QtWidgets.QLabel("Min")}
        for caption in self.level_captions.values():
            caption.setObjectName("Muted")
        self.level_unit = ui.YieldingLabel("")  # gives way in a narrow window instead of widening it
        self.level_unit.setObjectName("Muted")
        self.level_unit.setMinimumWidth(1)
        row.addWidget(self.level_control)
        for key, edit in self.level_edits.items():
            row.addWidget(self.level_captions[key])
            row.addWidget(edit)
        row.addWidget(self.global_button)
        row.addWidget(self.level_unit, 1)
        return self.level_panel

    def _build_plot_column(self) -> QtWidgets.QWidget:
        """The scanner view and the profile plots, in a vertical splitter so each can be resized. The width is fixed:
        new titles, tick labels or plots never widen it and shrink the image."""
        self.plot_splitter = PlotSplitter(QtCore.Qt.Orientation.Vertical)
        self.plot_splitter.setHandleWidth(GAP)
        self.plot_splitter.setContentsMargins(GUTTER, 4, GUTTER, GUTTER)  # the scroll area clips the shadows
        self.plot_splitter.setChildrenCollapsible(False)
        self.plot_splitter.addWidget(self._build_scanner_dock())
        self.plot_splitter.addWidget(self._build_tof_dock())
        self.plot_splitter.addWidget(self._build_line_dock())
        for i, (card, share) in enumerate(((self.scanner_dock, 3), (self.tof_dock, 1), (self.line_dock, 1))):
            self.plot_splitter.shadows.add(card)
            self.plot_splitter.setStretchFactor(i, share)
        # the width is set on a plain widget around the splitter: a QSplitter resets its maximum size when shown
        self.plot_column = QtWidgets.QFrame()
        self.plot_column.setObjectName("PlotColumn")
        self.plot_column.setFixedWidth(PLOT_COLUMN_WIDTH)
        holder = QtWidgets.QVBoxLayout(self.plot_column)
        holder.setContentsMargins(0, 0, 0, 0)
        scroll = QtWidgets.QScrollArea()  # in a short window the plots scroll; the window need not grow
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        scroll.setWidget(self.plot_splitter)
        for see_through in (scroll.viewport(), self.plot_splitter):  # the sheet shows between the cards
            see_through.setAutoFillBackground(False)
        holder.addWidget(scroll)
        self.plot_panel = FoldingPanel(self.plot_column, "Profiles")
        self.plot_panel.focusFreed.connect(self.focusFreed)
        self.plot_panel.openChanged.connect(self._on_plots_popped)
        self.plot_panel.contentShown.connect(self._on_plots_shown)
        return self.plot_panel

    @staticmethod
    def _caption(text: str) -> QtWidgets.QLabel:
        # long texts go in wrapping labels, not plot titles: a long pyqtgraph title sets a minimum width
        # for the whole plot, which then overflows a narrow plot column
        label = QtWidgets.QLabel(text)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        return label

    def _build_scanner_dock(self) -> QtWidgets.QWidget:
        self.scanner_dock = PlotCard(SCANNER_TITLE)
        self.scanner_view = ScannerView(self.palette_tokens)
        self.scanner_note = self._caption("")  # instead of the view: why there is none
        self.scanner_note.setVisible(False)
        self.scanner_dock.body.addWidget(self.scanner_view, 1)
        self.scanner_presets = QtWidgets.QWidget()
        presets = QtWidgets.QHBoxLayout(self.scanner_presets)
        presets.setContentsMargins(0, 0, 0, 0)
        presets.setSpacing(6)
        self.preset_buttons: dict[str, ui.CompactButton] = {}
        for label, tip, choose in (
            ("Along the axis", "Look along the scanner's axis, from the bed", lambda: ALONG_AXIS),
            ("Side", "Look at the scanner from the side", lambda: SIDE),
            (
                "Seen from the face",
                (
                    "Look along the lines of response of the viewgram on screen, or of the frozen LOR: a "
                    "viewgram is seen face on. The camera does not follow later views"
                ),
                self._facing_current_view,
            ),
        ):
            button = ui.CompactButton(label.split()[-1].capitalize())  # one word: also beside the image they fit
            button.setAccessibleName(label)
            button.setProperty("compact", "true")  # the stylesheet's usual padding would cut off the labels
            button.setToolTip(hint(tip))
            button.clicked.connect(self._preset_slot(choose))
            self.preset_buttons[label] = button
            presets.addWidget(button)
        presets.addStretch(1)
        self.scanner_dock.body.addWidget(self.scanner_presets)
        self.scanner_dock.body.addWidget(self.scanner_note)
        return self.scanner_dock

    def _facing_current_view(self) -> Camera:
        angle = self.vm.view_angle
        return self.scanner_view.camera if angle is None else facing_view(angle)

    def _preset_slot(self, choose: Callable[[], Camera]) -> Callable[[], None]:
        """Turn the camera to an angle and keep the zoom."""
        return lambda: self.scanner_view.set_camera(replace(choose(), zoom=self.scanner_view.camera.zoom))

    def _build_tof_dock(self) -> QtWidgets.QWidget:
        self.tof_dock = PlotCard("TOF profile of the LOR under the cursor")
        # x (TOF bin) is fixed to the data set's bins; Ctrl + wheel, drag, double-click and "A" act on y (counts)
        self.tof_view = TofViewBox()
        self.tof_plot = ProfilePlot(viewBox=self.tof_view)
        self.tof_plot.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)  # like the image
        self.tof_plot.getPlotItem().setMenuEnabled(False)  # its x-axis entries would move the TOF bins out of view
        self.tof_plot.setLabel("bottom", "TOF bin")
        self.tof_plot.setLabel("left", "counts")
        self.tof_plot.setMinimumHeight(PROFILE_HEIGHT)
        self.tof_title = self._caption(NO_PROFILE)
        self.tof_context = self._caption("")  # while TOF is collapsed: the plot is context
        self.tof_context.setVisible(False)
        self.tof_curve = self.tof_plot.plot([], [], antialias=True, symbol="o", symbolSize=7)
        draw_in_segments(self.tof_curve)
        self.tof_marker_line = pg.InfiniteLine(angle=90, movable=False)
        self.tof_plot.addItem(self.tof_marker_line)
        self.tof_reference_line = pg.InfiniteLine(angle=0, movable=False)  # the Sum/Mean/Max the image shows
        self.tof_reference_line.setVisible(False)
        self._reference_fits = True  # whether the y-axis makes room for the reference line
        self.tof_plot.addItem(self.tof_reference_line)
        self.tof_dock.body.addWidget(self.tof_title)
        self.tof_dock.body.addWidget(self.tof_context)
        self.tof_dock.body.addWidget(self.tof_plot, 1)
        return self.tof_dock

    def _build_line_dock(self) -> QtWidgets.QWidget:
        self.line_dock = PlotCard("Line profile")
        header = QtWidgets.QHBoxLayout()
        self.line_mode_control = ui.SegmentedControl(LINE_MODE_OPTIONS)
        self.line_mode_control.setAccessibleName(
            "Line profile: along the row or column through the cursor, or along a free line"
        )
        self.line_mode_control.choiceChanged.connect(self._on_line_mode)
        self.overlay_switch = ui.Switch("per TOF bin")
        self.overlay_switch.setToolTip(
            hint(
                "Also draw one faint curve per TOF bin along the same line.\n"
                "On very large data they are left out while the slices play."
            )
        )
        self.overlay_switch.toggled.connect(self._on_overlay_toggled)
        header.addWidget(self.line_mode_control)
        header.addStretch(1)
        self.line_dock.add_beside_title(self.overlay_switch)  # beside the mode it would not fit with a wide font
        self.line_dock.body.addLayout(header)
        self.line_title = self._caption(NO_LINE_PROFILE)
        self.line_dock.body.addWidget(self.line_title)
        self.line_plot = ProfilePlot()
        self.line_plot.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)  # like the image
        self.line_plot.getPlotItem().setMenuEnabled(False)
        self.line_plot.setLabel("left", "value")
        self.line_plot.setMinimumHeight(PROFILE_HEIGHT)
        self.line_curve = self.line_plot.plot([], [], antialias=True, connect="finite")
        self.line_curve.setZValue(5)  # above the per-TOF-bin curves
        draw_in_segments(self.line_curve)
        self.overlay_curves: list[pg.PlotDataItem] = []
        self.line_dock.body.addWidget(self.line_plot, 1)
        return self.line_dock

    # ------------------------------------------------------------------ theming
    def set_palette(self, palette: Palette) -> None:
        self.palette_tokens = palette
        self._restyle_plots()

    def _restyle_plots(self) -> None:
        p = self.palette_tokens
        style_graphics_widget(self.glw, p)
        style_plot(self.plot, p)
        style_histogram(self.hist, p)
        style_plot(self.tof_plot.getPlotItem(), p)
        self.tof_plot.setBackground(p.surface)
        self.tof_curve.setPen(curve_pen(p.curve))
        self.tof_curve.setSymbolBrush(p.curve)
        self.tof_curve.setSymbolPen(p.curve)
        self.tof_marker_line.setPen(pg.mkPen(p.marker, width=2))
        self.tof_reference_line.setPen(pg.mkPen(p.marker, width=2, style=QtCore.Qt.PenStyle.DashLine))
        style_plot(self.line_plot.getPlotItem(), p)
        self.line_plot.setBackground(p.surface)
        self.line_curve.setPen(curve_pen(p.curve))
        for curve in self.overlay_curves:
            curve.setPen(self._overlay_pen())
        self.scanner_view.set_palette(p)
        self._style_freeze_marker()
        self.line_path.setPen(pg.mkPen(p.marker, width=1.5, style=QtCore.Qt.PenStyle.DashLine))
        self.line_path.setShadowPen(pg.mkPen(p.halo, width=3.5))
        style_line_roi(self.free_roi, p)
        fit_graphics_width(self.glw)  # the axes may have changed

    # ------------------------------------------------------------------ user input -> commands
    def _run(self, command: Callable[_P, object], *args: _P.args, **kwargs: _P.kwargs) -> None:
        with ui.wait_cursor():
            command(*args, **kwargs)

    def _advance_global_range(self) -> None:
        turn = QtCore.QDeadlineTimer(GLOBAL_RANGE_TURN)
        self.vm.advance_global_range(lambda: not turn.hasExpired())

    def global_button_pressed(self) -> None:
        """The mouse press about to reach the *Global range* button. If the button says Cancel now, its click must
        not start another read, also if this one ends before: at its end, or by a typed level that the press takes."""
        self._press_cancels = self.vm.global_range_progress is not None

    def _forget_press(self) -> None:
        self._press_cancels = False

    def _on_global_button(self) -> None:
        cancels, self._press_cancels = self._press_cancels, False
        if cancels:
            self.vm.cancel_global_range()
        else:
            self.vm.toggle_global_range()

    def _on_level_mode(self, mode: LevelMode) -> None:
        self._run(self.vm.set_level_mode, mode)

    def _level_bound_slot(self, key: str) -> Callable[[str], None]:
        """A slot for one level box: ``key`` is ``low`` or ``high``."""
        return lambda text: self._run(self.vm.set_level_text, key, text)

    def _on_levels_dragged(self) -> None:
        """The image follows a level while it is dragged, so its copy in the 3D view does too."""
        if not self._applying_levels:
            lo, hi = self.hist.getLevels()
            if lo < hi:
                self._colour_scanner_image((lo, hi))

    def _on_user_levels(self) -> None:
        if not self._applying_levels:
            lo, hi = self.hist.getLevels()
            self._levels_from_histogram = True
            try:
                self.vm.set_manual_levels(lo, hi)
            finally:
                self._levels_from_histogram = False

    def _on_line_mode(self, mode: LineMode) -> None:
        self._run(self.vm.set_line_mode, mode)

    def _on_overlay_toggled(self, on: bool) -> None:
        self._run(self.vm.set_show_tof_overlay, on)

    def _overlay_pen(self) -> QtGui.QPen:
        colour = QtGui.QColor(self.palette_tokens.curve)
        colour.setAlpha(OVERLAY_ALPHA)
        return pg.mkPen(colour, width=1)

    def _on_free_line_moved(self) -> None:
        if self._painting_free_line:
            return
        (x0, y0), (x1, y1) = (
            (q.x(), q.y()) for q in (self.free_roi.mapToParent(handle.pos()) for handle in self.free_roi.getHandles())
        )
        self.vm.set_free_line(x0, y0, x1, y1)

    def ignore_press_on(self, widget: QtCore.QObject) -> None:
        """The mouse press about to reach ``widget`` closed a flyout. On the image, the click it starts
        must not freeze or release the profiles too."""
        if widget is self.glw or (isinstance(widget, QtWidgets.QWidget) and self.glw.isAncestorOf(widget)):
            self._ignore_press = True

    def _on_image_pressed(self) -> None:
        self._ignore_click, self._ignore_press = self._ignore_press, False

    @contextlib.contextmanager
    def guides_hidden(self) -> Generator[None, None, None]:
        """While the image is exported: hide what is drawn over it (profile line, free line, frozen LOR) and show the
        slice's name above it, which on the screen is in the chips."""
        guides = [item for item in (self.line_path, self.free_roi, self.freeze_marker) if item.isVisible()]
        for item in guides:
            item.setVisible(False)
        if (im := self.vm.image) is not None:
            show_title(self.plot, im.title)
        try:
            yield
        finally:
            hide_title(self.plot)
            for item in guides:
                item.setVisible(True)

    def _on_mouse_clicked(self, event: pg.MouseClickEvent) -> None:
        """A left click on the image freezes the profiles there, or releases them; a double click on the histogram
        or its numbers takes back a zoom there."""
        if event.button() != QtCore.Qt.MouseButton.LeftButton:
            return
        scene_pos = event.scenePos()
        if event.double():
            if any(item.sceneBoundingRect().contains(scene_pos) for item in (self.hist.vb, self.hist.axis)):
                self._fit_level_axis()
            return
        if self._ignore_click:
            return
        vb = self.plot.vb
        # asked of the shapes: the scene's own items() finds the line anywhere in its bounding box
        on_free_line = self.free_roi.isVisible() and any(
            item.shape().contains(item.mapFromScene(scene_pos)) for item in (self.free_roi, *self.free_roi.getHandles())
        )
        if vb.sceneBoundingRect().contains(scene_pos) and not on_free_line:
            p = vb.mapSceneToView(scene_pos)
            self.vm.click_at(p.x(), p.y())

    def _on_mouse_at(self, screen_pos: QtCore.QPointF) -> None:
        self._mouse = QtCore.QPointF(screen_pos)
        self._last_move_timer.start()  # _on_mouse_moved, next, stops it if pyqtgraph lets this move through

    def _on_mouse_left(self) -> None:
        self._mouse = None
        self._last_move_timer.stop()
        self.vm.hover_leave()

    def _read_under_mouse(self) -> None:
        """Read the bin under a mouse that rests, when no move announces it."""
        if self._mouse is not None:
            self._on_mouse_moved(self.glw.mapToScene(self.glw.mapFromGlobal(self._mouse).toPoint()))

    def _on_mouse_moved(self, scene_pos: QtCore.QPointF) -> None:
        self._last_move_timer.stop()
        vb = self.plot.vb
        if vb.sceneBoundingRect().contains(scene_pos):
            p = vb.mapSceneToView(scene_pos)
            self.vm.hover_at(p.x(), p.y())
            self._avoid_cursor(p.x(), p.y())
        else:
            self.vm.hover_leave()

    # ------------------------------------------------------------------ view-model -> widgets
    def _declare_bindings(self) -> None:
        b = self.bindings.bind
        b(("title", "title_path"), lambda: self.title_label.set_text_and_details(self.vm.title, self.vm.title_path))
        b("scanner_title", lambda: self.scanner_dock.set_title(self.vm.scanner_title))
        b(("scanner_note", "show_scanner_view"), self._paint_scanner_available)
        b("scanner_boxes", lambda: self.scanner_view.set_scanner(self.vm.scanner_boxes))
        b("scanner_scene", lambda: self.scanner_view.set_scene(self.vm.scanner_scene))
        b(("scanner_scene", "scanner_note", "slice_mode", "frozen_at"), self._paint_face_view)
        b(("tof_available", "collapse_tof", "show_tof_profile"), self._paint_tof_available)
        b(("colormap", "reverse_colours"), self._paint_colormap)
        b("image", self._draw_image)
        b(("levels", "level_mode"), self._paint_levels)  # after the image, as before
        b("level_mode", lambda: self.level_control.set_choice(self.vm.level_mode))
        b(("levels", "level_mode"), self._paint_level_edits)  # a failed read announces the mode: drop the typed value
        b("global_range_progress", self._paint_global_button)
        b("log_display", self._paint_level_captions)
        b("readout", self._paint_readout)
        b(
            "pixel_text", lambda: self.readout.setAccessibleDescription(self.vm.pixel_text)
        )  # one line for screen readers
        b("tof_range", self._paint_tof_range)
        b("tof_profile", self._paint_tof_profile)
        b(
            ("show_line_profile", "tof_available", "collapse_tof", "show_tof_profile", "show_scanner_view"),
            self._paint_line_available,
        )
        b("line_mode", lambda: self.line_mode_control.set_choice(self.vm.line_mode))
        b("line_axis_names", self._paint_line_axis_names)
        b("show_tof_overlay", lambda: self.overlay_switch.show_checked(self.vm.show_tof_overlay))
        b(("free_line", "show_line_profile"), self._paint_free_line)
        b(("line_profile", "frozen_at"), self._paint_line_profile)
        b(("line_profile", "show_line_profile", "line_mode"), self._paint_line_path)
        b("frozen_at", self._paint_frozen)
        b("frozen_elsewhere", self._style_freeze_marker)
        b("tof_marker", self._paint_tof_marker)
        b("metrics", lambda: self.metrics.set_metrics(self.vm.metrics))
        b("context", lambda: self.chips.set_chips(self.vm.context))
        # last: after an error in one binding the later ones do not run, and the slice does not need this picture
        b(("image", "levels", "slice_mode", "show_scanner_view", "scanner_note"), self._paint_scanner_image)

    def _paint_level_edits(self) -> None:
        levels = self.vm.levels
        if levels is None:
            return
        for key, value in zip(("low", "high"), levels, strict=True):
            self.level_edits[key].set_value(value)

    def _paint_global_button(self) -> None:
        """While the global range is read, a piece at a time by the timer, the button shows how far it is and cancels."""
        percent = self.vm.global_range_percent
        if percent is None:
            self._global_range_timer.stop()
            self.global_button.setText("Global range")
            self.global_button.setAccessibleName("Lock colour levels to the global range of the data set")
            self.global_button.setToolTip(
                hint(
                    "Lock Min/Max at the range of the whole data set in the current TOF mode (reads every segment once)."
                )
            )
            return
        self.global_button.setText(f"Cancel ({percent}%)")
        if not self._global_range_timer.isActive():
            self.global_button.setAccessibleName("Cancel reading the global range")
            self.global_button.setToolTip(hint("Reading the whole data set. Click to stop and keep the colour levels."))
            self._global_range_timer.start(0)

    def _paint_level_captions(self) -> None:
        self.level_unit.set_text_and_details("in log(1 + x)" if self.vm.log_display else "", "")
        for key, name in (("high", "Max"), ("low", "Min")):
            caption = level_caption(name, self.vm.log_display)
            self.level_edits[key].setAccessibleDescription(caption)  # for screen readers

    def _paint_readout(self) -> None:
        lines = self.vm.readout
        self.readout.setText(readout_text(lines))
        self.readout.setVisible(bool(lines))
        if lines:
            self.readout.adjustSize()
            self._place_readout()

    def _avoid_cursor(self, x: float, y: float) -> None:
        """Move the readout out of the way of the cursor at axis coordinates ``(x, y)``. A new data set starts
        in the default corner again."""
        image = self.vm.image
        if image is None:
            return
        same_data = self._readout_data == self.vm.data_number
        self._readout_data = self.vm.data_number
        self._readout_corner = readout_corner(
            self._readout_corner if same_data else DEFAULT_CORNER,
            *image.part_at(x, y),
            near_for(self._readout_share()),  # the smaller the image, the earlier the readout moves
        )
        self._place_readout()

    def _readout_share(self) -> tuple[float, float]:
        """The part of the image the readout covers, with its margin: (width, height) as fractions."""
        box, size = self.plot.vb.sceneBoundingRect(), self.readout.sizeHint()
        return (
            (size.width() + 2 * READOUT_MARGIN + self._covered_by_plots()) / max(box.width(), 1.0),
            (size.height() + 2 * READOUT_MARGIN) / max(box.height(), 1.0),
        )

    def _on_plots_shown(self) -> None:
        self._place_scanner()
        self._paint_free_line()
        self._paint_line_path()

    def _on_plots_popped(self, _open: bool) -> None:
        self._place_readout()

    def _covered_by_plots(self) -> int:
        """How much of the image's right side lies under the popped-out profile plots (px)."""
        if not self.plot_panel.popped_out:
            return 0
        image_right = self.glw.mapFromScene(self.plot.vb.sceneBoundingRect()).boundingRect().right()
        plots_left = self.glw.mapFromGlobal(self.plot_column.mapToGlobal(QtCore.QPoint(0, 0))).x()
        return max(0, image_right - plots_left)

    def _place_readout(self) -> None:
        """Put the readout in its corner of the image (the plot's view box, inside the axes)."""
        box = self.glw.mapFromScene(self.plot.vb.sceneBoundingRect()).boundingRect()
        corner = self._readout_corner
        size = self.readout.sizeHint()
        right = box.right() - self._covered_by_plots()  # beside the popped-out plots, not under them
        x = right - size.width() - READOUT_MARGIN if corner.right else box.left() + READOUT_MARGIN
        y = box.bottom() - size.height() - READOUT_MARGIN if corner.bottom else box.top() + READOUT_MARGIN
        self.readout.setGeometry(max(0, x), max(0, y), size.width(), size.height())

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        # the plot area, not the widget: wider tick labels take room from it without a resize of the widget
        if watched is self.plot.vb and event.type() == QtCore.QEvent.Type.GraphicsSceneResize:
            ui.soon(self, self._on_image_resized)  # once the layout has settled
        return False

    def _paint_scanner_available(self) -> None:
        note = self.vm.scanner_note
        if not self.vm.show_scanner_view:
            self._free_focus(self.scanner_dock)
        elif note:
            self._free_focus(self.scanner_view, self.scanner_presets)
        self.scanner_dock.setVisible(self.vm.show_scanner_view)
        self.scanner_view.setVisible(not note)
        self.scanner_presets.setVisible(not note)
        self.scanner_note.setText(note)
        self.scanner_note.setVisible(bool(note))
        self.scanner_dock.set_height_kept(bool(note))  # a one-line note leaves the rest to the plots
        self._fit_body()

    def _free_focus(self, *going: QtWidgets.QWidget) -> None:
        """Before ``going`` are hidden or disabled: Qt would hand their focus to the next widget, a button
        that then gets the keys meant for the slice."""
        focused = QtWidgets.QApplication.focusWidget()
        if focused is not None and any(w is focused or w.isAncestorOf(focused) for w in going):
            self.focusFreed.emit()

    def _paint_face_view(self) -> None:
        button, on = self.preset_buttons["Seen from the face"], self.vm.view_angle is not None
        if not on:
            self._free_focus(button)
        button.setEnabled(on)

    def _paint_scanner_image(self) -> None:
        """The viewgram, coloured like the image, for the panel in the 3D view."""
        self._colour_scanner_image(self.vm.levels)

    def _colour_scanner_image(self, levels: tuple[float, float] | None) -> None:
        im = self.vm.scanner_image
        if im is None or levels is None:
            self.scanner_view.set_image(None)
        else:
            # the colour bar's own table, which the image uses too
            self.scanner_view.set_image(colour_image(im.data, levels, self.hist.getLookupTable(n=COLOUR_STEPS)))

    def _on_image_resized(self) -> None:
        self._read_under_mouse()  # another bin may have come under a mouse at rest
        self._place_readout()

    def _paint_colormap(self) -> None:
        self.hist.gradient.setColorMap(colormap(self.vm.colormap, self.vm.reverse_colours))
        self.hist.gradient.showTicks(False)  # a handle per colour (256 for viridis) is only a hatched stripe

    def _paint_tof_available(self) -> None:
        if not self.vm.tof_plot_shown:
            self._free_focus(self.tof_dock)
        self.tof_dock.setVisible(self.vm.tof_plot_shown)

    def _paint_line_available(self) -> None:
        self.line_dock.setVisible(self.vm.show_line_profile)
        if not self.vm.tof_shown:
            self._free_focus(self.overlay_switch)
        self.overlay_switch.setVisible(self.vm.tof_shown)
        self._fit_body()

    def _paint_line_axis_names(self) -> None:
        row, column = self.vm.line_axis_names
        for mode, tip in (
            (LineMode.ROW, row),
            (LineMode.COLUMN, column),
            (LineMode.FREE, "along a line you drag on the image"),
        ):
            self.line_mode_control.set_choice_tooltip(mode, tip.capitalize())

    def _line_plot_shown(self) -> bool:  # without the plot its line on the image means nothing
        return self.vm.show_line_profile and self.plot_panel.content_shown

    def _paint_free_line(self) -> None:
        line = self.vm.free_line
        self.free_roi.setVisible(line is not None and self._line_plot_shown())
        if line is None:
            return
        x0, y0, x1, y1 = line
        self._painting_free_line = True
        try:
            for handle, (x, y) in zip(self.free_roi.getHandles(), ((x0, y0), (x1, y1)), strict=True):
                self.free_roi.movePoint(handle, QtCore.QPointF(x, y), finish=False)  # view coordinates
        finally:
            self._painting_free_line = False

    def _paint_line_profile(self) -> None:
        prof = self.vm.line_profile
        if prof is None:
            self.line_curve.setData([], [])
            self._set_overlay(())
            self.line_title.setText(FROZEN_ELSEWHERE if self.vm.frozen_off_image else NO_LINE_PROFILE)
            return
        extent = (self.vm.data_number, prof.x_label, prof.x[0], prof.x[-1])
        if extent != self._line_extent:  # other data, axis or length: a zoom made for the old one would hide the curve
            self._line_extent = extent
            self.line_plot.getPlotItem().vb.enableAutoRange()
        self.line_curve.setData(list(prof.x), list(prof.y))
        self._set_overlay(tuple((prof.x, y) for y in prof.overlay))
        self.line_plot.setLabel("bottom", prof.x_label)
        self.line_title.setText(prof.title)

    def _paint_line_path(self) -> None:
        """The line the profile reads, on the image. The free line has its own handles (``free_roi``)."""
        prof = self.vm.line_profile
        path = prof.path if prof is not None else None
        shown = path is not None and self._line_plot_shown() and self.vm.line_mode is not LineMode.FREE
        self.line_path.setVisible(shown)
        if path is not None and shown:
            x0, y0, x1, y1 = path
            self.line_path.setData([x0, x1], [y0, y1])
        else:
            self.line_path.setData([], [])

    def _set_overlay(self, curves: tuple[tuple[tuple[float, ...], tuple[float, ...]], ...]) -> None:
        while len(self.overlay_curves) > len(curves):
            self.line_plot.removeItem(self.overlay_curves.pop())
        while len(self.overlay_curves) < len(curves):
            curve = self.line_plot.plot([], [], antialias=True, connect="finite", pen=self._overlay_pen())
            self.overlay_curves.append(curve)
        for curve, (x, y) in zip(self.overlay_curves, curves, strict=True):
            curve.setData(list(x), list(y))

    def _style_freeze_marker(self) -> None:
        """The cross is filled on the slice of the frozen LOR, and only an outline on another one (around the halo's
        colour, or it would be hard to see on a dark image in the light theme)."""
        p = self.palette_tokens
        fill, edge = (p.halo, p.marker) if self.vm.frozen_elsewhere else (p.marker, p.halo)
        self.freeze_marker.setBrush(pg.mkBrush(fill))
        self.freeze_marker.setPen(pg.mkPen(edge, width=2))

    def _paint_frozen(self) -> None:
        at = self.vm.frozen_at
        self.freeze_marker.setData([] if at is None else [at[0]], [] if at is None else [at[1]])
        self.tof_dock.set_title(FROZEN_TITLE if at is not None else "TOF profile of the LOR under the cursor")

    def _paint_levels(self) -> None:
        """Levels into the colour bar. While locked its axis is pinned too, so it stays exactly the same
        from slice to slice; adaptive, it follows the data.

        A lock made from what is on screen (the toggle, L, a drag in the histogram) keeps the axis where
        it is, so the colour bar does not jump under the mouse; new values from elsewhere (typed, global
        range, log display) fit the axis to the lock."""
        levels = self.vm.levels
        if levels is None:
            return
        self._applying_levels = True
        try:
            self.hist.setLevels(*levels)
            if self.vm.level_mode is LevelMode.LOCKED:
                if self._levels_from_histogram or levels == self._painted_levels:
                    self.hist.vb.updateAutoRange()  # settle a pending adaptive range before reading it
                    lo, hi = self.hist.getHistogramRange()
                    # guardlint: ignore[python/no-data-maths-in-view] the room on this widget's own axis
                    self.hist.setHistogramRange(min(lo, levels[0]), max(hi, levels[1]), padding=0)
                else:
                    self.hist.setHistogramRange(*levels)
            else:
                self.hist.autoHistogramRange()
                # now, not when pyqtgraph gets to it in the middle of the next paint: the new range would ask for
                # a second paint of the colour bar right after the first
                self.hist.vb.prepareForPaint()
        finally:
            self._applying_levels = False
        self._painted_levels = levels

    def _fit_level_axis(self) -> None:
        """Fit the colour bar's axis: to the lock, or to the data of the slice."""
        levels = self.vm.levels
        if levels is not None and self.vm.level_mode is LevelMode.LOCKED:
            self.hist.setHistogramRange(*levels)
        else:
            self.hist.autoHistogramRange()

    def _paint_tof_range(self) -> None:
        r = self.vm.tof_range
        if r is not None:  # non-TOF data hides the plot
            self.tof_view.set_tof_range(*r)

    def _paint_tof_profile(self) -> None:
        prof = self.vm.tof_profile
        if self._tof_data != self.vm.data_number:  # a zoom made for the old counts would hide the new curve
            self._tof_data = self.vm.data_number
            self.tof_view.enableAutoRange()
        if prof is None:
            self.tof_curve.setData([], [])
            self.tof_title.setText(NO_PROFILE)
            self.tof_view.set_floor(None)
        else:
            self.tof_view.set_floor(prof.floor)
            self.tof_curve.setData(list(prof.x), list(prof.y))
            self.tof_title.setText(prof.title)
        context = prof.context if prof is not None else ""
        self.tof_context.setText(context)
        self.tof_context.setVisible(bool(context))
        reference = prof.reference if prof is not None else None
        if prof is not None and reference is not None:
            fits = prof.reference_fits
            if fits != self._reference_fits:
                self._reference_fits = fits
                self.tof_plot.removeItem(self.tof_reference_line)
                self.tof_plot.addItem(self.tof_reference_line, ignoreBounds=not fits)
            self.tof_reference_line.setValue(reference)
        self.tof_reference_line.setVisible(reference is not None)

    def _paint_tof_marker(self) -> None:
        marker = self.vm.tof_marker
        self.tof_marker_line.setVisible(marker is not None)
        if marker is not None:
            self.tof_marker_line.setValue(marker)

    def _draw_image(self) -> None:
        if (im := self.vm.image) is None:
            return
        self.img.setImage(np.ascontiguousarray(im.data), autoLevels=False)
        key = (im.data.shape, im.row_label, im.col_label, im.x0, im.y0, im.width, im.height)
        if key != self._geometry_key:
            # only then: each of these makes pyqtgraph lay out and draw the axes again, also for the values they have
            self._geometry_key = key
            self.img.setRect(QtCore.QRectF(im.x0, im.y0, im.width, im.height))
            self.plot.setLabel("bottom", im.col_label)
            self.plot.setLabel("left", im.row_label)
            fit_graphics_width(self.glw)  # the axes may have changed
            self.plot.setRange(xRange=(im.x0, im.x1), yRange=(im.y0, im.y1), padding=0)
