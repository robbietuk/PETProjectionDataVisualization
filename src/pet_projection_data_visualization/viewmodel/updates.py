# SPDX-License-Identifier: Apache-2.0
"""View model of updates: tells when a new version is out, and lets the installed app replace itself with it.

The network and the installer are injected as an ``UpdateService`` (``updater/self_update.py``).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Mapping
from enum import Enum
from typing import Protocol, cast

from ..model.release_version import is_newer, released_version
from .error_log import log_error
from .observable import ObservableObject, Observed

RELEASES_PAGE = "https://github.com/robbietuk/PETProjectionDataVisualization/releases"

REMIND_AFTER_MS = 60_000  # from the start: not at once, when the user has just begun something
MAX_REMINDERS = 3  # for one version, on different days; the icon stays

_log = logging.getLogger(__name__)


class UpdateService(Protocol):
    """Nothing here waits: the answers come later, on the same thread."""

    @property
    def can_install(self) -> bool:
        """Whether this is an installed app that its installer can replace."""
        ...

    def ask_latest(self, answer: Callable[[str | None], None]) -> None:
        """Call ``answer`` once with the tag of the newest release, or with None if that fails."""
        ...

    def look_at(self, version: str, answer: Callable[[int, int, bool], None]) -> None:
        """Find out how much there is to download for ``version``. ``answer`` gets the bytes, those of them that are
        for libraries, and whether it is the whole app with STIR. It is not called if that fails."""
        ...

    def download(
        self,
        version: str,
        progress: Callable[[int, int], None],
        done: Callable[[str | None], None],
        whole: bool = False,
    ) -> None:
        """Download what ``version`` needs, or the ``whole`` installer, and check it. ``progress`` gets the bytes so
        far and in all, and ``done`` the reason if it failed, else None."""
        ...

    def cancel_download(self) -> None:
        """End the download that runs, if any. ``done`` is not called then."""
        ...

    def start_installer(self) -> None:
        """Start what installs the downloaded version once the viewer has closed. Raises ``OSError``."""
        ...


class UpdateStep(Enum):
    OFFER = "offer"  # nothing has been done yet, or the last try failed
    DOWNLOAD = "download"  # in the background: the viewer can be used meanwhile
    READY = "ready"  # downloaded and checked: asks whether to install it now
    CLOSE = "close"  # the installer waits for the viewer to close


class UpdatesViewModel(ObservableObject):
    status: Observed[str] = Observed("")  # the version in use, and what the last check found
    checking: Observed[bool] = Observed(False)
    check_at_start: Observed[bool] = Observed(True)  # remembered between sessions
    available: Observed[bool] = Observed(False)  # a new version is out: the icon in the top bar
    panel_open: Observed[bool] = Observed(False)
    step: Observed[UpdateStep] = Observed(UpdateStep.OFFER)
    message: Observed[str] = Observed("")  # the panel's text
    percent: Observed[int] = Observed(0)  # of the download
    size: Observed[int] = Observed(0)  # bytes to download; 0 as long as that is not known
    whole: Observed[bool] = Observed(True)  # everything is downloaded, not only what has changed

    def __init__(
        self,
        version: str = "",
        service: UpdateService | None = None,
        installed_app: bool = False,
        stir_version: str = "",
        today: Callable[[], int] = lambda: 0,
    ) -> None:
        """``version`` is the one in use. Without a ``service`` nothing can be checked. ``installed_app``: made by an
        installer. Only that one checks by itself. ``stir_version``: of the STIR in the app, if known. ``today`` returns the number of the day, for the reminders."""
        super().__init__()
        self._version = version
        self._service = service
        self.installed_app = installed_app
        self._latest = ""  # the newest version, once a check has found it to be newer
        self._libraries = 0  # bytes of ``size`` that are for libraries
        self._today = today
        self._stir_version = stir_version
        # the version that the last reminder was about, its day, and how many there were for that version
        self._reminded: tuple[str, int, int] = ("", 0, 0)
        self._whole_next = False  # an update did not work: take the whole installer
        self._installing = ""  # the version whose installer was started: the next start tells whether it worked
        self._as_saved = self._settings()
        self.status = f"Version {version}"

    @property
    def can_check(self) -> bool:
        return self._service is not None

    @property
    def can_install(self) -> bool:
        """Whether the viewer can install the new version itself; else the user has to, from ``page``."""
        return self.installed_app and self._service is not None and self._service.can_install

    @property
    def title(self) -> str:
        return f"Version {self._latest} is " + ("ready to install" if self.step is UpdateStep.READY else "out")

    @property
    def viewer_text(self) -> str:
        """The panel's line about the viewer."""
        return f"{self._version} \N{RIGHTWARDS ARROW} {self._latest}"

    @property
    def stir_text(self) -> str:
        """The panel's line about STIR."""
        if not self.whole:
            stays = f"at {self._stir_version}" if self._stir_version else "as it is"
            return f"Stays {stays}, not downloaded"
        have = f"{self._stir_version} now, " if self._stir_version else ""
        return f"{have}comes in the same download"

    @property
    def libraries_text(self) -> str:
        """The panel's line about Qt, numpy and the other libraries."""
        if self.whole:
            return "Come in the same download"
        if not self._libraries:
            return "Stay as they are, not downloaded"
        return f"{_megabytes(self._libraries)} are new, the others stay"

    @property
    def icon_text(self) -> str:
        """What the icon in the top bar says when pointed at."""
        if self.step is UpdateStep.DOWNLOAD:
            return f"Downloading version {self._latest}: {self.percent}%"
        return self.title

    @property
    def page(self) -> str:
        """The web page of the new version, with what has changed and the installers."""
        return f"{RELEASES_PAGE}/tag/v{self._latest}" if self._latest else RELEASES_PAGE

    # ---- commands --------------------------------------------------------------------
    def check_after_start(self) -> None:
        """What the installed app does by itself: say if the last update did not finish, else check for a new version
        unless the user has switched that off."""
        if not self.installed_app:
            return
        tried, self._installing = self._installing, ""
        if released_version(tried) and is_newer(tried, self._version):
            with self.transaction():
                self._latest, self.available = tried, True
                self.status = f"Version {self._version}. Version {tried} is out."
                self.message = (
                    f"The update to version {tried} did not finish, so this is still version {self._version}. "
                    "You can go on with it, or try again."
                )
                self.panel_open = True
                self._whole_next = True  # whatever went wrong with a small download, this does not depend on it
        elif self.check_at_start:
            self._check(asked_for=False)

    def check(self) -> None:
        """The user's own check: opens the panel also for a version that was offered before."""
        if self.step is UpdateStep.OFFER:
            self._check(asked_for=True)
        else:
            self.open_panel()

    def set_check_at_start(self, on: bool) -> None:
        self.check_at_start = on

    def open_panel(self) -> None:
        if self.available and not self.panel_open:
            with self.transaction():
                if self.step is UpdateStep.OFFER:
                    self.message = self._offer()
                self.panel_open = True
            self._look()

    def close_panel(self) -> None:
        """*Remind me later*, or a click elsewhere, also during the download, which goes on. The icon stays."""
        if self.step is not UpdateStep.CLOSE:
            self.panel_open = False

    def toggle_panel(self) -> None:
        """The icon was clicked."""
        if self.panel_open:
            self.close_panel()
        else:
            self.open_panel()

    def remind(self) -> None:
        """Open the panel for a new version by itself: once a day, and ``MAX_REMINDERS`` times at most, which is what
        Microsoft's guidelines say for updates that can wait. The view calls it ``REMIND_AFTER_MS`` after the version
        was found."""
        version, day, times = self._reminded
        if version != self._latest:
            day, times = -1, 0
        today = self._today()
        if not self.installed_app or self.step is not UpdateStep.OFFER or day == today or times >= MAX_REMINDERS:
            return
        if self.available and not self.panel_open:
            self._reminded = (self._latest, today, times + 1)
            self.open_panel()

    def stop(self) -> None:
        """The window closes: end the download. An installer that waits for the end of the viewer goes on."""
        self.cancel_download()
        self.panel_open = False

    def cancel_download(self) -> None:
        if self._service is not None and self.step is UpdateStep.DOWNLOAD:
            self._service.cancel_download()
            with self.transaction():
                self.step, self.percent, self.message = UpdateStep.OFFER, 0, self._offer()

    def download(self) -> None:
        """Download the new version, while the viewer can be used."""
        if self._service is None or not self.can_install or not self._latest or self.step is not UpdateStep.OFFER:
            return
        with self.transaction():
            self.step, self.percent, self.message = UpdateStep.DOWNLOAD, 0, "Downloading..."
        self._service.download(self._latest, self._progressed, self._downloaded, self._whole_next)

    def install(self) -> None:
        """Install the downloaded version. ``step`` becomes CLOSE when the window has to close."""
        if self._service is None or self.step is not UpdateStep.READY:
            return
        try:
            self._service.start_installer()
        except OSError as exc:
            log_error(_log, f"Could not start the installer: {exc}", exc)
            self._failed(str(exc))
            self._whole_next = True
            return
        self._installing = self._latest
        with self.transaction():
            self.step, self.message = UpdateStep.CLOSE, "The viewer closes now, to be replaced."

    # ---- the service's answers -------------------------------------------------------
    def _check(self, asked_for: bool) -> None:
        if self._service is None or self.checking or self.panel_open:
            return
        with self.transaction():
            self.checking = True
            self.status = f"Version {self._version}. Checking..."
        self._service.ask_latest(lambda tag: self._answered(tag, asked_for))

    def _answered(self, tag: str | None, asked_for: bool) -> None:
        latest = released_version(tag or "")
        newer = latest is not None and is_newer(latest, self._version)
        with self.transaction():
            self.checking = False
            if latest is None:
                self.status = f"Version {self._version}. Could not check for a new version."
                return
            if newer is None:
                self.status = f"Version {self._version}. The newest release is {latest}."
            elif newer:
                self.status = f"Version {self._version}. Version {latest} is out."
            else:
                self.status = f"Version {self._version}. This is the newest version."
            if self.step is not UpdateStep.OFFER:  # started since the check: its version stays
                return
            if latest != self._latest:
                self.size, self.whole, self._libraries = 0, True, 0
            self._latest = latest if newer else ""
            self.available = bool(newer)
        if newer and asked_for:
            self.open_panel()

    def _look(self) -> None:
        """Find out the size of the download, once for each version."""
        if self._service is None or not self.can_install or self.size or self._whole_next:
            return
        version = self._latest

        def answer(size: int, libraries: int, whole: bool) -> None:
            self._looked(version, size, libraries, whole)

        self._service.look_at(version, answer)

    def _looked(self, version: str, size: int, libraries: int, whole: bool) -> None:
        if version != self._latest or self._whole_next:
            return
        with self.transaction():
            offered = self._offer()
            self.size, self._libraries, self.whole = size, libraries, whole
            if self.step is UpdateStep.OFFER and self.message == offered:  # not the reason of a failure
                self.message = self._offer()

    def _offer(self) -> str:
        if self.can_install:
            what = "The new version is downloaded with everything it needs."
            if self.size:
                only = "everything" if self.whole else "only what has changed"
                what = f"This downloads {only}: {_megabytes(self.size)}."
            return f"{what} You can go on working meanwhile, and choose when to install it."
        how = "Update it the way you installed it."
        if self.installed_app:
            how = "Download its installer from the web page, close the viewer, and run it. Your settings stay."
        return f"You have version {self._version}. {how}"

    def _progressed(self, received: int, size: int) -> None:
        if self.step is not UpdateStep.DOWNLOAD:
            return
        with self.transaction():
            if self.size and size != self.size:  # the small download failed, and all of it comes instead
                self.whole = True
            self.size = size
            self.percent = 100 * received // max(size, 1)
            self.message = (
                f"Downloading: {received / 1e6:.0f} of {size / 1e6:.0f} MB. You can go on working. If you close the "
                "viewer, the download stops."
            )

    def _downloaded(self, problem: str | None) -> None:
        if self.step is not UpdateStep.DOWNLOAD:
            return
        if problem is not None:
            self._failed(problem)
            return
        with self.transaction():
            self.step, self.percent = UpdateStep.READY, 100
            self.message = (
                "The viewer closes, the installer replaces it, and the new version opens. This takes about a minute. "
                "Your settings and files stay."
            )
            self.panel_open = True

    def _failed(self, problem: str) -> None:
        with self.transaction():
            self.step, self.percent = UpdateStep.OFFER, 0
            self.message = f"The update failed: {problem}. Nothing was changed. Try again, or use the web page."
            self.panel_open = True

    # ---- between sessions ------------------------------------------------------------
    def _settings(self) -> dict[str, object]:
        return {"check_at_start": self.check_at_start, "reminded": list(self._reminded), "installing": self._installing}

    def restore_settings_text(self, text: str) -> None:
        """Restore what ``settings_text_to_save`` returned in an earlier session. Damaged values are skipped."""
        saved = _parsed(text)
        on, reminded, installing = saved.get("check_at_start"), saved.get("reminded"), saved.get("installing")
        if isinstance(on, bool):
            self.check_at_start = on
        match reminded:
            case [str(version), int(day), int(times)]:
                self._reminded = (version, day, times)
            case _:
                pass
        if isinstance(installing, str):
            self._installing = installing
        self._as_saved = self._settings()

    def settings_text_to_save(self, stored: str) -> str:
        """The text to replace ``stored`` with. Another viewer may have saved it since this one started: its choices
        stay, except the ones changed here."""
        own = self._settings()
        changed = {k: v for k, v in own.items() if v != self._as_saved[k]}
        self._as_saved = own
        return json.dumps({**own, **_parsed(stored), **changed})


def _megabytes(size: int) -> str:
    return f"{max(size / 1e6, 1):.0f} MB"


def _parsed(text: str) -> Mapping[str, object]:
    try:
        saved: object = json.loads(text)
    # guardlint: ignore[exceptions/no-silent-fallback] a damaged settings file must not stop the viewer
    except ValueError:
        return {}
    return {str(k): v for k, v in cast(dict[object, object], saved).items()} if isinstance(saved, dict) else {}
