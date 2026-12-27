# SPDX-License-Identifier: Apache-2.0
"""STIR's console output, caught while it opens a file. No STIR is needed: the fakes write to the process's stderr
(file descriptor 2) as its C++ code does."""

from __future__ import annotations

import io
import os
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from fakes import FakeProjData, make_fake_stir
from pet_projection_data_visualization.stir_interface import open_stir_source, stir_messages
from pet_projection_data_visualization.stir_interface.stir_messages import ConsoleOutput, capture_console
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway

UNSUPPORTED = (
    "\nERROR: ProjData::read_from_file could not read projection data x.hs.\nUnsupported file format? Aborting.\n"
)


def gateway(says: str, error: str = "") -> SwigStirGateway:
    def read_from_file(_name: str) -> FakeProjData:
        os.write(2, says.encode())
        if error:
            os.write(2, error.encode())
            raise RuntimeError(error)
        return FakeProjData()

    stir = make_fake_stir(FakeProjData())
    stir.ProjData.read_from_file = read_from_file
    return SwigStirGateway(stir_module=stir)


def test_messages_are_one_line_each_without_repeats_or_other_output():
    text = (
        "something else\n\nWARNING: Interfile warning: I have used all explicit settings\n\tfrom the header.\n\n\n"
        "INFO: not this\n\nWARNING: twice\n\nWARNING: twice\nWARNING: \n\nERROR: bad\nreason\n\nWARNING:root:Python's\n"
    )
    assert ConsoleOutput(text).messages() == (
        "Interfile warning: I have used all explicit settings from the header.",
        "twice",
        "bad reason",
    )


def test_what_is_captured_still_reaches_the_console(capfd: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch):
    console = ConsoleOutput()
    monkeypatch.setattr(sys, "stderr", os.fdopen(2, "w", newline="\n", closefd=False))
    with capture_console(console):
        os.write(2, b"\nWARNING: from C++\n")
        print("from Python", file=sys.stderr)
        assert console.text == ""
    os.write(2, b"after\n")
    assert console.messages() == ("from C++ from Python",)
    assert capfd.readouterr().err == "\nWARNING: from C++\nfrom Python\nafter\n"


def test_stderr_is_restored_after_an_error(capfd: pytest.CaptureFixture[str]):
    console = ConsoleOutput()

    def crash() -> None:
        with capture_console(console):
            os.write(2, b"WARNING: before\n")
            raise RuntimeError

    with pytest.raises(RuntimeError):
        crash()
    os.write(2, b"after\n")
    assert console.messages() == ("before",) and capfd.readouterr().err == "WARNING: before\nafter\n"


@pytest.mark.parametrize("broken", ["dup", "dup2", "TemporaryFile"])
def test_without_a_usable_stderr_nothing_is_captured(
    monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], broken: str
):
    def fail(*_args: object, **_kwargs: object) -> None:
        raise OSError(9, "Bad file descriptor")

    with monkeypatch.context() as patch:
        patch.setattr(tempfile if broken == "TemporaryFile" else os, broken, fail)
        console = ConsoleOutput()
        with capture_console(console):
            os.write(2, b"WARNING: seen\n")
    assert console.messages() == () and capfd.readouterr().err == "WARNING: seen\n"


def test_a_full_disk_is_noticed_before_stirs_output_goes_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
):
    class FullDisk(io.FileIO):
        def write(self, _data: object) -> int:
            return 100

    console = ConsoleOutput()
    with monkeypatch.context() as patch:
        patch.setattr(tempfile, "TemporaryFile", lambda **_: FullDisk(tmp_path / "output", "w+"))
        with capture_console(console):
            os.write(2, b"WARNING: seen\n")
    assert console.messages() == () and capfd.readouterr().err == "WARNING: seen\n"


def test_more_output_than_the_reserved_space(capfd: pytest.CaptureFixture[str]):
    console = ConsoleOutput()
    with capture_console(console):
        for n in range(2000):
            os.write(2, f"\nWARNING: {n} {'w' * 80}\n".encode())
    assert len(console.messages()) == 2000 and "\0" not in console.text
    assert "WARNING: 1999" in capfd.readouterr().err


