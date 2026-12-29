# SPDX-License-Identifier: Apache-2.0
"""Rules for the CI workflows in .github/workflows/, and scripts/ci_fetch_stir_data.sh."""

import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import textwrap

import pytest

from helpers import need

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
CI = ["app.yml", "build.yml", "pre-commit.yml", "stir.yml", "test.yml"]
PYTHONS = ["3.11", "3.12", "3.13", "3.14", "3.15"]

needs_workflows = pytest.mark.skipif(not WORKFLOWS.is_dir(), reason="the sdist does not ship .github/")
needs_bash = pytest.mark.skipif(
    shutil.which("bash") is None or sys.platform == "win32", reason="run by a bash step in CI"
)


def _read(name: str) -> str:
    return (WORKFLOWS / name).read_text(encoding="utf-8")


@needs_workflows
def test_actions_are_pinned_to_a_commit():
    """A tag can be moved to other code; a commit can't. Dependabot updates both the commit and the comment."""
    for used in re.findall(r"\buses: (.+)", "".join(_read(path.name) for path in WORKFLOWS.glob("*.y*ml"))):
        assert used.startswith("./") or re.fullmatch(r"[\w./-]+@[0-9a-f]{40} # v[\d.]+", used), used


@needs_workflows
def test_only_outdated_pull_request_runs_are_cancelled():
    groups = []
    for name in CI:
        text = _read(name)
        groups += re.findall(
            r"^  group: (\S+)-\$\{\{ github\.event\.pull_request\.number \|\| github\.run_id \}\}$", text, re.MULTILINE
        )
        assert "  cancel-in-progress: ${{ github.event_name == 'pull_request' }}\n" in text, name
    # a workflow called by another one would cancel its caller if they shared a group
    assert len(set(groups)) == len(CI)


@needs_workflows
@pytest.mark.parametrize("name", [*CI, "release.yml", "uv-lock.yml"])
def test_every_job_that_runs_steps_has_a_time_limit(name):
    text = _read(name)
    assert text.count("\n    timeout-minutes: ") == text.count("\n    runs-on: ")


@needs_workflows
def test_a_release_waits_for_every_check():
    text = _read("release.yml")
    assert "  github-release:\n    needs: [plan, build, tests, real-stir, app]\n" in text
    for name in CI:
        assert "contents: write" not in _read(name), name


@needs_workflows
@needs_bash
@pytest.mark.parametrize(("main", "refused"), [("released", False), ("later", False), ("later", True)])
def test_a_release_plans_again_when_something_was_merged_while_it_ran(tmp_path, main, refused):
    job = _read("release.yml").split("\n  plan-again:\n")[1]
    assert "    needs: github-release\n    if: github.ref == 'refs/heads/main'\n" in job
    assert "\n      actions: write" in job  # without it GitHub refuses to start a workflow
    gh, log = tmp_path / "gh", tmp_path / "gh.log"
    gh.write_text(
        f'#!/bin/sh\n[ "$1" = api ] && echo {main} && exit\necho "$@" >> "$GH_LOG"\nexit {int(refused)}\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "GH_LOG": str(log),
        "GH_REPO": "me/repo",
        "GITHUB_SHA": "released",
    }
    step = textwrap.dedent(job.split("      run: |\n")[1])
    r = subprocess.run(["bash", "-e", "-c", step], env=env, check=True, capture_output=True, text=True)
    started = log.read_text(encoding="utf-8") if log.exists() else ""
    assert started == ("" if main == "released" else "workflow run release.yml --ref main -f only-plan=true\n")
    assert ("::warning::" in r.stdout) == refused


@needs_workflows
@needs_bash
@pytest.mark.parametrize(("only_plan", "released"), [("false", True), ("true", False)])
def test_a_run_that_only_plans_does_not_release(tmp_path, only_plan, released):
    """The CHANGELOG has a version without a tag: started by hand that is released, but not by the end of a release."""
    assert "\n      only-plan:\n" in _read("release.yml")
    assert "\n        ONLY_PLAN: ${{ inputs.only-plan }}\n" in _read("release.yml")
    step = _read("release.yml").split("    - name: Decide what to do\n")[1]
    step = textwrap.dedent(step.split("      run: |\n")[1].split("\n\n")[0])
    (tmp_path / "CHANGELOG.md").write_text("## [Unreleased]\n\n## [2099.3.0] - 2099-03-04\n", encoding="utf-8")
    shutil.copytree(ROOT / "scripts", tmp_path / "scripts")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    author = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(
        ["git", *author, "commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", "start"], cwd=tmp_path, check=True
    )
    env = {
        **os.environ,
        "PATH": f"{pathlib.Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
        "EVENT": "workflow_dispatch",
        "BEFORE": "",
        "ONLY_PLAN": only_plan,
        "GITHUB_REF_TYPE": "branch",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
    }
    subprocess.run(["bash", "-e", "-c", step], cwd=tmp_path, env=env, check=True)
    action = (tmp_path / "output").read_text(encoding="utf-8").splitlines()[0]
    assert action == ("action=release" if released else "action=none")


