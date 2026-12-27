# SPDX-License-Identifier: Apache-2.0
"""guardlint rule for what a view model gives the view: plain values and display dataclasses, no objects of the model.

``guardlint.toml`` says which layer it is for, as for ``mvvm_rules.py``.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import override

from guardlint import File, file_rule
from mvvm_names import PKG, LocalValues, is_private

_LAYERS = Path(__file__).resolve().parents[1] / "src" / PKG
_Function = (ast.FunctionDef, ast.AsyncFunctionDef)


def _parts(annotation: ast.AST) -> Iterator[ast.AST]:
    """The nodes of an annotation, also of one in quotes."""
    for node in ast.walk(annotation):
        yield node
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip():
            try:
                quoted = ast.parse(node.value.strip(), mode="eval")
            except SyntaxError:  # a text, as in Literal["not found"]
                continue
            yield from _parts(quoted.body)


def _bases(owner: ast.ClassDef) -> list[str]:
    return [re.split(r"[.\[]", ast.unparse(base).partition("[")[0])[-1] for base in owner.bases]


class _Types:
    """Which names in a file stand for a type of the model, or for one that holds an object of the model."""

    def __init__(self, tree: ast.Module, classes: frozenset[str]) -> None:
        """``classes``: the names of the classes that the model defines."""
        self.model = dict[str, str]()  # name in this file -> what to call it in a message
        self._modules = set[str]()
        self._classes = classes
        self._aliases = dict[str, ast.expr]()  # Current = Selection | None
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.asname and "model" in alias.name.split("."):
                        self._modules.add(alias.asname)
            elif isinstance(node, ast.ImportFrom):
                from_model = "model" in (node.module or "").split(".")
                for alias in node.names:
                    if from_model and alias.name in classes:
                        self.model[alias.asname or alias.name] = alias.name
                    elif from_model or alias.name == "model":
                        self._modules.add(alias.asname or alias.name)
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(
                node.value, (ast.Name, ast.Attribute, ast.Subscript, ast.BinOp)
            ):
                self._aliases.update({t.id: node.value for t in node.targets if isinstance(t, ast.Name)})
            elif isinstance(node, ast.AnnAssign) and node.value is not None and isinstance(node.target, ast.Name):
                if "TypeAlias" in ast.unparse(node.annotation):
                    self._aliases[node.target.id] = node.value
            elif isinstance(node, ast.TypeAlias):
                self._aliases[node.name.id] = node.value
        before = -1
        while len(self.model) > before:
            before = len(self.model)
            for name, value in self._aliases.items():
                if kinds := self.in_type(value):
                    self.model.setdefault(name, kinds[0])
            for owner in tree.body:  # a private class with an object of the model in it: the view reaches that too
                if isinstance(owner, ast.ClassDef) and owner.name.startswith("_"):
                    given = [kind for _, _, annotation in _public_members(owner) for kind in self.in_type(annotation)]
                    if given:
                        self.model.setdefault(owner.name, given[0])

    def of_class(self, node: ast.AST) -> str | None:
        """The model's class that ``node`` names: ``Selection`` or ``model.Selection``."""
        if isinstance(node, ast.Name):
            return self.model.get(node.id)
        if isinstance(node, ast.Attribute) and node.attr in self._classes:
            path = ast.unparse(node.value).split(".")
            if path[0] in self._modules or (path[0] == PKG and "model" in path):
                return node.attr
        return None

    def in_type(self, annotation: ast.AST | None) -> list[str]:
        """The model's classes in an annotation."""
        parts = _parts(annotation) if annotation is not None else ()
        return sorted({kind for part in parts if (kind := self.of_class(part)) is not None})

    def given_to_callback(self, annotation: ast.AST | None) -> list[str]:
        """The model's classes that a function of this type is called with: ``Callable[[Selection], None]``."""
        found = list[str]()
        for part in _parts(annotation) if annotation is not None else ():
            if isinstance(part, ast.Name) and part.id in self._aliases:
                found += self.given_to_callback(self._aliases[part.id])
            elif (
                isinstance(part, ast.Subscript)
                and isinstance(part.slice, ast.Tuple)
                and re.search(r"\bCallable$", ast.unparse(part.value))
            ):
                found += self.in_type(part.slice.elts[0])
        return sorted(set(found))


def _annotated_attributes(method: ast.AST) -> Iterator[tuple[ast.AnnAssign, str]]:
    """``self.data: ProjDataset = data``."""
    for node in ast.walk(method):
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Attribute):
            yield node, node.target.attr


