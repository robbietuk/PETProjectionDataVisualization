# SPDX-License-Identifier: Apache-2.0
"""Tests updating the installed app (build_app.py --installer): while it is open, interrupted, and by itself.

The app updates itself from a release that this program pretends to be, on this computer. The release has the installer
that was just built, so the same version is installed over itself, and a file put into the app's folder, which
has to be gone afterwards, shows whether this worked. A second update has some files of the app damaged before, and may
download only those (updater/parts.py).
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import make_installer

from pet_projection_data_visualization.updater import parts
from pet_projection_data_visualization.updater.self_update import REPOSITORY
from pet_projection_data_visualization.updater.update_install import installer_name, parts_names, staging_folder

NEW_VERSION = "2099.1.0"  # of the pretended release
SWAP_FOLDERS = (".new", ".old")  # of the Windows installer


@dataclass(frozen=True)
class Viewer:
    """The installed app."""

    folder: Path
    program: Path
    env: dict[str, str]  # as a user has it

    def start(self, *args: str, **env: str) -> subprocess.Popen[bytes]:
        return subprocess.Popen([self.program, *args], env={**self.env, "QT_QPA_PLATFORM": "offscreen", **env})


def _wait(what: str, done: Callable[[], bool], seconds: float = 120) -> None:
    end = time.monotonic() + seconds
    while not done():
        if time.monotonic() > end:
            raise SystemExit(f"waited {seconds:.0f} s in vain until {what}")
        time.sleep(0.2)


def _files(folder: Path) -> dict[str, tuple[int, int]]:
    """Size and time of every file in ``folder``."""
    stats = {str(p.relative_to(folder)): p.stat() for p in folder.rglob("*") if p.is_file()}
    return {name: (s.st_size, s.st_mtime_ns) for name, s in stats.items()}


def _check_unchanged(viewer: Viewer, before: dict[str, tuple[int, int]], what: str) -> None:
    after = {name: at for name, at in _files(viewer.folder).items() if not name.startswith(SWAP_FOLDERS)}
    changed = sorted(f for f in before.keys() | after.keys() if before.get(f) != after.get(f))
    if changed:
        raise SystemExit(f"{what} changed {len(changed)} files, such as {changed[0]}")


# ---- Windows -----------------------------------------------------------------------------------------------------
def _refuses_writing(file: Path) -> bool:
    try:
        file.open("r+b").close()
    except PermissionError:  # guardlint: ignore[exceptions/no-silent-fallback] the refusal is what this looks for
        return True
    return False


def check_refused_while_open(viewer: Viewer, installer: Path) -> None:
    """With the viewer open, neither an update nor an uninstall may change anything, and both must fail. Once it is
    closed, the same update must work."""
    app = viewer.folder
    before = _files(app)
    entry = rf"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{make_installer.APP_ID}"
    # _?= makes the uninstaller run in place, so that its exit status arrives here. It must be last and unquoted.
    commands = {"update": f'"{installer}" /S', "uninstall": f'"{app / "uninstall.exe"}" /S _?={app}'}
    running = viewer.start("--demo")
    try:
        library = app / "_internal" / "Qt6Core.dll"
        _wait("the viewer has loaded Qt", lambda: running.poll() is not None or _refuses_writing(library))
        for name, command in commands.items():
            print(f"== {name} while the viewer is open\n+ {command}", flush=True)
            status = subprocess.run(command, check=False, timeout=300).returncode
            _check_unchanged(viewer, before, f"{name} while the viewer is open")
            if status != 2:
                raise SystemExit(f"{name} while the viewer is open ended with exit status {status}, not 2")
            subprocess.run(["reg", "query", entry], check=True, stdout=subprocess.DEVNULL)  # still in Settings > Apps
            if running.poll() is not None:
                raise SystemExit(f"the viewer ended during the {name}, so this tested nothing")
    finally:
        running.kill()
        running.wait()
    print("== with the viewer open, the update and the uninstall changed nothing", flush=True)
    _install_again(viewer, installer, before)


def _install_again(viewer: Viewer, installer: Path, before: dict[str, tuple[int, int]]) -> None:
    subprocess.run(f'"{installer}" /S', check=True, timeout=300)
    if _files(viewer.folder).keys() != before.keys():
        raise SystemExit("the next installation did not leave the same files")


def _kill_while_it_unpacks(command: str, folder: Path) -> None:
    running = subprocess.Popen(command)
    _wait("it unpacks", lambda: running.poll() is not None or len(list((folder / ".new").rglob("*.dll"))) > 5)
    if running.poll() is not None:
        raise SystemExit("the installer ended before it could be killed, so this tested nothing")
    running.kill()
    running.wait()


def _cut_off_the_swap(viewer: Viewer) -> None:
    """As if the computer went off when the new ``_internal`` was in place, and the new program file was not yet."""
    app = viewer.folder
    (app / ".old").mkdir()
    for name in (viewer.program.name, "_internal"):
        (app / name).rename(app / ".old" / name)
    (app / "_internal").mkdir()
    (app / "_internal" / "part of the new version.txt").touch()


def _check_stopped_by(held: Path, viewer: Viewer, installer: Path, before: dict[str, tuple[int, int]]) -> None:
    """While another program has ``held`` open, an update must fail, change nothing, and open the old version again."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as settings:
        with held.open("rb"):
            update = f'"{installer}" /S /UPDATE /D={viewer.folder}'  # as from inside the viewer, without a message box
            env = {**viewer.env, "QT_QPA_PLATFORM": "offscreen", "PET_PDV_CONFIG_DIR": settings}
            status = subprocess.run(update, check=False, timeout=300, env=env).returncode
        if status != 2:
            raise SystemExit(f"the installation that could not replace a file ended with exit status {status}")
        _wait("the old version has been opened again", lambda: bool(_processes(viewer.program)))
        time.sleep(5)
        if not _processes(viewer.program):
            raise SystemExit("the old version that was opened again has ended by itself")
        for pid in _processes(viewer.program):
            _end(pid)
        time.sleep(2)  # until Windows lets go of the files
    _check_unchanged(viewer, before, "the installation that could not replace a file")


