# SPDX-License-Identifier: Apache-2.0
"""Entry point of the frozen app on every platform (PyInstaller runs this as ``__main__``).

Sets up the bundled STIR, then hands over to ``pet_projection_data_visualization.cli:main``.

Self-test (used by build_app.py and CI)::

    PETPDV_SELF_TEST=1 [PETPDV_SELF_TEST_LOG=out.txt] <frozen executable> (FILE | --demo) [--out PNG]

runs the bundled ``scripts/ci_smoke.py`` instead of opening the window, and reports where ``stir``
was imported from. The report goes to PETPDV_SELF_TEST_LOG when set, because a windowed Windows
executable has no stdout.

Update test (update_test.py)::

    PETPDV_UPDATE_TEST=<port> <installed executable>

takes itself for an old version, looks for a release on that port of this computer instead of on GitHub, and clicks
through the update. Only a port can be given, so that nobody can send a viewer to a download of theirs with it.
"""

from __future__ import annotations

import contextlib
import io
import os
import sys
from pathlib import Path


def _setup_bundle() -> None:
    base: str | None = getattr(sys, "_MEIPASS", None)  # set by PyInstaller in the frozen app
    if base is None:  # not frozen: running from a checkout
        return
    # STIR reads radionuclide/CT tables from a config dir compiled into the library. That path points
    # at the build machine (and conda-forge's relocation can leave it NUL-padded or naming another
    # version), so use the copy inside the bundle.
    # A user's own STIR_CONFIG_DIR is kept only if it really holds the tables; a stale or mistyped one
    # would otherwise make every .hs fail to load.
    config = Path(base) / "stir_config"
    user = os.environ.get("STIR_CONFIG_DIR", "")
    # os.path.isfile, because Path.is_file raises for a folder that may not be read (before Python 3.14)
    user_has_tables = os.path.isfile(Path(user) / "radionuclide_info.json")  # noqa: PTH113 - see above
    if config.is_dir() and not user_has_tables:
        os.environ["STIR_CONFIG_DIR"] = str(config)
    # The bundle carries its own STIR; a STIR_PYTHON_PATH meant for another install would load a
    # second, ABI-incompatible copy of the SWIG module. (--stir-path still overrides on purpose.)
    os.environ.pop("STIR_PYTHON_PATH", None)
    # Very old macOS versions pass a process serial number when launched from Finder.
    sys.argv[1:] = [a for a in sys.argv[1:] if not a.startswith("-psn_")]


def _self_test(argv: list[str]) -> int:
    import runpy

    if not hasattr(sys, "_MEIPASS"):
        print("PETPDV_SELF_TEST only works in the frozen app; from a checkout run scripts/ci_smoke.py", file=sys.stderr)
        return 2

    log_path = os.environ.get("PETPDV_SELF_TEST_LOG")
    log = Path(log_path).open("w", encoding="utf-8") if log_path else None  # noqa: SIM115 - closed in finally
    saved = sys.stdout, sys.stderr
    if log is not None:
        sys.stdout = sys.stderr = log
    try:
        bundle: str = getattr(sys, "_MEIPASS")  # noqa: B009 - not in the sys stub: PyInstaller adds it
        smoke = runpy.run_path(str(Path(bundle) / "ci_smoke.py"), run_name="ci_smoke")
        rc: int = smoke["main"](argv)
        import stir

        print(f"stir imported from {stir.__file__}")
        print(f"stir._stir loaded from {sys.modules['stir._stir'].__file__}")
        for lib in _loaded_native_libraries():
            print(f"native library {lib}")
        print(f"STIR_CONFIG_DIR={os.environ.get('STIR_CONFIG_DIR')}")
        print(f"exit status {rc}")
        return rc
    except BaseException:  # noqa: BLE001 - whatever stops it, also a SystemExit, belongs in the report
        import traceback

        traceback.print_exc()  # into the log, which is all a windowed executable has
        return 1
    finally:
        if log is not None:
            log.flush()
            sys.stdout, sys.stderr = saved
            log.close()


