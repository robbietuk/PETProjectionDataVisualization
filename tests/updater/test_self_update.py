# SPDX-License-Identifier: Apache-2.0
"""The check for a new release and the download of its installer, from a server on this computer instead of GitHub."""

import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtCore, QtWidgets

from helpers import load_script
from pet_projection_data_visualization.updater import self_update, update_install
from pet_projection_data_visualization.updater.self_update import REPOSITORY, SelfUpdate, asset_in, tag_in

INSTALLER = bytes(range(256)) * 4000
NAME = update_install.installer_name("2027.1.0")


class Site:
    """What the server answers."""

    def __init__(self) -> None:
        self.latest = f"/{REPOSITORY}/releases/tag/v2027.1.0"
        self.digest = f"sha256:{hashlib.sha256(INSTALLER).hexdigest()}"
        self.size = len(INSTALLER)
        self.slow = False  # only a part of the installer arrives, until ``end``
        self.end = threading.Event()
        self.files: dict[str, bytes] = {}  # besides the installer
        self.asked: list[str] = []
        self.pieces = True  # sends a part of a file when asked to
        self.address = ""


@pytest.fixture
def site(monkeypatch: pytest.MonkeyPatch) -> Iterator[Site]:
    answers = Site()

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, body: bytes, slow: bool = False) -> None:
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command == "GET":
                half = len(body) // 2
                self.wfile.write(body[:half])
                if slow:
                    answers.end.wait(30)
                self.wfile.write(body[half:])

        def _answer_file(self, content: bytes) -> None:
            piece = self.headers.get("Range")
            if piece and answers.pieces:
                first, last = map(int, piece.removeprefix("bytes=").split("-"))
                content = content[first : last + 1]
            self.send_response(206 if piece and answers.pieces else 200)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            name = self.path.rpartition("/")[2]
            answers.asked.append(name)
            if name in answers.files:
                self._answer_file(answers.files[name])
                return
            if self.path == f"/{REPOSITORY}/releases/latest":
                self.send_response(302)
                self.send_header("Location", answers.latest)
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif self.path == f"/repos/{REPOSITORY}/releases/tags/v2027.1.0":
                assets = [{"name": NAME, "size": answers.size, "digest": answers.digest}]
                for file, content in answers.files.items():
                    digest = f"sha256:{hashlib.sha256(content).hexdigest()}"
                    assets.append({"name": file, "size": len(content), "digest": digest})
                self._answer(json.dumps({"assets": assets}).encode())
            elif self.path == f"/{REPOSITORY}/releases/download/v2027.1.0/{NAME}":
                self._answer(INSTALLER, answers.slow)
            elif "/tag/" in self.path or self.path.endswith("/releases"):
                self._answer(b"page")
            else:
                self.send_error(404)

        def log_message(self, format: str, *args: object) -> None:
            pass

    monkeypatch.setattr(urllib.request, "getproxies", dict)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
    answers.address = f"http://127.0.0.1:{server.server_port}"
    yield answers
    answers.end.set()
    server.shutdown()
    server.server_close()


@pytest.fixture
def update(site: Site, tmp_path: Path) -> Iterator[SelfUpdate]:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = SelfUpdate(Path(sys.executable), tmp_path / "update", web=site.address, api=site.address)
    yield made
    made.cancel_download()
    made.deleteLater()
    app.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def _until(done: Callable[[], object], seconds: float = 20) -> None:
    end = time.monotonic() + seconds
    while not done():
        assert time.monotonic() < end, "no answer"
        QtCore.QCoreApplication.processEvents()
        time.sleep(0.002)


def _latest(update: SelfUpdate) -> str | None:
    answers: list[str | None] = []
    update.ask_latest(answers.append)
    assert not answers  # later, not at once
    _until(lambda: answers)
    return answers[0]


def _downloaded(update: SelfUpdate) -> tuple[str | None, list[tuple[int, int]]]:
    seen: list[tuple[int, int]] = []
    answers: list[str | None] = []
    update.download("2027.1.0", lambda got, size: seen.append((got, size)), answers.append)
    _until(lambda: answers)
    return answers[0], seen


