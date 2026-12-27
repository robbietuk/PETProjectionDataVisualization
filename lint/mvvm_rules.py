# SPDX-License-Identifier: Apache-2.0
"""The hard MVVM boundary as guardlint rules: ``model <- viewmodel <- view``.

The rules do not look at the path: ``guardlint.toml`` says in ``only-in`` and ``allow-in`` which layer each one is
for (``guardlint test`` gives the examples a path outside the project, so a rule that read it could not be tested).
"""

import ast
import re
import sys
from collections.abc import Iterable, Iterator
from itertools import pairwise
from pathlib import Path

from guardlint import File, Use, file_rule, rule

_PKG = "pet_projection_data_visualization"
_VM = f"from {_PKG}.viewmodel import ViewerViewModel\n"

# numpy calls with which a view only hands an array on to Qt
_HAND_OVER = frozenset({"ascontiguousarray", "asarray"})

_READS_FILES = [
    "builtins.open",
    "glob",
    "os.environ",
    "os.getenv",
    "os.listdir",
    "os.makedirs",
    "os.remove",
    "os.path.exists",
    "os.path.expanduser",
    "os.path.getmtime",
    "os.path.getsize",
    "os.path.isdir",
    "os.path.isfile",
    "os.scandir",
    "os.stat",
    "os.walk",
    "numpy.fromfile",
    "numpy.load",
    "numpy.memmap",
    "numpy.save",
    "numpy.savez",
    "pathlib.Path.cwd",
    "pathlib.Path.exists",
    "pathlib.Path.expanduser",
    "pathlib.Path.glob",
    "pathlib.Path.home",
    "pathlib.Path.is_dir",
    "pathlib.Path.is_file",
    "pathlib.Path.iterdir",
    "pathlib.Path.mkdir",
    "pathlib.Path.open",
    "pathlib.Path.read_bytes",
    "pathlib.Path.read_text",
    "pathlib.Path.rglob",
    "pathlib.Path.stat",
    "pathlib.Path.touch",
    "pathlib.Path.unlink",
    "pathlib.Path.write_bytes",
    "pathlib.Path.write_text",
    "shutil",
    "socket",
    "subprocess",
    "tempfile",
    "urllib",
]
_DATA_FORMATS = ["configparser", "csv", "json", "pickle", "sqlite3", "tomllib"]
_QT_FILES = ["QDir", "QFile", "QFileInfo", "QProcess", "QSaveFile", "QSettings", "QStandardPaths"]


# ---- names read from the package, so that the rules follow the code --------------------------------------------------


def _is_private(name: str) -> bool:
    return name.startswith("_") and not name.endswith("__") and name != "_"


