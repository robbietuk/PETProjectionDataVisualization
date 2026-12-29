# SPDX-License-Identifier: Apache-2.0
"""The two files of a release from which the app fetches only what has changed (see ``updater/parts.py``), used by
``build_app.py --installer``. Windows and Linux: on macOS a replaced file would break the app's signature."""

from __future__ import annotations

import json
import lzma
import os
import sys
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

from pet_projection_data_visualization.updater import update_install
from pet_projection_data_visualization.updater.parts import FORMAT, AppFile, sha256


def _app_files(bundle: Path) -> Iterator[tuple[AppFile, Path]]:
    for path in sorted(bundle.rglob("*")):
        name = path.relative_to(bundle).as_posix()
        if path.is_symlink():
            if path.is_dir():
                raise SystemExit(f"{name} is a link to a folder, which an update cannot make")
            yield AppFile(name, link=path.readlink().as_posix()), path
        elif path.is_file():
            runs = sys.platform != "win32" and os.access(path, os.X_OK)
            yield AppFile(name, sha256(path), path.stat().st_size, executable=runs), path


def _packed(entry: tuple[AppFile, Path]) -> bytes:
    file, path = entry
    return b"" if file.link else lzma.compress(path.read_bytes(), preset=6)


def build(bundle: Path, installer: Path, version: str, dist: Path) -> tuple[Path, Path]:
    """Write the list and the pack of the app in ``bundle``. ``installer`` is the small one, without the app in it."""
    listed, pack = (dist / name for name in update_install.parts_names(version.split("+")[0]))
    entries = [*_app_files(bundle), (AppFile(installer.name, sha256(installer), installer.stat().st_size), installer)]
    files: list[AppFile] = []
    with pack.open("wb") as out, ThreadPoolExecutor(os.cpu_count()) as pool:
        packed = pool.map(_packed, entries)
        for (file, _), data in zip(entries, packed, strict=True):
            files.append(file if file.link else replace(file, offset=out.tell(), length=len(data)))
            out.write(data)
    *app, small = files
    text = json.dumps({"format": FORMAT, "installer": asdict(small), "files": [asdict(f) for f in app]}, indent=0)
    listed.write_text(text, encoding="utf-8")
    return listed, pack
