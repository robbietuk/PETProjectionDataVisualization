# SPDX-License-Identifier: Apache-2.0
"""packaging/make_installer.py: installer names and versions, and the Linux installer with a stand-in app."""

import os
import pathlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import xml.etree.ElementTree as ET

import pytest

from helpers import load_script, need

mi = load_script("make_installer", "packaging")

linux_only = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="the Linux installer")
AS_ROOT = sys.platform.startswith("linux") and os.geteuid() == 0


@pytest.mark.parametrize(
    ("version", "parts", "expected"),
    [
        ("2026.12.1", 3, "2026.12.1"),
        ("2026.12.1", 4, "2026.12.1.0"),
        ("2026.12.1.dev5+gabc", 3, "2026.12.1"),
        ("2026.12.0rc1", 4, "2026.12.0.0"),
        ("unknown", 3, "0.0.0"),
    ],
)
def test_numeric_version(version, parts, expected):
    assert mi.numeric_version(version, parts) == expected


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("win32", "AMD64", "windows-x86_64-setup.exe"),
        ("darwin", "arm64", "macos-arm64.pkg"),
        ("darwin", "x86_64", "macos-x86_64.pkg"),
        ("linux", "x86_64", "linux-x86_64.run"),
    ],
)
def test_installer_name(system, machine, expected):
    assert mi.installer_name("2026.12.0", system, machine) == f"PETProjectionDataVisualization-2026.12.0-{expected}"
    assert "+" not in mi.installer_name("2026.12.1.dev5+gabc", system, machine)


def test_macos_distribution_offers_a_per_user_install_for_one_processor():
    root = ET.fromstring(mi.distribution_xml("2026.12.1.dev5+gabc", "arm64").encode())
    assert need(root.find("options")).get("hostArchitectures") == "arm64"
    assert need(root.find("domains")).get("enable_currentUserHome") == "true"
    (package,) = [e for e in root.findall("pkg-ref") if e.text]
    assert package.get("version") == "2026.12.1" and package.text == "app.pkg"


@pytest.fixture
def make(tmp_path):
    """make(version, libraries): an installer for a stand-in app that prints its version and holds these libraries.
    With ``foreign`` root builds it from files of user 1001; any other user is already a stranger to root."""

    def build(version, libraries=(), *, foreign=False):
        bundle = tmp_path / version / mi.NAME
        (bundle / "_internal").mkdir(parents=True)
        for name in (version, *libraries):
            (bundle / "_internal" / name).touch()
        exe = bundle / mi.NAME
        exe.write_text(f"#!/bin/sh\necho {version}\n", encoding="utf-8")
        exe.chmod(0o755)
        if foreign and AS_ROOT:
            for path in (bundle, *bundle.rglob("*")):
                os.chown(path, 1001, 1001)
        out = tmp_path / f"{version}.run"
        mi.build_linux(bundle, version, out)
        return out

    return build


def _sh(*args, home, **env):
    return subprocess.run(
        ["sh", *map(str, args)],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "HOME": str(home), **env},
    )


@linux_only
def test_linux_install_update_and_uninstall(tmp_path, make):
    home = tmp_path / "my home"
    home.mkdir()
    app = home / ".local" / "opt" / mi.NAME
    command = home / ".local" / "bin" / mi.COMMAND
    desktop = home / ".local" / "share" / "applications" / f"{mi.APP_ID}.desktop"
    for version in ("2026.12.0", "2026.12.1"):
        r = _sh(make(version), home=home)
        assert r.returncode == 0, r.stderr
        assert subprocess.run([command], check=True, capture_output=True, text=True).stdout == f"{version}\n"
        assert [p.name for p in (app / "_internal").iterdir()] == [version]  # nothing left of the old one
        assert f'Exec="{app}/{mi.NAME}" %f' in desktop.read_text(encoding="utf-8")
        assert [p.name for p in app.parent.iterdir()] == [mi.NAME]  # no temporary folder
    r = _sh(tmp_path / "2026.12.1.run", "--uninstall", home=home)
    assert r.returncode == 0, r.stderr
    assert not app.exists() and not command.is_symlink() and not desktop.exists()
    assert _sh(tmp_path / "2026.12.1.run", "--uninstall", home=home).returncode == 1


