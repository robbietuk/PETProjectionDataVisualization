# SPDX-License-Identifier: Apache-2.0
"""guardlint rule for what a view model gives the view: plain values and display dataclasses, no objects of the model.

``guardlint.toml`` says which layer it is for, as for ``mvvm_rules.py``.
"""

import ast
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Self

from guardlint import File, file_rule
from mvvm_names import KEEPS_MEMORY, PART_OF_MEMORY, PKG, LocalValues, is_private

_LAYERS = Path(__file__).resolve().parents[1] / "src" / PKG
_Function = (ast.FunctionDef, ast.AsyncFunctionDef)


def _parts(annotation: ast.AST) -> Iterator[ast.AST]:
    """The nodes of an annotation, also of one in quotes."""
    for node in ast.walk(annotation):
        yield node
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip():
            try:
                quoted = ast.parse(node.value.strip(), mode="eval")
            except (SyntaxError, ValueError, MemoryError, RecursionError):  # a text, as in Literal["not found"]
                continue
            yield from _parts(quoted.body)


def _last(name: ast.AST) -> str:
    """``Callable`` of ``typing.Callable``."""
    return ast.unparse(name).rpartition(".")[2]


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
            elif sys.version_info >= (3, 12) and isinstance(node, ast.TypeAlias):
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

    def plain(self, annotation: ast.expr) -> ast.expr:
        """``annotation`` without quotes, an alias, ``| None`` and what is around the type of a field."""
        for _ in range(10):  # enough for real code, and a type can be a part of itself
            match annotation:
                case ast.Constant(value=str(text)) if len(list(_parts(annotation))) > 1:
                    annotation = ast.parse(text.strip(), mode="eval").body
                case ast.Name(id=name) if name in self._aliases:
                    annotation = self._aliases[name]
                case ast.BinOp(left=one, op=ast.BitOr(), right=ast.Constant(value=None)):
                    annotation = one
                case ast.Subscript(value=outer, slice=inner) if _last(outer) in {
                    "Observed",
                    "Final",
                    "Optional",
                    "ClassVar",
                }:
                    annotation = inner
                case _:
                    break
        return annotation

    def in_type(self, annotation: ast.AST | None) -> list[str]:
        """The model's classes in an annotation."""
        parts = _parts(annotation) if annotation is not None else ()
        return sorted({kind for part in parts if (kind := self.of_class(part)) is not None})

    def given_to_callback(self, annotation: ast.AST | None, seen: frozenset[str] = frozenset()) -> list[str]:
        """The model's classes that a function of this type is called with: ``Callable[[Selection], None]``. ``seen``:
        the aliases that this one is a part of, because a type can be a part of itself."""
        found = list[str]()
        for part in _parts(annotation) if annotation is not None else ():
            if isinstance(part, ast.Name) and part.id in self._aliases and part.id not in seen:
                found += self.given_to_callback(self._aliases[part.id], seen | {part.id})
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


_TABLES = {"dict", "Mapping", "MutableMapping", "defaultdict", "OrderedDict"}


@dataclass(frozen=True)
class _Type:
    """The type of an expression, as an annotation says it, with what the names in that file stand for."""

    annotation: ast.expr
    types: _Types

    def is_of_model(self) -> bool:
        return bool(self.types.in_type(self.annotation))

    def _of(self, annotation: ast.expr) -> Self:
        return replace(self, annotation=annotation)

    def _inside(self) -> tuple[str, list[ast.expr]]:
        """``dict`` and its two types, for ``dict[str, int] | None``."""
        plain = self.types.plain(self.annotation)
        if not isinstance(plain, ast.Subscript):
            return "", []
        return _last(plain.value), plain.slice.elts if isinstance(plain.slice, ast.Tuple) else [plain.slice]

    def item(self, index: ast.expr) -> Self | None:
        """Of ``x[index]``."""
        name, inside = self._inside()
        if name in _TABLES and len(inside) == 2:
            return self._of(inside[1])
        if isinstance(index, ast.Slice):
            return self
        if name == "tuple" and isinstance(index, ast.Constant) and isinstance(index.value, int):
            return self.part(index.value, len(inside))
        return self.each()

    def part(self, index: int, count: int) -> Self | None:
        """Of the target ``index`` when the value is unpacked into ``count``."""
        name, inside = self._inside()
        if name == "tuple" and not (len(inside) == 2 and isinstance(inside[1], ast.Constant)):
            return self._of(inside[index]) if len(inside) == count and -count <= index < count else None
        return self.each()

    def each(self) -> Self | None:
        """Of ``one`` in ``for one in x``."""
        name, inside = self._inside()
        if name == "tuple" and not (len(inside) == 2 and isinstance(inside[1], ast.Constant)):
            return None
        return self._of(inside[0]) if inside and name != "Callable" else None

    def called(self, method: str) -> Self | None:
        """Of ``x()``, or of ``x.get()`` and the like on a table."""
        name, inside = self._inside()
        if not method:
            return self._of(inside[1]) if name == "Callable" and len(inside) == 2 else None
        if name not in _TABLES or len(inside) != 2:
            return None
        key, value = inside
        whole = {
            "get": value,
            "pop": value,
            "setdefault": value,
            "keys": ast.Subscript(ast.Name("list"), key),
            "values": ast.Subscript(ast.Name("list"), value),
            "items": ast.Subscript(ast.Name("list"), ast.Subscript(ast.Name("tuple"), ast.Tuple([key, value]))),
        }.get(method)
        return None if whole is None else self._of(whole)