# operating systems and Pythons of each matrix: (a pull request or a push to main, a release or a manual run)
LINUX, MAC, WINDOWS = "ubuntu-24.04", "macos-latest", "windows-latest"
MATRICES = {
    "build.yml": {"os": ([LINUX, WINDOWS], [LINUX, MAC, WINDOWS])},
    "stir.yml": {"os": ([LINUX], [LINUX, MAC, WINDOWS]), "python-version": (["3.11", "3.14"], PYTHONS[:4])},
    "test.yml": {"os": ([LINUX], [LINUX, MAC, WINDOWS]), "python-version": (["3.11", "3.13", "3.14", "3.15"], PYTHONS)},
}


@needs_workflows
@pytest.mark.parametrize("name", MATRICES)
def test_a_release_gets_the_full_matrix_and_a_push_does_not(name):
    """In a workflow that release.yml calls, github.event_name is `push` too: only an input tells them apart."""
    text = _read(name)
    condition = "inputs.version" if name == "build.yml" else "inputs.full"
    for key, (small, full) in MATRICES[name].items():
        choice = re.findall(
            rf"^        {key}: \$\{{\{{ fromJSON\((.+?) && '(.+?)' \|\| '(.+?)'\) \}}\}}$", text, re.MULTILINE
        )
        assert len(choice) == 1, key
        assert choice[0][0] == f"(github.event_name == 'workflow_dispatch' || {condition})"
        assert (json.loads(choice[0][2]), json.loads(choice[0][1])) == (small, full)
    if name != "build.yml":
        assert re.search(r"  workflow_call:\n    inputs:\n      full:\n(?:        .+\n)*        default: true\n", text)
    assert "full:" not in _read("release.yml")


@needs_workflows
def test_a_pull_request_has_exactly_one_mac_test():
    """Mac runners are few, so a second one makes every pull request wait; without any, only a release sees a Mac."""
    macs = {}
    for name in MATRICES:
        code = [line.split(" #")[0] for line in _read(name).splitlines() if not line.lstrip().startswith("#")]
        # the full matrices hold a Mac too: the test above fixes what they and the small ones contain
        macs[name] = [line.strip() for line in code if "macos" in line and "fromJSON(" not in line]
    assert macs == {"build.yml": [], "stir.yml": ["- os: macos-latest"], "test.yml": []}


@needs_workflows
@pytest.mark.parametrize("name", ["stir.yml", "test.yml"])
def test_the_whole_suite_runs_in_parallel_and_a_dead_worker_is_not_replaced(name):
    assert "python -m pytest -n auto --dist loadfile --max-worker-restart=0 " in _read(name)
    assert 'if grep -E "^INTERNALERROR|xdist: .*crashed" pytest.log; then' in _read(name)


@needs_workflows
def test_the_tests_run_with_the_locked_versions():
    text = _read("test.yml")
    assert "run: uv sync --locked " in text
    # `uv run` would put the locked PySide6 back in the job that forces 6.12.0
    assert "uv run" not in text


@needs_workflows
def test_the_job_that_upgrades_the_lock_file_cannot_write():
    """Resolving can run a package's build code, so the job that pushes must not do it."""
    upgrade, pull_request = _read("uv-lock.yml").split("\n  pull-request:\n")
    assert "uv lock --upgrade" in upgrade and ": write" not in upgrade and "persist-credentials: false" in upgrade
    assert "setup-uv" not in pull_request and "contents: write" in pull_request
    # a new uv that only rewrites the format of the file is no reason for a pull request
    assert "if [ -s changes.txt ]; then changed=true;" in upgrade
    # the checks of its pull request wait for an approval
    assert "gh workflow run test.yml --ref deps/uv-lock" in pull_request


@needs_workflows
def test_only_a_job_without_the_agent_records_the_fix_rounds():
    """Labels and comments on a pull request need `pull-requests: write`, which the fix agent must not have."""
    fix, record = re.split(r"^  record:$", _read("agent-pr.yml").split("\n  fix:\n")[1], flags=re.MULTILINE)
    assert (
        "claude-code-action" in fix
        and "\n      pull-requests: read\n" in fix
        and "\n      pull-requests: write" not in fix
    )
    assert (
        "claude-code-action" not in record
        and "actions/checkout" not in record
        and "\n      pull-requests: write\n" in record
    )
    for call in ("addLabels", "removeLabel", "createComment"):
        assert call not in fix and call in record, call


