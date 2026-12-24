# SPDX-License-Identifier: Apache-2.0
"""Makes one folder for one agent: start.py with|without <folder>

The folder has no remote and no history after the starting commit, so later solutions can't be read from it.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parent.parent
WITHOUT = "068cb971d3ccadbcf3ba03666cdaca7aa01ce922"
SCRIPTS = "Scripts" if os.name == "nt" else "bin"
# keeps what each commit attempt looked like, and what the checks said; Git for Windows runs this in its own bash
HOOK = """#!/usr/bin/env bash
attempt=.git/attempts/$(printf %03d "$(ls .git/attempts | grep -c 'tree$')")
git diff --cached --binary > "$attempt.patch"
.git/hooks/checks "$@" 2>&1 | tee "$attempt.txt"
status=${PIPESTATUS[0]}
echo "$status" > "$attempt.status"
git write-tree > "$attempt.tree"
exit "$status"
"""


def run(*command: str | Path, cwd: Path = REPOSITORY) -> str:
    """Runs a command and returns what it prints. If it fails, says what it printed."""
    done = subprocess.run([str(part) for part in command], cwd=cwd, capture_output=True, encoding="utf-8", check=False)
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, command))} failed:\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def start(version: str, folder: Path) -> None:
    """Makes the folder, its environment and its commit hook."""
    commit = WITHOUT if version == "without" else run("git", "log", "--format=%H", "-1", "--grep=^Add guardlint to pre-commit")
    folder.mkdir(parents=True)
    run("git", "init", "-q", "-b", "work", cwd=folder)
    for setting in ("core.autocrlf=false", "user.name=agent", "user.email=agent@example.invalid"):
        run("git", "config", *setting.split("="), cwd=folder)
    run("git", "fetch", "-q", "--no-tags", REPOSITORY, commit, cwd=folder)
    run("git", "reset", "-q", "--hard", "FETCH_HEAD", cwd=folder)
    (folder / ".git" / "FETCH_HEAD").unlink()
    run("git", "update-ref", "refs/start", "HEAD", cwd=folder)

    python = folder / ".venv" / SCRIPTS / "python"
    if shutil.which("uv"):
        run("uv", "venv", "-q", "-p", "3.12", ".venv", cwd=folder)
        run("uv", "pip", "install", "-q", "-p", python, "-e", ".[test]", "pre-commit", cwd=folder)
    else:
        run(sys.executable, "-m", "venv", ".venv", cwd=folder)
        run(python, "-m", "pip", "install", "-q", "-e", ".[test]", "pre-commit", cwd=folder)
    run(python, "-m", "pre_commit", "install", "--install-hooks", cwd=folder)
    (folder / ".git" / "attempts").mkdir()
    hook = folder / ".git" / "hooks" / "pre-commit"
    hook.rename(hook.with_name("checks"))
    hook.write_text(HOOK, encoding="utf-8", newline="\n")
    hook.chmod(0o755)


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in {"with", "without"}:
        raise SystemExit(__doc__)
    start(sys.argv[1], Path(sys.argv[2]).resolve())
