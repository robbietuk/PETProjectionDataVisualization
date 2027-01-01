# SPDX-License-Identifier: Apache-2.0
"""VIEW layer: the horizontal axis of the TOF profile plot, which is fixed to every TOF bin of the data set.
Ctrl and the mouse wheel, a drag, a double-click and the "A" button act on its vertical axis (counts) only
(``view/own_plot.py``)."""

from __future__ import annotations

X_MARGIN_BINS = 0.5  # margin on each side of the first and last TOF bin, in bins
X_MARGIN_FRACTION = 0.05  # ... or this fraction of the bin span, if larger


def tof_x_limits(first: int, last: int) -> tuple[float, float]:
    """The fixed x-range for TOF bins ``first..last``: all of them, with a small margin."""
    margin = max(X_MARGIN_BINS, X_MARGIN_FRACTION * (last - first))
    return first - margin, last + margin