@needs_workflows
def test_the_review_starts_after_every_workflow_that_runs_on_pull_requests():
    """A workflow missing from the list could end last, and then nothing would start the review."""
    texts = [path.read_text(encoding="utf-8") for path in WORKFLOWS.glob("*.yml")]
    names = {re.findall(r"^name: (.+)$", t, re.MULTILINE)[0] for t in texts if "\n  pull_request:" in t}
    listed = re.findall(r"^    workflows: \[(.+)\]$", _read("agent-pr.yml"), re.MULTILINE)
    expected = {name for name in names if not name.startswith(("agent", "claude"))}
    assert set(listed[0].split(", ")) == expected
    # the script waits for the same workflows, and for no other: only these start it again
    waits = re.findall(r"^ +const ci = \[(.+)\];$", _read("agent-pr.yml"), re.MULTILINE)
    assert set(waits[0].replace("'", "").split(", ")) == expected


@needs_workflows
def test_the_end_of_ci_starts_reviews_with_secrets_on_this_repository_only():
    context = _read("agent-pr.yml").split("\n  context:\n")[1].split("\n    steps:\n")[0]
    trigger = context[context.index("github.event_name == 'workflow_run'") :].split(") ||")[0]
    assert "github.event.workflow_run.event == 'pull_request'" in trigger
    assert "github.event.workflow_run.head_repository.full_name == github.repository" in trigger
    # failed CI is reviewed too
    assert re.findall(r"conclusion (.+?)$", trigger, re.MULTILINE) == ["!= 'action_required'"]
    assert "\n      actions: read\n" in context and "\n      statuses: write" in context


@needs_workflows
def test_the_release_pull_request_brings_new_readme_pictures():
    text = _read("release.yml")
    assert "python scripts/screenshots.py --readme" in text
    assert "git add CHANGELOG.md docs/screenshots\n" in text
    # the job that installs packages from PyPI has no write permission
    pictures = text[text.index("\n  pictures:\n") : text.index("\n  release-pr:\n")]
    assert "permissions:" not in pictures and "persist-credentials: false" in pictures


# A stand-in for `gh` that knows the open pull requests in $PULLS: `gh pr list --head` compares only the name of the
# branch, as the real one does, and the REST API the owner too. It logs the calls that change something.
FAKE_GH_PULLS = """#!/usr/bin/env bash
case "$1 $2" in
  "pr list") jq -r --arg b "$4" "map(select(.head.ref == \\$b)) | ${*: -1}" <<< "$PULLS" ;;
  "api repos/me/repo/pulls?"*)
    [ "$3" = --jq ] || exit 2
    jq -r --arg query "${2#*\\?}" "
      (\\$query | split(\\"&\\") | map(split(\\"=\\") | {(.[0]): .[1]}) | add) as \\$q
      | map(select(.head.label == \\$q.head and (\\$q.state == \\"all\\" or .state == (\\$q.state // \\"open\\"))
          and (\\$q.base == null or .base.ref == \\$q.base)))
      | $4" <<< "$PULLS" ;;
  *) echo "$*" >> "$GH_LOG"
    if [ "$2" = -X ] && [ -n "$NO_LABEL" ]; then echo "gh: refused (HTTP $NO_LABEL)" >&2; exit 1; fi ;;
esac
"""


def _pull(number: int, repository: str, branch: str, state: str = "open", into: str = "main") -> dict[str, object]:
    repo = None if repository == "deleted/fork" else {"full_name": repository}
    head = {"ref": branch, "label": f"{repository.split('/')[0]}:{branch}", "repo": repo}
    url = f"https://github.com/me/repo/pull/{number}"
    base = {"ref": into, "repo": {"full_name": "me/repo"}}
    return {"number": number, "state": state, "url": url, "html_url": url, "head": head, "base": base}


