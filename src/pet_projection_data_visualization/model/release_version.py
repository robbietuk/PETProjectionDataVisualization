# SPDX-License-Identifier: Apache-2.0
"""Compares version numbers, which are dates: ``YEAR.MONTH.N``."""

from __future__ import annotations

import re

_RELEASE = re.compile(r"v?(\d{4}\.\d{1,2}\.\d{1,4})", re.ASCII)
_ANY = re.compile(r"(\d{4})\.(\d{1,2})\.(\d{1,4})(.*)", re.ASCII | re.DOTALL)


def released_version(tag: str) -> str | None:
    """The version of a release's tag, such as "2026.12.0" for "v2026.12.0". None for a pre-release or other text."""
    match = _RELEASE.fullmatch(tag)
    return match[1] if match else None


def is_newer(released: str, own: str) -> bool | None:
    """Whether the released version is newer than ``own``, which may be a development version: "2026.12.1.dev5" comes
    before "2026.12.1". None if one of them is no version of this kind, such as "0.0.0+unknown"."""
    there, here = _ANY.fullmatch(released), _ANY.fullmatch(own)
    if there is None or here is None:
        return None
    # "+..." only names the build; anything else after the numbers (dev, rc) comes before the release itself
    return _order(there) > _order(here)


def _order(version: re.Match[str]) -> tuple[int, int, int, bool]:
    year, month, count, rest = version.groups()
    return int(year), int(month), int(count), not rest or rest.startswith("+")
