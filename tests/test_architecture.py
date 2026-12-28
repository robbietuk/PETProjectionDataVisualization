# SPDX-License-Identifier: Apache-2.0
"""Enforces the layering: model <- viewmodel <- view, with STIR confined to ``stir_interface``.

Static check: parse every source file and resolve every import (including relative and function-level).
Dynamic check: import the Qt-free layers in a clean interpreter and look at ``sys.modules``.
"""

import ast
import inspect
import pathlib
import re
import subprocess
import sys
from typing import get_type_hints

import pytest

from helpers import need
from pet_projection_data_visualization import viewmodel

PKG = "pet_projection_data_visualization"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
ROOT = SRC / PKG

# layer -> internal layers it may import. Top-level package files (cli, __main__) may import anything.
ALLOWED_INTERNAL = {
    "model": {"model"},
    "sources": {"model", "sources", "stir_interface"},  # loader reaches stir_interface lazily
    "stir_interface": {"model", "stir_interface"},
    "viewmodel": {"model", "viewmodel"},
    "view": {"viewmodel", "view"},  # no model, no sources: everything comes from the view model
}
QT = {"PySide6", "pyqtgraph"}


def layer_of(path: pathlib.Path) -> str | None:
    rel = path.relative_to(ROOT)
    return rel.parts[0] if len(rel.parts) > 1 else None


def imports_of(path: pathlib.Path):
    """Yield (absolute module name, lineno) for every import in the file."""
    module = ".".join((PKG, *path.relative_to(ROOT).with_suffix("").parts))
    package = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
    if path.name == "__init__.py":
        package = module.rsplit(".__init__", 1)[0] if module.endswith(".__init__") else module
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield a.name, node.lineno
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".")
                base = base[: len(base) - (node.level - 1)]
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            yield name, node.lineno
            for a in node.names:  # `from . import x` imports submodule x
                yield f"{name}.{a.name}", node.lineno


FILES = sorted(ROOT.rglob("*.py"))


def test_there_are_files_to_check():
    assert len(FILES) > 15 and {layer_of(f) for f in FILES} >= set(ALLOWED_INTERNAL)


def test_every_folder_is_a_known_layer():
    """The other tests and the guardlint rules go by folder, so a new one would be free to import everything."""
    unknown = {layer_of(f) for f in FILES} - set(ALLOWED_INTERNAL) - {None}
    assert not unknown, f"say in ALLOWED_INTERNAL and in guardlint.toml what {sorted(map(str, unknown))} may import"


@pytest.mark.parametrize("path", [f for f in FILES if layer_of(f) is not None], ids=lambda p: str(p.relative_to(ROOT)))
def test_internal_imports_respect_layers(path):
    layer = need(layer_of(path))
    for name, line in imports_of(path):
        if name.split(".")[0] != PKG:
            continue
        parts = name.split(".")
        target = parts[1] if len(parts) > 1 else None
        if target in ALLOWED_INTERNAL or target in {"app", "cli", "__main__"}:
            assert target in ALLOWED_INTERNAL.get(layer, set()), (
                f"{path.relative_to(ROOT)}:{line} imports {name}: layer '{layer}' may not depend on '{target}'"
            )


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_third_party_imports_are_confined(path):
    layer = layer_of(path)
    rel = path.relative_to(ROOT).as_posix()
    for name, line in imports_of(path):
        top = name.split(".")[0]
        if top in QT:
            assert layer == "view" or rel == "app.py", f"{rel}:{line}: Qt/pyqtgraph ({name}) outside the view layer"
        if top == "stir":
            assert rel == "stir_interface/swig_gateway.py", f"{rel}:{line}: only the SWIG gateway may import stir"


def test_swig_gateway_imports_stir_only_lazily():
    tree = ast.parse((ROOT / "stir_interface" / "swig_gateway.py").read_text(encoding="utf-8"))
    for node in tree.body:  # module level
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
            assert not any(n.split(".")[0] == "stir" for n in names)


