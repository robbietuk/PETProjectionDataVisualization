# SPDX-License-Identifier: Apache-2.0
"""How long the window takes to show another slice: the time from a step to the finished picture.

    QT_QPA_PLATFORM=offscreen python scripts/measure_update_time.py [--size demo|clinical|tof] [--steps 60]

For each way of stepping (a sinogram's axial position, a viewgram's view, a TOF bin, with and without the mouse
resting on the image) it prints the median and the 90th percentile of the time per step, in milliseconds, split into:

* ``command``: the view model's work, and the widgets' work to take the new values (``set_value``);
* ``paint``: Qt's work to repaint the window after it (``processEvents``).

``--profile NAME`` prints where the time of one way of stepping goes (cProfile), instead of the table.
``--json FILE`` also writes the numbers to a file, to compare two versions of the viewer with ``--compare``.

The data is synthetic (a phantom with Poisson noise) and in memory, so that reading a file is not part of what is
measured: this is the cost of the viewer itself. The sizes are those of real scanners: ``clinical`` has sinograms of 252 x 344 bins and viewgrams
of 127 x 344 (non-TOF), ``tof`` sinograms of 224 x 357 in 7 TOF bins.
"""

from __future__ import annotations

import argparse
import cProfile
import json
import os
import pstats
import statistics
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

if TYPE_CHECKING:
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.sources.array_source import ArraySource
    from pet_projection_data_visualization.view.window import ViewerWindow

SIZES: dict[str, dict[str, int]] = {
    "demo": {},
    "clinical": {"num_segments": 3, "num_views": 252, "num_tangential": 344, "axial_base": 127, "tof_bins": 1},
    "tof": {"num_segments": 1, "num_views": 224, "num_tangential": 357, "axial_base": 89, "tof_bins": 7},
}
WINDOW = (1320, 840)
OVERALL = "all of them (geometric mean)"


def _open(size: str) -> tuple[QtWidgets.QApplication, ViewerWindow]:
    from PySide6 import QtWidgets

    from pet_projection_data_visualization.app import build
    from pet_projection_data_visualization.sources.demo import make_demo_source

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    assert isinstance(app, QtWidgets.QApplication)
    vm, window = build(theme="dark")
    if not vm.load(_noisy(make_demo_source(**SIZES[size]))):
        raise RuntimeError(f"load failed: {vm.error}")
    window.resize(*WINDOW)
    window.show()
    for _ in range(5):
        app.processEvents()
    return app, window


def _noisy(smooth: ArraySource) -> ArraySource:
    """The demo's phantom as counts: Poisson noise on it and on a background. Measured data is this jagged, and
    a jagged profile takes Qt many times as long to draw as the smooth one of the demo."""
    import numpy as np

    from pet_projection_data_visualization.sources.array_source import ArraySource

    rng = np.random.default_rng(1)
    info = smooth.info
    segments = {
        seg: np.stack(
            [rng.poisson(0.3 * smooth.get_segment(seg, k) + 1.0).astype(np.float32) for k in info.tof_bins]
        )
        for seg in info.segments
    }
    return ArraySource(segments, name="noisy phantom", geometry=info.geometry, min_tof=info.min_tof, copy=False)


def _back_and_forth(lo: int, hi: int, start: int) -> Iterator[int]:
    """Every value of an axis in turn, turning round at its ends, for ever."""
    value, step = start, 1
    while True:
        if not lo <= value + step <= hi:
            step = -step
        value += step
        yield value


class Scenario:
    def __init__(self, name: str, prepare: Callable[[ViewerWindow], str], needs_tof: bool = False) -> None:
        self.name, self.prepare, self.needs_tof = name, prepare, needs_tof


def _centre(window: ViewerWindow) -> tuple[float, float]:
    image = window.vm.pane.image
    assert image is not None
    return image.x0 + image.width / 2, image.y0 + image.height / 2


def _prepare(mode: str, dim: str, hover: bool = False, overlay: bool = False) -> Callable[[ViewerWindow], str]:
    def prepare(window: ViewerWindow) -> str:
        from pet_projection_data_visualization.viewmodel import ImageType

        pane = window.vm.pane
        pane.hover_leave()
        pane.set_show_tof_overlay(overlay)
        pane.set_slice_mode(ImageType[mode])
        if hover:
            pane.hover_at(*_centre(window))
        return dim

    return prepare


SCENARIOS = (
    Scenario("sinogram, axial", _prepare("SINOGRAM", "axial")),
    Scenario("sinogram, axial, mouse on image", _prepare("SINOGRAM", "axial", hover=True)),
    Scenario("viewgram, view", _prepare("VIEWGRAM", "view")),
    Scenario("viewgram, view, mouse on image", _prepare("VIEWGRAM", "view", hover=True)),
    Scenario("sinogram, TOF bin, mouse on image", _prepare("SINOGRAM", "tof", hover=True), needs_tof=True),
    Scenario(
        "sinogram, axial, mouse, per-TOF-bin curves",
        _prepare("SINOGRAM", "axial", hover=True, overlay=True),
        needs_tof=True,
    ),
)