def _members(body: list[ast.stmt], types: _Types) -> tuple[dict[str, _Type], dict[str, _Type]]:
    """What a module or a class has with an annotation: its values, and what its functions return."""
    values, functions = dict[str, _Type](), dict[str, _Type]()
    for node in body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            values[node.target.id] = _Type(node.annotation, types)
        elif isinstance(node, _Function):
            values.update({name: _Type(inner.annotation, types) for inner, name in _annotated_attributes(node)})
            if node.returns is not None:
                is_property = any(ast.unparse(d).endswith("property") for d in node.decorator_list)
                (values if is_property else functions)[node.name] = _Type(node.returns, types)
    return values, functions


def _of_package(classes: frozenset[str]) -> tuple[dict[str, _Type], dict[str, _Type]]:
    """The same for all of the model and the view model, by full names."""
    values, functions = dict[str, _Type](), dict[str, _Type]()
    for module, tree in (*_trees("model").items(), *_trees("viewmodel").items()):
        types = _Types(tree, classes)
        if module.split(".")[1] == "model":  # there the classes are not imported, but defined or used by name
            types.model.update({name: name for name in classes})
        scopes = [(module, tree.body)]
        for owner in (node for node in tree.body if isinstance(node, ast.ClassDef)):
            scopes.append((f"{module}.{owner.name}", owner.body))
            if "Enum" in _bases(owner):  # its members are objects of the class
                names = [
                    t.id for n in owner.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)
                ]
                values.update({f"{module}.{owner.name}.{name}": _Type(ast.Name(owner.name), types) for name in names})
        for scope, body in scopes:
            for found, given in zip((values, functions), _members(body, types), strict=True):
                found.update({f"{scope}.{name}": kind for name, kind in given.items() if not name.startswith("__")})
    return values, functions


_CLASSES = _model_classes()
_VALUES, _FUNCTIONS = _of_package(_CLASSES)


def _names_an_array(kind: _Type) -> bool:
    return any(
        isinstance(part, (ast.Name, ast.Attribute)) and _last(part) in {"NDArray", "ndarray"}
        for part in _parts(kind.types.plain(kind.annotation))
    )


# the arrays that an object of the model holds or gives: often its cached data, and not a copy
_ARRAYS = {
    name
    for name, kind in (*_VALUES.items(), *_FUNCTIONS.items())
    if name.startswith(f"{PKG}.model.") and len(name.split(".")) == 5 and _names_an_array(kind)  # of a class
}

# what these are called with, they hold: Observed(Mode.A), ChoiceOptions.from_enum(Mode), tuple(x), field(default=Mode.A)
_KEEPS = re.compile(
    r"([\w.]*\.)?(Observed|ChoiceOptions(\.\w+)?|field|partial|replace|copy|deepcopy|cast"
    r"|list|tuple|dict|set|frozenset|sorted|reversed|iter|next|min|max|filter|zip|enumerate)(\[.*\])?"
)