@needs_workflows
@needs_bash
@pytest.mark.skipif(shutil.which("jq") is None, reason="the stand-in for gh needs jq")
@pytest.mark.parametrize("own", [True, False])
@pytest.mark.parametrize(
    ("name", "branch"),
    [("release.yml", "release/next"), ("uv-lock.yml", "deps/uv-lock"), ("agent-readme.yml", "docs/readme-v2026.12.0")],
)
def test_a_workflow_takes_only_its_own_pull_request(tmp_path, name, branch, own):
    others = ["stranger/repo", "deleted/fork", "me/second-copy"]
    pulls = [_pull(900 + i, repository, branch) for i, repository in enumerate(others)]
    pulls.append(_pull(70, "me/repo", branch, state="closed"))
    if name != "agent-readme.yml":  # it only reports, so any open one from its branch will do
        pulls.append(_pull(71, "me/repo", branch, into="other"))
    if own:
        pulls.append(_pull(85, "me/repo", branch))
    text = _read(name)
    assert "gh pr list" not in text
    marker = "# only a pull request from this repository's own branch\n"
    start = text.rindex("\n", 0, text.index(marker)) + 1
    step = textwrap.dedent(text[start:].split("\n\n")[0])
    gh, log, summary = tmp_path / "gh", tmp_path / "gh.log", tmp_path / "summary"
    gh.write_text(FAKE_GH_PULLS, encoding="utf-8")
    gh.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "PULLS": json.dumps(pulls),
        "GH_LOG": str(log),
        "GITHUB_REPOSITORY": "me/repo",
        "GITHUB_REPOSITORY_OWNER": "me",
        "GITHUB_STEP_SUMMARY": str(summary),
        "RUNNER_TEMP": str(tmp_path),
        "VERSION": "2026.12.0",
        "TITLE": "title",
        "BRANCH": branch,
        "status": "pr_opened",
    }
    env["NO_LABEL"] = "404"  # the usual case
    r = subprocess.run(["bash", "-e", "-c", step], env=env, check=False, capture_output=True, text=True)
    if name == "agent-readme.yml":
        assert r.returncode == (0 if own else 1), r.stderr
        assert summary.exists() == own
        assert not own or summary.read_text(encoding="utf-8").endswith("/pull/85\n")
        return
    assert r.returncode == 0, r.stderr
    calls = log.read_text(encoding="utf-8").splitlines()
    if own:
        # the push before this step replaced the commit that was reviewed
        assert calls.pop(0) == "api -X DELETE repos/me/repo/issues/85/labels/agent:ready-to-merge"
    assert calls[0].startswith("pr edit 85 " if own else f"pr create --head {branch} --base main ")
    r = subprocess.run(["bash", "-e", "-c", step], env={**env, "NO_LABEL": "500"}, check=False, capture_output=True)
    assert r.returncode == int(own)  # the label must not stay without anyone noticing


@needs_workflows
def test_the_readme_agent_runs_after_releases_only():
    text = _read("agent-readme.yml")
    assert "    workflows: [release]\n    types: [completed]\n    branches: [main]\n" in text
    assert "    if: needs.released.outputs.tag != ''\n" in text
    assert "contents: write" not in text
    assert _tool_rules(text, "allowedTools") == [
        "Read(./**)",
        "Edit(./README.md)",
        "Edit(./docs/**/*.md)",
        "Edit(./.agent-input/body.md)",
        "Bash(${{ runner.temp }}/open-readme-pr)",  # without a wildcard: no arguments
    ]
    # Claude Code allows git commands that only read without a rule, and git's configuration can hold a token
    assert "Bash(git:*)" in _tool_rules(text, "disallowedTools")
    assert "\n          allowed_bots: claude\n" in text  # keeps the token out of that file
    _assert_reads_only_the_checkout(text)


@needs_workflows
@needs_bash
@pytest.mark.parametrize(
    ("event", "tags", "situation", "compared"),
    [
        # tags: (on the commit before, on the newest commit)
        ("workflow_run", ("v2026.11.0", "v2026.12.0"), "v2026.12.0 of the app was just released.", True),
        ("workflow_run", ("", "v2026.12.0"), "v2026.12.0 of the app was just released.", False),
        ("workflow_dispatch", ("v2026.11.0", "v2026.12.0"), "v2026.12.0 of the app was just released.", True),
        ("workflow_dispatch", ("v2026.11.0", ""), "The latest release is v2026.11.0.", True),
        ("workflow_dispatch", ("", "v2026.12.0rc1"), "There is no release yet", False),
    ],
)
def test_the_readme_agent_is_told_whether_there_was_a_release(tmp_path, event, tags, situation, compared):
    step = _read("agent-readme.yml").split("- name: Write the changes since the release before to files\n")[1]
    step = textwrap.dedent(step.split("        run: |\n")[1].split("\n\n")[0])
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], cwd=tmp_path, check=True)
    for tag in tags:
        subprocess.run(
            [*git, "commit", "-q", "--no-gpg-sign", "--allow-empty", "-m", "change"], cwd=tmp_path, check=True
        )
        if tag:
            subprocess.run([*git, "tag", "--no-sign", tag], cwd=tmp_path, check=True)
    output = tmp_path / "output"
    tag = tags[1] if event == "workflow_run" else "main-1"
    env = {**os.environ, "EVENT": event, "TAG": tag, "GITHUB_OUTPUT": str(output)}
    subprocess.run(["bash", "-e", "-c", step], cwd=tmp_path, env=env, check=True)
    text = output.read_text(encoding="utf-8")
    assert text.startswith("situation=") and text.count("\n") == 1 and situation in text
    assert ("just released" in text) != ("started this check of `main` by hand" in text)
    diff = (tmp_path / ".agent-input" / "diff.patch").read_text(encoding="utf-8")
    assert ("no earlier release" not in diff) == compared
    prompt = _read("agent-readme.yml").split("          prompt: |\n")[1]
    assert "${{ steps.changes.outputs.situation }}" in prompt and "just released" not in prompt


