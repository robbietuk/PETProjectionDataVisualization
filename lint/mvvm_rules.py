# SPDX-License-Identifier: Apache-2.0
"""The hard MVVM boundary as guardlint rules: ``model <- viewmodel <- view``.

The rules do not look at the path: ``guardlint.toml`` says in ``only-in`` and ``allow-in`` which layer each one is
for (``guardlint test`` gives the examples a path outside the project, so a rule that read it could not be tested).
"""

import ast
import re
from collections.abc import Iterable, Iterator, Set

from guardlint import File, Use, file_rule, rule
from mvvm_names import (
    PKG,
    VM,
    docstrings,
    is_private,
    is_reached_from_view_model,
    names_below,
    only_names_a_type,
    public_names,
    view_models,
)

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
# of those, what is for calculating with data. Nor does the view need all of `operator`, see `no-statistics-in-view`
_FOR_DATA = frozenset({"bisect", "cmath", "decimal", "fractions", "heapq", "statistics"})
_NUMPY = frozenset(
    {"numpy", "numpy.typing", "numpy.fft", "numpy.lib.stride_tricks", "numpy.linalg", "numpy.ma", "numpy.polynomial"}
)
_MAY_IMPORT = {
    "model": _PURE | _NUMPY,
    "view model": _PURE
    | _NUMPY
    | {"json", "os", "os.path", "pathlib", "urllib.parse"},  # for paths, and for text it is given
    "view": (_PURE - _FOR_DATA)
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
    uses=[f"{PKG}.{name}" for name in ("view", "sources", "stir_interface", "system", "app", "cli")],
    help="A view model depends on model/ alone. Take what it needs as a constructor argument that app.py fills in, "
    "such as `source_factory`.",
    bad=[
        f"from {PKG}.sources import make_demo_source",
        f"from {PKG}.stir_interface.stir_config import StirSetupActions",
        f"from {PKG}.view.theme import DARK",
        f"from {PKG}.system.files import write_file",
    ],
    good=[f"from {PKG}.model import Selection\nfrom {PKG}.viewmodel.options import LevelMode"],
)
def viewmodel_imports_model_only(use: Use) -> Iterator[str]:
    """Bans a view model that imports the view, a data source, the STIR layer or the code for the operating system."""
    yield f"a view model may not depend on `{use.name}`"


