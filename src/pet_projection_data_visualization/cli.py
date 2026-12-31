# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Command line entry point: ``pet-projection-data-visualization [file] [--demo] [--stir-path DIR] [--cache-size MIB]``."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from collections.abc import Generator
from contextlib import contextmanager
from types import TracebackType

from . import __version__
from ._library_path import restart_without_library_path

DEFAULT_CACHE_MIB = 1024  # the model's DEFAULT_CACHE_BYTES; not imported, so --help stays light. Only for the help


def _cache_size(text: str) -> int:
    try:
        mib = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a whole number of MiB: {text!r}") from None
    if mib < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return mib


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pet-projection-data-visualization",
        description="Interactive viewer for STIR projection data (sinograms, viewgrams, TOF bins).",
    )
    # the types are model.FILE_TYPES, not imported for the same reason as DEFAULT_CACHE_MIB; a test compares them
    p.add_argument("path", nargs="?", help="projection data header (*.hs), or a .npy/.npz array file")
    p.add_argument(
        "-f",
        "--filename",
        dest="filename",
        metavar="FILE",
        help="same as the positional PATH (option of the old stir.projdata_visualisation tool)",
    )
    p.add_argument("--demo", action="store_true", help="show a synthetic TOF data set (needs no STIR)")
    p.add_argument(
        "--stir-path",
        metavar="DIR",
        help="STIR install prefix, its python folder (containing the 'stir' package) or a conda "
        "environment (default: $STIR_PYTHON_PATH, then the path saved by the STIR setup "
        "window, else whatever 'import stir' finds)",
    )
    p.add_argument(
        "--cache-size",
        type=_cache_size,
        default=None,
        metavar="MIB",
        help="memory for cached segments, in MiB, for this start (default: the size chosen in Settings, "
        f"at first {DEFAULT_CACHE_MIB}). The least recently used "
        "segments are dropped beyond it; 0 keeps only what is on screen",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    p.add_argument(
        "--theme", choices=("dark", "light"), default=None, help="colour scheme (default: the one used last, else dark)"
    )
    return p


@contextmanager
def _ctrl_c_ends_the_process() -> Generator[None, None, None]:
    """Python turns Ctrl-C into a ``KeyboardInterrupt`` in whichever Qt slot runs next, where PySide prints it and
    goes on; the imports before that can lose it too. Let the system end the process instead, also during a long
    read. A handler that is not Python's own stays: a script that starts the viewer with ``&`` has Ctrl-C ignored,
    for example."""
    before = signal.getsignal(signal.SIGINT)
    if before is not signal.default_int_handler:
        yield
        return
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, before)


@contextmanager
def _errors_are_logged() -> Generator[None, None, None]:
    """Write unexpected errors to the log as well: PySide only prints one of a Qt slot, and the installed app may have
    no terminal. For the command line only: ``launch`` leaves the ``sys.excepthook`` of the calling program alone."""
    before = sys.excepthook

    def log(error: BaseException) -> None:
        logger = logging.getLogger(__package__)
        if isinstance(error, Exception) and logger.hasHandlers():  # else the log has not started; Python prints it
            logger.error("Unexpected error", exc_info=error)

    def log_and_print(kind: type[BaseException], error: BaseException, traceback: TracebackType | None) -> None:
        log(error)
        before(kind, error, traceback)

    sys.excepthook = log_and_print
    try:
        yield
    except Exception as exc:
        log(exc)
        raise
    finally:
        sys.excepthook = before


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    given = sys.argv[1:] if argv is None else argv
    with _ctrl_c_ends_the_process(), _errors_are_logged():
        try:
            from .stir_interface.stir_config import restart_for_saved_path

            # does not return if the saved STIR needs a library path, unless the viewer does not start with that
            start_problem = restart_for_saved_path(given, args.stir_path)
            from .app import NoDisplayError, launch  # imported here so --help works without Qt
        except ImportError:
            restart_without_library_path(given)  # does not return if that library path is the cause
            raise
        try:
            return launch(
                args.filename or args.path,
                stir_path=args.stir_path,
                demo=args.demo,
                theme=args.theme,
                restart_on_save=True,
                cache_bytes="saved" if args.cache_size is None else args.cache_size * (1 << 20),
                start_problem=start_problem,
                reopen_last=True,
            )
        except NoDisplayError as exc:
            print(exc, file=sys.stderr)
            return 1


if __name__ == "__main__":
    sys.exit(main())
