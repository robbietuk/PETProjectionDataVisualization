# SPDX-License-Identifier: Apache-2.0
"""Asks GitHub for the newest release, and downloads its installer: the ``UpdateService`` of the view model.

Only this file sends anything to the internet. The requests say nothing about the user, the data or the version in use.

- *Is there a newer version?* GitHub's page ``releases/latest`` leads to the page of the newest release, whose address
  ends in its tag. Pre-releases do not count there. Not GitHub's API, which answers a whole hospital or university
  behind one address only 60 times an hour.
- *The installer* is downloaded once the user asks for it. Its size and SHA-256 come from the API, and a file that
  differs is not run. The installers are not signed, so this trusts GitHub, and whoever can publish a release there.
- *Only what has changed* is downloaded instead where that works (``parts.py``). The whole installer is for a new STIR,
  for a release without the list of files, for macOS, and for when the small way fails.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import secrets
import subprocess
import threading
import urllib.request
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar, cast
from urllib.parse import unquote, urlsplit

from PySide6 import QtCore

from . import parts, update_install

if TYPE_CHECKING:
    from PySide6 import QtNetwork

GITHUB = "https://github.com"
REPOSITORY = "robbietuk/PETProjectionDataVisualization"
_TAG_PAGE = "/releases/tag/"
_TIMEOUT_MS = 20_000  # without any data
_MAX_ANSWER = 5_000_000  # bytes of the description of a release, and of its list of files
_PARTIAL = 206  # the status of an answer with a part of a file

_log = logging.getLogger(__name__)

T = TypeVar("T")
Failed = Callable[[str], None]  # called with the reason


def tag_in(address: str, web: str = GITHUB) -> str | None:
    """The tag that the address of a release's page on GitHub ends in, or None for another address."""
    repository, _, tag = address.partition(_TAG_PAGE)
    return tag if tag and repository.startswith(f"{web}/") else None


def asset_in(answer: bytes, name: str) -> tuple[int, str] | None:
    """The size and SHA-256 of the file ``name`` in GitHub's description of a release. None if they are not there."""
    try:
        release = cast(object, json.loads(answer))
    except ValueError:  # guardlint: ignore[exceptions/no-silent-fallback] the caller reports that there is none
        return None
    assets = cast(dict[str, object], release).get("assets") if isinstance(release, dict) else None
    for asset in cast(list[object], assets) if isinstance(assets, list) else []:
        if not isinstance(asset, dict):
            continue
        entry = cast(dict[str, object], asset)
        size, digest = entry.get("size"), entry.get("digest")
        if entry.get("name") == name and isinstance(size, int) and isinstance(digest, str):
            kind, _, value = digest.partition(":")
            return (size, value.lower()) if kind == "sha256" and value else None
    return None


@dataclass(frozen=True)
class _Changes:
    """What to download instead of the installer."""

    wanted: parts.FileList
    missing: list[parts.AppFile]
    spans: list[parts.Span]

    @property
    def size(self) -> int:
        return sum(span.end - span.start for span in self.spans)


@dataclass(frozen=True)
class _Release:
    version: str
    installer: tuple[int, str]  # its size and SHA-256
    changes: _Changes | None  # None: only the installer will do


