# Trial: does guardlint help an agent while it writes code?

Not for `main`. The first commit on this branch adds guardlint to pre-commit; this folder runs the comparison.

`python run.py <work folder> <step>`, with the steps `pair`, `solutions`, `reviews` and `checks` in that order, runs
it with Claude Code. It needs `claude`, `uv` and Python 3.11 or newer, and a clone of this repository with this branch.

- `start.sh` makes a folder for one agent. Every commit attempt and what the checks said is kept in its `.git/attempts`.
- The tasks are issues 16, 17, 21 and 22, as they were before any work on them.
- `finish.py` reports on the attempts and makes a copy that does not show which version it is.
- The work folder must be outside any Git repository, and outside folders with a CLAUDE.md. Its `key.json` says
  which folder had guardlint.

Until guardlint 0.1.0 is on PyPI, build its wheel and set `PIP_FIND_LINKS` to the folder that holds it.
