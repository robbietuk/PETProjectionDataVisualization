# SPDX-License-Identifier: Apache-2.0
"""An update that downloads only the files that have changed. No Qt, no network.

Beside its installers, a release has two files for each system, written by ``packaging/make_parts.py``:

    ...-files.json  every file of the app, with its SHA-256 and where it lies in the second file
    ...-files.pack  the compressed files one after the other, so that some can be downloaded without the others

The app compares its own files with that list. The new version is then put together beside the old one from the files
that stay and those downloaded, and is byte for byte what the installer would install: no library meets another version
than the one it was built and tested with. A small installer, also in the pack, then lets the two change places.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import lzma
import os
import secrets
import shutil
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import cast

FORMAT = 1  # an app that finds another number in the list takes the installer
STIR = ("_internal/stir/", "_internal/stir_config/")
# besides the program, which holds the Python code: these change with it, or with any library's version
_NOT_LIBRARIES = ("_internal/base_library.zip", "_internal/ci_smoke.py", "_internal/licenses/")
_GAP = 200_000  # bytes: files nearer to each other in the pack are fetched with what lies between them
_BLOCK = 1 << 20


@dataclass(frozen=True)
class AppFile:
    """One file of the app, its name relative to the app's folder. A ``link`` has a target and no content."""

    path: str
    sha256: str = ""
    size: int = 0
    offset: int = 0  # in the pack
    length: int = 0  # in the pack, compressed
    executable: bool = False
    link: str = ""


@dataclass(frozen=True)
class FileList:
    installer: AppFile
    files: tuple[AppFile, ...]


@dataclass(frozen=True)
class Span:
    """The bytes of the pack from ``start`` up to, but without, ``end``."""

    start: int
    end: int


class Stopped(Exception):
    """The download was cancelled."""


# ---- the list ----------------------------------------------------------------------------------------------------
def _app_file(entry: object) -> AppFile:
    if not isinstance(entry, dict):
        raise OSError("the list of files is damaged")
    try:
        file = AppFile(**cast(dict[str, object], entry))  # pyrefly: ignore[bad-argument-type] checked below
    except TypeError as exc:
        raise OSError("the list of files is damaged") from exc
    texts, numbers = (file.path, file.sha256, file.link), (file.size, file.offset, file.length)
    if not all(isinstance(t, str) for t in texts) or not all(type(n) is int and n >= 0 for n in numbers):
        raise OSError("the list of files is damaged")
    name = PurePosixPath(file.path)
    if not name.parts or name.is_absolute() or ".." in name.parts or "\\" in file.path or ":" in file.path:
        raise OSError(f"the list of files has a file outside the app: {file.path}")
    return file


def read_list(text: bytes) -> FileList:
    """Raises ``OSError`` for a list that this version of the app cannot use."""
    try:
        found = cast(object, json.loads(text))
    except ValueError as exc:
        raise OSError("the list of files is damaged") from exc
    values = cast(dict[str, object], found) if isinstance(found, dict) else {}
    if values.get("format") != FORMAT:
        raise OSError("the list of files is of a kind that this version does not know")
    files = values.get("files")
    if not isinstance(files, list) or not files:
        raise OSError("the list of files is empty")
    return FileList(_app_file(values.get("installer")), tuple(_app_file(f) for f in cast(list[object], files)))


# ---- what to download --------------------------------------------------------------------------------------------
def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _is_there(folder: Path, file: AppFile) -> bool:
    path = folder / file.path
    try:
        if file.link:
            return path.is_symlink() and path.readlink().as_posix() == file.link
        if path.is_symlink() or path.stat().st_size != file.size or sha256(path) != file.sha256:
            return False
        return sys.platform == "win32" or not file.executable or os.access(path, os.X_OK)
    except OSError:  # guardlint: ignore[exceptions/no-silent-fallback] then it is downloaded
        return False


def changed(wanted: FileList, folder: Path) -> list[AppFile]:
    """The files that the app in ``folder`` lacks or has with another content. Reads the whole app: one or two
    seconds."""
    return [file for file in wanted.files if not _is_there(folder, file)]


def changes_stir(files: Iterable[AppFile]) -> bool:
    return any(file.path.startswith(STIR) for file in files)


