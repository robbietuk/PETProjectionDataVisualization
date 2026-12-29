# SPDX-License-Identifier: Apache-2.0
"""What the rule files in this folder share: names read from the package, and which expressions are a view model."""

import ast
import re
from abc import ABC, abstractmethod
from collections.abc import Iterator, Set
from pathlib import Path

from guardlint import File, Use

PKG = "pet_projection_data_visualization"
VM = f"from {PKG}.viewmodel import ViewerViewModel\n"  # for the examples


# what these give shares its memory with the array that they get
KEEPS_MEMORY = frozenset(
    [
        "asanyarray",
        "asarray",
        "ascontiguousarray",
        "asfortranarray",
        "atleast_1d",
        "atleast_2d",
        "atleast_3d",
        "broadcast_to",
        "cast",
        "expand_dims",
        "flip",
        "fliplr",
        "flipud",
        "memoryview",
        "moveaxis",
        "ravel",
        "reshape",
        "rot90",
        "squeeze",
        "swapaxes",
        "transpose",
    ]
)
PART_OF_MEMORY = frozenset(
    ["diagonal", "get", "items", "ravel", "reshape", "squeeze", "swapaxes", "transpose", "values", "view"]
)


def is_private(name: str) -> bool:
    return name.startswith("_") and not name.endswith("__") and name != "_"


def public_names(layer: str, *, members: bool) -> list[str]:
    """Full names of what ``layer`` defines: its classes, functions and constants, or the members of its classes.

    guardlint knows what an object is, but a rule can only ask about members by name. So this lists them."""
    found: list[str] = []
    package = Path(__file__).resolve().parents[1] / "src" / PKG
    for path in sorted((package / layer).rglob("*.py")):
        module = ".".join([PKG, *path.relative_to(package).with_suffix("").parts]).removesuffix(".__init__")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        scopes = [(module, tree.body)]
        if members:
            scopes = [
                (f"{module}.{node.name}", node.body)
                for node in tree.body
                if isinstance(node, ast.ClassDef) and not is_private(node.name)
            ]
        for scope, body in scopes:
            made = [node for part in body if isinstance(part, ast.FunctionDef) for node in ast.walk(part)]
            for node in [*body, *(made if members else ())]:
                targets: list[ast.expr] = []
                if isinstance(node, ast.Assign):
                    targets = node.targets
                elif isinstance(node, ast.AnnAssign):
                    targets = [node.target]
                if node in body:
                    names = [target.id for target in targets if isinstance(target, ast.Name)]
                else:
                    names = [t.attr for t in targets if isinstance(t, ast.Attribute) and ast.unparse(t.value) == "self"]
                if node in body and isinstance(node, (ast.ClassDef, ast.FunctionDef)):
                    names = [node.name]
                found += [f"{scope}.{name}" for name in names if not name.startswith("_")]
    return sorted(set(found))


def member_types(layer: str) -> dict[str, set[str]]:
    """What the classes of ``layer`` say that each of their members is, or gives when it is called: ``str`` for
    ``status: Observed[str]``. By the name of the member alone, so with an entry for each class that has one."""
    found = dict[str, set[str]]()
    package = Path(__file__).resolve().parents[1] / "src" / PKG
    for path in sorted((package / layer).rglob("*.py")):
        for owner in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            for node in owner.body if isinstance(owner, ast.ClassDef) else ():
                if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                    name, annotation = node.target.id, ast.unparse(node.annotation)
                elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.returns is not None:
                    name, annotation = node.name, ast.unparse(node.returns)
                else:
                    continue
                found.setdefault(name, set()).add(re.sub(r"^Observed\[(.*)\]$", r"\1", annotation))
    return found


def _is_a_parameter(file: File, node: ast.AST, name: str) -> bool:
    functions = (p for p in file.parents(node) if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)))
    return any(a.arg == name for f in functions for a in ast.walk(f.args) if isinstance(a, ast.arg))


def names_below(file: File, package: str) -> Iterator[tuple[ast.expr, str]]:
    """What a file uses of ``package``, in any spelling: ``linalg.norm`` for ``np.linalg.norm``. Only the longest name
    of each, and not what a class of it does (``x.min()``)."""
    names = dict[str, str]()  # in this file -> below the package
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.partition(".")[0] == package:
                    names[alias.asname or package] = alias.name.partition(".")[2] if alias.asname else ""
        elif isinstance(node, ast.ImportFrom) and not node.level and (node.module or "").partition(".")[0] == package:
            below = (node.module or "").partition(".")[2]
            names.update({a.asname or a.name: f"{below}.{a.name}".strip(".") for a in node.names})
    for node in ast.walk(file.tree):
        if not isinstance(node, (ast.Name, ast.Attribute)) or isinstance(next(file.parents(node)), ast.Attribute):
            continue
        root, _, rest = ast.unparse(node).partition(".")
        if (
            root in names
            and not _is_a_parameter(file, node, root)
            and re.fullmatch(r"[\w.]*", rest)
            and (name := f"{names[root]}.{rest}".strip("."))
        ):
            yield node, name