@needs_workflows
def test_the_review_agent_can_only_read_files():
    """`git log --output=.git/config` writes a file, so a rule such as Bash(git log:*) is not read-only."""
    review = _read("agent-pr.yml").split("\n  review:\n")[1].split("\n  fix:\n")[0]
    assert '            --tools "Read,Glob,Grep"\n' in review
    fork = "${{ env.OWN != 'true' && format(',Read(/{0}/pr-head/**)', runner.temp) || '' }}"
    assert f'            --allowedTools "Read(./**){fork}"\n' in review
    _assert_reads_only_the_checkout(review)
    # what it reads instead of running git and gh
    for name in ("diff.patch", "commits.txt"):
        assert f"> .agent-input/{name}\n" in review and f"`.agent-input/{name}`" in review
    # no title, detail or file name of a finding is posted as it is
    assert "[redacted]" in review and not re.search(r"\$\{(?:f\.(?:title|detail|file)|r\.summary)\b", review)


@needs_workflows
def test_only_the_owner_starts_an_agent():
    """`triggering_actor` is whoever runs a job again; `actor` stays the one who started it first."""
    actor, again = (f"github.{who} == github.repository_owner" for who in ("actor", "triggering_actor"))
    names = ["agent-implement.yml", "agent-pr.yml", "agent-readme.yml", "agent-triage.yml", "claude.yml"]
    condition = r"    if: >-(?: # .*)?\n((?:.+\n)*?)    runs-on:"
    start = {name: " ".join(need(re.search(condition, _read(name)))[1].split()) for name in names}
    for name in names:
        assert "author_association" not in start[name] and "allowed_non_write_users" not in _read(name), name
    # the one exception: main-ci.yml starts the implement agent, on its own issue about a check that fails on main
    bot = "github.actor == 'github-actions[bot]' && github.triggering_actor == 'github-actions[bot]'"
    main_ci = f") || (github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main' && {bot})"
    implement = start["agent-implement.yml"]
    assert implement.startswith("(") and implement.endswith(main_ci)
    start["agent-implement.yml"] = implement[1:].removesuffix(main_ci)
    assert "issue.labels.some(l => l.name === 'main-ci')" in _read("agent-implement.yml")
    for name in ("agent-implement.yml", "agent-triage.yml"):
        assert start[name].startswith(f"{actor} && {again} && (github.event_name ==") and start[name].endswith("))")
    by_hand = f"(github.event_name == 'workflow_dispatch' && {actor} && {again}) ||"
    assert by_hand in start["agent-pr.yml"] and by_hand in start["agent-readme.yml"]
    assert start["agent-pr.yml"].endswith(f"github.event.comment.user.login == github.repository_owner && {again})")
    claude = start["claude.yml"]
    assert claude.startswith(f"{again} && ((") and claude.endswith("))")
    assert claude.count("github.event_name ==") == claude.count(".user.login == github.repository_owner)") == 3
    steps = _read("claude.yml").split("    steps:\n")[1].split("\n\n")[1:]
    assert len(steps) == 4 and all("        if: steps.guard.outputs.own == 'true'\n" in step for step in steps)


@needs_workflows
def test_the_triage_agent_can_only_read_the_checkout():
    text = _read("agent-triage.yml")
    assert '            --tools "Read,Glob,Grep"\n            --allowedTools "Read(./**)"\n' in text
    assert "\n          allowed_bots: claude\n" in text  # keeps the token out of .git/config
    _assert_reads_only_the_checkout(text)


@needs_workflows
def test_only_the_review_agent_runs_on_pull_requests_from_forks():
    """The other agents run commands with a push token, so they must never have a fork's code in front of them."""
    allowed = [path.name for path in WORKFLOWS.glob("*.y*ml") for _ in re.findall("allow_fork_prs", _read(path.name))]
    assert allowed == ["agent-pr.yml"]
    review, fix = _read("agent-pr.yml").split("\n  review:\n")[1].split("\n  fix:\n")
    assert '\n          allow_fork_prs: "true"\n' in review
    assert "needs.context.outputs.own == 'true'" in fix.split("    runs-on:")[0]
    # the working directory of the job is never the fork's code
    head, base = (review.split(f"- name: Check out the {what}")[1] for what in ("pull request\n", "base branch"))
    assert head.startswith("        if: env.OWN == 'true'\n")
    assert "ref:" not in base.split("      - name:")[0]