def _public_names(layer: str, *, members: bool) -> list[str]:
    """Full names of what ``layer`` defines: its classes, functions and constants, or the members of its classes.

    guardlint knows what an object is, but a rule can only ask about members by name. So this lists them."""
    found: list[str] = []
    package = Path(__file__).resolve().parents[1] / "src" / _PKG
    for path in sorted((package / layer).rglob("*.py")):
        module = ".".join([_PKG, *path.relative_to(package).with_suffix("").parts]).removesuffix(".__init__")
        tree = ast.parse(path.read_text(encoding="utf-8"))
        scopes = [(module, tree.body)]
        if members:
            scopes = [
                (f"{module}.{node.name}", node.body)
                for node in tree.body
                if isinstance(node, ast.ClassDef) and not _is_private(node.name)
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
                found += [f"{scope}.{name}" for name in names if not name.startswith("_") and len(name) > 1]
    return sorted(set(found))


# ---- imports ----------------------------------------------------------------------------------------------------


def _imported(node: ast.AST) -> list[str]:
    return [alias.name for alias in node.names] if isinstance(node, ast.ImportFrom) else []


@rule(
    uses=[f"{_PKG}.{name}" for name in ("view", "viewmodel", "app", "cli")],
    help="Data and domain logic must not know who shows it. Move the shared type down into model/, or pass a callable "
    "in from app.py.",
    bad=[
        f"from {_PKG}.viewmodel import ViewerViewModel",
        f"from {_PKG} import view",
        f"def f():\n    import {_PKG}.view.theme",
        f"import importlib\nimportlib.import_module('{_PKG}.view')",
    ],
    good=[f"from {_PKG}.model import Selection", f"from {_PKG}.stir_interface import open_stir_source"],
)
def no_upward_import(use: Use) -> Iterator[str]:
    """Bans importing the view, the view model or the application from the layers below them."""
    yield f"`{use.name}` is above this layer"


@rule(
    uses=[f"{_PKG}.{name}" for name in ("sources", "stir_interface")],
    help="The model is given its data as a `ProjDataSource`, and does not know where it comes from.",
    bad=[
        f"def f():\n    from {_PKG}.sources import make_demo_source",
        f"from {_PKG}.stir_interface import open_stir_source",
    ],
    good=[f"from {_PKG}.model.info import ProjDataSource"],
)
def no_data_source_in_model(use: Use) -> Iterator[str]:
    """Bans a model that imports the code that reads its data."""
    yield f"the model may not depend on `{use.name}`"


@rule(
    uses=[f"{_PKG}.sources"],
    help="sources/ chooses between the kinds of file and uses stir_interface/, never the other way round.",
    bad=[f"from {_PKG}.sources.loader import make_source"],
    good=[f"from {_PKG}.model import ProjDataSource"],
)
def no_sources_in_stir_interface(use: Use) -> Iterator[str]:
    """Bans a STIR layer that imports the other data sources."""
    yield f"the STIR layer may not depend on `{use.name}`"


@rule(
    uses=[f"{_PKG}.{name}" for name in ("view", "sources", "stir_interface", "app", "cli")],
    help="A view model depends on model/ alone. Take what it needs as a constructor argument that app.py fills in, "
    "such as `source_factory`.",
    bad=[
        f"from {_PKG}.sources import make_demo_source",
        f"from {_PKG}.stir_interface.stir_config import StirSetupActions",
        f"from {_PKG}.view.theme import DARK",
    ],
    good=[f"from {_PKG}.model import Selection\nfrom {_PKG}.viewmodel.options import LevelMode"],
)
def viewmodel_imports_model_only(use: Use) -> Iterator[str]:
    """Bans a view model that imports the view, a data source or the STIR layer."""
    yield f"a view model may not depend on `{use.name}`"


@rule(
    uses=[f"{_PKG}.{name}" for name in ("sources", "stir_interface", "app", "cli")],
    help="The view gets data only through its view model. Add a command there, and inject the source in app.py.",
    bad=[f"from {_PKG}.sources import make_demo_source", f"from {_PKG}.stir_interface import open_stir_source"],
    good=[f"from {_PKG}.viewmodel import ViewerViewModel"],
)
def no_data_source_in_view(use: Use) -> Iterator[str]:
    """Bans a view that reaches past its view model to a data source, STIR or the application."""
    yield f"the view may not depend on `{use.name}`"


@file_rule(
    uses=[
        f"{_PKG}.model",
        *_public_names("model", members=False),
    ],
    unknown=False,
    help="Ask the view model: a flag (`vm.can_play`) instead of a test on a model value, and `ChoiceOptions` or a "
    "display dataclass instead of a model type.",
    bad=[
        f"from {_PKG}.model import DIMENSIONS",
        f"from {_PKG}.model.dataset import ProjDataset",
        f"import {_PKG}.model",
        f"from {_PKG}.viewmodel.viewer_viewmodel import ProjDataset\ndef f(data: ProjDataset): ...",
    ],
    good=[f"from {_PKG}.viewmodel import SLICE_MODE_OPTIONS, LevelMode\nprint(SLICE_MODE_OPTIONS, LevelMode.LOCKED)"],
)
def no_model_in_view(file: File) -> Iterator[tuple[Use, str]]:
    """Bans the model in the view, also when it comes through a view-model module."""
    imports = [use for use in file.uses if use.name == f"{_PKG}.model"]
    for use in imports:
        names = _imported(file.node(use))
        yield use, f"the view imports `{', '.join(names) or use.text}` from the model"
    if imports:
        return  # reported once, not again at each use
    for use in file.uses:
        if use.certain:
            yield use, f"`{use.text}` is the model's, and only passed through the view model's module"


@rule(
    uses=["PySide6", "pyqtgraph"],
    help="Only view/ and app.py know the GUI toolkit. Return plain data and let the view turn it into Qt objects.",
    bad=[
        "from PySide6 import QtCore",
        "import pyqtgraph as pg",
        "def f():\n    from PySide6.QtGui import QColor",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from PySide6 import QtCore",
    ],
    good=["import numpy as np"],
)
def no_qt_outside_view(use: Use) -> Iterator[str]:
    """Bans PySide6 and pyqtgraph outside the view layer and app.py."""
    yield f"`{use.name}` outside the view"


@rule(
    uses=["stir"],
    help="Add a method to `StirGateway` and implement it in stir_interface/swig_gateway.py.",
    bad=["import stir", "from stir import ProjData", "import importlib\nimportlib.import_module('stir')"],
    good=[f"from {_PKG}.stir_interface import open_stir_source"],
)
def stir_only_in_gateway(use: Use) -> Iterator[str]:
    """Bans importing STIR anywhere but in the SWIG gateway."""
    yield "only stir_interface/swig_gateway.py may import `stir`"


@file_rule(
    uses=["stir"],
    help="Import it in the function that needs it, so that the viewer starts without STIR.",
    bad=["import stir", "try:\n    import stir\nexcept ImportError:\n    stir = None"],
    good=["def load():\n    import stir\n    return stir"],
)
def stir_import_is_lazy(file: File) -> Iterator[tuple[Use, str]]:
    """Bans importing STIR while a module loads."""
    for use in file.uses:
        if not any(isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) for p in file.parents(use)):
            yield use, "`stir` is imported as soon as this module is"


