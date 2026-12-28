# SPDX-License-Identifier: Apache-2.0
"""guardlint rules for what the view leaves alone: files of pictures and texts, and what belongs to its view model.

As for ``mvvm_rules.py``, ``guardlint.toml`` says which layer they are for.
"""

import ast
import re
from collections.abc import Iterator

from guardlint import File, Use, file_rule
from mvvm_names import (
    KEEPS_MEMORY,
    PART_OF_MEMORY,
    PKG,
    VM,
    LocalValues,
    is_reached_from_view_model,
    only_names_a_type,
    public_names,
    view_models,
)

# ---- files ------------------------------------------------------------------------------------------------------

# Everything in PySide6.QtGui and pyqtgraph that takes the name of a file, found by the types of the parameters.
# What is in PySide6.QtCore only for files and processes is in `_QT_FILES` of mvvm_rules.py.
_IN_MEMORY_WITH_A_DEVICE = [  # these write to a QBuffer too, as the view does to give its view model a picture
    f"PySide6.QtGui.{name}"
    for name in [
        "QImage.load",
        "QImage.save",
        "QImageReader",
        "QImageReader.imageFormat",
        "QImageReader.setFileName",
        "QImageWriter",
        "QImageWriter.setFileName",
        "QMovie",
        "QMovie.setFileName",
        "QPdfWriter",
        "QPicture.load",
        "QPicture.save",
        "QPixmap.load",
        "QPixmap.save",
        "QTextDocumentWriter",
        "QTextDocumentWriter.setFileName",
    ]
]
_FROM_A_NAME = [  # a picture made of other things is fine, such as QImage(pixels, width, height, format)
    f"PySide6.QtGui.{name}"
    for name in [
        "QBitmap",
        "QClipboard.setImage",
        "QClipboard.setPixmap",
        "QIcon",
        "QIcon.addPixmap",
        "QImage",
        "QPixmap",
    ]
]
_IN_MEMORY_WITH_A_FLAG = [
    f"pyqtgraph.exporters.{name}.{name}.export" for name in ("Exporter", "ImageExporter", "SVGExporter")
]
_ALWAYS = [
    "PySide6.QtCore.QMimeDatabase.mimeTypeForFile",
    "PySide6.QtCore.QPluginLoader",
    "PySide6.QtCore.QResource",
    "PySide6.QtCore.QTranslator.load",
    "PySide6.QtGui.QFontDatabase.addApplicationFont",
    "PySide6.QtGui.QIcon.addFile",
    "PySide6.QtGui.QPdfWriter.addFileAttachment",
    "PySide6.QtGui.QRawFont",
    "PySide6.QtWidgets.QFileDialog.saveFileContent",
    "PySide6.QtWidgets.QFileSystemModel",
    "pyqtgraph.GraphicsScene.GraphicsScene.GraphicsScene.showExportDialog",
    "pyqtgraph.ImageItem.save",
    "pyqtgraph.ImageView.export",
    "pyqtgraph.PlotItem.writeCsv",
    "pyqtgraph.PlotItem.writeImage",
    "pyqtgraph.PlotItem.writeSvg",
    "pyqtgraph.TableWidget.save",
    *(f"pyqtgraph.configfile.{name}" for name in ("appendConfigFile", "readConfigFile", "writeConfigFile")),
    *(f"pyqtgraph.exporters.{name}.{name}.export" for name in ("CSVExporter", "HDF5Exporter", "PrintExporter")),
    "pyqtgraph.exporters.Matplotlib.MatplotlibExporter.export",
]
_DEVICE = "PySide6.QtCore.QIODevice"
_NAMES_OF_FILES = ["builtins.str", "os.PathLike"]


def _uses_a_file(file: File, use: Use) -> bool:
    if use.name in _FROM_A_NAME:
        # ":/icon.svg" is in the program itself
        given = [a for a in use.arguments[:1] if not re.match(r"""['"]:/""", a.text)]
        return any(set(_NAMES_OF_FILES) & set(a.classes) for a in given)
    if not use.is_call:  # passed on, as in `button.clicked.connect(picture.save)`, but not `QImageWriter.supported...`
        return not (only_names_a_type(file, use) or isinstance(next(file.parents(use)), ast.Attribute))
    if use.name in _IN_MEMORY_WITH_A_DEVICE:
        return bool(use.arguments) and not any(_DEVICE in a.classes for a in use.arguments)
    if use.name in _IN_MEMORY_WITH_A_FLAG:
        return not any(a.keyword in {"toBytes", "copy"} and a.text == "True" for a in use.arguments)
    return True