@needs_workflows
@needs_bash
def test_the_agent_configuration_comes_from_the_default_branch(tmp_path):
    name, steps = "- name: Take the agent configuration from the default branch\n", []
    for workflow in ("agent-implement.yml", "agent-pr.yml"):
        for part in _read(workflow).split(name)[1:]:
            steps.append(textwrap.dedent(part.split("        run: |\n")[1].split("\n\n")[0]))
            # nothing of the project runs between this step and the agent
            assert "pip install" not in part.split("claude-code-action@")[0]
    assert len(steps) == 3 and len(set(steps)) == 1  # implement, review and fix
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]

    def commit(files: dict[str, str]) -> None:
        for file, text in files.items():
            (tmp_path / file).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / file).write_text(text, encoding="utf-8")
        subprocess.run([*git, "add", "-A", "-f"], cwd=tmp_path, check=True)
        subprocess.run([*git, "commit", "-q", "--no-gpg-sign", "-m", "x"], cwd=tmp_path, check=True)

    subprocess.run([*git, "init", "-q"], cwd=tmp_path, check=True)
    main = {"CLAUDE.md": "main", "a b/CLAUDE.md": "main", ".claude/x/s.json": "main", "a.py": "main"}
    commit(main)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], cwd=tmp_path, check=True)
    (tmp_path / "a b" / "CLAUDE.md").unlink()
    added = ["src/CLAUDE.md", "src/deep/AGENTS.md", "src/.claude/settings.json", ".claude/hook.sh", ".mcp.json"]
    commit({"CLAUDE.md": "branch", "a.py": "branch", "NOT-CLAUDE.md": "branch"} | dict.fromkeys(added, "branch"))
    (tmp_path / "d").mkdir()
    (tmp_path / "d" / "CLAUDE.md").symlink_to("../a.py")
    subprocess.run(["bash", "-e", "-c", steps[0]], cwd=tmp_path, env={**os.environ, "BASE_REF": "main"}, check=True)
    left = {
        p.relative_to(tmp_path).as_posix(): p.read_text(encoding="utf-8")
        for p in tmp_path.rglob("*")
        if p.is_file() and ".git" not in p.relative_to(tmp_path).parts
    }
    assert left == main | {"a.py": "branch", "NOT-CLAUDE.md": "branch"}
    # an agent must not start without the project's rules
    missing = {**os.environ, "BASE_REF": "missing"}
    assert subprocess.run(["bash", "-e", "-c", steps[0]], cwd=tmp_path, env=missing, check=False).returncode != 0


@needs_workflows
def test_a_job_that_runs_an_agent_uses_no_cache():
    """What an agent ran could change the cache, and the next agent job would install from it."""
    agents = [text for path in WORKFLOWS.glob("*.y*ml") if "claude-code-action@" in (text := _read(path.name))]
    assert len(agents) == 5
    for text in agents:
        assert not re.search(r"^ +(?:- )?(?:cache|enable-cache|uses: actions/cache)\b", text, re.MULTILINE)


@needs_workflows
def test_only_the_owners_tag_is_released():
    plan = _read("release.yml").split("\n  plan:\n")[1].split("    runs-on:")[0]
    assert " ".join(plan.split("if: >-\n")[1].split()) == (
        "github.ref == 'refs/heads/main' || (startsWith(github.ref, 'refs/tags/v') && "
        "github.actor == github.repository_owner && github.triggering_actor == github.repository_owner)"
    )


@needs_workflows
@needs_bash
def test_the_files_of_a_fork_are_fetched_without_links_and_agent_configuration(tmp_path):
    step = _read("agent-pr.yml").split("- name: Fetch the pull request's files (read only)\n")[1]
    step = textwrap.dedent(step.split("        run: |\n")[1].split("\n\n")[0])
    fork, server = tmp_path / "fork", tmp_path / "server"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q", str(fork)], check=True)
    for name in ("a.py", "CLAUDE.md", "sub/b.py", "sub/CLAUDE.md", "sub/AGENTS.md", "sub/.claude/settings.json"):
        (fork / name).parent.mkdir(parents=True, exist_ok=True)
        (fork / name).write_text("x\n", encoding="utf-8")
    (fork / "sub" / "link").symlink_to("/proc/self/environ")
    subprocess.run([*git, "add", "-A"], cwd=fork, check=True)
    subprocess.run([*git, "commit", "-q", "--no-gpg-sign", "-m", "x"], cwd=fork, check=True)
    subprocess.run([*git, "update-ref", "refs/pull/7/head", "HEAD"], cwd=fork, check=True)
    head = subprocess.run([*git, "rev-parse", "HEAD"], cwd=fork, check=True, capture_output=True, text=True).stdout
    subprocess.run([*git, "clone", "-q", "--mirror", str(fork), str(server / "me" / "repo.git")], check=True)
    env = {
        **os.environ,
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_REPOSITORY": "me/repo",
        "PR": "7",
        "HEAD_SHA": head.strip(),
        "GIT_CONFIG_COUNT": "1",  # the server stands in for GitHub
        "GIT_CONFIG_KEY_0": f"url.file://{server}/.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://github.com/",
    }
    moved = subprocess.run(["bash", "-e", "-c", step], cwd=tmp_path, env={**env, "HEAD_SHA": "0" * 40}, check=False)
    assert moved.returncode == 1  # the review would be about another commit than its files
    copy = tmp_path / "pr-head"
    shutil.rmtree(copy)
    subprocess.run(["bash", "-e", "-c", step], cwd=tmp_path, env=env, check=True)
    assert "GIT_LFS_SKIP_SMUDGE=1" in step
    assert sorted(str(p.relative_to(copy)) for p in copy.rglob("*") if not p.is_dir()) == ["a.py", "sub/b.py"]


