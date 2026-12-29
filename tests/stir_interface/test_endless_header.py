# SPDX-License-Identifier: Apache-2.0
"""STIR never finishes reading a header that ends in a backslash without a newline after it (#279)."""

from pathlib import Path

import pytest

from fakes import FakeGateway
from pet_projection_data_visualization.model import HeaderMismatchError
from pet_projection_data_visualization.stir_interface import open_stir_source

START = "!INTERFILE :=\nname of data file := a.s"


def write(folder: Path, text: str) -> str:
    path = folder / "a.hs"
    path.write_bytes(text.encode())
    return str(path)


@pytest.mark.parametrize("end", ["\\", "\\\r", "\\\\", "\n\\", "\\\nb\\", "\n!END OF INTERFILE := \\"])
def test_a_header_that_never_ends_is_refused(tmp_path: Path, end: str):
    gateway = FakeGateway()
    with pytest.raises(HeaderMismatchError, match=r"a\.hs ends in a backslash"):
        open_stir_source(write(tmp_path, START + end), gateway=gateway)
    assert gateway.opened == []  # STIR must not see it


@pytest.mark.parametrize(
    "end",
    ["", "\n", "\\\n", "\\\\\n", "\n!END OF INTERFILE :=\n\\", "\n!end of interfile:=\nx\\", "\nEND OF INTERFILE:\n\\"],
)
def test_a_header_that_stir_can_finish_is_left_to_it(tmp_path: Path, end: str):
    path = write(tmp_path, START + end)
    gateway = FakeGateway()
    open_stir_source(path, gateway=gateway)
    assert gateway.opened == [path]