@file_rule(
    uses=[*_IN_MEMORY_WITH_A_DEVICE, *_FROM_A_NAME, *_IN_MEMORY_WITH_A_FLAG, *_ALWAYS],
    classes=[_DEVICE, *_NAMES_OF_FILES],
    unknown=False,
    help="Give the view model the bytes and let it write them, as `vm.save_picture` does. To make the bytes, use a "
    "`QBuffer`, or `export(toBytes=True)`.",
    bad=[
        "from PySide6 import QtGui\nQtGui.QPixmap('a.png')",
        "from pathlib import Path\nfrom PySide6.QtGui import QImage\nQImage(Path('a.png'))",
        "from PySide6.QtGui import QIcon\ndef f(name: str):\n    return QIcon(name)",
        "from PySide6 import QtWidgets\ndef f(widget: QtWidgets.QWidget):\n    widget.grab().save('a.png')",
        "from PySide6 import QtGui\ndef f(picture: QtGui.QImage, path):\n    picture.save(path)",
        "from PySide6 import QtGui\ndef f(picture: QtGui.QPixmap, connect):\n    connect(picture.save)",
        "from PySide6 import QtGui\nQtGui.QImageReader('a.png').read()",
        "from PySide6 import QtGui\nQtGui.QImageWriter('a.png')",
        "from PySide6 import QtGui\nQtGui.QImageWriter().setFileName('a.png')",
        "from PySide6.QtGui import QPdfWriter as Writer\nWriter('a.pdf')",
        "from PySide6.QtGui import QImageReader\nmake = QImageReader\nmake('a.png')",
        "from PySide6.QtGui import QMovie\nclass Film(QMovie): ...",
        "from PySide6 import QtGui\nQtGui.QFontDatabase.addApplicationFont('a.ttf')",
        "from pyqtgraph.exporters import ImageExporter\ndef f(plot):\n    ImageExporter(plot).export('a.png')",
        "from pyqtgraph.exporters import ImageExporter\ndef f(plot):\n    ImageExporter(plot).export()",
        "from pyqtgraph.exporters import SVGExporter\ndef f(plot, x):\n    SVGExporter(plot).export(toBytes=x)",
        "from pyqtgraph.exporters import CSVExporter\ndef f(plot):\n    CSVExporter(plot).export('a.csv')",
        "import pyqtgraph as pg\ndef f(item: pg.ImageItem):\n    item.save('a.png')",
        "from pyqtgraph.exporters import ImageExporter\ndef f(plot):\n    ImageExporter(plot).export(toBytes=True).save('a')",
        "from PySide6 import QtWidgets\nQtWidgets.QFileDialog.saveFileContent(b'1', 'a.svg')",
    ],
    good=[
        "from PySide6 import QtCore, QtGui\nQtGui.QImageWriter(QtCore.QBuffer(), QtCore.QByteArray(b'png'))",
        "from PySide6 import QtCore, QtGui\ndef f(picture: QtGui.QImage):\n    picture.save(QtCore.QBuffer(), b'png')",
        "from PySide6 import QtGui\nQtGui.QImageWriter.supportedImageFormats()",
        "from PySide6 import QtGui\nQtGui.QImage(b'1234', 1, 1, 4, QtGui.QImage.Format.Format_ARGB32).copy()",
        "from PySide6 import QtCore, QtGui\nQtGui.QIcon(QtGui.QPixmap(QtCore.QSize(8, 8)))",
        "from PySide6.QtGui import QIcon\nQIcon(':/icons/save.svg')",
        "from PySide6 import QtGui\ndef f(painter: QtGui.QPainter, vm):\n    painter.save()\n    vm.save()",
        "from PySide6 import QtGui\ndef f(reader: QtGui.QImageReader | None) -> QtGui.QPdfWriter: ...",
        "from pyqtgraph.exporters import ImageExporter\ndef f(plot):\n    return ImageExporter(plot).export(toBytes=True)",
    ],
)
def no_picture_files_in_view(file: File) -> Iterator[tuple[Use | ast.AST, str]]:
    """Bans reading and writing files with the picture, text and font classes of Qt and pyqtgraph in the view."""
    for use in file.uses:
        if _uses_a_file(file, use):
            yield use, f"`{use.text}` reads or writes a file"
    for node in ast.walk(file.tree):  # what `export` gives has no known type
        match node:
            case ast.Call(func=ast.Attribute(value=ast.Call(func=ast.Attribute(attr="export")), attr="save")):
                yield node, "`export(...).save` writes a file"


