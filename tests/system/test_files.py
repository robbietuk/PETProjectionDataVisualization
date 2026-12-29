# SPDX-License-Identifier: Apache-2.0
"""Writing a file for the user."""

import sys

import pytest

pytest.importorskip("PySide6")

from pet_projection_data_visualization.system.files import write_file


@pytest.mark.skipif(sys.platform == "win32", reason="needs a limit on the size of a file")
def test_a_file_that_is_written_in_part_only_does_not_replace_the_old_one(tmp_path):
    import resource

    old = tmp_path / "slice.png"
    old.write_bytes(b"old")
    soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (20_000, hard))
    try:  # so much is written without a buffer: the first call writes 20,000 bytes and reports no error
        with pytest.raises(OSError, match=r"\w"):
            write_file(str(old), b"x" * 100_000)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, (soft, hard))
    assert old.read_bytes() == b"old" and list(tmp_path.iterdir()) == [old]
    write_file(str(old), b"x" * 100_000)
    assert old.read_bytes() == b"x" * 100_000
