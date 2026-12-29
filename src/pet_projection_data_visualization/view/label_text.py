# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""VIEW layer: prepares a text that may hold a file name for the widget that shows it."""

from __future__ import annotations

import html
import re
import textwrap
from collections.abc import Collection

from PySide6 import QtGui

HINT_WIDTH = 64  # characters in a line of a tooltip
INFO_WIDTH = 33  # characters in a line of the metadata flyout, which scrolls sideways for a longer line
LONGEST_WORD = 25  # characters; a longer word may not fit in a flyout or a peek
ZERO_WIDTH_SPACE = "\u200b"  # invisible; a line may break there


def breakable(text: str) -> str:
    """``text`` for a wrapping label: a long path may break after each ``/`` and ``\\``, and other long words, such as
    file names, anywhere, instead of being cut off. Qt itself never breaks after ``\\``."""

    def with_breaks(word: re.Match[str]) -> str:
        parts: list[str] = re.findall(r"[^/\\]*[/\\]|[^/\\]+", word[0])
        return ZERO_WIDTH_SPACE.join(ZERO_WIDTH_SPACE.join(p) if len(p) >= LONGEST_WORD else p for p in parts)

    return re.sub(rf"\S{{{LONGEST_WORD},}}", with_breaks, text)


def hint(text: str) -> str:
    """``text`` for a tooltip, in lines of a readable length: Qt shows a plain text as one line, however long."""
    return "\n".join(textwrap.fill(line, HINT_WIDTH) for line in text.split("\n"))


def with_wrapped_items(text: str, items: Collection[str]) -> str:
    """``text`` for the metadata flyout: those of its lines that are in ``items``, each a list item that starts with
    ``- ``, are wrapped to the width of the flyout, with the later lines under the first."""

    def wrapped(item: str) -> str:
        return textwrap.fill(item.removeprefix("- "), INFO_WIDTH, initial_indent="- ", subsequent_indent="  ")

    return "\n".join(wrapped(line) if line in items else line for line in text.split("\n"))


def as_plain_text(text: str) -> str:
    """``text`` for a tooltip or a message box, which show text with a tag in it, such as a file called ``a<b>.hs``,
    as HTML and can't be told not to. A label can: use ``setTextFormat`` there."""
    if not QtGui.Qt.mightBeRichText(text):
        return text
    return f'<span style="white-space: pre-wrap">{html.escape(text)}</span>'
