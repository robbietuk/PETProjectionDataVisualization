# SPDX-License-Identifier: Apache-2.0
"""An update that takes only the files that have changed: the list and the pack, without the network."""

import json
import os
import sys
from collections.abc import Callable
from dataclasses import asdict, replace
from pathlib import Path
from types import ModuleType

import pytest

from helpers import load_script
from pet_projection_data_visualization.updater import parts, update_install
from pet_projection_data_visualization.updater.parts import AppFile, FileList, Span

PROGRAM = "viewer"
LINKS = sys.platform != "win32"


def _app(folder: Path, **changes: bytes) -> Path:
    """A small app. ``changes``: other contents, by the first letter of the file's name."""
    contents = {
        PROGRAM: b"program",
        "_internal/qt.so": os.urandom(300_000),
        "_internal/maths.so": b"maths" * 1000,
        "_internal/stir/_stir.so": b"stir",
        "etc/empty": b"",
    }
    for name, content in contents.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(changes.get(path.name[0], content))
    (folder / PROGRAM).chmod(0o755)
    if LINKS:
        (folder / "_internal/libqt.so").symlink_to("qt.so")
    return folder


Release = tuple[FileList, Path]


@pytest.fixture
def make_release(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Path], Release]:
    monkeypatch.syspath_prepend("packaging")
    make_parts: ModuleType = load_script("make_parts", "packaging")

    def make(app: Path) -> Release:
        installer = tmp_path / "small.sh"
        installer.write_text("install", encoding="utf-8")
        listed, pack = make_parts.build(app, installer, "2027.1.0+local", tmp_path)
        assert (listed.name, pack.name) == update_install.parts_names("2027.1.0")
        return parts.read_list(listed.read_bytes()), pack

    return make


def _fetch(pack: Path, spans: list[Span], to: Path) -> Path:
    content = pack.read_bytes()
    to.write_bytes(b"".join(content[s.start : s.end] for s in spans))
    return to


def test_the_new_version_is_made_of_the_old_one_and_what_was_fetched(make_release, tmp_path: Path):
    old, new = _app(tmp_path / "old"), _app(tmp_path / "new", v=b"new program", m=b"new maths" * 9)
    (new / "_internal/qt.so").write_bytes((old / "_internal/qt.so").read_bytes())
    (old / "_internal/dropped.so").touch()
    wanted, pack = make_release(new)
    missing = parts.changed(wanted, old)
    assert {f.path for f in missing} == {PROGRAM, "_internal/maths.so"}
    assert [f.path for f in parts.libraries(missing, PROGRAM)] == ["_internal/maths.so"]
    spans = parts.spans([*missing, wanted.installer])
    fetched = _fetch(pack, spans, tmp_path / "fetched")
    assert fetched.stat().st_size < 2000 < pack.stat().st_size  # without Qt
    staging = tmp_path / "staging"
    (staging / "left").mkdir(parents=True)
    parts.assemble(wanted, missing, old, staging, lambda f, to: parts.extract(f, fetched, spans, to))
    assert parts.changed(wanted, staging) == []
    made = {p.relative_to(staging).as_posix() for p in staging.rglob("*") if not p.is_dir()}
    assert made == {f.path for f in wanted.files}
    assert parts.changed(wanted, old) == missing  # the old version is as it was


def test_only_a_new_stir_counts_as_one(make_release, tmp_path: Path):
    wanted, _ = make_release(_app(tmp_path / "new"))
    assert not parts.changes_stir(f for f in wanted.files if "stir" not in f.path)
    assert parts.changes_stir(parts.changed(wanted, _app(tmp_path / "old", _=b"another STIR")))


@pytest.mark.skipif(not LINKS, reason="Windows has neither")
def test_links_and_the_right_to_run_belong_to_a_file(make_release, tmp_path: Path):
    app = _app(tmp_path / "app")
    wanted, _ = make_release(app)
    assert parts.changed(wanted, app) == []
    (app / PROGRAM).chmod(0o644)
    (app / "_internal/libqt.so").unlink()
    (app / "_internal/libqt.so").symlink_to("maths.so")
    assert {f.path for f in parts.changed(wanted, app)} == {PROGRAM, "_internal/libqt.so"}


