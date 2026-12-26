# SPDX-License-Identifier: Apache-2.0
"""Runs the scripts of ``agent-pr.yml`` that start and publish the review against a stand-in for GitHub.

GitHub runs a `workflow_run` trigger only from `main`, so a mistake here would otherwise show up after the merge.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "agent-pr.yml"
NODE = shutil.which("node")
pytestmark = [
    pytest.mark.skipif(NODE is None, reason="needs node"),
    pytest.mark.skipif(not WORKFLOW.exists(), reason="no .github folder (for example an sdist)"),
]

# Runs one script with the fake API; `scene.runs` is what the list of runs shows at each look, the last one for good.
HARNESS = """
const { script, scene } = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const log = { outputs: {}, statuses: [], comments: 0, labels: [], messages: [], looks: 0 };
const pr = { number: 7, state: 'open', draft: false, labels: [], user: { login: 'someone' }, base: { ref: 'main' },
             head: { sha: 'HEAD', ref: 'agent/x', repo: { full_name: 'o/r' } }, ...scene.pr };
const lists = {
  runs: () => scene.runs[Math.min(log.looks++, scene.runs.length - 1)],
  statuses: () => scene.statuses ?? [], checks: () => scene.checks ?? [], none: () => [],
};
const github = {
  paginate: async (list) => lists[list](),
  rest: {
    actions: { listWorkflowRunsForRepo: 'runs' },
    checks: { listForRef: 'checks' },
    repos: { listCommitStatusesForRef: 'statuses',
             createCommitStatus: async (s) => log.statuses.push([s.state, s.description, Boolean(s.target_url)]) },
    pulls: { list: async () => ({ data: [pr] }), get: async () => ({ data: pr }), listFiles: 'none',
             createReviewComment: async () => { throw Object.assign(new Error('refused'), { status: scene.refusal }); } },
    issues: { listComments: 'none', createComment: async () => log.comments++, removeLabel: async () => {},
              addLabels: async (l) => log.labels.push(...l.labels) },
  },
};
const core = { info() {}, warning: (m) => log.messages.push(m), setFailed: (m) => log.messages.push(m),
               setOutput: (k, v) => { log.outputs[k] = v; } };
const context = { repo: { owner: 'o', repo: 'r' }, eventName: scene.event, payload: scene.payload ?? {},
                  serverUrl: 'https://github.com', runId: 1 };
const Async = Object.getPrototypeOf(async () => {}).constructor;
new Async('github', 'context', 'core', 'process', 'setTimeout', script)(
  github, context, core, { env: scene.env ?? {} }, (f) => f()).then(() => console.log(JSON.stringify(log)));
