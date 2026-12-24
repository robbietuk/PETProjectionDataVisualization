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

`GUARDLINT` in `start.py` is the version under test. The trial is meant for the first release with `guardlint hook`, which
also shows the agent what is found after each edit. With 0.1.0 it runs on each commit only.