@linux_only
@pytest.mark.parametrize(
    ("folder", "command"),
    [
        ("my apps", '"{}/my apps/opt/{}" %f'),
        ("a=b%fc", 'nice -n 0 "{}/a=b%%fc/opt/{}" %f'),
        ('$a`b"c\\d', r'"{}/\\$a\\`b\\"c\\\\d/opt/{}" %f'),
        (r"50%\\$x\n", r'nice -n 0 "{}/50%%\\\\\\\\\\$x\\\\n/opt/{}" %f'),
    ],
)
def test_the_linux_menu_entry_starts_the_app_in_a_folder_with_special_characters(tmp_path, make, folder, command):
    """Issue #340."""
    r = _sh(make("2026.12.0"), "--prefix", tmp_path / folder, home=tmp_path)
    assert r.returncode == 0, r.stderr
    desktop = tmp_path / folder / "share" / "applications" / f"{mi.APP_ID}.desktop"
    exe = f"{mi.NAME}/{mi.NAME}"
    assert f"Exec={command.format(tmp_path, exe)}\n" in desktop.read_text(encoding="utf-8")
    if gio := shutil.which("gio"):  # GLib starts it, as GNOME does
        (tmp_path / folder / "opt" / exe).write_text(
            '#!/bin/sh\necho "$1" > "$OUT.part" && mv "$OUT.part" "$OUT"\n', encoding="utf-8"
        )
        out = tmp_path / "out"
        env = {**os.environ, "OUT": str(out)}
        subprocess.run([gio, "launch", desktop, tmp_path / "scan %f.hs"], check=True, env=env, timeout=30)
        end = time.monotonic() + 30  # gio does not wait for the app
        while not out.exists() and time.monotonic() < end:
            time.sleep(0.02)
        assert out.read_text(encoding="utf-8") == f"{tmp_path / 'scan %f.hs'}\n"


@linux_only
def test_the_linux_menu_entry_has_the_icon_until_it_is_uninstalled(tmp_path, make):
    """Issue #530."""
    run = make("2026.12.0")
    folder = tmp_path / "2026.12.0" / mi.NAME / "_internal" / "pet_projection_data_visualization" / "icons"
    folder.mkdir(parents=True)
    for size in (16, 256):
        (folder / f"{size}.png").write_text(f"{size}", encoding="utf-8")
    mi.build_linux(tmp_path / "2026.12.0" / mi.NAME, "2026.12.0", run)
    share = tmp_path / "my home" / "share"
    theirs = share / "icons" / "hicolor" / "16x16" / "apps" / "other.png"
    theirs.parent.mkdir(parents=True)
    theirs.touch()
    for _ in range(2):  # an update too
        r = _sh(run, "--prefix", share.parent, home=tmp_path)
        assert r.returncode == 0, r.stderr
    icons = {p.relative_to(share / "icons").as_posix(): p for p in share.rglob(f"{mi.APP_ID}.png")}
    assert {k: p.read_text("utf-8") for k, p in icons.items()} == {
        f"hicolor/{n}x{n}/apps/{mi.APP_ID}.png": f"{n}" for n in (16, 256)
    }
    assert f"\nIcon={mi.APP_ID}\n" in (share / "applications" / f"{mi.APP_ID}.desktop").read_text(encoding="utf-8")
    r = _sh(run, "--uninstall", "--prefix", share.parent, home=tmp_path)
    assert r.returncode == 0, r.stderr
    assert list(share.rglob("*.png")) == [theirs]


@linux_only
def test_linux_archive_belongs_to_root(make):
    """Issue #145: the build machine's user is a stranger on the computer it is installed on."""
    with make("2026.12.0", foreign=True).open("rb") as f:
        for _ in range(mi.linux_header("", "").count("\n")):
            f.readline()
        with tarfile.open(fileobj=f, mode="r|gz") as tar:
            owners = {(m.uid, m.gid, m.uname, m.gname) for m in tar}
    assert owners == {(0, 0, "root", "root")}


