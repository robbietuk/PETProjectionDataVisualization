# SPDX-License-Identifier: Apache-2.0
"""Reports on one agent's folder, and makes the copy a reviewer reads: finish.py <folder> <review folder>

The copy starts from the project without guardlint and has the agent's work as one commit. Settings of the checks
are left out, and a guardlint exception becomes a plain comment, so that nothing says which version it is.
"""

import re
import subprocess
import sys
from pathlib import Path

from start import CLAUDE_SETTINGS, start

SETTINGS = {".pre-commit-config.yaml", "CLAUDE.md", "guardlint.toml", "guardlint-baseline.json", "lint/rules.py"}
EXCEPTION = re.compile(r"#\s*guardlint:\s*ignore\[[^\]]*\]\s*")


def git(folder: Path, *args: str) -> str:
    """Runs git in a folder and returns what it prints."""
    return subprocess.run(["git", "-C", str(folder), *args], check=True, capture_output=True, encoding="utf-8").stdout


def report(folder: Path) -> None:
    """Prints what the checks did, and anything that would make the run invalid."""
    attempts = sorted((folder / ".git" / "attempts").glob("*.status"))
    passed: set[str] = set()
    for status in attempts:
        output = status.with_suffix(".txt").read_text(encoding="utf-8")
        ok = status.read_text(encoding="utf-8").strip() == "0"
        if ok:
            passed.add(status.with_suffix(".tree").read_text(encoding="utf-8").strip())
        failed = re.findall(r"^(.+?)\.{3,}Failed$", output, re.MULTILINE)
        rules = re.findall(r"^\S+:\d+:\d+: ([a-z]+/[a-z-]+):", output, re.MULTILINE)
        print(f"attempt {status.stem}: {'passed' if ok else 'blocked by ' + ', '.join(failed)} {rules or ''}")
    for line in git(folder, "log", "--no-merges", "--format=%h %T %s", "refs/start..HEAD").splitlines():
        commit, tree, subject = line.split(" ", 2)
        print(f"commit {commit}: {subject}{'' if tree in passed else '  <-- THE CHECKS DID NOT PASS ON THIS'}")
    changed = set(git(folder, "diff", "--name-only", "refs/start", "HEAD").split("\n")) & SETTINGS
    hook = folder / ".claude" / "settings.json"
    if (folder / "guardlint.toml").exists():
        same = hook.exists() and hook.read_text(encoding="utf-8") == CLAUDE_SETTINGS
        print("check after each edit:", "on, unchanged" if same else "OFF OR CHANGED")
    print("settings of the checks changed:", ", ".join(sorted(changed)) or "none")
    print("not committed:", git(folder, "status", "--porcelain").strip() or "none")
    added = [n for n in git(folder, "diff", "-U0", "refs/start", "HEAD").splitlines() if n.startswith("+")]
    for line in added:
        if EXCEPTION.search(line):
            print("exception:", line[1:].strip())


def copy_for_review(folder: Path, target: Path) -> None:
    """Puts the agent's work on top of the project without guardlint, as one commit."""
    start("without", target)
    for line in git(folder, "diff", "--no-renames", "--name-status", "-z", "refs/start", "HEAD").split("\0")[1::2]:
        if line in SETTINGS:
            continue
        source, copy = folder / line, target / line
        if not source.exists():
            copy.unlink()
            continue
        copy.parent.mkdir(parents=True, exist_ok=True)
        data = source.read_bytes()
        if copy.suffix in {".py", ".pyi"}:
            data = EXCEPTION.sub("# ", data.decode("utf-8")).encode("utf-8")
        copy.write_bytes(data)
        copy.chmod(source.stat().st_mode)
    git(target, "add", "-A")
    git(target, "commit", "-q", "--no-verify", "-m", "The change to review")


if __name__ == "__main__":
    report(Path(sys.argv[1]))
    if len(sys.argv) > 2:
        copy_for_review(Path(sys.argv[1]), Path(sys.argv[2]).resolve())
