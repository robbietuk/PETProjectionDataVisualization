# SPDX-License-Identifier: Apache-2.0
"""scripts/ci_main_failure.py: what happens when a check fails on main. A stand-in for GitHub answers `gh`."""

import itertools
import json
import re

import pytest

from helpers import load_script, need

script = load_script("ci_main_failure")
BOT = {"login": "github-actions[bot]"}


def _run(number=5, conclusion="failure", attempt=1, name="tests"):
    return {
        "id": number * 10,
        "run_number": number,
        "run_attempt": attempt,
        "workflow_id": 7,
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "head_sha": "abc",
        "html_url": f"https://github.com/me/repo/actions/runs/{number * 10}",
    }


class GitHub:
    def __init__(self, *runs, second="failure"):
        self.runs = {r["id"]: r for r in runs}
        self.second = second  # how the second attempt ends; None: never
        self.issues, self.comments, self.agents, self.again = [], {}, [], []
        self.message = "FAILED tests/a.py::test_b - `x` @someone ghp_" + "a" * 30

    def __call__(self, *args):
        if args[0] == "api":
            return json.dumps(self._api(args[-1].removeprefix("repos/{owner}/{repo}/"), "POST" in args))
        given = dict(itertools.pairwise(args))
        if args[:2] == ("issue", "create"):
            number = 100 + len(self.issues)
            issue = {"number": number, "title": given["--title"], "body": given["--body"], "user": BOT}
            self.issues.append({**issue, "label": given["--label"], "open": True})
            self.comments[number] = []
            return f"https://github.com/me/repo/issues/{number}\n"
        if args[:2] == ("issue", "comment"):
            self.comments[int(args[2])].append({"body": given["--body"], "user": BOT})
        elif args[:2] == ("issue", "close"):
            next(i for i in self.issues if i["number"] == int(args[2]))["open"] = False
        elif args[:2] == ("workflow", "run"):
            assert args[2:5] == ("agent-implement.yml", "--ref", "main")
            self.agents.append(next(a for a in args if a.startswith("issue=")))
        else:
            assert args[:2] == ("label", "create")
        return ""

    def _api(self, path, post):
        if post:
            run_id = int(need(re.fullmatch(r"actions/runs/(\d+)/rerun-failed-jobs", path))[1])
            self.again.append(run_id)
            if self.second:
                self.runs[run_id] = {**self.runs[run_id], "run_attempt": 2, "conclusion": self.second}
            return {}
        if path.startswith("actions/workflows/7/runs?branch=main&event=push"):
            return {"workflow_runs": list(self.runs.values())}
        if "/jobs?" in path:
            steps = [{"name": "pytest", "conclusion": "failure"}]
            job = {"id": 1, "name": "ubuntu", "conclusion": "failure", "html_url": "https://job", "steps": steps}
            return {"jobs": [job, {**job, "name": "windows", "conclusion": "success"}]}
        if path.startswith("check-runs/"):
            return [{"message": self.message}, {"message": "the end of the log"}, {"message": None}]
        if found := re.match(r"issues/(\d+)/comments", path):
            return self.comments[int(found[1])]
        if found := re.match(r"issues\?state=open&labels=([\w-]+)&", path):
            return [
                {**i, "comments": len(self.comments[i["number"]])}
                for i in self.issues
                if i["open"] and i["label"] == found[1]
            ]
        return self.runs[int(path.removeprefix("actions/runs/"))]

    def ended(self, run_id):
        assert script.main(str(run_id), self, lambda _seconds: None) == 0


def test_a_check_that_fails_twice_opens_an_issue_and_starts_one_agent():
    gh = GitHub(_run())
    gh.ended(50)
    assert gh.again == [50]
    (issue,) = gh.issues
    assert (issue["title"], issue["label"]) == ("CI fails on main: tests", "main-ci")
    assert "[ubuntu](https://job)" in issue["body"]
    assert "windows" not in issue["body"]
    assert "tests/a.py::test_b" in issue["body"]
    assert gh.agents == ["issue=100"]
    # the end of the second attempt starts the script again
    gh.ended(50)
    assert (len(gh.issues), gh.comments[100], gh.agents, gh.again) == (1, [], ["issue=100"], [50])


def test_the_log_cannot_leave_its_code_block_mention_anyone_or_show_a_token():
    gh = GitHub(_run())
    gh.ended(50)
    body = gh.issues[0]["body"]
    assert body.count("```") == 2
    assert "@someone" not in body
    assert "ghp_" not in body


def test_a_later_failure_comments_and_starts_no_second_agent_and_a_pass_closes():
    gh = GitHub(_run())
    gh.ended(50)
    gh.runs[60] = _run(6)
    gh.ended(60)
    assert len(gh.issues) == len(gh.comments[100]) == len(gh.agents) == 1
    gh.runs[70] = _run(7, "success")
    gh.ended(70)
    assert not gh.issues[0]["open"]


def test_a_check_that_passes_the_second_time_is_only_noted():
    gh = GitHub(_run(), second="success")
    gh.ended(50)
    (issue,) = gh.issues
    assert issue["label"] == "main-ci-flaky"
    assert not gh.agents
    gh.runs[60] = _run(6)
    gh.ended(60)
    assert (len(gh.issues), len(gh.comments[100]), gh.agents) == (1, 1, [])


@pytest.mark.parametrize("other", ["success", "failure"])
def test_the_end_of_an_older_run_does_not_count(other):
    gh = GitHub(_run(5, "failure" if other == "success" else "success"), _run(6, other, attempt=2))
    gh.ended(50)
    assert len(gh.issues) == (other == "failure")
    assert not gh.again


def test_a_pass_that_is_older_than_the_failure_closes_nothing():
    gh = GitHub(_run(6))
    gh.ended(60)
    del gh.runs[60]
    gh.runs[50] = _run(5, "success")
    gh.ended(50)
    assert gh.issues[0]["open"]


def test_nothing_is_reported_when_a_newer_run_ends_during_the_second_attempt():
    gh = GitHub(_run())
    script.main("50", gh, lambda _seconds: gh.runs.update({60: _run(6, "success")}))
    assert not gh.issues


def test_a_failed_release_is_reported_but_not_run_again():
    gh = GitHub(_run(name="release"))
    gh.ended(50)
    assert not gh.again
    assert gh.agents == ["issue=100"]


def test_the_first_result_counts_when_the_second_attempt_does_not_end():
    gh = GitHub(_run(), second=None)
    gh.ended(50)
    assert gh.agents == ["issue=100"]


def test_a_cancelled_run_is_ignored():
    gh = GitHub(_run(conclusion="cancelled"))
    gh.ended(50)
    assert not gh.issues


def test_an_issue_of_someone_else_is_not_used():
    gh = GitHub(_run())
    gh.issues.append(
        {
            "number": 1,
            "title": "CI fails on main: tests",
            "body": "",
            "user": {"login": "x"},
            "label": "main-ci",
            "open": True,
        }
    )
    gh.comments[1] = []
    gh.ended(50)
    assert [i["number"] for i in gh.issues] == [1, 101]