def test_what_goes_wrong_leaves_nothing_behind(make_release, tmp_path: Path):
    app, staging = _app(tmp_path / "app"), tmp_path / "staging"
    wanted, pack = make_release(app)
    everything = [Span(0, pack.stat().st_size)]

    def assemble(missing: list[AppFile], stopped: bool = False) -> None:
        def unpack(file: AppFile, to: Path) -> None:
            parts.extract(file, pack, everything, to)

        parts.assemble(wanted, missing, app, staging, unpack, lambda: stopped)

    with pytest.raises(parts.Stopped):
        assemble([], stopped=True)
    assert not staging.exists()
    content = pack.read_bytes()
    one_byte = content[:200_000] + bytes([content[200_000] ^ 1]) + content[200_001:]
    for damaged in (content[:100], b"x" * len(content), one_byte):
        pack.write_bytes(damaged)
        with pytest.raises(OSError, match="damaged"):
            assemble(list(wanted.files))
        assert not staging.exists()
    (app / "_internal/maths.so").write_bytes(b"changed since")
    with pytest.raises(OSError, match="has changed"):
        assemble([])
    assert not staging.exists()


def test_another_viewer_at_the_same_update_does_no_harm(make_release, tmp_path: Path):
    app, staging = _app(tmp_path / "app"), tmp_path / "staging"
    wanted, pack = make_release(app)
    everything = [Span(0, pack.stat().st_size)]
    unpacked: list[str] = []

    def unpack(file: AppFile, to: Path) -> None:
        parts.extract(file, pack, everything, to)
        unpacked.append(file.path)
        if len(unpacked) == 3:  # now the other one begins, and is cancelled after its first file
            with pytest.raises(parts.Stopped):
                parts.assemble(wanted, wanted.files, app, staging, unpack, lambda: len(unpacked) > 3)

    parts.assemble(wanted, wanted.files, app, staging, unpack)
    assert parts.changed(wanted, staging) == []
    assert not list(tmp_path.glob("staging-*"))


def test_a_file_that_exists_is_never_written_to(make_release, tmp_path: Path):
    app = _app(tmp_path / "app")
    wanted, pack = make_release(app)
    with pytest.raises(FileExistsError):
        parts.extract(wanted.files[0], pack, [Span(0, pack.stat().st_size)], app / wanted.files[0].path)


def test_files_near_each_other_are_fetched_together():
    files = [AppFile(str(at), offset=at, length=10) for at in (900_000, 0, 10, 5000)]
    assert parts.spans([*files, AppFile("link", link="0")]) == [Span(0, 5010), Span(900_000, 900_010)]
    with pytest.raises(OSError, match="not downloaded"):
        parts.extract(files[0], Path("none"), [Span(0, 5010)], Path("none"))


GOOD = {"format": 1, "installer": asdict(AppFile("a")), "files": [asdict(AppFile("a"))]}


@pytest.mark.parametrize(
    "bad",
    [
        "{",
        "[]",
        json.dumps({**GOOD, "format": 2}),
        json.dumps({**GOOD, "files": []}),
        json.dumps({**GOOD, "installer": None}),
        json.dumps({**GOOD, "files": [{"path": "a", "colour": "red"}]}),
        json.dumps({**GOOD, "files": [{"path": "a", "size": "1"}]}),
        *(json.dumps({**GOOD, "files": [{"path": p}]}) for p in ("", "/etc/x", "../x", "a/../../x", "..\\x", "C:x")),
    ],
)
def test_a_list_that_makes_no_sense_is_refused(bad: str):
    assert parts.read_list(json.dumps(GOOD).encode()).files == (AppFile("a"),)
    with pytest.raises(OSError, match="list of files"):
        parts.read_list(bad.encode())


def test_the_list_keeps_every_detail():
    file = AppFile("a/b", "f0", 3, 4, 5, executable=True)
    text = json.dumps({**GOOD, "files": [asdict(file), asdict(replace(file, link="c"))]})
    assert parts.read_list(text.encode()).files == (file, replace(file, link="c"))