def only_names_a_type(file: File, use: Use) -> bool:
    """Whether a use is an import, or in an annotation: a view may be given a ``QSettings``."""
    inside = file.node(use)
    for around in (inside, *file.parents(inside)):
        if isinstance(around, (ast.alias, ast.ImportFrom, ast.arg)):
            return True
        if isinstance(around, ast.AnnAssign) and inside is around.annotation:
            return True
        if isinstance(around, (ast.FunctionDef, ast.AsyncFunctionDef)) and inside is around.returns:
            return True
        inside = around
    return False


def docstrings(tree: ast.Module) -> set[ast.AST]:
    """The strings that stand alone, which is what documents a module, class, function or attribute."""
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}


def _names_a_view_model(annotation: ast.AST | None) -> bool:
    """Whether an annotation says ``...ViewModel``, also in quotes, in a union or with a module in front."""
    for node in ast.walk(annotation) if annotation is not None else ():
        text = (
            node.id
            if isinstance(node, ast.Name)
            else node.attr
            if isinstance(node, ast.Attribute)
            else node.value
            if isinstance(node, ast.Constant)
            else ""
        )
        if isinstance(text, str) and re.search(r"\w+ViewModel\b", text):
            return True
    return False


def view_models(tree: ast.Module) -> tuple[set[str], set[str]]:
    """The variables and the attributes of ``self`` that hold a view model in this file, by their annotations."""
    names, attributes = set[str](), set[str]()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and _names_a_view_model(node.annotation):
            names.add(node.arg)
        elif isinstance(node, ast.AnnAssign) and _names_a_view_model(node.annotation):
            if isinstance(node.target, ast.Name):
                names.add(node.target.id)
                attributes.add(node.target.id)  # in the body of a class
            elif isinstance(node.target, ast.Attribute):
                attributes.add(node.target.attr)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Name) and node.value.id in names:
            attributes.update(t.attr for t in node.targets if isinstance(t, ast.Attribute))
    for node in ast.walk(tree):  # vm = self.vm
        if isinstance(node, ast.Assign) and ast.unparse(node.value) in {f"self.{name}" for name in attributes}:
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
    return names, attributes


def is_reached_from_view_model(node: ast.expr, names: set[str], attributes: set[str]) -> bool:
    """Whether ``node`` is a view model, or something inside one: ``vm``, ``self.vm``, ``self.vm.pane.rows[0]``."""
    while True:
        if isinstance(node, ast.Name):
            return node.id in names
        if isinstance(node, ast.Attribute):
            if node.attr in attributes and isinstance(node.value, ast.Name) and node.value.id == "self":
                return True
            if node.attr == "vm":  # of another widget: self.pane.vm
                return True
            node = node.value
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            return False


def _stored(target: ast.expr) -> list[str]:
    return [n.id for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)]