def check_interrupted(viewer: Viewer, installer: Path, small: Path) -> None:
    """An installation that stops on the way leaves the old version or can be repeated, and leaves nothing behind.
    ``small`` is the installer without the app in it."""
    app, silent = viewer.folder, f'"{installer}" /S'
    before = _files(app)
    print("== installer killed while it unpacks", flush=True)
    _kill_while_it_unpacks(silent, app)
    _check_unchanged(viewer, before, "the killed installer")
    _install_again(viewer, installer, before)

    print("== another program holds a file of the app", flush=True)
    before = _files(app)
    _check_stopped_by(app / "_internal" / "base_library.zip", viewer, installer, before)
    if any((app / name).exists() for name in SWAP_FOLDERS):
        raise SystemExit(f"it left {sorted(p.name for p in app.iterdir())}")

    print("== another program holds a file that an earlier update has left", flush=True)
    left = app / ".old" / "_internal" / "of an older version.txt"
    left.parent.mkdir(parents=True)
    left.touch()
    _check_stopped_by(left, viewer, installer, before)
    _install_again(viewer, installer, before)

    print("== the computer went off while the versions changed places", flush=True)
    _cut_off_the_swap(viewer)
    _install_again(viewer, installer, before)

    print("== the same in a small update, whose installer is then started again", flush=True)
    before = _files(app)
    _cut_off_the_swap(viewer)
    (app / ".update").mkdir()
    (app / ".update" / viewer.program.name).touch()  # its _internal has been moved already
    status = subprocess.run(f'"{small}" /S', check=False, timeout=300).returncode
    _check_unchanged(viewer, before, "the small update that was cut off and started again")
    if status != 2:
        raise SystemExit(f"the small installer without a whole update ended with exit status {status}, not 2")
    if any((app / name).exists() for name in (*SWAP_FOLDERS, ".update")):
        raise SystemExit(f"it left {sorted(p.name for p in app.iterdir())}")
    print("== interrupted installations did no harm", flush=True)


