# SPDX-License-Identifier: Apache-2.0
"""The hard MVVM boundary as guardlint rules: ``model <- viewmodel <- view``.

The rules do not look at the path: ``guardlint.toml`` says in ``only-in`` and ``allow-in`` which layer each one is
for (``guardlint test`` gives the examples a path outside the project, so a rule that read it could not be tested).
"""

import ast
import re
from collections.abc import Iterable, Iterator, Set

from guardlint import File, Use, file_rule, rule
from mvvm_names import PKG, VM, is_private, is_reached_from_view_model, names_below, public_names, view_models

# ---- what a layer may import, and how it could still reach a file ---------------------------------------------------

# Python's own modules that only calculate, or describe the code: any layer may use them. Not here: files, processes,
# threads, the network, the environment and the clock.
_PURE = frozenset(
    [
        "__future__",
        "abc",
        "bisect",
        "cmath",
        "collections",
        "collections.abc",
        "contextlib",
        "copy",
        "dataclasses",
        "decimal",
        "enum",
        "fractions",
        "functools",
        "heapq",
        "itertools",
        "logging",
        "math",
        "numbers",
        "operator",
        "re",
        "statistics",
        "string",
        "textwrap",
        "types",
        "typing",
        "unicodedata",
        "warnings",
        "weakref",
    ]
)
_NUMPY = frozenset(
    {"numpy", "numpy.typing", "numpy.fft", "numpy.lib.stride_tricks", "numpy.linalg", "numpy.ma", "numpy.polynomial"}
)
_MAY_IMPORT = {
    "model": _PURE | _NUMPY,
    "view model": _PURE
    | _NUMPY
    | {"json", "os", "os.path", "pathlib", "urllib.parse"},  # for paths, and for text it is given
    "view": _PURE
    | _NUMPY
    | {"PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "pyqtgraph", "pyqtgraph.exporters"}
    | {"html", "pathlib", "typing_extensions"},
}
_PATH_METHODS = [
    "chmod",
    "cwd",
    "exists",
    "expanduser",
    "glob",
    "group",
    "hardlink_to",
    "home",
    "is_dir",
    "is_file",
    "is_mount",
    "is_symlink",
    "iterdir",
    "lchmod",
    "lstat",
    "mkdir",
    "open",
    "owner",
    "read_bytes",
    "read_text",
    "readlink",
    "rename",
    "replace",
    "resolve",
    "rglob",
    "rmdir",
    "samefile",
    "stat",
    "symlink_to",
    "touch",
    "unlink",
    "write_bytes",
    "write_text",
]
_NUMPY_FILES = [
    "fromfile",
    "fromregex",
    "genfromtxt",
    "lib.format.open_memmap",
    "lib.npyio.DataSource",
    "load",
    "loadtxt",
    "memmap",
    "save",
    "savetxt",
    "savez",
    "savez_compressed",
    "ndarray.dump",
    "ndarray.tofile",
]
_READS_FILES = [
    "builtins.__import__",
    "builtins.input",
    "builtins.open",
    "contextlib.chdir",
    "logging.FileHandler",
    "logging.basicConfig",
    *(f"pathlib.Path.{name}" for name in _PATH_METHODS),
    *(f"numpy.{name}" for name in _NUMPY_FILES),
]
# all of ``os`` reaches outside the program but these, which only take a path apart or put it together
_OS_FOR_PATHS = re.compile(
    r"PathLike|fspath|fsdecode|fsencode|path|(path\.)?(sep|altsep|extsep|pathsep|linesep|curdir|pardir|name)(\.\w+)?"
    r"|path\.(abspath|basename|commonpath|commonprefix|dirname|isabs|join|normcase|normpath|relpath|split\w*)"
)
_QT_FILES = [
    f"PySide6.QtCore.{name}"
    for name in [
        "QDir",
        "QDirIterator",
        "QFile",
        "QFileInfo",
        "QFileSystemWatcher",
        "QLibrary",
        "QLockFile",
        "QProcess",
        "QProcessEnvironment",
        "QRunnable",
        "QSaveFile",
        "QSettings",
        "QSharedMemory",
        "QStandardPaths",
        "QStorageInfo",
        "QTemporaryDir",
        "QTemporaryFile",
        "QThread",
        "QThreadPool",
    ]
]


# ---- imports ----------------------------------------------------------------------------------------------------


def _imported(node: ast.AST) -> list[str]:
    return [alias.name for alias in node.names] if isinstance(node, ast.ImportFrom) else []


@rule(
    uses=[f"{PKG}.{name}" for name in ("view", "viewmodel", "app", "cli")],
    help="Data and domain logic must not know who shows it. Move the shared type down into model/, or pass a callable "
    "in from app.py.",
    bad=[
        f"from {PKG}.viewmodel import ViewerViewModel",
        f"from {PKG} import view",
        f"def f():\n    import {PKG}.view.theme",
        f"import importlib\nimportlib.import_module('{PKG}.view')",
    ],
    good=[f"from {PKG}.model import Selection", f"from {PKG}.stir_interface import open_stir_source"],
)
def no_upward_import(use: Use) -> Iterator[str]:
    """Bans importing the view, the view model or the application from the layers below them."""
    yield f"`{use.name}` is above this layer"


@rule(
    uses=[f"{PKG}.{name}" for name in ("sources", "stir_interface")],
    help="The model is given its data as a `ProjDataSource`, and does not know where it comes from.",
    bad=[
        f"def f():\n    from {PKG}.sources import make_demo_source",
        f"from {PKG}.stir_interface import open_stir_source",
    ],
    good=[f"from {PKG}.model.info import ProjDataSource"],
)
def no_data_source_in_model(use: Use) -> Iterator[str]:
    """Bans a model that imports the code that reads its data."""
    yield f"the model may not depend on `{use.name}`"


@rule(
    uses=[f"{PKG}.sources"],
    help="sources/ chooses between the kinds of file and uses stir_interface/, never the other way round.",
    bad=[f"from {PKG}.sources.loader import make_source"],
    good=[f"from {PKG}.model import ProjDataSource"],
)
def no_sources_in_stir_interface(use: Use) -> Iterator[str]:
    """Bans a STIR layer that imports the other data sources."""
    yield f"the STIR layer may not depend on `{use.name}`"


@rule(
    uses=[f"{PKG}.{name}" for name in ("view", "sources", "stir_interface", "app", "cli")],
    help="A view model depends on model/ alone. Take what it needs as a constructor argument that app.py fills in, "
    "such as `source_factory`.",
    bad=[
        f"from {PKG}.sources import make_demo_source",
        f"from {PKG}.stir_interface.stir_config import StirSetupActions",
        f"from {PKG}.view.theme import DARK",
    ],
    good=[f"from {PKG}.model import Selection\nfrom {PKG}.viewmodel.options import LevelMode"],
)
def viewmodel_imports_model_only(use: Use) -> Iterator[str]:
    """Bans a view model that imports the view, a data source or the STIR layer."""
    yield f"a view model may not depend on `{use.name}`"


@rule(
    uses=[f"{PKG}.{name}" for name in ("sources", "stir_interface", "app", "cli")],
    help="The view gets data only through its view model. Add a command there, and inject the source in app.py.",
    bad=[f"from {PKG}.sources import make_demo_source", f"from {PKG}.stir_interface import open_stir_source"],
    good=[f"from {PKG}.viewmodel import ViewerViewModel"],
)
def no_data_source_in_view(use: Use) -> Iterator[str]:
    """Bans a view that reaches past its view model to a data source, STIR or the application."""
    yield f"the view may not depend on `{use.name}`"


@file_rule(
    uses=[
        f"{PKG}.model",
        *public_names("model", members=False),
    ],
    unknown=False,
    help="Ask the view model: a flag (`vm.can_play`) instead of a test on a model value, and `ChoiceOptions` or a "
    "display dataclass instead of a model type.",
    bad=[
        f"from {PKG}.model import DIMENSIONS",
        f"from {PKG}.model.dataset import ProjDataset",
        f"import {PKG}.model",
        f"from {PKG}.viewmodel.viewer_viewmodel import ProjDataset\ndef f(data: ProjDataset): ...",
    ],
    good=[f"from {PKG}.viewmodel import SLICE_MODE_OPTIONS, LevelMode\nprint(SLICE_MODE_OPTIONS, LevelMode.LOCKED)"],
)
def no_model_in_view(file: File) -> Iterator[tuple[Use, str]]:
    """Bans the model in the view, also when it comes through a view-model module."""
    imports = [use for use in file.uses if use.name == f"{PKG}.model"]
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
    good=[f"from {PKG}.stir_interface import open_stir_source"],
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


def _not_listed(file: File, layer: str, others: Set[str]) -> Iterator[tuple[ast.AST, str]]:
    """The imports that ``_MAY_IMPORT`` does not have for ``layer``. ``others``: packages that another rule is about."""
    allowed = _MAY_IMPORT[layer]
    for node in ast.walk(file.tree):
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            # `from PySide6 import QtCore` names a module, and `from math import pi` something in one
            names = [node.module]
            if node.module not in allowed:
                names = [f"{node.module}.{alias.name}" for alias in node.names]
        for name in names:
            if name not in allowed and name.partition(".")[0] not in {PKG, *others}:
                yield node, f"`{name}` is not on the list of what the {layer} may import"


_LISTED = (
    "`_MAY_IMPORT` in lint/mvvm_rules.py is the list. Add a module only if it reaches nothing outside the program. "
)


@file_rule(
    help=_LISTED + "Put what reads files or needs another package in sources/ or stir_interface/.",
    bad=[
        "import scipy.ndimage",
        "def f():\n    from matplotlib import pyplot",
        "import os",
        "import pathlib",
        "import threading",
        "from concurrent.futures import ThreadPoolExecutor",
        "import logging.handlers",
        "import socket as s",
    ],
    good=[
        "from __future__ import annotations\nimport collections.abc\nimport numpy.typing as npt\nfrom numpy import typing\nfrom numpy.linalg import norm",
        f"import {PKG}.model\nfrom . import observable\nimport PySide6, stir",  # other rules report the last two
        "from dataclasses import dataclass, replace\nfrom collections import abc\nimport math, logging",
    ],
)
def only_listed_imports_in_model(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans every import in the model but a list of modules that only calculate."""
    yield from _not_listed(file, "model", {"PySide6", "pyqtgraph", "stir"})


@file_rule(
    help=_LISTED + "Take a callable or a service in the constructor, and let app.py pass the real one.",
    bad=[
        "import subprocess",
        "import threading",
        "from http import client",
        "import scipy",
        "import time",
        "from urllib.request import urlopen",
        "from urllib import request",
    ],
    good=[
        "from urllib.parse import unquote\nfrom urllib import parse",
        "import json, os\nimport os.path\nfrom os import path\nfrom pathlib import Path\nimport numpy as np",
    ],
)
def only_listed_imports_in_viewmodel(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans every import in the view model but a list of modules that only calculate."""
    yield from _not_listed(file, "view model", {"PySide6", "pyqtgraph", "stir"})


@file_rule(
    help=_LISTED + "Give the view model a command for it, with a service that app.py injects.",
    bad=[
        "import os",
        "import threading",
        "import http.client",
        "import json",
        "from PySide6 import QtCore, QtNetwork",
        "from PySide6.QtNetwork import QTcpSocket",
        "import matplotlib",
    ],
    good=[
        "from PySide6 import QtCore, QtGui, QtWidgets\nfrom PySide6.QtCore import Qt\nimport pyqtgraph as pg",
        "import html, math\nfrom pathlib import PurePath\nfrom pyqtgraph.exporters import ImageExporter",
    ],
)
def only_listed_imports_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans every import in the view but Qt, pyqtgraph and a list of modules that only calculate."""
    yield from _not_listed(file, "view", {"stir"})


# ---- the view and its view model --------------------------------------------------------------------------------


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
            known |= {name for name, value in given if is_reached_from_view_model(value, known, attributes)}
        # but not one that is also given a value of its own, as in data = data.copy()
        known -= {name for name, value in given if not is_reached_from_view_model(value, known, attributes)}
        for node in body:
            is_write = isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del))
            if is_write and is_reached_from_view_model(node.value, known - names, set()):
                yield node


@rule(
    uses=public_names("model", members=True),
    unknown=False,
    help="The view model shall answer that question: give it a property with the plain value, such as "
    "`vm.tof_available` for `vm.dataset.info.is_tof`.",
    bad=[
        f"from {PKG}.model import ProjDataset\ndef f(all: list[ProjDataset]):\n    return [x.info for x in all]",
        f"from {PKG}.model import Selection\ndef f(sel: Selection | None):\n    return sel and sel.with_value",
    ],
    good=[
        VM + "def f(vm: ViewerViewModel, box):\n    print(vm.tof_available, vm.image and vm.image.data, box.info)",
    ],
)
def no_model_member_in_view(use: Use) -> Iterator[str]:
    """Bans a view that uses an object of the model, however it got it. Follows types."""
    if use.certain:
        yield f"`{use.name.removeprefix(PKG + '.')}` belongs to the model"


@file_rule(
    uses=public_names("viewmodel", members=True),
    unknown=False,
    help="Call a command of the view model, such as `vm.pane.set_fps(8)`. A write skips its checks and its transaction.",
    bad=[
        VM + "def f(vm: ViewerViewModel):\n    vm.fps = 8",
        VM + "class W:\n    def __init__(self, vm: ViewerViewModel):\n        self.vm = vm\n"
        "    def g(self):\n        self.vm.fps += 1",
        "def f(vm: 'ViewerViewModel'):\n    vm.pane.fps, x = 8, 1",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        del self.vm.rows[0]",
        "def f(vm: 'ViewerViewModel | None'):\n    setattr(vm, 'fps', 8)",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        vm = self.vm\n        vm.fps = 8",
        VM + "def f(vms: list[ViewerViewModel]):\n    for x in vms:\n        x.status = ''",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        im = self.vm.image\n        im.data[im.data < 0] = 0",
        "def f(vm: 'ViewerViewModel'):\n    if (im := vm.image) is not None:\n        data = im.data\n        data[0] = 0",
    ],
    good=[
        VM + "class W:\n    def __init__(self, vm: ViewerViewModel):\n        self.vm = vm\n        self.fps = vm.fps",
        VM + "def f(vm: ViewerViewModel):\n    vm.set_fps(8)\n    x = vm.fps",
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
    names, attributes = view_models(file.tree)
    for node in _writes_through_a_local(file.tree, names, attributes):
        if node not in known:
            known.add(node)
            yield node, f"the view changes `{ast.unparse(node)}`, which it got from the view model"
    for node in ast.walk(file.tree):
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if node not in known and is_reached_from_view_model(node.value, names, attributes):
                yield node, f"the view changes `{ast.unparse(node)}` itself"
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"setattr", "delattr"}
            and node.args
            and is_reached_from_view_model(node.args[0], names, attributes)
        ):
            yield node, f"the view changes `{ast.unparse(node.args[0])}` itself"


@file_rule(
    help="app.py builds the view models and hands them to the view. For a second window, ask the first view model for "
    "one, as `vm.open_stir_setup()` does.",
    bad=[VM + "vm = ViewerViewModel(open)", "from . import viewmodel\nvm = viewmodel.PaneViewModel()"],
    good=[VM + "class W:\n    def __init__(self, vm: ViewerViewModel): ...", "setup = vm.open_stir_setup()"],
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
        f"from {PKG}.viewmodel.viewer_viewmodel import _LevelLock",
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
    names, attributes = view_models(file.tree)
    for node in ast.walk(file.tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if is_private(alias.name) and node.module:  # `from . import _compat` is a module of this folder
                    yield node, f"`{alias.name}` is private to `{node.module}`"
        elif isinstance(node, ast.Attribute) and is_private(node.attr):
            owner = node.value.func if isinstance(node.value, ast.Call) else node.value
            if node.attr in own and not is_reached_from_view_model(node.value, names, attributes):
                continue  # another object of a class in this file, as in `self._a == other._a`
            if not (isinstance(owner, ast.Name) and owner.id in {"self", "cls", "super"}):
                yield node, f"`{node.attr}` is private to the class of `{ast.unparse(node.value)}`"


# ---- what each layer does ---------------------------------------------------------------------------------------


def _only_names_a_type(file: File, use: Use) -> bool:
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


def _reaches_outside(file: File) -> Iterator[tuple[Use | ast.AST, str]]:
    """The uses of files, processes and the environment."""
    for use in file.uses:
        if not (use.name.startswith("PySide6.") and _only_names_a_type(file, use)):
            yield use, f"`{use.name}` reaches outside the program"
    for node, name in names_below(file, "os"):
        if not _OS_FOR_PATHS.fullmatch(name):
            yield node, f"`os.{name}` reaches outside the program"


@file_rule(
    uses=[*_READS_FILES, *_QT_FILES],
    unknown=False,
    help="Give the view model a command for it, with a service that app.py injects (as `StirSetupService`). The view "
    "may ask for a path in a file dialog, and use a `QSettings` that it is given.",
    bad=[
        "from pathlib import Path\nPath('a').read_text(encoding='utf-8')",
        "from pathlib import Path\nPath('a').rename('b')",
        "open('a')",
        "import os\nos.environ['HOME']",
        "import os\nos.rename('a', 'b')",
        "from PySide6 import QtCore\nQtCore.QSettings('a', 'b')",
        "from PySide6 import QtCore\nQtCore.QFileInfo('a').exists()",
        "from PySide6 import QtCore\nQtCore.QThread()",
        "from PySide6 import QtCore\nclass Loader(QtCore.QThread): ...",
        "from PySide6.QtCore import QRunnable\nclass Job(QRunnable): ...",
        "from PySide6.QtCore import QSettings\nclass Store(QSettings): ...",
        "from PySide6.QtCore import QSettings\nmake = QSettings\nmake('a', 'b')",
        "from PySide6.QtCore import QSettings\nQSettings.setDefaultFormat(QSettings.Format.IniFormat)",
        "from PySide6 import QtCore\nQtCore.QThreadPool.globalInstance().start(print)",
        "from PySide6 import QtCore\nQtCore.QProcess.startDetached('ls')",
        "from PySide6.QtCore import QFile\nQFile.exists('a')",
        "import numpy as np\ndef f(data: np.ndarray):\n    data.tofile('a')",
        "import os\nos.path.isfile('a')",
    ],
    good=[
        "from pathlib import PurePath\nPurePath('a').name",
        "def f(rail, box):\n    rail.open('data')\n    box.exists()\n    'a'.replace('a', 'b')",
        "from PySide6 import QtCore\ndef f(settings: QtCore.QSettings | None) -> QtCore.QSettings: ...",
        "from PySide6.QtCore import QSettings\nclass W:\n    kept: 'QSettings | None' = None",
    ],
)
def no_io_in_view(file: File) -> Iterator[tuple[Use | ast.AST, str]]:
    """Bans files, processes, threads and the environment in the view."""
    yield from _reaches_outside(file)


@file_rule(
    uses=[*_READS_FILES, "sys.version_info"],
    unknown=False,
    help="Take a callable or a service (a Protocol, as `StirSetupService`) in the constructor, and let app.py pass the "
    "real one. Then the view model can be tested without a disk.",
    bad=[
        "from pathlib import Path\nPath('a').exists()",
        "import os\nos.getenv('HOME')",
        "import os\nos.system('ls')",
        "from os import system as run\nrun('ls')",
        "import os.path\nos.path.getsize('a')",
        "from os import path\npath.exists('a')",
        "import numpy as np\nnp.loadtxt('a')",
        "import numpy as np\nnp.lib.format.open_memmap('a', mode='w+')",
        "import numpy as np\nnp.lib.npyio.DataSource()",
        "import contextlib\ncontextlib.chdir('a')",
        "import logging\nlogging.basicConfig(filename='a')",
        "__import__('subprocess')",
        "import sys\nsys.version_info",
    ],
    good=[
        "from pathlib import Path\nPath('a/b').name\nPath('a').absolute()",
        "import os\nos.fspath('a')\nos.path.normcase(os.path.abspath('a'))\ndef f(x: os.PathLike[str]): ...",
        "class Service:\n    def save(self): ...\nService().save()",
        "import os\nos.sep.join(['a']) + os.linesep.join(['a']) + os.path.sep.join('a')",
        "from os import path\ndef f(path: str):\n    return path.upper()",
    ],
)
def no_io_in_viewmodel(file: File) -> Iterator[tuple[Use | ast.AST, str]]:
    """Bans files, processes and the environment in a view model."""
    yield from _reaches_outside(file)


@file_rule(
    uses=_READS_FILES,
    unknown=False,
    help="The model is given its data as a `ProjDataSource`. Read the file in sources/ or stir_interface/.",
    bad=[
        "open('a')",
        "import numpy as np\nnp.load('a.npy')",
        "import numpy as np\ndef f(data: np.ndarray):\n    data.tofile('a')",
        "import logging\nlogging.FileHandler('a')",
    ],
    good=["import numpy as np\nnp.zeros(3).copy()\ndef f(source):\n    source.load('a')"],
)
def no_io_in_model(file: File) -> Iterator[tuple[Use | ast.AST, str]]:
    """Bans files in the model."""
    yield from _reaches_outside(file)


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
