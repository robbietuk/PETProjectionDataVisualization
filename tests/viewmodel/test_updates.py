# SPDX-License-Identifier: Apache-2.0
"""Offering, downloading and installing a new version, with a stand-in for the network and the installer."""

import json

import pytest

from fakes import FakeUpdateService
from pet_projection_data_visualization.viewmodel import UpdateStep, UpdatesViewModel


def _updates(service: FakeUpdateService, installed_app: bool = True, day: int = 1) -> UpdatesViewModel:
    return UpdatesViewModel("2026.12.0", service, installed_app, stir_version="6.5.0", today=lambda: day)


def _next_session(updates: UpdatesViewModel, service: FakeUpdateService, day: int = 1) -> UpdatesViewModel:
    again = _updates(service, day=day)
    again.restore_settings_text(updates.settings_text_to_save(""))
    again.check_after_start()
    return again


def test_a_new_version_only_shows_the_icon_until_it_is_clicked():
    updates = _updates(FakeUpdateService())
    updates.check_after_start()
    assert updates.available and not updates.panel_open
    updates.toggle_panel()
    assert updates.panel_open and updates.title == "Version 2027.1.0 is out"
    assert "2026.12.0" in updates.viewer_text and "2027.1.0" in updates.viewer_text
    assert "6.5.0" in updates.stir_text and "same download" in updates.stir_text
    assert updates.page.endswith("/releases/tag/v2027.1.0")
    updates.toggle_panel()
    assert updates.available and not updates.panel_open


def test_the_panel_opens_by_itself_once_a_day_and_three_times_per_version():
    service = FakeUpdateService()
    updates = _updates(service)
    updates.remind()
    assert not updates.panel_open  # nothing found yet
    updates.check_after_start()
    opened: list[int] = []
    for day in (1, 1, 2, 3, 4, 5):
        updates = _next_session(updates, service, day)
        updates.remind()
        if updates.panel_open:
            opened.append(day)
    assert opened == [1, 2, 3]
    service.tag = "v2027.1.1"
    updates = _next_session(updates, service, 5)
    updates.remind()
    assert updates.panel_open  # a still newer version


def test_no_reminder_during_the_download_or_outside_the_installed_app():
    service = FakeUpdateService()
    updates = _updates(service)
    updates.check_after_start()
    updates.download()
    updates.remind()
    assert not updates.panel_open
    from_pip = _updates(service, installed_app=False)
    from_pip.check()
    from_pip.close_panel()
    from_pip.remind()
    assert not from_pip.panel_open


@pytest.mark.parametrize("tag", ["v2026.12.0", "v2025.1.0"])
def test_no_offer_without_a_newer_version(tag: str):
    updates = _updates(FakeUpdateService(tag))
    updates.check()
    assert not updates.available and not updates.panel_open and "newest" in updates.status


@pytest.mark.parametrize("tag", [None, "nonsense", "v2027.1.0rc1"])
def test_a_failed_check_only_shows_in_the_settings(tag: str | None):
    updates = _updates(FakeUpdateService(tag))
    updates.check_after_start()
    assert not updates.available and not updates.panel_open and not updates.checking
    assert "Could not check" in updates.status


def test_only_the_installed_app_checks_by_itself_and_only_if_it_may():
    service = FakeUpdateService()
    from_pip = _updates(service, installed_app=False)
    from_pip.check_after_start()
    off = _updates(service)
    off.set_check_at_start(False)
    off.check_after_start()
    assert service.asked == 0
    from_pip.check()
    assert from_pip.panel_open and not from_pip.can_install and "the way you installed it" in from_pip.message
    from_pip.download()
    assert from_pip.step is UpdateStep.OFFER
    unknown = UpdatesViewModel("0.0.0+unknown", service)
    unknown.check()
    assert not unknown.available and "newest release is 2027.1.0" in unknown.status


def test_the_download_goes_on_in_the_background_and_then_asks():
    service = FakeUpdateService()
    updates = _updates(service)
    updates.check()
    updates.download()
    assert updates.step is UpdateStep.DOWNLOAD and service.version == "2027.1.0"
    updates.close_panel()
    service.progress(50_000_000, 150_000_000)
    assert not updates.panel_open and service.cancelled == 0
    assert updates.percent == 33 and "50 of 150 MB" in updates.message and "33%" in updates.icon_text
    updates.install()  # too early
    service.done(None)
    assert updates.panel_open and updates.step is UpdateStep.READY and "ready to install" in updates.title
    assert service.started == 0
    updates.close_panel()
    updates.check()  # opens it again, and keeps what was downloaded
    assert updates.panel_open and updates.step is UpdateStep.READY
    updates.install()
    assert updates.step is UpdateStep.CLOSE and service.started == 1
    updates.close_panel()  # too late
    assert updates.panel_open
    updates.stop()  # the window closes: the installer goes on
    assert not updates.panel_open and service.cancelled == 0


