# SPDX-License-Identifier: Apache-2.0
# Partial type stub for pyqtgraph.exporters (see __init__.pyi).
from typing import Literal, overload

from PySide6 import QtGui, QtWidgets

class ImageExporter:
    def __init__(self, item: QtWidgets.QGraphicsItem) -> None: ...
    @overload
    def export(self, fileName: str) -> bool: ...
    @overload
    def export(self, *, toBytes: Literal[True]) -> QtGui.QImage: ...