class _Download:
    """One installer on its way to the disk. It gets its name once it is complete and checked."""

    def __init__(self, path: Path, size: int, sha256: str = "") -> None:
        """Without a ``sha256``, the content is checked later."""
        self.path, self.size, self._sha256 = path, size, sha256
        self.received = 0
        self._part = path.with_name(f"{path.name}.{os.getpid()}{update_install.PART}")
        self._hash = hashlib.sha256()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self._part.open("wb")

    def is_there(self) -> bool:
        """Whether an earlier session has downloaded this file."""
        try:
            return self.path.stat().st_size == self.size and parts.sha256(self.path) == self._sha256
        except OSError:  # guardlint: ignore[exceptions/no-silent-fallback] then it is downloaded
            return False

    def add(self, data: bytes) -> None:
        self._file.write(data)
        self._hash.update(data)
        self.received += len(data)
        if self.received > self.size:
            raise OSError("the file is larger than GitHub says")

    def finish(self) -> None:
        self._file.close()
        if self.received != self.size or self._sha256 not in ("", self._hash.hexdigest()):
            raise OSError("the downloaded file is damaged")
        self._part.replace(self.path)

    def drop(self) -> None:
        """Delete what has arrived."""
        with contextlib.suppress(OSError):  # a full disk: closing it writes the rest
            self._file.close()
        with contextlib.suppress(OSError):  # held by a virus scanner: deleted at a later start
            self._part.unlink(missing_ok=True)