def test_the_panel_says_what_is_downloaded():
    service = FakeUpdateService()
    updates = _updates(service)
    updates.check()
    assert "everything it needs" in updates.message and updates.whole  # not known yet, or not to be found out
    updates.close_panel()
    service.found = (6_400_000, 0, False)
    updates.open_panel()
    assert "only what has changed: 6 MB" in updates.message
    assert updates.stir_text == "Stays at 6.5.0, not downloaded" and "not downloaded" in updates.libraries_text
    updates.download()
    service.progress(1_000_000, 6_400_000)
    assert not service.whole and not updates.whole
    service.progress(1_000_000, 154_000_000)  # it did not work, and the whole installer comes instead
    assert updates.whole and "same download" in updates.stir_text and "same download" in updates.libraries_text


@pytest.mark.parametrize(
    ("found", "libraries", "message"),
    [
        ((32_000_000, 26_000_000, False), "26 MB are new", "32 MB"),
        ((154_000_000, 0, True), "same", "everything: 154 MB"),
    ],
)
def test_the_panel_tells_new_libraries_and_a_new_stir(found: tuple[int, int, bool], libraries: str, message: str):
    service = FakeUpdateService()
    service.found = found
    updates = _updates(service)
    updates.check()
    assert libraries in updates.libraries_text and message in updates.message
    assert ("Stays" in updates.stir_text) is not found[2]


def test_after_a_failed_update_the_whole_installer_is_taken():
    service = FakeUpdateService()
    service.found = (6_400_000, 0, False)
    updates = _updates(service)
    updates.check()
    updates.download()
    service.done(None)
    updates.install()
    again = _next_session(updates, service)
    again.download()
    assert service.whole and again.whole


@pytest.mark.parametrize("by_closing", [False, True])
def test_the_download_can_be_cancelled(by_closing: bool):
    service = FakeUpdateService()
    updates = _updates(service)
    updates.check()
    updates.download()
    if by_closing:
        updates.stop()
    else:
        updates.cancel_download()
    assert service.cancelled == 1 and updates.available and updates.panel_open is not by_closing
    service.progress(1, 2)
    service.done(None)  # a late answer
    assert updates.step is UpdateStep.OFFER and updates.percent == 0


def test_a_failure_can_be_tried_again():
    service = FakeUpdateService()
    updates = _updates(service)
    updates.check()
    updates.download()
    updates.close_panel()
    service.done("no space left")
    assert updates.step is UpdateStep.OFFER and updates.panel_open and "no space left" in updates.message
    updates.download()
    service.done(None)
    service.problem = OSError("blocked by a virus scanner")
    updates.install()
    assert updates.step is UpdateStep.OFFER and "blocked by a virus scanner" in updates.message
    service.problem = None
    updates.download()
    service.done(None)
    updates.install()
    assert updates.step is UpdateStep.CLOSE


def test_the_next_start_says_if_the_update_did_not_finish():
    service = FakeUpdateService()
    updates = _updates(service)
    updates.check()
    updates.download()
    service.done(None)
    updates.install()
    saved = updates.settings_text_to_save("")

    updated = UpdatesViewModel("2027.1.0", service, installed_app=True)
    updated.restore_settings_text(saved)
    updated.check_after_start()
    assert not updated.panel_open and not updated.available

    still_old = _updates(service)
    still_old.restore_settings_text(saved)
    still_old.check_after_start()
    assert still_old.panel_open and "did not finish" in still_old.message
    still_old.download()
    assert still_old.step is UpdateStep.DOWNLOAD
    still_old.stop()
    assert not _next_session(still_old, service).panel_open  # said once


def test_settings_of_another_viewer_stay():
    updates = _updates(FakeUpdateService())
    updates.set_check_at_start(False)
    text = updates.settings_text_to_save('{"check_at_start": true, "reminded": ["2027.1.0", 4, 2]}')
    assert json.loads(text) == {"check_at_start": False, "reminded": ["2027.1.0", 4, 2], "installing": ""}


@pytest.mark.parametrize("damaged", ["", "{", "[]", '{"check_at_start": 1, "reminded": [3], "installing": 5}'])
def test_damaged_settings_are_skipped(damaged: str):
    service = FakeUpdateService()
    updates = _updates(service)
    updates.restore_settings_text(damaged)
    updates.check_after_start()
    assert updates.check_at_start and updates.available
