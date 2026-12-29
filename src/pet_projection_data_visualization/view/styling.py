# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Apply a ``Palette`` to the viewer's window (Qt palette + stylesheet) and to pyqtgraph plots."""

from __future__ import annotations

import math

import pyqtgraph as pg
from PySide6 import QtCore, QtGui, QtWidgets

from ._compat import override
from .theme import DEFAULT_PALETTE, FONT_SIZE, RADIUS_SMALL, SHADOW_ALPHA, Palette, build_stylesheet

FUSION_NAME = "PetViewerFusion"
COLOURS_PROPERTY = "petViewerColours"
LEVEL_RANGE_ALPHA = 45  # 0-255: the fill of the level range beside the colour bar


def _fusion() -> QtWidgets.QStyle:
    """The base style of every viewer window. ``QWidget.setStyle`` does not take ownership of it, so it belongs to the
    application, which outlives the windows."""
    app = QtWidgets.QApplication.instance()
    style = app.findChild(QtWidgets.QStyle, FUSION_NAME) if app is not None else None
    if style is None:
        style = QtWidgets.QStyleFactory.create("Fusion")
        style.setObjectName(FUSION_NAME)
        style.setParent(app)
    return style


def apply_theme(window: QtWidgets.QWidget, palette: Palette = DEFAULT_PALETTE) -> None:
    """Give ``window`` and everything in it the look of ``palette``. Never the application: it may be the caller's
    program (``launch``), and another viewer may use the other theme."""
    if not window.testAttribute(QtCore.Qt.WidgetAttribute.WA_SetStyle):
        window.setStyle(_fusion())  # consistent base on every OS; the stylesheet does the rest
    qp = QtGui.QPalette()
    role = QtGui.QPalette.ColorRole
    for r, colour in (
        (role.Window, palette.canvas),
        (role.Accent, palette.accent),
        (role.Base, palette.raised),
        (role.AlternateBase, palette.surface),
        (role.Button, palette.raised),
        (role.Mid, palette.border),
        (role.Text, palette.text),
        (role.WindowText, palette.text),
        (role.ButtonText, palette.text),
        (role.ToolTipBase, palette.raised),
        (role.ToolTipText, palette.text),
        (role.Highlight, palette.accent),
        (role.HighlightedText, palette.on_accent),
        (role.PlaceholderText, palette.text_muted),
    ):
        qp.setColor(r, QtGui.QColor(colour))
    disabled = QtGui.QPalette.ColorGroup.Disabled
    for r in (role.WindowText, role.Text, role.ButtonText):
        qp.setColor(disabled, r, QtGui.QColor(palette.text_muted))
    shadow = QtGui.QColor(palette.shadow)
    shadow.setAlpha(SHADOW_ALPHA[palette.name])
    qp.setColor(role.Shadow, shadow)  # read by elevation.Shadows (theme_colours)
    window.setPalette(qp)
    window.setProperty(COLOURS_PROPERTY, qp)
    window.setStyleSheet(build_stylesheet(palette))


def theme_colours(widget: QtWidgets.QWidget) -> QtGui.QPalette:
    """The colours that ``apply_theme`` gave to the window ``widget`` is in, for what a widget paints itself. Not
    ``widget.palette()``: Qt does not pass a palette on to the widgets in a window that has a stylesheet."""
    at: QtWidgets.QWidget | None = widget
    while at is not None:
        colours = at.property(COLOURS_PROPERTY)
        if isinstance(colours, QtGui.QPalette):
            return colours
        at = at.parentWidget()
    return widget.palette()