def test_the_newest_release_is_read_from_the_address_it_leads_to(site: Site, update: SelfUpdate):
    assert _latest(update) == "v2027.1.0"
    site.latest = f"/{REPOSITORY}/releases"  # what GitHub does without a release
    assert _latest(update) is None
    site.latest = "/nowhere"
    assert _latest(update) is None


def test_only_a_release_on_github_has_a_tag():
    assert tag_in("https://github.com/a/b/releases/tag/v1") == "v1"
    for other in ("https://github.com.example.org/a/b/releases/tag/v1", "http://github.com/a/b/releases/tag/v1"):
        assert tag_in(other) is None


def test_a_checked_installer_is_started_and_not_downloaded_twice(
    update: SelfUpdate, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    problem, seen = _downloaded(update)
    assert problem is None and seen[-1] == (len(INSTALLER), len(INSTALLER))
    started: list[Path] = []
    monkeypatch.setattr(self_update.update_install, "start", lambda path, *_: started.append(path))
    update.start_installer()
    assert started[0].name == NAME and started[0].read_bytes() == INSTALLER
    assert started[0].parent == tmp_path / "update"
    update.cancel_download()  # the window closes
    assert [p.name for p in (tmp_path / "update").iterdir()] == [NAME]
    problem, seen = _downloaded(update)
    assert problem is None and not seen  # it was there
    started[0].write_bytes(INSTALLER[::-1])  # damaged since
    problem, seen = _downloaded(update)
    assert problem is None and seen and started[0].read_bytes() == INSTALLER


def test_a_damaged_or_undescribed_installer_is_refused_and_deleted(site: Site, update: SelfUpdate, tmp_path: Path):
    good_digest, good_size = site.digest, site.size
    for digest, size in (("sha256:" + "0" * 64, good_size), (good_digest, good_size + 1), (good_digest, 5), ("", 5)):
        site.digest, site.size = digest, size
        problem, _ = _downloaded(update)
        assert problem
        with pytest.raises(OSError, match="no installer"):
            update.start_installer()
        assert not [p for p in tmp_path.rglob("*") if p.is_file()]


def test_a_cancelled_download_leaves_nothing_and_does_not_answer(site: Site, update: SelfUpdate, tmp_path: Path):
    site.slow = True
    seen: list[tuple[int, int]] = []
    answers: list[str | None] = []
    update.download("2027.1.0", lambda got, size: seen.append((got, size)), answers.append)
    _until(lambda: seen)
    update.cancel_download()
    assert not [p for p in tmp_path.rglob("*") if p.is_file()]
    site.end.set()
    for _ in range(50):
        QtCore.QCoreApplication.processEvents()
        time.sleep(0.002)
    assert not answers


# ---- only what has changed ---------------------------------------------------------------------------------------
LISTED, PACK = update_install.parts_names("2027.1.0")


@pytest.fixture
def installed(site: Site, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[SelfUpdate]:
    """An installed app, and a release in which only its program and one library differ."""
    monkeypatch.syspath_prepend("packaging")
    monkeypatch.setattr(SelfUpdate, "can_install", True)
    name = "PETProjectionDataVisualization"
    apps = [tmp_path / "opt" / name, tmp_path / "new" / name]
    for app, version in zip(apps, (b"old", b"new"), strict=True):
        contents = {
            name: version,
            "_internal/a.so": b"same" * 9,
            "_internal/z.so": version * 5,
            "_internal/stir/s": b"s",
        }
        for file, content in contents.items():
            (app / file).parent.mkdir(parents=True, exist_ok=True)
            (app / file).write_bytes(content)
    small = tmp_path / "small.sh"
    small.write_text("the small installer", encoding="utf-8")
    for path in load_script("make_parts", "packaging").build(apps[1], small, "2027.1.0", tmp_path):
        site.files[path.name] = path.read_bytes()
    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    made = SelfUpdate(apps[0] / name, tmp_path / "update", web=site.address, api=site.address)
    yield made
    made.cancel_download()
    made.deleteLater()


def _look(update: SelfUpdate) -> tuple[int, int, bool]:
    found: list[tuple[int, int, bool]] = []
    update.look_at("2027.1.0", lambda size, libraries, whole: found.append((size, libraries, whole)))
    _until(lambda: found)
    return found[0]


def test_only_what_has_changed_is_downloaded(
    site: Site, installed: SelfUpdate, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    size, libraries, whole = _look(installed)
    assert not whole and 0 < libraries < size < len(INSTALLER)
    problem, seen = _downloaded(installed)
    assert problem is None and seen[-1] == (size, size)
    assert NAME not in site.asked and site.asked.count(LISTED) == 1  # it is not looked at twice
    started: list[Path] = []
    monkeypatch.setattr(self_update.update_install, "start", lambda path, *_: started.append(path))
    installed.start_installer()
    assert started[0].read_text(encoding="utf-8") == "the small installer"
    program = tmp_path / "opt" / "PETProjectionDataVisualization" / "PETProjectionDataVisualization"
    staging = update_install.staging_folder(program)
    assert (staging / program.name).read_bytes() == b"new" and program.read_bytes() == b"old"
    assert (staging / "_internal/a.so").read_bytes() == b"same" * 9
    assert not list((tmp_path / "update").glob("*.p*"))  # the pack is not kept
    (staging / program.name).unlink()
    with pytest.raises(OSError, match="gone"):
        installed.start_installer()


@pytest.mark.parametrize("trouble", ["no pieces", "damaged pack", "damaged list", "new STIR", "no list", "asked for"])
def test_the_whole_installer_is_the_way_out(site: Site, installed: SelfUpdate, trouble: str, tmp_path: Path):
    if trouble == "no pieces":
        site.pieces = False
    elif trouble == "damaged pack":
        site.files[PACK] = bytes(len(site.files[PACK]))
    elif trouble == "damaged list":
        site.files[LISTED] = b"{}"
    elif trouble == "new STIR":
        (tmp_path / "opt/PETProjectionDataVisualization/_internal/stir/s").write_bytes(b"older")
    elif trouble == "no list":
        site.files.clear()
    if trouble in {"damaged list", "new STIR", "no list"}:
        assert _look(installed) == (len(INSTALLER), 0, True)
    seen: list[tuple[int, int]] = []
    answers: list[str | None] = []
    installed.download(
        "2027.1.0", lambda got, size: seen.append((got, size)), answers.append, whole=trouble == "asked for"
    )
    _until(lambda: answers)
    assert answers == [None] and seen[-1] == (len(INSTALLER), len(INSTALLER))
    assert (tmp_path / "update" / NAME).read_bytes() == INSTALLER
    assert not (tmp_path / "opt/.PETProjectionDataVisualization.update").exists()


def test_a_cancelled_small_download_leaves_nothing(installed: SelfUpdate, tmp_path: Path):
    answers: list[str | None] = []
    installed.download("2027.1.0", lambda *_: installed.cancel_download(), answers.append)
    end = time.monotonic() + 1
    while time.monotonic() < end:
        QtCore.QCoreApplication.processEvents()
        time.sleep(0.002)
    assert not answers and not list((tmp_path / "update").iterdir())


def _process_events(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QtCore.QCoreApplication.processEvents()
        time.sleep(0.002)


@pytest.mark.parametrize("when", ["before the files", "after the files"])
def test_a_small_update_can_be_cancelled_while_it_is_put_together(
    when: str, installed: SelfUpdate, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    assemble, reached, go = self_update.parts.assemble, threading.Event(), threading.Event()

    def slow(*args: object) -> None:
        if when == "after the files":
            assemble(*args)  # pyrefly: ignore[bad-argument-type] passed on as they are
        reached.set()
        go.wait(20)
        if when == "before the files":
            assemble(*args)  # pyrefly: ignore[bad-argument-type] passed on as they are

    monkeypatch.setattr(self_update.parts, "assemble", slow)
    answers: list[str | None] = []
    installed.download("2027.1.0", lambda *_: None, answers.append)
    _until(reached.is_set)
    _process_events(0.1)  # Qt deletes the finished reply
    installed.cancel_download()
    go.set()
    _process_events(0.5)
    assert not answers and not list((tmp_path / "opt").glob(".*"))


@pytest.mark.parametrize("cancel", [True, False])
def test_a_lost_connection_leads_to_the_whole_installer_or_a_cancel(
    cancel: bool, site: Site, installed: SelfUpdate, monkeypatch: pytest.MonkeyPatch
):
    _look(installed)
    address = installed._address
    asked_again: list[bool] = []

    def refused(version: str, name: str) -> str:
        return "http://127.0.0.1:9/x" if name == PACK else address(version, name)

    def out_of_reach(version: str, found: Callable[..., None], failed: Callable[[str], None]) -> None:
        asked_again.append(True)
        QtCore.QTimer.singleShot(200, installed, lambda: failed("no answer"))

    monkeypatch.setattr(installed, "_address", refused)
    monkeypatch.setattr(installed, "_describe", out_of_reach)
    answers: list[str | None] = []
    installed.download("2027.1.0", lambda *_: None, answers.append)
    _until(lambda: asked_again)
    _process_events(0.1)  # Qt deletes the failed reply
    if cancel:
        installed.cancel_download()
        _process_events(0.4)
        assert not answers
    else:
        _until(lambda: answers)
        assert answers == [None] and NAME in site.asked


def test_an_unexpected_error_is_answered_too(site: Site, installed: SelfUpdate, monkeypatch: pytest.MonkeyPatch):
    def no_memory(*_: object) -> None:
        raise MemoryError

    monkeypatch.setattr(self_update.parts, "assemble", no_memory)
    problem, seen = _downloaded(installed)
    assert problem is None and seen[-1][1] == len(INSTALLER)  # the whole installer


def test_a_release_whose_files_were_replaced_is_looked_at_again(
    site: Site, installed: SelfUpdate, monkeypatch: pytest.MonkeyPatch
):
    _look(installed)
    site.files[PACK] = bytes(len(site.files[PACK]))
    monkeypatch.setitem(globals(), "INSTALLER", INSTALLER[::-1])
    site.digest = f"sha256:{hashlib.sha256(INSTALLER).hexdigest()}"
    assert _downloaded(installed)[0] is None


def test_descriptions_that_make_no_sense():
    for answer in (b"", b"[]", b"{}", b'{"assets": 3}', b'{"assets": [3, {"name": "x"}]}'):
        assert asset_in(answer, "x") is None


@pytest.mark.parametrize(
    ("setting", "host", "port"),
    [("http://u%40:p@proxy.example:3128", "proxy.example", 3128), ("http://proxy:nonsense", "", 0), ("", "", 0)],
)
def test_the_proxy_of_the_system_is_used(setting: str, host: str, port: int, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"https": setting})
    proxy = self_update._proxy()
    assert (proxy.hostName(), proxy.port()) == (host, port)
    assert not host or proxy.user() == "u@"


# ---- the installer -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize(("system", "machine"), [("win32", "AMD64"), ("darwin", "arm64"), ("linux", "x86_64")])
def test_the_installer_has_the_name_that_the_build_gives_it(system: str, machine: str, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.syspath_prepend("packaging")
    built = load_script("make_installer", "packaging").installer_name("2027.1.0", system, machine)
    assert update_install.installer_name("2027.1.0", system, machine) == built


def test_only_an_app_that_its_installer_put_there_is_replaced(tmp_path: Path):
    name = "PETProjectionDataVisualization"
    app = tmp_path / "opt" / name / name
    app.parent.mkdir(parents=True)
    assert update_install.can_install(app, "linux")
    assert not update_install.can_install(tmp_path / name / name, "linux")  # only unpacked
    assert not update_install.can_install(app, "win32")
    (app.parent / "uninstall.exe").touch()
    assert update_install.can_install(app, "win32")


def test_the_environment_of_the_app_is_not_passed_on(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(update_install, "is_frozen", lambda: True)
    env = update_install.outside_environment(
        {"LD_LIBRARY_PATH": "/app", "LD_LIBRARY_PATH_ORIG": "/mine", "DYLD_LIBRARY_PATH": "/app", "HOME": "/h"}
    )
    assert env == {"LD_LIBRARY_PATH": "/mine", "HOME": "/h", "PYINSTALLER_RESET_ENVIRONMENT": "1"}


def test_downloads_that_are_no_longer_needed_are_deleted(tmp_path: Path):
    name = update_install.installer_name
    ages = {
        name("2026.12.0"): 0,  # installed
        name("2027.1.0"): 13,
        name("2026.11.0"): 15,
        f"{name('2027.1.0')}.1.part": 0,  # another viewer downloads it
        f"{name('2027.1.0')}.2.part": 2,
        "update.log": 100,
    }
    for file, days in ages.items():
        (tmp_path / file).touch()
        then = time.time() - days * 24 * 60 * 60
        os.utime(tmp_path / file, (then, then))
    app = tmp_path / "opt" / "app" / "app"
    staging = update_install.staging_folder(app)
    staging.mkdir(parents=True)
    update_install.remove_old_downloads(tmp_path, "2026.12.0", app)
    assert staging.exists()  # another viewer may be about to install it
    (own := staging.with_name(f"{staging.name}s of mine")).mkdir()
    os.utime(own, (0, 0))
    os.utime(staging, (0, 0))
    update_install.remove_old_downloads(tmp_path, "2026.12.0", app)
    assert not staging.exists() and own.exists()
    left = {p.name for p in tmp_path.iterdir() if p.is_file()}
    assert left == {name("2027.1.0"), f"{name('2027.1.0')}.1.part", "update.log"}
    update_install.remove_old_downloads(tmp_path / "none", "2026.12.0", app)


@pytest.mark.parametrize("licences", ["_internal/licenses", "../Resources/licenses"])
def test_the_version_of_the_bundled_stir_comes_from_the_licence_list(licences: str, tmp_path: Path):
    program = tmp_path / "app" / "program"
    assert update_install.bundled_stir_version(program) == ""
    (folder := program.parent / licences).resolve().mkdir(parents=True)
    program.parent.mkdir(exist_ok=True)
    (folder / "THIRD_PARTY.txt").write_text("sqlite 3.1\n\nstir 6.5.0\n  licence: x\n", encoding="utf-8")
    assert update_install.bundled_stir_version(program) == "6.5.0"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the other systems have installers of their own")
@pytest.mark.parametrize("works", [True, False])
def test_linux_waits_for_the_viewer_installs_and_opens_it_again(tmp_path: Path, works: bool):
    root = tmp_path / "a b"
    program = root / "opt" / "PETProjectionDataVisualization" / "PETProjectionDataVisualization"
    program.parent.mkdir(parents=True)
    program.write_text(f'#!/bin/sh\necho opened >> "{tmp_path}/events"\n', encoding="utf-8")
    program.chmod(0o755)
    installer = tmp_path / "new.run"
    script = f'echo "installed in $2" >> "{tmp_path}/events"\necho output\nexit {0 if works else 1}\n'
    installer.write_text(script, encoding="utf-8")
    # a "viewer" of its own process that starts the update, goes on for a moment, and ends
    code = (
        "import sys, time, pathlib; from pet_projection_data_visualization.updater import update_install as u;"
        "p = [pathlib.Path(a) for a in sys.argv[1:]]; u.start(*p[:3]); time.sleep(1);"
        "open(p[3], 'a').write('closed\\n')"
    )
    command = [sys.executable, "-c", code, installer, program, tmp_path / "update.log", tmp_path / "events"]
    subprocess.run(command, check=True, timeout=60)
    events = tmp_path / "events"
    end = time.monotonic() + 20
    while "opened" not in events.read_text(encoding="utf-8"):
        assert time.monotonic() < end, events.read_text(encoding="utf-8")
        time.sleep(0.05)
    assert events.read_text(encoding="utf-8").splitlines() == ["closed", f"installed in {root}", "opened"]
    assert (tmp_path / "update.log").read_text(encoding="utf-8") == "output\n"
    assert installer.exists() is not works  # kept after a failure, for another try