class LocalValues(ABC):
    """Which expressions of a file hold a value that a rule looks for. ``has`` says it for an expression, and this
    class follows the values through local variables, loops and comprehensions."""

    COUNTS_IF_REUSED = False
    """Whether a variable that is also given something else still counts, as in `x = vm.fps`, later `x = box.width()`."""

    def __init__(self, file: File) -> None:
        self._file = file
        self._locals = dict[ast.AST, set[str]]()
        self._scope = dict[ast.AST, ast.AST]()
        functions = [n for n in ast.walk(file.tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        for scope in (file.tree, *functions):  # the inner ones later, so that a node ends up with its own
            self._scope.update(dict.fromkeys(ast.walk(scope), scope))
        self._outer = {f: next((p for p in file.parents(f) if p in functions), None) for f in functions}
        self.follow()

    def follow(self) -> None:
        """Work out which variables hold such a value, again if ``has`` knows more than before."""
        for scope in (self._file.tree, *self._outer):
            self._follow(scope)

    @abstractmethod
    def has(self, node: ast.AST) -> bool:
        """Whether ``node`` is such a value."""

    def has_part(self, value: ast.expr, index: int, count: int) -> bool:
        """Whether ``value`` gives such a value to the target ``index`` when it is unpacked into ``count``."""
        return self.has(value)

    def has_each(self, items: ast.expr) -> bool:
        """Whether a loop over ``items`` gives such values."""
        return self.has(items)

    def has_part_of_each(self, items: ast.expr, index: int, count: int) -> bool:
        """The same for one of the targets of ``for a, b in items``."""
        return self.has_each(items)

    def starts_with(self, argument: ast.arg) -> bool:
        """Whether a function is given such a value for ``argument``."""
        return False

    def is_known(self, name: ast.Name) -> bool:
        """Whether a variable holds such a value."""
        return name.id in self._locals.get(self._scope[name], ()) and not self._is_of_a_lambda(name)

    def scopes_of(self, node: ast.AST) -> Iterator[ast.AST]:
        """The function of ``node``, those around it, and the module."""
        scope: ast.AST | None = self._scope[node]
        while scope is not None and scope is not self._file.tree:
            yield scope
            scope = self._outer.get(scope)
        yield self._file.tree

    def _follow(self, scope: ast.AST) -> None:
        outer = self._outer.get(scope)
        # a function also sees the variables of the one around it, unless it has a parameter of that name
        known = set(self._locals[outer]) if outer is not None else set[str]()
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for argument in (a for a in ast.walk(scope.args) if isinstance(a, ast.arg)):
                known.discard(argument.arg)
                if self.starts_with(argument):
                    known.add(argument.arg)
        self._locals[scope] = known
        seen = set(known)
        inside = [node for node in ast.walk(scope) if self._scope[node] is scope]
        self._add_given(inside, known)
        other = set[str]() if self.COUNTS_IF_REUSED else self._given_something_else(inside)
        if other & known:
            known.intersection_update(seen)
            self._add_given(inside, known, never=other)

    def _add_given(self, inside: list[ast.AST], known: set[str], never: Set[str] = frozenset()) -> None:
        """Add to ``known`` every name that these statements give a value from a view model."""
        before = -1
        while len(known) > before:
            before = len(known)
            for node in inside:
                if isinstance(node, ast.Assign):
                    for target in node.targets:
                        self._give(target, node.value, known)
                elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                    self._give(node.target, node.value, known)
                elif isinstance(node, (ast.For, ast.comprehension)):
                    self._give_each(node.target, node.iter, known)
            known -= never

    def _given_something_else(self, inside: list[ast.AST]) -> set[str]:
        """The names that are given a value of another origin. A constant is only a first value, as in ``x = None``."""
        names = set[str]()
        for node in inside:
            pairs: list[tuple[ast.expr, ast.expr]] = []
            if isinstance(node, ast.Assign):
                pairs = [(target, node.value) for target in node.targets]
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, ast.For):
                pairs = [(node.target, node.iter)]
            names.update(
                target.id
                for target, value in pairs
                if isinstance(target, ast.Name) and not isinstance(value, ast.Constant) and not self.has(value)
            )
        return names

    def _give(self, target: ast.expr, value: ast.expr, known: set[str]) -> None:
        """The names in ``target = value`` that then hold what ``value`` does."""
        displays = (ast.Tuple, ast.List)
        if (
            isinstance(target, displays)
            and isinstance(value, displays)
            and len(target.elts) == len(value.elts)
            and not any(isinstance(e, ast.Starred) for e in (*target.elts, *value.elts))
        ):
            for one, its_value in zip(target.elts, value.elts, strict=True):
                self._give(one, its_value, known)
        elif isinstance(target, displays):
            for index, one in enumerate(target.elts):
                if self.has_part(value, index, len(target.elts)):
                    known.update(_stored(one))
        elif self.has(value):
            known.update(_stored(target))

    def _give_each(self, target: ast.expr, items: ast.expr, known: set[str]) -> None:
        """The same for ``for target in items``."""
        if isinstance(items, ast.Call) and isinstance(items.func, ast.Name) and isinstance(target, ast.Tuple):
            if items.func.id == "zip" and len(items.args) == len(target.elts):
                for one, its_items in zip(target.elts, items.args, strict=True):
                    self._give_each(one, its_items, known)
                return
            if items.func.id == "enumerate" and len(target.elts) == 2 and items.args:
                self._give_each(target.elts[1], items.args[0], known)
                return
        if isinstance(target, (ast.Tuple, ast.List)):
            for index, one in enumerate(target.elts):
                if self.has_part_of_each(items, index, len(target.elts)):
                    known.update(_stored(one))
        elif self.has_each(items):
            known.update(_stored(target))

    def _is_of_a_lambda(self, name: ast.Name) -> bool:
        around = [p for p in self._file.parents(name) if isinstance(p, ast.Lambda)]
        return any(a.arg == name.id for one in around for a in ast.walk(one.args) if isinstance(a, ast.arg))
