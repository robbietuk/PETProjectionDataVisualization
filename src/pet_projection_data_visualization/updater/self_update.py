# SPDX-License-Identifier: Apache-2.0
"""Asks GitHub for the newest release, and downloads its installer: the ``UpdateService`` of the view model.

Only this file sends anything to the internet. The requests say nothing about the user, the data or the version in use.

- *Is there a newer version?* GitHub's page ``releases/latest`` leads to the page of the newest release, whose address
  ends in its tag. Pre-releases do not count there. Not GitHub's API, which answers a whole hospital or university
  behind one address only 60 times an hour.
- *The installer* is downloaded once the user asks for it. Its size and SHA-256 come from the API, and a file that
  differs is not run. The installers are not signed, so this trusts GitHub, and whoever can publish a release there.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import subprocess
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, cast
from urllib.parse import unquote, urlsplit

from PySide6 import QtCore

from . import update_install

if TYPE_CHECKING:
    from PySide6 import QtNetwork

GITHUB = "https://github.com"
REPOSITORY = "robbietuk/PETProjectionDataVisualization"
_TAG_PAGE = "/releases/tag/"
_TIMEOUT_MS = 20_000  # without any data
_MAX_ANSWER = 5_000_000  # bytes of the description of a release

_log = logging.getLogger(__name__)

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


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


class _Download:
    """One installer on its way to the disk. It gets its name once it is complete and checked."""

    def __init__(self, path: Path, size: int, sha256: str) -> None:
        self.path, self.size, self._sha256 = path, size, sha256
        self.received = 0
        self._part = path.with_name(f"{path.name}.{os.getpid()}{update_install.PART}")
        self._hash = hashlib.sha256()
        path.parent.mkdir(parents=True, exist_ok=True)
        self._file = self._part.open("wb")

    def is_there(self) -> bool:
        """Whether an earlier session has downloaded this file."""
        try:
            return self.path.stat().st_size == self.size and _sha256(self.path) == self._sha256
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
        if self.received != self.size or self._hash.hexdigest() != self._sha256:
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
        self._installer: Path | None = None  # complete and checked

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

    def download(self, version: str, progress: Callable[[int, int], None], done: Callable[[str | None], None]) -> None:
        self.cancel_download()
        name = update_install.installer_name(version)

        def failed(reason: str) -> None:
            _log.warning("Could not download %s: %s", name, reason)
            self.cancel_download()
            done(reason)

        def described(reply: QtNetwork.QNetworkReply) -> None:
            asset = asset_in(bytes(reply.read(_MAX_ANSWER).data()), name)
            if asset is None:
                failed("the release has no installer for this computer")
                return
            try:
                self._download = _Download(self._folder / name, *asset)
            except OSError as exc:
                failed(str(exc))
                return
            if self._download.is_there():
                complete()
                return
            address = f"{self._web}/{REPOSITORY}/releases/download/v{version}/{name}"
            self._reply = self._send(address, downloaded, failed, arrived=arrived)

        def complete() -> None:
            if self._download is not None:
                self._installer = self._download.path
                self._download.drop()  # its part, if it was not needed
            self._reply = self._download = None
            done(None)

        def arrived(reply: QtNetwork.QNetworkReply) -> None:
            if self._download is None or reply is not self._reply:
                return
            try:
                self._download.add(bytes(reply.readAll().data()))
            except OSError as exc:
                failed(str(exc))
                return
            progress(self._download.received, self._download.size)

        def downloaded(reply: QtNetwork.QNetworkReply) -> None:
            if self._download is None:
                return
            try:
                self._download.add(bytes(reply.readAll().data()))
                self._download.finish()
            except OSError as exc:
                failed(str(exc))
                return
            complete()

        self._reply = self._send(f"{self._api}/repos/{REPOSITORY}/releases/tags/v{version}", described, failed)

    def cancel_download(self) -> None:
        """End the download that runs, if any, without an answer, and delete what has arrived."""
        reply, self._reply = self._reply, None
        download, self._download = self._download, None
        if reply is not None:
            reply.setProperty("dropped", True)
            reply.abort()
        if download is not None:
            download.drop()

    def start_installer(self) -> None:
        if self._installer is None or self._program is None:
            raise OSError("no installer was downloaded")
        try:
            update_install.start(self._installer, self._program, self._folder / "update.log")
        except subprocess.SubprocessError as exc:
            raise OSError(str(exc)) from exc
        _log.info("Started the installer %s", self._installer)

    def remove_old_downloads(self, version: str) -> None:
        """At the start: delete the installer of this ``version``, and others that were never used."""
        if self._program is not None:
            update_install.remove_old_downloads(self._folder, version)

    # ---- the network -----------------------------------------------------------------
    def _send(
        self,
        address: str,
        succeeded: Callable[[QtNetwork.QNetworkReply], None],
        failed: Failed,
        *,
        head: bool = False,
        arrived: Callable[[QtNetwork.QNetworkReply], None] | None = None,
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