@rule(
    uses=[f"{PKG}.{name}" for name in ("sources", "stir_interface", "system", "app", "cli")],
    help="The view gets data only through its view model. Add a command there, and inject the source in app.py.",
    bad=[
        f"from {PKG}.sources import make_demo_source",
        f"from {PKG}.stir_interface import open_stir_source",
        f"from {PKG}.system.files import write_file",
    ],
    good=[f"from {PKG}.viewmodel import ViewerViewModel"],
)
def no_data_source_in_view(use: Use) -> Iterator[str]:
    """Bans a view that reaches past its view model to a data source, STIR, the operating system or the application."""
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
        "import heapq",
        "from decimal import Decimal",
    ],
    good=[
        "from PySide6 import QtCore, QtGui, QtWidgets\nfrom PySide6.QtCore import Qt\nimport pyqtgraph as pg",
        "import functools, itertools\nfrom functools import partial\nfrom operator import attrgetter",
        "import html, math\nfrom pathlib import PurePath\nfrom pyqtgraph.exporters import ImageExporter",
    ],
)
def only_listed_imports_in_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans every import in the view but Qt, pyqtgraph and a list of modules that only calculate."""
    yield from _not_listed(file, "view", {"stir", "statistics"})  # `no-statistics-in-view` is about that one


# ---- the view and its view model --------------------------------------------------------------------------------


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


def _reaches_outside(file: File) -> Iterator[tuple[Use | ast.AST, str]]:
    """The uses of files, processes and the environment."""
    for use in file.uses:
        if not (use.name.startswith("PySide6.") and only_names_a_type(file, use)):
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


@file_rule(
    help="Name what it means (an enum, such as `Role.WARNING`) and let view/theme.py choose how that looks.",
    bad=["text = '<b>Total</b>'", "text = f'<br>{1}'", "def f(QColor): return QColor(1)"],
    good=['"""Says <b>."""\nx = "a < b, issue #12"', "text = 'conda env list'"],
)
def no_look_below_view(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans HTML and names of Qt classes in the view model and the model."""
    documentation = docstrings(file.tree)
    for node in ast.walk(file.tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node not in documentation:
            found = re.search(r"</?(?:b|i|br|p|span|div|font|a|html|table)\b[^<>]*>", node.value)
            if found:
                yield node, f"`{found[0]}` says how it looks"
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = node.id if isinstance(node, ast.Name) else node.attr
            if re.fullmatch(r"Q[A-Z][a-z]\w+", name):
                yield node, f"`{name}` is the name of a Qt class"


_AN_ERROR = re.compile(r"(.*\.)?\w*(Error|Exception|Warning)")


def _errors(tree: ast.Module) -> set[str]:
    """The classes of a file that are exceptions, also with a name that does not say so."""
    found = set[str]()
    before = -1
    while len(found) > before:
        before = len(found)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                bases = [ast.unparse(base) for base in node.bases]
                if any(base in found or _AN_ERROR.fullmatch(base) for base in bases):
                    found.add(node.name)
    return found


def _in_error(file: File, node: ast.AST, errors: Set[str]) -> bool:
    """Whether a text is for an error, a warning, the log or debugging, not for the window. ``errors``: the classes of
    this file that are exceptions."""

    def is_for_one(call: ast.Call) -> bool:
        name = ast.unparse(call.func)
        if name.endswith(".__init__"):  # super().__init__(...) in an exception
            owner = next((p for p in file.parents(call) if isinstance(p, ast.ClassDef)), None)
            return owner is not None and (owner.name in errors)
        return (
            name in errors
            or bool(_AN_ERROR.fullmatch(name))
            or name.endswith(".add_note")
            or bool(re.match(r"(warnings|_?log|_?logger|logging)\.", name))
        )

    around: Iterable[ast.AST] = file.parents(node)
    return any(
        (isinstance(p, ast.Assign) and ast.unparse(p.targets[0]) in {"msg", "message"})
        or (isinstance(p, ast.Call) and is_for_one(p))
        or isinstance(p, (ast.Raise, ast.Assert))
        or (isinstance(p, ast.FunctionDef) and p.name in {"__repr__", "__str__"})
        for p in around
    )


def _reads_like_words(node: ast.AST) -> bool:
    """Whether the fixed part of a text has a word and a space, as ``f"segment {s}"`` and not ``f"{s}:{bin}"``."""
    fixed = [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    without_fields = (re.sub(r"%[-+ #0-9.*]*\w|\{[^{}]*\}", "", text) for text in fixed)
    return any(re.search(r"[A-Za-z].*\s|\s.*[A-Za-z]", text) for text in without_fields)


def _is_key(file: File, node: ast.AST, *, has_words: bool) -> bool:
    """Whether a text is only looked up, as in ``cache[f"{segment}:{bin}"]``. A text that is put in as a key, or only
    named one, could also be the label of a row, so there it may not read like words (``has_words``)."""
    inner = node
    around, *outer = file.parents(node)
    while isinstance(around, ast.Tuple) and outer:  # one part of the key
        inner, (around, *outer) = around, outer
    match around:
        case ast.Subscript(slice=index, ctx=how) if index is inner:
            return not isinstance(how, ast.Store) or not has_words
        case ast.Compare(left=left, ops=[ast.In() | ast.NotIn()]):
            return left is inner
        case ast.Call(func=ast.Attribute(attr="get" | "pop"), args=[first, *_]):
            return first is inner
        case ast.Call(func=ast.Attribute(attr="setdefault"), args=[first, *_]) if first is inner:
            return not has_words
        case ast.Dict(keys=keys) if any(inner is key for key in keys):
            return not has_words
        case ast.DictComp(key=key) if key is inner:
            return not has_words
        case ast.keyword(arg=str(name)):
            pass
        case ast.Assign(targets=[target]) | ast.AnnAssign(target=target):
            name = ast.unparse(target)
        case ast.Return():
            name = next((p.name for p in outer if isinstance(p, ast.FunctionDef)), "")
        case _:
            return False
    return bool(re.search(r"(^|[._])key$", name)) and not has_words


def _is_for_the_program(file: File, node: ast.AST, errors: Set[str]) -> bool:
    """Whether a text that is put together here is only for an error or a key, also through a variable."""

    has_words = _reads_like_words(node)

    def is_for_it(text: ast.AST) -> bool:
        return _in_error(file, text, errors) or _is_key(file, text, has_words=has_words)

    if is_for_it(node):
        return True
    inner = node
    around, *outer = file.parents(node)
    while isinstance(around, ast.IfExp) and inner is not around.test and outer:
        inner, (around, *outer) = around, outer
    match around:
        case (
            ast.Assign(targets=[ast.Name(id=name)])
            | ast.AnnAssign(target=ast.Name(id=name))
            | ast.AugAssign(target=ast.Name(id=name))
        ):
            function = next((p for p in outer if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef))), None)
        case _:
            return False
    if function is None:  # another module could use it
        return False
    uses = [n for n in ast.walk(function) if isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load)]
    return bool(uses) and all(map(is_for_it, uses))