@linux_only
@pytest.mark.skipif(not AS_ROOT, reason="only root can give files away")
def test_linux_install_as_root_belongs_to_root(tmp_path, make, monkeypatch):
    """Issue #145: also when the archive names another owner."""
    pack = mi.shutil.make_archive

    def pack_with_builder(*args, **kwargs):
        return pack(*args, **{**kwargs, "owner": None, "group": None})

    monkeypatch.setattr(mi.shutil, "make_archive", pack_with_builder)
    prefix = tmp_path / "usr"
    r = _sh(make("2026.12.0", foreign=True), "--prefix", prefix, home=tmp_path)
    assert r.returncode == 0, r.stderr
    installed = [prefix, *prefix.rglob("*")]
    assert prefix / "opt" / mi.NAME / "_internal" / "2026.12.0" in installed
    assert {(p.lstat().st_uid, p.lstat().st_gid) for p in installed} == {(0, 0)}


def _install_with_umask(run, prefix, umask, **who):
    return subprocess.run(
        ["sh", run, "--prefix", prefix], check=False, capture_output=True, text=True, umask=umask, **who
    )


def _assert_open_to_everyone(prefix):
    paths = [prefix, *prefix.rglob("*")]
    assert {prefix / "bin", prefix / "opt" / mi.NAME, prefix / "share" / "applications"} < set(paths)
    for path in paths:
        mode = path.lstat().st_mode
        assert mode & 0o004, path
        assert mode & 0o001 or not path.is_dir(), path


@linux_only
@pytest.mark.skipif(not AS_ROOT, reason="only root installs for everyone")
def test_everyone_can_start_what_root_installs_with_a_strict_umask(tmp_path, make):
    """Issue #463: also an update over an app and a menu entry that only root can use."""
    prefix = tmp_path / "usr"
    r = _install_with_umask(make("2026.12.0"), prefix, 0o077)
    assert r.returncode == 0, r.stderr
    _assert_open_to_everyone(prefix)
    # as the first installer left it
    (prefix / "opt" / mi.NAME).chmod(0o700)
    (prefix / "share" / "applications" / f"{mi.APP_ID}.desktop").chmod(0o600)
    r = _install_with_umask(make("2026.12.1"), prefix, 0o077)
    assert r.returncode == 0, r.stderr
    _assert_open_to_everyone(prefix)


@pytest.fixture
def open_folder():
    """A folder that every user can open, unlike tmp_path."""
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name).resolve()
        folder.chmod(0o755)
        yield folder


@linux_only
@pytest.mark.skipif(not AS_ROOT, reason="only root installs for everyone")
def test_everyone_can_start_an_app_that_was_built_with_a_strict_umask(tmp_path, make, monkeypatch):
    pack = mi.shutil.make_archive

    def pack_closed(kind, name, root_dir, base_dir, **options):
        subprocess.run(["chmod", "-R", "go=", root_dir / base_dir], check=True)
        return pack(kind, name, root_dir=root_dir, base_dir=base_dir, **options)

    monkeypatch.setattr(mi.shutil, "make_archive", pack_closed)
    prefix = tmp_path / "usr"
    r = _install_with_umask(make("2026.12.0"), prefix, 0o022)
    assert r.returncode == 0, r.stderr
    _assert_open_to_everyone(prefix)
    assert (prefix / "opt" / mi.NAME / mi.NAME).stat().st_mode & 0o777 == 0o755
    assert (prefix / "opt" / mi.NAME / "_internal" / "2026.12.0").stat().st_mode & 0o777 == 0o644


@linux_only
@pytest.mark.skipif(not AS_ROOT, reason="only root installs for everyone")
def test_everyone_can_start_what_a_small_update_of_root_brings(tmp_path, make):
    """The viewer that root runs has put it together with root's umask."""
    prefix = tmp_path / "usr"
    r = _install_with_umask(make("2026.12.0"), prefix, 0o077)
    assert r.returncode == 0, r.stderr
    staged = prefix / "opt" / f".{mi.NAME}.update"
    shutil.copytree(tmp_path / "2026.12.0" / mi.NAME, staged)
    (staged / "_internal" / "2026.12.0").rename(staged / "_internal" / "2026.12.1")
    subprocess.run(["chmod", "-R", "go=", staged], check=True)
    r = _install_with_umask(mi.build_small("2026.12.1", tmp_path), prefix, 0o077)
    assert r.returncode == 0, r.stderr
    assert (prefix / "opt" / mi.NAME / "_internal" / "2026.12.1").exists()
    _assert_open_to_everyone(prefix)