class _ModelObjects(LocalValues):
    """Which expressions of a file are an object of the model, or hold one: by the types of the package, by the
    annotations of this file, and through its local variables."""

    COUNTS_IF_REUSED = True

    def __init__(self, file: File, types: _Types) -> None:
        self._types = types
        self._typed = dict[ast.AST, _Type]()
        for use in file.uses:
            kind = _FUNCTIONS.get(use.name) if use.is_call else _VALUES.get(use.name)
            if use.certain and kind is not None:
                self._typed[file.node(use)] = kind
        self._values, self._functions = _members(file.tree.body, types)
        self._own = dict[ast.AST, tuple[dict[str, _Type], dict[str, _Type]]]()  # the same of each class in this file
        self._class_of = dict[ast.AST, ast.ClassDef]()
        self._inferred = set[tuple[ast.AST, str]]()  # (class, attribute): without an annotation
        for owner in (node for node in ast.walk(file.tree) if isinstance(node, ast.ClassDef)):
            self._class_of.update(dict.fromkeys(ast.walk(owner), owner))
            self._own[owner] = _members(owner.body, types)
        self._variables = dict[tuple[ast.AST, str], _Type]()  # (function, name): with an annotation
        for function in (node for node in ast.walk(file.tree) if isinstance(node, _Function)):
            for node in ast.walk(function):
                if isinstance(node, ast.arg) and node.annotation is not None:
                    self._variables[function, node.arg] = _Type(node.annotation, types)
                elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    self._variables[function, node.target.id] = _Type(node.annotation, types)
        self._tables = dict[tuple[ast.AST | None, str], ast.Dict | ast.DictComp]()  # names = {Mode.A: "a"}
        self._looking_at = set[ast.AST]()
        super().__init__(file)
        before = -1
        while len(self._inferred) > before:  # self._shown = data, for later uses of self._shown
            before = len(self._inferred)
            for node, owner in self._class_of.items():
                if isinstance(node, ast.Assign):
                    given = [one for target in node.targets for one in self.given(target, node.value)]
                    self._inferred.update((owner, one.attr) for one in given if isinstance(one, ast.Attribute))
            self.follow()

    def follow(self) -> None:
        if not self._tables:
            for node in ast.walk(self._file.tree):
                if isinstance(node, ast.Assign) and isinstance(node.value, (ast.Dict, ast.DictComp)):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            in_class = next(self._file.parents(node)) is self._class_of.get(node)
                            self._tables[self._class_of.get(node) if in_class else self._scope[node], target.id] = (
                                node.value
                            )
                        elif isinstance(target, ast.Attribute) and ast.unparse(target.value) == "self":
                            self._tables[self._class_of.get(node), target.attr] = node.value
        super().follow()

    def given(self, target: ast.expr, value: ast.expr) -> list[ast.expr]:
        """The targets in ``target = value`` that get an object of the model."""
        if not isinstance(target, (ast.Tuple, ast.List)):
            return [target] if self.has(value) else []
        if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts):
            pairs = zip(target.elts, value.elts, strict=True)
            return [found for one, its_value in pairs for found in self.given(one, its_value)]
        return [one for index, one in enumerate(target.elts) if self.has_part(value, index, len(target.elts))]

    def _type_of(self, node: ast.AST) -> _Type | None:
        """The type of ``node``, where an annotation says it."""
        if node in self._typed:
            return self._typed[node]
        match node:
            case ast.Name(id=name):
                if self._is_of_a_lambda(node):
                    return None
                known = (self._variables.get((scope, name)) for scope in self.scopes_of(node))
                return next((kind for kind in known if kind is not None), self._values.get(name))
            case ast.Attribute(value=ast.Name(id="self" | "cls"), attr=name):
                owner = self._class_of.get(node)
                return self._own[owner][0].get(name) if owner is not None else None
            case ast.Subscript(value=inner, slice=index):
                kind = self._type_of(inner)
                return kind.item(index) if kind is not None else None
            case ast.NamedExpr(value=inner):
                return self._type_of(inner)
            case ast.Call(func=ast.Name(id=name)) if name in self._functions:
                return self._functions[name]
            case ast.Call(func=ast.Attribute(value=ast.Name(id="self" | "cls"), attr=name)):
                owner = self._class_of.get(node)
                if owner is not None and name in self._own[owner][1]:
                    return self._own[owner][1][name]
        if isinstance(node, ast.Call):
            if (kind := self._type_of(node.func)) is not None:
                return kind.called("")
            if isinstance(node.func, ast.Attribute) and (kind := self._type_of(node.func.value)) is not None:
                return kind.called(node.func.attr)
        return None

    def _table(self, node: ast.expr) -> ast.Dict | ast.DictComp | None:
        """The table that ``node`` is, or that this function, one around it or this class gives that name."""
        match node:
            case ast.Dict() | ast.DictComp():
                return node
            case ast.Name(id=name):
                for scope in self.scopes_of(node):
                    if (scope, name) in self._tables:
                        return self._tables[scope, name]
                    if isinstance(scope, _Function) and any(
                        isinstance(a, ast.arg) and a.arg == name for a in ast.walk(scope.args)
                    ):
                        return None
                return None
            case ast.Attribute(value=ast.Name(id="self" | "cls"), attr=name):
                return self._tables.get((self._class_of.get(node), name))
            case _:
                return None

    def _in_table(self, node: ast.expr) -> bool | None:
        """Whether the values of a table in this file are objects of the model. None if ``node`` is not a table."""
        table = self._table(node)
        if table is None or table in self._looking_at:  # made from itself: a = {"x": a["x"]}
            return None if table is None else False
        self._looking_at.add(table)
        try:
            return any(map(self.has, table.values if isinstance(table, ast.Dict) else [table.value]))
        finally:
            self._looking_at.remove(table)

    def starts_with(self, argument: ast.arg) -> bool:
        return bool(self._types.in_type(argument.annotation))

    def has_part(self, value: ast.expr, index: int, count: int) -> bool:
        kind = self._type_of(value)
        part = kind.part(index, count) if kind is not None else None
        return part.is_of_model() if part is not None else self.has(value)

    def has_each(self, items: ast.expr) -> bool:
        kind = self._type_of(items)
        each = kind.each() if kind is not None else None
        return each.is_of_model() if each is not None else self.has(items)

    def has_part_of_each(self, items: ast.expr, index: int, count: int) -> bool:
        if isinstance(items, ast.Call) and isinstance(items.func, ast.Attribute) and items.func.attr == "items":
            in_table = self._in_table(items.func.value)
            if in_table is not None and index == 1:
                return in_table
        kind = self._type_of(items)
        each = kind.each() if kind is not None else None
        part = each.part(index, count) if each is not None else None
        return part.is_of_model() if part is not None else self.has_each(items)

    def has(self, node: ast.AST) -> bool:
        if self._types.of_class(node) is not None:
            return True
        if (kind := self._type_of(node)) is not None:
            return kind.is_of_model()
        match node:
            case ast.Name():
                return self.is_known(node)
            case ast.Attribute(value=ast.Name(id="self"), attr=name):
                return (self._class_of.get(node), name) in self._inferred
            case ast.Subscript(value=inner):
                in_table = self._in_table(inner)
                return self.has(inner) if in_table is None else in_table
            case ast.Starred(value=inner) | ast.NamedExpr(value=inner) | ast.Await(value=inner):
                return self.has(inner)
            case ast.IfExp(body=one, orelse=other):
                return self.has(one) or self.has(other)
            case ast.BoolOp(op=ast.And(), values=several):
                return self.has(several[-1])
            case ast.BoolOp(values=several) | ast.Tuple(elts=several) | ast.List(elts=several) | ast.Set(elts=several):
                return any(map(self.has, several))
            case ast.Dict(keys=keys, values=several):
                return any(self.has(one) for one in (*keys, *several) if one is not None)
            case ast.GeneratorExp(elt=one) | ast.ListComp(elt=one) | ast.SetComp(elt=one) | ast.Lambda(body=one):
                return self.has(one)
            case ast.DictComp(key=key, value=one):
                return self.has(key) or self.has(one)
            case ast.Call():
                return self._is_given_by(node)
            case _:
                return False

    def _is_given_by(self, call: ast.Call) -> bool:
        if self._types.of_class(call.func) is not None:
            return True  # Selection(...)
        if isinstance(call.func, ast.Subscript) and self._types.in_type(call.func.slice):
            return True  # Observed[Selection | None](None)
        if isinstance(call.func, ast.Attribute) and call.func.attr in {"get", "pop", "values"}:
            return bool(self._in_table(call.func.value))
        keeps = _KEEPS.fullmatch(ast.unparse(call.func)) is not None
        return keeps and any(map(self.has, (*call.args, *(k.value for k in call.keywords))))