def draw_focus_line(
    button: QtWidgets.QAbstractButton,
    inset: float = 2.5,
    ink: QtGui.QPalette.ColorRole = QtGui.QPalette.ColorRole.HighlightedText,
) -> None:
    """Show the keyboard focus on a filled button: a line inside the fill, in the colour of the label (``ink``; by
    default the one on the accent colour). The stylesheet's focus border alone has the colour of an accent fill in
    the light theme."""
    painter = QtGui.QPainter(button)
    try:
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        painter.setPen(QtGui.QPen(theme_colours(button).color(ink), 1))
        radius = RADIUS_SMALL - inset  # follows the corners of the fill
        painter.drawRoundedRect(QtCore.QRectF(button.rect()).adjusted(inset, inset, -inset, -inset), radius, radius)
    finally:
        painter.end()


def style_plot(plot_item: pg.PlotItem, palette: Palette) -> None:
    """Axis and title colours for a pyqtgraph PlotItem."""
    for name in ("left", "bottom"):
        axis = plot_item.getAxis(name)
        axis.setPen(pg.mkPen(palette.plot_axis))
        axis.setTextPen(pg.mkPen(palette.plot_axis))
    title = plot_item.titleLabel.text
    size = f"{FONT_SIZE}px"  # the body size of the type scale
    if title:
        plot_item.setTitle(title, color=palette.text, size=size)  # re-render: setAttr leaves existing text as is
    else:
        plot_item.titleLabel.setAttr("color", palette.text)
        plot_item.titleLabel.setAttr("size", size)


def curve_pen(colour: str, width: float = 2) -> QtGui.QPen:
    """A pen for a curve drawn by ``draw_in_segments``: round ends, so that its segments join without gaps."""
    pen = pg.mkPen(colour, width=width)
    pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    return pen


def draw_in_segments(curve: pg.PlotDataItem) -> None:
    """Have pyqtgraph draw ``curve`` as single lines, not as one path. Qt draws a smooth (antialiased) path
    wider than a pixel many times slower when it is jagged, as a profile of counts is: 20 ms instead of 5 ms for
    344 points. pyqtgraph only does this by itself for curves that are not smoothed. Only for an opaque pen
    (``curve_pen``): where two segments of a see-through one meet, the colour would show twice."""
    curve.curve.setSegmentedLineMode("on")


def style_histogram(hist: pg.HistogramLUTItem, palette: Palette) -> None:
    hist.axis.setPen(pg.mkPen(palette.plot_axis))
    hist.axis.setTextPen(pg.mkPen(palette.plot_axis))
    range_fill = QtGui.QColor(palette.ring)
    range_fill.setAlpha(LEVEL_RANGE_ALPHA)
    hist.region.setBrush(range_fill)  # pyqtgraph's own fill is a saturated blue
    hist.region.setHoverBrush(range_fill)
    for line in hist.region.lines:
        line.setPen(pg.mkPen(palette.ring, width=1.5))


def disable_gradient_menu(hist: pg.HistogramLUTItem) -> None:
    """No menu on a right click on the colour bar: its colour maps would go past the view model, which owns the
    choice. With its handles hidden (``showTicks(False)``), the bar has no other mouse action that changes it."""
    hist.gradient.showMenu = lambda _event: None


class HaloLineROI(pg.LineSegmentROI):
    """A draggable line with a wider line of the opposite brightness (``halo``) under it."""

    halo: QtGui.QPen | None = None

    @override
    def paint(self, p: QtGui.QPainter, *args: object) -> None:
        if self.halo is not None:
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.setPen(self.halo)
            start, end = (handle.pos() for handle in self.getHandles())
            p.drawLine(start, end)
        super().paint(p, *args)


def style_line_roi(roi: HaloLineROI, palette: Palette) -> None:
    """A draggable line on the image (and its end handles) in the accent colour."""
    roi.halo = pg.mkPen(palette.halo, width=5)
    roi.setPen(pg.mkPen(palette.ring, width=2))
    roi.hoverPen = pg.mkPen(palette.marker, width=2)  # pyqtgraph's yellow fades on the white halo
    for handle in roi.getHandles():
        handle.pen = pg.mkPen(palette.ring, width=2)
        handle.update()