def _warnings(run, prefix, **env):
    r = _sh(run, "--prefix", prefix, home=env.pop("home", "/root"), **env)
    assert r.returncode == 0, r.stderr
    return [ln.removeprefix("Other users cannot start it, because ") for ln in r.stdout.splitlines() if "Other" in ln]


@linux_only
@pytest.mark.skipif(not AS_ROOT, reason="only root installs for everyone")
def test_root_is_told_which_folders_other_users_cannot_open(open_folder, make):
    """Issue #463: those that were there already keep their mode, also the ones above the prefix."""
    run = make("2026.12.0")
    assert _warnings(run, open_folder / "open") == []
    above = open_folder / "above"
    prefix = above / "usr"
    closed = [prefix, above, prefix / "opt", prefix / "share"]
    for folder in (above, prefix, *closed[2:]):
        folder.mkdir(mode=0o700)
    assert _warnings(run, prefix) == [
        f'{folder} is closed to them. To open it: chmod {mode} "{folder}"'
        for folder, mode in zip(closed, ["go+x", "go+x", "go+rx", "go+rx"], strict=True)
    ]
    assert {folder.stat().st_mode & 0o777 for folder in closed} == {0o700}


@linux_only
@pytest.mark.skipif(not AS_ROOT, reason="only root installs for everyone")
def test_root_is_not_told_to_open_the_home_folder(open_folder, make):
    home = open_folder / "root"
    home.mkdir(mode=0o700)
    run = make("2026.12.0")
    advice = f"{home} is closed to them. To install it for everyone, add: --prefix /usr/local"
    assert _warnings(run, home / ".local", home=home) == [advice]
    home.chmod(0o755)
    assert _warnings(run, home / ".local", home=home) == []
    (home / ".local" / "share").chmod(0o700)
    assert _warnings(run, home / ".local", home=home) == [advice.replace(str(home), f"{home}/.local/share", 1)]


@linux_only
def test_a_user_who_is_not_root_keeps_their_umask(open_folder, make):
    run = make("2026.12.0")
    who = {"user": 1001, "group": 1001, "extra_groups": []} if AS_ROOT else {}
    shutil.copy(run, open_folder)
    if AS_ROOT:
        os.chown(open_folder, 1001, 1001)
    r = _install_with_umask(open_folder / run.name, open_folder / "local", 0o077, **who)
    assert r.returncode == 0, r.stderr
    assert "Other" not in r.stdout
    private = [open_folder / "local" / name for name in ("bin", "opt", f"opt/{mi.NAME}")]
    assert [p.stat().st_mode & 0o777 for p in private] == [0o700] * 3


@linux_only
@pytest.mark.parametrize("target_exists", [True, False])
def test_linux_installer_keeps_a_command_that_another_tool_installed(tmp_path, make, target_exists):
    """Issue #194: pipx and uv put their link in the same place."""
    run = make("2026.12.0")
    app = tmp_path / ".local" / "opt" / mi.NAME / mi.NAME
    command = tmp_path / ".local" / "bin" / mi.COMMAND
    other = tmp_path / "pipx" / "venvs" / mi.COMMAND
    other.parent.mkdir(parents=True)
    if target_exists:
        other.write_text("#!/bin/sh\necho pipx\n", encoding="utf-8")
        other.chmod(0o755)
    command.parent.mkdir(parents=True)
    command.symlink_to(other)
    for _ in range(2):  # a first installation and an update
        r = _sh(run, home=tmp_path)
        assert r.returncode == 0, r.stderr
        assert command.readlink() == other
        assert f"{command} belongs to another installation ({other}) and was left as it is" in r.stdout
        assert f"or with: {app}\n" in r.stdout
    r = _sh(run, "--uninstall", home=tmp_path)
    assert r.returncode == 0, r.stderr
    assert f"{command} belongs to another installation ({other}) and was left as it is" in r.stdout
    assert not app.exists() and command.readlink() == other