@file_rule(
    help="model/ and viewmodel/ run anywhere Python and numpy do. Put what needs the package in sources/, "
    "stir_interface/ or view/.",
    bad=["import scipy.ndimage", "def f():\n    from matplotlib import pyplot"],
    good=[
        "from __future__ import annotations\nimport os.path\nimport numpy.typing as npt",
        f"import {_PKG}.model\nfrom . import observable\nimport PySide6",  # PySide6: no-qt-outside-view reports it
    ],
)
def only_stdlib_and_numpy(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans every third-party package but numpy, for the layers that are pure Python."""
    fine = {*sys.stdlib_module_names, "numpy", _PKG, "PySide6", "pyqtgraph", "stir"}  # the last three: other rules
    for node in ast.walk(file.tree):
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom) and not node.level:
            names = [node.module or ""]
        for name in names:
            if name.partition(".")[0] not in fine:
                yield node, f"`{name}` is neither in the standard library nor numpy"


# ---- the view and its view model --------------------------------------------------------------------------------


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


def _view_models(tree: ast.Module) -> tuple[set[str], set[str]]:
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


def _is_reached_from_view_model(node: ast.expr, names: set[str], attributes: set[str]) -> bool:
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


def _statements(function: ast.AST) -> Iterator[ast.AST]:
    """The nodes of a function without those of the functions inside it."""
    for node in ast.iter_child_nodes(function):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield node
            yield from _statements(node)


def _writes_through_a_local(tree: ast.Module, names: set[str], attributes: set[str]) -> Iterator[ast.expr]:
    """Writes such as ``im = self.vm.image`` and then ``im.data[0] = 0``: ``im`` is still the view model's."""
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        body = list(_statements(function))
        given = [
            (target.id, value)
            for node in body
            if isinstance(node, (ast.Assign, ast.NamedExpr, ast.AnnAssign)) and (value := node.value) is not None
            for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
            if isinstance(target, ast.Name)
        ]
        known, before = set(names), -1
        while len(known) > before:  # data = im.data, after im = vm.image
            before = len(known)
            known |= {name for name, value in given if _is_reached_from_view_model(value, known, attributes)}
        # but not one that is also given a value of its own, as in data = data.copy()
        known -= {name for name, value in given if not _is_reached_from_view_model(value, known, attributes)}
        for node in body:
            is_write = isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del))
            if is_write and _is_reached_from_view_model(node.value, known - names, set()):
                yield node


