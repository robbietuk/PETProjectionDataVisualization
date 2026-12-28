# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly.
"""VIEW layer: Python event filters on the whole application."""

from __future__ import annotations

import gc  # guardlint: ignore[python/only-listed-imports-in-view] pauses the garbage collector around a call of Qt that it can crash

from PySide6 import QtCore, QtWidgets


def install_application_filter(app: QtCore.QCoreApplication, event_filter: QtCore.QObject) -> None:
    """``app.installEventFilter(event_filter)``, without one crash of PySide6 6.12, seen in the tests on
    Python 3.15 (#361). Needs a ``QApplication``.

    For the filter, PySide makes a Python object of every receiver and event, and first creates all of its classes that
    could fit and that nothing has used yet. Python may collect garbage meanwhile, most easily 3.15. If that deletes a
    window, Qt sends events, the filter runs again inside the first run, and both create the same class: a segmentation
    fault.
    Hence all these classes are created here, without garbage collection. This takes up to 20 ms, which the first event
    would otherwise take, and next to nothing from the second time on."""
    was_on = gc.isenabled()
    gc.disable()
    try:
        app.installEventFilter(event_filter)
        # Qt sends events for the new widget (the subclasses of QEvent), and one of its children is an object that has
        # no class in PySide (the subclasses of QObject)
        QtWidgets.QLineEdit().children()
    finally:
        if was_on:
            gc.enable()
