# SPDX-License-Identifier: Apache-2.0
"""guardlint rules that keep calculations and number formats out of the view: it shows what its view model worked out.

As for ``mvvm_rules.py``, ``guardlint.toml`` says which layer they are for.
"""

import ast
import re
from collections.abc import Iterator
from itertools import pairwise
from typing import override

from guardlint import File, Use, file_rule, rule
from mvvm_names import PKG, VM, LocalValues, is_reached_from_view_model, public_names, view_models

# numpy calls with which a view only hands an array on to Qt
_HAND_OVER = frozenset({"ascontiguousarray", "asarray"})

# how a view may use numpy: to hand an array on to Qt, and to name a type
_NUMPY_TYPE = re.compile(
    r"typing\..*|u?(int|byte|short|long|longlong)(c|p|\d*)|(float|complex|bool|str|bytes)\d*_?|half|single|double|void"
    r"|ndarray|dtype|generic|number|(signed|unsigned)?integer|(complex)?floating|inexact|newaxis|nan|inf|pi"
)


@file_rule(
    help="Compute it in model/ or viewmodel/, where a test needs no window, and bind to the result. For drawing alone, "
    "such as a shadow, say so in an exception on that line.",
    bad=[
        "import numpy as np\ndef f(im):\n    return np.log1p(im)",
        "from numpy import nanmax\nnanmax([1])",
        "import numpy\nx = numpy.linalg.norm([1])",
        "import numpy as np\ndef f(rows):\n    return list(map(np.log1p, rows))",
        "import numpy as np\ndef f(im):\n    return np.ndarray.min(im)",
        "from numpy import linalg as la\nla.norm([1])",
        "import numpy.linalg as la\nla.norm([1])",
        "import numpy as np\ndef f(im):\n    return np.uint8(im)",
    ],
    good=[
        "import numpy as np\ndef f(img, im):\n    img.setImage(np.ascontiguousarray(im))",
        "import numpy as np\nimport numpy.typing as npt\ndef f(x: npt.NDArray[np.float32]) -> np.ndarray: ...",
        "import numpy as np\ndef f(im):\n    return np.asarray(im, np.float32), im.astype(np.uint8)",
        "import numpy as np\ndef f(x: np.typing.NDArray[np.ubyte]):\n    return x is np.nan, x[:, np.newaxis]",
        "from numpy import float32\nfrom numpy.typing import NDArray\ndef f(x: NDArray[float32]): ...",
    ],
)
def no_numpy_maths_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans computing with numpy in the view. One finding for each statement, which names what it uses."""
    names = dict[str, str]()  # in this file -> below numpy
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.partition(".")[0] == "numpy" and alias.name != "numpy.typing":
                    names[alias.asname or "numpy"] = alias.name.partition(".")[2] if alias.asname else ""
        elif isinstance(node, ast.ImportFrom) and re.match(r"numpy(\.(?!typing$)|$)", node.module or ""):
            below = (node.module or "").partition(".")[2]
            names.update({a.asname or a.name: f"{below}.{a.name}".strip(".") for a in node.names})
    used = dict[ast.AST, list[str]]()
    for node in ast.walk(file.tree):
        if not isinstance(node, (ast.Name, ast.Attribute)) or isinstance(next(file.parents(node)), ast.Attribute):
            continue  # the longest name only: `np.linalg.norm`, not the `np.linalg` in it
        root, _, rest = ast.unparse(node).partition(".")
        if root not in names or not re.fullmatch(r"[\w.]*", rest):
            continue
        name = f"{names[root]}.{rest}".strip(".")
        around = next(file.parents(node))
        is_called = isinstance(around, ast.Call) and around.func is node
        if name and name not in _HAND_OVER and (is_called or not _NUMPY_TYPE.fullmatch(name)):
            where = next(p for p in (node, *file.parents(node)) if isinstance(p, ast.stmt))
            if any(isinstance(inside, ast.stmt) for inside in ast.iter_child_nodes(where)):
                where = node  # in the head of a function or a loop, which holds many statements
            used.setdefault(where, []).append(name)
    for where, found in used.items():
        yield where, f"the view computes with numpy: {', '.join(dict.fromkeys(found))}"


_ARRAY_MATHS = frozenset(
    [
        "argmax",
        "argmin",
        "argsort",
        "clip",
        "conj",
        "cumprod",
        "cumsum",
        "dot",
        "max",
        "mean",
        "min",
        "prod",
        "ptp",
        "round",
        "std",
        "sum",
        "trace",
        "var",
    ]
)
_NUMBER_MATHS = frozenset({"abs", "divmod", "max", "min", "pow", "round", "sum"})
_SAME_VALUES = frozenset(
    {"filter", "float", "int", "iter", "list", "map", "next", "reversed", "set", "sorted", "tuple", "zip"} | _HAND_OVER
)
_STATISTICS = [
    "erf",
    "erfc",
    "exp",
    "exp2",
    "expm1",
    "fsum",
    "gamma",
    "lgamma",
    "log",
    "log10",
    "log1p",
    "log2",
    "prod",
    "sumprod",
]
_DRAWING_MATHS = [
    "acos",
    "asin",
    "atan",
    "atan2",
    "ceil",
    "cos",
    "cosh",
    "degrees",
    "dist",
    "fabs",
    "floor",
    "fmod",
    "hypot",
    "modf",
    "radians",
    "sin",
    "sinh",
    "sqrt",
    "tan",
    "tanh",
    "trunc",
]
# not `isfinite` and the like, which only ask
_MATHS = [f"math.{name}" for name in (*_DRAWING_MATHS, *_STATISTICS)]
_ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.MatMult)


class _ViewModelValues(LocalValues):
    """Which expressions of a file hold what a view model gave it, such as ``im.data[0]`` after ``im = self.vm.image``.

    By type, so also in a function that is given a ``TofProfile``. It does not follow a value that goes through an
    attribute of a widget or a call of another function."""

    def __init__(self, file: File) -> None:
        self._members = {file.node(use) for use in file.uses if use.certain and use.name.startswith(f"{PKG}.")}
        self._view_models = view_models(file.tree)
        super().__init__(file)

    @override
    def has(self, node: ast.AST) -> bool:
        """Whether ``node`` is a value from a view model, or is worked out from one."""
        if node in self._members or (
            isinstance(node, ast.expr) and is_reached_from_view_model(node, *self._view_models)
        ):
            return True
        if isinstance(node, ast.Name):
            return self.is_known(node)
        if isinstance(node, (ast.Attribute, ast.Subscript, ast.Starred)):
            return self.has(node.value)
        if isinstance(node, ast.BinOp):
            return self.has(node.left) or self.has(node.right)
        if isinstance(node, ast.UnaryOp):
            return not isinstance(node.op, ast.Not) and self.has(node.operand)
        if isinstance(node, ast.IfExp):
            return self.has(node.body) or self.has(node.orelse)
        if isinstance(node, (ast.BoolOp, ast.Tuple, ast.List, ast.Set)):
            return any(map(self.has, node.values if isinstance(node, ast.BoolOp) else node.elts))
        if isinstance(node, (ast.GeneratorExp, ast.ListComp, ast.SetComp)):
            return self.has(node.elt)
        if isinstance(node, ast.NamedExpr):
            return self.has(node.value)
        if isinstance(node, ast.Compare):  # (im.data > 0).sum()
            return any(map(self.has, (node.left, *node.comparators)))
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Attribute):  # im.data.copy(), or np.asarray(im.data)
                return self.has(node.func) or (node.func.attr in _HAND_OVER and any(map(self.has, node.args)))
            if isinstance(node.func, ast.Name) and node.func.id in _SAME_VALUES | _NUMBER_MATHS:
                return any(map(self.has, node.args))
        return False


def _is_joined(node: ast.expr) -> bool:
    """Whether ``+`` puts this together, instead of adding it up: a text or a list."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _is_joined(node.left) or _is_joined(node.right)
    is_text = isinstance(node, ast.Constant) and isinstance(node.value, str)
    return is_text or isinstance(node, (ast.JoinedStr, ast.List, ast.Tuple))


