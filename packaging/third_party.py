# SPDX-License-Identifier: Apache-2.0
"""Third-party licence notices for the frozen app (imported by the PyInstaller spec).

Every file PyInstaller puts in the bundle is traced back to the conda package that installed it
(``<prefix>/conda-meta/*.json``). For each of those packages the licence files that conda-forge ships
in ``info/licenses`` (found through ``extracted_package_dir``, the package cache) are bundled under
``licenses/<package>/``. ``licenses/THIRD_PARTY.txt`` lists the package, version, SPDX licence,
home page and the exact conda-forge archive it came from. Texts that conda-forge leaves out come from
``packaging/licenses/`` (see ``_KEPT`` and ``_REFERS_TO``); the build fails when a package has no text at all.
The viewer's own LICENSE and NOTICE go directly in ``licenses/``. The source code of every package
is available from conda-forge (github.com/conda-forge/<feedstock>) and the upstream home page.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path
from typing import TypedDict

ROOT = Path(__file__).resolve().parents[1]

# Whole licences in packaging/licenses/, for packages that ship no text (GCC's libraries and SQLite). Only texts that
# are the same for every package: not MIT or BSD, which name the copyright holder.
_KEPT = {
    "GPL-3.0-only": "GPL-3.0-only.txt",
    "GCC-exception-3.1": "GCC-exception-3.1.txt",
    "blessing": "blessing.txt",
}
# Texts in packaging/licenses/ that a licence, or a package's own licence file, refers to: added to what the package
# ships. The keys are SPDX identifiers or package names. STIR's LICENSE.txt (the PARAPET licence is only STIR's) names
# three licences without their texts; LGPL-3.0 is a set of additions to GPL-3.0 and asks for a copy of both.
_REFERS_TO = {
    "LicenseRef-PARAPET-license": ("Apache-2.0.txt", "PARAPET-license.txt", "LGPL-2.1-only.txt"),
    "LGPL-3.0-only": ("GPL-3.0-only.txt",),
    "LGPL-3.0-or-later": ("GPL-3.0-only.txt",),
    "graphite2": ("LGPL-2.1-only.txt",),
    "pcre2": ("PCRE2-LICENCE.md",),
}


class _CondaRecord(TypedDict, total=False):
    """The fields used from a ``conda-meta/<package>.json`` file."""

    name: str
    version: str
    license: str
    url: str
    fn: str
    files: list[str]
    extracted_package_dir: str


class _About(TypedDict, total=False):
    """The fields used from a package's ``info/about.json``."""

    license: str
    home: str
    dev_url: str


def _owners(prefix: Path) -> tuple[dict[str, _CondaRecord], dict[str, str]]:
    records: dict[str, _CondaRecord] = {}
    owner: dict[str, str] = {}
    for meta in sorted((prefix / "conda-meta").glob("*.json")):
        try:
            rec: _CondaRecord = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        name = rec.get("name")
        if not name:
            continue
        records[name] = rec
        for f in rec.get("files", []):
            owner[os.path.normcase(os.path.normpath(f))] = name
    return records, owner


def _relative(path: str, prefixes: list[str]) -> str | None:
    # both the path as given and with links followed, so Path.resolve() can't replace abspath
    for candidate in {
        os.path.normcase(os.path.abspath(path)),  # noqa: PTH100 - see above
        os.path.normcase(os.path.realpath(path)),
    }:
        for prefix in prefixes:
            if candidate.startswith(prefix + os.sep):
                return candidate[len(prefix) + 1 :]
    return None


def _kept_texts(package: str, licence: str, ships_text: bool) -> list[str]:
    """The files of packaging/licenses/ to add for a package with this SPDX expression. None when it ships no text
    and they do not cover its whole licence."""
    names = [w for w in re.findall(r"[\w.+-]+", licence) if w not in {"AND", "OR", "WITH"}]
    if ships_text:
        return [text for n in (package, *names) for text in _REFERS_TO.get(n, ())]
    return [_KEPT[n] for n in names] if all(n in _KEPT for n in names) else []


def license_datas(
    prefix: str | os.PathLike[str],
    sources: list[str],
    work_dir: str | os.PathLike[str],
    extra: tuple[str, ...] = ("python",),
) -> list[tuple[str, str, str]]:
    """TOC entries ``(dest, src, "DATA")`` with the licences of the conda packages that own ``sources``
    (plus ``extra`` packages, e.g. the interpreter), the viewer's own LICENSE and NOTICE, and a generated
    THIRD_PARTY.txt. Stops the build when a package has no licence text."""
    prefix = Path(prefix)
    records, owner = _owners(prefix)
    roots = sorted({os.path.normcase(str(prefix.absolute())), os.path.normcase(os.path.realpath(prefix))})
    used = {n for n in extra if n in records}
    for src in sources:
        rel = _relative(src, roots)
        if rel is not None and rel in owner:
            used.add(owner[rel])

    toc = [(f"licenses/{name}", str(ROOT / name), "DATA") for name in ("LICENSE", "NOTICE")]
    missing: list[str] = []
    lines = ["Third-party software in this bundle (from conda-forge)", "=" * 56, ""]
    for name in sorted(used):
        rec = records[name]
        pkg_dir = Path(rec.get("extracted_package_dir") or "")
        about: _About = {}
        with contextlib.suppress(OSError, ValueError):
            about = json.loads((pkg_dir / "info" / "about.json").read_text(encoding="utf-8"))
        files: list[str] = []
        lic_dir = pkg_dir / "info" / "licenses"
        if lic_dir.is_dir():
            for f in sorted(p for p in lic_dir.rglob("*") if p.is_file()):
                dest = f"licenses/{name}/{f.relative_to(lic_dir).as_posix()}"
                toc.append((dest, str(f), "DATA"))
                files.append(dest)
        licence = rec.get("license") or about.get("license") or ""
        for text in _kept_texts(name, licence, ships_text=bool(files)):
            dest = f"licenses/{name}/{text}"
            if dest not in files:
                toc.append((dest, str(ROOT / "packaging" / "licenses" / text), "DATA"))
                files.append(dest)
        if not files:
            missing.append(f"{name} {rec.get('version', '?')} ({licence or 'unknown licence'})")
        lines += [
            f"{name} {rec.get('version', '?')}",
            f"  licence: {licence or 'see licence files'}",
            f"  home:    {about.get('home') or about.get('dev_url') or '-'}",
            f"  package: {rec.get('url') or rec.get('fn') or '-'}",
            "  files:   " + ", ".join(files),
            "",
        ]
    if missing:
        raise SystemExit(
            f"no licence text for: {', '.join(missing)}. The texts come from the conda package cache: if it was "
            "emptied, make the environment again. If a package ships none, see _KEPT in packaging/third_party.py."
        )
    out = Path(work_dir) / "THIRD_PARTY.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    toc.append(("licenses/THIRD_PARTY.txt", str(out), "DATA"))
    return toc
