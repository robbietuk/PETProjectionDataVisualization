# SPDX-License-Identifier: Apache-2.0
"""One-file installers for the frozen app, used by ``build_app.py --installer``.

    Windows  ...-setup.exe  NSIS (windows/installer.nsi), for the current user, with a Start menu entry
    macOS    ....pkg        pkgbuild and productbuild, into /Applications or the user's ~/Applications
    Linux    ....run        a shell script (linux/install.sh) with the app attached, into ~/.local

``installed`` installs one silently, yields the installed app for a self-test, and uninstalls it again.
"""

from __future__ import annotations

import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

HERE = Path(__file__).resolve().parent
NAME = "PETProjectionDataVisualization"
TITLE = "PET Projection Data Visualization"
APP_ID = "io.github.robbietuk.petprojectiondatavisualization"
COMMAND = "pet-projection-data-visualization"


def run(*cmd: str | os.PathLike[str], cwd: Path | None = None) -> None:
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, cwd=cwd)


def numeric_version(version: str, parts: int = 3) -> str:
    """Plain dotted numbers for Windows and macOS: 2026.12.1.dev5+gabc -> 2026.12.1 (or 2026.12.1.0)."""
    m = re.match(r"\d+(\.\d+)*", version)
    numbers = (m.group().split(".") if m else [])[:parts]
    return ".".join(numbers + ["0"] * (parts - len(numbers)))


def installer_name(version: str, system: str, machine: str) -> str:
    """``system`` is sys.platform. The local part of a development version (+gabc) is left out."""
    arch = {"amd64": "x86_64"}.get(machine.lower(), machine.lower())
    kind = {"win32": f"windows-{arch}-setup.exe", "darwin": f"macos-{arch}.pkg"}.get(system, f"linux-{arch}.run")
    return f"{NAME}-{version.split('+')[0]}-{kind}"


def linux_header(version: str, machine: str, payload: bool = True) -> str:
    """linux/install.sh with its values filled in; the tar.gz starts on the line after it, if there is a ``payload``."""
    text = (HERE / "linux" / "install.sh").read_text(encoding="utf-8")
    values = {
        "NAME": NAME,
        "TITLE": TITLE,
        "VERSION": version,
        "APP_ID": APP_ID,
        "COMMAND": COMMAND,
        "MACHINE": machine,
        "PAYLOAD_LINE": str(text.count("\n") + 1) if payload else "",
    }
    for key, value in values.items():
        text = text.replace(f"@{key}@", value)
    return text


