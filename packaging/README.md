# Frozen app (macOS, Windows, Linux)

PyInstaller builds a standalone viewer with Python, Qt and **STIR included**. Interfile `.hs`
projection data opens without any STIR install.

| OS      | app in `dist/`                                            | installer (`--installer`)                     |
|---------|-----------------------------------------------------------|-----------------------------------------------|
| macOS   | `PETProjectionDataVisualization.app` (ad-hoc signed)      | `...-macos-arm64.pkg`, `...-macos-x86_64.pkg` |
| Windows | `PETProjectionDataVisualization/PETProjectionDataVisualization.exe` (one folder) | `...-windows-x86_64-setup.exe` |
| Linux   | `PETProjectionDataVisualization/PETProjectionDataVisualization` (one folder) | `...-linux-x86_64.run` |

`--archive` packs the app as a `.zip` (macOS, Windows) or `.tar.gz` (Linux) without an installer.

## Layout

- `environment-app.yml`: the conda-forge build environment (python 3.12, STIR 6.5, PySide6,
  pyqtgraph, PyInstaller). Only STIR is pinned: raise it there on purpose. The rest is the newest at each build.
- `PETProjectionDataVisualization.spec`: the shared PyInstaller spec. It bundles the STIR SWIG
  module, the libraries it links, STIR's config tables (the folder that holds
  `radionuclide_info.json`) and `scripts/ci_smoke.py` for the self-test.
- `entry.py`: the frozen entry point. If `STIR_CONFIG_DIR` is unset, or names a folder without
  STIR's tables, it points it at the bundled ones, then calls `pet_projection_data_visualization.cli:main`.
- `build_app.py`: freezes the viewer, ad-hoc signs it on macOS, self-tests it, and with
  `--installer` or `--archive` packs it.
- `icon/`: the app's icon for Windows (`app.ico`) and macOS (`app.icns`), and `draw_icon.py`, which draws it with Blender
  and also writes the pictures in `src/pet_projection_data_visualization/icons/`. Run it only to change the icon.
- `make_installer.py`, `windows/installer.nsi`, `linux/install.sh`: the installers.
- `make_parts.py`: writes the list of the app's files and the pack, for updates of changed files only.
- `update_test.py`: tests updating the installed app.
- `macos/`: `info_plist.py` (bundle id `io.github.robbietuk.petprojectiondatavisualization` and the
  `.hs`/`.npy`/`.npz` document types) and `build_app.sh` (local build without conda).
- `make_env.py`: creates the environment with py-rattler (used by `macos/build_app.sh`).

## Build

On any OS, in an environment made from `environment-app.yml`:

```bash
python packaging/build_app.py --installer --sample path/to/smalllong.hs
```