def _measure(
    app: QtWidgets.QApplication, window: ViewerWindow, scenario: Scenario, steps: int
) -> tuple[list[float], list[float]]:
    """(command, paint) times of ``steps`` steps, in ms. Raises unless every step drew another picture."""
    pane = window.vm.pane
    dim = scenario.prepare(window)
    row = pane.dimension(dim)
    values = _back_and_forth(row.lo, row.hi, row.value)
    for _ in range(3):  # warm up: caches, lazily built widgets
        pane.set_value(dim, next(values))
        app.processEvents()
    drawn: list[object] = []
    stop_counting = pane.subscribe(lambda changed: drawn.append(None) if "image" in changed else None)
    before = window.pane.glw.grab().toImage()
    command: list[float] = []
    paint: list[float] = []
    value = row.value
    for _ in range(steps):
        value = next(values)
        t0 = time.perf_counter()
        pane.set_value(dim, value)
        t1 = time.perf_counter()
        app.processEvents()
        t2 = time.perf_counter()
        command.append(1000 * (t1 - t0))
        paint.append(1000 * (t2 - t1))
    stop_counting()
    # did the work happen? Every step gave the view another slice, and the last one is on the screen
    if window.vm.error:
        raise RuntimeError(window.vm.error)
    if len(drawn) != steps or pane.dimension(dim).value != value:
        raise RuntimeError(f"{scenario.name}: {len(drawn)} pictures for {steps} steps")
    if steps % (2 * (row.hi - row.lo)) and window.pane.glw.grab().toImage() == before:
        raise RuntimeError(f"{scenario.name}: the picture on screen did not change")
    return command, paint


def _p90(values: list[float]) -> float:
    return sorted(values)[int(0.9 * (len(values) - 1))]


def _profile(app: QtWidgets.QApplication, window: ViewerWindow, scenario: Scenario, steps: int) -> None:
    profiler = cProfile.Profile()
    profiler.enable()
    _measure(app, window, scenario, steps)
    profiler.disable()
    stats = pstats.Stats(profiler)
    stats.sort_stats("cumulative").print_stats(55)
    stats.sort_stats("tottime").print_stats(30)


def _compare(before_file: Path, after_file: Path) -> None:
    before, after = (json.loads(f.read_text(encoding="utf-8")) for f in (before_file, after_file))
    print(f"{'ms per step (median)':<46}{'before':>9}{'after':>9}{'faster':>9}")
    for name, new in after.items():
        old = before.get(name)
        if old is not None:
            print(f"{name:<46}{old['total']:>9.2f}{new['total']:>9.2f}{old['total'] / new['total']:>8.2f}x")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--size", choices=sorted(SIZES), default="clinical")
    parser.add_argument("--steps", type=int, default=60)
    parser.add_argument("--rounds", type=int, default=3, help="how often each way of stepping is measured, in turn")
    parser.add_argument("--profile", metavar="NAME", help="profile the way of stepping whose name contains NAME")
    parser.add_argument("--json", type=Path, help="also write the numbers to this file")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"), help="compare two --json files")
    args = parser.parse_args()
    if args.compare:
        _compare(*args.compare)
        return 0
    app, window = _open(args.size)
    scenarios = [s for s in SCENARIOS if not s.needs_tof or window.vm.pane.tof_available]
    if args.profile:
        chosen = [s for s in scenarios if args.profile in s.name]
        if not chosen:
            parser.error(f"no way of stepping is called {args.profile!r}")
        _profile(app, window, chosen[0], args.steps)
        return 0
    print(f"size: {args.size}; window {WINDOW[0]} x {WINDOW[1]}; {args.rounds} x {args.steps} steps each; ms per step")
    print(f"{'':<46}{'command':>9}{'paint':>9}{'total':>9}{'p90':>9}{'per s':>8}")
    times: dict[str, tuple[list[float], list[float]]] = {s.name: ([], []) for s in scenarios}
    for _ in range(args.rounds):  # in turn, so that a busy moment of the computer does not fall on one of them
        for scenario in scenarios:
            command, paint = _measure(app, window, scenario, args.steps)
            times[scenario.name][0].extend(command)
            times[scenario.name][1].extend(paint)
    results: dict[str, dict[str, float]] = {}
    for name, (command, paint) in times.items():
        total = [c + p for c, p in zip(command, paint, strict=True)]
        c, p, t = (statistics.median(v) for v in (command, paint, total))
        results[name] = {"command": c, "paint": p, "total": t, "p90": _p90(total)}
        print(f"{name:<46}{c:>9.2f}{p:>9.2f}{t:>9.2f}{_p90(total):>9.2f}{1000 / t:>8.0f}")
    mean = statistics.geometric_mean(r["total"] for r in results.values())
    results[OVERALL] = {"command": 0.0, "paint": 0.0, "total": mean, "p90": 0.0}
    print(f"{OVERALL:<46}{'':>18}{mean:>9.2f}")
    print(f"every step drew another picture; errors: 0; steps measured: {args.rounds * args.steps * len(scenarios)}")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    window.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