def build_linux(bundle: Path, version: str, out: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        payload = shutil.make_archive(
            str(Path(tmp) / "app"),
            "gztar",
            root_dir=bundle.parent,
            base_dir=bundle.name,
            owner="root",  # not the build machine's user, who is somebody else where it is installed
            group="root",
        )
        with out.open("wb") as f, Path(payload).open("rb") as p:
            f.write(linux_header(version, platform.machine()).encode())
            shutil.copyfileobj(p, f)
    out.chmod(0o755)


def build_windows(bundle: Path | None, version: str, out: Path) -> None:
    makensis = shutil.which("makensis") or str(Path(sys.prefix) / "NSIS" / "makensis.exe")
    defines = {
        "VERSION": version,
        "NUMERIC_VERSION": numeric_version(version, 4),
        **({"BUNDLE": str(bundle.resolve())} if bundle else {"CHANGES_ONLY": "1"}),
        "OUT": str(out.resolve()),
        "NAME": NAME,
        "TITLE": TITLE,
        "APP_ID": APP_ID,
        "ICON": str(HERE / "icon" / "app.ico"),
    }
    run(makensis, "-V2", "-WX", *(f"-D{k}={v}" for k, v in defines.items()), HERE / "windows" / "installer.nsi")


def distribution_xml(version: str, machine: str) -> str:
    """The macOS installer's title, where it may install, and the processor it is for."""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<installer-gui-script minSpecVersion="2">
  <title>{escape(TITLE)}</title>
  <options customize="never" require-scripts="false" hostArchitectures={quoteattr(machine)}/>
  <domains enable_anywhere="false" enable_currentUserHome="true" enable_localSystem="true"/>
  <choices-outline><line choice="app"/></choices-outline>
  <choice id="app" title={quoteattr(TITLE)}><pkg-ref id={quoteattr(APP_ID)}/></choice>
  <pkg-ref id={quoteattr(APP_ID)} version={quoteattr(numeric_version(version))}>app.pkg</pkg-ref>
</installer-gui-script>
"""


def build_macos(bundle: Path, version: str, out: Path) -> None:
    with tempfile.TemporaryDirectory() as name:
        tmp = Path(name)
        root = tmp / "root"
        root.mkdir()
        run("/usr/bin/ditto", bundle, root / bundle.name)  # keeps the symlinks and the signature
        plist = tmp / "components.plist"
        run("/usr/bin/pkgbuild", "--analyze", "--root", root, plist)
        components = plistlib.loads(plist.read_bytes())
        for component in components:  # else Installer updates a copy found elsewhere, such as in Downloads
            component["BundleIsRelocatable"] = False
        plist.write_bytes(plistlib.dumps(components))
        run(
            "/usr/bin/pkgbuild",
            "--root",
            root,
            "--component-plist",
            plist,
            "--identifier",
            APP_ID,
            "--version",
            numeric_version(version),
            "--install-location",
            "/Applications",
            tmp / "app.pkg",
        )
        (tmp / "distribution.xml").write_text(distribution_xml(version, platform.machine()), encoding="utf-8")
        run("/usr/bin/productbuild", "--distribution", tmp / "distribution.xml", "--package-path", tmp, out)


def build_small(version: str, folder: Path) -> Path:
    """The installer without the app in it, for an update of changed files only (updater/parts.py)."""
    windows = sys.platform == "win32"
    out = folder / f"{NAME}-{version.split('+')[0]}-update{'.exe' if windows else '.sh'}"
    if windows:
        build_windows(None, version, out)
    else:
        out.write_text(linux_header(version, platform.machine(), payload=False), encoding="utf-8")
    return out


def build(bundle: Path, version: str, dist: Path) -> Path:
    out = dist / installer_name(version, sys.platform, platform.machine())
    out.unlink(missing_ok=True)
    if sys.platform == "win32":
        build_windows(bundle, version, out)
    elif sys.platform == "darwin":
        build_macos(bundle, version, out)
    else:
        build_linux(bundle, version, out)
    return out


def wait_until_gone(path: Path, seconds: float = 60) -> None:
    end = time.monotonic() + seconds  # the Windows uninstaller carries on in a copy of itself
    while path.exists():
        if time.monotonic() > end:
            raise SystemExit(f"{path} is still there after uninstalling")
        time.sleep(0.5)


@contextmanager
def installed(installer: Path) -> Iterator[Path]:
    """Install silently, yield the installed app, then uninstall and check that it is gone.
    For CI: it refuses to touch an installation that is already there."""
    if sys.platform == "win32":
        app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / NAME
        install: list[str | os.PathLike[str]] = [installer, "/S"]
        uninstall: list[str | os.PathLike[str]] = [app / "uninstall.exe", "/S"]
    elif sys.platform == "darwin":
        app = Path.home() / "Applications" / f"{NAME}.app"
        install = ["/usr/sbin/installer", "-pkg", installer, "-target", "CurrentUserHomeDirectory"]
        uninstall = ["/bin/rm", "-rf", app]  # as when the user drags it to the Bin
    else:
        tmp = Path(tempfile.mkdtemp(prefix="petpdv "))  # a space, as in some home folders
        prefix = tmp / "local"
        app = prefix / "opt" / NAME
        install = ["sh", installer, "--prefix", prefix]
        uninstall = ["sh", installer, "--uninstall", "--prefix", prefix]
    if app.exists():
        raise SystemExit(f"{app} exists: uninstall it before testing the installer")
    run(*install)
    if not app.exists():
        raise SystemExit(f"{installer.name} did not install {app}")
    try:
        yield app
    finally:  # also when the self-test failed
        run(*uninstall)
        wait_until_gone(app)
        if sys.platform.startswith("linux"):
            shutil.rmtree(app.parents[2])
