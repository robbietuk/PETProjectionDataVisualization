# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: the main window, bound to a ``ViewerViewModel``.

The window only arranges things: the icon rail with its flyouts on the left, the projection data
pane (``ProjectionDataPane``: image, colour bar, readout, profile plots) in the middle, and the slice
toolbar under it. The flyouts and the toolbar drive the pane's view model (``vm.pane``).

With a ``QSettings`` (the application passes one; tests and scripts usually do not) the window remembers,
from one session to the next, its size, the heights of the profile plots, the theme, the recent files and the pane's
display, profile and animation choices (``ViewerViewModel.settings``). They are saved when it closes.

Rules of this file: widgets send user input to view-model commands, and redraw from view-model
properties when told they changed (declaratively, through a ``BindingRegistry``). No selection
logic, no data access, no formatting; colours come from the active ``Palette``.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from typing import NamedTuple, ParamSpec, TypeVar, cast

from PySide6 import QtCore, QtGui, QtWidgets

from ..viewmodel import (
    COLORMAP_OPTIONS,
    MAX_FPS,
    MIN_FPS,
    OPENED_FILE_TYPES,
    PATH_PLACEHOLDER,
    PLAY_MODE_OPTIONS,
    SLICE_MODE_OPTIONS,
    TOF_MODE_OPTIONS,
    TOOLBAR_DIMENSIONS,
    BindingRegistry,
    ViewerViewModel,
)
from . import components as ui
from ._compat import override
from .application_filter import install_application_filter
from .elevation import ShadowedWidget
from .focused_widget import uses_key
from .keys import BACK_KEY, COLLAPSE_TOF_KEY, LOCK_KEY, PLAY_KEY, KeyRow, key_name, key_table, keys_text
from .label_text import as_plain_text, breakable, hint, with_wrapped_items
from .load_message_dialog import LoadMessageDialog
from .number_edit import NumberEdit
from .pane import ProjectionDataPane
from .picture import encoded
from .press_watcher import PressWatcher
from .rail import IconRail
from .scanner_view import KEY_HELP as SCANNER_KEY_HELP
from .settings_dialog import SettingsDialog
from .start_page import StartPage
from .stir_setup_dialog import StirSetupDialog
from .styling import apply_theme
from .theme import DARK, DEFAULT_PALETTE, GAP, GUTTER, LIGHT, PALETTES, SHEET, TOOLBAR, Palette
from .theme_switch import ThemeSwitch
from .update_controls import UpdateControls
from .wheel import wheel_needs_focus

FIRST_SIZE = QtCore.QSize(1320, 840)
TOOLBAR_PAD = 8  # above and below the toolbar's content (a card has PAD)
TOOLBAR_ROW_SPACING = 2  # between the toolbar's axis rows
STEP_WAIT_MS = 5  # from a step key to its picture: time to collect the repeats that queued up during a slow step
OPEN_FILTER = f"Projection data ({' '.join(f'*{ending}' for ending in OPENED_FILE_TYPES)});;All files (*)"
# QSettings keys
KEY_STATE = "viewer/state"  # ViewerViewModel.settings_text_to_save()
KEY_THEME = "window/theme"
KEY_GEOMETRY = "window/geometry"
KEY_PLOT_COLUMN = (
    "window/plot_column_3"  # (_3: with the scanner view) the heights of the profile plots (the column's width is fixed)
)

_P = ParamSpec("_P")
_T = TypeVar("_T")


def saved_theme(settings: QtCore.QSettings) -> str | None:
    """The theme saved by the last session, or None (never saved, or not a theme of this version)."""
    name = settings.value(KEY_THEME)
    return name if isinstance(name, str) and name in PALETTES else None


class _Waiting(NamedTuple):
    """Key presses not drawn yet: step ``dim`` (None: the active dimension) by ``n``, or set it to ``n``."""

    dim: str | None
    n: int
    is_value: bool = False