class _ModelArrays(LocalValues):
    """Which expressions of a file are an array of a model object, or share its memory: ``image.data[0]``."""

    def __init__(self, file: File) -> None:
        self._found = {file.node(use) for use in file.uses if use.certain and use.name in _ARRAYS}
        self._class_of = dict[ast.AST, ast.ClassDef]()
        for owner in (node for node in ast.walk(file.tree) if isinstance(node, ast.ClassDef)):
            self._class_of.update(dict.fromkeys(ast.walk(owner), owner))
        self._attributes = set[tuple[ast.AST | None, str]]()  # (class, attribute): self._values = image.data
        super().__init__(file)
        before = -1
        while len(self._attributes) > before:
            before = len(self._attributes)
            for node in self._class_of:
                if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
                    for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                        for one in self.given(target, node.value):
                            if isinstance(one, ast.Attribute) and ast.unparse(one.value) == "self":
                                self._attributes.add((self._class_of[node], one.attr))
            self.follow()

    def given(self, target: ast.expr, value: ast.expr) -> list[ast.expr]:
        """The targets in ``target = value`` that get such an array."""
        displays = (ast.Tuple, ast.List)
        if isinstance(target, displays) and isinstance(value, displays) and len(target.elts) == len(value.elts):
            pairs = zip(target.elts, value.elts, strict=True)
            return [found for one, its_value in pairs for found in self.given(one, its_value)]
        if not self.has(value):
            return []
        return target.elts if isinstance(target, (ast.Tuple, ast.List)) else [target]

    def has(self, node: ast.AST) -> bool:
        if node in self._found:
            return True
        match node:
            case ast.Name():
                return self.is_known(node)
            case ast.Attribute(value=ast.Name(id="self"), attr=name):
                return (self._class_of.get(node), name) in self._attributes
            case ast.Attribute(value=inner, attr="T"):
                return self.has(inner)
            case ast.Subscript(value=inner, slice=index):
                # data[row, column] is a number, and data[data > 0] a copy
                is_copy = isinstance(index, (ast.Compare, ast.List)) or (
                    isinstance(index, ast.Tuple) and not any(_is_a_range(part) for part in index.elts)
                )
                return not is_copy and self.has(inner)
            case ast.Starred(value=inner) | ast.NamedExpr(value=inner):
                return self.has(inner)
            case ast.IfExp(body=one, orelse=other):
                return self.has(one) or self.has(other)
            case ast.BoolOp(op=ast.And(), values=several):
                return self.has(several[-1])
            case ast.BoolOp(values=several) | ast.Tuple(elts=several) | ast.List(elts=several):
                return any(map(self.has, several))
            case ast.Dict(values=several):
                return any(map(self.has, several))
            case ast.GeneratorExp(elt=one) | ast.ListComp(elt=one) | ast.DictComp(value=one):
                return self.has(one)
            case ast.Call(func=called, args=given):
                name = _last(called) if isinstance(called, (ast.Name, ast.Attribute)) else ""
                if isinstance(called, ast.Attribute) and name == "astype" and self.has(called.value):
                    return any(k.arg == "copy" and ast.unparse(k.value) == "False" for k in node.keywords)
                if isinstance(called, ast.Attribute) and name in PART_OF_MEMORY and self.has(called.value):
                    return True
                return (name in KEEPS_MEMORY or _KEEPS.fullmatch(ast.unparse(called)) is not None) and any(
                    map(self.has, given)
                )
            case _:
                return False


