# SPDX-License-Identifier: Apache-2.0
"""packaging/third_party.py: the licence texts in the frozen app, with a stand-in for the conda environment."""

import json
from pathlib import Path

import pytest

from helpers import ROOT, load_script

GCC = "GPL-3.0-only WITH GCC-exception-3.1"
STIR = "Apache-2.0 AND LicenseRef-PARAPET-license"


@pytest.fixture
def third_party():
    return load_script("third_party", "packaging")


@pytest.fixture
def licences(third_party, tmp_path):
    """Install packages as ``name=(licence, texts it ships)``; return the bundled files as ``{path: text}``."""

    def bundle(**packages):
        prefix = tmp_path / "env"
        (prefix / "conda-meta").mkdir(parents=True)
        for name, (licence, texts) in packages.items():
            cache = tmp_path / "pkgs" / name
            for text in texts:
                (cache / "info" / "licenses").mkdir(parents=True, exist_ok=True)
                (cache / "info" / "licenses" / text).write_text(f"{name}'s own", encoding="utf-8")
            record = {"name": name, "version": "1", "license": licence, "files": [f"lib/{name}.so"]}
            record["extracted_package_dir"] = str(cache)
            (prefix / "conda-meta" / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")
        toc = third_party.license_datas(prefix, [str(prefix / "lib" / f"{n}.so") for n in packages], tmp_path / "work")
        assert {kind for _, _, kind in toc} == {"DATA"}
        with_text = {}
        for dest, src, _ in toc:
            assert dest not in with_text
            with_text[dest] = Path(src).read_text(encoding="utf-8")
        return with_text

    return bundle


def test_gcc_and_sqlite_packages_get_the_texts_they_do_not_ship(licences):
    files = licences(libgcc=(GCC, []), libsqlite=("blessing", []))
    assert "GNU GENERAL PUBLIC LICENSE" in files["licenses/libgcc/GPL-3.0-only.txt"]
    assert "GCC RUNTIME LIBRARY EXCEPTION" in files["licenses/libgcc/GCC-exception-3.1.txt"]
    assert "May you do good and not evil" in files["licenses/libsqlite/blessing.txt"]
    assert "licenses/libgcc/GCC-exception-3.1.txt" in files["licenses/THIRD_PARTY.txt"]


def test_stir_gets_the_texts_its_licence_refers_to(licences):
    files = licences(stir=(STIR, ["LICENSE.txt"]))
    assert files["licenses/stir/LICENSE.txt"] == "stir's own"
    assert "Apache License" in files["licenses/stir/Apache-2.0.txt"]
    assert "Parapet Project" in files["licenses/stir/PARAPET-license.txt"]
    assert "GNU LESSER GENERAL PUBLIC LICENSE" in files["licenses/stir/LGPL-2.1-only.txt"]


def test_the_gpl_comes_with_the_lgpl_3_that_adds_to_it(licences):
    files = licences(pyside6=("LGPL-3.0-only", ["LGPL-3.0-only.txt"]))
    assert "GNU GENERAL PUBLIC LICENSE" in files["licenses/pyside6/GPL-3.0-only.txt"]


def test_pcre2_gets_the_licence_its_own_file_only_points_to(licences):
    files = licences(pcre2=("BSD-3-Clause", ["COPYING"]))
    assert "Philip Hazel" in files["licenses/pcre2/PCRE2-LICENCE.md"]


def test_other_packages_get_only_their_own_texts(licences):
    files = licences(numpy=("BSD-3-Clause", ["LICENSE.txt"]))
    assert [f for f in files if f.startswith("licenses/numpy/")] == ["licenses/numpy/LICENSE.txt"]


@pytest.mark.parametrize("licence", ["MIT", "blessing AND MIT", "LGPL-3.0-only", STIR, "", None])
def test_a_package_without_a_licence_text_fails_the_build(licences, licence):
    """Also what a missing package cache looks like. The texts kept here for STIR and Qt only add to their own."""
    with pytest.raises(SystemExit, match="no licence text for: other 1"):
        licences(libgcc=(GCC, []), other=(licence, []))


def test_the_viewers_own_licence_and_notice_are_bundled(licences):
    files = licences()
    for name in ("LICENSE", "NOTICE"):
        assert files[f"licenses/{name}"] == (ROOT / name).read_text(encoding="utf-8")


def test_notice_says_that_the_installers_contain_stir():
    notice = " ".join((ROOT / "NOTICE").read_text(encoding="utf-8").split())
    assert "installers contain STIR" in notice
    assert "does not contain or redistribute" not in notice
