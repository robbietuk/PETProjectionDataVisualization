# SPDX-License-Identifier: Apache-2.0
"""guardlint rules that keep calculations and number formats out of the view: it shows what its view model worked out.

As for ``mvvm_rules.py``, ``guardlint.toml`` says which layer they are for.
"""

import ast
import operator
import re
from collections.abc import Iterator
from itertools import pairwise

from guardlint import File, Use, file_rule, rule
from mvvm_names import (
    PKG,
    VM,
    LocalValues,
    is_reached_from_view_model,
    member_types,
    names_below,
    public_names,
    view_models,
)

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
    used = dict[ast.AST, list[str]]()
    for node, name in names_below(file, "numpy"):
        around = next(file.parents(node))
        is_called = isinstance(around, ast.Call) and around.func is node
        if name not in _HAND_OVER and (is_called or not _NUMPY_TYPE.fullmatch(name)):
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
_MATHS = [*(f"math.{name}" for name in (*_DRAWING_MATHS, *_STATISTICS)), "itertools.accumulate"]
_ORDER = (ast.Lt, ast.LtE, ast.Gt, ast.GtE)  # `==` and `is` also ask which one it is, as for a chosen row
_ARITHMETIC = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow, ast.MatMult)


class _ViewModelValues(LocalValues):
    """Which expressions of a file hold what a view model gave it, such as ``im.data[0]`` after ``im = self.vm.image``.

    By type, so also in a function that is given a ``TofProfile``. It does not follow a value that goes through an
    attribute of a widget or a call of another function."""

    def __init__(self, file: File) -> None:
        self._members = {file.node(use) for use in file.uses if use.certain and use.name.startswith(f"{PKG}.")}
        self._view_models = view_models(file.tree)
        super().__init__(file)

    def has(self, node: ast.AST) -> bool:
        """Whether ``node`` is a value from a view model, or is worked out from one."""
        if node in self._members or (
            isinstance(node, ast.expr) and is_reached_from_view_model(node, *self._view_models)
        ):
            return True
        if isinstance(node, ast.Name):
            return self.is_known(node) or self._is_given_to_a_lambda(node)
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

    def _is_given_to_a_lambda(self, name: ast.Name) -> bool:
        """Whether ``map`` or ``filter`` gives it, as ``v`` in ``filter(lambda v: v > 100, profile.y)``."""
        for around in self._file.parents(name):
            if isinstance(around, ast.Lambda) and name.id in (names := [a.arg for a in around.args.args]):
                match next(self._file.parents(around)):
                    case ast.Call(func=ast.Name(id="map" | "filter"), args=[first, *given]) if first is around:
                        index = names.index(name.id)
                        return index < len(given) and self.has(given[index])
                return False
        return False


def _members_that_are(annotation: str) -> frozenset[str]:
    """The members of the view model that every class with a member of that name declares as this."""
    expression = re.compile(rf"({annotation})( \| None)?")
    return frozenset(name for name, types in _MEMBERS.items() if all(map(expression.fullmatch, types)))


_MEMBERS = member_types("viewmodel")
_TEXTS = _members_that_are("str")
_LISTS_OF_TEXTS = _members_that_are(r"str|(tuple|list|frozenset|set|Sequence)\[str(, (str|\.\.\.))*\]")
_TABLES_OF_TEXTS = _members_that_are(r"(tuple|list)\[tuple\[str(, str)*\](, \.\.\.)?\]")
_JOINED = _members_that_are(r"str|(tuple|list)\[.*\]")

# what gives a text: methods of `str` (not `center`, which a rectangle has too), and of widgets
_OF_TEXT = frozenset(
    [
        "capitalize",
        "casefold",
        "format",
        "join",
        "ljust",
        "lower",
        "lstrip",
        "removeprefix",
        "removesuffix",
        "rjust",
        "rstrip",
        "strip",
        "swapcase",
        "title",
        "upper",
        "zfill",
    ]
)
_OF_WIDGETS = frozenset(
    [
        "accessibleName",
        "cleanText",
        "currentText",
        "displayText",
        "elidedText",
        "itemText",
        "placeholderText",
        "selectedText",
        "statusTip",
        "tabText",
        "text",
        "toHtml",
        "toPlainText",
        "toolTip",
        "windowTitle",
    ]
)


