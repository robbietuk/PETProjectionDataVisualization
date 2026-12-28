# SPDX-License-Identifier: Apache-2.0
"""Who and what starts the Claude agents, and what their jobs may do, is exactly what agent_guards.txt says.

That file is every workflow with an agent, without its comments, scripts and prompts. So no trigger, condition,
permission, checkout or tool changes unnoticed, for example in a merge. After a change that is meant, write the file
again and read its diff, with docs/AGENT_WORKFLOW.md (Security model) beside it:

    python tests/tooling/test_agent_guards.py

What the scripts in the workflows decide is tested in test_agent_review_start.py and test_workflows.py.
"""

import difflib
import pathlib
import re

import pytest

WORKFLOWS = pathlib.Path(__file__).resolve().parents[2] / ".github" / "workflows"
EXPECTED = pathlib.Path(__file__).with_name("agent_guards.txt")
AGENT = "anthropics/claude-code-action@"
pytestmark = pytest.mark.skipif(not WORKFLOWS.is_dir(), reason="the sdist does not ship .github/")


def _guards(text: str) -> list[str]:
    lines: list[str] = []
    hidden: int | None = None  # the indentation of the key whose value is left out
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip())
        if not line.strip() or (hidden is not None and indent > hidden):
            continue
        hidden = None
        if line.lstrip().startswith("#"):
            continue
        if found := re.match(r"( *(?:- )?)(run|script|prompt):", line):
            hidden = len(found[1])
            line = found[0] + " ..."
        elif re.match(r" +--(model|max-turns|json-schema) ", line):
            continue
        # comments, and the commit of an action, which Dependabot updates
        lines.append(re.sub(r"\s+# .*$", "", re.sub(r"(uses: \S+)@[0-9a-f]{40}\b", r"\1", line)))
    return lines


def _all_guards() -> str:
    parts: list[str] = []
    for path in sorted(WORKFLOWS.glob("*.y*ml")):
        text = path.read_text(encoding="utf-8")
        if AGENT in text:
            parts += [f"=== {path.name}", *_guards(text), ""]
    return "\n".join(parts)


def test_the_guards_of_the_agents_are_the_ones_agreed_on():
    expected, now = EXPECTED.read_text(encoding="utf-8"), _all_guards()
    diff = "\n".join(difflib.unified_diff(expected.splitlines(), now.splitlines(), "agreed", "now", lineterm=""))
    assert not diff, f"A guard of an agent changed. If that is meant, see the top of {__file__}:\n{diff}"


def test_no_workflow_gives_a_strangers_pull_request_secrets_or_every_permission():
    for path in WORKFLOWS.glob("*.y*ml"):
        text = path.read_text(encoding="utf-8")
        assert "pull_request_target" not in text and "write-all" not in text, path.name
        # what a job gets that names no permissions of its own
        assert len(re.findall(r"^permissions:\n  contents: read\n(?! )", text, re.MULTILINE)) == 1, path.name


if __name__ == "__main__":
    EXPECTED.write_text(_all_guards(), encoding="utf-8", newline="\n")
