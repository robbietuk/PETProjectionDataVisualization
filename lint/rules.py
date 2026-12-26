# SPDX-License-Identifier: Apache-2.0
"""This project's own guardlint rules, written from review comments that came back."""

from collections.abc import Iterator

from guardlint import Use, rule


@rule(
    uses=["pathlib.Path.read_text", "pathlib.Path.write_text"],
    help='Pass encoding="utf-8". Without it Windows uses cp1252, and the first non-ASCII character breaks there.',
    bad=["from pathlib import Path\nPath('a').read_text()", "from pathlib import Path\nPath('a').write_text('x')"],
    good=["from pathlib import Path\nPath('a').read_text(encoding='utf-8')", "from pathlib import Path\nPath('a').write_text('x', 'utf-8')"],
)
def text_needs_encoding(use: Use) -> Iterator[str]:
    """Bans reading or writing a text file without naming its encoding."""
    position = 0 if use.name.endswith("read_text") else 1
    positional = [a for a in use.arguments if a.keyword is None]
    if len(positional) <= position and not any(a.keyword == "encoding" for a in use.arguments):
        yield "no encoding is given, so the result depends on the platform"