# ---- what belongs to the view model -----------------------------------------------------------------------------

_CHANGES = frozenset(  # methods that change their object: of an array, and of a list, dict or set
    [
        "byteswap",
        "fill",
        "itemset",
        "partition",
        "put",
        "resize",
        "setfield",
        "setflags",
        "sort",
        "add",
        "append",
        "clear",
        "discard",
        "extend",
        "insert",
        "pop",
        "popitem",
        "remove",
        "reverse",
        "setdefault",
        "update",
        "difference_update",
        "intersection_update",
        "symmetric_difference_update",
        "__delattr__",
        "__delitem__",
        "__setattr__",
        "__setitem__",
    ]
)


def _names_in(target: ast.expr) -> Iterator[ast.Name]:
    """The names that ``target = ...`` gives a value."""
    return (n for n in ast.walk(target) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store))


def _is_in(node: ast.AST, part: object) -> bool:
    return isinstance(part, list) and any(one is node for one in part)


class _ViewModelObjects(LocalValues):
    """Which expressions of a file are an object that belongs to a view model, such as ``im.data`` after
    ``im = self.vm.image``. Not what is worked out from one, or a copy."""

    COUNTS_IF_REUSED = True  # `_is_replaced` goes by the order of the statements

    def __init__(self, file: File) -> None:
        self._members = {file.node(use) for use in file.uses if use.certain and not use.is_call}
        self._view_models = view_models(file.tree)
        self._given = dict[str, list[tuple[ast.stmt | ast.expr, ast.expr, bool]]]()  # by name, in order
        for node in ast.walk(file.tree):
            pairs: list[tuple[ast.expr, ast.expr]] = []
            if isinstance(node, ast.Assign):
                pairs = [(target, node.value) for target in node.targets]
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                pairs = [(node.target, node.value)]
            elif isinstance(node, ast.For):
                pairs = [(node.target, node.iter)]
            for target, value in pairs:
                for one in _names_in(target):
                    self._given.setdefault(one.id, []).append((node, value, one is target))
        for given in self._given.values():
            given.sort(key=lambda one: (one[0].lineno, one[0].col_offset))
        self._replaced = dict[tuple[ast.Name, int], bool]()
        super().__init__(file)

    def _is_replaced(self, name: ast.Name) -> bool:
        """Whether something else was surely given to ``name`` before this use: ``data = data.copy()``."""
        key = name, sum(map(len, self._locals.values()))  # what is known only grows
        if key not in self._replaced:
            self._replaced[key] = self._find_replaced(name)
        return self._replaced[key]

    def _find_replaced(self, name: ast.Name) -> bool:
        inside: ast.AST = name
        for around in self._file.parents(name):  # [row.pop() for row in lines] has its own `row`
            comprehensions = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
            for loop in around.generators if isinstance(around, comprehensions) else ():
                if name.id in {one.id for one in _names_in(loop.target)} and inside is not loop:
                    return not self._holds_one(loop.iter)
            inside = around
        given = self._given.get(name.id, [])
        scope = next((s for s in self.scopes_of(name) if any(self._scope[one[0]] is s for one in given)), None)
        blocks = set(self._blocks(name))
        is_inner = scope is not self._scope[name]  # a function inside sees what the name holds in the end
        replaced = False
        for node, value, is_whole in given:
            if self._scope[node] is not scope:
                continue
            is_loop = isinstance(node, ast.For)
            start = (
                (node.body[0].lineno, node.body[0].col_offset) if is_loop else (node.end_lineno, node.end_col_offset)
            )
            if not is_inner and start > (name.lineno, name.col_offset):
                break
            holds = self.has(value) if is_whole and not is_loop else self._holds_one(value)
            if holds or isinstance(value, ast.Constant):
                replaced = False
            elif ((node, "body") if is_loop else next(self._blocks(node))) in blocks:  # else it may not have run
                replaced = True
        return replaced

    def _holds_one(self, value: ast.expr) -> bool:
        """Whether an object of the view model is somewhere in ``value``, such as ``enumerate(vm.rows)``."""
        return any(self.has(part) for part in ast.walk(value) if isinstance(part, ast.expr))

    def _blocks(self, node: ast.AST) -> Iterator[tuple[ast.AST, str]]:
        """The blocks of statements around ``node``, such as the ``orelse`` of an ``if``, from the inside out."""
        for around in self._file.parents(node):
            if isinstance(node, (ast.stmt, ast.ExceptHandler, ast.match_case)):
                yield around, next((name for name, part in ast.iter_fields(around) if _is_in(node, part)), "")
            node = around

    def is_view_model(self, node: ast.expr) -> bool:
        """Whether ``node`` is the view model itself, whose methods are commands."""
        names, attributes = self._view_models
        if isinstance(node, ast.Name):
            return node.id in names
        return isinstance(node, ast.Attribute) and (
            node.attr == "vm" or (node.attr in attributes and ast.unparse(node.value) == "self")
        )

    def has(self, node: ast.AST) -> bool:
        if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Compare):  # data[data > 0] is a copy
            return False
        if node in self._members or (
            isinstance(node, ast.expr) and is_reached_from_view_model(node, *self._view_models)
        ):
            return True
        match node:
            case ast.Name():
                return self.is_known(node) and not self._is_replaced(node)
            case ast.Attribute(value=inner) | ast.Subscript(value=inner) | ast.Starred(value=inner):
                return self.has(inner)
            case ast.NamedExpr(value=inner):
                return self.has(inner)
            case ast.IfExp(body=one, orelse=other):
                return self.has(one) or self.has(other)
            case ast.BoolOp(values=several):
                return any(map(self.has, several))
            case ast.Call(func=ast.Name(id=name), args=given) if name in KEEPS_MEMORY:
                return any(map(self.has, given))
            case ast.Call(func=ast.Attribute(value=on, attr=name), args=given):
                return (name in PART_OF_MEMORY and self.has(on)) or (name in KEEPS_MEMORY and any(map(self.has, given)))
            case _:
                return False


