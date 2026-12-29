# SPDX-License-Identifier: Apache-2.0
"""The STIR setup window's view model, and when the main view model asks for it."""

import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from fakes import small_demo
from helpers import ROOT, need
from pet_projection_data_visualization.model import StirCheck, StirNotFoundError
from pet_projection_data_visualization.sources import make_demo_source
from pet_projection_data_visualization.sources.loader import make_source
from pet_projection_data_visualization.viewmodel import StirSetupViewModel, ViewerViewModel


class FakeService:
    python_version = "3.99"

    def __init__(self, ok=True, initial=""):
        self.ok = ok
        self.initial = initial
        self.tested, self.saved, self.applied = [], [], []
        self.on_apply = None
        self.todo = None
        self.running = None  # the path under test
        self.held = False  # the test takes until this is False again
        self.cancelled = []

    def initial_path(self):
        return self.initial

    def start_test(self, path):
        self.tested.append(path)
        self.running = path

    def finished_test(self):
        if self.running is None or self.held:
            return None
        self.running = None
        return StirCheck(True, "fine") if self.ok else StirCheck(False, "built for Python 3.9", True)

    def cancel_test(self):
        self.cancelled.append(self.running)
        self.running = None

    def save(self, path):
        self.saved.append(path)
        return "/cfg/config.json"

    def apply(self, path, file):
        self.applied.append((path, file))
        if self.on_apply:
            self.on_apply()
        return self.todo


def run(command: Callable[[], None], setup: StirSetupViewModel) -> StirSetupViewModel:
    """Press Test or Save, and let the test end."""
    command()
    setup.poll()
    assert not setup.testing
    return setup


# ---- StirSetupViewModel ----------------------------------------------------------------------
def test_setup_starts_with_the_initial_path_and_explains_what_is_missing():
    s = StirSetupViewModel(FakeService(initial="/opt/stir"), "/data/scan.hs")
    assert s.path == "/opt/stir" and s.result is None and s.saved_path is None
    assert "scan.hs" in s.explanation and "STIR" in s.explanation
    how_to = " ".join(text for pair in s.how_to for text in pair)
    assert "conda env list" in how_to and "CMAKE_INSTALL_PREFIX" in how_to
    assert "Python 3.99," in how_to and "python=3.99 " in how_to


def test_test_removes_the_quotes_and_reports_the_result():
    svc = FakeService()
    s = StirSetupViewModel(svc, "a.hs")
    notes = []
    s.subscribe(notes.append)
    s.set_path('  "~/stir"  ')
    run(s.test, s)
    assert need(s.result).ok and need(s.result).message == "fine"
    assert svc.tested == ["~/stir"]  # the service knows the home folder
    notes.clear()
    run(s.test, s)  # same result: only the test itself is announced
    assert notes == [frozenset({"testing"})] * 2


def test_editing_the_path_clears_the_old_result():
    s = StirSetupViewModel(FakeService(), "a.hs")
    run(s.test, s)
    s.set_path("/other")
    assert s.result is None and s.path == "/other"


def test_save_refuses_a_path_that_does_not_work():
    svc = FakeService(ok=False)
    s = StirSetupViewModel(svc, "a.hs")
    s.set_path("/bad")
    run(s.save, s)
    assert svc.saved == [] and s.saved_path is None
    assert (
        not need(s.result).ok
        and "built for Python 3.9" in need(s.result).message
        and "Not saved" in need(s.result).message
    )


def test_save_stores_a_working_path_and_apply_uses_it():
    svc = FakeService()
    s = StirSetupViewModel(svc, "a.hs")
    s.apply()  # nothing saved yet: nothing happens
    assert svc.applied == []
    s.set_path("/good")
    run(s.save, s)
    assert svc.saved == ["/good"] and s.saved_path == "/good" and "/cfg/config.json" in need(s.result).message
    s.apply()
    assert svc.applied == [("/good", "a.hs")]


@pytest.mark.parametrize("command", [StirSetupViewModel.test, StirSetupViewModel.save])
@pytest.mark.parametrize("ok", [True, False])
def test_testing_lasts_until_the_test_ends_and_ends_together_with_the_result(
    command: Callable[[StirSetupViewModel], None], ok: bool
):
    svc = FakeService(ok=ok)
    s = StirSetupViewModel(svc, "a.hs")
    seen: list[tuple[bool, bool, int]] = []  # testing, has a result, tests run so far
    s.subscribe(lambda _names: seen.append((s.testing, s.result is not None, len(svc.tested))))
    svc.held = True
    command(s)
    s.poll()  # not finished yet
    assert seen == [(True, False, 1)] and svc.saved == []
    svc.held = False
    s.poll()
    assert seen == [(True, False, 1), (False, True, 1)]