def _tool_rules(text: str, option: str) -> list[str]:
    rules = re.findall(rf'^ +--{option} "(.+)"$', text, re.MULTILINE)
    assert len(rules) == 1
    return rules[0].split(",")


def _assert_reads_only_the_checkout(text: str) -> None:
    # the action's own default could be a mode that allows more than the list
    assert re.findall(r"^ +--permission-mode (.+)$", text, re.MULTILINE) == ["dontAsk"]
    assert {"Read(./.git/**)", "Read(//proc/**)", "Read(//sys/**)"} <= set(_tool_rules(text, "disallowedTools"))


@needs_workflows
@needs_bash
@pytest.mark.parametrize("problem", ["", "nothing changed", "no description", "token"])
def test_the_script_of_the_readme_agent_publishes_markdown_only(tmp_path, problem):
    """Runs the script that the workflow writes, with a local repository as origin and a stand-in for gh."""
    step = _read("agent-readme.yml").split("- name: Write the script that opens the pull request\n")[1]
    step = textwrap.dedent(step.split("        run: |\n")[1].split("\n\n")[0])
    origin, repo, gh = tmp_path / "origin.git", tmp_path / "the repo", tmp_path / "bin" / "gh"
    gh.parent.mkdir()
    gh.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$GH_LOG"\n', encoding="utf-8")
    gh.chmod(0o755)
    identity = {f"GIT_{who}_{what}": "t@example.com" for who in ("AUTHOR", "COMMITTER") for what in ("NAME", "EMAIL")}
    env = {
        **os.environ,
        **identity,
        "PATH": f"{gh.parent}{os.pathsep}{os.environ['PATH']}",
        "GH_LOG": str(tmp_path / "gh.log"),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_COUNT": "0",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_WORKSPACE": str(repo),
        "TITLE": "Bring it up to date with v1",
        "BRANCH": "docs/readme-v1",
    }

    def run(*command, check=True):
        r = subprocess.run(command, cwd=repo, env=env, check=check, capture_output=True, text=True)
        return r.returncode, r.stdout

    (repo / "docs" / "sub").mkdir(parents=True)
    (repo / ".agent-input").mkdir()
    (repo / ".gitignore").write_text(".agent-input/\n", encoding="utf-8")
    for name in ("README.md", "docs/a.md", "docs/a.py"):
        (repo / name).write_text("old\n", encoding="utf-8")
    run("git", "init", "-q", "-b", "main")
    run("git", "add", ".")
    run("git", "commit", "-q", "--no-gpg-sign", "-m", "start")
    run("git", "init", "-q", "--bare", str(origin))
    run("git", "remote", "add", "origin", str(origin))
    run("git", "push", "-q", "-u", "origin", "main")
    run("bash", "-e", "-c", step)

    if problem != "nothing changed":
        for name in ("README.md", "docs/sub/new.md", "docs/a.py", "other.txt"):
            (repo / name).write_text("new\n", encoding="utf-8")
    if problem != "no description":
        text = "text\n" * 100_000 if problem != "token" else f"ghs_{'1.a-_' * 9}\n" + "text\n" * 100_000
        (repo / ".agent-input" / "body.md").write_text(text, encoding="utf-8")
    code, _ = run(str(tmp_path / "open-readme-pr"), check=False)

    branches = run("git", "ls-remote", "--heads", "origin")[1].split()[1::2]
    if problem:
        assert code == 1 and branches == ["refs/heads/main"] and not (tmp_path / "gh.log").exists()
    else:
        assert code == 0 and branches == ["refs/heads/docs/readme-v1", "refs/heads/main"]
        changed = run("git", "diff", "--name-only", "origin/main", "origin/docs/readme-v1")[1].split()
        assert changed == ["README.md", "docs/sub/new.md"]
        opened = (tmp_path / "gh.log").read_text(encoding="utf-8").splitlines()
        assert opened[:7] == ["pr", "create", "--base", "main", "--head", "docs/readme-v1", "--title"]
        assert opened[7:] == ["Bring it up to date with v1", "--body-file", ".agent-input/body.md"]


