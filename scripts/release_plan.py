# SPDX-License-Identifier: Apache-2.0
"""What the release workflow (release.yml) should do for a commit, and the CHANGELOG change that cuts a release.

    python scripts/release_plan.py decide [--tag v2026.12.0] [--before OLD_CHANGELOG.md] [--today YYYY-MM-DD]
    python scripts/release_plan.py cut 2026.12.0 [--today YYYY-MM-DD]

``decide`` prints ``action=``, ``version=`` and ``prerelease=`` lines for ``$GITHUB_OUTPUT``. The action is:

* ``release`` for a version tag, or when the newest version in CHANGELOG.md has no tag yet and is not in the
  CHANGELOG before this push (``--before``): the release pull request was just merged;
* ``pr`` when ``## [Unreleased]`` has entries: open or update the release pull request for ``version``;
* ``none`` otherwise.

It warns when the section of a released version is not the one at its tag (see ``changed_releases``).

``cut`` moves the Unreleased entries under ``## [version] - date`` and updates the links at the bottom.

Versions are dates, ``YEAR.MONTH.N``: N counts the releases of that month from 0 (2026.12.0, 2026.12.1, 2027.1.0).
"""

from __future__ import annotations

import argparse
import datetime
import pathlib
import re
import subprocess
import sys
from collections.abc import Iterable

from release_notes import TAG, changelog_section

HEADING = re.compile(r"^## \[(\d[^\]]*)\]", re.MULTILINE)
UNRELEASED_LINK = re.compile(r"^\[Unreleased\]: (?P<repo>https://\S+?)/(?:commits|compare)/\S+$", re.MULTILINE)


def next_version(today: datetime.date, taken: Iterable[str]) -> str:
    """The first free version of this month. A pre-release (2026.12.0rc1) does not use up its number."""
    month = f"{today.year}.{today.month}."
    used = [int(v.removeprefix(month)) for v in taken if re.fullmatch(re.escape(month) + r"\d+", v)]
    return f"{month}{max(used, default=-1) + 1}"


def has_entries(changelog: str) -> bool:
    return re.search(r"^- ", changelog_section(changelog, "Unreleased") or "", re.MULTILINE) is not None


def decide(changelog: str, before: str, tags: Iterable[str], today: datetime.date) -> tuple[str, str]:
    """(action, version) for a commit on main."""
    released = {m.group("version") for t in tags if (m := TAG.match(t))}
    sections = HEADING.findall(changelog)
    if sections and sections[0] not in released:
        if sections[0] not in HEADING.findall(before):
            return "release", sections[0]
        print(
            f"::warning::{sections[0]} is in the CHANGELOG but has no tag yet. If its release run is still going, "
            "wait for it, and then start this workflow by hand to get the next release pull request. If that run "
            "failed, re-run its failed jobs. Starting this workflow by hand before there is a tag releases main as it "
            "is now (CONTRIBUTING.md, Releasing).",
            file=sys.stderr,
        )
        return "none", ""
    if has_entries(changelog):
        return "pr", next_version(today, released | set(sections))
    return "none", ""


def _git(repo: pathlib.Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", check=False)


def changed_releases(repo: pathlib.Path) -> list[str]:
    """The released versions whose section in CHANGELOG.md is not the one at their tag.

    A pull request from before a release that is merged after it causes this: its line was under Unreleased, and git
    puts it, without a conflict, under the released version. Only tags in the history of HEAD count, because a branch
    from before a release does not have that section yet.
    """
    now = (repo / "CHANGELOG.md").read_text(encoding="utf-8")
    tags = _git(repo, "tag", "--list", "--merged", "HEAD")
    tags.check_returncode()
    changed: list[str] = []
    for tag in tags.stdout.split():
        if not (m := TAG.match(tag)):
            continue
        version = m.group("version")
        # empty when the tag has no CHANGELOG.md
        released = changelog_section(_git(repo, "show", f"{tag}:CHANGELOG.md").stdout, version)
        if released is not None and changelog_section(now, version) != released:
            changed.append(version)
    return changed


def cut(changelog: str, version: str, today: datetime.date) -> str:
    """The CHANGELOG with its Unreleased entries moved under ``version``."""
    if not has_entries(changelog):
        raise ValueError("the Unreleased section has no entries")
    if version in HEADING.findall(changelog):
        raise ValueError(f"{version} is already in the CHANGELOG")
    link = UNRELEASED_LINK.search(changelog)
    if link is None:
        raise ValueError("no '[Unreleased]: https://...' link at the bottom of the CHANGELOG")
    repo = link.group("repo")
    links = f"[Unreleased]: {repo}/compare/v{version}...main\n[{version}]: {repo}/releases/tag/v{version}"
    text = changelog[: link.start()] + links + changelog[link.end() :]
    return text.replace("## [Unreleased]\n", f"## [Unreleased]\n\n## [{version}] - {today.isoformat()}\n", 1)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("command", choices=["decide", "cut"])
    p.add_argument("version", nargs="?")
    p.add_argument("--tag", default="", help="the pushed version tag, if any")
    p.add_argument("--before", type=pathlib.Path, help="CHANGELOG.md before the push (default: treat all as new)")
    p.add_argument("--today", type=datetime.date.fromisoformat, default=datetime.datetime.now(datetime.UTC).date())
    p.add_argument("--changelog", type=pathlib.Path, default=pathlib.Path("CHANGELOG.md"))
    a = p.parse_args(argv)
    text = a.changelog.read_text(encoding="utf-8")

    if a.command == "cut":
        if not a.version or not TAG.match(f"v{a.version}"):
            p.error("cut needs a version like 2026.12.0")
        try:
            a.changelog.write_text(cut(text, a.version, a.today), encoding="utf-8")
        except ValueError as e:
            print(f"::error::{e}")
            return 1
        return 0

    if a.tag:
        m = TAG.match(a.tag)
        if not m:
            print(f"::error::tag {a.tag!r} is not a version tag like v2026.12.0", file=sys.stderr)
            return 1
        action, version = "release", m.group("version")
    else:
        before = a.before.read_text(encoding="utf-8") if a.before else ""
        tags = subprocess.run(["git", "tag", "--list"], capture_output=True, text=True, check=True).stdout.split()
        for changed in changed_releases(pathlib.Path()):
            print(
                f"::warning::The CHANGELOG section of {changed} is not the one that was released. Move entries that "
                "were merged after the release to Unreleased (CONTRIBUTING.md, Releasing).",
                file=sys.stderr,
            )
        action, version = decide(text, before, tags, a.today)
        if version and not TAG.match(f"v{version}"):
            print(f"::error::CHANGELOG version {version!r} is not like 2026.12.0", file=sys.stderr)
            return 1
    prerelease = re.search(r"(a|b|rc)\d+$", version) is not None
    print(f"action={action}\nversion={version}\nprerelease={str(prerelease).lower()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
