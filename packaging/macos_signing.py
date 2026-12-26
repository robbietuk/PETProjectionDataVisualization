# SPDX-License-Identifier: Apache-2.0
"""Sign and notarize the macOS app and installer, used by ``build_app.py``. See docs/SIGNING.md.

With the five variables in ``SECRETS`` set, the app and the .pkg get a Developer ID signature, and Apple notarizes the
.pkg: it then opens without a warning. With none of them the app gets an ad-hoc signature, which is enough to run it
but not to open it without a warning. Both use the hardened runtime, so that every build tests the app under it.
"""

from __future__ import annotations

import json
import secrets as random
import subprocess
import tempfile
from base64 import b64decode
from collections.abc import Iterator, MutableMapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

ENTITLEMENTS = Path(__file__).resolve().parent / "macos" / "entitlements.plist"
SECRETS = (
    "MACOS_CERTIFICATES_P12",  # both Developer ID certificates with their keys, one .p12 file as base64
    "MACOS_CERTIFICATES_PASSWORD",
    "APPLE_API_KEY_P8",  # App Store Connect team key, the text of the .p8 file
    "APPLE_API_KEY_ID",
    "APPLE_API_ISSUER_ID",
)
# Apple's tools, not the ones of the same name in a conda environment
CODESIGN = "/usr/bin/codesign"
SECURITY = "/usr/bin/security"
XCRUN = "/usr/bin/xcrun"

MACH_O_MAGIC = {
    bytes.fromhex(m)
    for m in ("cffaedfe", "cefaedfe", "cafebabe", "cafebabf")  # 64-bit, 32-bit, universal, universal 64-bit
}


@dataclass(frozen=True)
class Signer:
    """The certificates (by SHA-1) in a temporary keychain, and the arguments that sign in to notarytool."""

    application: str
    installer: str
    keychain: Path
    notary: tuple[str, ...]


def _run(*cmd: str | Path) -> None:
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True)


def _output(*cmd: str | Path, secret: bool = False) -> str:
    """What a command prints. A ``secret`` command is never shown, not even in the error when it fails."""
    r = subprocess.run([str(c) for c in cmd], check=False, capture_output=True, text=True)
    if r.returncode != 0:
        shown = " ".join(map(str, cmd[:2] if secret else cmd))
        raise SystemExit(f"{shown} failed with exit status {r.returncode}\n{r.stderr}")
    return r.stdout


def take_secrets(env: MutableMapping[str, str]) -> dict[str, str] | None:
    """The signing secrets, removed from ``env`` so that child processes do not get them. None when none is set."""
    found = {name: env.pop(name, "") for name in SECRETS}
    missing = [name for name, value in found.items() if not value]
    if len(missing) == len(SECRETS):
        return None
    if missing:
        raise SystemExit(f"signing needs all of its secrets or none; not set: {', '.join(missing)}")
    return found


def binaries(app: Path) -> list[Path]:
    """Every executable and library in the app, the innermost first: a signature covers what is inside it."""
    found: list[Path] = []
    for path in app.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        with path.open("rb") as f:
            if f.read(4) in MACH_O_MAGIC:
                found.append(path)
    return sorted(found, key=lambda p: (-len(p.parts), p))


def sign_app(app: Path, signer: Signer | None) -> None:
    """Sign each binary, then the app itself, with the hardened runtime."""
    identity = ["--sign", "-", "--timestamp=none"]
    if signer:
        identity = ["--sign", signer.application, "--keychain", str(signer.keychain), "--timestamp"]
    command = [CODESIGN, "--force", "--options", "runtime", *identity]
    files = binaries(app)
    print(f"== signing {len(files)} files, {'Developer ID' if signer else 'ad-hoc'}", flush=True)
    for start in range(0, len(files), 100):
        _output(*command, *files[start : start + 100])
    _run(*command, "--entitlements", ENTITLEMENTS, app)
    _run(CODESIGN, "--verify", "--deep", "--strict", app)


def find_identity(listing: str, kind: str) -> str:
    """The SHA-1 of the ``Developer ID <kind>`` certificate in the output of ``security find-identity``."""
    for line in listing.splitlines():
        if f'"Developer ID {kind}: ' in line:
            return line.split()[1]
    raise SystemExit(f"MACOS_CERTIFICATES_P12 holds no 'Developer ID {kind}' certificate with its private key")


def _keychains() -> list[str]:
    return [line.strip().strip('"') for line in _output(SECURITY, "list-keychains", "-d", "user").splitlines()]


@contextmanager
def developer_id(secrets: dict[str, str]) -> Iterator[Signer]:
    """Put the certificates in a keychain that exists only inside the ``with`` block."""
    before = _keychains()
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name).resolve()
        keychain, p12, p8 = folder / "signing.keychain-db", folder / "certificates.p12", folder / "key.p8"
        p12.write_bytes(b64decode(secrets["MACOS_CERTIFICATES_P12"]))
        p8.write_text(secrets["APPLE_API_KEY_P8"], encoding="utf-8")
        password = random.token_urlsafe(32)
        _output(SECURITY, "create-keychain", "-p", password, keychain, secret=True)
        try:
            _output(SECURITY, "set-keychain-settings", keychain)  # no lock after some minutes
            _output(SECURITY, "unlock-keychain", "-p", password, keychain, secret=True)
            p12_password = secrets["MACOS_CERTIFICATES_PASSWORD"]
            tools = [arg for tool in (CODESIGN, "/usr/bin/productbuild") for arg in ("-T", tool)]
            _output(SECURITY, "import", p12, "-k", keychain, "-f", "pkcs12", "-P", p12_password, *tools, secret=True)
            # without this macOS asks, in a window, whether codesign may use the key
            access = ["-S", "apple-tool:,apple:", "-s", "-k", password]
            _output(SECURITY, "set-key-partition-list", *access, keychain, secret=True)
            _output(SECURITY, "list-keychains", "-d", "user", "-s", keychain, *before)
            listing = _output(SECURITY, "find-identity", keychain)
            notary = ("--key", str(p8), "--key-id", secrets["APPLE_API_KEY_ID"], "--issuer")
            yield Signer(
                application=find_identity(listing, "Application"),
                installer=find_identity(listing, "Installer"),
                keychain=keychain,
                notary=(*notary, secrets["APPLE_API_ISSUER_ID"]),
            )
        finally:
            _output(SECURITY, "list-keychains", "-d", "user", "-s", *before)
            _output(SECURITY, "delete-keychain", keychain)


def submission_id(answer: str) -> tuple[str, bool]:
    """The id of a notarytool submission, and whether Apple accepted it."""
    result: dict[str, str] = json.loads(answer)
    return result["id"], result["status"] == "Accepted"


def notarize(pkg: Path, signer: Signer) -> None:
    """Have Apple check the signed installer, and attach the ticket so that it also opens without a network."""
    print(f"== notarizing {pkg.name}; Apple usually takes a few minutes", flush=True)
    submit = [XCRUN, "notarytool", "submit", pkg, *signer.notary]
    ident, accepted = submission_id(_output(*submit, "--wait", "--output-format", "json", secret=True))
    if not accepted:
        print(_output(XCRUN, "notarytool", "log", ident, *signer.notary, secret=True), flush=True)
        raise SystemExit(f"Apple did not accept {pkg.name}; its reasons are above")
    _run(XCRUN, "stapler", "staple", pkg)
    _run("/usr/sbin/spctl", "--assess", "--verbose=2", "--type", "install", pkg)
