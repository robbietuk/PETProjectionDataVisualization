# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions are dates:
`YEAR.MONTH.N`, where `N` counts the releases of that month from 0. Incompatible changes are marked **Breaking:**.

Every pull request adds its changes under **Unreleased**. The release pull request moves them under the next
version, and merging it publishes that version (see [CONTRIBUTING.md](CONTRIBUTING.md#releasing)).

## [Unreleased]

The picture and the scanner view are larger, TOF data can be shown as non-TOF, and the viewer opens where you left off.
From this version on, the installed app can update itself. If you have 2026.12.0, download the installer for your system
from [GitHub Releases](https://github.com/robbietuk/PETProjectionDataVisualization/releases) once more and run it over the
old version.

### Added

- **An icon of its own.** The app shows a viewgram standing in a ring of detectors, in place of a generic Python icon:
  on its window, the taskbar and the Dock, the program file, the menu entries and the Windows installer (#530).
- **A Settings window**, from *Settings > All settings...*, *File > Settings...* or Ctrl+, (#561). New in it: the size of
  the cache, which also takes effect for the open file, the image type a file opens with, reversed colours, *Clear recent
  files* and *Restore defaults*. The theme, the colour map and *Reopen the last data* are there too. `--cache-size` and
  `launch(cache_bytes=...)` still win for the start they are given to; without them the size chosen here is used.
- **Collapse TOF.** A switch under the image type tabs (key `T`) shows TOF data as if it were non-TOF: the sum over all
  TOF bins, without the TOF row, the TOF profile and the curves per TOF bin. Switching it off goes back to the TOF bin
  or reduction shown before. The choice is remembered for the next file and session (#493).
- **Reopen where you left off.** The viewer starts with the file that was open when you closed it, at the same slice, with
  the same locked colour levels, frozen profiles, free line and view of the scanner (#522). A file on the command line
  wins, and *Reopen the last data* in the Settings window turns it off. If the viewer closed while it was opening the
  file, or the file is not there, the start page says so and offers *Reopen*. `launch()` does none of this.
- The sliders show the lowest and highest value of their axis at their ends.
- **Updates from inside the app.** When a newer version is out, the installed app shows a download icon in the top bar.
  It downloads the new version in the background and asks before it installs it. It asks GitHub at every start; *Settings*
  can switch that off. If the update fails on Windows or Linux, the old version opens again.
- **Small updates** on Windows and Linux. An update downloads only the files that have changed: about 6 MB when that is
  the viewer alone, and any library, such as Qt or numpy, only when it is a new one. A new STIR brings the whole
  installer. The panel says how much it will be before the download starts.

### Changed

- The picture is larger, and the scanner view and both profiles fit beside it in the first window size. The colour
  levels are in one row under the picture, the statistics on one line where there is room, and the name of the slice is
  only in the chips at the top right and on saved pictures.
- The scanner view is larger. In a narrow window it now stays beside the picture, and only the TOF profile and the
  line profile fold into the *Profiles* tab, which leaves the picture less width there. In a wide one it gets most of
  the height to spare; heights dragged in an earlier version start afresh. Its buttons are called *Axis*, *Side* and
  *Face*.
- The line across the image that shows where the line profile reads is hidden while the profiles are folded away.
- The mouse wheel over a profile plot or the colour bar no longer zooms it. It scrolls the plots; hold Ctrl to zoom.
  Moving the axis of the colour bar with a drag beside its handles needs Ctrl too.
- The installed app stays with STIR 6.5 until a later version of the viewer says otherwise. Until now each release took
  the newest STIR.
- **Windows installer.** An installation that is interrupted, or that finds a full disk, leaves the old version as it was.
- A click on a slider moves it to the mouse, in one step, and you can drag on from there. It moved ten bins towards
  the mouse instead.
- **Faster steps through the slices.** The window shows another slice sooner when you drag a slider, hold a key,
  scroll or play: measured without file reading, in 17 ms instead of 36 ms for a clinical non-TOF size (2.2x) and in
  18 ms instead of 30 ms for TOF data (1.7x). What was tried, and what each change gained, is in
  [docs/UPDATE_SPEED.md](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/docs/UPDATE_SPEED.md);
  `scripts/measure_update_time.py` measures it. Two things look very slightly different: the lit detectors in the 3D
  scanner view, and sharp peaks of the profile curves.
  A second round made a step another 6 to 7 % faster (10 to 12 % in CPU time), with nothing that looks different.
- **The profile plots are drawn by the viewer itself**, not by pyqtgraph, which makes a step with the mouse on the
  image 1.2 to 1.4 times faster again (about 14 ms instead of 19 ms). They look almost the same. The TOF axis has
  its ticks at the bins and none between them, and small counts are written as they are (0.5, not 500 with "x0.001" beside the axis). Ctrl
  and the wheel, a drag, a double click and the "A" button work as before, and a double click now fits the line
  profile too. A drag with the right mouse button zooms, as before.
- **The colour bar is drawn by the viewer itself**, not by pyqtgraph, which makes every step another 1.15 to 1.2
  times faster (about 11 ms instead of 13 ms). It looks almost the same and takes the mouse as before: drag a level
  or the range between the two, Ctrl with the wheel or a drag for its axis, a double click to fit it. The level
  under the mouse gets wider instead of red, and the colours of the image can differ by one step of 255. Ctrl and
  a drag with the right mouse button zoom its axis, as before.
- **Breaking:** for Python code that reads or replaces `info.extra` of a source, or calls `metadata()` of the
  viewer's own STIR data: `extra` now holds only what the caller passed as `extra`.
  What the viewer finds out itself is in fields of `info`: `scanner`, `timing_resolution`, `tof_mash_factor`
  (with `tof_mash_factor_known`), `data_format`, `masked_bins` and `found.rounded_counts`. The viewer shows the same
  text as before.

### Fixed

- Scrolling the plots in a low window squashed the plot that came under the mouse, and it stayed squashed.
- The line that marks the profile on the image no longer stays behind when the mouse moves to another row or column.
  The free line and the mark of a frozen LOR could leave traces in the same way.
- After Enter in a number box the arrow keys and Space did nothing on the slice.
- A slice number above the last one, such as 99, lost a digit or was ignored. It now goes to the last one.
- Space did nothing while TOF was shown as Sum, Mean or Max. It now plays the fixed axis.
- With frozen profiles on another slice, the caption of the line profile names both slices and the cross is an outline.
- Tooltips no longer cover the summaries of the rail on the left, and long ones have several lines.
- On Windows, a header that is followed by its binary data in the same file is no longer refused because of bytes in the
  data that look like an environment variable (`${...}`).
- A header that names a pipe or a device, such as `/dev/zero`, as its data file is refused with a message. It could freeze
  the window, or open as if it were data.
- Ctrl-C now closes all viewers that a running Qt program has opened with `launch()`, such as two files side by side,
  and ends each of those calls with a `KeyboardInterrupt`. It closed only the first one, and none of the calls returned.
- `launch()` in a program that has a `QCoreApplication` or `QGuiApplication` ended Python. It now raises a `RuntimeError`
  that says to create a `QApplication` instead.
- The message that a slice or the global range could not be read goes away, from the banner and the status line, once
  the same thing works again.
- *Save image* starts in the folder of the data file, and after that in the folder where the last image was saved, not
  always in the folder that the viewer was started from.
- In a narrow window, the picture no longer jumps up and down from slice to slice: the numbers under it stay in one row
  or in two, whatever their size.
- The Data panel shows the whole STIR path when it is opened, instead of cutting off its last lines.
- The hint text in the path boxes is easier to read, in the dark and in the light look.
- A colour level that is not a number, such as `12abc`, is no longer dropped without a word: the status line says what to
  type.
- Esc while you type a number puts the old number back and does nothing else. It used to release the frozen profiles, and
  the half-typed number was used at the next click.
- Holding Space, L, F or Esc acts once. It used to switch back and forth until the key was released.
- 3D scanner view: a narrow bright or dark line of a viewgram no longer comes and goes while the scanner turns. When
  the viewgram is drawn small, neighbouring bins are averaged instead of left out, so such a line is always there but
  paler than in the image itself.
- 3D scanner view: the "y" of the small axes in the corner is no longer cut off at the bottom.
- Linux: after an installation as root with a strict umask (077), every user can start the viewer, not only root.
  If the folder it is installed in is closed to other users, the installer says so.
- Windows: the installer no longer deletes `etc` and `_internal` of another program when `/D=` names that program's
  folder. It now stops there and changes nothing.
- *Recent files* shows the folder too for files with the same name, such as `patient_01/scan.hs` and `patient_02/scan.hs`.
  Their buttons were the same.

## [2026.12.0] - 2026-12-29

The first release: a desktop viewer for [STIR](https://github.com/UCL/STIR) projection data, for Windows, macOS and
Linux. It started as a rewrite of STIR's `examples/python/projdata_visualisation`, which is still part of STIR.

### Added

**Looking at data**

- **Three slice types.** Sinogram, viewgram and tangential slices of every segment, with bin numbers on the axes. Each
  axis that the image does not show has a slider, a number box, step buttons and a play button.
- **Time of flight.** Step or play through the TOF bins, or show their Sum, Mean or Max.
- **Values and profiles.** The value and bin under the cursor, the TOF profile of its line of response, and a line
  profile along a row, a column or any line you draw, also with one curve per TOF bin. A click freezes the profiles
  while you change slices.
- **3D scanner view.** The lines of response of the slice on screen, the detectors they end on and the line under the
  cursor, for STIR data from a cylindrical scanner.
- **Colour levels.** *Adaptive* levels follow each slice. *Locked* levels stay the same while you step, play or change
  the slice type. *Global range* locks them to the range of the whole data set; it can be cancelled while it reads.
  You can also type levels or drag the histogram, choose a colour map, and show the image as `log(1 + x)`.
- **The window.** A light and a dark theme, and a layout that also fits half a screen. The viewer remembers the window,
  the theme, the display settings and the recent files. *File > Save image* saves the picture.
- **Keyboard.** Keys for playing, stepping, changing segment, locking the levels and freezing the profiles, listed in
  *Settings*. The controls can be reached with Tab and have names for screen readers.

**Opening data**

- **STIR files.** `.hs` headers and the other projection data that STIR opens. Only what is shown is read, a slice or a
  segment at a time.
- **numpy files.** `.npy` and `.npz` files, without STIR, including arrays exported with STIR's `ProjData.as_array()`.
- **Demo data.** An invented TOF data set that needs no files and no STIR (`--demo`).
- **Memory limit.** `--cache-size` limits the memory for data that is kept to be shown again, 1 GiB unless you choose
  otherwise.
- **Checks for wrong data.** A file that would be shown wrongly is refused or opens with a warning, such as a header
  that does not match its data file. The viewer says when a slice has NaN or infinite values, when large counts are
  rounded, when a file has several data sets, and when a file changed while it was open. STIR's own warnings are in the
  *Info* panel, and details are in a log file, `viewer.log`.
- **Files from others.** STIR is loaded only from the folder where it is installed. On Windows, the viewer connects only
  to file servers that you chose: a STIR header that names a file on another computer is refused, unless the header is on
  that computer too, and so is GE raw data that refers to other files.

**Installing and starting**

- **Installers** for Windows, macOS (Apple silicon and Intel) and Linux, with Python, Qt and STIR included. They need no
  administrator rights. They are not signed, so Windows and macOS warn when you open them; the
  [installation guide](https://github.com/robbietuk/PETProjectionDataVisualization/blob/main/docs/INSTALL.md) says what
  to do.
- **Python package** for Python 3.11 to 3.15, with type hints. It is not on PyPI; the installation guide says how to
  install it.
- **Command line.** `pet-projection-data-visualization FILE`, with options for the theme, the memory limit and the
  folder of STIR. `-f FILE` works as in the old tool.
- **From Python.** `launch()` takes a file name, a `stir.ProjData` object or a source of your own, such as an
  `ArraySource` with numpy arrays. It returns when the window is closed, and leaves the look of a Qt program that calls
  it alone. `launch_GUI`, the name in the old tool, works too.
- **STIR setup window.** When STIR is missing, a window asks for its folder, tests it and remembers it. A STIR that
  stops the viewer while it loads does not do so at every start.

**Known limits**

- Data compressed by a Siemens scanner is refused, because STIR cannot uncompress it.
- TOF data with more than 2,147,483,647 values in a TOF bin, such as from a Quadra at full resolution, is refused. STIR
  6.5 and older read it wrongly ([UCL/STIR issue 1838](https://github.com/UCL/STIR/issues/1838)).
- GE raw data (RDF9) opens without its TOF bins with STIR 6.5. With development versions of STIR after 6.5 it is refused
  if it has TOF bins (#292).
- The installed Windows app cannot show STIR's own warnings about a file.

[Unreleased]: https://github.com/robbietuk/PETProjectionDataVisualization/compare/v2026.12.0...main
[2026.12.0]: https://github.com/robbietuk/PETProjectionDataVisualization/releases/tag/v2026.12.0
