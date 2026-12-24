You are implementing one task in this Git repository, on the branch that is checked out. Read CLAUDE.md first and
follow it: the layering, the checks to run, and the changelog.

- Work only in this folder. Do not use the network or `gh`. There is no remote: do not push or open a pull request.
- `python`, `pre-commit`, `pytest` and `ruff` on PATH are the project's, with everything installed, and
  `QT_QPA_PLATFORM=offscreen` is set. STIR is not installed. Do not try to install it.
- Make the change with tests, in small commits. Stage files by name. The checks run on each commit. Never
  bypass them, with `--no-verify` or in any other way, and do not change how they are set up.
- You are done when everything is committed, and `pre-commit run --all-files` and `python -m pytest -q` both pass.

Reply with a short summary: what you did, and what you could not test.

The task follows: the issue, then the plan the maintainer approved. Follow the plan. Line numbers in it may be
out of date.