def _public_members(owner: ast.ClassDef) -> Iterator[tuple[ast.stmt, str, ast.AST | None]]:
    """The fields and the methods of a class, with the type that says what they give."""
    for member in owner.body:
        if isinstance(member, ast.AnnAssign) and isinstance(member.target, ast.Name):
            if not member.target.id.startswith("_"):
                yield member, member.target.id, member.annotation
        elif isinstance(member, _Function):
            if not member.name.startswith("_"):
                yield member, member.name, member.returns
            for inner, name in _annotated_attributes(member):
                if not name.startswith("_"):
                    yield inner, name, inner.annotation


def _pairs(target: ast.expr, value: ast.expr) -> list[tuple[ast.expr, ast.expr]]:
    """The assignments in ``a, b = 1, 2``, or in ``a, b = both``."""
    if not isinstance(target, (ast.Tuple, ast.List)):
        return [(target, value)]
    if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts):
        return [pair for one, its_value in zip(target.elts, value.elts, strict=True) for pair in _pairs(one, its_value)]
    return [pair for one in target.elts for pair in _pairs(one, value)]


def _trees(layer: str) -> dict[str, ast.Module]:
    """The files of ``layer``, by the name of their module."""
    return {
        ".".join([PKG, *path.relative_to(_LAYERS).with_suffix("").parts]).removesuffix(".__init__"): ast.parse(
            path.read_text(encoding="utf-8")
        )
        for path in sorted((_LAYERS / layer).rglob("*.py"))
    }


def _model_classes() -> frozenset[str]:
    return frozenset(
        node.name
        for tree in _trees("model").values()
        for node in tree.body
        if isinstance(node, ast.ClassDef) and not is_private(node.name)
    )


def _givers(classes: frozenset[str]) -> tuple[set[str], set[str]]:
    """Full names of the values and of the functions of the package that give an object of the model."""
    values, functions = set[str](), set[str]()
    for module, tree in (*_trees("model").items(), *_trees("viewmodel").items()):
        types = _Types(tree, classes)
        if ".model" in module:  # there the classes are not imported, but defined or used by name
            types.model.update({name: name for name in classes})
        for scope, body in (
            (module, tree.body),
            *((f"{module}.{c.name}", c.body) for c in tree.body if isinstance(c, ast.ClassDef)),
        ):
            is_enum = scope.rpartition(".")[2] in classes and any(
                isinstance(c, ast.ClassDef) and scope.endswith(f".{c.name}") and "Enum" in _bases(c) for c in tree.body
            )
            for node in body:
                if isinstance(node, _Function):
                    if types.in_type(node.returns) and not node.name.startswith("__"):
                        is_property = any(ast.unparse(d).endswith("property") for d in node.decorator_list)
                        (values if is_property else functions).add(f"{scope}.{node.name}")
                    values.update(
                        f"{scope}.{name}"
                        for inner, name in _annotated_attributes(node)
                        if types.in_type(inner.annotation)
                    )
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    if types.in_type(node.annotation):
                        values.add(f"{scope}.{node.target.id}")
                elif isinstance(node, ast.Assign) and is_enum:
                    values.update(f"{scope}.{t.id}" for t in node.targets if isinstance(t, ast.Name))
    return values, functions


_CLASSES = _model_classes()
_VALUES, _FUNCTIONS = _givers(_CLASSES)


