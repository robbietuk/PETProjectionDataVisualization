# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the keys that other files name, and how a key is written for the user.

The help and the hints are made from the keys that are bound, with ``key_name`` and ``keys_text``, so they
cannot name another key than the one that works.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Final, NamedTuple

from PySide6 import QtCore, QtGui, QtWidgets

_Key = QtCore.Qt.Key

PLAY_KEY: Final = _Key.Key_Space
LOCK_KEY: Final = _Key.Key_L  # the colour levels
COLLAPSE_TOF_KEY: Final = _Key.Key_T
BACK_KEY: Final = _Key.Key_Escape  # gives up a typed number, closes a flyout, releases frozen profiles

_ARROWS: Final = frozenset((_Key.Key_Left, _Key.Key_Right, _Key.Key_Up, _Key.Key_Down))
_NAMES: Final = {  # where Qt's name is not what the user should read
    _Key.Key_PageUp: "Page Up",
    _Key.Key_PageDown: "Page Down",
    _Key.Key_Equal: "+",  # bound beside +, for keyboards where + needs Shift
}


class KeyRow(NamedTuple):
    """One line of the keyboard help: what its keys do, and what each of them runs."""

    what: str
    commands: Mapping[QtCore.Qt.Key, Callable[[], None]]
    repeats: bool = False  # while the key is held; not for keys that switch something on and off


def key_name(key: QtCore.Qt.Key) -> str:
    """What is written on ``key``, such as "Esc"."""
    return _NAMES.get(key) or str(QtGui.QKeySequence(key).toString(QtGui.QKeySequence.SequenceFormat.PortableText))


def keys_text(*groups: Iterable[QtCore.Qt.Key]) -> str:
    """The keys of each group, such as "Arrows, + / -, Home" for three groups."""
    return ", ".join(_group_text(tuple(group)) for group in groups)


def key_table(rows: Iterable[tuple[str, str]]) -> QtWidgets.QWidget:
    """The help: one line for each ``(keys, what they do)``."""
    table = QtWidgets.QWidget()
    grid = QtWidgets.QGridLayout(table)
    grid.setContentsMargins(0, 0, 0, 0)
    grid.setHorizontalSpacing(12)
    grid.setVerticalSpacing(4)
    for i, (keys, action) in enumerate(rows):
        key_label = QtWidgets.QLabel(keys)
        key_label.setObjectName("Key")
        action_label = QtWidgets.QLabel(action)
        action_label.setObjectName("Muted")
        action_label.setWordWrap(True)
        grid.addWidget(key_label, i, 0, QtCore.Qt.AlignmentFlag.AlignTop)
        grid.addWidget(action_label, i, 1)
    grid.setColumnStretch(1, 1)
    return table


def _group_text(keys: tuple[QtCore.Qt.Key, ...]) -> str:
    if set(keys) == _ARROWS:
        return "Arrows"
    return " / ".join(dict.fromkeys(key_name(key) for key in keys))
