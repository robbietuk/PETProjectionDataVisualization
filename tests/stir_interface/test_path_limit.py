# SPDX-License-Identifier: Apache-2.0
"""STIR writes beyond a buffer for a data file path of 1,000 bytes or more, and a few bytes more end the program."""

import os
import sys
from pathlib import Path

import pytest

from fakes import FakeGateway
from pet_projection_data_visualization.model import HeaderMismatchError, PathTooLongError
from pet_projection_data_visualization.stir_interface import open_stir_source
from pet_projection_data_visualization.stir_interface.interfile_header import MAX_PATH_BYTES, InterfileHeader

REST = "!number format := float\n!number of bytes per pixel := 4\nimagedata byte order := LITTLEENDIAN\n"


def write(folder: Path, *lines: str, end: str = "!END OF INTERFILE :=\n") -> str:
    path = folder / "scan.hs"
    path.write_text("\n".join(["!INTERFILE :=", REST, *lines, end]), "utf-8")
    return str(path)


def name_for(folder: Path, size: int, letter: str = "x") -> str:
    """A data file name that makes a path of ``size`` bytes with ``folder``."""
    room = size - len(os.fsencode(folder)) - 1
    width = len(letter.encode())
    return letter * (room // width) + "x" * (room % width)


def assert_refused(path: str) -> None:
    gateway = FakeGateway()
    with pytest.raises(PathTooLongError):
        open_stir_source(path, gateway=gateway)
    assert gateway.opened == []  # STIR must not see it


@pytest.mark.parametrize(
    "letter",
    [
        "x",
        pytest.param(  # STIR counts bytes, not letters
            "\u6771", marks=pytest.mark.skipif(sys.platform == "win32", reason="Windows does not read it as UTF-8")
        ),
    ],
)
def test_the_limit_is_exact(tmp_path: Path, letter: str):
    fits, too_long = (name_for(tmp_path, MAX_PATH_BYTES + more, letter) for more in (0, 1))
    longest = InterfileHeader.read(write(tmp_path, f"name of data file := {fits}"))
    assert longest is not None
    longest.refuse_too_long_path()
    assert_refused(write(tmp_path, f"name of data file := {too_long}"))


def test_an_ordinary_file_opens(tmp_path: Path):
    gateway, path = FakeGateway(), write(tmp_path, "name of data file := scan.s")
    open_stir_source(path, gateway=gateway)
    assert gateway.opened == [path]


@pytest.mark.skipif(sys.platform != "linux", reason="other systems do not have such long paths")
def test_a_long_folder_is_refused(tmp_path: Path):
    folder = tmp_path.joinpath(*["d" * 200] * 5)
    folder.mkdir(parents=True)
    assert_refused(write(folder, "name of data file := scan.s"))
    assert_refused(write(folder, "name of data file := /scan.s"))  # STIR copies the folder by itself, too


@pytest.mark.skipif(sys.platform == "win32", reason="the path has repeated slashes")
def test_the_path_is_measured_as_stir_gets_it(tmp_path: Path):
    """``Path`` would leave out the repeated slashes."""
    write(tmp_path, "name of data file := scan.s")
    assert_refused(f"{tmp_path}{'/' * MAX_PATH_BYTES}scan.hs")


def test_an_absolute_name_does_not_count_the_folder(tmp_path: Path):
    root = tmp_path.anchor
    fits = root + "x" * (MAX_PATH_BYTES - len(root))
    found = InterfileHeader.read(write(tmp_path, f"name of data file := {fits}"))
    assert found is not None
    found.refuse_too_long_path()
    assert_refused(write(tmp_path, f"name of data file := {fits}x"))


LONG = "x" * 2000


@pytest.mark.parametrize(
    "lines",
    [
        [f"!Name_of  data file:={LONG}"],
        [f"name of data file[1] := {LONG}"],  # STIR ignores an index that the keyword does not have
        [f"name of data file := {LONG[:1000]}\\", LONG[:1000]],
        [f"name of data file := {LONG}", "end of interfile[1] :=", "name of data file := scan.s"],
    ],
    ids=["spelling", "index", "continued", "then-a-short-one"],
)
def test_a_long_name_is_found_however_it_is_written(tmp_path: Path, lines: list[str]):
    assert_refused(write(tmp_path, *lines))


def test_a_long_name_in_an_unfinished_last_line_is_found(tmp_path: Path):
    assert_refused(write(tmp_path, end=f"name of data file := {LONG}\\"))


def test_a_long_name_from_an_environment_variable_is_found(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LONG_NAME", LONG)
    assert_refused(write(tmp_path, "name of data file := ${LONG_NAME}"))


@pytest.mark.parametrize(
    "line",
    [
        f"name of $${{UNSET}}{{UNSET}}data file := {LONG}",
        "name of data file := $${UNSET}{LONG_NAME}",
        "name of data file := ${OUTER}",
        pytest.param(
            "name of data file := ${LONG_NAME\0}",
            marks=pytest.mark.skipif(sys.platform == "win32", reason="every zero byte is refused there"),
        ),
    ],
    ids=["keyword", "made-by-another", "inside-another", "zero-byte"],
)
def test_variables_are_replaced_until_none_is_left(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, line: str):
    """As in STIR; a name that is only long after that must not get through."""
    monkeypatch.delenv("UNSET", raising=False)
    monkeypatch.setenv("LONG_NAME", LONG)
    monkeypatch.setenv("OUTER", "${LONG_NAME}")
    assert_refused(write(tmp_path, line))


def test_a_variable_that_contains_itself_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ITSELF", "x${ITSELF}")
    gateway = FakeGateway()
    with pytest.raises(HeaderMismatchError, match="never ends"):  # STIR would hang
        open_stir_source(write(tmp_path, "name of data file := ${ITSELF}"), gateway=gateway)
    assert gateway.opened == []


def test_the_message_says_what_to_do_without_repeating_the_name(tmp_path: Path):
    with pytest.raises(PathTooLongError, match=r"scan\.hs.* bytes.* 999.*shorter") as caught:
        open_stir_source(write(tmp_path, f"name of data file := {LONG}"), gateway=FakeGateway())
    assert LONG not in str(caught.value)
