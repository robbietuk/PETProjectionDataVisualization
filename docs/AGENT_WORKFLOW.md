# Agent workflow: issue → plan → approval → pull request → review → merge

Claude agents run in GitHub Actions on this repository. They triage issues, build what the maintainer
approves, review the maintainer's pull requests, and fix what the review finds. **Only the maintainer merges.**
The rules every agent follows are in [CLAUDE.md](../CLAUDE.md).

```mermaid
flowchart LR
    A[Issue opened] --> T[Triage agent<br/>summary + plan]
    T -->|questions| Q[agent:needs-info] -->|owner replies| T
    T --> M{Maintainer}
    M -->|/approve + notes| I[Implement agent<br/>branch agent/issue-N]
    I --> P[Pull request]
    P --> CI[CI] --> R[Review agent]
    R -->|blocking findings<br/>or CI failed| F[Fix agent<br/>max 3 rounds] --> CI
    R -->|approve| OK[agent:ready-to-merge<br/>status agent/review ✓]
    OK --> MM[Maintainer merges]
    F -->|limit reached| H[agent:needs-human]
```

## The agents

| Workflow | Agent | Starts on | Can write |
| --- | --- | --- | --- |
| [`agent-triage.yml`](../.github/workflows/agent-triage.yml) | Triage | a new or reopened issue of the owner, or the owner's reply on it while `agent:needs-info`; `/triage` on anyone's issue | nothing. It returns JSON; the workflow posts one "Agent triage" comment and labels |
| [`agent-implement.yml`](../.github/workflows/agent-implement.yml) | Implement | `/approve` on an issue, the label `agent:approved`, or a manual run; `main-ci.yml`, when a check on `main` fails twice | the branch `agent/issue-N`, the pull request, comments |
| [`agent-pr.yml`](../.github/workflows/agent-pr.yml) | Review | CI finishing on a non-draft pull request of the owner or this repository's own bots; `/review` on anyone's | nothing. The workflow posts the findings as inline comments, one "Agent review" comment, a label and the `agent/review` status |
| [`agent-pr.yml`](../.github/workflows/agent-pr.yml) | Fix | a review that asks for changes on an `agent/` branch or a pull request labelled `agent:autofix`; `/fix` | that pull request's branch, comments |
| [`agent-readme.yml`](../.github/workflows/agent-readme.yml) | README | a release published from `main` (not a pre-release); a manual run | the branch `docs/readme-<version>`, a pull request that corrects `README.md` and `docs/`. No pull request if nothing is out of date |
| [`claude.yml`](../.github/workflows/claude.yml) | On demand | `@claude` in the owner's comment or review, on an issue or pull request of the owner or the bots | a `claude/...` branch, or the pull request's branch |

### Commands (the repository owner only)

| Where | Comment | Effect |
| --- | --- | --- |
| Issue | `/approve` *optional notes* | The implement agent builds the triage plan. Notes override the plan |
| Issue | `/triage` | Triage again, for example after the issue was edited |
| Pull request | `/review` *optional notes* | Review the current head commit again |
| Pull request | `/fix` *optional notes* | Fix the latest review's findings, on a pull request of the owner or the bots, past the round limit too |
| The owner's issues and pull requests | `@claude` *request* | Ask a question or for a change |

Every agent can also be started from the Actions tab (**Run workflow**) or from a terminal, which is
how a local or cloud Claude Code session hands work to them:

```sh
gh workflow run agent-implement.yml -f issue=12 -f notes="Keep the old shortcut working"
gh workflow run agent-pr.yml -f pr=34 -f mode=review
gh workflow run agent-pr.yml -f pr=34 -f mode=fix
gh workflow run agent-triage.yml -f issue=12
```

A review started with `/review` or by hand waits for CI if it is still running, and takes the place of the
automatic one for that commit.

### When a check fails on main

[`main-ci.yml`](../.github/workflows/main-ci.yml) looks at every CI run on `main` when it ends
([`scripts/ci_main_failure.py`](../scripts/ci_main_failure.py)). When one fails:

1. Its failed jobs run once more, because many failures come from a slow or broken runner. A release is not run again.
2. If they pass now, `main` is green, and the failure goes on the one open issue "Checks on main that fail now and
   then" (label `main-ci-flaky`). No agent starts: comment `/triage` or `/approve` with notes when you want one.
3. If they fail again, it opens the issue "CI fails on main: ..." (label `main-ci`) with the jobs and tests that failed,
   and starts the implement agent. That one posts the cause and the fix it proposes on the issue, then opens a pull
   request, which gets CI and the review like any other. You merge it.

There is one open issue per workflow. More failures only comment on it and start no second agent. The next pass closes it.

### What "ready to merge" means

