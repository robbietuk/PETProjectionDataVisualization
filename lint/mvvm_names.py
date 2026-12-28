# SPDX-License-Identifier: Apache-2.0
"""What the rule files in this folder share: names read from the package, and which expressions are a view model."""

import ast
import re
from pathlib import Path

PKG = "pet_projection_data_visualization"
VM = f"from {PKG}.viewmodel import ViewerViewModel\n"  # for the examples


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
