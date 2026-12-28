# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the keys that other files name, and how a key is written for the user.

The help and the hints are made from the keys that are bound, with ``key_name`` and ``keys_text``, so they
cannot name another key than the one that works.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Final

from PySide6 import QtCore, QtGui

_Key = QtCore.Qt.Key

PLAY_KEY: Final = _Key.Key_Space
LOCK_KEY: Final = _Key.Key_L  # the colour levels
BACK_KEY: Final = _Key.Key_Escape  # closes a flyout, releases frozen profiles

_ARROWS: Final = frozenset((_Key.Key_Left, _Key.Key_Right, _Key.Key_Up, _Key.Key_Down))
_NAMES: Final = {  # where Qt's name is not what the user should read
    _Key.Key_PageUp: "Page Up",
    _Key.Key_PageDown: "Page Down",
    _Key.Key_Equal: "+",  # bound beside +, for keyboards where + needs Shift
}


def key_name(key: QtCore.Qt.Key) -> str:
    """What is written on ``key``, such as "Esc"."""
    return _NAMES.get(key) or str(QtGui.QKeySequence(key).toString(QtGui.QKeySequence.SequenceFormat.PortableText))


def keys_text(*groups: Iterable[QtCore.Qt.Key]) -> str:
    """The keys of each group, such as "Arrows, + / -, Home" for three groups."""
    return ", ".join(_group_text(tuple(group)) for group in groups)


def _group_text(keys: tuple[QtCore.Qt.Key, ...]) -> str:
    if set(keys) == _ARROWS:
        return "Arrows"
    return " / ".join(dict.fromkeys(key_name(key) for key in keys))