def _builds_text(node: ast.AST) -> bool:
    """Whether a text is put together here: with an f-string, `%`, `+`, `format()` or `.format()`."""
    if isinstance(node, ast.BinOp):
        sides = [n.value for n in (node.left, node.right) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        if isinstance(node.op, ast.Mod):
            return isinstance(node.left, ast.Constant) and isinstance(node.left.value, str)
        # not name + ".hs", and not key + " :="
        return isinstance(node.op, ast.Add) and any(re.search(r" .*[A-Za-z]|[A-Za-z].* ", side) for side in sides)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "format":
        return isinstance(node.func.value, ast.Constant)
    is_format = isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "format"
    return is_format or isinstance(node, ast.JoinedStr)


def _label_at(file: File, node: ast.Constant) -> str:
    """The expression for what counts as a label where ``node`` stands."""
    inner: ast.AST = node
    around, *outer = file.parents(node)
    while isinstance(around, ast.IfExp) and inner is not around.test:
        inner, (around, *outer) = around, outer
    is_member = (
        bool(outer)
        and isinstance(outer[0], ast.ClassDef)
        and any(ast.unparse(base).endswith("Enum") for base in outer[0].bases)
    )
    if isinstance(around, ast.Return) or (isinstance(around, ast.Assign) and is_member):
        return _LABEL
    if isinstance(around, ast.Dict) and inner in around.values:
        return _LABEL
    name = ""
    if isinstance(around, ast.keyword):
        name = around.arg or ""
    elif isinstance(around, (ast.Assign, ast.AnnAssign)) and inner is around.value:
        name = ast.unparse(around.targets[0] if isinstance(around, ast.Assign) else around.target)
    if _FOR_TEXT.search(name):
        return rf"{_LABEL}|\w+( \w+){{2}}"
    # not "number of time frames" or "GE Discovery", which are keys and values of a header
    return r"[A-Z]\w* \(?\w+ \w" + (r"|\w+( \w+){4}" if name else "")


_PHRASE = r"[A-Z]\w* \(?\w"
_LABEL = rf"[A-Z][a-z]*\b|{_PHRASE}"
_FOR_TEXT = re.compile(r"(title|label|text|description|caption|heading|note|tip|message)s?$", re.IGNORECASE)


_FOR_THE_PROGRAM = [
    "return self.cache[f'{a}:{b}']",
    "return self.cache[f'segment {a}']",
    "return self.cache[f'{a}:{b}', 1]",
    "return self.cache['%d/%d' % (a, b)]",
    "return self.cache['{}:{}'.format(a, b)]",
    "self.cache[f'{a}:{b}'] = 1",
    "del self.cache[f'{a}:{b}']",
    "return self.cache.get(f'{a}:{b}')",
    "return self.cache.setdefault(f'{a}:{b}', [])",
    "return f'{a}:{b}' in self.cache",
    "return {f'{a}:{b}': 1}",
    "return {f'{one}:{b}': one for one in a}",
    "return self.cached(1, key=f'{a}:{b}')",
    "self._key = f'{a}:{b}'",
    "key = f'{a}:{b}'\n    return self.cached(key)",
    "name = f'{a}:{b}'\n    if name not in self.cache:\n        self.cache[name] = 1\n    return self.cache[name]",
    "def cache_key():\n        return f'{a}:{b}'",
    "text = f'segment {a} is missing'\n    raise ValueError(text)",
    "text = f'segment {a}' if a else f'view {b}'\n    raise ValueError(text) from None",
    "text: str = 'segment %d is missing' % a\n    return ValueError(text)",
    "text = f'segment {a}'\n    text += f' of {b}'\n    logger.info(text)\n    raise OSError(text)",
    "error = self.error\n    error.add_note(f'in segment {a}')",
]
_FOR_THE_SCREEN = [
    "return {f'Segment {a}': 1}",
    "return {'a': f'{a}:{b}'}",
    "return {f'Segment {one}': one for one in a}",
    "self.rows[f'Segment {a}'] = 1",
    "name = f'Segment {a}'\n    self.rows[name] = 1",
    "name = f'Segment {a}'\n    return {name: 1}",
    "self.cache['a'] = f'{a}:{b}'",
    "return self.cache.get('a', f'{a}:{b}')",
    "return self.cache[f'{a}:{b}'], f'{a} counts'",
    "key = f'Segment {a}'\n    return key",
    "text = f'segment {a} is missing'\n    if b:\n        raise ValueError(text)\n    return text",
    "text = f'segment {a} is missing'",
    "self.text = f'segment {a} is missing'\n    raise ValueError(self.text)",
]


@file_rule(
    help="Give the parts as data (fields, an enum), and write the text in viewmodel/formatting.py or options.py.",
    bad=[
        "def title(s):\n    return f'Sinogram  segment {s}'",
        "from enum import Enum\nclass Mode(Enum):\n    A = 'Single TOF bin'",
        "NO_GEOMETRY = 'No scanner geometry in this data'",
        "HS = FileType('.hs', 'Interfile (read with STIR)')",
        "LABELS = {'segment': 'Segment'}",
        "def label():\n    return 'Axial position'",
        "TITLE = 'TOF profile'",
        "TITLE: Final = 'Segment'",
        "class A:\n    def f(self):\n        self.note = 'no counts in this slice'",
        "def f():\n    return 'TOF bin'",
        "x = f(title='TOF profile')",
        "GE = 'GEHDF5 (read with STIR)'",
        "FileType('.h5', description='RDF9 (read with STIR)')",
        "x = f(label='Segment')",
        "def f(x):\n    return 'Sinogram' if x else 'Viewgram'",
        "def f(s):\n    return 'Segment ' + str(s)",
        "def f(x):\n    return str(x) + ' counts'",
        "def f(x):\n    return '%.2f MBq' % x",
        "def f(x):\n    return 'Segment {}'.format(x)",
        "def f(x):\n    return format(x, '.3g')",
        *(f"def f(self, a, b):\n    {line}" for line in _FOR_THE_SCREEN),
        "KEY = f'{A} counts'",
        "class Row(NamedTuple):\n    def __init__(self, x):\n        super().__init__(f'segment {x}')",
    ],
    good=[
        "def f(x):\n    raise ValueError(f'segment {x} is outside the data')",
        "class A:\n    def __repr__(self) -> str:\n        return f'A({1})'",
        "from enum import Enum\nclass Mode(Enum):\n    A = 'sinogram'\n    B = 2",
        "k = at(table, 3, 'TOF bin')",
        "def f(x):\n    msg = f'segment {x} is missing'\n    raise ValueError(msg)",
        "def f(x):\n    return ValueError(f'segment {x} is missing')",
        "import warnings\nwarnings.warn(f'segment {1} is missing', stacklevel=2)",
        "from typing import TypeVar\nK = TypeVar('K')\nNAN = float('nan')\nSUFFIX = '.hs'\nKIND = 'not cylindrical'",
        "def f(name, x, spec):\n    path = name + '.hs'\n    return path, x % 2, 7 + x, name.format(x)",
        "def f(x):\n    raise ValueError('segment ' + str(x) + ' is missing, %d' % x)",
        "import numpy as np\nORDER = 'F'\nUNIT: str = 'HU'\nVENDOR = 'GE Discovery'\nKEY = 'number of time frames'\nnp.ravel(1, order='C')",
        "def f(line, key):\n    return line.startswith(key + ' :=')",
        "def f(info, n):\n    return info.range('axial') + at(n, 'TOF bin')",
        *(f"def f(self, a, b):\n    {line}" for line in _FOR_THE_PROGRAM),
        "class Unreadable(Exception): ...\nclass Cut(Unreadable): ...\ndef f(x):\n    return Cut(f'segment {x} is cut')",
        "class Cut(OSError):\n    def __init__(self, x):\n        super().__init__(f'segment {x} is cut')",
        "def f(x):\n    return errors.CutError(f'segment {x} is cut')",
        '__all__ = ["ProjDataset"]\nAXES = ("segment", "axial")\nclass A:\n    """Holds a segment."""\n    x: "A"',
    ],
)
def no_display_text_in_model(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans writing titles, labels and messages for the user in the model. Text of errors and keys is fine."""
    documentation = docstrings(file.tree)
    errors = _errors(file.tree)
    for node in ast.walk(file.tree):
        if node in documentation or _in_error(file, node, errors):
            continue
        if _builds_text(node):
            if not any(map(_builds_text, file.parents(node))) and not _is_for_the_program(file, node, errors):
                yield node, "the model writes text for the screen"
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if any(map(_builds_text, file.parents(node))):
                continue
            if re.match(_label_at(file, node), node.value):
                yield node, f"`{node.value}` is a label for the screen"