On a Mac with nothing installed but [uv](https://docs.astral.sh/uv/) and the Xcode command line tools:

```bash
packaging/macos/build_app.sh --sample path/to/smalllong.hs
```

That script creates `build/env` with py-rattler: no conda install and no shell-profile changes.
`FRESH=1` recreates the environment.

The build first installs the viewer from this checkout into the environment (`pip install --no-deps -e .`, which
needs the network), because that writes the version. The version comes from the git tags: without them it is a
development version such as `0.0.1.dev5`. To choose it yourself, as in a copy without git, set
`SETUPTOOLS_SCM_PRETEND_VERSION=2026.12.0`.

The self-test runs the frozen executable headless (`QT_QPA_PLATFORM=offscreen`) on the demo data,
and also on `--sample` (or `$STIR_TEST_PROJDATA`) when given. It fails unless `stir` is imported
from inside the bundle, or when fontconfig or ROOT prints an error about a missing file. With STIR's own
`smalllong.hs` as the sample, it also compares a few values with the known ones. To run it by hand:
`PETPDV_SELF_TEST=1 QT_QPA_PLATFORM=offscreen <executable> --demo --out shot.png`.
On Linux, `--installer --x11` also starts the installed app in a real X11 window (`QT_QPA_PLATFORM=xcb`). Without a
screen, run the build under `xvfb-run -a`.

CI (`.github/workflows/app.yml`) does this on Linux, Windows and macOS (Apple silicon, and Intel except on pull
requests), using `setup-micromamba`, and uploads the installers as artifacts.

## Installers

None of them needs an administrator, and each replaces an older version of the app.

- **Windows** (NSIS, conda-forge `nsis`): installs for the current user in `%LOCALAPPDATA%\Programs`, with a Start
  menu entry; uninstall from *Settings > Apps*. Silent: `...-setup.exe /S`.
  `/D=<folder>`, as the last argument, with backslashes and without quotes, installs elsewhere. If that folder holds
  another program (`_internal`, `etc`, `uninstall.exe`, `.new`, `.old`, `.update` or `.update-...`), the installer
  changes nothing and stops, silently with exit code 2. It still accepts what is left of an installation of the viewer.
  If it refuses only because of an `uninstall.exe` that no program needs any more, delete that file.
  While the viewer is open, updating and uninstalling change nothing and ask to close it. A silent update ends with
  exit code 2. `uninstall.exe /S` always returns 0 at once, because it carries on in a copy of itself; to get its exit
  code, add the folder as the last argument, without quotes: `uninstall.exe /S _?=<folder>`. Then `uninstall.exe` itself
  stays; delete it, or leave it for the next installation there.
- **macOS** (`pkgbuild`, `productbuild`): installs in `/Applications` for everyone, or in `~/Applications` for the
  current user. Uninstall by dragging the app to the Bin.
- **Linux** (a shell script with the app attached): `sh ...-linux-x86_64.run` installs in `~/.local`, with a menu entry
  and the command `pet-projection-data-visualization`. `--prefix DIR` installs elsewhere and `--uninstall` removes it.
  Run as root, it makes the app readable for everyone, whatever root's umask is. If other users cannot open the
  prefix or a folder above it, it says so and leaves that folder as it is.

`--installer` also tests the installer: it installs it, runs the self-test on the installed app
(the demo and the sample), and uninstalls it. On GitHub Actions, or with `--hide-environment`, the build environment is
moved to `<environment>.hidden` during that test, so that the app cannot use files that users do not have. If the build
is killed at that moment, rename it back. This is not possible on Windows, where only the environment variables are
cleaned.
It stops if the app is already installed there. On Windows it also checks that updating and uninstalling change
nothing while the installed app is open, that `/D=` refuses a folder with another program, and that it accepts
what is left of an installation.

### How the app updates itself

`updater/self_update.py` asks GitHub for the newest release and downloads its installer into the user's cache folder. It runs the
file only if its size and SHA-256 are those that GitHub's API gives. `updater/update_install.py` then starts it:

- **Windows:** `...-setup.exe /UPDATE` waits for the viewer to close, shows only its progress and opens the new version, or the
  old one if it fails.
  The installer always unpacks beside the old version (`.new`) and swaps the two at the end (`.old`). A swap that was
  interrupted is repaired by the next installation. The small installer (below) may then only put the old version back.
- **Linux:** a shell waits for the viewer to close, runs the `.run` file, and opens the viewer again, whether it worked
  or not. The installer's output is in `update.log` in the cache folder.
- **macOS:** the `.pkg` opens in Apple's Installer.

On Windows and Linux an update downloads only what has changed, if it can (`updater/parts.py`):

1. `--installer` also writes two files beside the installer, for the release: `...-files.json` lists every file of the
   app with its SHA-256, and `...-files.pack` holds these files, each compressed on its own.
2. The app compares its own files with the list, and fetches those that differ from the pack with HTTP range requests.
3. It puts the new version together beside the old one, in `.update` (Windows) or
   `opt/.PETProjectionDataVisualization.update` (Linux), and checks the SHA-256 of every file. The folder has a name of
   its own until it is complete, as a second viewer may do the same. The result is the same as
   after the whole installer, so nothing depends on comparing versions.
4. A small installer, which is in the pack too (`CHANGES_ONLY` in `installer.nsi`, an empty `PAYLOAD_LINE` in
   `install.sh`), lets the two versions change places.

It takes the whole installer when a file of STIR differs (`STIR` in `parts.py`), when the release lacks the two files,
when anything in these steps fails, and after an update that did not finish. On macOS it always does: a replaced file
would break the app's signature.

A library counts as changed when its file does. conda writes the folder of the build environment into some libraries, so
builds are only comparable when that folder is the same, as it is on GitHub.

`--installer` tests this with `update_test.py`: a server on the same computer pretends that the new installer is a newer
release, and the installed app clicks through its own update (`PETPDV_UPDATE_TEST`, see `entry.py`). It then damages a
file of the app, and checks that a second update downloads little and leaves exactly the files of the new version. On Windows it also
kills an installer, holds a file of the app open, and leaves a half-finished swap.

## First launch

The builds are unsigned: no Developer ID and no notarisation. The installers trigger the same warnings: Windows
*More info > Run anyway*, macOS **Open Anyway** in *System Settings > Privacy & Security*. For the app itself:

- **macOS:** right-click (or Control-click) the app, choose **Open**, then **Open** again. On
  macOS 15 and later, try to open it once, then click **Open Anyway** in *System Settings >
  Privacy & Security*. Alternatively, run
  `xattr -dr com.apple.quarantine PETProjectionDataVisualization.app`.
- **Windows:** SmartScreen may warn. Choose *More info > Run anyway*.
- **Linux:** run `PETProjectionDataVisualization/PETProjectionDataVisualization`. The build uses the
  system's OpenGL libraries (and `libxcb`, which comes with them) and its `libfontconfig`, so that it follows the
  system's font settings. It brings most other libraries Qt needs. The installer names any of these that is missing.
  On Debian/Ubuntu install: `sudo apt-get install libegl1 libgl1 libopengl0 libfontconfig1`

## Using it

- Launched with no arguments, it opens an empty window. Load data with **File > Open**.
- On macOS, you can drop `.hs`, `.npy` or `.npz` files on the Dock icon, or use Finder's
  **Open With**. `.hs` only has rank *Alternate*, because Haskell source uses the same extension.
- Command-line options work the same as `pet-projection-data-visualization`. The Windows app shows the text of
  `--help`, `--version` or a wrong option in the terminal that started it, or in a message box if there is none.
  The terminal does not wait for the app, so the text may come after the next prompt; press Enter for a new one.

## Notes

- Without the bundle, conda-forge `stir` 6.4.0 needs `STIR_CONFIG_DIR` to read `.hs` files.
  - On macOS and Linux, the relocated compiled-in path is padded with NUL bytes.
  - On Windows, it names `STIR-6.3`.
  - Either way, the error is *find_STIR_config_file error opening file ...*.
  - Fix: set `STIR_CONFIG_DIR` to the folder that holds `radionuclide_info.json`.
- The bundle ignores `STIR_PYTHON_PATH`, so it always uses its own STIR. `--stir-path` still
  overrides on purpose.
- The macOS app is about 200 MB (76 MB zipped), mostly Qt, ICU, OpenBLAS and STIR/ROOT.

## Licences and other notes

- `licenses/THIRD_PARTY.txt` in the bundle (`Contents/Resources/licenses/` on macOS, `_internal/licenses/`
  elsewhere) lists every conda-forge package that contributed a file: version, SPDX licence, home
  page and the exact package URL. Each package's own licence files sit next to it, and so do the viewer's
  `LICENSE` and `NOTICE`. Texts that a package leaves out (GCC's libraries, SQLite, PCRE2, those STIR's
  licence refers to, GPL-3 for Qt) come from `packaging/licenses/`. The build fails when a package has no licence
  text: add it there and to `third_party.py`. Sources are
  on conda-forge and the upstream home pages. They include Qt/PySide6 (LGPL-3), STIR (Apache-2.0 and the
  PARAPET licence), ROOT (LGPL-2.1), OpenBLAS and libgfortran.
- GPL-3 readline/history and Tcl/Tk are deliberately left out (`readline` and `tkinter` are excluded).
- ROOT's `etc/gitinfo.txt` goes next to the folder holding `libCore`, so ROOT no longer prints
  *ReadGitInfo ... not found* at start-up.
- The bundle contains some absolute paths of the build machine (in compiled-in defaults such as STIR's
  config dir). They are not used at run time, because the bundle sets `STIR_CONFIG_DIR` itself.
