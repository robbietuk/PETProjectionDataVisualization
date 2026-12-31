# SPDX-License-Identifier: Apache-2.0
"""Headless pictures of the main window with the demo data.

    QT_QPA_PLATFORM=offscreen python scripts/screenshots.py --out-dir shots [--prefix after]

Writes ``<prefix>-<theme>-<width>.png`` for the dark and light themes at a normal (1320 px) and a
narrow (1064 px, about the least) width. Used for the before/after evidence of visual changes in pull requests.

    QT_QPA_PLATFORM=offscreen python scripts/screenshots.py --readme [--out-dir docs/screenshots]

Retakes the pictures that README.md shows (``README_FILES``). The release workflow runs this for every
release pull request (release.yml, job ``pictures``). It needs Pillow, which writes the animation, and the
Inter font for the look the viewer is designed with.
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

if TYPE_CHECKING:
    from PySide6 import QtGui, QtWidgets

    from pet_projection_data_visualization.view.window import ViewerWindow

WIDTHS = (1320, 1064)
HEIGHT = 840
README_WIDTH = 1440
README_HEIGHT = 1060  # at least, so that the profile plots are easy to read; `grab_with_plots` adds what they need
HALF_SCREEN = 960  # half of a 1920 px screen
START_SIZE = (880, 460)
GIF_WIDTH = 880  # about the width of a README on GitHub
GIF_FRAME_MS = 350
HOT_SPOT = (12.0, 43.0)  # (tangential, view) of a bright spot in the first sinogram of the demo data


@contextmanager
def demo_window(app: QtWidgets.QApplication, theme: str) -> Generator[ViewerWindow, None, None]:
    """The viewer in ``theme`` with the demo data loaded."""
    from pet_projection_data_visualization.app import build

    vm, window = build(theme=theme)
    if not vm.load_demo():
        raise RuntimeError(f"load failed: {vm.error}")
    window.show()
    try:
        yield window
    finally:
        window.close()


def grab(app: QtWidgets.QApplication, window: ViewerWindow, width: int, height: int = HEIGHT) -> QtGui.QPixmap:
    window.resize(width, height)
    for _ in range(5):
        app.processEvents()
    if window.vm.error:
        raise RuntimeError(window.vm.error)
    return window.grab()


def save(picture: QtGui.QPixmap, path: Path) -> None:
    if not picture.save(str(path)):
        raise RuntimeError(f"could not save {path}")
    print(path)


# ---- the README's pictures ------------------------------------------------------------------------------------
def frozen_sinogram(window: ViewerWindow) -> None:
    """A sinogram with both profiles frozen on a bright spot."""
    window.vm.pane.click_at(*HOT_SPOT)


def grab_with_plots(app: QtWidgets.QApplication, window: ViewerWindow, width: int) -> QtGui.QPixmap:
    """The window just high enough for the whole plot column: in a lower one the last plots are scrolled away."""
    height = README_HEIGHT
    picture = grab(app, window, width, height)
    for _ in range(3):  # without a scroll bar the captions wrap differently, so the need can change a little
        if (missing := hidden_plot_height(window)) <= 0:
            return picture
        height += missing
        picture = grab(app, window, width, height)
    raise RuntimeError(f"the plots do not fit in a window of {width} x {height}")


def hidden_plot_height(window: ViewerWindow) -> int:
    """How many pixels of the plot column are scrolled away; 0 or less when all of it is on screen."""
    plots = window.pane.plot_splitter
    viewport = plots.parentWidget()
    assert viewport is not None  # of the scroll area around the plots
    return plots.minimumSizeHint().height() - viewport.height()


def viewgram(window: ViewerWindow) -> None:
    """A viewgram summed over TOF in another colour map, with the profile of every TOF bin."""
    from pet_projection_data_visualization.viewmodel import ImageType, TofDisplay

    pane = window.vm.pane
    pane.set_slice_mode(ImageType.VIEWGRAM)
    pane.set_tof_mode(TofDisplay.SUM)
    pane.set_colormap("inferno")
    pane.set_show_tof_overlay(True)
    if (image := pane.image) is not None:
        row, col = divmod(int(image.data.argmax()), image.data.shape[1])
        rows, cols = image.data.shape
        pane.set_manual_levels(0.0, float(image.data.max()))
        pane.click_at(image.x0 + (col + 0.5) * image.width / cols, image.y0 + (row + 0.5) * image.height / rows)


def popped_out_profiles(window: ViewerWindow) -> None:
    """The profiles in front of a narrow window."""
    frozen_sinogram(window)
    window.pane.plot_panel.set_open(True)


# file name: (theme, window width, what to show)
README_PICTURES: dict[str, tuple[str, int, Callable[[ViewerWindow], None]]] = {
    "dark.png": ("dark", README_WIDTH, frozen_sinogram),
    "light.png": ("light", README_WIDTH, frozen_sinogram),
    "viewgram.png": ("dark", README_WIDTH, viewgram),
    "narrow.png": ("light", HALF_SCREEN, popped_out_profiles),
}
README_START = "start.png"
README_SCANNER = "scanner.png"
README_ANIMATION = "tof.gif"
README_FILES = frozenset({*README_PICTURES, README_START, README_SCANNER, README_ANIMATION})


def save_start(app: QtWidgets.QApplication, path: Path) -> None:
    """The window before any data is loaded."""
    from pet_projection_data_visualization.app import build

    _, window = build(theme="dark")
    window.show()
    try:
        save(grab(app, window, *START_SIZE), path)
    finally:
        window.close()


def save_scanner_views(app: QtWidgets.QApplication, path: Path) -> None:
    """The scanner view of the three image types side by side, all through the same line of response."""
    from PySide6 import QtCore, QtGui

    from pet_projection_data_visualization.viewmodel import ImageType

    tangential, view = HOT_SPOT
    cards: list[QtGui.QPixmap] = []
    with demo_window(app, "dark") as window:
        pane = window.vm.pane
        grab_with_plots(app, window, README_WIDTH)
        frozen_sinogram(window)
        pane.set_value("view", int(view))
        pane.set_value("tangential", int(tangential))
        for image_type in (ImageType.SINOGRAM, ImageType.VIEWGRAM, ImageType.TANGENTIAL):
            pane.set_slice_mode(image_type)
            grab_with_plots(app, window, README_WIDTH)
            cards.append(window.pane.scanner_dock.grab())
    gap = 8
    sheet = QtGui.QPixmap(sum(c.width() + gap for c in cards) - gap, max(c.height() for c in cards))
    sheet.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(sheet)
    x = 0
    for card in cards:
        painter.drawPixmap(x, 0, card)
        x += card.width() + gap
    painter.end()
    save(sheet, path)


def save_animation(app: QtWidgets.QApplication, path: Path) -> None:
    """Plays once through the TOF bins, with the colour levels locked to the whole data set."""
    from PIL import Image
    from PySide6 import QtCore

    frames: list[Image.Image] = []
    with demo_window(app, "dark") as window:
        pane = window.vm.pane
        frozen_sinogram(window)
        height = grab_with_plots(app, window, README_WIDTH).height()  # the same for every frame
        pane.lock_global_range()
        while pane.global_range_progress is not None:
            pane.advance_global_range()
        tof = pane.dimension("tof")
        for tof_bin in range(tof.lo, tof.hi + 1):
            pane.set_value("tof", tof_bin)
            shot = grab(app, window, README_WIDTH, height).toImage()
            shot = shot.scaledToWidth(GIF_WIDTH, QtCore.Qt.TransformationMode.SmoothTransformation)
            shot = shot.convertToFormat(shot.Format.Format_RGB888)
            raw = bytes(shot.constBits())
            frames.append(Image.frombytes("RGB", (shot.width(), shot.height()), raw, "raw", "RGB", shot.bytesPerLine()))
    # one palette for every frame, so that what does not change does not flicker: the commonest colours as they
    # are (the surfaces of the window), and the rest spread over the colour map
    sheet = Image.new("RGB", (GIF_WIDTH, sum(f.height for f in frames)))
    for i, frame in enumerate(frames):
        sheet.paste(frame, (0, i * frame.height))
    pixels = sheet.tobytes()
    counts = Counter(pixels[i : i + 3] for i in range(0, len(pixels), 3 * 7))  # every 7th pixel is enough
    common = b"".join(colour for colour, _ in counts.most_common(56))
    spread = sheet.quantize(200, method=Image.Quantize.MAXCOVERAGE).getpalette() or []
    palette = Image.new("P", (1, 1))
    palette.putpalette(common + bytes(spread[: 200 * 3]))
    still = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    still[0].save(path, save_all=True, append_images=still[1:], duration=GIF_FRAME_MS, loop=0, optimize=False)
    print(path)


def take_readme_pictures(app: QtWidgets.QApplication, out_dir: Path) -> None:
    for name, (theme, width, prepare) in README_PICTURES.items():
        with demo_window(app, theme) as window:
            grab(app, window, width, README_HEIGHT)  # the final layout first: a narrow window folds its profiles
            prepare(window)
            save(grab_with_plots(app, window, width), out_dir / name)
    save_start(app, out_dir / README_START)
    save_scanner_views(app, out_dir / README_SCANNER)
    save_animation(app, out_dir / README_ANIMATION)


# ---- before and after a visual change ---------------------------------------------------------------------------
def take_comparison_pictures(app: QtWidgets.QApplication, out_dir: Path, prefix: str) -> None:
    from pet_projection_data_visualization.view.theme import PALETTES

    for theme in PALETTES:
        with demo_window(app, theme) as window:
            for width in WIDTHS:
                save(grab(app, window, width), out_dir / f"{prefix}-{theme}-{width}.png")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--readme", action="store_true", help="retake the pictures in README.md")
    p.add_argument("--out-dir", help="default: screenshots, or docs/screenshots with --readme")
    p.add_argument("--prefix", default="shot", help="start of the file names (not with --readme)")
    args = p.parse_args(argv)
    default = Path(__file__).resolve().parents[1] / "docs" / "screenshots" if args.readme else Path("screenshots")
    out_dir = Path(str(args.out_dir)) if args.out_dir else default
    out_dir.mkdir(parents=True, exist_ok=True)

    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    if not isinstance(app, QtWidgets.QApplication):
        print("a non-GUI application already exists", file=sys.stderr)
        return 1
    try:
        if args.readme:
            take_readme_pictures(app, out_dir)
        else:
            take_comparison_pictures(app, out_dir, str(args.prefix))
    except RuntimeError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