class _Joined(LocalValues):
    """Which expressions of a file are a text, a list or a tuple, so that ``+`` puts them together instead of adding
    them up."""

    def __init__(self, file: File, values: _ViewModelValues) -> None:
        self._values = values
        super().__init__(file)

    def starts_with(self, argument: ast.arg) -> bool:
        return argument.annotation is not None and ast.unparse(argument.annotation).strip("'\"") == "str"

    def has(self, node: ast.AST) -> bool:
        match node:
            case ast.Constant(value=str()) | ast.JoinedStr() | ast.List() | ast.Tuple():
                return True
            case ast.Name():
                return self.is_known(node)
            case ast.BinOp(left=left, op=ast.Add(), right=right):
                return self.has(left) or self.has(right)
            case ast.IfExp(body=one, orelse=other):
                return self.has(one) and self.has(other)
            case ast.BoolOp(values=several):
                return all(map(self.has, several))
            case ast.NamedExpr(value=inner):
                return self.has(inner)
            case ast.Attribute(attr=name):
                return name in _JOINED and self._values.has(node)
            case ast.Subscript(value=ast.Attribute(attr=name)):
                return name in _LISTS_OF_TEXTS and self._values.has(node)
            case ast.Call(func=ast.Name(id=name)):
                return name in {"str", "repr", "format", "list", "tuple", "sorted"}
            case ast.Call(func=ast.Attribute(attr=name)):
                return name in _OF_TEXT | _OF_WIDGETS or (name in _TEXTS and self._values.has(node))
            case _:
                return False

    def has_part(self, value: ast.expr, index: int, count: int) -> bool:
        return self.has_each(value)

    def has_each(self, items: ast.expr) -> bool:
        return isinstance(items, ast.Attribute) and items.attr in _LISTS_OF_TEXTS

    def has_part_of_each(self, items: ast.expr, index: int, count: int) -> bool:
        return isinstance(items, ast.Attribute) and items.attr in _TABLES_OF_TEXTS