@rule(
    uses=_public_names("model", members=True),
    unknown=False,
    help="The view model shall answer that question: give it a property with the plain value, such as "
    "`vm.tof_available` for `vm.dataset.info.is_tof`.",
    bad=[
        f"from {_PKG}.model import ProjDataset\ndef f(all: list[ProjDataset]):\n    return [x.info for x in all]",
        f"from {_PKG}.model import Selection\ndef f(sel: Selection | None):\n    return sel and sel.with_value",
    ],
    good=[
        _VM + "def f(vm: ViewerViewModel, box):\n    print(vm.tof_available, vm.image and vm.image.data, box.info)",
    ],
)
def no_model_member_in_view(use: Use) -> Iterator[str]:
    """Bans a view that uses an object of the model, however it got it. Follows types."""
    if use.certain:
        yield f"`{use.name.removeprefix(_PKG + '.')}` belongs to the model"


@file_rule(
    uses=_public_names("viewmodel", members=True),
    unknown=False,
    help="Call a command of the view model, such as `vm.pane.set_fps(8)`. A write skips its checks and its transaction.",
    bad=[
        _VM + "def f(vm: ViewerViewModel):\n    vm.fps = 8",
        _VM + "class W:\n    def __init__(self, vm: ViewerViewModel):\n        self.vm = vm\n"
        "    def g(self):\n        self.vm.fps += 1",
        "def f(vm: 'ViewerViewModel'):\n    vm.pane.fps, x = 8, 1",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        del self.vm.rows[0]",
        "def f(vm: 'ViewerViewModel | None'):\n    setattr(vm, 'fps', 8)",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        vm = self.vm\n        vm.fps = 8",
        _VM + "def f(vms: list[ViewerViewModel]):\n    for x in vms:\n        x.status = ''",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        im = self.vm.image\n        im.data[im.data < 0] = 0",
        "def f(vm: 'ViewerViewModel'):\n    if (im := vm.image) is not None:\n        data = im.data\n        data[0] = 0",
    ],
    good=[
        _VM + "class W:\n    def __init__(self, vm: ViewerViewModel):\n        self.vm = vm\n        self.fps = vm.fps",
        _VM + "def f(vm: ViewerViewModel):\n    vm.set_fps(8)\n    x = vm.fps",
        "def f(widget):\n    widget.value = 8",
        "def f(vm: 'ViewerViewModel'):\n    rows = {r.name: r for r in vm.rows}\n    rows['x'] = 1",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data\n    data = data.copy()\n    data[0] = 1",
        "def f(vm: 'ViewerViewModel'):\n    row = vm.rows\ndef g(row):\n    row[0] = 1",
    ],
)
def view_calls_commands(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans a view that assigns to an attribute of a view model or of what it holds."""
    known = set[ast.AST]()  # by its type, wherever the object comes from
    for use in file.uses:
        node = file.node(use)
        if use.certain and isinstance(node, ast.Attribute) and isinstance(node.ctx, (ast.Store, ast.Del)):
            known.add(node)
            yield node, f"the view changes `{ast.unparse(node)}` itself"
    # and by the annotations in this file, for where the type is not known (a widget, if PySide6 is not installed)
    names, attributes = _view_models(file.tree)
    for node in _writes_through_a_local(file.tree, names, attributes):
        if node not in known:
            known.add(node)
            yield node, f"the view changes `{ast.unparse(node)}`, which it got from the view model"
    for node in ast.walk(file.tree):
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if node not in known and _is_reached_from_view_model(node.value, names, attributes):
                yield node, f"the view changes `{ast.unparse(node)}` itself"
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"setattr", "delattr"}
            and node.args
            and _is_reached_from_view_model(node.args[0], names, attributes)
        ):
            yield node, f"the view changes `{ast.unparse(node.args[0])}` itself"


@file_rule(
    help="app.py builds the view models and hands them to the view. For a second window, ask the first view model for "
    "one, as `vm.open_stir_setup()` does.",
    bad=[_VM + "vm = ViewerViewModel(open)", "from . import viewmodel\nvm = viewmodel.PaneViewModel()"],
    good=[_VM + "class W:\n    def __init__(self, vm: ViewerViewModel): ...", "setup = vm.open_stir_setup()"],
)
def view_is_given_its_view_model(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans a view that builds a view model."""
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
            name = node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            if name.endswith("ViewModel"):
                yield node, f"the view builds a `{name}`"


@file_rule(
    help="Use or add a public method of that object.",
    bad=[
        "def f(vm):\n    vm._show(None)",
        "class W:\n    def g(self):\n        return self.vm._dataset",
        f"from {_PKG}.viewmodel.viewer_viewmodel import _LevelLock",
        "from .viewmodel.observable import _same",
        "class W:\n    vm: 'ViewerViewModel'\n    def _show(self):\n        self.vm._show()",
        "def f(vm: 'ViewerViewModel'):\n    vm._show()\ndef _show(): ...",
        "class W:\n    def _show(self):\n        self.pane.vm._show()",
    ],
    good=[
        (
            "class W:\n    def __init__(self):\n        super().__init__()\n        self._a = 1\n    def b(self, other):\n"
            "        return self._a == other._a"
        ),
        "class C(Base):\n    def f(self):\n        self._mark_changed('x')\n        super()._f()\n        cls._x()",
        "import sys\nfrom ._compat import override\nprint(sys.version_info.__class__)",
        "for _ in x: ...",
    ],
)
def no_foreign_private(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans using a private name of another module."""
    own = set[str]()
    for node in ast.walk(file.tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            own.add(node.name)
        elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
            if isinstance(node.value, ast.Name) and node.value.id in {"self", "cls"}:
                own.add(node.attr)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            own.add(node.id)  # also a field of a dataclass
    names, attributes = _view_models(file.tree)
    for node in ast.walk(file.tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if _is_private(alias.name) and node.module:  # `from . import _compat` is a module of this folder
                    yield node, f"`{alias.name}` is private to `{node.module}`"
        elif isinstance(node, ast.Attribute) and _is_private(node.attr):
            owner = node.value.func if isinstance(node.value, ast.Call) else node.value
            if node.attr in own and not _is_reached_from_view_model(node.value, names, attributes):
                continue  # another object of a class in this file, as in `self._a == other._a`
            if not (isinstance(owner, ast.Name) and owner.id in {"self", "cls", "super"}):
                yield node, f"`{node.attr}` is private to the class of `{ast.unparse(node.value)}`"


# ---- what each layer does ---------------------------------------------------------------------------------------


@rule(
    uses=[*_READS_FILES, *_DATA_FORMATS, *(f"PySide6.QtCore.{name}" for name in _QT_FILES)],
    unknown=False,
    help="Give the view model a command for it, with a service that app.py injects (as `StirSetupService`). The view "
    "may ask for a path in a file dialog, and use a `QSettings` that it is given.",
    bad=[
        "from pathlib import Path\nPath('a').read_text(encoding='utf-8')",
        "open('a')",
        "import os\nos.environ['HOME']",
        "import json",
        "from PySide6 import QtCore\nQtCore.QSettings('a', 'b')",
        "from PySide6 import QtCore\nQtCore.QFileInfo('a').exists()",
        "import os\nos.path.isfile('a')",
    ],
    good=[
        "from pathlib import PurePath\nPurePath('a').name",
        "def f(rail, box):\n    rail.open('data')\n    box.exists()",
        "from PySide6 import QtCore\ndef f(settings: QtCore.QSettings | None): ...",
    ],
)
def no_io_in_view(use: Use) -> Iterator[str]:
    """Bans files, processes, the environment and data formats in the view."""
    if use.name.startswith("PySide6.") and not use.is_call:
        return  # an annotation
    yield f"`{use.name}` reaches outside the window"


@rule(
    uses=[*_READS_FILES, "sys.version_info"],
    unknown=False,
    help="Take a callable or a service (a Protocol, as `StirSetupService`) in the constructor, and let app.py pass the "
    "real one. Then the view model can be tested without a disk.",
    bad=[
        "from pathlib import Path\nPath('a').exists()",
        "import subprocess",
        "import os\nos.getenv('HOME')",
        "import sys\nsys.version_info",
    ],
    good=[
        "from pathlib import Path\nPath('a/b').name",
        "import os\nos.fspath('a')",
        "class Service:\n    def save(self): ...\nService().save()",
    ],
)
def no_io_in_viewmodel(use: Use) -> Iterator[str]:
    """Bans files, processes and the environment in a view model."""
    yield f"`{use.name}` reaches outside the program"


@file_rule(
    help="Compute it in model/ or viewmodel/, where a test needs no window, and bind to the result. For drawing alone, "
    "such as a shadow, say so in an exception on the import.",
    bad=[
        "import numpy as np\ndef f(im):\n    return np.log1p(im), np.ascontiguousarray(im)",
        "from numpy import nanmax\nnanmax([1])",
        "import numpy\nx = numpy.linalg.norm([1])",
    ],
    good=[
        "import numpy as np\ndef f(img, im):\n    img.setImage(np.ascontiguousarray(im))",
        "import numpy as np\nimport numpy.typing as npt\ndef f(x: npt.NDArray[np.float32]): ...",
    ],
)
def no_numpy_maths_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans computing with numpy in the view. One finding for each import, which names the calls."""
    modules = dict[str, ast.AST]()
    functions = dict[str, ast.AST]()
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "numpy" or (alias.name.startswith("numpy.") and alias.name != "numpy.typing"):
                    modules[alias.asname or alias.name.partition(".")[0]] = node
        elif isinstance(node, ast.ImportFrom) and node.module and node.module.partition(".")[0] == "numpy":
            functions.update({alias.asname or alias.name: node for alias in node.names})
    called = dict[ast.AST, set[str]]()
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Call) and re.fullmatch(r"[\w.]+", dotted := ast.unparse(node.func)):
            root, _, rest = dotted.partition(".")
            found = modules.get(root) if rest else functions.get(root)
            if found is not None and (rest or root) not in _HAND_OVER:
                called.setdefault(found, set()).add(rest or root)
    for where, names in called.items():
        yield where, f"the view computes with numpy: {', '.join(sorted(names))}"


@file_rule(
    help="Show text that the view model made (viewmodel/formatting.py), so that a number looks the same everywhere.",
    bad=[
        "def f(label, x):\n    label.setText(f'{x:.3g}')",
        "f'{1000:,}'",
        "f'{x:.{digits}f}'",
        "'{:.2f}'.format(1.0)",
        "'%.2f' % x",
    ],
    good=[
        "def f(label, lo, hi):\n    label.setText(f'{lo} - {hi}')",
        "f'{size}px'",
        "f'padding: {w:.1f}px'",
        "'width: %dpx' % size",
        "x = 7 % 2",
        "def f(label, width):\n    return f'{label:<{width}} {label:>12}', '%s' % label, '{:>8}'.format(label)",
    ],
)
def no_number_format_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans choosing the digits of a number in the view."""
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
            # not a width or an alignment, as in f"{label:<12}": those lay out text
            if re.search(r"\.[\d{]|[,_defgEFGn%]$", "".join(map(str, parts))):
                yield node, f"the digits of `{ast.unparse(node.value)}` are chosen here"
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod) and isinstance(node.left, ast.Constant):
            if isinstance(node.left.value, str) and re.search(r"%[-+ #0-9.*]*[defgEFG](?!p[xt]\b)", node.left.value):
                yield node, "the digits of a number are chosen here"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
            text = node.func.value.value if isinstance(node.func.value, ast.Constant) else None
            if isinstance(text, str) and re.search(r"\{[^{}]*:[^{}]*[,defgEFGn%]\}", text):
                yield node, "the digits of a number are chosen here"


def _docstrings(tree: ast.Module) -> set[ast.AST]:
    """The strings that stand alone, which is what documents a module, class, function or attribute."""
    return {node.value for node in ast.walk(tree) if isinstance(node, ast.Expr)}


@file_rule(
    help="Name what it means (an enum, such as `Role.WARNING`) and let view/theme.py choose how that looks.",
    bad=["COLOUR = '#ff0000'", "text = '<b>Total</b>'", "text = f'<br>{1}'", "def f(QColor): return QColor(1)"],
    good=['"""Says #ff0000 and <b>."""\nx = "a < b, issue #12"', "text = 'conda env list'"],
)
def no_look_in_viewmodel(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans colours, HTML and names of Qt classes in a view model."""
    documentation = _docstrings(file.tree)
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in documentation:
            found = re.search(r"#[0-9a-fA-F]{6}\b|</?(?:b|i|br|p|span|div|font|a|html|table)\b[^<>]*>", node.value)
            if found:
                yield node, f"`{found[0]}` says how it looks"
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if re.fullmatch(r"Q[A-Z][a-z]\w+", name):
                yield node, f"`{name}` is the name of a Qt class"


@file_rule(
    help="Return a display dataclass, a plain value or text (as `DisplayImage` and `AxisRow`), and make this "
    "one private. A test can look at those too.",
    bad=[
        f"from {_PKG}.model import Selection\nclass V:\n    @property\n    def selection(self) -> Selection: ...",
        f"from {_PKG}.model import SliceImage\nclass V:\n    image: Observed[SliceImage | None] = Observed(None)",
        f"from {_PKG}.model import SliceMode\nclass V:\n    mode: Observed[SliceMode] = Observed(SliceMode.SINOGRAM)",
        f"from {_PKG}.model import SliceImage\nclass V:\n    image = Observed[SliceImage | None](None)",
        f"from {_PKG}.model import SliceMode\nMODES = ChoiceOptions.from_enum(SliceMode)",
        f"from {_PKG}.model import SliceMode\nclass V:\n    mode = Observed(SliceMode.SINOGRAM)",
        f"from {_PKG}.model import ProjDataset\nclass V:\n    def show(self, data: ProjDataset):\n        self.data = data",
        (
            "from .model.dataset import ProjDataset as D\n"
            "class V:\n    def __init__(self, d: 'D') -> None:\n        self.data: D = d"
        ),
    ],
    good=[
        (
            f"from {_PKG}.model import Selection\nclass V:\n    def _current(self) -> Selection: ...\n"
            "    def __init__(self) -> None:\n        self._selection: Selection | None = None"
        ),
        f"from {_PKG}.model import SliceImage\ndef describe(image: SliceImage) -> str: ...",
        f"from {_PKG}.model import SliceImage\nclass _Rendered:\n    image: SliceImage",
        f"from {_PKG}.model import StirCheck\nclass Service(Protocol):\n    def test(self) -> StirCheck: ...",
    ],
)
def no_model_through_viewmodel(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans a view model with a public member whose type is the model's."""
    model = dict[str, str]()
    for node in ast.walk(file.tree):
        if isinstance(node, ast.ImportFrom) and "model" in (node.module or "").split("."):
            model.update({a.asname or a.name: a.name for a in node.names})

    def of_model(annotation: ast.AST | None) -> list[str]:
        words = set(re.findall(r"\w+", ast.unparse(annotation))) if annotation is not None else set[str]()
        return sorted(model[word] for word in words & model.keys())

    for scope in (file.tree, *(node for node in file.tree.body if isinstance(node, ast.ClassDef))):
        for node in scope.body:  # OPTIONS = ChoiceOptions.from_enum(Mode), or mode = Observed(Mode.A)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                kinds = {n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)} & model.keys()
                for target in node.targets:
                    if kinds and isinstance(target, ast.Name) and not target.id.startswith("_"):
                        yield node, f"`{target.id}` gives the view a `{model[min(kinds)]}` of the model"
    for owner in ast.walk(file.tree):
        if not isinstance(owner, ast.ClassDef) or owner.name.startswith("_"):
            continue
        if any(ast.unparse(base).endswith("Protocol") for base in owner.bases):
            continue  # a service that a view model is given, and the view never sees
        for member in owner.body:
            public: list[tuple[ast.AST, str, ast.AST | None]]
            if isinstance(member, ast.AnnAssign) and isinstance(member.target, ast.Name):
                public = [(member, member.target.id, member.annotation)]
            elif isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                public = [(member, member.name, member.returns)]
                public += [
                    (inner, inner.target.attr, inner.annotation)
                    for inner in ast.walk(member)
                    if isinstance(inner, ast.AnnAssign) and isinstance(inner.target, ast.Attribute)
                ]
                given = {a.arg: a.annotation for a in ast.walk(member.args) if isinstance(a, ast.arg)}
                public += [  # self.data = data
                    (inner, target.attr, given.get(inner.value.id))
                    for inner in ast.walk(member)
                    if isinstance(inner, ast.Assign) and isinstance(inner.value, ast.Name)
                    for target in inner.targets
                    if isinstance(target, ast.Attribute)
                ]
            else:
                continue
            for where, name, annotation in public:
                for kind in of_model(annotation) if not name.startswith("_") else ():
                    yield where, f"`{owner.name}.{name}` gives the view a `{kind}` of the model"


def _in_error(file: File, node: ast.AST) -> bool:
    """Whether a text is for an error, a warning, the log or debugging, not for the window."""
    around: Iterable[ast.AST] = file.parents(node)
    return any(
        (isinstance(p, ast.Assign) and ast.unparse(p.targets[0]) in {"msg", "message"})
        or (isinstance(p, ast.Call) and re.match(r"((warnings|_?log|_?logger|logging)\.|\w*Error\()", ast.unparse(p)))
        or isinstance(p, (ast.Raise, ast.Assert))
        or (isinstance(p, ast.FunctionDef) and p.name in {"__repr__", "__str__"})
        for p in around
    )


@file_rule(
    help="Give the parts as data (fields, an enum), and write the text in viewmodel/formatting.py or options.py.",
    bad=[
        "def title(s):\n    return f'Sinogram  segment {s}'",
        "from enum import Enum\nclass Mode(Enum):\n    A = 'Single TOF bin'",
        "NO_GEOMETRY = 'No scanner geometry in this data'",
        "HS = FileType('.hs', 'Interfile (read with STIR)')",
        "LABELS = {'segment': 'Segment'}",
        "def label():\n    return 'Axial position'",
    ],
    good=[
        "def f(x):\n    raise ValueError(f'segment {x} is outside the data')",
        "class A:\n    def __repr__(self) -> str:\n        return f'A({1})'",
        "from enum import Enum\nclass Mode(Enum):\n    A = 'sinogram'\n    B = 2",
        "k = at(table, 3, 'TOF bin')",
        "def f(x):\n    msg = f'segment {x} is missing'\n    raise ValueError(msg)",
        "def f(x):\n    return ValueError(f'segment {x} is missing')",
        "import warnings\nwarnings.warn(f'segment {1} is missing', stacklevel=2)",
        '__all__ = ["ProjDataset"]\nAXES = ("segment", "axial")\nclass A:\n    """Holds a segment."""\n    x: "A"',
    ],
)
def no_display_text_in_model(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans writing titles, labels and messages for the user in the model. Text of errors is fine."""
    documentation = _docstrings(file.tree)
    for node in ast.walk(file.tree):
        if node in documentation or _in_error(file, node):
            continue
        if isinstance(node, ast.JoinedStr):
            if not any(isinstance(p, ast.JoinedStr) for p in file.parents(node)):
                yield node, "the model writes text for the screen"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            parents = list(file.parents(node))
            if any(isinstance(p, ast.JoinedStr) for p in parents):
                continue
            is_member = (
                len(parents) > 1
                and isinstance(parents[0], ast.Assign)
                and isinstance(parents[1], ast.ClassDef)
                and any(ast.unparse(base).endswith("Enum") for base in parents[1].bases)
            )
            is_label = is_member or isinstance(parents[0], ast.Return)
            is_label = is_label or (isinstance(parents[0], ast.Dict) and node in parents[0].values)
            if re.match(r"[A-Z][a-z]*\b" if is_label else r"[A-Z]\w* \(?\w+ \w", node.value):
                yield node, f"`{node.value}` is a label for the screen"
