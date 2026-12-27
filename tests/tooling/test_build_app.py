# SPDX-License-Identifier: Apache-2.0
"""packaging/build_app.py: the self-test of the frozen app, with a stand-in for the app."""

import sys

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