@pytest.mark.parametrize(
    "modules",
    [
        ["pet_projection_data_visualization.model"],
        ["pet_projection_data_visualization.sources"],
        ["pet_projection_data_visualization.stir_interface"],
        ["pet_projection_data_visualization.viewmodel"],
        [
            "pet_projection_data_visualization.stir_interface.stir_config",  # STIR lookup and saved setting
            "pet_projection_data_visualization.stir_interface.swig_gateway",
            "pet_projection_data_visualization.viewmodel.stir_setup",
        ],
        [
            "pet_projection_data_visualization.model",
            "pet_projection_data_visualization.sources",
            "pet_projection_data_visualization.stir_interface",
            "pet_projection_data_visualization.viewmodel",
            "pet_projection_data_visualization.cli",
        ],
    ],
)
def test_qt_free_layers_import_without_loading_qt_or_stir(modules):
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(SRC)!r})\n"
        f"for m in {modules!r}:\n"
        "    __import__(m)\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in {'PySide6', 'pyqtgraph', 'stir', 'matplotlib'})\n"
        "assert not bad, bad\n"
    )
    r = subprocess.run([sys.executable, "-I", "-c", code], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_model_depends_only_on_stdlib_and_numpy():
    stdlib = set(sys.stdlib_module_names)
    for path in (ROOT / "model").rglob("*.py"):
        for name, line in imports_of(path):
            top = name.split(".")[0]
            assert top in stdlib or top in {"numpy", PKG, "__future__"}, f"{path.name}:{line} imports {name}"


def test_matplotlib_is_gone():
    for path in FILES:
        for name, _ in imports_of(path):
            assert name.split(".")[0] != "matplotlib"


def test_composition_root_is_the_only_top_level_module_that_wires_layers():
    """Only app.py (and the cli, which imports it lazily) may know about both view and sources."""
    for path in ROOT.glob("*.py"):
        if path.name in ("app.py", "cli.py", "__main__.py", "__init__.py", "_version.py"):  # _version.py: hatch-vcs
            continue
        # _refcount_guard.py: a process-wide interpreter fix shared by app.py and the tests.
        # _library_path.py: cli.py needs it when numpy does not load, and every layer that could hold it
        # imports numpy.
        if path.name in ("_refcount_guard.py", "_library_path.py"):
            assert not [n for n, _ in imports_of(path) if n.split(".")[0] in QT | {PKG, "stir"}], path.name
            continue
        raise AssertionError(f"unexpected top-level module {path.name}: put it in a layer")


def test_theme_and_shared_viewmodel_logic_import_without_qt():
    """The colour scheme (view.theme), the readout's corner (view.readout) and the shared choice/binding logic must stay Qt-free."""
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(SRC)!r})\n"
        "for m in ('pet_projection_data_visualization.view.theme', 'pet_projection_data_visualization.view.readout',\n"
        "          'pet_projection_data_visualization.viewmodel.options',\n"
        "          'pet_projection_data_visualization.viewmodel.bindings'):\n"
        "    __import__(m)\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in {'PySide6', 'pyqtgraph', 'stir'})\n"
        "assert not bad, bad\n"
    )
    r = subprocess.run([sys.executable, "-I", "-c", code], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


# A colour in a string: #rgb, #rrggbb and #aarrggbb, rgb(1, ...), and a name in a style sheet. {} stands for a value.
NOT_A_NAME = r"(?!transparent|none|inherit|palette|url|q\w+gradient)"
COLOUR_IN_TEXT = re.compile(
    r"(?<!&)#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})\b"
    r"|\b(?:rgb|hsv|hsl)a?\(\s*\d"
    rf"|(?:color|background)\s*:\s*{NOT_A_NAME}[a-z]"
    rf"|(?:\d|px|\}})\s+(?:solid|dashed|dotted)\s+{NOT_A_NAME}[a-z]",
    re.IGNORECASE,
)
# where Qt and pyqtgraph take a colour, also as a name, a number or a tuple: QColor, mkPen, setSymbolBrush, ...
COLOUR_CALL = re.compile(r"(?:Color|Pen|Brush|ColorAt|setBackground|setRgb|from(?:Rgb|Hsv|Hsl)\w*)$")
COLOUR_KEYWORD = re.compile(r"(?:color|pen|brush|background|foreground)$", re.IGNORECASE)


def _is_literal(node: ast.expr) -> bool:
    """Whether the value stands in the code: a text, a number or a tuple of them, but not one that means no colour."""
    if isinstance(node, ast.Tuple | ast.List):
        return all(map(_is_literal, node.elts))
    if isinstance(node, ast.UnaryOp):  # a number with a sign
        return _is_literal(node.operand)
    if isinstance(node, ast.IfExp):
        return _is_literal(node.body) or _is_literal(node.orelse)
    if not isinstance(node, ast.Constant) or isinstance(node.value, bool):  # True is an option, not the number 1
        return False
    return node.value not in (None, "transparent")


def _called_name(call: ast.Call) -> str:
    """``f`` for both ``f(...)`` and ``x.f(...)``."""
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return call.func.id if isinstance(call.func, ast.Name) else ""


def fixed_colours(code: str) -> list[int]:
    """The lines of ``code`` that hold a colour instead of taking it from the palette. Docstrings and comments may."""
    tree = ast.parse(code)
    docstrings = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(str(v.value) if isinstance(v, ast.Constant) else "{}" for v in node.values)
            found = COLOUR_IN_TEXT.search(text) is not None
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            found = COLOUR_IN_TEXT.search(node.value) is not None
        elif isinstance(node, ast.Attribute):
            group = node.value.attr if isinstance(node.value, ast.Attribute) else ""
            found = group in ("GlobalColor", "QColorConstants") and node.attr.lower() != "transparent"
        elif isinstance(node, ast.Call):
            name = _called_name(node)
            # these may take a role or a position first; what follows the colour elsewhere is a width or the like
            given = node.args[-1:] if name in ("setColor", "setColorAt") else node.args[:1]
            found = (COLOUR_CALL.search(name) is not None and any(map(_is_literal, given))) or any(
                COLOUR_KEYWORD.search(k.arg or "") is not None and _is_literal(k.value) for k in node.keywords
            )
        else:
            continue
        if found:
            lines.add(node.lineno)
    return sorted(lines)


VIEW_FILES = sorted((ROOT / "view").rglob("*.py"))


@pytest.mark.parametrize("path", VIEW_FILES, ids=lambda p: p.name)
def test_only_the_theme_holds_colours(path: pathlib.Path):
    lines = fixed_colours(path.read_text(encoding="utf-8"))
    if path.name == "theme.py":
        assert lines  # the palettes, so the search works
    else:
        assert not lines, f"{path.name} has a fixed colour in lines {lines}; use the Palette"


@pytest.mark.parametrize(
    "code",
    [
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
    ],
)
def test_a_fixed_colour_is_found_however_it_is_written(code: str):
    assert fixed_colours(code) == [1]


@pytest.mark.parametrize(
    "code",
    [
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
    ],
)
def test_a_colour_of_the_palette_is_not_a_fixed_one(code: str):
    assert fixed_colours(code) == []


# ---- the projection data pane is self-contained (#36): a window arranges panes, never the other way round ----
WINDOW_MODULES = {f"{PKG}.view.window", f"{PKG}.view.rail", f"{PKG}.viewmodel.viewer_viewmodel", f"{PKG}.app"}
WINDOW_NAMES = {"ViewerViewModel", "ViewerWindow", "IconRail"}


@pytest.mark.parametrize("rel", ["view/pane.py", "viewmodel/pane_viewmodel.py"])
def test_the_pane_does_not_depend_on_the_window(rel):
    for name, line in imports_of(ROOT / rel):
        assert not any(name == m or name.startswith(m + ".") for m in WINDOW_MODULES), (
            f"{rel}:{line} imports {name}: the pane must not know about the window"
        )
    # ``from ..viewmodel import X`` passes the module check above, so check the imported names too
    tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
    imported = {a.name for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for a in node.names}
    assert not imported & WINDOW_NAMES, f"{rel} imports {sorted(imported & WINDOW_NAMES)}"


def test_the_viewmodel_package_offers_no_function_that_needs_a_model_object():
    """The view may import only from ``viewmodel``, so it could not call one."""
    functions = [function for _, function in inspect.getmembers(viewmodel, inspect.isfunction)]
    assert functions
    needs_model = [
        function.__name__
        for function in functions
        if any(f"{PKG}.model." in repr(hint) for hint in get_type_hints(function).values())
    ]
    assert needs_model == []


@pytest.mark.parametrize("path", sorted((ROOT / "viewmodel").glob("*.py")), ids=lambda p: p.name)
def test_the_view_model_names_no_key_menu_or_flyout(path):
    """They are the view's, which can change them (#154). In comments too: nothing would keep those right."""
    names = (
        r"\b(Space|Esc|Escape|Enter|Ctrl|Tab|Home|L|F|Page ?(Up|Down)|Pg(Up|Dn|Down)|Left / Right|[Aa]rrows?"
        r"|[Ss]hortcuts?|[Ff]lyouts?|[Mm]enus?|(under|in) Info)\b"
    )
    text = path.read_text(encoding="utf-8")
    found = [line for line in text.splitlines() if re.search(names + r"|\b(File|View) > ", line)]
    assert not found
