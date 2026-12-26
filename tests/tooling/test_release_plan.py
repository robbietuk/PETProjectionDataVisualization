# SPDX-License-Identifier: Apache-2.0
"""scripts/release_plan.py: date-based version numbers, what a push to main releases, and the CHANGELOG cut."""

import datetime
import pathlib
import subprocess

import pytest
import release_notes
import release_plan as plan

ROOT = pathlib.Path(__file__).resolve().parents[2]

DAY = datetime.date(2026, 12, 26)
EMPTY = """# Changelog

## [Unreleased]

## [2026.11.0] - 2026-11-10

### Added

- first

[Unreleased]: https://example.com/me/repo/compare/v2026.11.0...main
[2026.11.0]: https://example.com/me/repo/releases/tag/v2026.11.0
"""
PENDING = EMPTY.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Fixed\n\n- a bug\n")
TAGS = ["v2026.11.0", "other"]


@pytest.mark.parametrize(
    ("today", "taken", "expected"),
    [
        ("2026-12-26", [], "2026.12.0"),
        ("2026-12-26", ["2026.11.4", "2025.12.3"], "2026.12.0"),
        ("2026-12-26", ["2026.12.0", "2026.12.9", "2026.12.10"], "2026.12.11"),
        ("2026-12-26", ["2026.12.0rc1"], "2026.12.0"),  # a pre-release leaves its number free
        ("2027-01-01", ["2026.12.0"], "2027.1.0"),
        ("2027-01-01", ["2027.11.5"], "2027.1.0"),
    ],
)
def test_next_version(today, taken, expected):
    version = plan.next_version(datetime.date.fromisoformat(today), taken)
    assert version == expected
    assert release_notes.TAG.match(f"v{version}")


def test_unreleased_entries_ask_for_a_release_pull_request():
    assert plan.decide(PENDING, EMPTY, TAGS, DAY) == ("pr", "2026.12.0")


def test_no_entries_means_no_release():
    assert plan.decide(EMPTY, EMPTY, TAGS, DAY) == ("none", "")
    headings_only = EMPTY.replace("## [Unreleased]\n", "## [Unreleased]\n\n### Added\n")
    assert plan.decide(headings_only, EMPTY, TAGS, DAY) == ("none", "")


def test_merging_the_release_pull_request_releases_its_version():
    merged = plan.cut(PENDING, "2026.12.0", DAY)
    assert plan.decide(merged, PENDING, TAGS, DAY) == ("release", "2026.12.0")
    assert plan.decide(merged, merged, [*TAGS, "v2026.12.0"], DAY) == ("none", "")


def test_a_later_push_does_not_release_an_unfinished_version(capsys):
    merged = plan.cut(PENDING, "2026.12.0", DAY)
    assert plan.decide(merged, merged, TAGS, DAY) == ("none", "")
    assert "2026.12.0 is in the CHANGELOG but was not released" in capsys.readouterr().err
    assert plan.decide(merged, "", TAGS, DAY) == ("release", "2026.12.0")  # started by hand


def test_cut_moves_the_entries_and_updates_the_links():
    text = plan.cut(PENDING, "2026.12.0", DAY)
    assert "## [Unreleased]\n\n## [2026.12.0] - 2026-12-26\n\n### Fixed\n\n- a bug\n" in text
    assert release_notes.changelog_section(text, "2026.12.0") == "### Fixed\n\n- a bug"
    assert text.endswith("""
[Unreleased]: https://example.com/me/repo/compare/v2026.12.0...main
[2026.12.0]: https://example.com/me/repo/releases/tag/v2026.12.0
[2026.11.0]: https://example.com/me/repo/releases/tag/v2026.11.0
""")


@pytest.mark.parametrize(
    ("text", "version", "why"),
    [
        (EMPTY, "2026.12.0", "no entries"),
        (PENDING, "2026.11.0", "already in"),
        (PENDING.split("[Unreleased]: ")[0], "2026.12.0", "link at the bottom"),
    ],
)
def test_cut_refuses_what_it_cannot_do(text, version, why):
    with pytest.raises(ValueError, match=why):
        plan.cut(text, version, DAY)


def _git(cwd, *args):
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, check=True, capture_output=True
    )


def test_command_line_from_pull_request_to_release(tmp_path, monkeypatch, capsys):
    """The real CHANGELOG goes through both steps, in a repository with its own tags."""
    log = tmp_path / "CHANGELOG.md"
    log.write_text((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"), encoding="utf-8")
    before = tmp_path / "before.md"
    before.write_text(log.read_text(encoding="utf-8"), encoding="utf-8")
    _git(tmp_path, "init", "-q")
    monkeypatch.chdir(tmp_path)
    if not plan.has_entries(log.read_text(encoding="utf-8")):
        pytest.skip("just released: nothing is unreleased")
    for section in plan.HEADING.findall(log.read_text(encoding="utf-8")):
        _git(tmp_path, "commit", "-q", "--allow-empty", "-m", section)
        _git(tmp_path, "tag", f"v{section}")
    day = ["--today", "2099-03-04"]
    with pytest.raises(SystemExit):
        plan.main(["cut", "1.0.0", *day])
    assert plan.main(["decide", "--before", str(before), *day]) == 0
    assert capsys.readouterr().out == "action=pr\nversion=2099.3.0\nprerelease=false\n"
    assert plan.main(["cut", "2099.3.0", *day]) == 0
    assert plan.main(["decide", "--before", str(before), *day]) == 0
    assert capsys.readouterr().out == "action=release\nversion=2099.3.0\nprerelease=false\n"
    assert release_notes.main(["v2099.3.0"]) == 0


def test_a_pushed_tag_is_released_as_it_is(capsys):
    args = ["decide", "--changelog", str(ROOT / "CHANGELOG.md"), "--tag"]
    assert plan.main([*args, "v2026.12.0rc1"]) == 0
    assert capsys.readouterr().out == "action=release\nversion=2026.12.0rc1\nprerelease=true\n"
    assert plan.main([*args, "v2026.12"]) == 1