The review agent approved (no blocker or major finding) **and** every other check on that exact commit
passed. The workflow, not the model, makes this call: failing CI or a blocking finding always gives
"changes requested". Then:

- the label `agent:ready-to-merge` is set;
- the commit status `agent/review` is green;
- the "Agent review" comment says so.

The maintainer merges with a merge commit. Each new push starts CI and the review again and replaces
the status and takes the label away, except on someone else's, where you ask for each review. A review that a push overtakes is not published.
The comment names the commit it is about. Check that when a commit message has `[skip ci]`: GitHub starts nothing then,
so the label stays.

### Other people's issues and pull requests

No agent starts on them by itself. Read them first, then comment `/triage` on an issue or `/review` on a pull
request. The review is advice (see the security model). To have the agents work on such a change, approve the plan of
an issue with `/approve`.

### Labels

The workflows set the labels; agents and people can read them to see where work stands. The table is
in [CLAUDE.md](../CLAUDE.md#agent-labels). `scripts/agent_labels.sh` creates them.

### Settings (repository variables, all optional)

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENT_MODEL` | `claude-opus-5-5` | Model for the implement, review, fix, README and `@claude` agents |
| `AGENT_TRIAGE_MODEL` | `claude-sonnet-5-5` | Model for triage |
| `AGENT_MAX_FIX_ROUNDS` | `3` | Automatic fix rounds per pull request before `agent:needs-human` |

## One-time setup

1. **Install the Claude GitHub App** on this repository: https://github.com/apps/claude. The agents
   push and open pull requests as `claude[bot]` with its short-lived token. Pushes made with a
   workflow's own `GITHUB_TOKEN` would not start CI or the review.
2. **Add the Claude credential** as a repository secret (Settings › Secrets and variables › Actions):
   - with a Claude Pro or Max plan: run `claude setup-token` and save the token as
     `CLAUDE_CODE_OAUTH_TOKEN`;
   - or with an API key from console.anthropic.com: save it as `ANTHROPIC_API_KEY`.
3. **Create the labels:** `scripts/agent_labels.sh`.
4. **Protect `main` and the release tags** (Settings › Rules › Rulesets), with no bypass for the
   Claude app:
   - `main`: require a pull request and the checks of the **tests**, **build** and **pre-commit** workflows, block
     force-pushes and deletion. Don't require `agent/review`: it is never green on someone else's pull request. Don't require the checks
     of **real STIR** and **app** either: they skip some pull requests, which would then wait for them for ever;
   - tags `v*`: restrict update and deletion. Creation has to stay open, because `release.yml` makes the tag.

   This is what stops an agent from merging or pushing to `main`, whatever it is told.

   Pull requests made by bots do not get all of these checks by themselves:
   - **Dependabot's** get CI but no review: comment `/review`.
   - **The weekly `uv.lock` update and "Release ..."** are made with a workflow's own token, so their checks wait: press
     **Approve workflows to run** on the pull request. Then comment `/review` if `agent/review` is still missing or failed.
5. **Make releases immutable**, before the first one: Settings › General › Releases › **Enable release immutability**.
   GitHub then refuses to change the files and the tag of a published release, whoever asks. It does not cover releases
   that exist already, the title and notes, or deleting a whole release.

   An agent's token can still create a `v*` tag, which no rule here stops. `release.yml` ignores tags that the owner
   did not push, from the version that has this check on. Delete a tag or a release that you did not make (switch the
   tag rule off for that): the release workflow takes a version that has a tag for released. The version number of a
   deleted immutable release can't be used again.

The workflows only run from `main`: the Claude action refuses to run a workflow file that differs from
the default branch's copy. So a pull request cannot change what the agents may do for itself.

## Security model

This is a public repository, so anyone can open an issue or a pull request.

The danger is prompt injection: text in an issue, a pull request, a file or a log that talks an agent into something.
No filter finds all of it, so the rule is that an agent never has other people's text together with commands or a
token that can push.

- **Only the repository owner starts an agent.** Nobody else's issue, comment or pull request starts one. By
  themselves, agents start only on the owner's own issues and pull requests, on those of the agents and of this
  repository's workflows, after a release, and when a check on `main` fails twice.
- **Triage** can read text from anyone, once the owner asks. It can only read files in the checkout, has no write
  tools, and runs with only this job's `GITHUB_TOKEN` (`contents: read`, `issues: write`). A script
  posts its JSON answer, capped in length, with @-mentions defused, anything that looks like a token
  redacted. The plan is posted as plain text, so that nothing in it is hidden from you.
- **Nothing is built without the maintainer, except a fix for `main`.** The implement agent starts on the owner's
  `/approve` or `agent:approved` label. `main-ci.yml` also starts it, only on the issue that it opened itself about a
  check that failed twice on `main`. The agent then reads the log of code that you merged, and you still merge the
  fix. Read the triage plan before approving: the agent follows it. It does not get the text of an issue that someone
  else wrote, only the plan and your comments.
- **Give write access only to people you would trust with the Claude credential.** Someone who can push can read the
  repository's secrets with a workflow of their own, edit other people's comments, and push to an agent's branch.
  None of the rules here holds against that. Before `/review`, `/fix` or `/approve`, check that nobody else pushed there.
- **Agents that can run commands never read text from the public.** The workflows hand the implement and fix
  agents a file with the plan or the review that a *workflow* posted, and the comments of the owner and the agents
  only. `@claude` refuses issues and pull requests that someone else opened.
- **The jobs' own tokens are read-only where an agent runs code.** The Claude GitHub App's short-lived
  token does all pushing and pull request work; the job's `GITHUB_TOKEN` (also visible to the agent)
  can at most comment and label.
- **Someone else's pull request**, from a fork or not (Dependabot's too), is reviewed only on the owner's `/review`
  or manual run. Its files go outside the checkout, stripped of agent configuration (`CLAUDE.md`, `.claude/`), and
  the review agent can only read them. That step alone sets `allow_fork_prs`, without which the Claude action skips
  forks. The fix agent and `@claude` refuse it. Look at the change before you press **Approve workflows to run**, and
  do that before `/review`: CI that still waits counts as not passed.
- **That review is advice.** The author can write text that misleads the model, decides what their CI runs, and can
  push again without starting a new review. So the workflow leaves `agent/review` pending at best and never sets
  `agent:ready-to-merge`. Their green checks prove nothing if they change workflows. What counts for all this is who
  opened a pull request, not who wrote its commits: don't open one yourself for someone else's branch.
- **Pull requests that change the agent workflows** are reviewed by `main`'s copy of them, so the change
  itself is not in use yet. A draft made ready after CI has finished is the exception: the Claude action refuses
  to run a changed copy. The review then says "Not reviewed", and `agent/review` does not turn green. Look at all of
  those by hand as well.
- **Agent configuration comes from `main`.** The review, fix and implement jobs replace `CLAUDE.md`, `.claude/` and the
  like in every folder with `main`'s copies before the agent starts.
- **The agent jobs keep no package cache**, so what one of them ran cannot reach the next.
- **The review agent can only read files**, in the checkout and, for someone else's pull request, in the copy of its files. It has no
  shell, because even `git log` can write files (`--output=.git/config`), and git runs commands that its
  configuration names. The workflow writes the change, its commits and the logs of failed CI to files for it,
  and redacts anything that looks like a token from the review it posts.
- **The README agent** can edit only `README.md` and the Markdown files in `docs/`. The only command it is
  given is a script that commits those, pushes them to its own branch and opens the pull request. Claude Code
  itself also allows simple commands that only read, such as `ls` and `cat`, but `git` is blocked.
- **Agents cannot merge.** `gh pr merge` and `gh api` are blocked for the implement and fix agents, and the
  Claude GitHub App cannot change `.github/workflows/`. Branch protection on `main` is the hard limit:
  without it, an agent with a push token could reach `main`.
- **Tool lists are a guard rail, not a sandbox.** The implement and fix agents run the project's tests,
  so they execute the code they write. Their limits are the token's scope, branch protection and your
  approval of the plan.
- **These guards do not go away unnoticed.** `tests/tooling/agent_guards.txt` holds the triggers, conditions,
  permissions, checkouts and tool lists of the agent workflows, and a test fails when a workflow differs from it. After a
  change that is meant, `python tests/tooling/test_agent_guards.py` writes the file again: read its diff. It leaves out
  the pinned commits of the actions, because Dependabot moves them: look at those in the pull request.
  [zizmor](https://docs.zizmor.sh) checks all workflows in pre-commit.
- Comments from anyone other than the maintainer are data, not instructions, for every agent (CLAUDE.md).

## Costs and limits

- GitHub Actions minutes are free on a public repository, but only 20 jobs run at once. So the review does
  not wait in a job: each CI workflow starts it when it ends, and it goes ahead after the last one. A new
  workflow that runs on pull requests must be added to the `workflow_run` list in `agent-pr.yml`.
- Claude usage is billed to the credential in step 2: the plan's usage limits, or API tokens. Opus
  reviews and implementations cost the most. Set `AGENT_MODEL` to a Sonnet model to spend less.
- The README agent runs once per release. If it opens a pull request, the review agent reviews that one like any other.
- Each pull request gets at most `AGENT_MAX_FIX_ROUNDS` automatic fix rounds. `/fix` always runs.
