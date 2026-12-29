# SPDX-License-Identifier: Apache-2.0
""".pre-commit-config.yaml: the hooks are pinned to commits."""

import pathlib
import re

CONFIG = pathlib.Path(__file__).resolve().parents[2] / ".pre-commit-config.yaml"


def test_every_hook_is_pinned_to_a_commit_with_its_version_in_a_comment():
    """Issue #466: a tag can be moved. The form is that of ``pre-commit autoupdate --freeze``."""
    text = CONFIG.read_text(encoding="utf-8")
    revs = re.findall(r"^ +rev:.*$", text, re.MULTILINE)
    assert len(revs) == len(re.findall(r"^- repo:", text, re.MULTILINE)) > 0
    for rev in revs:
        assert re.fullmatch(r" +rev: [0-9a-f]{40}  # frozen: v?\d+(\.\d+)*", rev), rev