class ViewerWindow(QtWidgets.QMainWindow):
    PAGE_EMPTY, PAGE_VIEWER = 0, 1
    closed = QtCore.Signal()
    settings_saved = QtCore.Signal()  # also as the window closes, when what was being typed has been taken in

    def __init__(self, vm: ViewerViewModel, palette: Palette = DARK, settings: QtCore.QSettings | None = None) -> None:
        super().__init__()
        self.vm = vm
        self._settings = settings
        self._theme_as_saved = (saved_theme(settings) if settings is not None else None) or DEFAULT_PALETTE.name
        self._pending_plot_sizes: QtCore.QByteArray | None = None
        self.palette_tokens = palette
        apply_theme(self, palette)
        self.resize(self._first_size())
        self._stir_setup_pending = False  # the STIR setup window is scheduled or open
        self._stir_setup_dialog: StirSetupDialog | None = None  # while open
        self.load_message_dialog: LoadMessageDialog | None = None  # while open
        self.settings_dialog: SettingsDialog | None = None  # while open
        self._was_closed = False  # closed and not shown again: open no pop-up
        self._window_keys = self._list_window_keys()
        self._build_menu()
        self._build_layout()
        self._timer = QtCore.QTimer(self)
        self._timer.timeout.connect(self._on_timer)
        self._waiting_steps: _Waiting | None = None  # see _step_later and _set_later
        self._step_timer = QtCore.QTimer(self)
        self._step_timer.setSingleShot(True)
        self._step_timer.timeout.connect(self._run_waiting_steps)
        self._press_watcher = PressWatcher(self)
        self._press_watcher.pressed.connect(self._run_waiting_steps)
        self._install_shortcuts()
        self.bindings = BindingRegistry(vm)  # window state
        self.pane_bindings = BindingRegistry(vm.pane)  # the rail's and toolbar's controls of the pane
        self._declare_bindings()
        self.bindings.start()
        self.pane_bindings.start()
        self.updates.start()
        self._restore_settings()

    # ------------------------------------------------------------------ construction
    def _first_size(self) -> QtCore.QSize:
        """The size of a window that no session has saved one for: ``FIRST_SIZE``, or less on a small screen. The
        height of the title bar is not known yet. Under 8/9 of the screen in both directions there is room for it,
        and Qt centres the window on Windows and macOS (``QPlatformWindow::initialGeometry``)."""
        screen = self.screen().availableGeometry()
        return FIRST_SIZE.boundedTo(QtCore.QSize(screen.width() * 8 // 9 - 1, screen.height() * 8 // 9 - 1))

    def _build_menu(self) -> None:
        """The top bar: the menus on the left and the light/dark switch on the right. The switch is not a
        corner widget of the menu bar, because on macOS the menus leave the window and would take it along."""
        bar = QtWidgets.QWidget()
        bar.setObjectName("TopBar")
        row = QtWidgets.QHBoxLayout(bar)
        row.setContentsMargins(4, 4, GUTTER, 0)
        self.menu_bar = QtWidgets.QMenuBar()
        row.addWidget(self.menu_bar, 1)
        self.theme_switch = ThemeSwitch(self.palette_tokens)
        self.theme_switch.themeChosen.connect(self._on_theme_chosen)
        self.updates = UpdateControls(self.vm.updates, self, self.palette_tokens)
        self.updates.focusFreed.connect(lambda: self.pages.setFocus())
        row.addWidget(self.updates.icon)
        row.addSpacing(GAP)
        row.addWidget(self.theme_switch)
        self._buttons_focus_by_tab_only(bar)
        self.setMenuWidget(bar)
        menu = self.menu_bar.addMenu("&File")
        act_open = menu.addAction("&Open...")
        act_open.setShortcut(QtGui.QKeySequence.StandardKey.Open)
        act_open.triggered.connect(self._open_file)
        act_demo = menu.addAction("&Demo data (synthetic TOF)")
        act_demo.triggered.connect(lambda: self._run(self.vm.load_demo))
        self.act_save = menu.addAction("&Save image...")
        self.act_save.triggered.connect(self._save_image)
        menu.addSeparator()
        self.act_settings = menu.addAction("S&ettings...")
        self.act_settings.setShortcut("Ctrl+,")  # Qt's standard key for it is empty on Windows
        self.act_settings.setMenuRole(QtGui.QAction.MenuRole.PreferencesRole)
        self.act_settings.triggered.connect(self._show_settings)
        act_quit = menu.addAction("&Quit")
        act_quit.setShortcut(QtGui.QKeySequence.StandardKey.Quit)
        act_quit.triggered.connect(self.close)
        view_menu = self.menu_bar.addMenu("&View")
        self.act_light = view_menu.addAction("&Light theme")
        self.act_light.setCheckable(True)
        self.act_light.setChecked(self.palette_tokens.name == "light")
        self.act_light.toggled.connect(self._on_light_toggled)

    def _build_layout(self) -> None:
        root = ShadowedWidget()
        root.setObjectName("Root")
        row = QtWidgets.QHBoxLayout(root)
        row.setContentsMargins(GAP // 2, GUTTER // 2, GUTTER, GUTTER)
        row.setSpacing(GAP)
        row.addWidget(self._build_rail())
        self.pages = QtWidgets.QStackedWidget()
        self.empty = StartPage(self.vm, self._open_file, lambda: self._run(self.vm.load_demo))
        self.pages.addWidget(self.empty)
        self.pages.addWidget(self._build_viewer_page())
        main = QtWidgets.QVBoxLayout()
        main.setSpacing(GAP)
        self.banner = ui.Banner()  # outside the pages: visible even if the first load fails
        self.banner.dismissed.connect(lambda: self.vm.clear_error())
        main.addWidget(self.banner)
        sheet = QtWidgets.QFrame()  # the one main work area; the rail and the bars lie on the window itself
        sheet.setObjectName("Sheet")
        on_sheet = QtWidgets.QVBoxLayout(sheet)
        on_sheet.setContentsMargins(0, 0, 0, 0)
        on_sheet.addWidget(self.pages)
        root.shadows.add(sheet, SHEET)
        main.addWidget(sheet, 1)
        row.addLayout(main, 1)
        self.setCentralWidget(root)
        self._buttons_focus_by_tab_only(root)
        spins = (self.fps_spin, *(row.value_box for row in self.dim_controls.values()))
        for box in self.level_edits.values():
            box.returnPressed.connect(lambda box=box: ui.soon(self, lambda: self._number_entered(box)))
        for spin in spins:
            spin.lineEdit().returnPressed.connect(lambda box=spin: ui.soon(self, lambda: self._number_entered(box)))
        self.pages.setFocus()  # not the first rail button: Space plays from the start, and no peek opens

    def _number_entered(self, box: QtWidgets.QWidget) -> None:
        """After Enter in ``box`` Space and the arrow keys are the slice's again, unless the user is elsewhere by now."""
        if box.hasFocus():
            self.pages.setFocus()

    def _buttons_focus_by_tab_only(self, parent: QtWidgets.QWidget) -> None:
        """Space presses the focused button, so a mouse click must not focus one: after a click on
        Sinogram or ›, Space still plays. The click still takes the focus from a text or value box
        (``eventFilter``), which commits what was typed there."""
        for button in parent.findChildren(QtWidgets.QAbstractButton):
            self._focus_by_tab_only(button)

    def _focus_by_tab_only(self, button: QtWidgets.QAbstractButton) -> None:
        if button.focusPolicy() != QtCore.Qt.FocusPolicy.NoFocus:
            button.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
            button.installEventFilter(self)

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.MouseButtonPress and isinstance(watched, QtWidgets.QAbstractButton):
            if watched is self.pane.global_button:
                self.pane.global_button_pressed()  # before the focus moves, which takes a level still being typed
            self.pages.setFocus()
        return False

    def _build_rail(self) -> IconRail:
        self.rail = IconRail()
        self._build_data_flyout(
            self.rail.add_flyout(
                "data",
                "Data",
                "Data",
                "Data: open a file, a recent file or the demo data; STIR status",
                peek=lambda: self.vm.data_summary,
            )
        )
        self._build_info_flyout(
            self.rail.add_flyout(
                "info",
                "Info",
                "Data set",
                "Data set: scanner, dimensions and all metadata",
                peek=lambda: self.vm.info_summary,
            )
        )
        self._build_display_flyout(
            self.rail.add_flyout(
                "display",
                "Display",
                "Display",
                "Display: colour map and log display",
                peek=lambda: self.vm.display_summary,
            )
        )
        self._build_settings_flyout(
            self.rail.add_flyout(
                "settings",
                "Settings",
                "Profiles and settings",
                "Profiles and settings: scanner view, profile plots, animation speed and keyboard shortcuts",
                peek=lambda: self.vm.settings_summary,
            )
        )
        # STIR may have been installed meanwhile: check again whenever the Data flyout opens (cheap: no import)
        self.rail.flyoutChanged.connect(self._on_flyout_changed)
        self.rail.clickedAway.connect(self._on_clicked_away)
        self.rail.focusFreed.connect(lambda: self.pages.setFocus())
        return self.rail

    def _build_data_flyout(self, card: ui.Card) -> None:
        self.loaded_label = QtWidgets.QLabel("")  # name of the loaded data set
        self.loaded_label.setObjectName("Muted")
        self.loaded_label.setTextFormat(QtCore.Qt.TextFormat.PlainText)
        self.loaded_label.setWordWrap(True)
        card.body.addWidget(self.loaded_label)
        self.path_edit = QtWidgets.QLineEdit()
        self.path_edit.setPlaceholderText(PATH_PLACEHOLDER)
        self.path_edit.setAccessibleName("Path of the file to open")
        self.path_edit.returnPressed.connect(self._load_typed_path)
        buttons = QtWidgets.QHBoxLayout()
        browse = QtWidgets.QPushButton("Browse...")
        browse.clicked.connect(self._open_file)
        load = ui.PrimaryButton("Load")
        load.clicked.connect(self._load_typed_path)
        buttons.addWidget(browse)
        buttons.addWidget(load)
        demo = QtWidgets.QPushButton("Load demo data")
        demo.clicked.connect(lambda: self._run(self.vm.load_demo))
        card.body.addWidget(self.path_edit)
        card.body.addLayout(buttons)
        card.body.addWidget(demo)
        card.body.addWidget(ui.section_label("Recent files"))
        self.recent_list = QtWidgets.QVBoxLayout()  # one button per file, rebuilt when the list changes
        self.recent_list.setSpacing(2)
        self.recent_buttons: list[ui.ElidedButton] = []
        self.no_recent_label = QtWidgets.QLabel("No files opened yet")
        self.no_recent_label.setObjectName("Muted")
        self.recent_list.addWidget(self.no_recent_label)
        card.body.addLayout(self.recent_list)
        card.body.addWidget(ui.section_label("STIR"))
        self.stir_state = QtWidgets.QLabel("")
        self.stir_state.setObjectName("StirState")
        card.body.addWidget(self.stir_state)
        self.stir_label = ui.CopyableLabel()
        card.body.addWidget(self.stir_label)

    def _build_info_flyout(self, card: ui.Card) -> None:
        self.info_view = QtWidgets.QPlainTextEdit()
        self.info_view.setReadOnly(True)
        self.info_view.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        self.info_view.setAccessibleName("Metadata")
        self.info_view.setObjectName("Mono")  # monospace comes from the stylesheet
        self.info_view.setMinimumHeight(360)
        card.body.addWidget(self.info_view)

    def _build_display_flyout(self, display: ui.Card) -> None:
        self.cmap_control = ui.ChoiceCombo(COLORMAP_OPTIONS)
        self.cmap_control.choiceChanged.connect(self._slot(lambda: self.vm.pane.set_colormap))
        self.log_switch = ui.Switch("log(1 + x) display")
        self.log_switch.toggled.connect(self._slot(lambda: self.vm.pane.set_log_display))
        self.cmap_row = ui.LabeledRow("Colour map", self.cmap_control)
        display.body.addWidget(self.cmap_row)
        self.reverse_switch = ui.Switch("Reverse colours")
        self.reverse_switch.toggled.connect(self._slot(lambda: self.vm.pane.set_reverse_colours))
        display.body.addWidget(self.reverse_switch)
        display.body.addWidget(self.log_switch)

    def _build_settings_flyout(self, card: ui.Card) -> None:
        self.settings_button = QtWidgets.QPushButton("All settings...")
        self.settings_button.setToolTip(hint("Cache size, colours, what a file opens with, recent files"))
        self.settings_button.clicked.connect(self._show_settings)
        card.add_beside_title(self.settings_button)
        card.body.addWidget(ui.section_label("Beside the image"))
        self.scanner_view_switch = ui.Switch("Scanner view")
        self.scanner_view_switch.setToolTip(
            hint("Show the scanner in 3D, with the lines of response of the current slice")
        )
        self.scanner_view_switch.toggled.connect(self._slot(lambda: self.vm.pane.set_show_scanner_view))
        card.body.addWidget(self.scanner_view_switch)
        self.tof_profile_switch = ui.Switch("TOF profile")
        self.tof_profile_switch.setToolTip(
            hint("Show the TOF profile of the LOR under the cursor (TOF data that is not collapsed)")
        )
        self.tof_profile_switch.toggled.connect(self._slot(lambda: self.vm.pane.set_show_tof_profile))
        card.body.addWidget(self.tof_profile_switch)
        self.line_profile_switch = ui.Switch("Line profile")
        self.line_profile_switch.setToolTip(
            hint("Show the line profile: the row or column through the cursor, or a free line")
        )
        self.line_profile_switch.toggled.connect(self._slot(lambda: self.vm.pane.set_show_line_profile))
        card.body.addWidget(self.line_profile_switch)
        card.body.addWidget(ui.section_label("Animation"))
        self.fps_spin = ui.SpinBox()
        wheel_needs_focus(self.fps_spin)  # the flyout scrolls in a low window
        self.fps_spin.setRange(MIN_FPS, MAX_FPS)
        self.fps_spin.setSuffix(" fps")
        self.fps_spin.setAccessibleName("Animation speed")
        self.fps_spin.valueChanged.connect(self._slot(lambda: self.vm.pane.set_fps))
        card.body.addWidget(ui.LabeledRow("Speed", self.fps_spin))
        self.play_mode_control = ui.SegmentedControl(PLAY_MODE_OPTIONS)
        self.play_mode_control.setAccessibleName("At the end of an axis: loop round or bounce back")
        self.play_mode_control.setToolTip(
            hint("At the end of the axis, Loop starts again from the other end; Bounce turns round and plays back")
        )
        self.play_mode_control.choiceChanged.connect(self._slot(lambda: self.vm.pane.set_play_mode))
        card.body.addWidget(ui.LabeledRow("At the end", self.play_mode_control))
        self.updates.add_section(card.body)
        card.body.addWidget(ui.section_label("Keyboard shortcuts"))
        self.shortcut_list = key_table(
            (*((keys_text(r.commands), r.what) for r in self._window_keys), SCANNER_KEY_HELP)
        )
        card.body.addWidget(self.shortcut_list)

    def _build_viewer_page(self) -> QtWidgets.QWidget:
        page = ShadowedWidget()
        col = QtWidgets.QVBoxLayout(page)
        col.setContentsMargins(GUTTER, GUTTER, 0, GUTTER)  # the pane goes to the right edge: its cards' shadows
        col.setSpacing(GAP // 2)
        self.pane = ProjectionDataPane(self.vm.pane, self.palette_tokens)
        self.pane.focusFreed.connect(lambda: self.pages.setFocus())
        # the colour level controls are the pane's, beside its colour bar
        self.level_control = self.pane.level_control
        self.level_edits = self.pane.level_edits
        self.global_button = self.pane.global_button
        col.addWidget(self.pane, 1)
        toolbar = self._build_toolbar()
        page.shadows.add(toolbar, TOOLBAR)
        under = QtWidgets.QHBoxLayout()
        under.setContentsMargins(0, 0, GUTTER, 0)
        under.addWidget(toolbar)
        col.addLayout(under)
        return page

    def _build_toolbar(self) -> QtWidgets.QWidget:
        """The slice toolbar under the image: the image type tabs on the left, and on the right one row
        per axis not shown in the image (which rows, and their state, come from ``vm.pane.axis_rows``)."""
        self.toolbar = ui.Card()
        self.toolbar.setObjectName("Toolbar")
        self.toolbar.setAccessibleName("Slice toolbar")
        self.toolbar.set_vertical_padding(TOOLBAR_PAD)  # up to three rows: every pixel goes to the image
        left = QtWidgets.QVBoxLayout()
        left.setSpacing(6)
        self.mode_control = ui.SegmentedControl(SLICE_MODE_OPTIONS)
        self.mode_control.setAccessibleName("Image type")
        self.mode_control.choiceChanged.connect(self._slot(lambda: self.vm.pane.set_slice_mode))
        self.mode_control.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Minimum,  # never clip its labels
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        left.addWidget(self.mode_control)
        self.collapse_tof_switch = ui.Switch("Collapse TOF")
        self.collapse_tof_switch.setToolTip(
            hint(
                "Show the sum over all TOF bins, like non-TOF data, and hide the TOF controls and plots "
                f"({key_name(COLLAPSE_TOF_KEY)})"
            )
        )
        self.collapse_tof_switch.toggled.connect(self._slot(lambda: self.vm.pane.set_collapse_tof))
        left.addWidget(self.collapse_tof_switch)
        self.play_hint = QtWidgets.QLabel("")
        self.play_hint.setObjectName("Muted")
        left.addWidget(self.play_hint)
        left.addStretch(1)

        rows = QtWidgets.QVBoxLayout()
        rows.setSpacing(TOOLBAR_ROW_SPACING)
        self.tof_mode_control = ui.SegmentedControl(TOF_MODE_OPTIONS)
        self.tof_mode_control.setAccessibleName("Time of flight: one bin, or the sum, mean or maximum over the bins")
        self.tof_mode_control.choiceChanged.connect(self._slot(lambda: self.vm.pane.set_tof_mode))
        self.tof_mode_control.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Minimum,  # never clip its labels
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self.dim_controls: dict[str, ui.AxisRowControl] = {}
        for dim in TOOLBAR_DIMENSIONS:  # shown in this order; _paint_rows hides the image's axes
            ctrl = ui.AxisRowControl(self.tof_mode_control if dim == "tof" else None)
            ctrl.userChanged.connect(partial(self._set_later, dim))
            ctrl.stepRequested.connect(self._axis_slot(dim, lambda: self.vm.pane.step))
            ctrl.playClicked.connect(lambda d=dim: self._run(self.vm.pane.toggle_play_axis, d))
            ctrl.setVisible(False)
            self.dim_controls[dim] = ctrl
            rows.addWidget(ctrl)
        self.toolbar_row = ui.StackingRow(left, rows, spacing=2 * GAP, spare=80)  # stacked in a narrow window
        self.toolbar.body.addWidget(self.toolbar_row)
        return self.toolbar

    def _axis_slot(self, dim: str, command: Callable[[], Callable[[str, int], object]]) -> Callable[[int], None]:
        """A slot for a row's ``stepRequested(delta)``: ``command()(dim, delta)``."""
        return lambda n: self._run(command(), dim, n)

    def _list_window_keys(self) -> tuple[KeyRow, ...]:
        """The window-wide keys, in the order of the help. Both the shortcuts and the help are made from this."""
        Key = QtCore.Qt.Key
        pane = self.vm.pane
        return (
            KeyRow("Play or pause the axis played last", {PLAY_KEY: lambda: self._run(pane.toggle_play)}),
            KeyRow(
                "Step the fixed axis (axial, view or tangential)",
                {Key.Key_Left: lambda: self._step_later(None, -1), Key.Key_Right: lambda: self._step_later(None, +1)},
                repeats=True,
            ),
            KeyRow(
                "Next or previous segment",
                {
                    Key.Key_PageUp: lambda: self._step_later("segment", +1),
                    Key.Key_PageDown: lambda: self._step_later("segment", -1),
                },
                repeats=True,
            ),
            KeyRow("Lock or unlock the colour levels", {LOCK_KEY: lambda: self._run(pane.toggle_level_lock)}),
            KeyRow("Collapse TOF, or show it again", {COLLAPSE_TOF_KEY: lambda: self._run(pane.toggle_collapse_tof)}),
            KeyRow(
                "Freeze the profiles at the cursor, or release them (like a click on the image)",
                {Key.Key_F: lambda: self._run(pane.toggle_freeze)},
            ),
            KeyRow(
                "Give up a typed number, else close the flyout, else release the profiles, else close the pop-out",
                {BACK_KEY: self._on_escape},
            ),
        )

    def _install_shortcuts(self) -> None:
        """Window-wide keys. A QShortcut pre-empts the focused widget, so when the focus is on a widget that
        uses the key itself (a slider or spin box for arrows/PgUp/PgDn, a text field for Space), the key
        is passed on to that widget instead of running the shortcut: Right on a focused segment slider
        moves the segment, not the axial position."""
        self._shortcut_commands = {key: command for row in self._window_keys for key, command in row.commands.items()}
        self._shortcuts: dict[QtCore.Qt.Key, QtGui.QShortcut] = {}
        for row in self._window_keys:
            for key in row.commands:
                sc = QtGui.QShortcut(QtGui.QKeySequence(key), self)
                sc.setAutoRepeat(row.repeats)
                sc.activated.connect(lambda k=key: self._on_shortcut(k))
                self._shortcuts[key] = sc

    def _step_later(self, dim: str | None, delta: int) -> None:
        """A press of a step key: step ``dim`` (None: the active dimension) by ``delta``, +1 or -1. The presses of
        ``STEP_WAIT_MS`` are run as one step, with one picture. When a step takes longer than the key's repeat
        interval, the repeats queue up behind it, and one picture for each would go on long after the release."""
        waiting = self._waiting_steps
        if waiting is not None and waiting.dim == dim and not waiting.is_value and (waiting.n > 0) == (delta > 0):
            self._waiting_steps = _Waiting(dim, waiting.n + delta)
            return  # the timer is not restarted: a fast repeat must not put the picture off for ever
        self._run_waiting_steps()  # another key: not added up, because a step past the end of an axis does nothing
        self._wait_with(_Waiting(dim, delta))

    def _set_later(self, dim: str, value: int) -> None:
        """The slider or number box of ``dim`` moved to ``value``. It moves at once; of the values of ``STEP_WAIT_MS``
        only the last is drawn, for the same reason as in ``_step_later``: an arrow key can be held on it too."""
        if self._waits_for_row(dim):
            self._waiting_steps = _Waiting(dim, value, is_value=True)
            return
        self._run_waiting_steps()
        self._wait_with(_Waiting(dim, value, is_value=True))

    def _waits_for_row(self, dim: str) -> bool:
        """Does a value of the slider or number box of ``dim`` wait?"""
        waiting = self._waiting_steps
        return waiting is not None and waiting.is_value and waiting.dim == dim

    def _wait_with(self, waiting: _Waiting) -> None:
        self._waiting_steps = waiting
        self._step_timer.start(STEP_WAIT_MS)
        # only while steps wait: a Python filter sees every event
        install_application_filter(self._app(), self._press_watcher)

    def _take_waiting_steps(self) -> _Waiting | None:
        waiting, self._waiting_steps = self._waiting_steps, None
        if waiting is not None:
            self._step_timer.stop()
            self._app().removeEventFilter(self._press_watcher)
        return waiting

    @staticmethod
    def _app() -> QtCore.QCoreApplication:
        # the window exists, so the application does too
        return cast(QtCore.QCoreApplication, QtWidgets.QApplication.instance())

    def _run_waiting_steps(self) -> None:
        waiting = self._take_waiting_steps()
        if waiting is None:
            return
        if waiting.dim is None:
            self._run(self.vm.pane.step_active, waiting.n)
        elif waiting.is_value:
            self._run(self.vm.pane.set_value, waiting.dim, waiting.n)
        else:
            self._run(self.vm.pane.step, waiting.dim, waiting.n)

    def _on_escape(self) -> None:
        """Esc puts the old number back while one is typed; otherwise it closes the update panel; otherwise the open
        flyout (giving the focus back to its rail button); otherwise it releases frozen profiles; otherwise it puts
        the popped-out profile plots away."""
        focus = self.focusWidget()
        if isinstance(focus, (NumberEdit, ui.SpinBox)) and focus.is_typing():
            focus.cancel_typing()
        elif self.updates.close_panel():
            pass  # that was all
        elif self.rail.open_flyout is not None:
            self.rail.open(None)
        elif self.vm.pane.frozen_at is None and self.pane.plot_panel.popped_out:
            self.pane.plot_panel.set_open(False)
        else:
            self._run(self.vm.pane.release_freeze)

    def _on_shortcut(self, key: QtCore.Qt.Key) -> None:
        focus = self.focusWidget()  # this window's focus child (also right when the window is not active)
        if focus is not None and uses_key(focus, key):
            if not any(self._waits_for_row(dim) and row.isAncestorOf(focus) for dim, row in self.dim_controls.items()):
                self._run_waiting_steps()  # keys pressed before this one; a repeat on the same row replaces its value
            sc = self._shortcuts[key]
            sc.setEnabled(False)  # or the re-sent key would trigger this shortcut again
            code = int(getattr(key, "value", key))
            text = chr(code).lower() if 0x20 <= code < 0x7F else ""  # Space, letters: what the key types
            try:
                for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
                    QtWidgets.QApplication.sendEvent(
                        focus, QtGui.QKeyEvent(kind, key, QtCore.Qt.KeyboardModifier.NoModifier, text)
                    )
            finally:
                sc.setEnabled(True)
            return
        self._shortcut_commands[key]()

    @override
    def focusNextPrevChild(self, next: bool, /) -> bool:
        """Tab and Shift+Tab. Qt also stops at the controls under an open flyout or the popped-out profile plots;
        here they are passed over. And Qt scrolls to the control reached only when it comes from inside the same
        scroll area; from outside, the focus could be on a control that is not on the screen."""
        passed: list[QtWidgets.QWidget] = []
        while super().focusNextPrevChild(next):
            reached = self.focusWidget()
            if reached is None or reached in passed:
                return True
            self._scroll_to(reached)  # first: it can move the control under a panel, or out from under it
            if not self._is_covered(reached):
                return True
            passed.append(reached)
        return False

    @staticmethod
    def _scroll_to(control: QtWidgets.QWidget) -> None:
        area = control.parentWidget()
        while area is not None:
            if isinstance(area, QtWidgets.QScrollArea):
                area.ensureWidgetVisible(control)
            area = area.parentWidget()

    def _is_covered(self, control: QtWidgets.QWidget) -> bool:
        """Does the open flyout, or the popped-out profile plots, lie over the middle of ``control``? A slider with
        only its end under a flyout can still be seen and used."""
        shown = self.childAt(control.mapTo(self, control.rect().center()))
        if shown is None:
            return False
        floating: list[QtWidgets.QWidget] = [self.rail.flyouts, self.updates.panel]
        if self.pane.plot_panel.popped_out:
            floating.append(self.pane.plot_column)
        return any((f is shown or f.isAncestorOf(shown)) and not f.isAncestorOf(control) for f in floating)

    # ------------------------------------------------------------------ settings between sessions
    def _restore_settings(self) -> None:
        settings = self._settings
        if settings is None:
            return
        state = settings.value(KEY_STATE)
        if isinstance(state, str):
            self.vm.restore_settings_text(state)
        self.updates.restore(settings)
        geometry = settings.value(KEY_GEOMETRY)
        if isinstance(geometry, QtCore.QByteArray):
            self.restoreGeometry(geometry)
        # the plot heights are restored once a data set is shown: before that the plot column is hidden
        sizes = settings.value(KEY_PLOT_COLUMN)
        self._pending_plot_sizes = sizes if isinstance(sizes, QtCore.QByteArray) else None

    def _restore_panel_sizes(self) -> None:
        sizes, self._pending_plot_sizes = self._pending_plot_sizes, None
        if sizes is not None:
            self.pane.plot_splitter.restoreState(sizes)
            self.pane.plot_splitter.setHandleWidth(GAP)  # not the one that an older version saved

    def save_settings(self, for_restart: bool = False) -> None:
        """Write what the next session restores (done when the window closes). Another viewer may have saved its
        own since this one started: what was not changed here stays as it is there, except the window's sizes.
        ``for_restart`` saves all of this window's choices: the restarted viewer must look the same."""
        settings = self._settings
        if settings is None:
            return
        settings.sync()  # read the file again
        stored = settings.value(KEY_STATE)
        stored = stored if isinstance(stored, str) else ""
        settings.setValue(KEY_STATE, self.vm.settings_text_to_save(stored, for_restart))
        self.updates.save(settings)
        theme = self.palette_tokens.name
        if for_restart or theme != self._theme_as_saved or saved_theme(settings) is None:
            settings.setValue(KEY_THEME, theme)
        self._theme_as_saved = theme
        settings.setValue(KEY_GEOMETRY, self.saveGeometry())
        if (
            self.vm.loaded and self._pending_plot_sizes is None
        ):  # else the plots were never laid out: keep the stored heights
            settings.setValue(KEY_PLOT_COLUMN, self.pane.plot_splitter.saveState())
        settings.sync()
        self.settings_saved.emit()

    @override
    def showEvent(self, event: QtGui.QShowEvent) -> None:
        super().showEvent(event)
        if self._was_closed:
            self._was_closed = False
            ui.soon(self, self._show_load_message)  # one that came too late for the close, if any

    @override
    def closeEvent(self, event: QtGui.QCloseEvent) -> None:
        # First: whoever waits for it must not hang if the settings cannot be saved. It means that the close is
        # final (launch then destroys the window), so do not emit it for a close that is refused.
        self.closed.emit()
        self._take_waiting_steps()  # dropped
        focus = self.focusWidget()
        if isinstance(focus, (QtWidgets.QLineEdit, QtWidgets.QAbstractSpinBox)):
            focus.clearFocus()  # takes a number still being typed: the speed is saved below,
            if self._take_waiting_steps() is not None:  # and a slice must not be read once the window is closed
                self._paint_rows()  # the box shows the slice on screen again, for a window that is shown again
            self.pages.setFocus()  # and Space plays there, instead of pressing a button
        self.vm.pane.stop_playing()  # a closed window is only hidden: its timer would go on reading slices
        self.vm.pane.cancel_global_range()  # the same
        self._was_closed = True
        if self.load_message_dialog is not None:
            self.load_message_dialog.close()
        if self._stir_setup_dialog is not None:
            self._stir_setup_dialog.reject()
        if self.settings_dialog is not None:
            self.settings_dialog.close()
        self.vm.updates.stop()
        self.save_settings()
        super().closeEvent(event)

    # ------------------------------------------------------------------ theming
    def set_palette(self, palette: Palette) -> None:
        self.palette_tokens = palette
        apply_theme(self, palette)
        self.pane.set_palette(palette)
        # the View menu and the switch in the top bar both choose the theme; keep them in step
        was = self.act_light.blockSignals(True)
        self.act_light.setChecked(palette.name == LIGHT.name)
        self.act_light.blockSignals(was)
        self.theme_switch.set_palette(palette)
        self.updates.set_palette(palette)
        if self.settings_dialog is not None:
            self.settings_dialog.show_theme(palette.name)

    # ------------------------------------------------------------------ user input -> commands
    def _run(self, command: Callable[_P, object], *args: _P.args, **kwargs: _P.kwargs) -> None:
        self._run_waiting_steps()  # keys pressed before this command
        with ui.wait_cursor():
            command(*args, **kwargs)

    def _slot(self, command: Callable[[], Callable[[_T], object]]) -> Callable[[_T], None]:
        """A slot for a one-argument signal: runs ``command()(value)`` like every other user command.
        ``command`` returns the view-model method, so it is looked up on every signal, not once."""
        return lambda value: self._run(command(), value)

    def _on_light_toggled(self, on: bool) -> None:
        self.set_palette(LIGHT if on else DARK)

    def _on_theme_chosen(self, name: str) -> None:
        self.set_palette(PALETTES[name])

    def _show_settings(self) -> None:
        self.rail.open(None)  # it would lie beside the window that opens, with some of the same choices
        if self.settings_dialog is None:
            dialog = self.settings_dialog = SettingsDialog(self.vm, self.palette_tokens.name, self)
            dialog.theme_chosen.connect(self._on_theme_chosen)
            dialog.finished.connect(self._on_settings_closed)
        self.settings_dialog.show()  # the viewer stays usable beside it, to see what a choice does
        self.settings_dialog.raise_()
        self.settings_dialog.activateWindow()

    def _on_settings_closed(self) -> None:
        self.settings_dialog = None

    def _on_flyout_changed(self, key: str | None) -> None:
        if key == "data":
            self.vm.refresh_stir_status()

    def _on_clicked_away(self, widget: QtCore.QObject) -> None:
        self.pane.ignore_press_on(widget)

    def _open_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Open projection data", "", OPEN_FILTER)
        if path:
            self._run(self.vm.load, path)

    def _open_recent(self, path: str) -> None:
        opened: list[bool] = []
        self._run(lambda: opened.append(self.vm.load(path)))
        if any(opened):  # else stay, to try again or choose another
            self.pages.setFocus()  # the next Space plays

    def _load_typed_path(self) -> None:
        if self.path_edit.text().strip():
            self._run(self.vm.load_path, self.path_edit.text())

    def _save_image(self) -> None:
        try:
            from pyqtgraph.exporters import ImageExporter

            with self.pane.guides_hidden():  # before the dialog opens: playback goes on behind it
                picture = ImageExporter(self.pane.plot).export(toBytes=True)
            chosen, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, "Save image", self.vm.picture_start(), "PNG image (*.png);;All files (*)"
            )
            if not chosen:
                return
            endings = {bytes(f.data()).decode() for f in QtGui.QImageWriter.supportedImageFormats()}
            file = self.vm.picture_file(chosen, endings)
            if file.question and not self._confirmed(file.question):
                return
            self.vm.save_picture(file, encoded(picture, file.format))
        except Exception as exc:  # noqa: BLE001 - show it in the banner, don't crash the viewer
            self.vm.report_error(f"Could not save the image: {exc}", exc)

    def _confirmed(self, question: str) -> bool:
        buttons = QtWidgets.QMessageBox.StandardButton
        answer = QtWidgets.QMessageBox.question(
            self, "Save image", as_plain_text(breakable(question)), buttons.Yes | buttons.No, buttons.No
        )
        return answer == buttons.Yes

    def _on_stir_setup_requested(self) -> None:
        # opened from the event loop, not from inside the load command that asked for it
        if self.vm.stir_setup_file is not None and not self._stir_setup_pending:
            self._stir_setup_pending = True
            ui.soon(self, self._show_stir_setup)

    def _show_stir_setup(self) -> None:
        try:
            if self._was_closed:  # drop the request; the error banner says to open the file again
                self.vm.finish_stir_setup()
                return
            setup = self.vm.open_stir_setup()
            if setup is None:
                return
            self._stir_setup_dialog = StirSetupDialog(setup, self)
            self._stir_setup_dialog.exec()
            setup.cancel()  # a test may still run if QApplication.exit() ended the dialog
        finally:
            self._stir_setup_pending = False
            self._stir_setup_dialog = None
        # a restart, which only a saved STIR leads to, ends this process without closing the window
        self.save_settings(for_restart=setup.saved_path is not None)
        self._run(self.vm.finish_stir_setup)  # after Save: restart, or load the file again

    def _on_load_message(self) -> None:
        dialog, self.load_message_dialog = self.load_message_dialog, None
        if dialog is not None:  # it was about the previous file
            dialog.close()
        if self.vm.load_message is not None:  # from the event loop: a file may be loaded before the window shows
            ui.soon(self, self._show_load_message)

    def _show_load_message(self) -> None:
        message = self.vm.load_message
        if message is None or self.load_message_dialog is not None or self._was_closed:
            return
        dialog = self.load_message_dialog = LoadMessageDialog(message, self)

        def closed(_result: int) -> None:
            if dialog is self.load_message_dialog:  # closed by the user, not replaced
                self.load_message_dialog = None
                self.vm.dismiss_load_message()

        dialog.finished.connect(closed)
        dialog.open()

    def _on_timer(self) -> None:
        self._run_waiting_steps()  # or the tick would put a slider that was just moved back
        self.vm.pane.tick()

    @override
    def event(self, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.StatusTip:
            # the menu entry under the mouse sends its tip, or an empty one, which would clear the status line
            self.statusBar().showMessage(cast(QtGui.QStatusTipEvent, event).tip() or self._status_text())
            return True
        return super().event(event)

    # ------------------------------------------------------------------ view-model -> widgets
    def _declare_bindings(self) -> None:
        b = self.bindings.bind
        b("window_title", lambda: self.setWindowTitle(self.vm.window_title))
        b("status", lambda: self.statusBar().showMessage(self._status_text()))
        b("source_path", lambda: self.path_edit.setText(self.vm.source_path))  # a real path or empty
        b("source_label", lambda: self.loaded_label.setText(breakable(self.vm.source_label)))
        b("loaded", self._show_page)
        b("loaded", lambda: self.act_save.setEnabled(self.vm.loaded))
        b("loaded", self._enable_controls)
        b("error", lambda: self.banner.show_message(self.vm.error))
        b("recent_files", self._paint_recent_files)
        b("stir_status", lambda: self.stir_label.set_message(self.vm.stir_status))
        b("stir_available", self._paint_stir_available)
        b("stir_setup_file", self._on_stir_setup_requested)
        b("load_message", self._on_load_message)
        b(("data_summary", "loaded"), self.rail.refresh_peek)  # a peek on screen follows the data

        pane = self.vm.pane
        p = self.pane_bindings.bind
        p("tof_available", lambda: self.collapse_tof_switch.setVisible(pane.tof_available))
        p("tof_available", lambda: self.dim_controls["tof"].keep_place(pane.tof_available))
        p("collapse_tof", lambda: self.collapse_tof_switch.show_checked(pane.collapse_tof))
        p(("tof_available", "collapse_tof"), self._paint_tof_profile_switch)
        p("show_scanner_view", lambda: self.scanner_view_switch.show_checked(pane.show_scanner_view))
        p("show_tof_profile", lambda: self.tof_profile_switch.show_checked(pane.show_tof_profile))
        p("show_line_profile", lambda: self.line_profile_switch.show_checked(pane.show_line_profile))
        p("axis_rows", self._paint_rows)
        p("slice_mode", lambda: self.mode_control.set_choice(pane.slice_mode))
        p("tof_mode", lambda: self.tof_mode_control.set_choice(pane.tof_mode))
        p(("play_noun", "playing", "can_play"), self._paint_play_hint)
        p("fps", self._paint_fps)
        p(("playing", "play_axis"), self._paint_playing)
        p("play_mode", lambda: self.play_mode_control.set_choice(pane.play_mode))
        p("colormap", lambda: self.cmap_control.set_choice(pane.colormap))
        p("reverse_colours", lambda: self.reverse_switch.show_checked(pane.reverse_colours))
        p("log_display", lambda: self.log_switch.show_checked(pane.log_display))
        p(
            ("info_text", "info_warnings"),
            lambda: self.info_view.setPlainText(with_wrapped_items(pane.info_text, pane.info_warnings)),
        )
        p(
            (
                "summary",
                "colormap",
                "reverse_colours",
                "log_display",
                "show_scanner_view",
                "tof_available",
                "collapse_tof",
                "show_tof_profile",
                "show_line_profile",
                "fps",
                "play_mode",
            ),
            self.rail.refresh_peek,
        )

    def _show_page(self) -> None:
        focus = self.focusWidget()
        leaving = focus is not None and self.pages.isAncestorOf(focus)
        self.pages.setCurrentIndex(self.PAGE_VIEWER if self.vm.loaded else self.PAGE_EMPTY)
        if leaving:  # not to the new page's first button: Space plays
            self.pages.setFocus()
        if self.vm.loaded and self._pending_plot_sizes is not None:
            ui.soon(self, self._restore_panel_sizes)  # once the pane shows its plots

    def _enable_controls(self) -> None:
        for widget in (self.toolbar, self.cmap_row, self.reverse_switch, self.log_switch):  # the theme needs no data
            widget.setEnabled(self.vm.loaded)

    def _paint_tof_profile_switch(self) -> None:
        if not self.vm.pane.tof_shown and self.focusWidget() is self.tof_profile_switch:
            self.pages.setFocus()  # Qt would hand it to the next switch, and Space would press that
        self.tof_profile_switch.setEnabled(self.vm.pane.tof_shown)

    def _paint_rows(self) -> None:
        rows = {row.name: row for row in self.vm.pane.axis_rows}
        focus = self.focusWidget()
        if focus is not None and any(
            c.isAncestorOf(focus) for name, c in self.dim_controls.items() if name not in rows
        ):
            self.pages.setFocus()  # Qt would hand it to the next button, and Space would press that
        for name, ctrl in self.dim_controls.items():
            row = rows.get(name)
            if row is not None:
                ctrl.show_row(row)
            ctrl.setVisible(row is not None)

    def _paint_play_hint(self) -> None:
        pane = self.vm.pane
        does = "pauses" if pane.playing else "plays"
        self.play_hint.setText(f"{key_name(PLAY_KEY)} {does} the {pane.play_noun}" if pane.play_noun else "")
        self.play_hint.setEnabled(pane.can_play)

    def _status_text(self) -> str:
        how = f" (click again or press {key_name(BACK_KEY)} to release)" if self.vm.status_says_frozen else ""
        return self.vm.status + how

    def _paint_stir_available(self) -> None:
        available = self.vm.stir_available
        self.stir_state.setText("Available" if available else "Not available")
        self.stir_state.setProperty("tone", "ok" if available else "missing")
        self.stir_state.style().unpolish(self.stir_state)  # re-read the stylesheet for the new tone
        self.stir_state.style().polish(self.stir_state)

    def _paint_recent_files(self) -> None:
        focus = self.focusWidget()
        if any(button is focus for button in self.recent_buttons):
            self.pages.setFocus()  # Qt would hand it to the next button, and Space would press that
        for button in self.recent_buttons:
            self.recent_list.removeWidget(button)
            button.hide()  # deleted later: until then it would lie over the new list
            button.deleteLater()
        self.recent_buttons = []
        for path, name in zip(self.vm.recent_files, self.vm.recent_file_names, strict=True):
            button = ui.ElidedButton(name)
            button.setProperty("variant", "ghost")
            button.setProperty("align", "left")
            button.setToolTip(as_plain_text(path))
            button.setAccessibleName(f"Open recent file {path}")
            self._focus_by_tab_only(button)
            button.clicked.connect(lambda _checked=False, p=path: self._open_recent(p))
            self.recent_list.addWidget(button)
            self.recent_buttons.append(button)
        self.no_recent_label.setVisible(not self.recent_buttons)

    def _paint_fps(self) -> None:
        ui.silently(self.fps_spin, lambda: self.fps_spin.setValue(self.vm.pane.fps))
        if self._timer.isActive():
            self._timer.start(self.vm.pane.frame_ms)

    def _paint_playing(self) -> None:
        """The timer; the rows' play buttons are drawn from ``axis_rows``."""
        if self.vm.pane.playing:
            self._timer.start(self.vm.pane.frame_ms)
        else:
            self._timer.stop()
