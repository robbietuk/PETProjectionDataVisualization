# SPDX-License-Identifier: Apache-2.0
"""This project's own guardlint rules, written from review comments that came back."""

from collections.abc import Iterator

from guardlint import Use, rule

_IMPORT = "from pathlib import Path\n"


@rule(
    uses=["pathlib.Path.read_text", "pathlib.Path.write_text"],
    help='Pass encoding="utf-8". Without it Windows uses cp1252, and the first non-ASCII character breaks there.',
    bad=[
        _IMPORT + "Path('a').read_text()",
        _IMPORT + "Path('a').read_text(errors='strict')",
        _IMPORT + "Path('a').read_text(encoding=None)",
        _IMPORT + "Path('a').write_text('x')",
        _IMPORT + "Path('a').write_text('x', None)",
    ],
    good=[
        _IMPORT + "Path('a').read_text(encoding='utf-8')",
        _IMPORT + "Path('a').read_text('utf-8')",
        _IMPORT + "Path('a').write_text('x', encoding='utf-8')",
        _IMPORT + "Path('a').write_text('x', 'utf-8')",
        _IMPORT + "def f(*args, **options):\n    Path('a').write_text(*args)\n    Path('a').read_text(**options)",
    ],
)
def text_needs_encoding(use: Use) -> Iterator[str]:
    """Bans reading or writing a text file without naming its encoding."""
    if any(a.keyword is None and a.text.startswith("*") for a in use.arguments):
        return  # *args or **options may hold the encoding
    position = 0 if use.name.endswith("read_text") else 1
    positional = [a.text for a in use.arguments if a.keyword is None]
    named = [a.text for a in use.arguments if a.keyword == "encoding"]
    if (positional[position : position + 1] or named or ["None"])[0] == "None":
        yield "no encoding is given, so the result depends on the platform"