def _prepare_update_test(port: int) -> None:
    """Have the viewer that starts next find a new version on ``port``, download it and install it."""
    from PySide6 import QtCore, QtWidgets

    from pet_projection_data_visualization import app as viewer
    from pet_projection_data_visualization.view.window import ViewerWindow
    from pet_projection_data_visualization.viewmodel import ViewerViewModel

    site = f"http://127.0.0.1:{port}"

    class FromThisComputer(viewer.SelfUpdate):
        def __init__(self, program: Path | None, folder: Path) -> None:
            super().__init__(program, folder, web=site, api=site)

    show = viewer._show_viewer

    def show_and_update(
        app: QtWidgets.QApplication,
        vm: ViewerViewModel,
        window: ViewerWindow,
        projdata: object,
        demo: bool,
        start_problem: str | None = None,
        session: QtCore.QSettings | None = None,
    ) -> int:
        panel = window.updates.panel
        buttons = [window.updates.icon, panel.download_button, panel.install_button]

        def click_the_next() -> None:
            if buttons and buttons[0].isVisible():
                buttons.pop(0).click()

        timer = QtCore.QTimer(window)
        timer.timeout.connect(click_the_next)
        timer.start(200)
        return show(app, vm, window, projdata, demo, start_problem, session)

    viewer.__version__ = "2000.1.0"
    viewer.SelfUpdate = FromThisComputer
    viewer._show_viewer = show_and_update


def _loaded_native_libraries() -> list[str]:
    """Paths of the shared libraries loaded into this process."""
    if sys.platform.startswith("linux"):
        with Path("/proc/self/maps").open(encoding="utf-8", errors="replace") as f:
            paths = {ln.split(None, 5)[5].strip() for ln in f if len(ln.split(None, 5)) == 6}
        return sorted(p for p in paths if p.startswith("/") and ".so" in Path(p).name)
    if sys.platform == "darwin":
        import ctypes

        dyld = ctypes.CDLL(None)
        dyld._dyld_image_count.restype = ctypes.c_uint32
        dyld._dyld_get_image_name.restype = ctypes.c_char_p
        dyld._dyld_get_image_name.argtypes = [ctypes.c_uint32]
        return sorted(dyld._dyld_get_image_name(i).decode() for i in range(dyld._dyld_image_count()))
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
        psapi.EnumProcessModules.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.HMODULE),
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
        ]
        modules, needed = (wintypes.HMODULE * 4096)(), wintypes.DWORD()
        if not psapi.EnumProcessModules(
            kernel32.GetCurrentProcess(), modules, ctypes.sizeof(modules), ctypes.byref(needed)
        ):
            return []
        buf = ctypes.create_unicode_buffer(32768)
        count = min(len(modules), needed.value // ctypes.sizeof(wintypes.HMODULE))
        # GetModuleFileNameW writes each name into buf, which is read before the next call
        return sorted(
            buf.value for module in modules[:count] if module and kernel32.GetModuleFileNameW(module, buf, len(buf))
        )
    return []


def _show_text(text: str) -> None:
    """Show ``text`` in the terminal that started this windowed Windows app, or in a message box without one."""
    if sys.platform == "win32":  # elsewhere the app has a stdout, unless whoever started it closed it
        import ctypes

        if ctypes.WinDLL("kernel32").AttachConsole(ctypes.c_uint32(-1)):  # -1: the console of the parent process
            try:
                # the terminal does not wait for a windowed app, so its next prompt may already be on the line
                with Path("CONOUT$").open("w", encoding="utf-8", errors="replace") as terminal:
                    terminal.write(f"\n{text}")
            except OSError:
                pass  # the message box below shows it
            else:
                return
        information_in_front = 0x40 | 0x10000  # MB_ICONINFORMATION | MB_SETFOREGROUND
        ctypes.WinDLL("user32").MessageBoxW(None, text, "PETProjectionDataVisualization", information_in_front)


def _give_missing_streams() -> None:
    """A windowed Windows app has no stdout and stderr, unless they are redirected. Show what the command line
    alone prints (``--help``, ``--version``, a wrong option), and give later stray writes somewhere to go.

    The terminal is not kept for those: Ctrl-C in it, or closing it, would then end the viewer."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from pet_projection_data_visualization.cli import build_parser

    printed = io.StringIO()
    try:
        with contextlib.redirect_stdout(sys.stdout or printed), contextlib.redirect_stderr(sys.stderr or printed):
            build_parser().parse_args()
    except SystemExit:
        if printed.getvalue():
            _show_text(printed.getvalue())
        raise
    nowhere = Path(os.devnull).open("w", encoding="utf-8")  # noqa: SIM115 - open until exit
    sys.stdout = sys.stdout or nowhere
    sys.stderr = sys.stderr or nowhere


def main() -> int:
    _setup_bundle()
    if os.environ.get("PETPDV_SELF_TEST") == "1":
        return _self_test(sys.argv[1:])
    _give_missing_streams()
    if port := os.environ.pop("PETPDV_UPDATE_TEST", ""):  # not for the viewer that the update opens
        _prepare_update_test(int(port))
    from pet_projection_data_visualization.cli import main as cli_main

    return cli_main()


if __name__ == "__main__":
    sys.exit(main())