class SelfUpdate(QtCore.QObject):
    """Lives on the main thread, and belongs to the window: what still runs ends with it, unanswered."""

    def __init__(
        self,
        program: Path | None,
        folder: Path,
        parent: QtCore.QObject | None = None,
        web: str = GITHUB,
        api: str = "https://api.github.com",
    ) -> None:
        """``program``: the installed app that runs, None if this is not one. ``folder``: for the downloads, one
        that only this user can write to."""
        super().__init__(parent)
        self._program, self._folder = program, folder
        self._web, self._api = web, api
        self._manager: QtNetwork.QNetworkAccessManager | None = None
        self._reply: QtNetwork.QNetworkReply | None = None  # of the download that runs
        self._download: _Download | None = None
        self._stop = threading.Event()  # of the work in the background that belongs to the download
        self._release: _Release | None = None  # the last one looked at
        self._installer: Path | None = None  # complete and checked
        self._staged = False  # the installer is a small one, for the new version in the staging folder

    # ---- the UpdateService -----------------------------------------------------------
    @property
    def can_install(self) -> bool:
        return self._program is not None and update_install.can_install(self._program)

    def ask_latest(self, answer: Callable[[str | None], None]) -> None:
        def answered(reply: QtNetwork.QNetworkReply) -> None:
            address = reply.url().toString()
            tag = tag_in(address, self._web)
            if tag is None:
                _log.warning("Could not check for a new version: %s is not a release", address)
            answer(tag)

        def failed(reason: str) -> None:
            _log.warning("Could not check for a new version: %s", reason)
            answer(None)

        self._send(f"{self._web}/{REPOSITORY}/releases/latest", answered, failed, head=True)

    def look_at(self, version: str, answer: Callable[[int, int, bool], None]) -> None:
        def found(release: _Release) -> None:
            changes = release.changes
            if changes is None:
                answer(release.installer[0], 0, True)
            else:
                new = parts.libraries(changes.missing, self._program_name)
                answer(changes.size, sum(file.length for file in new), False)

        self._describe(version, found, lambda reason: _log.warning("Could not look at %s: %s", version, reason))

    def download(
        self,
        version: str,
        progress: Callable[[int, int], None],
        done: Callable[[str | None], None],
        whole: bool = False,
    ) -> None:
        self.cancel_download()
        stop = self._stop = threading.Event()

        def failed(reason: str) -> None:
            if stop.is_set():
                return
            _log.warning("Could not download version %s: %s", version, reason)
            self.cancel_download()
            self._release = None  # its files may have been replaced: ask again next time
            done(reason)

        def ready(installer: Path, staged: bool) -> None:
            if stop.is_set():  # cancelled at the last moment
                self._drop_staged()
                return
            self._installer, self._staged = installer, staged
            self._reply = self._download = None
            done(None)

        def found(release: _Release) -> None:
            if stop.is_set():
                return
            if release.changes is None or whole:
                self._download_installer(release, progress, ready, failed)
                return

            def whole_installer(now: _Release) -> None:
                if not stop.is_set():
                    self._download_installer(now, progress, ready, failed)

            def all_of_it(reason: str) -> None:
                if stop.is_set():
                    return
                _log.warning("Could not download only what has changed, so all of it: %s", reason)
                if self._download is not None:
                    self._download.drop()
                # ask again: the files of the release may have been replaced since
                self._describe(version, whole_installer, lambda _: whole_installer(release))

            self._download_changes(release, release.changes, progress, ready, all_of_it)

        if self._release is not None and self._release.version == version:
            found(self._release)
        else:
            self._describe(version, found, failed)

    def _download_installer(
        self,
        release: _Release,
        progress: Callable[[int, int], None],
        ready: Callable[[Path, bool], None],
        failed: Failed,
    ) -> None:
        name = update_install.installer_name(release.version)
        try:
            download = self._download = _Download(self._folder / name, *release.installer)
        except OSError as exc:
            failed(str(exc))
            return
        if download.is_there():
            download.drop()  # its part, which was not needed
            ready(download.path, False)
            return

        def downloaded() -> None:
            try:
                download.finish()
            except OSError as exc:
                failed(str(exc))
                return
            ready(download.path, False)

        self._fetch(release.version, name, None, download, progress, downloaded, failed)

    def _download_changes(
        self,
        release: _Release,
        changes: _Changes,
        progress: Callable[[int, int], None],
        ready: Callable[[Path, bool], None],
        failed: Failed,
    ) -> None:
        """Fetch the pieces of the pack one after the other, and then put the new version together."""

        def own_name(name: str) -> str:
            """Another viewer, or a download cancelled just now, may be at the same file."""
            return f"{name}.{secrets.token_hex(4)}{update_install.PART}"

        program, stop = self._program, self._stop
        _, pack = update_install.parts_names(release.version)
        if program is None:
            failed("this is not an installed app")
            return
        try:
            download = self._download = _Download(self._folder / own_name(pack), changes.size)
        except OSError as exc:
            failed(str(exc))
            return
        left = list(changes.spans)
        installer = self._folder / changes.wanted.installer.path

        def fetch_next() -> None:
            if left:
                self._fetch(release.version, pack, left.pop(0), download, progress, fetch_next, failed)
                return
            try:
                download.finish()
            except OSError as exc:
                failed(str(exc))
                return
            self._in_background(put_together, lambda installer: ready(installer, True), failed)

        def put_together() -> Path:
            unpacked = self._folder / own_name(installer.name)
            try:
                parts.extract(changes.wanted.installer, download.path, changes.spans, unpacked)
                parts.assemble(
                    changes.wanted,
                    changes.missing,
                    program.parent,
                    update_install.staging_folder(program),
                    lambda file, target: parts.extract(file, download.path, changes.spans, target),
                    stop.is_set,
                )
                unpacked.replace(installer)
            finally:
                for path in (download.path, unpacked):
                    with contextlib.suppress(OSError):  # held by a virus scanner: deleted at a later start
                        path.unlink(missing_ok=True)
            return installer

        fetch_next()

    def cancel_download(self) -> None:
        """End the download that runs, if any, without an answer, and delete what has arrived."""
        self._stop.set()
        self._drop_reply()
        download, self._download = self._download, None
        if download is not None:
            download.drop()

    def _drop_staged(self) -> None:
        program = self._program
        if program is not None:
            staging = update_install.staging_folder(program)
            warn = "Could not delete a cancelled update: %s"
            self._in_background(
                lambda: parts.remove(staging), lambda _: None, lambda reason: _log.warning(warn, reason)
            )

    def _drop_reply(self) -> None:
        reply, self._reply = self._reply, None
        if reply is not None:
            reply.setProperty("dropped", True)
            reply.abort()

    def start_installer(self) -> None:
        if self._installer is None or self._program is None:
            raise OSError("no installer was downloaded")
        if self._staged and not (update_install.staging_folder(self._program) / self._program.name).is_file():
            raise OSError("the downloaded files are gone")
        try:
            update_install.start(self._installer, self._program, self._folder / "update.log")
        except subprocess.SubprocessError as exc:
            raise OSError(str(exc)) from exc
        _log.info("Started the installer %s", self._installer)

    def remove_old_downloads(self, version: str) -> None:
        """At the start: delete the installer of this ``version``, and others that were never used."""
        if self._program is not None:
            update_install.remove_old_downloads(self._folder, version, self._program)

    # ---- the release -----------------------------------------------------------------
    @property
    def _program_name(self) -> str:
        return self._program.name if self._program is not None else ""

    def _describe(self, version: str, found: Callable[[_Release], None], failed: Failed) -> None:
        """Ask GitHub what the release of ``version`` has, and find what of it the app lacks."""
        listed, pack = update_install.parts_names(version)

        def described(reply: QtNetwork.QNetworkReply) -> None:
            answer = bytes(reply.read(_MAX_ANSWER).data())
            installer = asset_in(answer, update_install.installer_name(version))
            if installer is None:
                failed("the release has no installer for this computer")
                return

            size = installer[0]

            def known(changes: _Changes | None) -> None:
                self._release = _Release(version, installer, changes)
                found(self._release)

            def only_the_installer(reason: str) -> None:
                _log.warning("Could not find out what has changed in version %s: %s", version, reason)
                known(None)

            files = asset_in(answer, listed)
            if files is None or asset_in(answer, pack) is None or not self.can_install:
                known(None)
                return

            def list_arrived(reply: QtNetwork.QNetworkReply) -> None:
                text = bytes(reply.read(_MAX_ANSWER).data())
                if hashlib.sha256(text).hexdigest() != files[1]:
                    only_the_installer("the list of files is damaged")
                    return
                self._in_background(lambda: self._compare(text, size), known, only_the_installer)

            self._send(self._address(version, listed), list_arrived, only_the_installer)

        self._send(f"{self._api}/repos/{REPOSITORY}/releases/tags/v{version}", described, failed)

    def _compare(self, text: bytes, installer_size: int) -> _Changes | None:
        """Runs in the background. None when the whole installer has to be downloaded."""
        if self._program is None:
            return None
        wanted = parts.read_list(text)
        missing = parts.changed(wanted, self._program.parent)
        if parts.changes_stir(missing):  # Robert's rule: with a new STIR, everything is new
            return None
        changes = _Changes(wanted, missing, parts.spans([*missing, wanted.installer]))
        return changes if changes.size < installer_size else None

    def _in_background(self, work: Callable[[], T], done: Callable[[T], None], failed: Failed) -> None:
        """``work`` in a thread. One of the others is called later on this one, unless this object is gone by then."""
        future: Future[T] = Future()

        def run() -> None:
            try:
                future.set_result(work())
            except BaseException as exc:  # noqa: BLE001 - reported on the main thread
                future.set_exception(exc)

        timer = QtCore.QTimer(self)

        def look() -> None:
            if not future.done():
                return
            timer.stop()
            timer.deleteLater()
            problem = future.exception()
            if problem is None:
                done(future.result())
            elif not isinstance(problem, parts.Stopped):
                if not isinstance(problem, OSError):
                    _log.error("Unexpected error during an update", exc_info=problem)
                failed(str(problem) or type(problem).__name__)

        timer.timeout.connect(look)
        timer.start(50)
        threading.Thread(target=run, daemon=True).start()

    # ---- the network -----------------------------------------------------------------
    def _address(self, version: str, name: str) -> str:
        return f"{self._web}/{REPOSITORY}/releases/download/v{version}/{name}"

    def _fetch(
        self,
        version: str,
        name: str,
        span: parts.Span | None,
        download: _Download,
        progress: Callable[[int, int], None],
        done: Callable[[], None],
        failed: Failed,
    ) -> None:
        """Add the file ``name`` of the release, or a ``span`` of it, to ``download``."""

        def arrived(reply: QtNetwork.QNetworkReply) -> bool:
            if self._download is not download or reply is not self._reply:
                return False
            try:
                if span is not None and reply.attribute(_status()) not in (None, _PARTIAL):
                    raise OSError("the server does not send a part of a file")
                download.add(bytes(reply.readAll().data()))
            except OSError as exc:
                self._drop_reply()
                failed(str(exc))
                return False
            progress(download.received, download.size)
            return True

        def finished(reply: QtNetwork.QNetworkReply) -> None:
            if arrived(reply):
                self._reply = None  # Qt deletes it now
                done()

        def gave_up(reason: str) -> None:
            if self._download is download:
                self._reply = None
            failed(reason)

        self._reply = self._send(self._address(version, name), finished, gave_up, arrived=arrived, span=span)

    def _send(
        self,
        address: str,
        succeeded: Callable[[QtNetwork.QNetworkReply], None],
        failed: Failed,
        *,
        head: bool = False,
        arrived: Callable[[QtNetwork.QNetworkReply], object] | None = None,
        span: parts.Span | None = None,
    ) -> QtNetwork.QNetworkReply | None:
        """Ask for ``address``. One of ``succeeded`` and ``failed`` is called later, once, unless the reply is dropped."""
        try:
            # here, because it needs system libraries on Linux that the rest of the viewer does not
            from PySide6 import QtNetwork
        except ImportError as exc:
            reason = str(exc)
            QtCore.QTimer.singleShot(0, self, lambda: failed(reason))
            return None
        if self._manager is None:
            self._manager = QtNetwork.QNetworkAccessManager(self)
            # Qt would ask Windows for the proxy, which can stop the window for seconds while it searches the network
            self._manager.setProxy(_proxy())
        request = QtNetwork.QNetworkRequest(QtCore.QUrl(address))
        request.setHeader(QtNetwork.QNetworkRequest.KnownHeaders.UserAgentHeader, "PETProjectionDataVisualization")
        request.setTransferTimeout(_TIMEOUT_MS)
        if span is not None:
            request.setRawHeader(b"Range", f"bytes={span.start}-{span.end - 1}".encode())
        # redirects are followed, but never from https to http (Qt's default)
        reply = self._manager.head(request) if head else self._manager.get(request)

        def finished() -> None:
            reply.deleteLater()
            if reply.property("dropped"):
                return
            if reply.error() == QtNetwork.QNetworkReply.NetworkError.NoError:
                succeeded(reply)
            else:
                failed(reply.errorString())

        reply.finished.connect(finished)
        if arrived is not None:
            reply.readyRead.connect(lambda: arrived(reply))
        return reply


def _status() -> QtNetwork.QNetworkRequest.Attribute:
    from PySide6 import QtNetwork

    return QtNetwork.QNetworkRequest.Attribute.HttpStatusCodeAttribute


def _proxy() -> QtNetwork.QNetworkProxy:
    """The proxy set in the environment (``https_proxy``) or, on Windows and macOS, in the system's settings. One that
    is only named by a script (PAC) is not found, and the check then fails if there is no other way out."""
    from PySide6 import QtNetwork

    proxy = urlsplit(urllib.request.getproxies().get("https", ""))
    try:
        host, port = proxy.hostname, proxy.port
    except ValueError as exc:  # a port that is no number
        _log.warning("The proxy for https is not used: %s", exc)
        host = port = None
    if host is None or not proxy.scheme.startswith("http"):
        return QtNetwork.QNetworkProxy(QtNetwork.QNetworkProxy.ProxyType.NoProxy)
    kind = QtNetwork.QNetworkProxy.ProxyType.HttpProxy
    user, password = unquote(proxy.username or ""), unquote(proxy.password or "")
    return QtNetwork.QNetworkProxy(kind, host, port or 80, user, password)
