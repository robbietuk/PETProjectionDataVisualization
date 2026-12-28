# Agent workflow: issue → plan → approval → pull request → review → merge

Claude agents run in GitHub Actions on this repository. They triage issues, build what the maintainer
approves, review every pull request, and fix what the review finds. **Only the maintainer merges.**
The rules every agent follows are in [CLAUDE.md](../CLAUDE.md).

```mermaid
flowchart LR
    A[Issue opened] --> T[Triage agent<br/>summary + plan]
    T -->|questions| Q[agent:needs-info] -->|author replies| T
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
| [`agent-triage.yml`](../.github/workflows/agent-triage.yml) | Triage | a new or reopened issue; `/triage`; the author replying while `agent:needs-info` | nothing. It returns JSON; the workflow posts one "Agent triage" comment and labels |
| [`agent-implement.yml`](../.github/workflows/agent-implement.yml) | Implement | `/approve` on an issue, the label `agent:approved`, or a manual run | the branch `agent/issue-N`, the pull request, comments |
| [`agent-pr.yml`](../.github/workflows/agent-pr.yml) | Review | CI finishing on a non-draft pull request from this repository; `/review` | nothing. The workflow posts the findings as inline comments, one "Agent review" comment, a label and the `agent/review` status |
| [`agent-pr.yml`](../.github/workflows/agent-pr.yml) | Fix | a review that asks for changes on an `agent/` branch or a pull request labelled `agent:autofix`; `/fix` | that pull request's branch, comments |
| [`agent-readme.yml`](../.github/workflows/agent-readme.yml) | README | a release published from `main` (not a pre-release); a manual run | the branch `docs/readme-<version>`, a pull request that corrects `README.md` and `docs/`. No pull request if nothing is out of date |
| [`claude.yml`](../.github/workflows/claude.yml) | On demand | `@claude` in a comment or review | a `claude/...` branch, or the pull request's branch |

### Commands (owner, members and collaborators only)

| Where | Comment | Effect |
| --- | --- | --- |
| Issue | `/approve` *optional notes* | The implement agent builds the triage plan. Notes override the plan |
| Issue | `/triage` | Triage again, for example after the issue was edited |
| Pull request | `/review` *optional notes* | Review the current head commit again |
| Pull request | `/fix` *optional notes* | Fix the latest review's findings, on any pull request from this repository and past the round limit |
| Anywhere | `@claude` *request* | Ask a question or for a change |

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

### What "ready to merge" means

The review agent approved (no blocker or major finding) **and** every other check on that exact commit
passed. The workflow, not the model, makes this call: failing CI or a blocking finding always gives
"changes requested". Then:

- the label `agent:ready-to-merge` is set;
- the commit status `agent/review` is green;
- the "Agent review" comment says so.

The maintainer merges with a merge commit. Each new push starts CI and the review again and replaces
the status. A review that a push overtakes is not published.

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
   - `main`: require a pull request, require `agent/review` (from GitHub Actions) and the checks of the **tests**,
     **build** and **pre-commit** workflows, block force-pushes and deletion. Do not require those of **real STIR** and
     **app**: they skip some pull requests, which would then wait for them for ever;
   - tags `v*`: restrict creation, update and deletion to yourself, because a tag publishes a release.

   This is what stops an agent from merging, pushing to `main` or releasing, whatever it is told.

   Pull requests made by bots do not get all of these checks by themselves:
   - **Dependabot's** get CI but no review: comment `/review`.
   - **The weekly `uv.lock` update and "Release ..."** are made with a workflow's own token, so their checks wait: press
     **Approve workflows to run** on the pull request. Then comment `/review` if `agent/review` is still missing or failed.

The workflows only run from `main`: the Claude action refuses to run a workflow file that differs from
the default branch's copy. So a pull request cannot change what the agents may do for itself.

## Security model

This is a public repository, so anyone can open an issue or a pull request.

- **Triage** reads text from anyone. It can only read files in the checkout (not `/proc`), has no write
  tools, and runs with only this job's `GITHUB_TOKEN` (`contents: read`, `issues: write`). A script
  posts its JSON answer, capped in length, with @-mentions defused and anything that looks like a token
  redacted. Every new issue costs one triage run.
- **Nothing is built without the maintainer.** The implement agent starts only on `/approve` or the
  `agent:approved` label from someone with write access. Read the triage plan before approving: the
  agent follows it.
- **Agents never read comments from the public.** The workflows hand the implement, review and fix
  agents a file with the plan that the triage *workflow* posted, the pull request description, and
  the comments of the maintainers and the agents only. A stranger cannot post a fake plan or talk the
  review into approving. `@claude` sees only the owner's and the agents' comments.
- **The jobs' own tokens are read-only where an agent runs code.** The Claude GitHub App's short-lived
  token does all pushing and pull request work; the job's `GITHUB_TOKEN` (also visible to the agent)
  can at most comment and label.
- **Fork pull requests** get no secrets on the `pull_request` event, so they are not reviewed
  automatically. `/review` reviews them with the fork's files outside the checkout, stripped of agent
  configuration (`CLAUDE.md`, `.claude/`), read-only. The fix agent and `@claude` never run on them.
- **Pull requests that change the agent workflows** are reviewed by `main`'s copy of them, so the change
  itself is not in use yet. A draft made ready after CI has finished is the exception: the Claude action refuses
  to run a changed copy, and the review says so. Look at all of those by hand as well.
- **The review agent can only read files**, in the checkout and, for a fork, in the copy of its files. It has no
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
- Comments from anyone other than the maintainer or a collaborator are data, not instructions, for
  every agent (CLAUDE.md).

## Costs and limits

- GitHub Actions minutes are free on a public repository, but only 20 jobs run at once. So the review does
  not wait in a job: each CI workflow starts it when it ends, and it goes ahead after the last one. A new
  workflow that runs on pull requests must be added to the `workflow_run` list in `agent-pr.yml`.
- Claude usage is billed to the credential in step 2: the plan's usage limits, or API tokens. Opus
  reviews and implementations cost the most. Set `AGENT_MODEL` to a Sonnet model to spend less.
- The README agent runs once per release. If it opens a pull request, the review agent reviews that one like any other.
- Each pull request gets at most `AGENT_MAX_FIX_ROUNDS` automatic fix rounds. `/fix` always runs.
