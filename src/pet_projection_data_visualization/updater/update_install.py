# SPDX-License-Identifier: Apache-2.0
"""Runs a downloaded installer over the installed app. No Qt.

The app cannot replace itself while it runs. So it starts another program that waits for its end:

    Windows  the installer itself, with /UPDATE (packaging/windows/installer.nsi). It opens the viewer again
    Linux    a shell that runs the installer (packaging/linux/install.sh) and opens the viewer again
    macOS    Apple's Installer, in which the user goes on
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Mapping
from pathlib import Path

from ..stir_interface.stir_config import is_frozen
from . import parts

_NAME = "PETProjectionDataVisualization"  # of the program, its folder and the installers
PART = ".part"  # ends the name of a download that is not complete
_PART_DAYS, _KEPT_DAYS = 1, 14

# $1: the viewer's process, $2: the installer, $3: where to install, $4: the viewer, $5: what the installer printed.
# The viewer is opened again in any case: a failed update leaves the old one
_LINUX_SCRIPT = """
while kill -0 "$1" 2>/dev/null; do sleep 0.2; done
sh "$2" --prefix "$3" >"$5" 2>&1 && rm -f "$2"
exec "$4"
"""


def installer_name(version: str, system: str = sys.platform, machine: str = "") -> str:
    """The file of a release for this computer, as packaging/make_installer.py names it."""
    machine = (machine or platform.machine()).lower()
    arch = {"amd64": "x86_64"}.get(machine, machine)
    kind = {"win32": f"windows-{arch}-setup.exe", "darwin": f"macos-{arch}.pkg"}.get(system, f"linux-{arch}.run")
    return f"{_NAME}-{version}-{kind}"


def parts_names(version: str, system: str = sys.platform) -> tuple[str, str]:
    """The files of a release from which an update takes only what has changed (parts.py): the list and the pack."""
    stem = installer_name(version, system).removesuffix("-setup.exe").removesuffix(".run")
    return f"{stem}-files.json", f"{stem}-files.pack"


def staging_folder(program: Path, system: str = sys.platform) -> Path:
    """Where an update of changed files only puts the new version together. On the same disk as the app, and known to
    the small installers (CHANGES_ONLY in installer.nsi and install.sh), which take it from there."""
    folder = program.parent
    return folder / ".update" if system == "win32" else folder.with_name(f".{_NAME}.update")


def bundled_stir_version(program: Path) -> str:
    """The version of the STIR in the installed app, from its list of licences; empty if there is none."""
    for folder in (program.parent / "_internal", program.parents[1] / "Resources"):  # the second one on macOS
        with contextlib.suppress(OSError):  # only a line in the update panel lacks it then
            text = (folder / "licenses" / "THIRD_PARTY.txt").read_text(encoding="utf-8")
            found = re.search(r"^stir (\S+)$", text, re.MULTILINE)
            return found.group(1) if found else ""
    return ""


def can_install(program: Path, system: str = sys.platform) -> bool:
    """Whether ``program``, the installed app that runs, is where its installer puts it, and may be replaced. An app
    that was only unpacked somewhere, or that an administrator has installed for everybody, is left alone."""
    folder = program.parent
    if system == "darwin":
        return folder.name == "MacOS"  # Apple's Installer asks for the password where it needs one
    if system == "win32":
        return (folder / "uninstall.exe").is_file()
    return folder.name == _NAME and folder.parent.name == "opt" and os.access(folder.parent, os.W_OK)


def remove_old_downloads(folder: Path, version: str, program: Path) -> None:
    """Delete the installer of ``version``, which runs now, and what nobody has used for long. What was downloaded and
    not installed yet stays for a while: it need not be downloaded again."""
    staging = staging_folder(program)
    for left in (staging, *staging.parent.glob(f"{staging.name}-*")):  # with a dash: not completed
        with contextlib.suppress(OSError):  # not there, or held by a virus scanner
            if time.time() - left.stat().st_mtime > _PART_DAYS * 24 * 60 * 60:  # else another viewer may install it
                parts.remove(left)
    for path in folder.glob(f"{_NAME}-*"):
        with contextlib.suppress(OSError):  # deleted by another viewer just now, or an installer that still runs
            days = (time.time() - path.stat().st_mtime) / (24 * 60 * 60)
            if path.name.startswith(f"{_NAME}-{version}-") or days > (
                _PART_DAYS if path.suffix == PART else _KEPT_DAYS
            ):
                path.unlink()


def outside_environment(environ: Mapping[str, str]) -> dict[str, str]:
    """``environ`` for a program that is not part of the app: PyInstaller puts the app's own libraries on the loader's
    path, and a new viewer must not take itself for a part of this one."""
    env = dict(environ)
    for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
        original = env.pop(f"{name}_ORIG", None)
        if original is not None:
            env[name] = original
        elif name in env and is_frozen():
            del env[name]
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def start(installer: Path, program: Path, output: Path) -> None:
    """Start what installs ``installer`` over ``program`` once this process has ended. Raises ``OSError`` if that
    cannot be started. ``output``: the file for what the Linux installer prints."""
    env = outside_environment(os.environ)
    home = Path.home()  # not the app's folder, which could then not be replaced on Windows
    if sys.platform == "win32":
        # a text, because /D takes the rest of the line as it is, without quotes. The updated folder is this app's own
        command = f'"{installer}" /UPDATE /D={program.parent}'
        ctypes.WinDLL("kernel32").SetDllDirectoryW(None)  # the installer would look for its libraries in the app
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(command, env=env, cwd=home, creationflags=flags, close_fds=True)
    elif sys.platform == "darwin":
        subprocess.run(["/usr/bin/open", installer], env=env, cwd=home, check=True, timeout=30)
    else:
        prefix = program.parents[2]  # <prefix>/opt/<name>/<name>
        subprocess.Popen(
            ["/bin/sh", "-c", _LINUX_SCRIPT, "update", str(os.getpid()), installer, prefix, program, output],
            env=env,
            cwd=home,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # goes on when the terminal that started the viewer closes
        )
