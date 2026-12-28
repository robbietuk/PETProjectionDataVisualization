# SPDX-License-Identifier: Apache-2.0
"""guardlint rule for colours: all of them are in the palettes of ``view/theme.py``. It is for every layer."""

import ast
import re
from collections.abc import Iterator

from guardlint import File, file_rule
from mvvm_names import docstrings

# In a string: #rgb, #rrggbb and #aarrggbb, rgb(1, ...), and a name in a style sheet. {} stands for a value.
_NOT_A_NAME = r"(?!transparent|none|inherit|palette|url|q\w+gradient)"
_COLOUR_IN_TEXT = re.compile(
    r"(?<!&)#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b"
    r"|\b(?:rgb|hsv|hsl)a?\(\s*\d"
    rf"|(?:color|background)\s*:\s*{_NOT_A_NAME}[a-z]"
    rf"|(?:\d|px|\}})\s+(?:solid|dashed|dotted)\s+{_NOT_A_NAME}[a-z]",
    re.IGNORECASE,
)
# where Qt and pyqtgraph take a colour, also as a name, a number or a tuple: QColor, mkPen, setSymbolBrush, ...
_COLOUR_CALL = re.compile(r"(?:Color|Pen|Brush|ColorAt|setBackground|setRgbF?|from(?:Rgb|Hsv|Hsl)\w*)$")
# an argument, a variable, an attribute or a key that holds one: pen=, LINE_COLOUR
_COLOUR_NAME = re.compile(r"(?:colou?rs?|pens?|brush(?:es)?|background|foreground)\d*$", re.IGNORECASE)
_COLOUR_WORD = re.compile(
    r"(?:dark|light|medium|deep|pale)?"
    r"(?:black|blue|brown|crimson|cyan|gold|green|indigo|lime|magenta|maroon|navy|orange|pink|purple|red|silver|teal"
    r"|turquoise|violet|white|yellow)"
)  # says it anywhere. Not "grey": that is a colour map here
_COLOUR_AFTER_NAME = re.compile(rf"{_COLOUR_WORD.pattern}|(?:dark|light)?gr[ae]y|[rgbcmykw]", re.IGNORECASE)
_OTHER_NUMBERS = re.compile(r"(?:bounds?|levels?|limits?|margins?|ranges?|shape|size)$", re.IGNORECASE)


def _is_literal(node: ast.expr) -> bool:
    """Whether the value stands in the code: a text, a number or a tuple of them, but not one that means no colour."""
    if isinstance(node, (ast.Tuple, ast.List)):
        return bool(node.elts) and all(map(_is_literal, node.elts))
    if isinstance(node, ast.UnaryOp):  # a number with a sign
        return _is_literal(node.operand)
    if isinstance(node, ast.IfExp):
        return _is_literal(node.body) or _is_literal(node.orelse)
    if not isinstance(node, ast.Constant) or isinstance(node.value, bool):  # True is an option, not the number 1
        return False
    return node.value not in (None, "", "transparent")


def _is_rgb(node: ast.Tuple | ast.List) -> bool:
    """``(255, 0, 0)``, but not a shape such as ``(64, 64, 32)``."""
    numbers = [e.value if isinstance(e, ast.Constant) and type(e.value) is int else -1 for e in node.elts]
    return len(numbers) in {3, 4} and all(0 <= number <= 255 for number in numbers) and 255 in numbers


def _last_name(node: ast.AST | None) -> str:
    """``f`` for ``f``, ``x.f`` and the key ``"f"``."""
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Constant):
        return str(node.value)
    return node.id if isinstance(node, ast.Name) else ""


def _named_values(node: ast.AST) -> Iterator[tuple[str, ast.expr]]:
    """The values that ``node`` gives a name: an argument, a variable, an attribute or the key of a table."""
    if isinstance(node, ast.Call):
        yield from ((k.arg or "", k.value) for k in node.keywords)
    elif isinstance(node, ast.Assign):
        yield from ((_last_name(target), node.value) for target in node.targets)
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        yield _last_name(node.target), node.value
    elif isinstance(node, ast.Dict):
        yield from ((_last_name(key), value) for key, value in zip(node.keys, node.values, strict=True))
    elif isinstance(node, ast.arguments):
        positional = [*node.posonlyargs, *node.args]
        yield from (
            (a.arg, d) for a, d in zip(positional[len(positional) - len(node.defaults) :], node.defaults, strict=True)
        )
        yield from ((a.arg, d) for a, d in zip(node.kwonlyargs, node.kw_defaults, strict=True) if d is not None)


def _is_colour_for(name: str, value: ast.expr, *, is_argument: bool) -> bool:
    """Whether ``value`` is a colour, given to something called ``name``. A `background` can also be counts."""
    if is_argument and not re.search("ground", name, re.IGNORECASE):  # pen=3 and pen="d" are colours of pyqtgraph
        return _is_literal(value)
    if isinstance(value, ast.IfExp):
        return any(_is_colour_for(name, one, is_argument=is_argument) for one in (value.body, value.orelse))
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return _is_literal(value) and (is_argument or _COLOUR_AFTER_NAME.fullmatch(value.value) is not None)
    if isinstance(value, (ast.Tuple, ast.List)):
        return _is_literal(value)
    return re.search("colou?r", name, re.IGNORECASE) is not None and _is_literal(value)


