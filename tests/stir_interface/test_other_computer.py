# SPDX-License-Identifier: Apache-2.0
"""On Windows, a header cannot choose which other computers are connected to."""

import contextlib
import locale
import logging
import os
import sys
from pathlib import Path

import pytest

from fakes import FakeGateway, FakeProjData, make_fake_stir
from helpers import need
from pet_projection_data_visualization.model import HeaderMismatchError, UnreadableDataFileError
from pet_projection_data_visualization.stir_interface import interfile_header, open_stir_source
from pet_projection_data_visualization.stir_interface.interfile_header import InterfileHeader
from pet_projection_data_visualization.stir_interface.other_computer import is_on_other_computer
from pet_projection_data_visualization.stir_interface.swig_gateway import SwigStirGateway
from pet_projection_data_visualization.viewmodel import ViewerViewModel

FAR = r"\\other.invalid\data\scan.s"  # no computer can have a name that ends in .invalid
END = "!END OF INTERFILE :="


@pytest.fixture
def windows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(interfile_header, "_WINDOWS", True)


def write(folder: Path, *lines: str, end: str = f"{END}\n", newline: str = "\n") -> str:
    path = folder / "scan.hs"
    path.write_bytes(newline.join(["!INTERFILE :=", *lines, end]).encode())
    return str(path)


def assert_refused(path: str, match: str = "may be on another computer") -> None:
    gateway = FakeGateway()
    with pytest.raises(HeaderMismatchError, match=match):
        open_stir_source(path, gateway=gateway)
    assert gateway.opened == []  # STIR must not see it


@pytest.mark.parametrize(
    "name",
    [
        FAR,
        FAR.replace("\\", "/"),
        r"\/other.invalid\data/scan.s",
        "\xa0" + FAR,
        r"\\?\UNC\other.invalid\data\scan.s",
        r"\\.\UNC\other.invalid\data\scan.s",
        r"\??\UNC\other.invalid\data\scan.s",
        r"\\.\C:\..\UNC\other.invalid\data\scan.s",
        r"\\\other.invalid\data\scan.s",
        r"\\lab.invalid\..\other.invalid\scan.s",
        r"\\lab\data\scan.s",  # it may be another computer than lab.invalid
        r"\\lab.invalid@8080\data\scan.s",
        "\\\\",
    ],
)
def test_a_server_that_the_user_did_not_choose_is_another_computer(monkeypatch: pytest.MonkeyPatch, name: str):
    monkeypatch.setattr(os.path, "realpath", str)  # it would look for the server
    for opened in (r"C:\scans\scan.hs", "scan.hs", r"\\lab.invalid\data\scan.hs"):
        assert is_on_other_computer(name, opened)


@pytest.mark.parametrize("name", ["scan.s", r"..\raw\scan.s", r"C:\raw\scan.s", "Z:/raw/scan.s", r"\raw\scan.s", ""])
def test_other_names_are_on_no_other_computer(name: str):
    assert not is_on_other_computer(name, r"C:\scans\scan.hs")


@pytest.mark.parametrize(
    "opened", [r"\\lab.invalid\data\scan.hs", "//LAB.invalid/other/scan.hs", r"\\?\UNC\lab.invalid\data\scan.hs"]
)
def test_the_server_of_the_header_itself_is_allowed(monkeypatch: pytest.MonkeyPatch, opened: str):
    monkeypatch.setattr(os.path, "realpath", str)
    assert not is_on_other_computer(r"\\lab.invalid\data\scan.s", opened)


def test_the_server_behind_a_drive_letter_is_allowed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(os.path, "realpath", lambda path: path.replace("Z:", r"\\lab.invalid\data"))
    assert not is_on_other_computer(r"\\lab.invalid\data\scan.s", r"Z:\scan.hs")
    assert is_on_other_computer(FAR, r"Z:\scan.hs")


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize(
    "lines",
    [
        [f"name of data file := {FAR}"],
        [f"!Name_of  data file:={FAR}"],
        [f"name of data file[1] := {FAR}"],
        [f"name of data file := {FAR}", "name of data file := scan.s"],
        ["name of data file := scan.s", f"name of crystal map := {FAR}"],
        ["name of data file := scan.s", END, f"name of data file := {FAR}"],
        ["name of data file := \\", FAR],
        ["name of data file := ${PET_TEST_FAR}"],
    ],
    ids=["plain", "spelling", "index", "then-another", "crystal-map", "after-the-end", "continued", "variable"],
)
@pytest.mark.parametrize("newline", ["\n", "\r\n", "\r\r\n"])
def test_the_file_is_not_touched(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, lines: list[str], newline: str):
    monkeypatch.setenv("PET_TEST_FAR", FAR)
    assert_refused(write(tmp_path, *lines, newline=newline))


@pytest.mark.usefixtures("windows")
def test_a_header_that_changes_while_open_is_checked_again(tmp_path: Path):
    path = write(tmp_path, "name of data file := scan.s")
    (tmp_path / "scan.s").write_bytes(b"")
    interfile_header.file_identity(path)
    write(tmp_path, f"name of data file := {FAR}")
    with pytest.raises(UnreadableDataFileError):
        interfile_header.file_identity(path)