@pytest.mark.parametrize("command", [StirSetupViewModel.test, StirSetupViewModel.save])
def test_testing_ends_when_the_test_itself_fails(
    command: Callable[[StirSetupViewModel], None], monkeypatch: pytest.MonkeyPatch
):
    svc = FakeService()
    s = StirSetupViewModel(svc, "a.hs")

    def broken() -> StirCheck:
        raise RuntimeError("no child process")

    monkeypatch.setattr(svc, "finished_test", broken)
    command(s)
    with pytest.raises(RuntimeError, match="no child process"):
        s.poll()
    assert not s.testing and s.result is None


def test_save_after_a_good_test_of_the_same_path_does_not_test_again():
    svc = FakeService()
    s = StirSetupViewModel(svc, "a.hs")
    s.set_path("/good")
    run(s.test, s)
    s.save()
    assert s.saved_path == "/good" and not s.testing and svc.tested == ["/good"]


def test_save_tests_again_after_a_bad_test_or_a_changed_path():
    svc = FakeService(ok=False)
    s = StirSetupViewModel(svc, "a.hs")
    s.set_path("/a")
    run(s.test, s)
    run(s.save, s)
    assert svc.tested == ["/a", "/a"] and svc.saved == []
    svc.ok = True
    run(s.test, s)
    s.set_path("/b")
    run(s.save, s)
    assert svc.tested == ["/a", "/a", "/a", "/b"] and svc.saved == ["/b"]


def test_a_second_command_while_testing_does_nothing():
    svc = FakeService()
    svc.held = True
    s = StirSetupViewModel(svc, "a.hs")
    s.test()
    s.save()
    s.test()
    svc.held = False
    s.poll()
    assert len(svc.tested) == 1 and svc.saved == [] and s.saved_path is None


@pytest.mark.parametrize("stop", [StirSetupViewModel.cancel, lambda s: s.set_path("/other")], ids=["cancel", "edit"])
def test_a_stopped_save_saves_nothing(stop: Callable[[StirSetupViewModel], None]):
    svc = FakeService()
    s = StirSetupViewModel(svc, "a.hs")
    s.set_path("/good")
    s.save()
    stop(s)
    assert svc.cancelled == ["/good"] and not s.testing
    s.poll()
    assert svc.saved == [] and s.saved_path is None and s.result is None
    stop(s)  # nothing runs any more
    assert svc.cancelled == ["/good"]


# ---- when the viewer asks for the setup window ---------------------------------------------
@pytest.fixture
def no_stir(monkeypatch):
    monkeypatch.setitem(sys.modules, "stir", None)  # makes `import stir` fail
    monkeypatch.delenv("STIR_PYTHON_PATH", raising=False)


def real_loader_vm(service):
    return ViewerViewModel(
        source_factory=lambda obj: make_source(obj), demo_factory=make_demo_source, stir_setup=service
    )


def test_opening_a_hs_file_without_stir_asks_for_setup(tmp_path, no_stir):
    (tmp_path / "scan.hs").write_text("!INTERFILE :=\n", encoding="utf-8")
    vm = real_loader_vm(FakeService())
    notes = []
    vm.subscribe(notes.append)
    assert not vm.load(str(tmp_path / "scan.hs"))
    assert vm.stir_setup_file == str(tmp_path / "scan.hs") and "scan.hs because STIR isn't set up" in need(vm.error)
    vm.load(tmp_path / "scan.hs")  # a second failure asks again
    assert "stir_setup_file" in notes[-1]
    setup = need(vm.open_stir_setup())
    assert setup.file == str(tmp_path / "scan.hs") and vm.open_stir_setup() is setup


@pytest.mark.parametrize("guide", ["README.md", "docs/INSTALL.md"])
def test_the_guides_quote_the_message_shown_without_stir(tmp_path, no_stir, guide):
    path = ROOT / guide
    if not path.is_file():
        pytest.skip("the sdist does not ship docs/")
    (tmp_path / "scan.hs").write_text("!INTERFILE :=\n", encoding="utf-8")
    vm = real_loader_vm(FakeService())
    assert not vm.load(str(tmp_path / "scan.hs"))
    first_sentence = need(vm.error).split(". ")[0]
    assert f"*{first_sentence}*" in " ".join(path.read_text(encoding="utf-8").split())


def test_numpy_files_and_the_demo_never_ask_for_setup(tmp_path, no_stir):
    np.save(tmp_path / "x.npy", np.zeros((4, 3, 5), dtype=np.float32))
    (tmp_path / "broken.npz").write_text("not a zip", encoding="utf-8")
    vm = real_loader_vm(FakeService())
    assert vm.load(str(tmp_path / "x.npy"))
    assert not vm.load(str(tmp_path / "broken.npz"))
    assert vm.load_demo()
    assert not vm.load(str(tmp_path / "missing.hs"))  # a typo is not a missing STIR
    assert vm.stir_setup_file is None and vm.open_stir_setup() is None


def test_other_errors_and_non_path_objects_do_not_ask_for_setup():
    def factory(obj):
        raise StirNotFoundError("no stir") if not isinstance(obj, str) else OSError("bad file")

    vm = ViewerViewModel(factory, stir_setup=FakeService())
    assert not vm.load("a.hs") and not vm.load(object())
    assert vm.stir_setup_file is None


