# SPDX-License-Identifier: Apache-2.0
"""packaging/build_app.py: the self-test of the frozen app, with a stand-in for the app."""

import contextlib
import io
import sys
import types

import pytest

from helpers import ROOT, load_script

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the stand-in app is a shell script")

# reports what check_bundle_isolation asks for, and the Qt platform it was started on
FAKE_APP = """#!/bin/sh
here=$(dirname "$0")
{ echo "stir._stir loaded from $here/_stir.so"
  echo "native library $here/_stir.so"
  echo "platform $QT_QPA_PLATFORM"; } > "$PETPDV_SELF_TEST_LOG"
while [ $# -gt 1 ]; do [ "$1" = --out ] && : > "$2"; shift; done
"""


@pytest.fixture
def build_app(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "packaging"))  # it imports make_installer from its own folder
    return load_script("build_app", "packaging")


@linux_only
@pytest.mark.parametrize(("options", "platform"), [({}, "offscreen"), ({"platform": "xcb"}, "xcb")])
def test_self_test_starts_the_app_on_the_platform_asked_for(build_app, tmp_path, monkeypatch, options, platform):
    monkeypatch.setenv("QT_QPA_PLATFORM", "minimal")  # the caller's own platform does not leak in
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    app = build_app.executable(bundle)
    app.write_text(FAKE_APP, encoding="utf-8")
    app.chmod(0o755)
    build_app.self_test(bundle, ["--demo"], "tag", tmp_path, **options)
    assert f"platform {platform}\n" in (tmp_path / "selftest_tag.txt").read_text(encoding="utf-8")


@linux_only
def test_a_bundled_fontconfig_fails_the_self_test(build_app, tmp_path):
    report = f"stir._stir loaded from {tmp_path}/_stir.so\nnative library {{}}/libfontconfig.so.1\n"
    build_app.check_bundle_isolation(report.format("/usr/lib/x86_64-linux-gnu"), tmp_path, "tag")
    with pytest.raises(SystemExit, match="fontconfig must come from the system"):
        build_app.check_bundle_isolation(report.format(tmp_path), tmp_path, "tag")


def make_app(build_app, folder, script):
    """A stand-in for the installed app that runs ``script`` between its report and its screenshot."""
    folder.mkdir()
    app = build_app.executable(folder)
    app.write_text(FAKE_APP.replace("while ", f"{script}\nwhile "), encoding="utf-8")
    app.chmod(0o755)
    return folder


def make_environment(folder):
    (folder / "conda-meta").mkdir(parents=True)
    (folder / "fonts.conf").touch()
    return folder


@linux_only
@pytest.mark.parametrize(
    "message",
    ["Fontconfig error: Cannot load default config file: No such file: (null)", "Error in <TROOT::ReadGitInfo>: x"],
)
def test_a_missing_file_that_the_app_only_prints_about_fails_the_self_test(build_app, tmp_path, message):
    bundle = make_app(build_app, tmp_path / "bundle", f"echo '{message}' >&2")  # on stderr, not in the report
    with pytest.raises(SystemExit, match=message.split(":", maxsplit=1)[0]):
        build_app.self_test(bundle, ["--demo"], "tag", tmp_path)


@linux_only
def test_the_app_is_tested_without_the_variables_of_the_build_environment(build_app, tmp_path, monkeypatch):
    prefix = make_environment(tmp_path / "env")
    monkeypatch.setattr(build_app.sys, "prefix", str(prefix))
    monkeypatch.setenv("ROOTSYS", str(prefix))
    monkeypatch.setenv("XDG_DATA_DIRS", f"{prefix}/share:/usr/share")
    monkeypatch.setenv("KEPT", f"{prefix}2/share")  # another environment
    bundle = make_app(build_app, tmp_path / "bundle", 'echo "root=$ROOTSYS xdg=$XDG_DATA_DIRS kept=$KEPT"')
    build_app.self_test(bundle, ["--demo"], "tag", tmp_path)
    output = (tmp_path / "selftest_tag_output.txt").read_text(encoding="utf-8")
    assert f"root= xdg=/usr/share kept={prefix}2/share\n" in output


@linux_only
def test_the_installed_app_opens_the_sample_without_the_build_environment(build_app, tmp_path, monkeypatch):
    prefix = make_environment(tmp_path / "env")
    monkeypatch.setattr(build_app.sys, "prefix", str(prefix))
    app = make_app(
        build_app, tmp_path / "bundle", f'echo "opens $1 on $QT_QPA_PLATFORM"; [ ! -e "{prefix}" ] || exit 1'
    )
    build_app.check_installed(app, "scan.hs", tmp_path, x11=True, hide_environment=True)
    opened = {p.name: p.read_text(encoding="utf-8") for p in tmp_path.glob("selftest_*_output.txt")}
    assert opened == {
        "selftest_installed_output.txt": "opens --demo on offscreen\n",
        "selftest_installed_stir_output.txt": "opens scan.hs on offscreen\n",
        "selftest_x11_output.txt": "opens --demo on xcb\n",
    }
    assert (prefix / "fonts.conf").exists()  # back in its place


