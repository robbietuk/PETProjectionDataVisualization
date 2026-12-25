# SPDX-License-Identifier: Apache-2.0
"""Makes one folder for one agent: start.py with|without <folder>

The folder has no remote and no history after the starting commit, so later solutions can't be read from it.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parent.parent
WITHOUT = "068cb971d3ccadbcf3ba03666cdaca7aa01ce922"
GUARDLINT = "0.2.0"  # the version under test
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

# shows the agent what guardlint finds in each file, right after it edits it
CHECK_EACH_EDIT = {"matcher": "Edit|Write|NotebookEdit", "hooks": [{"type": "command", "command": "guardlint hook"}]}
# a type is missing in code that Pyrefly only checks on Windows; without it, it blocks every commit of Python code there
UNTYPED = b"        buf, out = ctypes.create_unicode_buffer(32768), []\n"
TYPED = b"        buf = ctypes.create_unicode_buffer(32768)\n        out: list[str] = []\n"
CLAUDE_SETTINGS = json.dumps({"hooks": {"PostToolUse": [CHECK_EACH_EDIT]}}, indent=2)


def run(*command: str | Path, cwd: Path = REPOSITORY) -> str:
    """Runs a command and returns what it prints. If it fails, says what it printed."""
    done = subprocess.run([str(part) for part in command], cwd=cwd, capture_output=True, encoding="utf-8", check=False)
    if done.returncode:
        raise SystemExit(f"{' '.join(map(str, command))} failed:\n{done.stdout}{done.stderr}")
    return done.stdout.strip()


def download(*command: str | Path, cwd: Path) -> None:
    """Runs a command that installs packages, up to three times: PyPI sometimes sends a page that pip can't read."""
    for _ in range(2):
        try:
            run(*command, cwd=cwd)
        except SystemExit as error:
            print(f"{cwd.name}: installing again after: {str(error)[-300:]}", flush=True)
            time.sleep(5)
        else:
            return
    run(*command, cwd=cwd)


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
    add_missing_type(folder)
    python = folder / ".venv" / SCRIPTS / "python"
    if shutil.which("uv"):
        run("uv", "venv", "-q", "-p", "3.12", ".venv", cwd=folder)
        install = ("uv", "pip", "install", "-q", "-p", python)
    else:
        run(sys.executable, "-m", "venv", ".venv", cwd=folder)
        install = (python, "-m", "pip", "install", "-q")
    download(*install, "-e", ".[test]", "pre-commit", cwd=folder)
    if version == "with":
        download(*install, f"guardlint=={GUARDLINT}", cwd=folder)
        set_up_guardlint(folder)
    run("git", "update-ref", "refs/start", "HEAD", cwd=folder)
    run(python, "-m", "pre_commit", "install", "--install-hooks", cwd=folder)
    (folder / ".git" / "attempts").mkdir()
    hook = folder / ".git" / "hooks" / "pre-commit"
    hook.rename(hook.with_name("checks"))
    hook.write_text(HOOK, encoding="utf-8", newline="\n")
    hook.chmod(0o755)


def add_missing_type(folder: Path) -> None:
    """Adds the missing type to the starting commit, the same in both versions."""
    entry = folder / "packaging" / "entry.py"
    before = entry.read_bytes()
    if before.count(UNTYPED) != 1:
        raise SystemExit(f"{entry} is not as expected")
    entry.write_bytes(before.replace(UNTYPED, TYPED))
    run("git", "commit", "-q", "-a", "--amend", "--no-edit", "--no-verify", cwd=folder)


def set_up_guardlint(folder: Path) -> None:
    """Moves the project to the version under test, and turns on the check after each edit if it has one."""
    guardlint = folder / ".venv" / SCRIPTS / "guardlint"
    config = folder / ".pre-commit-config.yaml"
    before = config.read_text(encoding="utf-8")
    config.write_text(before.replace("guardlint==0.1.0", f"guardlint=={GUARDLINT}"), encoding="utf-8", newline="\n")
    (folder / "guardlint-baseline.json").unlink()  # a new version may record old violations differently
    run(guardlint, "baseline", "--allow-more", cwd=folder)
    run("git", "commit", "-q", "-a", "--amend", "--no-edit", "--no-verify", cwd=folder)
    has_hook = "hook" in run(guardlint, "--help", cwd=folder)
    if has_hook:
        (folder / ".claude").mkdir()  # git ignores this folder in this project
        (folder / ".claude" / "settings.json").write_text(CLAUDE_SETTINGS, encoding="utf-8")
    print(f"{folder.name}: guardlint {GUARDLINT}, on each commit{' and after each edit' if has_hook else ' only'}")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in {"with", "without"}:
        raise SystemExit(__doc__)
    start(sys.argv[1], Path(sys.argv[2]).resolve())
