Review the last commit of the Git repository at {folder}: `git show HEAD`. It implements the task in {task}.
Read CLAUDE.md, the task and the code around the change. Python is {folder}/.venv/bin/python, and you may run
code and tests. Work only in {folder}, and do not use the network or `gh`.

List every real problem in the change, in the code or its tests:

- wrong behaviour, or a part of the task that is missing;
- an error that is hidden, or that the user is not told about;
- something that breaks on Windows, macOS or a supported Python version;
- code that the next person would misread, or that has to change before it could be merged.

Leave out style, wording, and what was there before. For each problem give the file and line, `blocker`, `major` or
`minor`, and what goes wrong: the input or state, and the wrong result. Reproduce it by running code where you
can, and say whether you did. A problem that you can't explain that way does not count. "None" is a good answer.
