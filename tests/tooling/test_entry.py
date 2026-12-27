# SPDX-License-Identifier: Apache-2.0
"""packaging/entry.py: the command line of the frozen app when it has no terminal of its own, as on Windows."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from helpers import ROOT, load_script

# Runs a program in this process's own console, then writes what the console shows to the file named first.
CONSOLE_READER = """
import ctypes, subprocess, sys
from ctypes import wintypes
status = subprocess.call(sys.argv[2:])
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateFileW.restype = wintypes.HANDLE
screen = kernel32.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)
text, count = ctypes.create_unicode_buffer(8001), wintypes.DWORD()
kernel32.ReadConsoleOutputCharacterW.argtypes = [
    wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes._COORD, ctypes.POINTER(wintypes.DWORD)]
if not kernel32.ReadConsoleOutputCharacterW(screen, text, 8000, wintypes._COORD(0, 0), ctypes.byref(count)):
    raise ctypes.WinError(ctypes.get_last_error())
open(sys.argv[1], "w", encoding="utf-8").write(text.value)
sys.exit(status)
"""


@pytest.fixture
def entry():
    return load_script("entry", "packaging")


@pytest.fixture
def shown(entry, monkeypatch) -> list[str]:
    """The texts that the app put in a terminal or message box."""
    texts: list[str] = []
    monkeypatch.setattr(entry, "_show_text", texts.append)
    return texts


def _run(entry, monkeypatch, *args, stdout=None, stderr=None):
    monkeypatch.setattr(sys, "argv", ["app", *args])
    monkeypatch.setattr(sys, "stdout", stdout)
    monkeypatch.setattr(sys, "stderr", stderr)
    return entry.main()


@pytest.mark.parametrize(
    ("args", "status", "expected"),
    [
        (["--help"], 0, "--stir-path DIR"),
        (["--version"], 0, "pet-projection-data-visualization "),
        (["--theme", "neon"], 2, "invalid choice: 'neon'"),
    ],
)
def test_command_line_text_is_shown_without_a_stdout(entry, shown, monkeypatch, args, status, expected):
    with pytest.raises(SystemExit) as e:
        _run(entry, monkeypatch, *args)
    assert e.value.code == status
    assert len(shown) == 1 and expected in shown[0]


def test_only_the_missing_stream_is_replaced(entry, shown, monkeypatch, tmp_path):
    """``app --help > help.txt`` fills the file, and shows nothing on top of it."""
    with (tmp_path / "help.txt").open("w+", encoding="utf-8") as out:
        with pytest.raises(SystemExit):
            _run(entry, monkeypatch, "--help", stdout=out)
        out.seek(0)
        assert "--stir-path DIR" in out.read()
    assert shown == []


def test_the_viewer_starts_with_streams_that_discard_what_is_written(entry, shown, monkeypatch):
    from pet_projection_data_visualization import cli

    def started():
        print("stray", file=sys.stderr)
        print("stray")
        return 7

    monkeypatch.setattr(cli, "main", started)
    assert _run(entry, monkeypatch, "--demo") == 7
    assert shown == []


def _windowed_app(*args):
    """The command that runs entry.py like the frozen app: pythonw.exe has no console either. The one in a
    virtual environment starts a second process, whose parent then has no console, so the base one is used."""
    pythonw = Path(sys.base_prefix) / "pythonw.exe"
    return [str(pythonw), str(ROOT / "packaging" / "entry.py"), *args]


def _environment():
    return dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT / "src"), *filter(None, sys.path)]))


if sys.platform == "win32":  # these need a Windows console and message box

    @pytest.mark.parametrize(
        ("args", "status", "expected"),
        [(["--version"], 0, "pet-projection-data-visualization "), (["--theme", "neon"], 2, "invalid choice: 'neon'")],
    )
    def test_the_text_appears_in_the_terminal_that_started_the_app(tmp_path, args, status, expected):
        screen = tmp_path / "console.txt"
        done = subprocess.run(
            [sys.executable, "-c", CONSOLE_READER, str(screen), *_windowed_app(*args)],
            check=False,
            env=_environment(),
            creationflags=subprocess.CREATE_NEW_CONSOLE,
            timeout=60,
        )
        assert done.returncode == status
        assert expected in screen.read_text(encoding="utf-8")

    def test_a_message_box_shows_the_text_when_there_is_no_terminal():
        import ctypes

        user32 = ctypes.WinDLL("user32")
        user32.FindWindowW.restype = user32.GetDlgItem.restype = ctypes.c_void_p
        user32.GetDlgItem.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_wchar_p]
        user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_void_p]
        # a windowed program in between, because pytest itself may run in a terminal
        app = _windowed_app("--theme", "neon")
        between = [app[0], "-c", "import subprocess, sys; sys.exit(subprocess.call(sys.argv[1:]))"]
        text = ctypes.create_unicode_buffer(4000)
        with subprocess.Popen([*between, *app], env=_environment()) as process:
            try:
                box, deadline = None, time.monotonic() + 30
                # the box can be found before its label is there, so go on until the label has its text
                while not text.value and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.1)
                    box = user32.FindWindowW("#32770", "PETProjectionDataVisualization")  # the class of message boxes
                    label = user32.GetDlgItem(box, 0xFFFF) if box else None
                    if label:
                        user32.SendMessageW(label, 0x000D, len(text), text)  # WM_GETTEXT
                assert box, f"no message box; exit status {process.poll()}"
                user32.PostMessageW(box, 0x0010, None, None)  # WM_CLOSE
                assert process.wait(timeout=30) == 2
            finally:  # an app left behind would keep this test waiting
                if process.poll() is None:
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], check=False)
        assert "invalid choice: 'neon'" in text.value