@linux_only
def test_linux_installer_knows_its_own_command_by_another_path(tmp_path, make):
    run = make("2026.12.0")
    prefix = tmp_path / "p"
    command = prefix / "bin" / mi.COMMAND
    same = tmp_path / "same"
    same.symlink_to(prefix)
    assert _sh(run, "--prefix", prefix, home=tmp_path).returncode == 0
    r = _sh(run, "--prefix", same, home=tmp_path)
    assert r.returncode == 0 and "left as it is" not in r.stdout
    r = _sh(run, "--uninstall", "--prefix", prefix, home=tmp_path)
    assert r.returncode == 0 and "left as it is" not in r.stdout
    assert not command.is_symlink()


@linux_only
def test_linux_installer_repairs_its_own_broken_command(tmp_path, make):
    run = make("2026.12.0")
    app = tmp_path / "p" / "opt" / mi.NAME
    command = tmp_path / "p" / "bin" / mi.COMMAND
    command.parent.mkdir(parents=True)
    command.symlink_to(app / mi.NAME)  # the app's folder was deleted by hand
    r = _sh(run, "--prefix", tmp_path / "p", home=tmp_path)
    assert r.returncode == 0 and "left as it is" not in r.stdout
    assert command.exists()


@linux_only
@pytest.mark.parametrize("args", [[], ["--uninstall"]])
def test_linux_installer_knows_its_own_command_after_the_home_folder_was_renamed(tmp_path, make, args):
    run = make("2026.12.0")
    old, new = tmp_path / "old", tmp_path / "new"
    assert _sh(run, "--prefix", old, home=tmp_path).returncode == 0
    old.rename(new)
    r = _sh(run, *args, "--prefix", new, home=tmp_path)
    assert r.returncode == 0 and "left as it is" not in r.stdout
    command = new / "bin" / mi.COMMAND
    assert not command.is_symlink() if args else command.exists()


@linux_only
def test_a_failed_check_still_uninstalls(tmp_path, make, monkeypatch):
    monkeypatch.setattr(mi.tempfile, "tempdir", str(tmp_path))
    installer = make("2026.12.0")

    def fail_the_check():
        with mi.installed(installer) as app:
            assert app.exists()
            raise SystemExit("self-test failed")

    with pytest.raises(SystemExit, match="self-test"):
        fail_the_check()
    assert not list(tmp_path.glob("petpdv *"))


@linux_only
def test_linux_installer_leaves_other_files_alone(tmp_path, make):
    run = make("2026.12.0")
    other = tmp_path / "p" / "opt" / mi.NAME / "notes.txt"
    other.parent.mkdir(parents=True)
    other.write_text("mine", encoding="utf-8")
    for args in ([], ["--uninstall"]):
        r = _sh(run, *args, "--prefix", tmp_path / "p", home=tmp_path)
        assert r.returncode == 1 and "nothing was changed" in r.stderr
    assert other.read_text(encoding="utf-8") == "mine"
    assert _sh(run, "--nonsense", home=tmp_path).returncode == 2


@linux_only
def test_a_damaged_linux_installer_changes_nothing(tmp_path, make):
    run = make("2026.12.0")
    run.write_bytes(run.read_bytes()[:-100])
    assert _sh(run, "--prefix", tmp_path / "p", home=tmp_path).returncode != 0
    assert not list((tmp_path / "p" / "opt").iterdir())


def _tool(folder, name, script):
    """Put a stand-in for this command in ``folder``, and give the PATH that finds it first."""
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    (folder / name).chmod(0o755)
    return f"{folder}:{os.environ['PATH']}"


# deletes the main program first, and then the installer is killed, as when the computer is switched off
KILLED_WHILE_DELETING = f"""for f; do :; done
[ -d "$f" ] || exec /bin/rm "$@"
find "$f" -name {mi.NAME} -type f -delete; kill -KILL $PPID"""