def _colours(file: File, node: ast.AST) -> Iterator[ast.AST]:
    """The colours that stand in ``node`` itself."""
    if isinstance(node, ast.JoinedStr):
        text = "".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in node.values)
        if _COLOUR_IN_TEXT.search(text) is not None:
            yield node
    elif isinstance(node, ast.Constant) and isinstance(node.value, str):
        if _COLOUR_IN_TEXT.search(node.value) or _COLOUR_WORD.fullmatch(node.value.lower()):
            yield node
    elif isinstance(node, (ast.Tuple, ast.List)):
        names = [name for name, value in _named_values(next(file.parents(node))) if value is node]
        if _is_rgb(node) and not any(map(_OTHER_NUMBERS.search, names)):
            yield node
    elif isinstance(node, ast.Attribute):
        group = node.value.attr if isinstance(node.value, ast.Attribute) else ""
        if group in {"GlobalColor", "QColorConstants"} and node.attr.lower() != "transparent":
            yield node
    elif isinstance(node, ast.Call):
        name = _last_name(node.func)
        # these may take a role or a position first; what follows the colour elsewhere is a width or the like
        given = node.args[-1:] if name in {"setColor", "setColorAt"} else node.args[:1]
        if _COLOUR_CALL.search(name) is not None:
            yield from filter(_is_literal, given)
    for name, value in _named_values(node):
        if _COLOUR_NAME.search(name) is not None and _is_colour_for(
            name, value, is_argument=isinstance(node, ast.Call)
        ):
            yield value


@file_rule(
    help="In the view, take it from the `Palette` (view/theme.py), which has one for each theme. In the other layers, "
    "name what it means (an enum, such as `Role.WARNING`), and let the view choose the colour.",
    bad=[
        "x = '#ff0000'",
        "x = '#F00'",
        "x = '#80ff0000'",
        "x = f'border: {w}px solid #ff0000'",
        "x = 'rgba(255, 0, 0, 50%)'",
        "x = 'QLabel { color: red; }'",
        "x = f'QLabel {{ background-color:red; margin: {m}px }}'",
        "x = 'border: 1px solid red'",
        "QtGui.QColor('red')",
        "QColor(255, 0, 0)",
        "QColor(0, 0, 0)",
        "QtGui.QColor.fromRgb(255, 0, 0)",
        "QtGui.QPen(QtGui.QColor('red'), 2)",
        "painter.setPen(QtCore.Qt.GlobalColor.red)",
        "painter.setPen(QtGui.QColorConstants.Red)",
        "QtGui.QColor('white' if dark else 'black')",
        "qp.setColor(role, 'red')",
        "gradient.setColorAt(0, 'red')",
        "curve.setSymbolBrush('r')",
        "curve.setSymbolPen((255, 0, 0))",
        "pg.mkPen('r', width=2)",
        "pg.mkPen(color=(255, 0, 0))",
        "plot.plot(x, y, symbolPen='r')",
        "x = 'red'",
        "x = (255, 0, 0)",
        "def f():\n    return [0, 255, 0, 128]",
        "LINE_COLOUR = 'r'",
        "class V:\n    def f(self):\n        self.colour: str = 'grey'",
        "x = {'color': 'grey'}",
        "x = {'color': (0, 0, 0)}",
        "def f(x, colour='grey'): ...",
        "def f(*, pen=(1, 2, 3)): ...",
        "LINE_COLOURS = ('r', 'g')",
        "plot.plot(x, pen='steelblue')",
        "plot.plot(x, pen=3, symbolBrush=None)",
        "plot.plot(x, pen='d')",
        "pg.PlotWidget(background='gainsboro')",
        "MARKER = 'crimson'\nself.edge = 'darkred'",
    ],
    good=[
        "'See #103 and #ff0000.'  # not #ff0000",
        "x = f'QLabel {{ color: {p.text}; background: transparent; border: 1px solid {p.border}; }}'",
        "QtGui.QPen(QtGui.QColor(p.ring), 2.0)",
        "pg.mkPen(p.curve, width=2)",
        "painter.setPen(QtCore.Qt.PenStyle.NoPen)",
        "plot.plot(x, y, pen=None)",
        "option.setUsesPen(True)",
        "x = f'background: qlineargradient(x1:0, stop:0 {p.canvas}, stop:1 {p.sheet})'",
        "x = 'border: 1px solid palette(mid)'",
        "x = 'The dashed line marks the TOF bin, 10 &#215; 20'",
        "pixmap.fill(QtCore.Qt.GlobalColor.transparent)",
        'def f():\n    """Paints it red, #ff0000."""',
        "COLORMAPS = ('viridis', 'grey')\ncolormap = 'grey'",
        "shape = (64, 64, 32)\nx = (1, 2, 255, 7, 8)\ny = (256, 255, 0)",
        "x = 'issue #12'\ny = 'a red line'",
        "class A:\n    background: float = 0.0\nestimate(background=1.5)\nbackground = 'subtract'",
        "LIMITS = (0, 255, 0)\nLABELS = {'background': 'Background', 'colour': 'Colour'}",
        "colour = p.accent\ncolours = {}\ndef f(colour=None, pen=''): ...",
    ],
)
def no_fixed_colour(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans colours that are written in the code instead of taken from the palette."""
    documentation = docstrings(file.tree)
    found = {one for node in ast.walk(file.tree) if node not in documentation for one in _colours(file, node)}
    for node in found:
        if not any(parent in found for parent in file.parents(node)):  # else reported with the outer one
            yield node, f"`{ast.unparse(node)}` is a colour"
