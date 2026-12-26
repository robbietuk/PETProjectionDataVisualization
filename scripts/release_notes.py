# SPDX-License-Identifier: Apache-2.0
"""Release checks and notes, used by release.yml and build.yml.

    python scripts/release_notes.py v2026.12.0 [--dist dist] [--out notes.md]

Fails (exit 1) unless:
* the tag is ``vYEAR.MONTH.N`` (optionally with ``aN``/``bN``/``rcN``), with no leading zeros;
* every built file in ``--dist`` carries exactly that version;
* CHANGELOG.md has a ``## [YEAR.MONTH.N]`` section, whose body is written to ``--out`` as the release notes.
  For a pre-release tag (``v2026.12.0rc1``) a ``## [2026.12.0rc1]`` section is used if present, otherwise
  ``## [Unreleased]`` (a release candidate is cut before the changelog is renamed).
"""

from __future__ import annotations

import argparse
import pathlib
import re
import sys

TAG = re.compile(r"^v(?P<version>20[0-9][0-9]\.([1-9]|1[0-2])\.(0|[1-9][0-9]*)(?P<pre>(a|b|rc)(0|[1-9][0-9]*))?)$")


def changelog_section(text: str, version: str) -> str | None:
    """Body of the ``## [version]`` section (up to the next ``## `` heading), or None."""
    m = re.search(
        rf"^## \[{re.escape(version)}\][^\n]*\n(.*?)(?=^## |^\[[^\]]+\]: |\Z)", text, re.MULTILINE | re.DOTALL
    )
    return m.group(1).strip() if m else None


def dist_versions(dist: pathlib.Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for f in sorted(dist.iterdir()):
        if f.name.endswith(".whl"):
            out[f.name] = f.name.split("-")[1]
        elif f.name.endswith(".tar.gz"):
            out[f.name] = f.name[: -len(".tar.gz")].rsplit("-", 1)[1]
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("tag")
    p.add_argument("--dist", type=pathlib.Path)
    p.add_argument("--changelog", type=pathlib.Path, default=pathlib.Path("CHANGELOG.md"))
    p.add_argument("--out", type=pathlib.Path)
    a = p.parse_args(argv)

    m = TAG.match(a.tag)
    if not m:
        print(f"::error::tag {a.tag!r} is not a version tag like v2026.12.0")
        return 1
    version = m.group("version")
    ok = True
    if a.dist is not None:
        found = dist_versions(a.dist)
        if not found:
            print(f"::error::no wheel or sdist in {a.dist}")
            ok = False
        for name, v in found.items():
            if v != version:
                print(f"::error::{name} has version {v}, but the tag says {version}")
                ok = False
    text = a.changelog.read_text(encoding="utf-8")
    notes = changelog_section(text, version)
    if not notes and m.group("pre"):  # pre-release: fall back to the Unreleased section
        notes = changelog_section(text, "Unreleased")
    if not notes:
        print(f"::error::{a.changelog} has no '## [{version}]' section (rename [Unreleased] before tagging)")
        ok = False
    elif a.out is not None:
        a.out.write_text(notes + "\n", encoding="utf-8")
    if ok:
        print(f"release {version}: checks passed")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