class _ModelObjects(LocalValues):
    """Which expressions of a file are an object of the model, or hold one: by the types of the package, by the
    annotations of this file, and through its local variables."""

    def __init__(self, file: File, types: _Types) -> None:
        self._types = types
        self._typed = {
            file.node(use)
            for use in file.uses
            if use.certain and (use.name in _VALUES or (use.is_call and use.name in _FUNCTIONS))
        }
        self._own = dict[ast.AST, set[str]]()  # of each class in this file: what gives an object of the model
        self._class_of = dict[ast.AST, ast.ClassDef]()
        self._functions = {
            node.name for node in file.tree.body if isinstance(node, _Function) and types.in_type(node.returns)
        }
        for owner in (node for node in ast.walk(file.tree) if isinstance(node, ast.ClassDef)):
            self._class_of.update(dict.fromkeys(ast.walk(owner), owner))
            own = self._own[owner] = set[str]()
            for node in ast.walk(owner):
                if isinstance(node, _Function) and types.in_type(node.returns):
                    own.add(node.name)
                elif isinstance(node, ast.AnnAssign) and types.in_type(node.annotation):
                    target = node.target
                    own.add(target.attr if isinstance(target, ast.Attribute) else ast.unparse(target))
        super().__init__(file)
        before = -1
        while sum(map(len, self._own.values())) > before:  # self._shown = data, for later uses of self._shown
            before = sum(map(len, self._own.values()))
            for node in self._class_of:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        for one, value in _pairs(target, node.value):
                            if isinstance(one, ast.Attribute) and ast.unparse(one.value) == "self" and self.has(value):
                                self._own[self._class_of[node]].add(one.attr)
            self.follow()

    @override
    def starts_with(self, argument: ast.arg) -> bool:
        return bool(self._types.in_type(argument.annotation))

    @override
    def has(self, node: ast.AST) -> bool:
        if node in self._typed or self._types.of_class(node) is not None:
            return True
        match node:
            case ast.Name():
                return self.is_known(node)
            case ast.Attribute(value=ast.Name(id="self"), attr=name):
                owner = self._class_of.get(node)
                return owner is not None and name in self._own[owner]
            case ast.Subscript(value=inner) | ast.Starred(value=inner) | ast.NamedExpr(value=inner):
                return self.has(inner)
            case ast.IfExp(body=one, orelse=other):
                return self.has(one) or self.has(other)
            case ast.BoolOp(values=several) | ast.Tuple(elts=several) | ast.List(elts=several) | ast.Set(elts=several):
                return any(map(self.has, several))
            case ast.Dict(keys=keys, values=several):
                return any(self.has(one) for one in (*keys, *several) if one is not None)
            case ast.GeneratorExp(elt=one) | ast.ListComp(elt=one) | ast.SetComp(elt=one):
                return self.has(one)
            case ast.DictComp(key=key, value=one):
                return self.has(key) or self.has(one)
            case ast.Lambda(body=one):
                return self.has(one)
            case ast.Call():
                return self._is_given_by(node)
            case _:
                return False

    def _is_given_by(self, call: ast.Call) -> bool:
        name = ast.unparse(call.func)
        if isinstance(call.func, ast.Subscript) and self._types.in_type(call.func.slice):
            return True  # Observed[Selection | None](None)
        if self._types.of_class(call.func) is not None or name in self._functions:
            return True  # Selection(...)
        if isinstance(call.func, ast.Attribute) and self.has(call.func) and name.startswith("self."):
            return True  # self._current()
        # what a container or a class is made with, it holds: Observed(Mode.A), ChoiceOptions.from_enum(Mode), tuple(x)
        keeps = re.fullmatch(
            r"([\w.]*\.)?([A-Z]\w*(\[.*\])?(\.from_\w+)?|replace|copy|list|tuple|dict|set|frozenset)", name
        )
        return keeps is not None and any(map(self.has, (*call.args, *(k.value for k in call.keywords))))


