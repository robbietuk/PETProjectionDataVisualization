# SPDX-License-Identifier: Apache-2.0
"""What tests/conftest.py does for a parallel run (pytest-xdist), in a child pytest with one worker."""

import os
import pathlib
import subprocess
import sys

import pytest

pytest.importorskip("xdist")

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]


def test_a_failure_with_text_that_is_not_unicode_is_reported(tmp_path: pathlib.Path):
    """Without the hook the run ends in an INTERNALERROR that hides the failure, sometimes with exit status 0."""
    (tmp_path / "test_child.py").write_text(
        "def test_child():\n    assert 'a\\udce9' == 'b'\n\n\ndef test_next():\n    pass\n", encoding="utf-8"
    )
    paths = [str(TESTS_DIR), str(TESTS_DIR.parent / "src"), os.environ.get("PYTHONPATH", "")]
    command = [sys.executable, "-m", "pytest", "-n", "1", "--max-worker-restart=0", "-p", "conftest"]
    result = subprocess.run(
        [*command, "-p", "no:cacheprovider", "--rootdir", str(tmp_path), "-c", os.devnull, "test_child.py"],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(paths), "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed, 1 passed" in result.stdout and r"\udce9" in result.stdout, result.stdout