class _Sorted(LocalValues):
    """Which expressions of a file are values of a view model that the view has sorted. Not texts: sorted, those are
    only a list in the order of the alphabet."""

    def __init__(self, file: File, values: _ViewModelValues, texts: _Joined) -> None:
        self._values, self._texts = values, texts
        self._in_place = {  # values.sort()
            (node.func.value.id, scope)
            for node in ast.walk(file.tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "sort"
            if isinstance(node.func.value, ast.Name)
            for scope in values.scopes_of(node)
        }
        super().__init__(file)

    def has(self, node: ast.AST) -> bool:
        match node:
            case ast.Name(id=name):
                in_place = (name, next(self._values.scopes_of(node))) in self._in_place
                return self.is_known(node) or (in_place and self._values.has(node))
            case ast.Call(func=ast.Name(id="sorted"), args=[items, *_]):
                return self._values.has(items) and not self._texts.has_each(items)
            case ast.Call(func=ast.Name(id="list" | "tuple" | "reversed" | "iter"), args=[items]):
                return self.has(items)
            case ast.NamedExpr(value=inner):
                return self.has(inner)
            case _:
                return False

    def has_part(self, value: ast.expr, index: int, count: int) -> bool:
        return False

    def has_each(self, items: ast.expr) -> bool:
        return False


class _Ranks(LocalValues):
    """Whether an index is worked out or written here, as in ``ordered[n // 2]``, and not the row that was clicked."""

    def has(self, node: ast.AST) -> bool:
        match node:
            case ast.Name(id=name):
                return name.isupper() or self.is_known(node)
            case ast.IfExp(body=body, orelse=other):
                return self.has(body) and self.has(other)
            case ast.Call(func=ast.Name(), args=args):  # int(0.9 * n)
                return any(map(self.has, args))
            case _:
                return isinstance(node, (ast.BinOp, ast.UnaryOp, ast.Constant, ast.Slice))

    def has_part(self, value: ast.expr, index: int, count: int) -> bool:
        return False

    def has_each(self, items: ast.expr) -> bool:
        return False


class _Numbers(LocalValues):
    """Which expressions of a file are a number that is written there, such as ``limit`` after ``limit = 100``."""

    def has(self, node: ast.AST) -> bool:
        match node:
            case ast.Constant(value=value):
                return isinstance(value, (int, float))
            case ast.Name(id=name):
                return name.isupper() or self.is_known(node)
            case ast.Attribute(value=on, attr=name):
                return name.isupper() or ast.unparse(on) == "math"
            case ast.UnaryOp(operand=inner):
                return self.has(inner)
            case ast.BinOp(left=left, right=right):
                return self.has(left) and self.has(right)
            case ast.Call(func=ast.Name(id="float" | "int"), args=[given]):
                return isinstance(given, ast.Constant) or self.has(given)
            case _:
                return False


_WITH_PROFILE = "def f(vm: 'ViewerViewModel', box):\n    profile = vm.tof_profile\n    "
_DECISIONS = [
    "return profile.y[0] > 100",
    "return 100 <= profile.y[0]",
    "return not profile.y[0] < -1.5",
    "return 0 < profile.y[0] < 100",
    "return profile.y[0] > profile.y[1]",
    "if profile.y[0] > 100:\n        box.show()",
    "box.setVisible(vm.fps >= 8)",
    "return 'many' if profile.y[0] > LIMIT else 'few'",
    "return profile.y[0] > self.LIMIT",
    "limit = 100\n    return profile.y[0] > limit",
    "first = float(profile.y[0])\n    return first > float('1e3')",
    "return any(v > 100 for v in profile.y)",
    "return [v for v in profile.y if v > 100]",
    "return list(filter(lambda v: v > 100, profile.y))",
    "return list(map(lambda n, v: v > 100, (1, 2), profile.y))[0]",
    "for v in profile.y:\n        while v > 100:\n            box.show()",
    "return max(profile.y) > 100",
]
_PICKS = [  # a median, a percentile, the lowest
    "return sorted(profile.y)[len(profile.y) // 2]",
    "return sorted(profile.y)[0]",
    "return sorted(profile.y, reverse=True)[-1]",
    "return sorted(profile.y)[1:-1]",
    "return sorted(v for v in profile.y)[int(len(profile.y) * 0.9)]",
    "return list(sorted(profile.y))[3]",
    "middle = len(profile.y) // 2\n    return sorted(profile.y)[middle]",
    "return sorted(profile.y)[MIDDLE]",
    "middle = len(profile.y) // 2 if profile.y else 0\n    return sorted(profile.y)[middle]",
    "ordered = sorted(profile.y)\n    return ordered[len(ordered) // 2]",
    "return (ordered := sorted(profile.y))[len(ordered) // 2]",
    "ordered = list(profile.y)\n    ordered.sort()\n    return ordered[len(ordered) // 2]",
    "lowest, *_, highest = sorted(profile.y)",
    "return sorted(profile.y).pop()",
    "return next(iter(sorted(profile.y)))",
]
_SUMS = [
    "import itertools\n    return list(itertools.accumulate(profile.y))",
    "return box.y + vm.image.y0",  # the `y` of a profile is a tuple, the one of a widget is not
    "return box.rect().center() + vm.image.x0",
]
_ONLY_SHOWN = [
    "return profile.y[0], profile is None, not profile, profile.y[0] == 0, vm.level_mode is LevelMode.LOCKED",
    "return box.width() > 100, len(box.tiles) > 3, box.LIMIT > 8",
    "while len(box.tiles) < vm.count:\n        box.add_tile()",
    "return len(vm.rows) > 1, 'a' in vm.rows",
    "for i, row in enumerate(vm.rows):\n        box.addWidget(row, i, 1 if i > 3 else 0)",
    "for row in sorted(vm.rows, key=str):\n        print(row[0], row)",
    "rows = sorted(vm.rows)\n    return rows[box.currentIndex()], rows[box.item(0).row()]",
    "row = box.item(0).row()\n    return sorted(vm.rows)[row]",
    "row = box.currentRow() if box.isVisible() else -1\n    return sorted(vm.rows)[row]",
    "row = 0\n    row = box.currentRow()\n    return sorted(vm.rows)[row]",
    "def last():\n        row = -1\n        return row\n    row = box.currentRow()\n    return sorted(vm.rows)[row]",
    "return sorted(vm.bound_names)[0], sorted(vm.context)[:3]",
    "return sorted([box.width(), 3])[0]",
    "return list(map(lambda n, v: (n > 1, v), (1, 2), profile.y))",
    "ordered = list(profile.y)\n    return ordered[0]",
    "x = 100\n    x = box.width()\n    return profile.y[0] > x",
]
_JOINS = [
    "return vm.title + vm.status",
    "return vm.status + box.text()",
    "return box.toolTip() + vm.status",
    "return vm.status + str(vm.fps)",
    "return vm.status + how(box)",
    "return (vm.error or vm.status) + vm.title",
    "how = ' (frozen)' if vm.playing else ''\n    return vm.status + how",
    "how = vm.stir_status\n    return how + vm.title",
    "text = vm.status\n    text += vm.title\n    return text",
    "text = ''\n    for name in vm.context:\n        text += name\n    return text",
    "return [name + value for name, value in vm.metrics]",
    "return vm.context[0] + vm.context[1]",
    "return vm.context + box.names",
    "return '\\n'.join(vm.context) + vm.status.strip() + vm.title.upper()",
    "def inner(name: str):\n        return name + vm.image.unknown\n    return inner",
]


@file_rule(
    uses=[
        *public_names("viewmodel", members=True),
        *_MATHS,
    ],
    unknown=False,
    help="Give the view model a property with the result, or a flag for a decision (`vm.can_play`), where a test needs "
    "no window. A view may lay out its own widgets, but what it is given it only shows.",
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
        *(_WITH_PROFILE + line for line in (*_DECISIONS, *_PICKS, *_SUMS)),
        f"from {PKG}.viewmodel import TofProfile\ndef f(profile: TofProfile):\n    return profile.y[0] > 100",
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
        *(_WITH_PROFILE + line for line in (*_ONLY_SHOWN, *_JOINS)),
    ],
)
def no_data_maths_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans calculating with, and deciding by, the values that the view is given by its view model."""
    values, numbers = _ViewModelValues(file), _Numbers(file).has
    joined = _Joined(file, values)
    from_view_model, is_joined = values.has, joined.has
    is_sorted, picks_by_rank = _Sorted(file, values, joined).has, _Ranks(file).has
    of_math = {file.node(use) for use in file.uses if use.name in _MATHS and use.is_call}
    found = dict[ast.AST, str]()
    for node in ast.walk(file.tree):
        if isinstance(node, ast.BinOp) and isinstance(node.op, _ARITHMETIC):
            is_maths = not (is_joined(node.left) or is_joined(node.right)) and from_view_model(node)
        elif isinstance(node, ast.Compare):
            # not `len(tiles) < vm.count`, which lays out the widgets
            sides = [node.left, *node.comparators]
            is_maths = any(isinstance(op, _ORDER) for op in node.ops) and any(map(from_view_model, sides))
            is_maths = is_maths and all(from_view_model(side) or numbers(side) for side in sides)
        elif isinstance(node, ast.Subscript):
            is_maths = isinstance(node.ctx, ast.Load) and is_sorted(node.value) and picks_by_rank(node.slice)
        elif isinstance(node, ast.Assign):  # lowest, *_ = sorted(profile.y)
            parts = [
                part for target in node.targets if isinstance(target, (ast.Tuple, ast.List)) for part in target.elts
            ]
            is_maths = any(isinstance(part, ast.Starred) for part in parts) and is_sorted(node.value)
        elif isinstance(node, ast.UnaryOp):
            is_maths = isinstance(node.op, ast.USub) and from_view_model(node.operand)
        elif isinstance(node, ast.AugAssign):
            is_maths = isinstance(node.op, _ARITHMETIC) and not (is_joined(node.value) or is_joined(node.target))
            is_maths = is_maths and (from_view_model(node.value) or from_view_model(node.target))
        elif isinstance(node, ast.Call):
            on, _, name = ast.unparse(node.func).rpartition(".")
            arguments = [*node.args, *(k.value for k in node.keywords)]
            if isinstance(node.func, ast.Attribute) and name in _ARRAY_MATHS and from_view_model(node.func.value):
                is_maths = True
            elif isinstance(node.func, ast.Attribute) and name == "pop" and is_sorted(node.func.value):
                is_maths = all(map(picks_by_rank, arguments))
            elif not on and name == "next" and any(map(is_sorted, node.args[:1])):
                is_maths = True
            else:
                is_maths = (not on and name in _NUMBER_MATHS) or node in of_math
                is_maths = is_maths and any(map(from_view_model, arguments))
        else:
            continue
        if is_maths:
            does = "decides" if isinstance(node, ast.Compare) else "calculates"
            found[node] = f"the view {does} `{ast.unparse(node)}` with what the view model gave it"
    for node, message in found.items():
        if not any(parent in found for parent in file.parents(node)):
            yield node, message


# what a view may use of `operator`: what gets something, or asks which one it is
_NO_OPERATION = frozenset(
    [
        "attrgetter",
        "concat",
        "contains",
        "eq",
        "is_",
        "is_none",
        "is_not",
        "is_not_none",
        "itemgetter",
        "methodcaller",
        "ne",
        "not_",
        "truth",
    ]
)
_OPERATIONS = [f"operator.{name}" for name in sorted({*operator.__all__} - _NO_OPERATION)]


@rule(
    uses=["statistics", *_OPERATIONS, "functools.reduce", *(f"math.{name}" for name in _STATISTICS)],
    unknown=False,
    help="Compute it in model/ or viewmodel/, where a test needs no window, and bind to the result.",
    bad=[
        "import statistics",
        "from statistics import mean",
        "import math\ndef f(x):\n    return math.log1p(x)",
        "from math import fsum as total\ntotal([1])",
        "import operator\ndef f(a, b):\n    return operator.sub(a, b)",
        "import operator as op\ndef f(a, b):\n    return op.gt(a, b)",
        "from operator import mul\ndef f(a, b):\n    return list(map(mul, a, b))",
        "from operator import sub as less\ndef f(a, b):\n    return less(a, b)",
        "import functools\ndef f(a):\n    return functools.reduce(max, a)",
        "from functools import reduce\ndef f(a):\n    return reduce(lambda x, y: x + y, a)",
        "from functools import reduce as fold\ndef f(a):\n    return fold(max, a)",
    ],
    good=[
        "import math\nmath.cos(math.pi) + math.hypot(3, 4) + math.ceil(1.5)",
        "import operator\ndef f(rows):\n    return sorted(rows, key=operator.attrgetter('name'))",
        "from operator import itemgetter\ndef f(rows):\n    return sorted(rows, key=itemgetter(0))",
        "import functools\nfrom functools import partial\nfunctools.partial(partial(print, 1), 2)",
    ],
)
def no_statistics_in_view(use: Use) -> Iterator[str]:
    """Bans the functions of Python that are for data, not for drawing."""
    yield f"`{use.name}` is for data"


# ---- numbers and texts ------------------------------------------------------------------------------------------

_TO_NUMBER = frozenset({"float", "int", "complex", "Decimal", "Fraction"})
_TO_NUMBER_OF_QT = frozenset(  # of a QLocale, and of pyqtgraph
    [
        "toDouble",
        "toFloat",
        "toInt",
        "toLong",
        "toLongLong",
        "toShort",
        "toUInt",
        "toULong",
        "toULongLong",
        "toUShort",
        "siEval",
        "siParse",
    ]
)
_ABOUT_TEXT = frozenset({"count", "find", "index", "rfind", "rindex"})  # methods of a text that give a number
_SEARCHES = frozenset({"findall", "finditer", "fullmatch", "match", "search", "split", "sub"})  # of `re`
_SAME_TEXTS = frozenset({"dict", "filter", "iter", "list", "next", "reversed", "sorted", "str", "tuple"})


class _ShownTexts(LocalValues):
    """Which expressions of a file are a text from a widget or the view model, or a part of one. Not a text that a
    function is given: it can be anything, such as the name of a colour."""

    def __init__(self, file: File) -> None:
        self._values = _ViewModelValues(file)
        super().__init__(file)

    def has(self, node: ast.AST) -> bool:
        match node:
            case ast.Name():
                return self.is_known(node)
            case ast.Attribute(attr=name):
                return name in _TEXTS | _LISTS_OF_TEXTS | _TABLES_OF_TEXTS and self._values.has(node)
            case ast.Subscript(value=inner) | ast.NamedExpr(value=inner) | ast.FormattedValue(value=inner):
                return self.has(inner)
            case ast.Starred(value=inner) | ast.GeneratorExp(elt=inner) | ast.ListComp(elt=inner):
                return self.has(inner)
            case ast.BinOp(left=left, op=ast.Add(), right=right):
                return self.has(left) or self.has(right)
            case ast.IfExp(body=one, orelse=other):
                return self.has(one) or self.has(other)
            case ast.BoolOp(values=several) | ast.JoinedStr(values=several):
                return any(map(self.has, several))
            case ast.Call(func=ast.Attribute(attr="join"), args=[inner]):
                return self.has(inner)
            case ast.Call(func=ast.Name(id=name), args=given):
                return name in _SAME_TEXTS | _SEARCHES and any(map(self.has, given))
            case ast.Call(func=ast.Attribute(value=on, attr=name), args=given):
                if name in _OF_WIDGETS:
                    return True
                return (name not in _ABOUT_TEXT and self.has(on)) or (name in _SEARCHES and any(map(self.has, given)))
            case _:
                return False


@file_rule(
    uses=public_names("viewmodel", members=True),
    unknown=False,
    help="Ask the view model for the number itself. What a user has typed goes through `parse_number` of the view "
    "model, or into a command of it.",
    bad=[
        *(
            f"def f(vm: 'ViewerViewModel', label, box):\n    {line}"
            for line in [
                "return float(label.text())",
                "return int(label.text())",
                "return int(box.currentText(), 16)",
                "return float(label.text().split()[0])",
                "return float(label.text().removesuffix(' MBq').replace(',', ''))",
                "text = label.text().strip()\n    return float(text)",
                "return float(box.toPlainText()[2:])",
                "name, value = label.text().split(':')\n    return float(value)",
                "name, _, value = label.text().partition(':')\n    return float(value)",
                "return [float(part) for part in label.text().split(',')]",
                "for part in label.text().split(','):\n        print(int(part))",
                "return list(map(float, label.text().split()))",
                "return float(f'{label.text()}e3')",
                "return float(label.text() or 0)",
                "return float(label.text() + 'e3')",
                "return complex(label.toolTip())",
                "return int(''.join(c for c in label.text() if c.isdigit()))",
                "return float(dict(vm.metrics)['mean'])",
                "return float(vm.status.split()[1])",
                "status = vm.status\n    return int(status[-1])",
                "return [float(value) for name, value in vm.metrics]",
            ]
        ),
        "import re\ndef f(label):\n    return float(re.search(r'[0-9.]+', label.text())[0])",
        "import re\ndef f(label):\n    if found := re.match(r'(.*) MBq', label.text()):\n        return float(found.group(1))",
        "import re\nNUMBER = re.compile('[0-9]+')\ndef f(label):\n    return [int(n) for n in NUMBER.findall(label.text())]",
        "from PySide6 import QtCore\ndef f(label):\n    return QtCore.QLocale().toDouble(label.text())",
        "import pyqtgraph as pg\ndef f(label):\n    return pg.siEval(label.text())",
        f"from {PKG}.viewmodel import PixelReadout\ndef f(label: PixelReadout):\n    return float(label.text())",
    ],
    good=[
        "def f(label, box):\n    return float(label.value()), int(box.width()), float('nan'), int('ff', 16)",
        "def f(label, room, width):\n    text = label.text()\n    return int(len(text) * room / width), text[: int(room)]",
        "def f(label):\n    return int(label.text().find(' ')), len(label.text()), label.text() == '1'",
        "def f(colour: str):\n    return [int(colour[i : i + 2], 16) for i in (0, 2, 4)]",
        "def f(vm: 'ViewerViewModel', box):\n    return float(vm.tof_profile.y[0]), int(vm.fps), str(vm.status)",
        f"from {PKG}.viewmodel import parse_number\ndef f(edit):\n    return parse_number(edit.text().strip())",
        "def f(label, box):\n    text = label.text()\n    text = box.width()\n    return int(text)",
    ],
)
def no_number_from_text_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans reading a number back from a text that is shown in the view."""
    is_shown = _ShownTexts(file).has
    for node in ast.walk(file.tree):
        match node:
            case ast.Call(func=ast.Name(id="map"), args=[ast.Name(id=name), *given]) if name in _TO_NUMBER:
                pass
            case ast.Call(func=ast.Name(id=name), args=given) if name in _TO_NUMBER:
                pass
            case ast.Call(func=ast.Attribute(attr=name), args=given) if name in _TO_NUMBER | _TO_NUMBER_OF_QT:
                pass
            case _:
                continue
        if any(map(is_shown, given)):
            yield node, f"`{ast.unparse(node)}` reads a number back from a text"


