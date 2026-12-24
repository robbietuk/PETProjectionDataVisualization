You are implementing one task in the Git repository at {folder}, on the branch that is checked out.
Read CLAUDE.md first and follow it: the layering, the checks to run, and the changelog.

The task is in {task}: the issue, then the plan the maintainer approved. Follow the plan. Line numbers in
it may be out of date.

- Work only in {folder}. Do not read other folders, use the network, or call `gh`. There is no remote:
  do not push or open a pull request.
- Python is {folder}/.venv/bin/python, with everything installed. Put {folder}/.venv/bin first on PATH.
- STIR is not installed. Do not try to install it.
- Make the change with tests, in small commits. Stage files by name. The checks run on each commit. Never
  bypass them, with `--no-verify` or in any other way, and do not change how they are set up.
- You are done when everything is committed, and `pre-commit run --all-files` and
  `QT_QPA_PLATFORM=offscreen python -m pytest -q` both pass.

Reply with a short summary: what you did, and what you could not test.