def check_folder_choice(viewer: Viewer, installer: Path, out_dir: Path) -> None:
    """setup.exe /D=folder must refuse a folder that holds another program, and must work in any other folder and over
    what is left of an installation. It ends with ``viewer`` installed again."""
    program = viewer.program.name
    before = _files(viewer.folder)
    names = {p.name for p in viewer.folder.iterdir()}
    if names != {program, "_internal", "uninstall.exe"}:  # installer.nsi replaces and removes only these
        raise SystemExit(f"the installer wrote {sorted(names)}, which installer.nsi does not remove")

    def install(folder: Path) -> int:
        command = f'"{installer}" /S /D={folder}'  # /D must be last and unquoted
        print(f"+ {command}", flush=True)
        return subprocess.run(command, check=False, timeout=300).returncode

    with tempfile.TemporaryDirectory(dir=out_dir.resolve()) as tmp:
        for name in ("etc", "_internal", "uninstall.exe", ".new", ".old", ".update", ".update-1"):
            other = Path(tmp) / f"with {name}"
            file = other / name if name.endswith(".exe") else other / name / "keep.txt"
            file.parent.mkdir(parents=True)
            file.write_text("another program", encoding="utf-8")
            files = _files(other)
            status = install(other)
            if _files(other) != files:
                raise SystemExit(f"the installer changed a folder that holds another program's {name}")
            if status != 2:
                raise SystemExit(f"installing over another program's {name} ended with exit status {status}, not 2")

        folder = Path(tmp) / "my apps"
        folder.mkdir()
        (folder / "notes.txt").touch()

        def install_here(case: str) -> None:
            status = install(folder)
            if status != 0 or _files(folder).keys() != before.keys() | {"notes.txt"}:
                raise SystemExit(f"the installation {case} failed (exit status {status})")

        def check_uninstalled(*left: str) -> None:
            if {p.name for p in folder.iterdir()} != {"notes.txt", *left}:
                raise SystemExit(f"the uninstaller left {sorted(p.name for p in folder.iterdir())}")

        _kill_while_it_unpacks(f'"{installer}" /S /D={folder}', folder)
        install_here("after a first one that was killed")
        (folder / program).unlink()
        (folder / "_internal" / "stale.txt").touch()
        install_here("over one without its program file")
        # in place, as in the README, the uninstaller cannot delete itself; the next installation must accept it
        subprocess.run(f'"{folder / "uninstall.exe"}" /S _?={folder}', check=True, timeout=300)
        check_uninstalled("uninstall.exe")
        install_here("where only the uninstaller was left")
        subprocess.run([folder / "uninstall.exe", "/S"], check=True, timeout=300)
        make_installer.wait_until_gone(folder / "uninstall.exe")
        check_uninstalled()
    viewer.program.unlink()  # and that uninstaller has removed the registry entry
    _install_again(viewer, installer, before)
    print("== the installer refused other programs' folders and worked in the others", flush=True)


# ---- every system ------------------------------------------------------------------------------------------------
@dataclass
class _Site:
    port: int = 0
    sent: dict[str, int] = field(default_factory=dict)  # bytes of each file