# Each way to change an array, for each way that a view can come to hold it: `{0}` is the array.
_WAYS_TO_CHANGE = [
    "{0}[0] = 1",
    "{0}[0] += 1",
    "del {0}[0]",
    "{0}.fill(0)",
    "{0}.T[0] = 1",
    "{0}.flags.writeable = True",
    "np.asarray({0}).sort()",
    "np.add(1, 2, out={0})",
    "setattr({0}, 'shape', 3)",
]
_WAYS_TO_HOLD = [
    "vm.image.data.shape\n    {vm.image.data}",
    "data = vm.image.data\n    {data}",
    "image = vm.image\n    data = image.data\n    {data}",
    "size, data = 3, vm.image.data\n    {data}",
    "if (data := vm.image.data) is not None:\n        {data}",
    "for one in vm.images:\n        {one.data}",
    "for index, one in enumerate(vm.images):\n        {one.data}",
    "data = vm.image.data if vm.image else None\n    {data}",
    "data = vm.image.data[1:]\n    {data}",
    "data = vm.image.data.reshape(-1)\n    {data}",
    "data = vm.image.data\n    def inner():\n        {data}",
    "data = vm.image.data\n    {data}\n    for data in range(3):\n        print(data)",
    "data = vm.image.data\n    {data}\n    data = data.copy()",
    "data = np.zeros(3)\n    if vm.image:\n        data = vm.image.data\n    {data}",
    "data = vm.image.data\n    if vm.playing:\n        data = data.copy()\n    {data}",
    "data = vm.image.data\n    if vm.playing:\n        data = data.copy()\n    else:\n        {data}",
]
_COPIES = [
    "data = vm.image.data.copy()\n    {data}",
    "data = np.array(vm.image.data)\n    {data}",
    "data = vm.image.data\n    data = data.copy()\n    {data}",
    "data = vm.image.data * 2\n    {data}",
    "data = np.zeros(vm.image.width)\n    {data}",
    "data = vm.image.data\n    print(data)\n    for data in ([1], [2]):\n        {data}",
    "data = vm.image.data[vm.image.data > 0]\n    {data}",
    "data = vm.image.data\n    data = data.copy()\n    def inner():\n        {data}",
    "for data in vm.images:\n        print(data)\n    for index, data in enumerate([[1], [2]]):\n        {data}",
    "one = vm.image.data\n    def inner(one):\n        {one}",
]


def _examples(ways_to_hold: list[str]) -> list[str]:
    start = "import numpy as np\ndef f(vm: 'ViewerViewModel'):\n    "
    return [
        start + re.sub(r"\{(.+?)\}", lambda array, change=change: change.format(array[1]), hold)
        for hold in ways_to_hold
        for change in _WAYS_TO_CHANGE
    ]