def test_without_a_setup_service_there_is_no_setup_window(tmp_path, no_stir):
    (tmp_path / "scan.hs").write_text("", encoding="utf-8")
    vm = ViewerViewModel(lambda obj: make_source(obj))
    assert not vm.load(str(tmp_path / "scan.hs"))
    assert vm.stir_setup_file is None and vm.open_stir_setup() is None


def test_cancelled_setup_just_closes():
    svc = FakeService()
    vm = ViewerViewModel(lambda obj: (_ for _ in ()).throw(StirNotFoundError("x")), stir_setup=svc)
    vm.load("a.hs")
    vm.open_stir_setup()
    assert not vm.finish_stir_setup()
    assert vm.stir_setup_file is None and svc.applied == []


def test_saved_setup_applies_the_path_and_opens_the_file_again():
    svc = FakeService()
    stir_found = []
    svc.on_apply = lambda: stir_found.append(True)  # e.g. Windows: no restart, the path is now used

    def factory(obj):
        if not stir_found:
            raise StirNotFoundError("no stir")
        return small_demo()

    vm = ViewerViewModel(factory, stir_setup=svc)
    assert not vm.load("a.hs")
    setup = need(vm.open_stir_setup())
    setup.set_path("/good")
    run(setup.save, setup)
    assert vm.finish_stir_setup()
    assert svc.applied == [("/good", "a.hs")] and vm.loaded and vm.error is None and vm.stir_setup_file is None


@pytest.mark.parametrize("asked", ["a.hs", "other.hs"])
def test_the_last_data_opens_where_the_user_left_off_once_stir_is_set_up(asked: str):
    svc = FakeService()
    stir_found = [True]
    svc.on_apply = lambda: stir_found.append(True)

    def factory(obj):
        if not stir_found:
            raise StirNotFoundError("no stir")
        return small_demo()

    vm = ViewerViewModel(factory, stir_setup=svc, file_exists=lambda _path: True)
    assert vm.load("a.hs")
    vm.pane.set_value("tof", 0)
    stored = vm.session_text_to_save("")
    stir_found.clear()
    vm = ViewerViewModel(factory, stir_setup=svc, file_exists=lambda _path: True)
    assert vm.find_last_session(stored, interrupted=False) and not vm.reopen_last_session(by_itself=True)
    assert not (vm.reopen_last_session() if asked == "a.hs" else vm.load(asked))
    setup = need(vm.open_stir_setup())
    setup.set_path("/good")
    run(setup.save, setup)
    assert vm.finish_stir_setup()
    assert Path(vm.source_path).name == asked
    assert (vm.pane.dimension("tof").value == 0) is (asked == "a.hs")


def test_the_stir_status_is_read_again_after_the_setup():
    svc = FakeService()
    status = [(False, "missing")]
    svc.on_apply = lambda: status.append((True, "found"))

    def factory(obj):
        if not status[-1][0]:
            raise StirNotFoundError("no stir")
        return small_demo()

    vm = ViewerViewModel(factory, stir_setup=svc, stir_probe=lambda: status[-1])
    assert not vm.load("a.hs") and (vm.stir_available, vm.stir_status) == (False, "missing")
    setup = need(vm.open_stir_setup())
    setup.set_path("/good")
    run(setup.save, setup)
    assert vm.finish_stir_setup()
    assert (vm.stir_available, vm.stir_status) == (True, "found")


def test_save_reports_a_settings_file_that_cannot_be_written(monkeypatch):
    svc = FakeService()
    monkeypatch.setattr(svc, "save", lambda path: (_ for _ in ()).throw(PermissionError("read-only")))
    s = StirSetupViewModel(svc, "a.hs")
    s.set_path("/good")
    run(s.save, s)
    assert s.saved_path is None and not need(s.result).ok and "read-only" in need(s.result).message


def test_a_path_that_cannot_take_effect_now_is_explained_instead_of_asking_again():
    svc = FakeService()
    svc.todo = "Set LD_LIBRARY_PATH and start Python again"
    loads = []

    def factory(obj):
        loads.append(obj)
        raise StirNotFoundError("no stir")

    vm = ViewerViewModel(factory, stir_setup=svc)
    vm.load("a.hs")
    setup = need(vm.open_stir_setup())
    setup.set_path("/good")
    run(setup.save, setup)
    assert not vm.finish_stir_setup()
    assert vm.error == svc.todo and vm.stir_setup_file is None and loads == ["a.hs"]


def test_the_setup_says_why_a_stir_that_was_found_did_not_load():
    def failing(cause):
        def factory(obj):
            raise StirNotFoundError("long help text") from cause

        vm = ViewerViewModel(factory, stir_setup=FakeService())
        vm.load("a.hs")
        return need(vm.open_stir_setup())

    setup = failing(ImportError("libstir.so: cannot open shared object file"))
    assert not need(setup.result).ok and "libstir.so" in need(setup.result).message
    setup.set_path("/other")
    assert setup.result is None
    assert failing(ModuleNotFoundError("No module named 'stir'", name="stir")).result is None  # nothing to add