def libraries(files: Iterable[AppFile], program: str) -> list[AppFile]:
    """Those of ``files`` that belong to a library: Qt, numpy and its maths, HDF5 and so on."""
    return [file for file in files if file.path != program and not file.path.startswith(_NOT_LIBRARIES)]


def spans(files: Iterable[AppFile]) -> list[Span]:
    """What to fetch of the pack to have ``files``: few pieces, as each is a request of its own."""
    found: list[Span] = []
    for file in sorted((f for f in files if f.length), key=lambda f: f.offset):
        end = file.offset + file.length
        if found and file.offset - found[-1].end <= _GAP:
            found[-1] = Span(found[-1].start, max(end, found[-1].end))
        else:
            found.append(Span(file.offset, end))
    return found


# ---- putting the new version together ----------------------------------------------------------------------------
def extract(file: AppFile, pack: Path, fetched: Sequence[Span], target: Path) -> None:
    """Unpack ``file`` to ``target``, which must not exist: it could be a second name of a file of the old version.
    ``pack`` has only the ``fetched`` pieces, one after the other."""
    before = 0
    for span in fetched:
        if span.start <= file.offset and file.offset + file.length <= span.end:
            break
        before += span.end - span.start
    else:
        raise OSError(f"{file.path} was not downloaded")
    unpacker, digest = lzma.LZMADecompressor(lzma.FORMAT_XZ), hashlib.sha256()
    left = file.length
    with pack.open("rb") as source, target.open("xb") as out:
        source.seek(before + file.offset - span.start)
        while left > 0 and (block := source.read(min(left, _BLOCK))):
            left -= len(block)
            try:
                data = unpacker.decompress(block)
            except (lzma.LZMAError, EOFError) as exc:
                raise OSError(f"the downloaded {file.path} is damaged") from exc
            digest.update(data)
            out.write(data)
    if digest.hexdigest() != file.sha256:
        raise OSError(f"the downloaded {file.path} is damaged")
    if sys.platform != "win32":
        target.chmod(0o755 if file.executable else 0o644)


def _take_over(source: Path, target: Path) -> None:
    """The file of the old version, for the new one: as a second name for it where that works. Not on Windows, which
    would not delete that name while the viewer has the library loaded."""
    if sys.platform != "win32":
        with contextlib.suppress(OSError):  # a file system without such links
            os.link(source, target)
            return
    shutil.copy2(source, target)


def assemble(
    wanted: FileList,
    missing: Iterable[AppFile],
    old: Path,
    new: Path,
    unpack: Callable[[AppFile, Path], None],
    stopped: Callable[[], bool] = lambda: False,
) -> None:
    """Make the version ``wanted`` in the folder ``new``: the ``missing`` files with ``unpack``, the others from the
    folder ``old``. It gets the name ``new`` only when it is complete, as another viewer may do the same at this moment.
    Raises ``OSError``, or ``Stopped`` once ``stopped`` says so, and leaves nothing behind then."""
    fetched = {file.path for file in missing}
    building = new.with_name(f"{new.name}-{secrets.token_hex(4)}")
    try:
        building.mkdir()
        for file in wanted.files:
            if stopped():
                raise Stopped
            target = building / file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            if file.link:
                target.symlink_to(file.link)
            elif file.path in fetched:
                unpack(file, target)
            else:
                _take_over(old / file.path, target)
                if sha256(target) != file.sha256:  # another program wrote to it meanwhile
                    raise OSError(f"{file.path} has changed")
        if stopped():
            raise Stopped
        remove(new)
        _rename(building, new)
    except BaseException:
        shutil.rmtree(building, ignore_errors=True)
        raise


def _rename(folder: Path, name: Path) -> None:
    """A virus scanner may hold a new file for a moment, and Windows then refuses: try for five seconds."""
    for _ in range(10):
        with contextlib.suppress(PermissionError):
            folder.rename(name)
            return
        time.sleep(0.5)
    folder.rename(name)


def remove(folder: Path) -> None:
    """Delete a folder that ``assemble`` made. It loses its name first, so that nobody finds a part of it there. What
    cannot be deleted now is left for a later start (``update_install.remove_old_downloads``)."""
    if folder.exists():
        nameless = folder.with_name(f"{folder.name}-{secrets.token_hex(4)}")
        folder.rename(nameless)
        shutil.rmtree(nameless, ignore_errors=True)