@file_rule(
    uses=sorted({*public_names("viewmodel", members=True), *public_names("viewmodel", members=False)}),
    unknown=False,
    help="Call a command of the view model, such as `vm.pane.set_fps(8)`. A write skips its checks and its transaction. "
    "To work on an array or a list, make a copy first.",
    bad=[
        *_examples(_WAYS_TO_HOLD),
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
        "def f(vm: 'ViewerViewModel'):\n    vm.image.data.fill(0)",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        scene = self.vm.pane.scanner_scene\n        scene.lit.sort()",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data\n    data.setflags(write=True)",
        "def f(vm: 'ViewerViewModel'):\n    vm.image.data.flags.writeable = True",
        "import numpy as np\ndef f(vm: 'ViewerViewModel'):\n    np.asarray(vm.image.data)[0] = 1",
        "def f(vm: 'ViewerViewModel'):\n    vm.image.data.reshape(-1)[0] = 1\n",
        "def f(vm: 'ViewerViewModel'):\n    data = None\n    if vm.image:\n        data = vm.image.data\n    data[0] = 1",
        "def f(vm: 'ViewerViewModel'):\n    first, data = 1, vm.image.data\n    data.resize(3)",
        "def f(vm: 'ViewerViewModel'):\n    vm.rows.append(1)",
        "def f(vm: 'ViewerViewModel'):\n    for row in vm.rows:\n        row.names.clear()",
        "def f(vm: 'ViewerViewModel', one):\n    one.clip(0, 1, out=vm.image.data)",
        f"from {PKG}.viewmodel import ScannerScene\ndef f(scene: ScannerScene):\n    scene.lit.fill(0)\n",
        f"from {PKG}.viewmodel import ScannerScene\ndef f(scene: ScannerScene):\n    scene.lit[0] = True",
    ],
    good=[
        *_examples(_COPIES),
        VM + "class W:\n    def __init__(self, vm: ViewerViewModel):\n        self.vm = vm\n        self.fps = vm.fps",
        VM + "def f(vm: ViewerViewModel):\n    vm.set_fps(8)\n    x = vm.fps",
        "def f(widget):\n    widget.value = 8",
        "def f(vm: 'ViewerViewModel'):\n    rows = {r.name: r for r in vm.rows}\n    rows['x'] = 1",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data\n    data = data.copy()\n    data[0] = 1",
        "def f(vm: 'ViewerViewModel'):\n    row = vm.rows\ndef g(row):\n    row[0] = 1",
        "def f(vm: 'ViewerViewModel'):\n    data = vm.image.data.copy()\n    data.fill(0)\n    data[0] = 1",
        "def f(vm: 'ViewerViewModel'):\n    vm.clear()\n    vm.sort('name')",
        VM
        + "def f(vm: ViewerViewModel, box):\n    box.clear()\n    box.update()\n    rows = list(vm.pane.metrics)\n    rows.append(1)",
        "class W:\n    vm: 'ViewerViewModel'\n    def g(self):\n        self.names = {}\n        self.names.update(a=self.vm.title)",
        "def f(vm: 'ViewerViewModel', widget):\n    size = vm.size\n    widget.resize(size)",
    ],
)
def view_calls_commands(file: File) -> Iterator[tuple[ast.AST, str]]:
    """Bans a view that changes a view model, or an object, a list or an array that belongs to one."""
    objects = _ViewModelObjects(file)
    known = set[ast.AST]()  # by its type, wherever the object comes from
    commands = set[ast.AST]()
    for use in file.uses:
        if use.certain:
            (commands if use.is_call else known).add(file.node(use))
    for node in ast.walk(file.tree):
        changed: ast.expr | None = None
        if isinstance(node, (ast.Attribute, ast.Subscript)) and isinstance(node.ctx, (ast.Store, ast.Del)):
            changed = node if node in known or objects.has(node.value) else None
        elif isinstance(node, ast.Call):
            out = [k.value for k in node.keywords if k.arg == "out"]
            if isinstance(node.func, ast.Name) and node.func.id in {"setattr", "delattr"}:
                out += node.args[:1]
            elif isinstance(node.func, ast.Attribute) and node.func.attr in _CHANGES and node not in commands:
                on = node.func.value
                if node.func.attr.startswith("__") or not objects.is_view_model(on):
                    out.append(on)
            changed = next(filter(objects.has, out), None)
        if changed is not None:
            yield node, f"the view changes `{ast.unparse(changed)}`, which belongs to the view model"