def style_graphics_widget(widget: pg.GraphicsView, palette: Palette) -> None:
    """The image lies on the sheet, not in a box of its own, so it shares the sheet's fill."""
    widget.setBackground(palette.sheet)


def paints_all_of_itself(view: pg.GraphicsView) -> None:
    """Tell Qt that ``view`` fills every pixel of its area, which a pyqtgraph view does with its background.
    Otherwise Qt first has every widget under it (the card, the sheet with its shadows, the window) paint that
    area for each new picture, only for the view to cover it."""
    view.viewport().setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)


def keep_paints_all_of_itself(widget: QtWidgets.QWidget, event: QtCore.QEvent) -> None:
    """Call from ``event()`` of a widget that fills its whole area in ``paintEvent``, after the event was handled.
    A style sheet takes the mark ``WA_OpaquePaintEvent`` away from the widgets it styles, so one set in the
    constructor is gone in the themed window, and Qt paints the card and the window under the widget again."""
    if event.type() in (QtCore.QEvent.Type.Polish, QtCore.QEvent.Type.StyleChange):
        widget.setAttribute(QtCore.Qt.WidgetAttribute.WA_OpaquePaintEvent)


def let_title_shrink(plot_item: pg.PlotItem) -> None:
    """Do not let the width of the plot's title set the minimum width of the plot, and so of the window.
    pyqtgraph's label claims its whole text every time it is measured; use ``set_elided_title`` with this."""
    label = plot_item.titleLabel
    measure = label.updateMin

    def update_min() -> None:
        measure()
        label.setMinimumWidth(0)

    label.updateMin = update_min


def set_elided_title(plot_item: pg.PlotItem, title: str) -> None:
    """Show ``title``, shortened with ``…`` to the width the plot has for it (once it has been laid out)."""
    label = plot_item.titleLabel
    room = label.size().width()
    plot_item.setTitle(title)
    text = title
    while room > 0 and label.item.boundingRect().width() > room and len(text) > 1:
        text = text[: min(len(text) - 1, int(len(text) * room / label.item.boundingRect().width()))].rstrip()
        plot_item.setTitle(text + "…")


def fit_graphics_width(widget: pg.GraphicsLayoutWidget) -> None:
    """Give ``widget`` the minimum width its plots really need (axes, title, histogram).

    A QGraphicsView does not pass its scene's minimum size on to the widget layout, so in a narrow window
    the plots were cut off instead of the window refusing to get narrower. The first call also makes the
    minimum follow every later change of the scene's layout (tick-label widths after a resize or a range
    change, fonts after polishing); call it again whenever a title or an axis label changes."""
    # drop the cached hint; pyqtgraph shadows layout() with an attribute, so call the QGraphicsWidget method
    grid = QtWidgets.QGraphicsWidget.layout(widget.ci)
    if grid is not None:
        grid.invalidate()
    _apply_scene_minimum(widget)
    if widget.findChild(_SceneWidthFollower, _SceneWidthFollower.NAME) is None:
        widget.ci.installEventFilter(_SceneWidthFollower(widget))


def _apply_scene_minimum(widget: pg.GraphicsLayoutWidget) -> None:
    need = math.ceil(widget.ci.effectiveSizeHint(QtCore.Qt.SizeHint.MinimumSize).width()) + 2 * widget.frameWidth()
    if need != widget.minimumWidth():
        widget.setMinimumWidth(need)


class _SceneWidthFollower(QtCore.QObject):
    """Re-applies the scene's minimum width to the view whenever the scene's top layout asks for a re-layout."""

    NAME = "SceneWidthFollower"

    def __init__(self, widget: pg.GraphicsLayoutWidget) -> None:
        super().__init__(widget)
        self.setObjectName(self.NAME)
        self._widget = widget

    @override
    def eventFilter(self, watched: QtCore.QObject, event: QtCore.QEvent) -> bool:
        if event.type() == QtCore.QEvent.Type.LayoutRequest:
            _apply_scene_minimum(self._widget)  # no invalidate here: that would post another request
        return False