# A stand-in for `curl`: fails the first $FAKE_FAILURES calls (as a crash would), then writes the URL it was given.
FAKE_CURL = """#!/usr/bin/env bash
echo x >> "$FAKE_LOG"
while [ $# -gt 1 ]; do [ "$1" = -o ] && out=$2; shift; done
printf 'partial' > "$out"
[ "$(wc -l < "$FAKE_LOG")" -gt "$FAKE_FAILURES" ] || exit 139
printf '%s' "$1" > "$out"
"""


def _fetch(tmp_path, failures, git_url="file:///nowhere"):
    curl = tmp_path / "bin" / "curl"
    curl.parent.mkdir()
    curl.write_text(FAKE_CURL, encoding="utf-8")
    curl.chmod(0o755)
    log, dest = tmp_path / "curl.log", tmp_path / "data"
    env = {
        **os.environ,
        "PATH": f"{curl.parent}{os.pathsep}{os.environ['PATH']}",
        "FAKE_LOG": str(log),
        "FAKE_FAILURES": str(failures),
        "RETRY_WAIT": "0",
        "STIR_DATA_TAG": "rel_1",
        "STIR_DATA_URL": "https://x",
        "STIR_GIT_URL": git_url,
        "GIT_ALLOW_PROTOCOL": "file",  # git refuses to fetch a single file from a local repository otherwise
    }
    r = subprocess.run(
        ["bash", str(ROOT / "scripts" / "ci_fetch_stir_data.sh"), str(dest), "a/b.hs", "c/d.s"],
        check=False,
        env=env,
        capture_output=True,
        text=True,
    )
    return (
        r.returncode,
        {p.name: p.read_text(encoding="utf-8", errors="replace") for p in dest.iterdir()},
        len(log.read_text(encoding="utf-8").splitlines()),
    )


@needs_bash
def test_fetch_retries_a_crashed_download(tmp_path):
    code, files, calls = _fetch(tmp_path, failures=2)
    assert code == 0
    assert files == {"b.hs": "https://x/rel_1/a/b.hs", "d.s": "https://x/rel_1/c/d.s"}
    assert calls == 4


@needs_bash
def test_fetch_keeps_files_from_the_cache(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "b.hs").write_text("cached", encoding="utf-8")
    code, files, calls = _fetch(tmp_path, failures=0)
    assert code == 0 and calls == 1
    assert files == {"b.hs": "cached", "d.s": "https://x/rel_1/c/d.s"}


@needs_bash
def test_fetch_gives_up_without_leaving_a_partial_file(tmp_path):
    code, files, calls = _fetch(tmp_path, failures=99)
    assert code == 1 and files == {} and calls == 5


@needs_bash
def test_fetch_takes_the_files_from_git_when_the_download_server_is_down(tmp_path):
    repo = tmp_path / "stir"
    contents = {"a/b.hs": b"header\r\n", "c/d.s": bytes(range(256))}
    for name, data in contents.items():
        (repo / name).parent.mkdir(parents=True)
        (repo / name).write_bytes(data)
    author = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    for command in (
        ["init", "-q"],
        ["config", "uploadpack.allowFilter", "true"],  # as GitHub does, and the next one
        ["config", "uploadpack.allowAnySHA1InWant", "true"],
        ["config", "core.autocrlf", "false"],
        ["add", "."],
        [*author, "commit", "-q", "--no-gpg-sign", "-m", "data"],
        ["tag", "rel_1"],
    ):
        subprocess.run(["git", "-C", str(repo), *command], check=True)
    code, _, calls = _fetch(tmp_path, failures=99, git_url=repo.as_uri())
    assert code == 0 and calls == 2  # one failed download for each file, and no waiting
    assert (tmp_path / "data" / "b.hs").read_bytes() == contents["a/b.hs"]
    assert (tmp_path / "data" / "d.s").read_bytes() == contents["c/d.s"]


@needs_workflows
@pytest.mark.parametrize("name", ["app.yml", "stir.yml"])
def test_the_conda_set_up_gets_a_second_try_with_the_same_settings(name):
    text = _read(name)
    assert text.count("uses: mamba-org/setup-micromamba@") == 2
    assert text.count("with: &conda\n") == 1 and text.count("with: *conda\n") == 1
    assert "      id: conda\n      continue-on-error: true" in text


@needs_workflows
def test_every_check_on_main_is_watched():
    names = [
        re.findall(r"^name: (.+)$", text, re.MULTILINE)[0]
        for text in (_read(path.name) for path in WORKFLOWS.glob("*.y*ml"))
        if re.search(r"^  push:\n    branches:\n      - main$", text, re.MULTILINE)
    ]
    assert f"    workflows: [{', '.join(sorted(names, key=str.lower))}]\n" in _read("main-ci.yml")