"""

EARLY, ENDED, LATER = "2026-01-01T10:00:00Z", "2026-01-01T10:05:00Z", "2026-01-01T10:06:00Z"
WAITING = "Waiting for CI, then the review agent"
REQUESTED = "Review requested, waiting for CI"


def _run(step: str, **scene):
    text = WORKFLOW.read_text(encoding="utf-8").split(f"- name: {step}\n", 1)[1].split("script: |\n", 1)[1]
    lines = []
    for line in text.splitlines():
        if line.strip() and not line.startswith(" " * 12):
            break
        lines.append(line)
    data = json.dumps({"script": textwrap.dedent("\n".join(lines)), "scene": scene})
    assert NODE is not None
    result = subprocess.run(
        [NODE, "-e", HARNESS], input=data, capture_output=True, text=True, encoding="utf-8", timeout=60, check=False
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _ci(name="tests", status="completed", event="pull_request", number=1, **more):
    return {"id": number, "run_attempt": 1, "name": name, "status": status, "event": event, **more}


DONE, RUNNING = _ci(), _ci("build", "in_progress", number=2)


def _start(event, *runs, action="synchronize", body="/review", head="HEAD", actor="someone", ended=1, **scene):
    payload = {
        "pull_request": {"action": action, "pull_request": {"number": 7}},
        "workflow_run": {
            "workflow_run": {
                "id": ended,
                "run_attempt": 1,
                "head_branch": "agent/x",
                "head_sha": head,
                "actor": {"login": actor},
                "updated_at": ENDED,
            }
        },
        "issue_comment": {"issue": {"number": 7}, "comment": {"body": body}},
        "workflow_dispatch": {},
    }[event]
    env = {"INPUT_PR": "7", "INPUT_MODE": "review", "INPUT_NOTES": ""}
    return _run("Resolve the pull request", event=event, payload=payload, runs=list(runs), env=env, **scene)


def _mode(log):
    return log["outputs"].get("mode")


@pytest.mark.parametrize("runs", [[], [DONE, RUNNING]], ids=["no runs yet", "CI running"])
def test_a_push_only_marks_the_review_as_waiting(runs):
    log = _start("pull_request", runs)
    assert _mode(log) is None
    assert log["statuses"] == [["pending", WAITING, False]]


def test_a_push_event_that_arrives_after_ci_leaves_the_status_alone():
    log = _start("pull_request", [DONE])
    assert _mode(log) is None and log["statuses"] == []


@pytest.mark.parametrize(("runs", "mode"), [([DONE], "review"), ([], "review"), ([DONE, RUNNING], None)])
def test_a_draft_made_ready_is_reviewed_unless_ci_still_runs(runs, mode):
    assert _mode(_start("pull_request", runs, action="ready_for_review")) == mode


def test_the_last_workflow_to_end_starts_the_review():
    log = _start("workflow_run", [DONE, _ci("build", number=2)])
    assert _mode(log) == "review" and log["outputs"]["head_sha"] == "HEAD"
    assert log["statuses"] == [["pending", "Reviewing", True]]


def test_an_earlier_workflow_does_not():
    log = _start("workflow_run", [DONE, RUNNING])
    assert _mode(log) is None and log["statuses"] == []
    assert log["looks"] == 3


def test_workflows_that_end_together_do_not_all_leave():
    pending = [_ci(n, "in_progress", number=i) for i, n in enumerate(("tests", "build", "app"), 1)]
    done = [{**r, "status": "completed"} for r in pending]
    assert _mode(_start("workflow_run", pending, pending, done)) == "review"


def test_the_list_may_lag_behind_the_run_that_ended_but_not_behind_a_re_run():
    assert _mode(_start("workflow_run", [_ci(status="in_progress")])) == "review"
    assert _mode(_start("workflow_run", [_ci(status="in_progress", run_attempt=2)])) is None


@pytest.mark.parametrize("other", [_ci("app", "queued", "workflow_dispatch", 9), _ci("claude", "queued", number=9)])
def test_runs_that_would_not_start_the_review_later_are_not_waited_for(other):
    assert _mode(_start("workflow_run", [DONE, other])) == "review"


@pytest.mark.parametrize("scene", [{"head": "OLD"}, {"pr": {"draft": True}}, {"actor": "dependabot[bot]"}])
def test_the_end_of_ci_starts_nothing_on(scene):
    log = _start("workflow_run", [DONE], **scene)
    assert _mode(log) is None and log["statuses"] == []


def _status(description, created_at, state="pending", url: str | None = "https://run"):
    return {
        "context": "agent/review",
        "state": state,
        "description": description,
        "created_at": created_at,
        "target_url": url,
    }


@pytest.mark.parametrize(
    ("status", "mode"),
    [
        (_status(REQUESTED, EARLY), None),  # `/review` waits for CI in its own job
        (_status("Reviewing", LATER), None),  # it, or a workflow that ended together with this one, went ahead
        (_status("Reviewing", EARLY), "review"),  # CI ran again during the review
        (_status(WAITING, EARLY, url=None), "review"),  # set by the push
        (_status(WAITING, LATER), "review"),  # a job of the workflow before this one, which the merge has stopped
    ],
)
def test_the_end_of_ci_does_not_cancel_a_review_that_covers_it(status, mode):
    assert _mode(_start("workflow_run", [DONE], statuses=[status])) == mode


@pytest.mark.parametrize(
    ("state", "began", "mode"), [("success", LATER, None), ("failure", EARLY, "review"), ("error", LATER, "review")]
)
def test_a_finished_review_covers_the_runs_that_ended_before_it_began(state, began, mode):
    """With busy runners this job can start after the review that another workflow's end started is over."""
    statuses = [_status("Verdict", LATER, state), _status("Reviewing", began)]
    assert _mode(_start("workflow_run", [DONE], statuses=statuses)) == mode


