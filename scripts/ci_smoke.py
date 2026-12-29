# SPDX-License-Identifier: Apache-2.0
"""Smoke run used by CI: open the real window, load data, step through every slice mode, save a screenshot,
compare a few values of STIR's sample file, and exit non-zero on any failure. Headless unless QT_QPA_PLATFORM
names another platform.

    python scripts/ci_smoke.py --demo [--out shot.png]
    python scripts/ci_smoke.py path/to/file.hs [--out shot.png]

This plays the role STIR's CI gives to running ``examples/python/recon_demo_gradient.py``.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pet_projection_data_visualization.viewmodel import ViewerViewModel

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# ((axial, view, tangential), value) of a few bins of STIR's recon_demo sample, read from its .s file with numpy.
# A file with another name is only opened.
KNOWN_VALUES: dict[str, tuple[tuple[tuple[int, int, int], float], ...]] = {
    "smalllong.hs": (((17, 40, -3), 6.1605635), ((5, 20, 10), 2.6155648), ((22, 3, -5), 1.5388227)),
}


def wrong_values(vm: ViewerViewModel, path: str) -> list[str]:
    """The bins of KNOWN_VALUES that an image of some slice mode shows with another value."""
    from pet_projection_data_visualization.viewmodel import ImageType

    wrong: list[str] = []
    for position, expected in KNOWN_VALUES.get(Path(path).name, ()):
        at = dict(zip(("axial", "view", "tangential"), position, strict=True))
        for mode in ImageType:
            vm.pane.set_slice_mode(mode)
            for axis, number in at.items():
                vm.pane.set_value(axis, number)
            image = vm.pane.image
            if image is None or vm.error:
                wrong.append(f"{mode} at {at}: {vm.error or 'no image'}")
                continue
            # x0 and y0 are half a pixel before the first bin
            shown = float(
                image.data[at[image.row_label] - round(image.y0 + 0.5), at[image.col_label] - round(image.x0 + 0.5)]
            )
            if abs(shown - expected) > 1e-5 * abs(expected):
                wrong.append(f"{mode} at {at}: {shown} instead of {expected}")
    return wrong


def check_secure_connections() -> None:
    """Raises if this build cannot open https addresses, which the check for a new version needs. Sends nothing."""
    from PySide6 import QtNetwork

    if not QtNetwork.QSslSocket.supportsSsl():
        raise RuntimeError("no secure connections: the check for a new version cannot work")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("path", nargs="?")
    p.add_argument("--demo", action="store_true")
    p.add_argument("--out", default="ci_smoke.png")
    args = p.parse_args(argv)
    if not args.demo and not args.path:
        p.error("give a path or --demo")

    from PySide6 import QtGui, QtWidgets

    from pet_projection_data_visualization.app import build
    from pet_projection_data_visualization.viewmodel import ImageType

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    vm, window = build()
    ok = vm.load_demo() if args.demo else vm.load(args.path)
    if not ok:
        print(f"load failed: {vm.error}", file=sys.stderr)
        return 1
    window.resize(1200, 800)
    window.show()
    deadline = time.monotonic() + 30
    while not ((handle := window.windowHandle()) and handle.isExposed()):  # on a real screen it takes a moment
        if time.monotonic() > deadline:
            print("the window did not open", file=sys.stderr)
            return 1
        app.processEvents()
        time.sleep(0.01)
    for mode in ImageType:
        vm.pane.set_slice_mode(mode)
        app.processEvents()
        if vm.error:
            print(f"{mode}: {vm.error}", file=sys.stderr)
            return 1
    if not window.grab().save(args.out):
        print(f"could not save {args.out}", file=sys.stderr)
        return 1
    if args.path and (wrong := wrong_values(vm, args.path)):
        print("wrong values:", *wrong, sep="\n  ", file=sys.stderr)
        return 1
    if args.path and (known := KNOWN_VALUES.get(Path(args.path).name)):
        print(f"{len(known)} known values are right in every slice mode")
    check_secure_connections()
    print(f"ok: {vm.source_label} on {QtGui.QGuiApplication.platformName()}, screenshot in {args.out}")
    window.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
