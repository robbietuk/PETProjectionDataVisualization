# SPDX-License-Identifier: Apache-2.0
"""What tests/conftest.py does for a parallel run (pytest-xdist), in a child pytest with one worker."""

import os
import pathlib
import re
import subprocess
import sys

import pytest

pytest.importorskip("xdist")

TESTS_DIR = pathlib.Path(__file__).resolve().parents[1]
# test.yml and stir.yml fail when the log has this (tests/tooling/test_workflows.py checks that they do)
LOST_TESTS = "^INTERNALERROR|xdist: .*crashed"


def _run(folder: pathlib.Path, *arguments: str) -> "subprocess.CompletedProcess[str]":
    paths = [str(TESTS_DIR), str(TESTS_DIR.parent / "src"), os.environ.get("PYTHONPATH", "")]
    command = [sys.executable, "-m", "pytest", "--max-worker-restart=0", "-p", "conftest", "-p", "no:cacheprovider"]
    return subprocess.run(
        [*command, "--rootdir", str(folder), "-c", os.devnull, *arguments],
        cwd=folder,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(paths), "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )


def test_a_failure_with_text_that_is_not_unicode_is_reported(tmp_path: pathlib.Path):
    """Without the hook the run ends in an INTERNALERROR that hides the failure, sometimes with exit status 0."""
    (tmp_path / "test_child.py").write_text(
        "def test_child():\n    assert 'a\\udce9' == 'b'\n\n\ndef test_next():\n    pass\n", encoding="utf-8"
    )
    result = _run(tmp_path, "-n", "1", "test_child.py")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed, 1 passed" in result.stdout and r"\udce9" in result.stdout, result.stdout
    assert not re.search(LOST_TESTS, result.stdout, re.MULTILINE)


def test_a_process_that_dies_while_importing_the_tests_is_in_the_log(tmp_path: pathlib.Path):
    """The exit status is sometimes 0 then, although no test ran."""
    (tmp_path / "test_child.py").write_text(
        "import os\n\nif os.environ['PYTEST_XDIST_WORKER'] == 'gw1':\n    os._exit(3)\n\n\ndef test_child():\n    pass\n",
        encoding="utf-8",
    )
    result = _run(tmp_path, "-n", "2", "test_child.py")
    assert re.search(LOST_TESTS, result.stdout, re.MULTILINE), result.stdout + result.stderr