@linux_only
def test_an_update_killed_while_it_deletes_the_old_version_leaves_the_new_one(tmp_path, make):
    """Issue #337."""
    app = tmp_path / ".local" / "opt" / mi.NAME / mi.NAME
    assert _sh(make("2026.12.0"), home=tmp_path).returncode == 0
    update = make("2026.12.1")
    assert _sh(update, home=tmp_path, PATH=_tool(tmp_path / "tools", "rm", KILLED_WHILE_DELETING)).returncode < 0
    assert subprocess.run([app], check=True, capture_output=True, text=True).stdout == "2026.12.1\n"
    assert _sh(update, home=tmp_path).returncode == 0
    assert _sh(update, "--uninstall", home=tmp_path).returncode == 0


@linux_only
@pytest.mark.parametrize("stop", ["", "kill -TERM $PPID", "kill -INT $PPID", "kill -PIPE $PPID"])
@pytest.mark.parametrize("linked", [False, True])
def test_an_update_that_stops_between_the_versions_puts_the_old_one_back(tmp_path, make, stop, linked):
    """Issue #337. ``linked``: the user moved the app to another disk and left a link."""
    app = tmp_path / ".local" / "opt" / mi.NAME
    assert _sh(make("2026.12.0"), home=tmp_path).returncode == 0
    if linked:
        app.rename(app.parent / "elsewhere")
        app.symlink_to("elsewhere")
    before = sorted(app.parent.iterdir())
    # the new version can't be put in place
    mv = f'case "$1" in */opt/.*/{mi.NAME}) {stop or ":"}; exit 1 ;; esac; exec /bin/mv "$@"'
    r = _sh(make("2026.12.1"), home=tmp_path, PATH=_tool(tmp_path / "tools", "mv", mv))
    assert r.returncode == 1
    assert subprocess.run([app / mi.NAME], check=True, capture_output=True, text=True).stdout == "2026.12.0\n"
    assert sorted(app.parent.iterdir()) == before  # no temporary folder


@linux_only
def test_a_killed_uninstall_can_be_repeated(tmp_path, make):
    """Issue #337."""
    run = make("2026.12.0")
    assert _sh(run, home=tmp_path).returncode == 0
    path = _tool(tmp_path / "tools", "rm", KILLED_WHILE_DELETING)
    assert _sh(run, "--uninstall", home=tmp_path, PATH=path).returncode < 0
    r = _sh(run, "--uninstall", home=tmp_path)
    assert r.returncode == 0, r.stderr
    assert not [p for p in (tmp_path / ".local").rglob("*") if not p.is_dir()]


BUNDLED = ["libxkbcommon.so.0", "libfontconfig.so.1", "libdbus-1.so.3", "libxcb-cursor.so.0"]
OPENGL = ["libEGL.so.1", "libGL.so.1", "libOpenGL.so.0"]


@linux_only
@pytest.mark.parametrize(
    ("bundled", "system", "missing", "packages"),
    [
        (BUNDLED, OPENGL, "", ""),
        (BUNDLED, ["libGL.so.1"], "libEGL.so.1 libOpenGL.so.0", "libegl1 libopengl0"),
        (BUNDLED[:-1], OPENGL, "libxcb-cursor.so.0", "libxcb-cursor0"),
        (
            [],
            [],
            " ".join(OPENGL + BUNDLED),
            "libegl1 libgl1 libopengl0 libxkbcommon0 libfontconfig1 libdbus-1-3 libxcb-cursor0",
        ),
    ],
)
def test_linux_installer_names_only_libraries_that_nothing_provides(tmp_path, make, bundled, system, missing, packages):
    """Issue #193: it asked for libraries that are inside the app."""
    tools = tmp_path / "tools"
    tools.mkdir()
    ldconfig = tools / "ldconfig"  # stands in for the libraries of the computer the test runs on
    listing = "\n".join(f"\t{lib} (libc6,x86-64) => /usr/lib/{lib}" for lib in system)
    ldconfig.write_text(f"#!/bin/sh\ncat <<'EOF'\n{listing}\nEOF\n", encoding="utf-8")
    ldconfig.chmod(0o755)
    run = make("2026.12.0", bundled)
    r = _sh(run, home=tmp_path, PATH=f"{tools}:{os.environ['PATH']}")
    assert r.returncode == 0, r.stderr
    if missing:
        assert f"seem to be missing: {missing}\n" in r.stdout
        assert f"sudo apt-get install {packages}\n" in r.stdout
    else:
        assert "missing" not in r.stdout and "apt-get" not in r.stdout
