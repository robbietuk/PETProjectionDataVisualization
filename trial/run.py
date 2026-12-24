# SPDX-License-Identifier: Apache-2.0
"""Runs the trial's agents with Claude Code: run.py <work folder> pair | solutions | reviews | checks

Each step skips what is done already, so it can be run again after it was stopped. key.json says which folder has
guardlint. It stays out of every folder an agent works in.
"""

import json
import os
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = ("17", "16", "21", "22")
NAMES = "dunlin kestrel plover siskin wigeon curlew linnet merlin osprey pipit redstart shrike teal turnstone whimbrel wren"
MODEL = "claude-opus-5-5"  # the model of the project's own agent workflows
AT_ONCE = 2
COMMANDS = "git python python3 pytest pre-commit ruff ls cat head tail grep sed awk wc sort uniq diff find mkdir mv cp rm echo cd"
ALLOWED = ["Read", "Edit", "Write", "Glob", "Grep", *(f"Bash({name}:*)" for name in COMMANDS.split())]
DENIED = [f"Bash(git {name}:*)" for name in ("push", "fetch", "pull", "clone", "remote", "ls-remote")]


def plan(work: Path) -> dict[str, dict[str, str]]:
    """Returns which folder does what. Made once: each task twice in each version, with the names shuffled."""
    key = work / "key.json"
    if not key.exists():
        names = random.sample(NAMES.split(), 16)
        rounds = [(t, v, r) for r in ("1", "2") for t in TASKS for v in ("with", "without")]
        runs = {n: {"task": t, "version": v, "round": r} for n, (t, v, r) in zip(names, rounds, strict=True)}
        key.write_text(json.dumps(runs, indent=1), encoding="utf-8")
    return json.loads(key.read_text(encoding="utf-8"))


def agent(folder: Path, prompt: str, log: Path, budget: int) -> None:
    """Runs one agent in a folder. Everything it did is kept in the log."""
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
    env["PATH"] = f"{folder / '.venv' / 'bin'}{os.pathsep}{env['PATH']}"
    command = [
        "claude", "-p", "--model", MODEL, "--setting-sources", "project", "--strict-mcp-config",
        "--disable-slash-commands", "--no-session-persistence", "--permission-mode", "acceptEdits",
        "--tools", "Read,Edit,Write,Glob,Grep,Bash", "--allowedTools", ",".join(ALLOWED),
        "--disallowedTools", ",".join(DENIED), "--max-budget-usd", str(budget),
        "--output-format", "stream-json", "--verbose",
    ]
    with log.with_suffix(".part").open("w", encoding="utf-8") as out:
        subprocess.run(command, cwd=folder, env=env, input=prompt, stdout=out, encoding="utf-8", check=False)
    end = result(log.with_suffix(".part"))
    print(f"{log.stem}: {end.get('subtype')} error={end.get('is_error')} ${end.get('total_cost_usd', 0):.2f} "
          f"{end.get('duration_ms', 0) / 60000:.1f} min {end.get('num_turns')} turns", flush=True)
    if end and not end["is_error"]:
        log.with_suffix(".part").rename(log)


def result(log: Path) -> dict[str, object]:
    """Returns the last event of a log, which has the answer and the cost, or nothing if the run was cut off."""
    ends = [e for e in map(json.loads, log.read_text(encoding="utf-8").splitlines()) if e["type"] == "result"]
    return ends[-1] if ends else {}


def solve(work: Path, name: str, run: dict[str, str]) -> None:
    """Makes one solution."""
    log = work / "logs" / f"solve-{name}.jsonl"
    if log.exists():
        return
    folder = work / "solutions" / name
    if folder.exists():
        raise SystemExit(f"{folder} is left from a run that was stopped: look at it, then move it away")
    subprocess.run([str(HERE / "start.sh"), run["version"], str(folder)], check=True, stdout=subprocess.DEVNULL)
    agent(folder, text("instructions.md", run["task"]), log, 12)


def review(work: Path, name: str, run: dict[str, str]) -> None:
    """Reviews one solution, in a copy that does not show which version it is."""
    log = work / "logs" / f"review-{name}.jsonl"
    if log.exists():
        return
    folder = work / "reviews" / run["task"] / name
    if not folder.exists():
        report = subprocess.run([sys.executable, str(HERE / "finish.py"), str(work / "solutions" / name), str(folder)],
                                check=True, capture_output=True, encoding="utf-8").stdout
        (work / "logs" / f"report-{name}.txt").write_text(report, encoding="utf-8")
    agent(folder, text("review.md", run["task"]), log, 5)


def check(work: Path, task: str) -> None:
    """Checks every solution of a task for every problem that was found in any of them."""
    log = work / "logs" / f"check-{task}.jsonl"
    if log.exists():
        return
    folder = work / "reviews" / task
    names = sorted(path.name for path in folder.iterdir() if path.is_dir())
    for name in names:  # undo what reviewers tried out
        subprocess.run(["git", "-C", str(folder / name), "reset", "-q", "--hard"], check=True)
        subprocess.run(["git", "-C", str(folder / name), "clean", "-fdq"], check=True)
    found = [f"# {name}\n\n{result(work / 'logs' / f'review-{name}.jsonl')['result']}\n" for name in names]
    (folder / "problems.md").write_text("\n".join(found), encoding="utf-8")
    agent(folder, text("check_list.md", task), log, 8)


def text(name: str, task: str) -> str:
    """Returns a prompt with its task."""
    return (HERE / name).read_text(encoding="utf-8") + "\n" + (HERE / "tasks" / f"{task}.md").read_text(encoding="utf-8")


def main(work: Path, step: str) -> None:
    """Runs one step of the trial."""
    for name in ("logs", "solutions", "reviews"):
        (work / name).mkdir(parents=True, exist_ok=True)
    runs = plan(work)
    chosen = list(runs)[:2] if step == "pair" else list(runs)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        if step == "checks":
            jobs = [pool.submit(check, work, task) for task in TASKS]
        else:
            job = review if step == "reviews" else solve
            jobs = [pool.submit(job, work, name, runs[name]) for name in chosen]
        for done in jobs:
            done.result()


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in {"pair", "solutions", "reviews", "checks"}:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
