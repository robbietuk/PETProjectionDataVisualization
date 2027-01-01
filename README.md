# PETProjectionDataVisualization

**Look inside your PET projection data.** An interactive desktop viewer for
[STIR](https://github.com/UCL/STIR) sinograms, viewgrams and tangential slices, with a time-of-flight (TOF)
dimension you can step through, play back or collapse.

<!-- The pictures are retaken for every release: scripts/screenshots.py --readme -->
<picture>
  <source media="(prefers-color-scheme: light)" srcset="docs/screenshots/light.png">
  <img src="docs/screenshots/dark.png" alt="The viewer with a sinogram of the demo data. Beside it are the scanner in 3D with one line of response, and the TOF profile and the line profile of that line.">
</picture>

[![tests](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/test.yml?query=branch%3Amain)
[![pre-commit](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/pre-commit.yml/badge.svg?branch=main)](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/pre-commit.yml?query=branch%3Amain)
[![real STIR](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/stir.yml/badge.svg?branch=main)](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/stir.yml?query=branch%3Amain)
[![build](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/build.yml/badge.svg?branch=main)](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/build.yml?query=branch%3Amain)
[![app](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/app.yml/badge.svg?branch=main)](https://github.com/robbietuk/PETProjectionDataVisualization/actions/workflows/app.yml?query=branch%3Amain)

<!-- The conda-forge badge shows "not found" until the package is published. -->
[![conda-forge version](https://img.shields.io/conda/vn/conda-forge/petprojectiondatavisualization)](https://anaconda.org/conda-forge/petprojectiondatavisualization)
[![conda-forge platforms](https://img.shields.io/conda/pn/conda-forge/petprojectiondatavisualization)](https://anaconda.org/conda-forge/petprojectiondatavisualization)
[![last commit](https://img.shields.io/github/last-commit/robbietuk/PETProjectionDataVisualization/main)](https://github.com/robbietuk/PETProjectionDataVisualization/commits/main)
[![commits since latest release](https://img.shields.io/github/commits-since/robbietuk/PETProjectionDataVisualization/latest/main)](https://github.com/robbietuk/PETProjectionDataVisualization/commits/main)
[![license](https://img.shields.io/github/license/robbietuk/PETProjectionDataVisualization)](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/LICENSE)

## A session, step by step

**1. Open your data.** Press *Open file...* for a STIR `.hs` file or a numpy array, or load the demo. Files that you
opened before are listed under *Data*.

![The window before data is loaded, with the buttons Open file and Load demo data](docs/screenshots/start.png)

**2. Choose a slice.** Switch between *Sinogram*, *Viewgram* and *Tangential*, and step through the segments,
positions and TOF bins with the sliders. The scanner view shows which lines of response the slice holds. Here is the same
line, in orange, in a sinogram, a viewgram and a tangential slice:

![The scanner view of a sinogram, a viewgram and a tangential slice, each with the same line of response](docs/screenshots/scanner.png)

**3. Read a line of response.** Hover over the image for its value and profiles, and click to freeze them. This
viewgram is summed over TOF; the TOF profile shows which bins the counts came from, and the line profile has a faint
curve for each bin:

![A viewgram in the inferno colour map, with the scanner view, the TOF profile and one line profile per TOF bin](docs/screenshots/viewgram.png)

**4. Compare slices.** Press *Global range* to lock the colours to the range of the whole data set, then Space to play
through the TOF bins. The profiles stay on the frozen line:

![Playing through the TOF bins of the demo data](docs/screenshots/tof.gif)

**Short of space?** In a narrow window, such as half a screen, the profile plots fold into the *Profiles* tab, and the
scanner view stays beside the image. Click the tab to pop the plots out over the image:

<img src="docs/screenshots/narrow.png" width="480" alt="The light theme in a narrow window, with the scanner view and the profile plots in front of the image">

[Using the window](#using-the-window) describes every control and key.

## What you can do

* **Slice three ways:** sinogram, viewgram or tangential, through every segment.
* **Explore TOF:** step or play through the bins, or show their Sum, Mean or Max. Or collapse TOF with one switch and
  see plain non-TOF sinograms and viewgrams.
* **Read values:** hover for the value and the TOF profile of a line of response; click to freeze it.
* **Plot profiles** along a row, a column or any line you draw, also one curve per TOF bin.
* **See where a slice lies in the scanner:** a 3D view shows its lines of response, and the one under the cursor.
* **Compare slices fairly:** lock the colour levels, or set them to the range of the whole data set.
* **Work in light or dark,** full screen or in half of one.
* **Open** STIR `.hs` files, numpy `.npy`/`.npz` arrays, or a `stir.ProjData` straight from
  [Python](#3-from-python).

## Try it in a minute

No data and no STIR needed. With [uv](https://docs.astral.sh/uv/), one command fetches Python and the viewer and
opens the demo, and installs nothing permanently:

```sh
uvx --python 3.13 --from https://github.com/robbietuk/PETProjectionDataVisualization/archive/refs/heads/main.zip pet-projection-data-visualization --demo
```

Or with Python 3.11 or newer, in a virtual environment:

```sh
pip install https://github.com/robbietuk/PETProjectionDataVisualization/archive/refs/heads/main.zip
pet-projection-data-visualization --demo
```

For your own `.hs` files you also need STIR, which the installers and the conda route bring along:
see [Getting set up](#getting-set-up).

The viewer is built with PySide6 and pyqtgraph. It started as a rewrite of STIR's
`examples/python/projdata_visualisation` (PyQt5 + matplotlib), which is still part of STIR and unchanged. See
[docs/PLAN.md](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/docs/PLAN.md) for design decisions and the roadmap.

## Getting set up

New to Python or conda? The [step-by-step guide](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/docs/INSTALL.md)
covers Windows, macOS and Linux: installing Python 3.11 or newer, Miniforge and the viewer, checking it works,
and common problems (such as macOS's built-in `/usr/bin/python3`, which is 3.9 and too old). In short:

* **Installer, no Python needed:** download the one for Windows, macOS or Linux from
  [GitHub Releases](https://github.com/robbietuk/PETProjectionDataVisualization/releases). STIR is included, and
  the app offers the next version when it is out.
* **conda (recommended, includes STIR):** install [Miniforge](https://github.com/conda-forge/miniforge), then
  `conda create -n petpdv -c conda-forge petprojectiondatavisualization` and `conda activate petpdv`.
* **pip (no STIR):** in a virtual environment with Python 3.11 or newer,
  `pip install https://github.com/robbietuk/PETProjectionDataVisualization/archive/refs/heads/main.zip`. Numpy
  files and the demo work; `.hs` files need STIR from elsewhere.

Then run `pet-projection-data-visualization --demo`. Until the conda-forge package is published, the guide shows how
to install from GitHub. Developer set-up (editable install, pre-commit, tests) is in
[CONTRIBUTING.md](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/CONTRIBUTING.md).

## Versions and changes

Versions are dates, `YEAR.MONTH.N`: `2026.12.0` is the first release of December 2026. `pet-projection-data-visualization --version` prints it. See [CHANGELOG.md](CHANGELOG.md) for what changed
and [CONTRIBUTING.md](CONTRIBUTING.md) for pull requests and releasing.

## Install

STIR's Python module is a compiled extension and is **not** a pip dependency; the viewer finds it
at run time. To install from a clone of this repository (macOS/Linux shell; for Windows and for installing
Python or conda first, see [Getting set up](#getting-set-up)), pick one:

```sh
# A) conda (recommended): STIR, Qt and the viewer in one environment
conda env create -f environment.yml && conda activate stir-viewer
pip install -e .                      # run from this directory

# B) existing STIR source build + a venv. The venv must use the SAME Python minor version (and a numpy
#    ABI compatible with) the one STIR was built against, or `import stir` will fail.
python -m venv .venv && . .venv/bin/activate
pip install -e .                      # numpy, PySide6, pyqtgraph
export LD_LIBRARY_PATH=<STIR install>/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}   # DYLD_LIBRARY_PATH on macOS; on Windows --stir-path also registers <prefix>/bin and <prefix>/lib
pet-projection-data-visualization file.hs --stir-path <STIR install>/python

# C) no STIR at all: numpy files and the synthetic demo still work
pip install -e . && pet-projection-data-visualization --demo
```

## Loading data

The viewer accepts three kinds of input:

| Input | Needs `stir`? | Notes |
|---|---|---|
| STIR projection data: an Interfile header (`.hs`) or any other file `stir.ProjData.read_from_file` can open | yes | Read lazily, one segment (and TOF bin) at a time. Exception: STIR loads a GE raw data file (RDF9) into memory completely when it opens, and `--cache-size` does not limit that. |
| A numpy file (`.npy` / `.npz`) | no | Read lazily too, unless it is compressed or in Fortran order. See [numpy layout](#numpy-layout) below. |
| The built-in demo (`--demo`) | no | A synthetic TOF phantom, handy to check the install. |

### 1. From the command line

Run these from an environment where the viewer is installed (see [Install](#install)):

```sh
pet-projection-data-visualization my_sinogram.hs                    # STIR projection data
pet-projection-data-visualization -f my_sinogram.hs                 # same, old-tool spelling (or --filename)
python -P -m pet_projection_data_visualization my_sinogram.hs       # same, without the console script (-P: run no Python files from the current folder)
pet-projection-data-visualization data.npz                          # numpy arrays
pet-projection-data-visualization --demo                            # synthetic TOF demo
pet-projection-data-visualization                                   # empty window: load from the GUI
pet-projection-data-visualization my_sinogram.hs --theme light      # light colour scheme
pet-projection-data-visualization my_sinogram.hs --cache-size 4096  # cache up to 4 GiB of segments
```

`--cache-size MIB` (default: the size chosen in *Settings*, at first 1024) bounds the memory used to keep segments, Sum/Mean/Max results, single slices and the
sinograms or viewgrams read for hovered TOF profiles, all together. Beyond it the least recently
used ones are dropped and read again when needed; `0` keeps only what is on screen. From Python:
`launch(path, cache_bytes=...)` (`None` for no limit: the whole file may end up in memory). A size given this way counts
for that start only.

If `stir` is a source build that is not on the Python path, tell the viewer where it is installed:

```sh
pet-projection-data-visualization my_sinogram.hs --stir-path <STIR install prefix>/python
# or, once per shell:
export STIR_PYTHON_PATH=<STIR install prefix>/python
export DYLD_LIBRARY_PATH=<STIR install prefix>/lib${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}   # macOS (LD_LIBRARY_PATH on Linux)
```

The `.hs` header must sit next to its data file (`.s`) as STIR expects; relative paths in the header are
resolved by STIR, not by the viewer.

### 2. From the window

* Type or paste a path in the *Data* box and press **Load** (or Enter), or
* press **Browse...** (File > Open) and choose a `.hs`, `.npy` or `.npz` file, or
* use File > **Demo data** for the synthetic phantom.

If loading fails, the reason is shown in a banner at the top of the window and the previously loaded data
stays on screen. The most common message, *Couldn't open scan.hs because STIR isn't set up yet*, means the viewer
cannot see STIR's Python bindings: choose where STIR is installed in the window that opens with it
([below](#the-stir-setup-window)), or use the conda environment, or `--stir-path` / `STIR_PYTHON_PATH` as above.

A file that opens but may be shown wrongly, for example because its header does not match its data file, brings
up a pop-up; its *Open log* button shows the details. STIR's own warnings about a file are listed
in the *Info* flyout, and the status bar says that there are some (not in the installed Windows
app, which cannot read them).

#### The STIR setup window

When you open a `.hs` file and `stir` cannot be imported, the viewer opens **Set up STIR**. Numpy files and
the demo never need STIR, so they never open it. Enter, or **Browse...** to, one of these:

* a conda environment with conda-forge's `stir`, e.g. `~/miniforge3/envs/stir`;
* the `CMAKE_INSTALL_PREFIX` of a STIR source build (the folder that contains `python/stir`), or that
  `python` folder itself.

**Test** tries `import stir` in a separate Python process and reports the result. It also says when that
STIR was built for a different Python version than the one running the viewer. **Save and open** tests the path
too, unless you have just done so, and stores it in `config.json` in your config folder. **Cancel** also stops a test
that is running.

| Platform | Config file |
| --- | --- |
| Linux | `$XDG_CONFIG_HOME/PETProjectionDataVisualization/config.json` (default `~/.config/...`) |
| macOS | `~/Library/Application Support/PETProjectionDataVisualization/config.json` |
| Windows | `%APPDATA%\PETProjectionDataVisualization\config.json` |

The saved path is used at every start. STIR is looked for in this order: `--stir-path`, `STIR_PYTHON_PATH`,
the saved path, then whatever plain `import stir` finds. If the STIR in `STIR_PYTHON_PATH` or the saved path does
not import, the viewer tries the next one and says so in a pop-up. The *Data set* panel names the STIR that read
the file. The packaged app has its own STIR: it ignores the saved path and has no setup window.

After saving, the file opens. Some source builds also need `<prefix>/lib` on the library path
(`LD_LIBRARY_PATH` on Linux, `DYLD_LIBRARY_PATH` on macOS), which is read only when a process starts. **Test** finds
out whether yours does. If so, a viewer started from the command line restarts itself with that path, after saving and at
every later start. If the viewer doesn't start with that path, the next start tests it, leaves it out if it still doesn't
work and says why; once the test passes, the path is used again. After two such starts in a row
although the test passes, the viewer waits until you save the folder again or delete `stir-start.json`. A viewer opened with `launch()` tells you what to set instead. On Windows, STIR's `bin` and `lib`
folders are registered with `os.add_dll_directory`. `PET_PDV_CONFIG_DIR` overrides the
config folder, which also holds the log (`viewer.log`) and what is remembered between sessions (`viewer.ini`). Only
on macOS, `viewer.ini` is in `~/.config/PETProjectionDataVisualization/` instead, unless `PET_PDV_CONFIG_DIR` is set.

If a library of STIR closes the viewer while STIR is loading, the next STIR file you open tests that STIR in a separate
process first. If the test fails, the viewer stays open and says why, or uses the next STIR in the order above. After two
such closes in a row, the viewer waits until you save the folder again or delete the `stir-import-….json` file
that it names. The packaged app has no such test: it waits after two closes.

If `STIR_CONFIG_DIR` does not point at STIR's own tables, the viewer sets it to `share/STIR-<version>/config` of the
STIR it uses. conda-forge's STIR needs this to read `.hs` files.

### 3. From Python

`launch` blocks until the window is closed, then frees the memory and the file it used. It takes a filename, a `stir.ProjData` object you already have
(for example one you just forward projected into), or nothing:

```python
from pet_projection_data_visualization.app import launch    # `launch_GUI` is kept as an alias of the old name

launch("my_sinogram.hs")                         # a filename (.hs, .npy, .npz)

import stir
proj_data = stir.ProjData.read_from_file("my_sinogram.hs")
launch(proj_data)                                # an in-memory stir.ProjData

launch(demo=True)                                # the synthetic demo
launch("my_sinogram.hs", stir_path="/opt/stir/python", theme="light")
```

Import and call `launch` in the main thread. Called from another one, such as a `threading.Thread` started to keep the
prompt, it raises a `RuntimeError`, because Qt's windows only work in the main thread. To keep the prompt, start the
viewer from a terminal.

Ctrl-C closes the window and raises a `KeyboardInterrupt`, unless your program handles Ctrl-C itself, as `asyncio.run`
does. While a file is being read, the window closes after that; press Ctrl-C again to stop sooner. If
a program with a running Qt event loop has opened several viewers, one Ctrl-C closes them all.

On Linux without a display, such as over SSH or in a notebook on a server, `launch` raises a `RuntimeError` too. It
also raises one when the display does not answer, such as one left over from a closed SSH connection.

An in-memory `stir.ProjData` is not shown from its own memory: the viewer copies the segments and slices that it shows
into its cache, up to the `cache_bytes` limit.

In a program that uses Qt without windows, create a `QApplication` instead of a `QCoreApplication` or `QGuiApplication`;
with those, `launch` raises a `RuntimeError`.

In a program with Qt windows of its own, `launch` changes neither their look nor pyqtgraph's settings.

**To make an in-memory object like one you already have, copy it** with `stir.ProjDataInMemory(proj_data)`. This copies the
counts too, and `fill` replaces them. An object made with
`stir.ProjDataInMemory(proj_data.get_exam_info(), proj_data.get_proj_data_info())` works only as long as `proj_data`
exists: once `proj_data` is deleted or goes out of scope, using the new object can crash Python, with or
without the viewer. Keeping only the result of `get_proj_data_info()` does not help. This was seen with STIR 6.5.

### numpy layout

Two `.npz` layouts are accepted, plus `.npy`:

* **STIR's own export.** `ProjData.as_array()` returns one array `(tof, sinograms, views, tangential)` in which the
  sinograms of all segments follow each other in STIR's order 0, 1, -1, 2, -2, ... Since that array alone does
  not say where one segment ends, save the number of axial positions per segment with it:

  ```python
  import numpy as np, stir
  pd = stir.ProjData.read_from_file("my_sinogram.hs")
  n = pd.get_num_segments()
  order = [0] + [s for k in range(1, n) for s in (k, -k)][: n - 1]     # 0, 1, -1, 2, -2, ...
  np.savez("my_sinogram.npz", as_array=pd.as_array(),
           axial_counts=[pd.get_num_axial_poss(s) for s in order])
  ```

  For a segment range that is not symmetric (e.g. -1..2) also save `segment_numbers=` with STIR's order
  (for -1..2: `[0, 1, -1, 2]`). A bare `np.save(..., pd.as_array())` `.npy` cannot be split into segments and
  is **not** in the layout below, so it would be shown wrongly: use the `.npz` form above.

  The TOF bins are numbered as in STIR, centred on 0: five bins are -2 to 2.

* **One array per segment**, named `segment_<n>` (`n` may be negative, e.g. `segment_-1`). Each array is
  `(views, axial, tangential)` for non-TOF data or `(tof, views, axial, tangential)` for TOF data. Segment
  numbers must be contiguous (e.g. -1, 0, 1). All segments must have the same number of views, tangential
  positions and TOF bins; the axial size may differ. The TOF bins are numbered from 0.
* `.npy`: a single array with the same shape rules and TOF bin numbers, shown as segment 0.

Values are shown as 32-bit floats, like STIR's own data. When that rounds a count above 16,777,216 (2^24), the
*Data set* panel says so. Data that holds complex numbers, dates, text,
Python objects or values beyond ±3.4e38 is refused.

Only the parts of a file that are shown are read, so `--cache-size` limits the memory for numpy files as it does for
STIR's. A rounded count or a value beyond ±3.4e38 is therefore reported once the slice with it is shown, not when the
file is opened. The checksums in an `.npz` file are not checked either, so a damaged one can open without an error. Keep the file
in place while it is open; if it is written to, the viewer asks you to open it again. Two kinds of file are
read whole when they are opened, whatever the `--cache-size`: archives made with `np.savez_compressed`, and arrays in
Fortran order.

```python
import numpy as np
np.savez("data.npz", segment_0=seg0, **{"segment_-1": seg_m1, "segment_1": seg_p1})
```

In a script, `ArraySource` also takes numpy masked arrays. It shows their masked bins as NaN, which leaves them out of
the levels and statistics, and the *Data set* panel says how many there are. A Sum, Mean or Max over the TOF bins is
NaN wherever one of them is masked.
`np.savez` drops a mask without saying so, so save `arr.astype(float).filled(np.nan)` instead of a masked `arr`.

## Using the window

How each slice is laid out on screen (which axis is up and which way it runs) is described in
[docs/ORIENTATION.md](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/docs/ORIENTATION.md).

The image takes most of the window. Hovering a button of the rail on the left (or tabbing to it) shows a
short summary; clicking it (or Enter/Space) opens its flyout, which stays open until you click it again,
click elsewhere or press Esc: *Data* (path box, Browse, Load, demo data, the files opened recently,
and whether STIR was found), *Info* (the data set's metadata and STIR's warnings about it), *Display* (colour map, reversed colours and log display)
and *Settings* (updates, show or hide the scanner view, the TOF profile and the line profile, animation speed, loop or
bounce at the end of an axis, the keyboard shortcuts). The slice toolbar under the image has the image
type tabs (Sinogram | Viewgram | Tangential) on the left and, on the right, one row for each axis the
image does not show: the segment, the fixed axis (axial position for a sinogram, view for a viewgram,
tangential position for a tangential slice) and, for TOF data, the TOF bin. Each row has ‹ › step
buttons, a value box, a slider with the lowest and highest value at its ends, and its own play button.
Click anywhere on the slider to go there, and keep the button down to drag on. Only one axis plays at a
time, so pressing another row's play switches to it. The TOF row also chooses a single bin or Sum / Mean / Max over all
bins; while the image shows one of these its play button is disabled, and its tooltip says why. A number typed in a value box
counts at Enter, which also gives the keys below back to the slice; one out of range goes to the nearest end of it.

*All settings...* in that flyout, *File > Settings...* or Ctrl+, opens the Settings window: whether to reopen the last data,
the image type a file opens with, *Clear recent files*, the theme, the colour map and its direction, the size of the cache
and *Restore defaults*. Every choice applies at once and is remembered; the viewer stays usable beside the window.

For TOF data there is also the switch *Collapse TOF* (key T) under the image type tabs. It shows the data as if it were
non-TOF: every image is the sum over all TOF bins, and the TOF row, the TOF profile and *per TOF bin* are hidden.
Switching it off goes back to the TOF bin, or the Sum / Mean / Max, shown before. The viewer remembers the choice for
the next file and the next session.

Under the image are the colour levels in one row: *Adaptive | Locked*, Min, Max and *Global range* (see below), and
the statistics of the slice. The chips at the top right name the slice; a saved picture has its name above the image.
Hovering shows a readout in a corner of the image (segment, view, axial and tangential position, TOF bin and value);
when the cursor comes close to it, it moves to another corner.
The plot column on the right has a fixed width, so what it shows never resizes the image (drag the edge between the
plots to share its height; what is to spare goes mostly to the scanner view). In a low window the wheel over a profile
plot scrolls the column. Ctrl and the wheel zoom a profile plot, a drag moves it and a drag with the right button zooms
it; a double-click on a plot or the *A* in its corner fits it again. In a narrow window, such as half a screen, the profiles fold into a
*Profiles* tab at the right edge, the scanner view stays beside the image, and the slice toolbar puts the image type
tabs above the sliders. Click the tab to pop the plots out over the window; they stay open and keep following the
cursor until you click the tab again or press Esc. The plots are:

* the **scanner view**: the scanner in 3D with the lines of response (LORs) of the current slice, the
  detectors they end on, and the LOR under the cursor. A sinogram is a disc, or two arcs joined by LORs for an
  oblique segment; a viewgram is a plane with its image on it; a tangential slice is the LORs that touch
  a cylinder. Drag to rotate, turn the wheel to zoom and double-click to reset (or, once it is clicked, the arrow
  keys, `+` / `-` and Home); *Axis* (along it), *Side* and *Face* (along the LORs of the current view) turn it to
  those angles. While a single TOF bin is shown, the part of the LOR it covers is thicker. It never changes the slice. Detectors are drawn as simplified blocks, and
  for axially compressed data every detector that adds to a bin is lit (with STIR 6.4 or newer; older versions do
  not say which rings were merged, so only those around the average line are). Arc-corrected bins outside the detector ring
  have no LOR, so nothing is drawn for them. It needs STIR data from a cylindrical scanner: other data shows a
  note instead, and the demo's scanner is invented;
* the **TOF profile** of the LOR under the cursor (TOF data only), with the current bin marked. While
  the image shows Sum, Mean or Max it is still shown, as context: "TOF bins at this LOR (the image
  shows their Sum: …)", with the collapsed value as a dashed reference line;
* the **line profile**, *Row | Column | Free*. Row and Column read the exact bins of the image row or
  column through the cursor (their tooltips say which axis, e.g. "Along tangential"; Row, along
  tangential, is the default); a dashed line on the image shows that row or column and follows the
  cursor, as long as the profiles are in view. Free reads along a line drawn on the image: drag the line or its end
  handles; the samples are interpolated and plotted against the distance in bins. The profile shows
  the image as displayed (one TOF bin, or Sum/Mean/Max); *per TOF bin* adds one faint curve per TOF bin
  along the same line.

A click on the image freezes both profiles at that LOR (marked with a cross) while you change slices or
image type; another click, or Esc, releases them. On another slice than the LOR's the TOF profile stays with the
LOR and the line profile follows the slice: its caption then names both slices, and the cross is only an outline. The viewer remembers the window size, the heights of the plots, the
theme, the recent files and the display, profile and animation settings for the next session.

Started without a file, the viewer opens the data that was open when it was closed, and goes back to the same slice, locked
colour levels, frozen profiles, free line and view of the scanner. If the data now has other dimensions, it opens at
its start position. *Reopen the last data* in the Settings window turns this off; the start page then has a *Reopen* button. It has one
too if the file is not there, or if the viewer closed while it was opening the file. The state is saved when the window
closes, as JSON in `viewer.ini`. A viewer opened with `launch()` neither saves nor reopens data, unless you pass
`reopen_last=True`.

Keys: Space plays or pauses the axis played last (TOF at first for TOF data, otherwise, and while TOF is collapsed, the fixed axis;
the toolbar says which), Left/Right step the fixed axis, PgUp/PgDn change segment, L lock/unlock the colour
levels, T collapses TOF or shows it again, F freezes or releases the profiles (at the cursor, or the centre of the image), Esc puts
the old number back while you type one, or else closes the open flyout, or else releases frozen profiles, or else puts
the popped-out plots away (*Settings* lists these keys). When a slider, spin box or
text field has the keyboard focus, these keys go to it instead (e.g. Right on the segment slider moves
the segment, L typed in the path box is just a letter). Space also presses a button or check box reached with
Tab, and Left/Right choose another option of a switch such as *Sinogram | Viewgram* reached with Tab.
Min/Max level accept any number, including scientific notation such as `2.5e-8`.

Colour levels (under the image, *Adaptive | Locked*):

| | **Adaptive** (default) | **Locked** |
|---|---|---|
| Min/Max and the colour bar | recomputed from every slice shown | stay exactly the same |
| Step view / axial / tangential / segment / TOF bin, play | follow the new slice | unchanged |
| Sinogram / viewgram / tangential, Bin / Sum / Mean / Max, *Collapse TOF* | follow the new slice | unchanged |
| Type Min or Max, drag the histogram | locks at the new values | stays locked at the new values |
| *Global range* | locks at the range of the whole data set (current TOF mode), once it is read; the button cancels until then | same, replaces the lock |
| log(1 + x) display | recomputed in the new scale | the same data values, mapped through log(1 + x) |
| Load another data set | adaptive | back to adaptive (old limits may mean nothing there) |
| A read or load fails | unchanged | stays locked at the same values |

Locking freezes what is on screen, including the colour bar's axis (locking by dragging the histogram does not
rescale it under the mouse; typed levels and *Global range* fit the axis to the new limits). While locked
the header shows a chip such as *Levels locked 0 – 3.86*. A slice where every bin is shown with the same value,
such as an empty one, has no range to lock, so the switch stays on *Adaptive* there: lock on a slice with counts, or
use *Global range*. Ctrl with the wheel or a drag zooms or moves the axis of the colour bar, and a double-click on it
fits the axis again.

## Architecture (MVVM)

```
stir module ─▶ stir_interface ─▶ model ◀─ viewmodel ◀─ view (PySide6 + pyqtgraph)
               gateway+adapter   pure     no Qt         thin binding
               (only layer       domain   observable
               that sees stir)   logic    props+commands
```

| Package | Knows about | Role |
|---|---|---|
| `model/` | numpy only | `ProjDataInfo`, `ScannerGeometry` (where each bin lies in the scanner, in mm), immutable `Selection`, `ProjDataset` (slices, TOF reduction, caches, stats), line profiles through a slice (`profiles.py`) |
| `sources/` | model | numpy `.npy/.npz` source, synthetic TOF demo, `make_source` |
| `stir_interface/` | model, `stir` | `StirGateway`/`StirProjDataHandle` protocols, `SwigStirGateway` (the only file importing `stir`), `StirProjDataSource` adapter |
| `system/` | the operating system | gives freed memory back (`memory.py`), checks that a display answers (`display.py`), writes files (`files.py`, with Qt's `QSaveFile`) and the log (`log.py`), and holds the pictures of the app's icon (`app_icon.py`) |
| `updater/` | stir_interface, Qt's network classes | `SelfUpdate` asks GitHub for the newest release and downloads its installer, or only the changed files (`parts.py`); `update_install.py` starts it |
| `viewmodel/` | model | `ViewerViewModel` (files, title, status, errors) owning a `ProjectionPaneViewModel` (`vm.pane`: everything about the data set on screen): observable properties + command methods, formatting, playback steps (`playback.py`), what the profile plots read (`profiles.py`), the 3D scanner view's camera and shapes (`camera.py`, `scanner_*.py`), the settings remembered between sessions; shared `ChoiceOptions` and `BindingRegistry`; no Qt |
| `view/` | viewmodel, Qt | `ViewerWindow` arranges the icon rail (`rail.py`), the self-contained `ProjectionDataPane` (`pane.py`: image, colour bar, readout, profile plots, and the 3D view in `scanner_view.py`) and the slice toolbar, built from reusable `components`; `theme` (colour scheme) and `readout` (the readout's corner) are Qt-free; knows nothing about sources or STIR |
| `app.py` | everything | composition root: wires loader, demo data, the STIR probe, view model, window and the `QSettings` file |

The guardlint rules in `lint/mvvm_rules.py` and `tests/test_architecture.py` enforce these import rules, and the rules
also keep each layer to its role: the view may not change view-model state, compute or read files, and the model writes
no text for the screen. The tests check in a clean interpreter that the
Qt-free layers never load PySide6, pyqtgraph, matplotlib or `stir`.

## Look and feel

The UI has two themes (`view/theme.py`), dark (the default) and light. Switch with the sun and moon at the
right of the top bar, View > Light theme or `--theme dark|light`; the viewer starts with the theme used last.

Depth comes from stacked surfaces: the window, with the top bar and the icon rail on it; one *sheet* with the
image; and, raised above the sheet, the profile cards and the slice toolbar. In both themes each surface is
lighter than the one behind it. `view/elevation.py` paints a soft shadow under the raised ones from a picture
that is blurred only once, so moving the mouse over the image never redraws a blur. Every colour comes from a `Palette` (text/background pairs are
tested for WCAG AA contrast, and a test fails if a widget file hard-codes a colour); `build_stylesheet`
turns the palette into the stylesheet of the window and the plots read the same palette.

Shared component logic lives in two places: Qt-free `viewmodel/options.py` (`ChoiceOptions`: one definition of
the labels/order of slice modes, TOF modes, level modes and colour maps) and `viewmodel/bindings.py`
(`BindingRegistry`: declarative property -> widget bindings, each run once per command), and Qt
`view/components.py` (`SegmentedControl` and `ChoiceCombo` share one `ChoiceControl` contract; `Card`,
`LabeledRow`, `Banner`, `EmptyState`, `AxisRowControl`). The labels above the image are in `view/chips.py`, the
numbers below it in `view/metric_grid.py`, and the box to type a number in `view/number_edit.py`. Errors appear in an inline,
dismissable banner instead of a modal dialog, and an empty state is shown until data is loaded.

## Tests

```sh
uv run pytest                         # or: pip install -e ".[test]" && pytest
```

| Directory | What it covers | Needs |
|---|---|---|
| `tests/model` | selection clamping, slicing, TOF reductions, caches, stats, geometry | numpy |
| `tests/sources` | array/demo sources, file loading, loader dispatch | numpy |
| `tests/stir_interface` | SWIG gateway against a fake `stir`, adapter, one contract run on every handle implementation | numpy |
| `tests/viewmodel` | every command, notification batching, levels, hover/profile, failure paths, seeded random-command invariants | numpy |
| `tests/system` | freeing memory, the display check, writing files and the log, the app's icon | Qt for some |
| `tests/updater` | the check for a new release, the download of the installer or of only the changed files, against a local server | Qt for some |
| `tests/view` | window binding with stubbed Qt (always runs) and with real PySide6 offscreen (if installed), with clicks, drags and keys simulated inside Qt | Qt optional |
| `tests/tooling` | the project itself: release checks and tag rules, changelog format, licence and SPDX headers, the CI helper scripts (`scripts/`) | numpy (Qt for the smoke test) |
| `tests/stir_interface/test_real_stir_integration.py` | real bindings on a non-TOF and two TOF files: contract, axis order vs STIR's own accessors, TOF bins and Sum, full stack | `stir`; a non-TOF `.hs` (`STIR_TEST_PROJDATA`); a TOF `.hs` (`STIR_TEST_PROJDATA_TOF`, else written by `scripts/make_tof_projdata.py`) |

## Differences from the old PyQt5/matplotlib tool

Kept: sinogram and viewgram modes (same axes, and the orientation is meant to be the same: see
[docs/ORIENTATION.md](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/docs/ORIENTATION.md), not yet compared by eye), segment/axial/view/TOF controls, file
browse + typed path + Load, `launch(...)` with a path, a `stir.ProjData` or no argument (`launch_GUI` alias),
`-f FILE` on the command line, max-level control (now numeric Min/Max level boxes plus a draggable histogram).

Changed on purpose: no matplotlib toolbar; the slice is always shown as a fixed image with axis ticks (no zoom/pan), File > Save image;
vmin is no longer fixed at 0 (adaptive per slice, or locked, e.g. at the global range); the initial slice is the central one;
the data summary is shown in the *Info* flyout instead of the console.

Dropped: the Qt style/palette selector; zoom/pan (the slice is always shown whole, as a fixed image).

Installation: this is a separate package (an installer, or from conda-forge once the recipe is
accepted). The old tool is still part of STIR as `stir.projdata_visualisation` and is unchanged.

## Known limitations

* Everything runs on the UI thread. The first sinogram or viewgram of a segment, TOF bin or Sum/Mean/Max is read on
  its own. Moving on to another one there reads the whole segment, for Sum/Mean/Max in every TOF bin, and so does
  every tangential slice; the slices after that come from memory. *Global range* reads the whole data set once
  (every segment and, for single bins, every TOF bin). On large TOF data this takes a while. A wait cursor is shown,
  except for *Global range*: it reads one segment and TOF bin at a time, so the window stays usable, and its button
  shows the progress and cancels.
* Memory: segments, Sum/Mean/Max results, single slices and the sinograms or viewgrams of hovered TOF profiles share one cache
  of about 1 GiB (*Settings* or `--cache-size`); beyond that the least recently used ones are dropped and read again when needed. The segment or slice on screen and the
  sinograms or viewgrams under the cursor (one per TOF bin) are always kept, even if they are larger. Sum/Mean/Max and *Global
  range* keep what they read only while there is room. Mean is worked out from Sum, so the two share one result. Peak memory is roughly the cache plus four to six segments'
  worth of working arrays while whole segments are read (measured with STIR 6.5.0 on Linux, on a file with 27 TOF
  bins; `python scripts/measure_memory.py my_sinogram.hs` measures your file). A single sinogram or viewgram usually needs less than
  one segment, in every reduction. Hovering reads single sinograms or viewgrams, not whole segments.
* Needs PySide6 >= 6.6 and pyqtgraph >= 0.13.7. CI does not test those oldest versions: it uses the ones in `uv.lock` on
  Linux, macOS and Windows (Python 3.11 to 3.15), and those from conda-forge with real STIR (Python 3.11 to 3.14).
* PySide6 6.12.0 on Linux gives back references to `None`, `True` and `False` that it never took (about 64 per
  repaint of the colour bar, measured on Python 3.11; 6.8.3 to 6.11.3, and 6.12.0 on macOS and Windows, are fine).
  From Python 3.12 those objects are immortal and nothing happens, but on Python 3.11 the viewer aborted after a few
  seconds of playback ("deallocating None" / "deallocating True or False", exit status 134). Two defences:
  `pyproject.toml` does not let pip install PySide6 6.12 with Python < 3.12 (pip picks 6.11.x), and on CPython
  < 3.12 the viewer raises the reference count of those three objects by 2**40 at start-up
  (`_refcount_guard.py`, the same guard the test suite uses), which covers conda environments and any later PySide6
  with the same bug. Python 3.12 or newer avoids the question entirely; the packaged app uses 3.12.
* Some STIR files are refused, because STIR would show them wrongly or crash:
  * data that a Siemens scanner compressed (`%compression := on` in the header): STIR cannot uncompress it;
  * TOF data with more than 2,147,483,647 values in each TOF bin, such as from a Quadra at full resolution, with
    STIR 6.6 or older ([UCL/STIR issue 1838](https://github.com/UCL/STIR/issues/1838));
  * GE raw data (RDF9) with TOF bins. STIR 6.5 opens it without its TOF bins; development versions after 6.5 keep them,
    and the viewer refuses it.
