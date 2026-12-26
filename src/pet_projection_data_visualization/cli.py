# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Command line entry point: ``pet-projection-data-visualization [file] [--demo] [--stir-path DIR]``."""
from __future__ import annotations

import argparse
import sys

from . import __version__
from ._library_path import restart_without_library_path


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pet-projection-data-visualization",
        description="Interactive viewer for STIR projection data (sinograms, viewgrams, TOF bins).")
    p.add_argument("path", nargs="?", help="projection data header (*.hs), or a .npy/.npz array file")
    p.add_argument("-f", "--filename", dest="filename", metavar="FILE",
                   help="same as the positional PATH (option of the old stir.projdata_visualisation tool)")
    p.add_argument("--demo", action="store_true", help="show a synthetic TOF data set (needs no STIR)")
    p.add_argument("--stir-path", metavar="DIR",
                   help="STIR install prefix, its python folder (containing the 'stir' package) or a conda "
                        "environment (default: $STIR_PYTHON_PATH, then the path saved by the STIR setup "
                        "window, else whatever 'import stir' finds)")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument("--theme", choices=("dark", "light"), default=None,
                   help="colour scheme (default: the one used last, else dark)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    given = sys.argv[1:] if argv is None else argv
    try:
        from .stir_interface.stir_config import restart_for_saved_path
        restart_for_saved_path(given, args.stir_path)     # does not return if the saved STIR needs a library path
        from .app import launch  # imported here so --help works without Qt
    except ImportError:
        restart_without_library_path(given)           # does not return if that library path is the cause
        raise
    return launch(args.filename or args.path, stir_path=args.stir_path, demo=args.demo, theme=args.theme,
                  restart_on_save=True)


if __name__ == "__main__":
    sys.exit(main())
