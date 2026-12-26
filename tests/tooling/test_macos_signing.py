# SPDX-License-Identifier: Apache-2.0
"""packaging/macos_signing.py: when the Mac app is signed for real, what is signed, and what Apple's answer means."""

import json
import os
import plistlib
import subprocess
import sys
from base64 import b64encode
from pathlib import Path

import macos_signing as ms
import pytest

from helpers import ROOT

SECRETS = {name: f"value of {name}" for name in ms.SECRETS}
MACH_O = bytes.fromhex("cffaedfe") + b"\0" * 28


def test_without_secrets_nothing_is_signed_for_real():
    assert ms.take_secrets({}) is None
    assert ms.take_secrets(dict.fromkeys(ms.SECRETS, "")) is None  # how GitHub passes a secret that is not set


def test_some_of_the_secrets_is_an_error_that_shows_no_value():
    env = {**SECRETS, "APPLE_API_KEY_ID": ""}
    with pytest.raises(SystemExit) as e:
        ms.take_secrets(env)
    assert "APPLE_API_KEY_ID" in str(e.value)
    assert "value of" not in str(e.value)


def test_the_secrets_are_taken_out_of_the_environment():
    """So PyInstaller, the self-test and every other child process do not get them."""
    env = {**SECRETS, "PATH": "/bin"}
    assert ms.take_secrets(env) == SECRETS
    assert env == {"PATH": "/bin"}


def test_every_binary_is_found_once_and_the_innermost_first(tmp_path):
    app = tmp_path / "A.app"
    lib = app / "Contents" / "Frameworks" / "stir" / "_stir.so"
    exe = app / "Contents" / "MacOS" / "A"
    for file in (lib, exe):
        file.parent.mkdir(parents=True)
        file.write_bytes(MACH_O)
    (lib.parent / "notes.txt").write_text("text", encoding="utf-8")
    (lib.parent / "empty.so").touch()
    (lib.parent / "link.so").symlink_to(lib)
    assert ms.binaries(app) == [lib, exe]


def test_identities_are_read_from_the_keychain_listing():
    listing = f"""
Policy: Basic
  Matching identities
  1) {"A" * 40} "Developer ID Application: A Person (TEAM123456)"
  2) {"B" * 40} "Developer ID Installer: A Person (TEAM123456)"
     2 identities found
"""
    assert ms.find_identity(listing, "Application") == "A" * 40
    assert ms.find_identity(listing, "Installer") == "B" * 40
    with pytest.raises(SystemExit, match="Developer ID Installer"):
        ms.find_identity(listing.replace("Installer", "Other"), "Installer")


def test_only_an_accepted_notarization_passes():
    """notarytool exits with 0 when Apple refuses the file."""
    assert ms.submission_id(json.dumps({"id": "1", "status": "Accepted"})) == ("1", True)
    assert ms.submission_id(json.dumps({"id": "1", "status": "Invalid"})) == ("1", False)
    assert ms.submission_id(json.dumps({"id": "1", "status": "In Progress"})) == ("1", False)


def test_the_app_may_load_a_stir_of_the_users_own():
    """--stir-path loads libraries that another person signed, or nobody."""
    entitlements = plistlib.loads((ROOT / "packaging" / "macos" / "entitlements.plist").read_bytes())
    assert entitlements == {"com.apple.security.cs.disable-library-validation": True}


# ---- with Apple's tools, on GitHub's Mac runners -------------------------------------------------------------

on_ci_mac = pytest.mark.skipif(
    sys.platform != "darwin" or not os.environ.get("CI"), reason="adds a temporary keychain: only on CI's Macs"
)


def _run(*cmd: str | Path) -> str:
    r = subprocess.run([str(c) for c in cmd], check=False, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout + r.stderr


@pytest.fixture
def certificates(tmp_path):
    """Self-signed stand-ins for the two Developer ID certificates, in one .p12 file as base64. They share a key."""
    openssl = "/usr/bin/openssl"
    key, p12 = tmp_path / "key.pem", tmp_path / "both.p12"
    _run(openssl, "genrsa", "-out", key, "2048")
    for kind, usage in (("Application", "codeSigning"), ("Installer", "1.2.840.113635.100.4.13")):
        config = tmp_path / f"{kind}.cnf"
        config.write_text(
            f"[req]\ndistinguished_name=dn\nx509_extensions=ext\nprompt=no\n[dn]\nCN=Developer ID {kind}: Test (TEST)\n"
            f"[ext]\nbasicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature\n"
            f"extendedKeyUsage=critical,{usage}\n",
            encoding="utf-8",
        )
        cert = tmp_path / f"{kind}.crt"
        _run(openssl, "req", "-x509", "-new", "-key", key, "-days", "2", "-config", config, "-out", cert)
    certs = [tmp_path / "Application.crt", "-certfile", tmp_path / "Installer.crt"]
    _run(openssl, "pkcs12", "-export", "-inkey", key, "-in", *certs, "-out", p12, "-passout", "pass:test")
    return b64encode(p12.read_bytes()).decode()


@on_ci_mac
def test_signing_with_a_certificate_from_the_secrets(tmp_path, certificates, capfd):
    app = tmp_path / "A.app"
    (app / "Contents" / "MacOS").mkdir(parents=True)
    exe = app / "Contents" / "MacOS" / "A"
    exe.write_bytes(Path("/bin/echo").read_bytes())
    exe.chmod(0o755)
    (app / "Contents" / "Info.plist").write_bytes(
        plistlib.dumps({"CFBundleExecutable": "A", "CFBundleIdentifier": "test.a", "CFBundlePackageType": "APPL"})
    )
    before = _run("/usr/bin/security", "list-keychains", "-d", "user")
    secrets = {**SECRETS, "MACOS_CERTIFICATES_P12": certificates, "MACOS_CERTIFICATES_PASSWORD": "test"}
    with ms.developer_id(secrets) as signer:
        ms.sign_app(app, signer)
        assert signer.application != signer.installer
    details = _run("/usr/bin/codesign", "-dvv", "--entitlements", "-", app)
    assert "Authority=Developer ID Application: Test (TEST)" in details
    assert "runtime" in details and "disable-library-validation" in details
    assert "Timestamp=" in details
    assert _run(exe, "it runs") == "it runs\n"
    assert _run("/usr/bin/security", "list-keychains", "-d", "user") == before
    assert "value of" not in capfd.readouterr().out
