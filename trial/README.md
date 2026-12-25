# Trial: does guardlint help an agent while it writes code?

Not for `main`. The first commit on this branch adds guardlint to pre-commit; this folder runs the comparison.

`python run.py <work folder> <step>`, with the steps `pair`, `solutions`, `reviews` and `checks` in that order, runs
it with Claude Code. It needs Python 3.12 or newer, Git (on Windows, Git for Windows)
and Claude Code, signed in, and a clone of this repository with this branch. If `claude` is not on PATH, set `CLAUDE`
to its full path. API keys in the environment are not used, and it stops at the limits in `run.py`.

- `start.py` makes a folder for one agent. Every commit attempt and what the checks said is kept in its `.git/attempts`.
- The tasks are issues 16, 17, 21 and 22, as they were before any work on them.
- `finish.py` reports on the attempts and makes a copy that does not show which version it is.
- The work folder must be outside any Git repository, and outside folders with a CLAUDE.md. Its `key.json` says
  which folder had guardlint.

`GUARDLINT` in `start.py` is the version under test: 0.2.0, the first with `guardlint hook`, which also shows the agent what
is found after each edit.

Only the Claude plan that Claude Code is signed in with is used. `run.py` stops an agent as soon as Claude says that usage
credits are on, or that a limit of the plan is reached.