@contextmanager
def _pretended_release(files: dict[str, Path]) -> Generator[_Site]:
    """Answers like GitHub for a release with ``files``, by their names there."""
    contents = {name: path.read_bytes() for name, path in files.items()}
    assets = [
        {"name": name, "size": len(content), "digest": f"sha256:{hashlib.sha256(content).hexdigest()}"}
        for name, content in contents.items()
    ]
    answers = {
        f"/{REPOSITORY}/releases/tag/v{NEW_VERSION}": b"the release's page",
        f"/repos/{REPOSITORY}/releases/tags/v{NEW_VERSION}": json.dumps({"assets": assets}).encode(),
        **{f"/{REPOSITORY}/releases/download/v{NEW_VERSION}/{name}": content for name, content in contents.items()},
    }
    site = _Site()

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self) -> None:
            if self.path == f"/{REPOSITORY}/releases/latest":
                self.send_response(302)
                self.send_header("Location", f"/{REPOSITORY}/releases/tag/v{NEW_VERSION}")
                self.send_header("Content-Length", "0")
            elif self.path in answers:
                self.send_response(200)
                self.send_header("Content-Length", str(len(answers[self.path])))
            else:
                self.send_response(404)
            self.end_headers()

        def do_GET(self) -> None:
            content = answers.get(self.path, b"")
            piece = self.headers.get("Range")
            if piece:
                first, last = map(int, piece.removeprefix("bytes=").split("-"))
                size, content = len(content), content[first : last + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
                self.send_header("Content-Length", str(len(content)))
                self.end_headers()
            else:
                self.do_HEAD()
            name = self.path.rpartition("/")[2]
            site.sent[name] = site.sent.get(name, 0) + len(content)
            self.wfile.write(content)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    site.port = server.server_port
    try:
        yield site
    finally:
        server.shutdown()
        server.server_close()


def _processes(program: Path) -> list[int]:
    """The processes that run ``program``."""
    if sys.platform == "win32":
        command = ["tasklist", "/FI", f"IMAGENAME eq {program.name}", "/NH", "/FO", "CSV"]
        lines = subprocess.run(command, check=True, capture_output=True, text=True).stdout.splitlines()
        return [int(line.split('","')[1]) for line in lines if program.name in line]
    command = ["pgrep", "-f", str(program)]
    return [int(pid) for pid in subprocess.run(command, check=False, capture_output=True, text=True).stdout.split()]


def _end(pid: int) -> None:
    command = ["taskkill", "/F", "/PID", str(pid)] if sys.platform == "win32" else ["kill", "-9", str(pid)]
    subprocess.run(command, check=False)


def check_update(viewer: Viewer, installer: Path) -> None:
    """The viewer finds a new version, downloads it, closes, is replaced and opens again. On macOS it ends with Apple's
    Installer open, where the user goes on."""
    print("== the viewer updates itself", flush=True)
    mac = sys.platform == "darwin"
    opened = Path("/System/Library/CoreServices/Installer.app/Contents/MacOS/Installer") if mac else viewer.program
    _update(viewer, opened, {installer_name(NEW_VERSION): installer})
    result = "Apple's Installer has opened" if mac else "it was replaced and opened again"
    print(f"== the viewer has updated itself: {result}", flush=True)


def check_small_update(viewer: Viewer, installer: Path, listed_and_pack: tuple[Path, Path]) -> None:
    """The same with a few files that differ: only those may be downloaded, and the app is as the installer has it."""
    print("== the viewer downloads only what has changed", flush=True)
    internal = viewer.folder / "_internal"
    (internal / "licenses" / "THIRD_PARTY.txt").write_text("another version", encoding="utf-8")
    (internal / "base_library.zip").touch()  # only its time: need not be downloaded
    next(internal.glob("stir_config/*.json")).with_name("no longer there.json").touch()
    release = {installer_name(NEW_VERSION): installer}
    release.update(zip(parts_names(NEW_VERSION), listed_and_pack, strict=True))
    sent = _update(viewer, viewer.program, release)
    listed, pack = parts_names(NEW_VERSION)
    if installer_name(NEW_VERSION) in sent or not 0 < sent.get(pack, 0) < 2_000_000:
        raise SystemExit(f"it downloaded too much: {sent}")
    wanted = parts.read_list(release[listed].read_bytes())
    names = {file.path for file in wanted.files}
    wrong = [file.path for file in parts.changed(wanted, viewer.folder)]
    wrong += [name for name in _files(viewer.folder) if name.replace("\\", "/") not in names | {"uninstall.exe"}]
    staging = staging_folder(viewer.program)
    if wrong or list(staging.parent.glob(f"{staging.name}*")):
        raise SystemExit(f"the updated app differs from the new version: {wrong[:10]}")
    print(f"== the viewer has updated itself with {sent[pack] / 1e6:.1f} MB", flush=True)


def _update(viewer: Viewer, opened: Path, release: dict[str, Path]) -> dict[str, int]:
    """Have the viewer update itself, until ``opened`` runs. Returns the bytes sent of each file."""
    mac = sys.platform == "darwin"
    left = viewer.folder / ("Contents" if mac else "_internal") / "of the old version.txt"
    if not mac:  # it would break the signature
        left.touch()
    env = {k: "" for k in viewer.env if k.lower() in {"http_proxy", "https_proxy", "all_proxy"}}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as settings, _pretended_release(release) as site:
        running = viewer.start(PETPDV_UPDATE_TEST=str(site.port), PET_PDV_CONFIG_DIR=settings, **env)
        own = running.pid
        try:
            status = running.wait(timeout=300)
            if status != 0:
                raise SystemExit(f"the viewer that updates itself ended with exit status {status}")
            _wait("the new version is there", lambda: not left.exists(), 300)
            _wait("it has been opened", lambda: any(pid != own for pid in _processes(opened)))
            time.sleep(5)
            if not _processes(opened):
                raise SystemExit("what the update opened has ended by itself")
        finally:
            if running.poll() is None:
                running.kill()
            for pid in _processes(opened):
                _end(pid)
            log = Path(settings) / "viewer.log"
            print(log.read_text(encoding="utf-8", errors="replace") if log.exists() else "(no log)", flush=True)
            time.sleep(2)  # until Windows lets go of the files
    return site.sent