@pytest.mark.parametrize("encoded", ["café".encode(), "café".encode("latin-1")])
def test_accents_in_the_output(encoded: bytes, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(stir_messages.locale, "getencoding", lambda: "latin-1")
    console = ConsoleOutput()
    with capture_console(console):
        os.write(2, b"WARNING: " + encoded + b"\n")
    assert console.messages() == ("café",)


def test_a_stand_in_for_stderr_without_flush(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "stderr", object())
    with capture_console(ConsoleOutput()):
        pass


def test_no_python_stderr_as_in_a_windowed_app(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(sys, "stderr", None)
    console = ConsoleOutput()
    with capture_console(console):
        os.write(2, b"WARNING: seen\n")
    assert console.messages() == ("seen",)


def test_a_capture_leaves_no_file_descriptor_open():
    def next_free() -> int:
        fd = os.dup(1)
        os.close(fd)
        return fd

    before = next_free()
    for _ in range(3):
        with capture_console(ConsoleOutput()):
            pass
    assert next_free() == before


def test_a_second_thread_waits_its_turn(capfd: pytest.CaptureFixture[str]):
    seen: list[tuple[str, ...]] = []

    def other() -> None:
        console = ConsoleOutput()
        with capture_console(console):
            os.write(2, b"WARNING: other\n")
        seen.append(console.messages())

    thread = threading.Thread(target=other)
    console = ConsoleOutput()
    with capture_console(console):
        thread.start()
        thread.join(0.2)
        assert thread.is_alive()
        os.write(2, b"WARNING: first\n")
    thread.join(10)
    assert console.messages() == ("first",) and seen == [("other",)]
    os.write(2, b"after\n")
    assert capfd.readouterr().err.endswith("after\n") and stir_messages._lock.acquire(blocking=False)
    stir_messages._lock.release()


def test_warnings_of_a_file_that_opens_are_kept(tmp_path: Path):
    source = open_stir_source(str(tmp_path / "x.hs"), gateway=gateway("\nWARNING: unrecognized keyword: k\n\n"))
    assert source.info.warnings == ("unrecognized keyword: k",)
    assert open_stir_source(str(tmp_path / "x.hs"), gateway=gateway("\nINFO: fine\n")).info.warnings == ()


def test_the_warnings_replace_unsupported_file_format(caplog: pytest.LogCaptureFixture):
    with pytest.raises(OSError, match="could not read") as caught:
        gateway("\nWARNING: Interfile error: per-segment\n\nWARNING: parsing failed\n", UNSUPPORTED).open("x.hs")
    assert str(caught.value) == "STIR could not read 'x.hs': Interfile error: per-segment; parsing failed"
    assert "- Interfile error: per-segment\n- parsing failed\n- ProjData::read_from_file could" in caplog.text


def test_unknown_keywords_do_not_hide_the_reason(caplog: pytest.LogCaptureFixture):
    noise = "".join(f"\nWARNING: KeyParser warning: unrecognized keyword: k{n}\n\n" for n in range(6))
    with pytest.raises(OSError, match="could not read") as caught:
        gateway(noise + "\nWARNING: Interfile error: per-segment\n", UNSUPPORTED).open("x.hs")
    assert str(caught.value) == "STIR could not read 'x.hs': Interfile error: per-segment" and "k5" in caplog.text
    with pytest.raises(OSError, match="Unsupported file format"):
        gateway(noise, UNSUPPORTED).open("x.hs")


def test_another_error_is_kept_beside_the_warnings():
    with pytest.raises(OSError, match="could not read") as caught:
        gateway("WARNING: odd\n", "\nERROR: no config file\n").open("x.hs")
    assert str(caught.value) == "STIR could not read 'x.hs': no config file; odd"
    with pytest.raises(OSError, match="Unsupported file format"):  # nothing better to say
        gateway("", UNSUPPORTED).open("x.hs")


def test_many_or_long_warnings_are_cut_short_in_the_message_only(caplog: pytest.LogCaptureFixture):
    says = "".join(f"\nWARNING: {n} {'w' * 1000} end{n}\n" for n in range(5))
    with pytest.raises(OSError, match="the log has 2 more") as caught:
        gateway(says, UNSUPPORTED).open("x.hs")
    assert len(str(caught.value)) < 1100 and "0 www" not in str(caught.value) and "end0" in caplog.text
