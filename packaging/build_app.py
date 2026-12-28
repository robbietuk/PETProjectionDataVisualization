# SPDX-License-Identifier: Apache-2.0
"""Freeze the viewer with STIR included, self-test the result and optionally pack it.

Run with the python of an environment made from packaging/environment-app.yml:

    python packaging/build_app.py [--sample FILE.hs] [--installer] [--archive]

Results, in dist/:
    macOS    PETProjectionDataVisualization.app   (ad-hoc signed)     archive: .zip (ditto)
    Windows  PETProjectionDataVisualization/      (one folder, .exe)  archive: .zip
    Linux    PETProjectionDataVisualization/      (one folder)        archive: .tar.gz

``--installer`` also makes the one-file installer for this system (see make_installer.py), installs it, runs the
self-test on the installed app and uninstalls it. ``--x11`` (Linux) also starts the installed app in a real window,
through Qt's xcb plugin, which fails when the app lacks one of the libraries that plugin needs.

On GitHub Actions, or with ``--hide-environment``, the build environment is moved away while the installed app is
tested, so that a file the app wrongly opens there is missing, as it would be for a user.

The self-test runs the frozen executable headless (QT_QPA_PLATFORM=offscreen) on the demo data, and on
``--sample`` (or $STIR_TEST_PROJDATA) when given. It fails unless STIR's extension module and every
non-system shared library loaded by the process come from inside the bundle, or when a library prints that a
file is missing.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path

import make_installer

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
NAME = "PETProjectionDataVisualization"
# Apple's tool, not the conda-forge sigtool `codesign` that an activated env puts first on PATH
CODESIGN = "/usr/bin/codesign"
# What fontconfig and ROOT print, and then carry on, when a file they need is not in the app or on the system
MISSING_FILE_MESSAGES = ("Fontconfig error", "Error in <")


def run(*cmd: str | os.PathLike[str], env: dict[str, str] | None = None) -> None:
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, env=env)


def freeze(dist: Path, work: Path) -> Path:
    """Run PyInstaller; return the bundle (macOS .app) or one-folder build directory."""
    env = dict(os.environ)
    if sys.platform == "win32":  # conda DLLs (STIR's dependencies, Qt) live in Library/bin
        env["PATH"] = os.pathsep.join([str(Path(sys.prefix) / "Library" / "bin"), env.get("PATH", "")])
    elif sys.platform.startswith("linux"):
        # Make PyInstaller's dependency resolution prefer the env's libraries over same-named system
        # ones: otherwise it bundles Ubuntu's older libcrypto.so.3, and STIR's libs2n then fails with
        # "version `OPENSSL_3.4.0' not found".
        env["LD_LIBRARY_PATH"] = os.pathsep.join(
            p for p in (str(Path(sys.prefix) / "lib"), env.get("LD_LIBRARY_PATH", "")) if p
        )
    run(
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--log-level",
        "WARN",
        "--distpath",
        dist,
        "--workpath",
        work,
        HERE / f"{NAME}.spec",
        env=env,
    )
    if sys.platform == "darwin":
        shutil.rmtree(dist / NAME, ignore_errors=True)  # intermediate folder; the .app has the same files
        app = dist / f"{NAME}.app"
        add_root_etc(app / "Contents" / "Frameworks")
        # ad-hoc signature: needed for arm64 binaries to run at all (not a Developer ID signature)
        run(CODESIGN, "--force", "--deep", "-s", "-", app)
        run(CODESIGN, "--verify", "--deep", "--strict", app)
        return app
    add_root_etc(dist / NAME / "_internal")
    return dist / NAME


def add_root_etc(lib_dir: Path) -> None:
    """ROOT (linked by STIR on macOS/Linux) reads etc/gitinfo.txt from the folder above libCore and
    prints an error on every start without it. PyInstaller cannot place data outside its own folder,
    so copy the file there after freezing (before signing)."""
    gitinfo = Path(sys.prefix) / "etc" / "gitinfo.txt"
    if gitinfo.is_file() and any(lib_dir.glob("libCore*")):
        (lib_dir.parent / "etc").mkdir(exist_ok=True)
        shutil.copy2(gitinfo, lib_dir.parent / "etc" / "gitinfo.txt")


def executable(bundle: Path) -> Path:
    if sys.platform == "darwin":
        return bundle / "Contents" / "MacOS" / NAME
    return bundle / (NAME + (".exe" if sys.platform == "win32" else ""))


def _system_library(path: str) -> bool:
    """Libraries the OS provides, which the bundle is expected to use from the system."""
    p = path.replace("\\", "/").lower()
    if sys.platform == "darwin":
        return p.startswith(("/usr/lib/", "/system/"))
    if sys.platform == "win32":
        root = os.environ.get("SYSTEMROOT", r"C:\Windows").replace("\\", "/").lower().rstrip("/")
        return p.startswith(root + "/")
    return p.startswith(("/lib/", "/lib64/", "/usr/lib/", "/usr/lib64/"))


def check_bundle_isolation(report: str, bundle: Path, tag: str) -> None:
    """Fail unless the STIR extension module and every non-system shared library in the self-test
    process came from inside the bundle (not from the build environment or another install)."""

    def value(prefix: str) -> str:
        return next((ln.removeprefix(prefix).strip() for ln in report.splitlines() if ln.startswith(prefix)), "")

    inside = bundle.resolve()
    native = value("stir._stir loaded from ")
    if not native or not Path(native).resolve().is_relative_to(inside):
        raise SystemExit(f"self-test {tag}: stir._stir was not loaded from inside {bundle} ({native!r})")
    libs = [
        ln.removeprefix("native library ").strip() for ln in report.splitlines() if ln.startswith("native library ")
    ]
    if not libs:
        raise SystemExit(f"self-test {tag}: no list of loaded native libraries in the report")
    outside = [p for p in libs if not _system_library(p) and not Path(p).resolve().is_relative_to(inside)]
    if outside:
        raise SystemExit(f"self-test {tag}: libraries loaded from outside the bundle:\n  " + "\n  ".join(outside))
    # A bundled fontconfig works here, where the build environment has its settings, but not at the user's
    fontconfig = [p for p in libs if Path(p).name.startswith("libfontconfig") and not _system_library(p)]
    if sys.platform.startswith("linux") and fontconfig:
        raise SystemExit(f"self-test {tag}: fontconfig must come from the system, not from {fontconfig[0]}")
    print(f"== {tag}: stir._stir and all {len(libs)} loaded libraries are bundled or system ones", flush=True)


def without_build_environment(env: dict[str, str]) -> dict[str, str]:
    """``env`` as it would be for a user: without the paths in the build environment that activating it has set
    (PATH, ROOTSYS, XDG_DATA_DIRS, ...)."""
    prefix = os.path.normcase(sys.prefix)

    def inside(path: str) -> bool:
        path = os.path.normcase(path)
        return path == prefix or path.startswith(prefix + os.sep)

    clean: dict[str, str] = {}
    for name, value in env.items():
        parts = value.split(os.pathsep)
        kept = [p for p in parts if not inside(p)]
        if kept == parts:
            clean[name] = value
        elif kept:
            clean[name] = os.pathsep.join(kept)
    return clean


@contextmanager
def environment_hidden() -> Iterator[None]:
    """Move the build environment, which this Python runs from, away for a moment: an app that opens a file there by
    mistake then fails as it would for a user. Not on Windows, which does not move the folder of a running program."""
    if sys.platform == "win32":
        print("== the build environment stays in place on Windows", flush=True)
        yield
        return
    prefix = Path(sys.prefix).resolve()
    if not (prefix / "conda-meta").is_dir():
        raise SystemExit(f"{prefix} is not a conda environment, so it is not moved away for the test")
    aside = prefix.with_name(f"{prefix.name}.hidden")
    if aside.exists():
        raise SystemExit(f"{aside} is left from a build that was killed: remove it, and then build again")
    print(f"== {prefix} is moved to {aside} during the next tests", flush=True)
    prefix.rename(aside)
    written: list[Path] = []
    try:
        yield
    finally:
        if prefix.exists():  # made by the app since the move: conda's fontconfig keeps its cache there, for example
            written = sorted(p for p in prefix.rglob("*") if not p.is_dir())
            print("== written to the build environment:", *written[:10], sep="\n  ", flush=True)
            shutil.rmtree(prefix)
        aside.rename(prefix)
    if written:
        raise SystemExit(
            f"the installed app wrote to the build environment: {len(written)} files, such as {written[0]}"
        )


def self_test(bundle: Path, args: list[str], tag: str, out_dir: Path, platform: str = "offscreen") -> None:
    log = out_dir / f"selftest_{tag}.txt"
    png = out_dir / f"selftest_{tag}.png"
    env = without_build_environment(dict(os.environ))
    env.update(QT_QPA_PLATFORM=platform, PETPDV_SELF_TEST="1", PETPDV_SELF_TEST_LOG=str(log))
    env.pop("STIR_CONFIG_DIR", None)  # test the bundle's own config, not the build machine's
    print(f"== self-test ({tag}, {platform})", flush=True)
    printed = out_dir / f"selftest_{tag}_output.txt"  # by the libraries, past Python's streams and so not in the log
    command = [str(executable(bundle)), *args, "--out", str(png)]
    try:
        with printed.open("wb") as f:
            proc = subprocess.run(command, check=False, env=env, timeout=300, stdout=f, stderr=subprocess.STDOUT)
    finally:  # also after a timeout
        output = printed.read_text(encoding="utf-8", errors="replace")
        report = log.read_text(encoding="utf-8", errors="replace") if log.exists() else "(no report)"
        encoding = sys.stdout.encoding or "utf-8"  # on Windows it may lack some of these characters
        print(f"{output}\n{report}".encode(encoding, "replace").decode(encoding), flush=True)
    if proc.returncode != 0:
        raise SystemExit(f"self-test {tag} failed with exit status {proc.returncode}")
    complaints = [ln for ln in output.splitlines() if any(m in ln for m in MISSING_FILE_MESSAGES)]
    if complaints:
        raise SystemExit(f"self-test {tag}: the app misses a file:\n  " + "\n  ".join(complaints))
    check_bundle_isolation(report, bundle, tag)
    if not png.exists():
        raise SystemExit(f"self-test {tag}: no screenshot written")


def check_installed(app: Path, sample: str | None, out_dir: Path, *, x11: bool, hide_environment: bool) -> None:
    """Self-test the installed app on the demo and on ``sample``."""
    with environment_hidden() if hide_environment else nullcontext():
        self_test(app, ["--demo"], "installed", out_dir)
        if sample:
            self_test(app, [sample], "installed_stir", out_dir)
        if x11:
            self_test(app, ["--demo"], "x11", out_dir, platform="xcb")


def archive(bundle: Path, dist: Path) -> Path:
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, "linux")
    stem = dist / f"{NAME}-{system}-{platform.machine().lower()}"
    if sys.platform == "darwin":  # ditto keeps the framework symlinks and the signature intact
        out = stem.with_suffix(".zip")
        run("/usr/bin/ditto", "-c", "-k", "--sequesterRsrc", "--keepParent", bundle, out)
        return out
    fmt = "zip" if sys.platform == "win32" else "gztar"
    return Path(shutil.make_archive(str(stem), fmt, root_dir=bundle.parent, base_dir=bundle.name))


def write_version() -> None:
    """Install the package into this environment, only to have hatch-vcs write the version of this commit into it.

    Without it the app and its installer have the version of the last install, or 0.0.0 if there was none."""
    run(sys.executable, "-m", "pip", "install", "--no-deps", "-e", ROOT)
    print(f"== version {app_version()}", flush=True)


def app_version() -> str:
    """The version written into the package, or by hatch-vcs when it was installed."""
    code = "import pet_projection_data_visualization as p; print(p.__version__)"
    return subprocess.run(
        [sys.executable, "-c", code],
        check=True,
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
    ).stdout.strip()


def size_of(path: Path) -> str:
    total = sum(f.stat().st_size for f in path.rglob("*") if f.is_file() and not f.is_symlink())
    return f"{total / 1e6:.0f} MB"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument(
        "--sample",
        default=os.environ.get("STIR_TEST_PROJDATA") or None,
        help="projection data (.hs) to open in the self-test (default: $STIR_TEST_PROJDATA)",
    )
    p.add_argument("--archive", action="store_true", help="also write the zip/tar.gz next to the build")
    p.add_argument("--installer", action="store_true", help="also make the installer, and test installing it")
    p.add_argument(
        "--x11",
        action="store_true",
        help="with --installer: also start the installed app in a real X11 window (Linux; needs a display, e.g. xvfb-run)",
    )
    p.add_argument(
        "--hide-environment",
        action=argparse.BooleanOptionalAction,
        default=os.environ.get("GITHUB_ACTIONS") == "true",
        help="with --installer: move the build environment away while the installed app is tested, as the user does not "
        "have it (macOS, Linux; the default on GitHub Actions)",
    )
    p.add_argument("--dist", type=Path, default=ROOT / "dist")
    p.add_argument("--work", type=Path, default=ROOT / "build" / "pyinstaller")
    return p


def snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    return {str(f.relative_to(folder)): (f.stat().st_size, f.stat().st_mtime_ns) for f in folder.rglob("*") if f.is_file()}


def compare(tag: str, before: dict[str, tuple[int, int]], app: Path) -> None:
    after = snapshot(app) if app.exists() else {}
    gone = sorted(set(before) - set(after))
    changed = sorted(k for k in before.keys() & after.keys() if before[k] != after[k])
    print(f"PROBE {tag}: before {len(before)}, after {len(after)}, gone {len(gone)}, changed {len(changed)}")
    print("  gone:", gone[:8], "\n  left:", sorted(after)[:40], flush=True)


def probe(tag: str, action) -> None:
    try:
        action()
        print(f"PROBE {tag}: allowed", flush=True)
    except OSError as e:
        print(f"PROBE {tag}: {e!r}", flush=True)


def screenshot(png: Path) -> None:
    code = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing;"
            "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
            "$i=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
            "[System.Drawing.Graphics]::FromImage($i).CopyFromScreen(0,0,0,0,$i.Size);"
            f"$i.Save('{png}')")
    subprocess.run(["powershell", "-NoProfile", "-Command", code], check=False)


def experiment(installer: Path, out_dir: Path) -> None:
    import time

    app = Path(os.environ["LOCALAPPDATA"]) / "Programs" / NAME
    env = without_build_environment(dict(os.environ))
    env.pop("QT_QPA_PLATFORM", None)
    key = rf"HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\{make_installer.APP_ID}"

    def install(tag: str) -> None:
        t = time.monotonic()
        rc = subprocess.run([installer, "/S"], check=False).returncode
        print(f"PROBE {tag}: exit {rc} after {time.monotonic() - t:.1f} s", flush=True)

    def viewer() -> subprocess.Popen[bytes]:
        proc = subprocess.Popen([app / f"{NAME}.exe", "--demo"], env=env)
        probe("exe for writing at once", lambda: (app / f"{NAME}.exe").open("ab").close())
        time.sleep(25)
        print("PROBE viewer still runs:", proc.poll() is None, flush=True)
        return proc

    def end(proc: subprocess.Popen[bytes]) -> None:
        proc.kill()
        proc.wait()
        probe("exe for writing right after the end", lambda: (app / f"{NAME}.exe").open("ab").close())

    install("clean install")
    before = snapshot(app)
    proc = viewer()
    screenshot(out_dir / "selftest_viewer_open.png")
    exe, internal = app / f"{NAME}.exe", app / "_internal"
    probe("exe for writing", lambda: exe.open("ab").close())
    probe("rename exe", lambda: (exe.rename(app / "x.exe"), (app / "x.exe").rename(exe)))
    probe("rename _internal", lambda: (internal.rename(app / "x"), (app / "x").rename(internal)))
    probe("rename app folder", lambda: (app.rename(app.with_name("x")), app.with_name("x").rename(app)))
    install("update while open")
    compare("update while open", before, app)
    end(proc)
    p2 = subprocess.run([exe, "--version"], check=False, env=env, capture_output=True, timeout=60) if exe.exists() else None
    print("PROBE start after the failed update:", p2, flush=True)
    install("install over it")
    before = snapshot(app)
    proc = viewer()
    print("PROBE uninstall exit", subprocess.run([app / "uninstall.exe", "/S"], check=False).returncode)
    time.sleep(20)
    compare("uninstall while open", before, app)
    print("PROBE entry in Settings:", subprocess.run(["reg", "query", key], check=False).returncode, flush=True)
    end(proc)


def main() -> None:
    if sys.platform != "win32":
        return
    p = build_parser()
    args = p.parse_args()
    if args.x11 and not sys.platform.startswith("linux"):
        p.error("--x11 is for Linux")
    if args.x11 and not args.installer:
        p.error("--x11 tests the installed app: add --installer")

    import stir  # fail early, with a clear message, in an environment without STIR

    print(
        f"== {platform.system()} {platform.machine()}, python {sys.version.split()[0]}, stir from {stir.__file__}",
        flush=True,
    )
    write_version()
    bundle = freeze(args.dist, args.work)
    out_dir = args.work.parent
    print(f"== built {bundle} ({size_of(bundle)})", flush=True)
    if args.archive:
        out = archive(bundle, args.dist)
        print(f"== archive {out} ({out.stat().st_size / 1e6:.0f} MB)", flush=True)
    if args.installer:
        out = make_installer.build(bundle, app_version(), args.dist)
        experiment(out, out_dir)
        print(f"== installer {out} ({out.stat().st_size / 1e6:.0f} MB)", flush=True)


if __name__ == "__main__":
    main()