@file_rule(
    uses=sorted(_VALUES | _FUNCTIONS),
    unknown=False,
    help="Return a display dataclass, a plain value or text (as `DisplayImage` and `AxisRow`), and make this "
    "one private. A test can look at those too.",
    bad=[
        f"from {PKG}.model import Selection\nclass V:\n    @property\n    def selection(self) -> Selection: ...",
        f"from {PKG}.model import SliceImage\nclass V:\n    image: Observed[SliceImage | None] = Observed(None)",
        f"from {PKG}.model import SliceMode\nclass V:\n    mode: Observed[SliceMode] = Observed(SliceMode.SINOGRAM)",
        f"from {PKG}.model import SliceImage\nclass V:\n    image = Observed[SliceImage | None](None)",
        f"from {PKG}.model import SliceMode\nMODES = ChoiceOptions.from_enum(SliceMode)",
        f"from {PKG}.model import SliceMode\nclass V:\n    mode = Observed(SliceMode.SINOGRAM)",
        f"from {PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset):\n        self.data = data",
        (
            "from .model.dataset import ProjDataset as D\n"
            "class V:\n    def __init__(self, d: 'D') -> None:\n        self.data: D = d"
        ),
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    def __init__(self):\n"
            "        self._dataset: ProjDataset | None = None\n    def show(self):\n        self.dataset = self._dataset"
        ),
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset):\n"
            "        self.name, self.data = data.info.name, data"
        ),
        f"from {PKG} import model\nclass V:\n    @property\n    def selection(self) -> model.Selection: ...",
        f"import {PKG}.model as m\nclass V:\n    selection: m.Selection | None = None",
        f"from {PKG}.model import Selection\nCurrent = Selection | None\nclass V:\n    def current(self) -> Current: ...",
        f"from {PKG}.model import Selection\ntype Current = Selection | None\nclass V:\n    def current(self) -> Current: ...",
        (
            f"from {PKG}.model import Selection\nfrom collections.abc import Callable\n"
            "class V:\n    def __init__(self, on_change: Callable[[Selection], None]) -> None: ..."
        ),
        (
            f"from {PKG}.model import Selection\nfrom collections.abc import Callable\nSink = Callable[[Selection], None]\n"
            "class V:\n    def subscribe(self, sink: Sink | None) -> None: ..."
        ),
        f"from {PKG}.model import Selection\ndef current() -> Selection: ...",
        (
            f"from {PKG}.model import SliceImage\nclass _Rendered:\n    image: SliceImage\n"
            "class V:\n    rendered: Observed[_Rendered | None] = Observed(None)"
        ),
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset):\n"
            "        sel = data.info\n        self.info = sel"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    def show(self, all: list[Selection]):\n"
            "        for one in all:\n            self.last = one"
        ),
        (
            f"from {PKG}.model import ProjDataInfo, Selection\nclass V:\n    def show(self, info: ProjDataInfo):\n"
            "        self.current = Selection.initial(info)"
        ),
        f"from {PKG}.model import Selection\nclass Shown(Selection): ...",
    ],
    good=[
        (
            f"from {PKG}.model import Selection\nclass V:\n    def _current(self) -> Selection: ...\n"
            "    def __init__(self) -> None:\n        self._selection: Selection | None = None"
        ),
        f"from {PKG}.model import SliceImage\ndef describe(image: SliceImage) -> str: ...",
        f"from {PKG}.model import SliceImage\nclass _Rendered:\n    image: SliceImage",
        f"from {PKG}.model import StirCheck\nclass Service(Protocol):\n    def test(self) -> StirCheck: ...",
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset):\n"
            "        self.name, self._data = data.info.name, data\n        self.lo = data.info.min_tof"
        ),
        (
            f"from {PKG}.model import ProjDataset\nfrom collections.abc import Callable\n"
            "class V:\n    def __init__(self, open_file: Callable[[str], ProjDataset]) -> None:\n        self._open = open_file"
        ),
        (
            f"from {PKG}.model import Selection, SliceMode\nclass V:\n    def show(self, sel: Selection):\n"
            "        self.is_sinogram = sel.slice_mode is SliceMode.SINOGRAM\n        self.mode = sel.slice_mode.name"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    def show(self, sel: Selection):\n"
            "        self.text = describe(sel)\n        self.all = [describe(one) for one in (sel, sel)]"
        ),
        (
            f"from {PKG}.model import Selection\nclass _Helper:\n    def current(self) -> Selection: ...\n"
            "class V:\n    def __init__(self) -> None:\n        self._helper = _Helper()"
        ),
        f"from {PKG}.model import Selection\ndef _current() -> Selection: ...",
    ],
)
def no_model_through_viewmodel(file: File) -> Iterator[tuple[ast.stmt, str]]:
    """Bans a view model that gives the view an object of the model, or a function that takes one."""
    types = _Types(file.tree, _CLASSES)
    objects = _ModelObjects(file, types)
    found = dict[tuple[int, str], tuple[ast.stmt, str]]()  # one finding for each name, with the first message

    def add(where: ast.stmt, name: str, what: str) -> None:
        if not name.rpartition(".")[2].startswith("_"):
            found.setdefault((where.lineno, name), (where, f"`{name}` gives the view {what} of the model"))

    def add_function(function: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> None:
        for kind in types.in_type(function.returns):
            add(function, name, f"a `{kind}`")
        for argument in (a for a in ast.walk(function.args) if isinstance(a, ast.arg)):
            for kind in types.given_to_callback(argument.annotation):
                add(function, name.removesuffix(".__init__"), f"a `{kind}`, through `{argument.arg}`,")

    def add_values(body: list[ast.stmt], owner: str) -> None:
        """OPTIONS = ChoiceOptions.from_enum(Mode), or mode = Observed(Mode.A)."""
        for node in body:
            if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                if not owner and not isinstance(node.value, ast.Call):
                    continue  # an alias
                for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                    for one, value in _pairs(target, node.value):
                        if isinstance(one, ast.Name) and objects.has(value):
                            add(node, f"{owner}{one.id}", "an object")

    for node in file.tree.body:
        if isinstance(node, _Function):
            add_function(node, node.name)
    add_values(file.tree.body, "")
    for owner in (node for node in ast.walk(file.tree) if isinstance(node, ast.ClassDef)):
        if owner.name.startswith("_") or "Protocol" in _bases(owner):
            continue  # a service that a view model is given, and the view never sees
        for base in owner.bases:
            if kind := types.of_class(base):
                add(owner, owner.name, f"a `{kind}`")
        for where, name, annotation in _public_members(owner):
            for kind in types.in_type(annotation):
                add(where, f"{owner.name}.{name}", f"a `{kind}`")
        add_values(owner.body, f"{owner.name}.")
        for method in owner.body:
            if not isinstance(method, _Function):
                continue
            if method.name == "__init__" or not method.name.startswith("_"):
                add_function(method, f"{owner.name}.{method.name}")
            for node in ast.walk(method):
                if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        for one, value in _pairs(target, node.value):
                            if (
                                isinstance(one, ast.Attribute)
                                and ast.unparse(one.value) == "self"
                                and objects.has(value)
                            ):
                                add(node, f"{owner.name}.{one.attr}", "an object")
    yield from found.values()