@linux_only
def test_the_build_environment_comes_back_after_a_failed_test(build_app, tmp_path, monkeypatch):
    prefix = make_environment(tmp_path / "env")
    monkeypatch.setattr(build_app.sys, "prefix", str(prefix))
    app = make_app(build_app, tmp_path / "bundle", "exit 3")
    with pytest.raises(SystemExit, match="exit status 3"):
        build_app.check_installed(app, None, tmp_path, x11=False, hide_environment=True)
    assert (prefix / "fonts.conf").exists()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not move any environment")
def test_a_python_that_is_not_a_conda_environment_is_never_moved(build_app, tmp_path, monkeypatch):
    prefix = tmp_path / "usr"
    prefix.mkdir()
    monkeypatch.setattr(build_app.sys, "prefix", str(prefix))
    with pytest.raises(SystemExit, match="not a conda environment"), build_app.environment_hidden():
        pass
    assert prefix.exists()


@linux_only
def test_an_app_that_writes_to_the_build_environment_fails_and_the_environment_comes_back(
    build_app, tmp_path, monkeypatch
):
    prefix = make_environment(tmp_path / "env")
    monkeypatch.setattr(build_app.sys, "prefix", str(prefix))
    # as conda's fontconfig does with its cache
    app = make_app(build_app, tmp_path / "bundle", f'mkdir -p "{prefix}/var"; : > "{prefix}/var/cache"')
    with pytest.raises(SystemExit, match="wrote to the build environment"):
        build_app.check_installed(app, None, tmp_path, x11=False, hide_environment=True)
    assert sorted(p.name for p in prefix.iterdir()) == ["conda-meta", "fonts.conf"]


@linux_only
def test_output_that_the_terminal_cannot_show_does_not_hide_the_failure(build_app, tmp_path, monkeypatch):
    bundle = make_app(build_app, tmp_path / "bundle", "printf 'caf\\351\\n'; exit 3")
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(io.BytesIO(), encoding="cp1252"))  # as on Windows
    with pytest.raises(SystemExit, match="exit status 3"):
        build_app.self_test(bundle, ["--demo"], "tag", tmp_path)


@pytest.mark.parametrize(
    ("variable", "option", "hidden"),
    [
        ("GITHUB_ACTIONS", [], True),
        ("GITHUB_ACTIONS", ["--no-hide-environment"], False),
        ("CI", [], False),  # also set by other tools on a developer's computer
        ("CI", ["--hide-environment"], True),
    ],
)
def test_the_environment_is_hidden_on_github_or_when_asked(build_app, monkeypatch, variable, option, hidden):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv(variable, "true")
    assert build_app.build_parser().parse_args(option).hide_environment is hidden


def test_the_version_is_written_before_the_app_is_frozen(build_app, tmp_path, monkeypatch):
    """Otherwise a build outside CI has the version of the last install, or 0.0.0."""
    done: list[object] = []
    monkeypatch.setitem(sys.modules, "stir", types.SimpleNamespace(__file__="stir"))
    monkeypatch.setattr(sys, "argv", ["build_app.py", "--installer", "--dist", str(tmp_path), "--work", str(tmp_path)])
    monkeypatch.setattr(build_app, "run", lambda *command: done.append(command[1:]))
    monkeypatch.setattr(build_app, "app_version", lambda: "2026.12.0" if done else "0.0.0+unknown")
    monkeypatch.setattr(build_app, "freeze", lambda dist, work: done.append("freeze") or tmp_path)
    monkeypatch.setattr(build_app, "self_test", lambda *args: None)
    monkeypatch.setattr(build_app, "check_installed", lambda *args, **kwargs: None)
    checks = ("refused_while_open", "interrupted", "folder_choice", "update", "small_update")
    for check in (f"check_{name}" for name in checks):
        monkeypatch.setattr(build_app.update_test, check, lambda *args: None)
    installer = tmp_path / "installer"
    installer.touch()
    monkeypatch.setattr(
        build_app.make_installer, "build", lambda bundle, version, dist: done.append(version) or installer
    )
    monkeypatch.setattr(build_app.make_installer, "build_small", lambda *args: installer)
    monkeypatch.setattr(build_app.make_parts, "build", lambda *args: (installer, installer))
    monkeypatch.setattr(build_app.make_installer, "installed", contextlib.nullcontext)
    build_app.main()
    assert done == [("-m", "pip", "install", "--no-deps", "-e", ROOT), "freeze", "2026.12.0"]