@file_rule(
    uses=[
        *public_names("viewmodel", members=True),
        *_MATHS,
    ],
    unknown=False,
    help="Give the view model a property with the result, where a test needs no window. A view may lay out its own "
    "widgets, but what it is given it only shows.",
    bad=[
        "def f(vm: 'ViewerViewModel'):\n    return vm.pane.image.data.min()",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        im = self.vm.image\n        return (im.data - 1) * 2",
        "def f(vm: 'ViewerViewModel'):\n    profile = vm.tof_profile\n    return sum(profile.y) / len(profile.y)",
        f"from {PKG}.viewmodel import TofProfile\ndef f(profile: TofProfile):\n    return max(profile.y)",
        f"from {PKG}.viewmodel import DisplayImage\ndef f(im: DisplayImage):\n    return im.data.mean()",
        VM + "def f(vm: ViewerViewModel):\n    x, w = vm.image.x0, 3\n    return x + w",
        "import math\ndef f(vm: 'ViewerViewModel'):\n    return [math.sqrt(v) for v in vm.tof_profile.y]",
        "def f(vm: 'ViewerViewModel'):\n    n = 0\n    for i, v in enumerate(vm.tof_profile.y):\n        n += v",
        "def f(vm: 'ViewerViewModel'):\n    if (levels := vm.levels) is not None:\n        return -levels[0]",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data\n    def g():\n        return data * 2",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data.copy()\n    data *= 2",
        "import numpy as np\ndef f(vm: 'ViewerViewModel'):\n    return np.asarray(vm.image.data).min()",
        "from numpy import ascontiguousarray\ndef f(vm: 'ViewerViewModel'):\n    return ascontiguousarray(vm.image.data) * 2",
        "from math import sqrt as root\ndef f(vm: 'ViewerViewModel'):\n    return root(vm.tof_profile.y[0])",
        "def f(vm: 'ViewerViewModel'):\n    return (vm.image.data > 0).sum()",
        "def f(vm: 'ViewerViewModel'):\n    return sum(map(abs, vm.tof_profile.y)), max(set(vm.tof_profile.y))",
        "def f(vm: 'ViewerViewModel'):\n    levels = None\n    if vm.image:\n        levels = vm.levels\n    return levels[1] - 1",
    ],
    good=[
        "def f(vm: 'ViewerViewModel', curve):\n    curve.setData(list(vm.tof_profile.y), len(vm.tof_profile.y))",
        "def f(box):\n    return max(box.width(), 8) + 2 * box.margin",
        "import math\ndef f(vm: 'ViewerViewModel'):\n    return math.isfinite(vm.tof_profile.reference)",
        "def f(vm: 'ViewerViewModel'):\n    return 'Open ' + vm.title, f'{vm.title}: ' + vm.status",
        "def f(vm: 'ViewerViewModel'):\n    for i, row in enumerate(vm.rows):\n        print(i + 1, row)",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data\n    def g(data):\n        return data + 1",
        "def f(vm: 'ViewerViewModel'):\n    return vm.title + ' - ' + vm.status, vm.names + ['other']",
        "def f(vm: 'ViewerViewModel', box):\n    x = vm.fps\n    print(x)\n    x = box.width()\n    return x + 2",
        "def f(vm: 'ViewerViewModel'):\n    for v in vm.rows:\n        print(v)\n    return map(lambda v: v + 1, (1, 2))",
        "def f(vm: 'ViewerViewModel', label):\n    width = label.width_of(vm.title)\n    return width + 8",
    ],
)
def no_data_maths_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans calculating with the values that the view is given by its view model."""
    from_view_model = _ViewModelValues(file).has
    of_math = {file.node(use) for use in file.uses if use.name.startswith("math.") and use.is_call}
    found = dict[ast.AST, str]()
    for node in ast.walk(file.tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, _ARITHMETIC):
            is_maths = not (_is_joined(node.left) or _is_joined(node.right)) and from_view_model(node)
        elif isinstance(node, ast.UnaryOp):
            is_maths = isinstance(node.op, ast.USub) and from_view_model(node.operand)
        elif isinstance(node, ast.AugAssign):
            is_maths = isinstance(node.op, _ARITHMETIC) and not _is_joined(node.value)
            is_maths = is_maths and (from_view_model(node.value) or from_view_model(node.target))
        elif isinstance(node, ast.Call):
            on, _, name = ast.unparse(node.func).rpartition(".")
            values = [*node.args, *(k.value for k in node.keywords)]
            if isinstance(node.func, ast.Attribute) and name in _ARRAY_MATHS and from_view_model(node.func.value):
                is_maths = True
            else:
                is_maths = (not on and name in _NUMBER_MATHS) or node in of_math
                is_maths = is_maths and any(map(from_view_model, values))
        else:
            continue
        if is_maths:
            found[node] = f"the view calculates `{ast.unparse(node)}` with what the view model gave it"
    for node, message in found.items():
        if not any(parent in found for parent in file.parents(node)):
            yield node, message


@rule(
    uses=["statistics", *(f"math.{name}" for name in _STATISTICS)],
    unknown=False,
    help="Compute it in model/ or viewmodel/, where a test needs no window, and bind to the result.",
    bad=[
        "import statistics",
        "from statistics import mean",
        "import math\ndef f(x):\n    return math.log1p(x)",
        "from math import fsum as total\ntotal([1])",
    ],
    good=["import math\nmath.cos(math.pi) + math.hypot(3, 4) + math.ceil(1.5)"],
)
def no_statistics_in_view(use: Use) -> Iterator[str]:
    """Bans the functions of Python that are for data, not for drawing."""
    yield f"`{use.name}` is for data"


_DIGITS = re.compile(r"\.[\d{]|[,_defgEFGn%]$")  # in a format: not a width or an alignment, as in f"{label:<12}"


@file_rule(
    uses=[f"PySide6.QtCore.QLocale.{name}" for name in ("toString", "toCurrencyString", "formattedDataSize")]
    + ["locale.format_string", "locale.currency", "locale.str"],
    unknown=False,
    help="Show text that the view model made (viewmodel/formatting.py), so that a number looks the same everywhere.",
    bad=[
        "def f(label, x):\n    label.setText(f'{x:.3g}')",
        "f'{1000:,}'",
        "f'{x:.{digits}f}'",
        "'{:.2f}'.format(1.0)",
        "'%.2f' % x",
        "def f(x):\n    return format(x, '.3g')",
        "def f(x, spec):\n    return format(x, spec)",
        "def f(x):\n    return str(round(x, 2))",
        "def f(x):\n    return str(round(x))",
        "def f(x):\n    return f'{round(x, ndigits=1)}'",
        "from PySide6 import QtCore\nQtCore.QLocale().toString(1.5)",
        "from PySide6.QtCore import QLocale\ndef f(here: QLocale):\n    return here.toString(1.5, 'f', 2)",
        "import locale\nlocale.format_string('%.2f', 1.5)",
    ],
    good=[
        "def f(label, lo, hi):\n    label.setText(f'{lo} - {hi}')",
        "f'{size}px'",
        "f'padding: {w:.1f}px'",
        "'width: %dpx' % size",
        "x = 7 % 2",
        "def f(label, width):\n    return f'{label:<{width}} {label:>12}', '%s' % label, '{:>8}'.format(label)",
        "def f(w, date):\n    return round(w), round(w, None), f'{round(w)}px', format(w, '>8'), format(w), date.toString()",
    ],
)
def no_number_format_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans choosing the digits of a number in the view."""
    for use in file.uses:
        yield use, f"`{use.text}` chooses the digits of a number"
    sizes = {  # of a style sheet: {w:.1f}px
        value
        for text in ast.walk(file.tree)
        if isinstance(text, ast.JoinedStr)
        for value, after in pairwise(text.values)
        if isinstance(after, ast.Constant) and re.match(r"p[xt]\b", str(after.value))
    }
    for node in ast.walk(file.tree):
        if node in sizes:
            continue
        if isinstance(node, ast.FormattedValue) and isinstance(node.format_spec, ast.JoinedStr):
            parts = [p.value if isinstance(p, ast.Constant) else "{" for p in node.format_spec.values]
            if _DIGITS.search("".join(map(str, parts))):
                yield node, f"the digits of `{ast.unparse(node.value)}` are chosen here"
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            if isinstance(node.left.value, str) and re.search(r"%[-+ #0-9.*]*[defgEFG](?!p[xt]\b)", node.left.value):
                yield node, "the digits of a number are chosen here"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            text = node.func.value.value if isinstance(node.func.value, ast.Constant) else None
            if isinstance(text, str) and re.search(r"\{[^{}]*:[^{}]*[,defgEFGn%]\}", text):
                yield node, "the digits of a number are chosen here"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.args:
            name, more = node.func.id, [*node.args[1:], *(k.value for k in node.keywords)]
            if name == "round" and more and not (isinstance(more[0], ast.Constant) and more[0].value is None):
                yield node, f"the digits of `{ast.unparse(node.args[0])}` are chosen here"
            elif name == "format" and more:
                spec = more[0].value if isinstance(more[0], ast.Constant) else "{"
                if spec == "{" or _DIGITS.search(str(spec)):
                    yield node, f"the digits of `{ast.unparse(node.args[0])}` are chosen here"
            elif name == "str" and re.fullmatch(r"round\([^,]*\)", one := ast.unparse(node.args[0])):
                yield node, f"the digits of `{one}` are chosen here"  # with a number of digits it is reported itself