@pytest.mark.usefixtures("windows")
def test_a_file_that_stir_takes_for_another_one_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The check of one file would say nothing about the other."""
    plain = Path(write(tmp_path, "name of data file := scan.s"))
    comma = plain.with_name("scan.hs,1")
    comma.write_bytes(plain.read_bytes())
    assert_refused(str(comma), r"scan\.hs for the start of scan\.hs,1")
    plain.unlink()
    assert InterfileHeader.read(str(comma)) is not None  # STIR fails to open it, and the message says why

    accented = comma.rename(tmp_path / "sc\u00e4n.hs")
    monkeypatch.setattr(interfile_header.locale, "getencoding", lambda: "cp1252")
    assert_refused(str(accented), "letters that STIR cannot use")
    monkeypatch.setattr(interfile_header.locale, "getencoding", lambda: "cp65001")  # UTF-8, as STIR gets it
    assert InterfileHeader.read(str(accented)) is not None


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize("encoding", ["cp932", "cp936", "cp950", "cp1254"])
@pytest.mark.parametrize(
    "line",
    [
        b"name of data file := ${\x83}" + FAR.encode(),
        b"${\x83}name of data file := " + FAR.encode(),
        b"${a\x83\\\n}name of data file := " + FAR.encode(),
        b"name\xa0of data file := " + FAR.encode(),  # a blank in some languages
        b"name of data f\xddle := " + FAR.encode(),  # a capital i in Turkish
        b"x := \x83\\\nname of data file := " + FAR.encode(),
    ],
)
def test_letters_of_other_languages_hide_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str, line: bytes
):
    monkeypatch.setattr(interfile_header, "_encoding", lambda: encoding)
    path = write(tmp_path, "name of data file := scan.s")
    Path(path).write_bytes(Path(path).read_bytes().replace(b"!END", line + b"\n!END"))
    if line.startswith(b"x"):  # for STIR all of it is the value of x
        assert need(InterfileHeader.read(path)).values["name of data file"] == "scan.s"
    else:
        assert_refused(path, "may be on another computer|other letters than a to z")


@pytest.mark.usefixtures("windows")
def test_a_variable_that_python_and_stir_may_find_differently_is_refused(tmp_path: Path):
    for name in ("PROCE\u00dfOR_ARCHITECTURE", "W\u0131ND\u0131R"):
        assert_refused(
            write(tmp_path, f"name of data file := ${{{name}}}scan.s"), r"environment variable .* other letters"
        )


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize("start", [";", "%", "old "])
def test_a_line_that_stir_ignores_is_ignored(tmp_path: Path, start: str):
    path = write(tmp_path, f"{start}name of data file := {FAR}", "name of data file := scan.s")
    assert InterfileHeader.read(path) is not None


@pytest.mark.usefixtures("windows")
def test_a_header_with_a_zero_byte_is_refused(tmp_path: Path):
    """What STIR makes of the lines after it depends on how it was built."""
    assert_refused(write(tmp_path, "name of data file := scan.s", "comment := \0x"), "contains a zero byte")
    assert_refused(write(tmp_path, "name of data file := scan.s", "!END OF INTERFILE\\", "\0x"), "contains a zero byte")
    for blank in "\v\f\r":  # with it, this is not the end for STIR
        nearly = END.replace(" :=", f"{blank} :=")
        assert_refused(write(tmp_path, "name of data file := scan.s", nearly, "\0x"), "contains a zero byte")
    assert InterfileHeader.read(write(tmp_path, "name of data file := scan.s", end="\0\0")) is not None  # padding
    path = write(tmp_path, "name of data file := scan.s", END, "\0x")  # data after the header
    assert InterfileHeader.read(path) is not None


ENDS = [
    b"!END OF INTERFILE :=",
    b"end__of ! interfile:= x",
    b"END OF\\\n INTERFILE\r",
    b"END\vOF INTERFILE[2]",
    b"END OF INTERFILE:",
]
NEARLY_ENDS = [
    b"; END OF INTERFILE :=",
    b"END OF INTERFILE\\\n2",
    b"END OF INTERFILE: x",
    b"END OF INTERFILE\v:=",
    b"END OF INTERFILE\r\r\r",
    b"END OF INTERFILE\xa0:=",
    b"END OF INTERF\xddLE :=",
    b"${PET_TEST_END} :=",
]


def write_bytes_after(folder: Path, end: bytes, after: bytes) -> str:
    path = write(folder, "name of data file := scan.s", end="")
    Path(path).write_bytes(Path(path).read_bytes() + end + b"\n" + after)
    return path


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize("end", ENDS)
def test_data_after_the_header_may_look_like_a_variable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: bytes):
    monkeypatch.setenv("PET_TEST_LOOP", "${PET_TEST_LOOP}")
    for data in (b"\x01${\xe9}\x02", b"\0\n${\xe9}", b"${PET_TEST_LOOP}"):
        path = write_bytes_after(tmp_path, end, data)
        assert need(InterfileHeader.read(path)).values["name of data file"] == "scan.s"


@pytest.mark.usefixtures("windows")
@pytest.mark.parametrize("end", NEARLY_ENDS)
def test_a_line_that_may_not_be_the_end_for_stir_ends_no_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: bytes
):
    monkeypatch.setenv("PET_TEST_END", "END OF INTERFILE")
    monkeypatch.setenv("PET_TEST_FAR", FAR)
    assert_refused(write_bytes_after(tmp_path, end, b"name of data file := ${PET_TEST_FAR}\n"))
    assert_refused(write_bytes_after(tmp_path, end, b"x := ${\xe9}\n"), "other letters than a to z")
    assert_refused(write_bytes_after(tmp_path, end, b"\0x"), "contains a zero byte")


@pytest.mark.skipif(sys.platform == "darwin", reason="for C it is the same letter there, also in Turkish")
@pytest.mark.usefixtures("windows")
def test_a_small_i_is_another_letter_in_turkish(tmp_path: Path):
    before = locale.setlocale(locale.LC_CTYPE)
    try:
        for name in ("tr_TR.ISO8859-9", "Turkish_Turkey.1254"):
            with contextlib.suppress(locale.Error):
                locale.setlocale(locale.LC_CTYPE, name)
                break
        else:
            pytest.skip("this computer has no Turkish locale")
        assert_refused(write_bytes_after(tmp_path, b"end of interfile :=", b"\0x"), "contains a zero byte")
        assert InterfileHeader.read(write_bytes_after(tmp_path, b"END OF INTERFILE :=", b"\0x")) is not None
    finally:
        locale.setlocale(locale.LC_CTYPE, before)


@pytest.mark.usefixtures("windows")
def test_a_header_that_changes_after_the_first_check_does_not_reach_stir(tmp_path: Path):
    path = write(tmp_path, f"name of data file := {FAR}")
    module = make_fake_stir(FakeProjData())
    module.ProjData.read_from_file = lambda name: pytest.fail("STIR got it")
    with pytest.raises(UnreadableDataFileError):
        SwigStirGateway(stir_module=module).open(path)


def test_a_header_that_is_too_long_to_check_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    size = 1000
    monkeypatch.setattr(interfile_header, "_MAX_HEADER_BYTES", size)
    comment = "; " + "x" * size
    assert_refused(write(tmp_path, "name of data file := scan.s", comment), r"scan\.hs is longer than 1,000 bytes")
    assert InterfileHeader.read(write(tmp_path, "name of data file := scan.s", END, comment)) is not None
    start = "!INTERFILE :=\n"
    cut_off = start + ";" * (size - len(start) - len("\n!END OF INTERFILE")) + "\n!END OF INTERFILE"
    (tmp_path / "scan.hs").write_bytes(f"{cut_off} is not here\n".encode())
    assert_refused(str(tmp_path / "scan.hs"), "is longer than")


@pytest.mark.usefixtures("windows")
def test_the_window_says_so_in_one_line_and_the_log_says_what_to_do(tmp_path: Path, caplog: pytest.LogCaptureFixture):
    path = write(tmp_path, f"name of data file := {FAR}")
    vm = ViewerViewModel(lambda obj: open_stir_source(obj, gateway=FakeGateway()), log_path="viewer.log")
    with caplog.at_level(logging.ERROR):
        assert not vm.load(path)
    assert vm.load_message is not None
    assert vm.load_message.detail == "The header names a file on another computer."
    assert FAR in caplog.text and "write only the file's name" in caplog.text


@pytest.mark.skipif(sys.platform == "win32", reason="there it is a server")
def test_two_slashes_are_an_ordinary_path_elsewhere(tmp_path: Path):
    (tmp_path / "scan.s").write_bytes(b"")
    gateway, path = FakeGateway(), write(tmp_path, f"name of data file := /{tmp_path}/scan.s")
    open_stir_source(path, gateway=gateway)
    assert gateway.opened == [path]


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows has such paths")
def test_a_header_in_a_network_folder_opens(tmp_path: Path):
    """Through the share that Windows makes of each drive, on this computer."""
    drive, rest = os.path.splitdrive(tmp_path)
    folder = Path(rf"\\localhost\{drive[0]}${rest}")
    if not folder.is_dir():
        pytest.skip("this computer does not share its drives")
    (tmp_path / "scan.s").write_bytes(b"")
    for name in ("scan.s", str(folder / "scan.s"), str(tmp_path / "scan.s")):
        gateway, path = FakeGateway(), str(folder / "scan.hs")
        write(tmp_path, f"name of data file := {name}")
        open_stir_source(path, gateway=gateway)
        assert gateway.opened == [path]
    write(tmp_path, f"name of data file := {folder / 'scan.s'}")
    assert_refused(str(tmp_path / "scan.hs"))