# a unit of a style sheet; not %, which a percentage for the window has too
_SIZE = re.compile(r"(px|pt|em|ex)\b")


def _pieces(node: ast.expr) -> Iterator[ast.expr]:
    """What a text is put together of, from left to right: with ``+``, and in an f-string."""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        yield from _pieces(node.left)
        yield from _pieces(node.right)
    elif isinstance(node, ast.JoinedStr):
        yield from node.values
    else:
        yield node


def _sizes(tree: ast.Module) -> set[ast.AST]:
    """The numbers of a style sheet, with a unit right behind them: ``w`` in ``f"{w:.1f}px"``."""
    return {
        inside
        for text in ast.walk(tree)
        if isinstance(text, (ast.JoinedStr, ast.BinOp))
        for piece, after in pairwise(_pieces(text))
        if isinstance(after, ast.Constant) and isinstance(after.value, str) and _SIZE.match(after.value)
        for inside in ast.walk(piece)
    }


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
        "f'{x:.1f} em'",
        "f'{x:.1f}emission'",
        "'%.1femission' % x",
        "'{:.1f}emission'.format(x)",
        "'padding: {:.1f}px; {:.1f} counts'.format(w, x)",
        "f'{w:.1f}em, {x:.1f} counts'",
        "f'{x:.1f}%'",
        "str(round(x)) + ' em'",
    ],
    good=[
        "def f(label, lo, hi):\n    label.setText(f'{lo} - {hi}')",
        "f'{size}px'",
        *(
            text.replace("px", unit)
            for unit in ("px", "pt", "em", "ex")
            for text in [
                "f'padding: {w:.1f}px'",
                "f'padding: {w:.1f}px {h:.2f}px;'",
                "'padding: %.1fpx' % w",
                "'padding: {:.1f}px'.format(w)",
                "'padding: {w:.1f}px; margin: {:.2f}px'.format(h, w=w)",
                "'padding: ' + format(w, '.1f') + 'px;'",
                "'padding: ' + str(round(w)) + 'px'",
                "str(round(w, 1)) + 'px'",
                "f'padding: {round(w, 1)}px'",
                "f'padding: {w:.1f}' + 'px'",
            ]
        ),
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
    sizes = _sizes(file.tree)
    for node in ast.walk(file.tree):
        if node in sizes:
            continue
        if isinstance(node, ast.FormattedValue) and isinstance(node.format_spec, ast.JoinedStr):
            parts = [p.value if isinstance(p, ast.Constant) else "{" for p in node.format_spec.values]
            if _DIGITS.search("".join(map(str, parts))):
                yield node, f"the digits of `{ast.unparse(node.value)}` are chosen here"
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            if isinstance(node.left.value, str) and re.search(
                r"%[-+ #0-9.*]*[defgEFG](?!(px|pt|em|ex)\b)", node.left.value
            ):
                yield node, "the digits of a number are chosen here"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            text = node.func.value.value if isinstance(node.func.value, ast.Constant) else None
            if isinstance(text, str) and re.search(r"\{[^{}]*:[^{}]*[,defgEFGn%]\}(?!(px|pt|em|ex)\b)", text):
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
