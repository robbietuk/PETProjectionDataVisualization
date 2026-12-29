# SPDX-License-Identifier: Apache-2.0
"""Which of two versions is newer."""

import pytest

from pet_projection_data_visualization.model.release_version import is_newer, released_version


@pytest.mark.parametrize(
    ("released", "own", "newer"),
    [
        ("2026.12.1", "2026.12.0", True),
        ("2027.1.0", "2026.12.3", True),
        ("2026.12.10", "2026.12.9", True),
        ("2026.12.0", "2026.12.0", False),
        ("2026.12.0", "2027.1.0", False),
        ("2026.12.1", "2026.12.1.dev5+gabc", True),
        ("2026.12.0", "2026.12.1.dev5", False),
        ("2026.12.1", "2026.12.1rc1", True),
        ("2026.12.1", "2026.12.1+local", False),
        ("2026.12.1", "0.0.0+unknown", None),
        ("2026.12.1", "0.0.1.dev5", None),
    ],
)
def test_newer(released: str, own: str, newer: bool | None):
    assert is_newer(released, own) is newer


@pytest.mark.parametrize(
    ("tag", "version"),
    [
        ("v2026.12.0", "2026.12.0"),
        ("2026.12.0", "2026.12.0"),
        ("v2026.12.0rc1", None),
        ("v2026.12.0/../../x", None),
        ("v2026.12.0\n", None),
        ("", None),
    ],
)
def test_only_plain_release_tags_count(tag: str, version: str | None):
    assert released_version(tag) == version
