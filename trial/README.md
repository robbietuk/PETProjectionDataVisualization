# Trial: does guardlint help an agent while it writes code?

Not for `main`. The first commit on this branch adds guardlint to pre-commit; this folder runs the comparison.

1. `./start.sh with <folder>` or `./start.sh without <folder>` makes a folder for one agent. Every commit attempt
   and what the checks said is kept in its `.git/attempts`.
2. Give an agent `instructions.md`, with a task from `tasks/`. The tasks are issues 16, 17, 21 and 22, as they were
   before any work on them.
3. `python finish.py <folder> <review folder>` reports on the attempts and makes a copy that does not show which version
   it is.
4. Give a reviewer `review.md` for each copy, then one reviewer per task `check_list.md` for all of its copies.

Until guardlint 0.1.0 is on PyPI, build its wheel and set `PIP_FIND_LINKS` to the folder that holds it.