def _is_a_range(part: ast.expr) -> bool:
    """``1:3``, or ``...``."""
    return isinstance(part, ast.Slice) or (isinstance(part, ast.Constant) and part.value is ...)


def _says_little(annotation: ast.expr | None, types: _Types) -> bool:
    """Whether a type leaves open that this is an object of the model: none, ``object``, or a ``tuple`` of anything."""
    if annotation is None:
        return True
    plain = types.plain(annotation)
    if isinstance(plain, (ast.Name, ast.Attribute)) and _last(plain) in _CONTAINERS:
        return True
    return any(isinstance(p, (ast.Name, ast.Attribute)) and _last(p) in {"object", "Any"} for p in _parts(plain))


_CONTAINERS = _TABLES | {
    "Generator",
    "Iterable",
    "Iterator",
    "Sequence",
    "frozenset",
    "list",
    "set",
    "tuple",
}


def _given_back(function: ast.AST) -> Iterator[ast.expr]:
    """What a function returns or yields, without the functions inside it."""
    for node in ast.iter_child_nodes(function):
        if isinstance(node, (*_Function, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, (ast.Return, ast.Yield, ast.YieldFrom)) and node.value is not None:
            yield node.value
        yield from _given_back(node)


@file_rule(
    uses=sorted(_VALUES.keys() | _FUNCTIONS.keys()),
    unknown=False,
    help="Return a display dataclass, a plain value or text (as `DisplayImage` and `AxisRow`), and make this "
    "one private. A test can look at those too. An array needs a copy, or `read_only` (viewmodel/read_only.py).",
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
        f"from {PKG}.model import Selection\nCurrent: TypeAlias = 'Selection | None'\nclass V:\n    def current(self) -> Current: ...",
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
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset | None) -> None:\n"
            "        if data is None:\n            data = load()\n        self.data = data"
        ),
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset) -> None:\n"
            "        self.state.data = data"
        ),
        (
            f"from {PKG}.model import SliceMode\nfrom dataclasses import field\nclass V:\n"
            "    mode = field(default=SliceMode.SINOGRAM)"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    _cache: dict[str, Selection]\n"
            "    def show(self):\n        self.last = self._cache.get('a')"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    _cache: dict[str, Selection]\n"
            "    def show(self):\n        for name, value in self._cache.items():\n            self.last = value"
        ),
        f"from {PKG}.model import SliceMode\nMODES = sorted(SliceMode)",
        (f"from {PKG}.model import SliceMode\nMODES = (SliceMode.SINOGRAM, SliceMode.VIEWGRAM)"),
        f"from {PKG}.model import SliceMode\nDEFAULT_MODE = SliceMode.SINOGRAM",
        (
            "class V:\n    def show(self, one):\n"
            "        self.last = cast('Selection', self._sel)\n    def keep(self, sel: 'Selection'):\n        self._sel = sel\n"
            f"from {PKG}.model import Selection"
        ),
        (
            f"from {PKG}.model import SliceMode\nfrom typing import Final\n"
            "MODES: Final = (SliceMode.SINOGRAM, SliceMode.VIEWGRAM)"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    _all: list[Selection]\n"
            "    def show(self):\n        self.all = sorted(self._all)"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n"
            "    def show(self, sel: Selection):\n        self.last: object = sel"
        ),
        (
            f"from {PKG}.model import SliceMode\nclass V:\n    _labels: dict[SliceMode, str]\n"
            "    def show(self):\n        merged = {**self._labels}\n        self.modes = list(merged)"
        ),
        f"from {PKG}.model import Selection\ncurrent: Selection | None = None",
        f"from {PKG}.model import Selection\nselection: Observed[Selection | None] = Observed(None)",
        f"from {PKG}.model import Selection\nCURRENT = cast('Selection', load())",
        *(
            f"from {PKG}.model import Selection\nfrom typing import Any\nclass V:\n    _sel: Selection\n    def current(self){end}"
            for end in (
                " -> object:\n        return self._sel",
                ":\n        return self._sel",
                " -> Any:\n        sel = self._sel\n        return sel",
                " -> tuple[object, ...]:\n        return (self._sel,)",
                " -> tuple:\n        return 'a', self._sel",
                " -> object | None:\n        if self._sel is None:\n            return None\n        return self._sel",
                " -> Iterator[object]:\n        yield self._sel",
                ":\n        yield from [self._sel]",
            )
        ),
        f"from {PKG}.model import Selection\ndef first(all: list[Selection]) -> object:\n    return all[0]",
        (
            f"from {PKG}.model import Selection\nclass V:\n    _sel: Selection\n    @property\n"
            "    def current(self) -> 'object':\n        return self._sel"
        ),
        *(
            f"import numpy as np\nfrom {PKG}.model import ProjDataset, Selection\nclass V:\n"
            f"    def show(self, data: ProjDataset, sel: Selection):\n        {line}"
            for line in (
                "self.values = data.slice(sel).data",
                "image = data.slice(sel)\n        self.values = image.data[1:, 0]",
                "self.values = np.asarray(data.slice(sel).data).T",
                "self.name, self.values = 'a', data.slice(sel).data.reshape(-1)",
                "self._values = data.slice(sel).data\n    def later(self):\n        self.values = self._values",
                "self.values = (data.slice(sel).data, 1)",
                "return data.slice(sel).data[0]",
                "self.values = data.slice(sel).data.astype(np.float32, copy=False)",
                "self.values = np.flipud(data.slice(sel).data)",
                "self.tables['a'] = data.slice(sel).data",
            )
        ),
        (
            f"import numpy as np\nfrom {PKG}.model import SliceImage\n"
            "def values(image: SliceImage) -> np.ndarray:\n    return image.data"
        ),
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
        (
            "from collections.abc import Callable\nTree: TypeAlias = 'dict[str, Tree] | str'\nHandler = Callable[[int], 'Handler | None']\n"
            "def flat(tree: Tree, handler: Handler) -> str: ..."
        ),
        (
            f"from {PKG}.model import SliceMode\nclass V:\n    _NAMES: dict[SliceMode, str]\n    def show(self, mode: SliceMode):\n"
            "        names = {SliceMode.SINOGRAM: 'Sinogram'}\n        self.title = names[mode]\n"
            "        self.other = self._NAMES[mode]\n        self.all = [text for _, text in self._NAMES.items()]"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    def _find(self) -> tuple[str, Selection]: ...\n"
            "    def show(self):\n        self.name, self._sel = self._find()\n        name, sel = self._find()\n        self.x = name"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    def show(self, all: list[tuple[str, Selection]]):\n"
            "        for name, sel in all:\n            self.name = name"
        ),
        (
            f"from {PKG}.model import SliceImage\nclass V:\n    def show(self, image: SliceImage):\n"
            "        self.image = DisplayImage.from_slice(image)\n        self.summary = Summary(image)"
        ),
        (
            f"from {PKG}.model import ProjDataset\nclass V:\n    _data: ProjDataset | None\n    def show(self):\n"
            "        self.name = self._data and self._data.info.name\n        self._state.data = self._data"
        ),
        (
            "class V:\n    def g(self, limits):\n        self.limits = {'lo': limits['lo'], 'hi': limits['hi']}\n"
            "a = {'x': a.get('x')}\nb = {'x': c['x']}\nc = {**c, 'x': b['x']}\nd = {k: d[k] for k in 'ab'}"
        ),
        (
            "def first(rows):\n    top = rows['a']\n    return top\n"
            "def make(value):\n    rows = {'a': value}\n    return first(rows)"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    def a(self, sel: Selection):\n"
            "        rows = {1: sel}\n        print(rows)\n"
            "    def b(self, rows):\n        self.first = rows[0]\n        self.name = rows.get('name')"
        ),
        (
            f"from {PKG}.model import Selection\nimport re\n_last: Selection | None = None\nPAIRS = re.compile('[\\ud800-\\udfff]')\n"
            "class V:\n    def show(self, limit: int):\n        counts = {'a': 1}\n"
            "        counts = {max(counts): limit}\n        self.counts = list(counts)"
        ),
        (
            f"from {PKG}.model import Selection\nclass V:\n    _sel: Selection\n    def _current(self):\n        return self._sel\n"
            "    def view(self) -> object:\n        return self._sel.view\n    def title(self):\n        return describe(self._sel)\n"
            "    def later(self) -> object:\n        def inner():\n            return self._sel\n        return str(inner())"
        ),
        *(
            f"import numpy as np\nfrom {PKG}.model import ProjDataset, Selection\nclass V:\n"
            f"    def show(self, data: ProjDataset, sel: Selection):\n        {line}"
            for line in (
                "self._values = data.slice(sel).data",
                "self.values = data.slice(sel).data.copy()",
                "values = data.slice(sel).data\n        values = values.copy()\n        self.values = values",
                "self.values = read_only(data.slice(sel).data)",
                "self.image = DisplayImage(data.slice(sel).data, 'title')",
                "self.highest = float(data.slice(sel).data.max())",
                "self.first, self.shape = data.slice(sel).data[0, 0], data.slice(sel).data.shape",
                "self.values = data.slice(sel).data * 2",
            )
        ),
    ],
)
def no_model_through_viewmodel(file: File) -> Iterator[tuple[ast.stmt, str]]:
    """Bans a view model that gives the view an object of the model, or a function that takes one."""
    types = _Types(file.tree, _CLASSES)
    objects = _ModelObjects(file, types)
    arrays = _ModelArrays(file)
    found = dict[tuple[int, str], tuple[ast.stmt, str]]()  # one finding for each name, with the first message

    def add(where: ast.stmt, name: str, what: str, how: str = "gives the view") -> None:
        if not re.search(r"(^|\.)_", name):  # a part of something private is not the view's either
            found.setdefault((where.lineno, name), (where, f"`{name}` {how} {what} of the model"))

    def add_function(function: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> None:
        for kind in types.in_type(function.returns):
            add(function, name, f"a `{kind}`")
        for argument in (a for a in ast.walk(function.args) if isinstance(a, ast.arg)):
            for kind in types.given_to_callback(argument.annotation):
                add(function, name.removesuffix(".__init__"), f"a `{kind}`", f"calls `{argument.arg}` with")
        values = list(_given_back(function))
        if _says_little(function.returns, types) and any(map(objects.has, values)):
            add(function, name, "an object")
        is_number = function.returns is not None and ast.unparse(function.returns) in {"bool", "float", "int", "str"}
        if not is_number and any(map(arrays.has, values)):
            add(function, name, "an array")

    def add_values(body: list[ast.stmt], owner: str) -> None:
        """OPTIONS = ChoiceOptions.from_enum(Mode), or mode = Observed(Mode.A)."""
        for node in body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
                continue
            is_call = isinstance(node.value, ast.Call)
            if not owner and (types.of_class(node.value) or isinstance(node.value, (ast.Subscript, ast.BinOp))):
                continue  # an alias
            for target in node.targets if isinstance(node, ast.Assign) else [node.target]:
                given = objects.given(target, node.value)
                if is_call and isinstance(node, ast.Assign) and types.in_type(node.value):
                    given = [target]  # there is no annotation, so take it that the call keeps what it is given
                for what, its_targets in (("an object", given), ("an array", arrays.given(target, node.value))):
                    for one in its_targets:
                        if isinstance(one, ast.Name):
                            add(node, f"{owner}{one.id}", what)

    for node in file.tree.body:
        if isinstance(node, _Function):
            add_function(node, node.name)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            for kind in types.in_type(node.annotation):
                add(node, node.target.id, f"a `{kind}`")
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
                        for what, holds in (("an object", objects), ("an array", arrays)):
                            for one in holds.given(target, node.value):
                                kept = one.value if isinstance(one, ast.Subscript) else one  # self.rows[name] = ...
                                if isinstance(kept, ast.Attribute):
                                    add(node, f"{owner.name}.{ast.unparse(kept).removeprefix('self.')}", what)
    yield from found.values()


def _array_aliases() -> frozenset[str]:
    """The names that the package gives to types of arrays, such as ``Points``. Another file can import them."""
    names = {"NDArray", "ndarray"}
    for tree in (*_trees("model").values(), *_trees("viewmodel").values()):
        for node in tree.body:
            if isinstance(node, ast.Assign) and re.match(r"([\w.]*\.)?(NDArray|ndarray)\b", ast.unparse(node.value)):
                names.update(target.id for target in node.targets if isinstance(target, ast.Name))
    return frozenset(names)


_ARRAY_NAMES = _array_aliases()


def _array_fields(owner: ast.ClassDef, types: _Types) -> Iterator[ast.AnnAssign]:
    """The public fields of a class that are arrays, or a tuple or a list of them."""
    for field in owner.body:
        if isinstance(field, ast.AnnAssign) and not ast.unparse(field.target).startswith("_"):
            parts = {types.plain(part) for part in _parts(field.annotation) if isinstance(part, ast.expr)}
            names = {_last(n) for p in parts for n in _parts(p) if isinstance(n, (ast.Name, ast.Attribute))}
            if names & _ARRAY_NAMES and not names & {"Callable", "ClassVar"}:
                yield field


@file_rule(
    help="Make it a frozen dataclass (a named tuple can't do this) and give it a `__post_init__` with `make_read_only(self, data=self.data)` (viewmodel/read_only.py). The array may be "
    "the data set's own, and the view could change it.",
    bad=[
        "@dataclass(frozen=True)\nclass Shown:\n    data: np.ndarray",
        "Points = npt.NDArray[np.float64]\n@dataclass\nclass Shown:\n    points: tuple[Points, ...] = ()",
        "class Shown(NamedTuple):\n    data: npt.NDArray[np.float32] | None",
        "class Shown(NamedTuple):\n    data: np.ndarray\n    def __post_init__(self):\n        make_read_only(self, data=self.data)",
        "from .scanner_scene import Points\n@dataclass(frozen=True)\nclass Shown:\n    p: Points",
        (
            "@dataclass(frozen=True)\nclass Shown:\n    data: np.ndarray\n    def __post_init__(self):\n"
            "        object.__setattr__(self, 'data', self.data)"
        ),
        (
            "@dataclasses.dataclass(frozen=True)\nclass Shown:\n    data: 'np.ndarray'\n    lit: np.ndarray\n"
            "    def __post_init__(self):\n        make_read_only(self, lit=self.lit)"
        ),
    ],
    good=[
        (
            "@dataclass(frozen=True)\nclass Shown:\n    data: np.ndarray\n    fills: tuple[np.ndarray, ...]\n    name: str\n"
            "    def __post_init__(self):\n        make_read_only(self, data=self.data)\n"
            "        object.__setattr__(self, 'fills', tuple(map(read_only, self.fills)))"
        ),
        "@dataclass\nclass Shown:\n    make: Callable[[np.ndarray], float]\n    TABLE: ClassVar[np.ndarray] = X",
        "@dataclass\nclass _Rendered:\n    data: np.ndarray",
        "@dataclass\nclass Shown:\n    x: tuple[float, ...]\n    _data: np.ndarray",
        "class Shown:\n    def of(self, data: np.ndarray) -> np.ndarray: ...",
    ],
)
def shown_arrays_are_read_only(file: File) -> Iterator[tuple[ast.stmt, str]]:
    """Bans a public dataclass or named tuple of a view model with an array that the view could write to."""
    types = _Types(file.tree, _CLASSES)
    for owner in (node for node in ast.walk(file.tree) if isinstance(node, ast.ClassDef)):
        is_data = any(re.match(r"([\w.]*\.)?dataclass\b", ast.unparse(d)) for d in owner.decorator_list)
        is_tuple = "NamedTuple" in _bases(owner)  # which never runs a `__post_init__`
        if owner.name.startswith("_") or not (is_data or is_tuple):
            continue
        made = [n for m in owner.body if isinstance(m, _Function) and m.name == "__post_init__" for n in ast.walk(m)]
        protected = set[object]()
        for call in (node for node in made if isinstance(node, ast.Call) and not is_tuple):
            if _last(call.func) == "make_read_only":
                protected |= {k.arg for k in call.keywords}
            elif _last(call.func) == "__setattr__" and any("read_only" in ast.unparse(a) for a in call.args):
                protected |= {a.value for a in call.args if isinstance(a, ast.Constant)}
        for field in _array_fields(owner, types):
            if (name := ast.unparse(field.target)) not in protected:
                yield field, f"the view could change the array `{owner.name}.{name}`"
