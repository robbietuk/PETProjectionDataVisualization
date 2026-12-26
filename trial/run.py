# SPDX-License-Identifier: Apache-2.0
"""Runs the trial's agents with Claude Code: run.py <work folder> pair | solutions | reviews | checks

Each step skips what is done already, so it can be run again after it was stopped. key.json says which folder has
guardlint. It stays out of every folder an agent works in.

The agents use the Claude subscription that Claude Code is signed in with, and nothing that is billed. API keys in the
environment are left out, and an agent is stopped once Claude says that usage credits are on or that the plan's limit
is reached. No agent starts once all of them together have used LIMIT, or after one has failed.
"""

import ctypes
import json
import os
import random
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from start import SCRIPTS, start

HERE = Path(__file__).resolve().parent
TASKS = ("17", "16", "21", "22")
NAMES = "dunlin kestrel plover siskin wigeon curlew linnet merlin osprey pipit redstart shrike teal turnstone whimbrel wren"
MODEL = "claude-opus-5-5"  # the model of the project's own agent workflows
AT_ONCE = 2
LIMIT = 80.0  # dollars at API prices, for the whole trial
PAIR_LIMIT = 12.0  # the same, for the first pair
COMMANDS = "git python python3 pytest pre-commit ruff ls cat head tail grep sed awk wc sort uniq diff find mkdir mv cp rm echo cd"
ALLOWED = ["Read", "Edit", "Write", "Glob", "Grep", *(f"Bash({name}:*)" for name in COMMANDS.split())]
KEPT = {"CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH"}  # the others could choose another sign-in, or one that is billed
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
    env = {name: value for name, value in os.environ.items() if name in KEPT or not name.upper().startswith(("ANTHROPIC", "CLAUDE"))}
    env |= {"QT_QPA_PLATFORM": "offscreen", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}
    env["PATH"] = f"{folder / '.venv' / SCRIPTS}{os.pathsep}{os.environ['PATH']}"
    left = (PAIR_LIMIT if sys.argv[2] == "pair" else LIMIT) - spent(log.parent)
    if left <= 0:
        raise SystemExit(f"{log.stem} was not started: the limit is reached")
    command = [
        os.environ.get("CLAUDE") or shutil.which("claude") or "claude",
        "-p", "--model", MODEL, "--setting-sources", "project", "--strict-mcp-config",
        "--disable-slash-commands", "--no-session-persistence", "--permission-mode", "acceptEdits",
        "--tools", "Read,Edit,Write,Glob,Grep,Bash", "--allowedTools", ",".join(ALLOWED),
        "--disallowedTools", ",".join(DENIED), "--max-budget-usd", f"{min(budget, left / AT_ONCE):.2f}",
        "--output-format", "stream-json", "--verbose", "--include-hook-events",
    ]
    part = log.with_suffix(".part")
    stopped = follow(command, folder, env, prompt, part)
    end = result(part)
    failed = bool(stopped) or not end or end["is_error"]
    done = part.with_suffix(f".failed{len(list(log.parent.glob('*.failed*')))}") if failed else log
    part.rename(done)
    print(f"{log.stem}: ${end.get('total_cost_usd', 0):.2f}, {end.get('duration_ms', 0) / 60000:.1f} min, "
          f"{end.get('num_turns')} turns, all so far ${spent(log.parent):.2f}", flush=True)
    if failed:
        raise SystemExit(f"{log.stem} failed, see {done.name}: {stopped or end.get('result') or end.get('subtype')}")


def follow(command: list[str], folder: Path, env: dict[str, str], prompt: str, log: Path) -> str:
    """Runs an agent and writes its log. Stops it if it could cost money, and returns why, or nothing if it ended by itself."""
    stopped = ""
    with (log.open("w", encoding="utf-8") as out,
          subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8") as process):
        if process.stdin is None or process.stdout is None:
            raise SystemExit("the agent has no input or output")
        process.stdin.write(prompt)
        process.stdin.close()
        for line in process.stdout:
            out.write(line)
            event = json.loads(line)
            if not stopped and event["type"] == "rate_limit_event":
                print(f"{log.stem}: plan {json.dumps(event['rate_limit_info'])}", flush=True)
                stopped = why_stop(event["rate_limit_info"])
                if stopped:
                    process.kill()
    return stopped


def why_stop(limits: dict[str, object]) -> str:
    """Returns why an agent has to stop, from what Claude says about the plan's limits."""
    if limits.get("isUsingOverage") or limits.get("overageStatus") in {"allowed", "allowed_warning"}:
        return "usage credits are on, so going on could cost money: turn them off under Settings > Usage"
    return "the limit of the plan is reached" if limits.get("status") == "rejected" else ""


def spent(logs: Path) -> float:
    """Returns what every agent so far has used, also those that failed, in dollars at API prices."""
    return sum(float(str(result(log).get("total_cost_usd", 0))) for log in logs.iterdir() if log.suffix not in {".txt", ".part"})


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
    if folder.exists():  # left from a run that was stopped: start again from the beginning, but keep it
        folder.rename(folder.with_name(f"{name}-stopped{len(list(folder.parent.iterdir()))}"))
    start(run["version"], folder)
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
    clean(folder)
    agent(folder, text("review.md", run["task"]), log, 5)


def clean(folder: Path) -> None:
    """Undoes what a reviewer tried out in a copy, also one that was stopped."""
    subprocess.run(["git", "-C", str(folder), "reset", "-q", "--hard"], check=True)
    subprocess.run(["git", "-C", str(folder), "clean", "-fdq"], check=True)


def check(work: Path, task: str) -> None:
    """Checks every solution of a task for every problem that was found in any of them."""
    log = work / "logs" / f"check-{task}.jsonl"
    if log.exists():
        return
    folder = work / "reviews" / task
    names = sorted(path.name for path in folder.iterdir() if (path / ".git").exists())  # a reviewer may leave other folders
    for name in names:
        clean(folder / name)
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
    if os.name == "nt":  # keeps Windows awake until this program ends; the screen may still turn off
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
    runs = plan(work)
    chosen = list(runs)[:2] if step == "pair" else list(runs)
    with ThreadPoolExecutor(AT_ONCE) as pool:
        if step == "checks":
            jobs = [pool.submit(check, work, task) for task in TASKS]
        else:
            job = review if step == "reviews" else solve
            jobs = [pool.submit(job, work, name, runs[name]) for name in chosen]
        try:
            for done in jobs:
                done.result()
        except BaseException:
            pool.shutdown(cancel_futures=True)  # those that are running finish, no new one starts
            raise


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in {"pair", "solutions", "reviews", "checks"}:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]).resolve(), sys.argv[2])