def test_a_late_push_event_keeps_the_link_of_a_waiting_review():
    assert _start("pull_request", [RUNNING], statuses=[_status(REQUESTED, EARLY)])["statuses"] == []


def test_commands_go_ahead_at_once():
    review = _start("issue_comment", [RUNNING], body="/review look at the cache")
    assert (_mode(review), review["outputs"]["notes"]) == ("review", "look at the cache")
    assert review["statuses"] == [["pending", REQUESTED, True]]
    fix = _start("issue_comment", [RUNNING], body="/fix")
    assert _mode(fix) == "fix" and fix["statuses"] == []
    assert _mode(_start("workflow_dispatch", [RUNNING])) == "review"


def _check(name, suite, conclusion):
    return {
        "name": name,
        "status": "completed",
        "conclusion": conclusion,
        "check_suite": {"id": suite},
        "html_url": "u",
    }


def test_a_replaced_ci_run_does_not_count_as_failed():
    runs = [_ci(number=1, check_suite_id=1), _ci(number=2, check_suite_id=2)]
    step = "Wait for the other workflows on this commit"
    checks = [_check("linux", 1, "cancelled"), _check("linux", 2, "success")]
    log = _run(step, event="workflow_run", runs=[runs], checks=checks, env={"HEAD_SHA": "HEAD"})
    assert log["outputs"]["ok"] == "true"
    checks[1]["conclusion"] = "failure"
    log = _run(step, event="workflow_run", runs=[runs], checks=checks, env={"HEAD_SHA": "HEAD"})
    assert log["outputs"]["ok"] == "false" and "1 of 1 checks failed" in log["outputs"]["summary"]


def test_a_run_that_failed_without_a_job_counts_as_failed():
    broken = _ci(conclusion="startup_failure", check_suite_id=1, html_url="u")
    step = "Wait for the other workflows on this commit"
    log = _run(step, event="workflow_run", runs=[[broken]], checks=[], env={"HEAD_SHA": "HEAD"})
    assert log["outputs"]["ok"] == "false" and "tests (startup_failure)" in log["outputs"]["summary"]


def test_a_review_on_request_says_when_it_stops_waiting():
    step = "Wait for the other workflows on this commit"
    log = _run(step, event="issue_comment", runs=[[RUNNING], [DONE]], env={"HEAD_SHA": "HEAD"})
    assert [s[1] for s in log["statuses"]] == [REQUESTED, "Reviewing"]


def _publish(sha="HEAD", refusal=422):
    finding = {"severity": "major", "file": "a.py", "line": 5, "title": "t", "detail": "d"}
    out = json.dumps({"verdict": "request_changes", "summary": "s", "findings": [finding]})
    env = {"PR": "7", "HEAD_SHA": sha, "OUT": out, "CI_OK": "true", "CLAUDE_OUTCOME": "success"}
    return _run("Publish the verdict", event="workflow_run", runs=[[]], env=env, refusal=refusal)


def test_a_review_that_a_push_overtook_is_not_published():
    log = _publish(sha="OLD")
    assert log["outputs"]["verdict"] == "superseded"  # so the fix agent does not start
    assert (log["comments"], log["labels"]) == (0, [])
    assert log["statuses"] == [["error", "Superseded by a newer commit", True]]


@pytest.mark.parametrize(("refusal", "warnings"), [(422, 0), (403, 1)])
def test_an_inline_comment_that_github_refuses_does_not_stop_the_verdict(refusal, warnings):
    log = _publish(refusal=refusal)
    assert log["outputs"]["verdict"] == "request_changes" and log["labels"] == ["agent:changes-requested"]
    assert len(log["messages"]) == warnings
