# Changelog

All notable changes to this project are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions are dates:
`YEAR.MONTH.N`, where `N` counts the releases of that month from 0. Incompatible changes are marked **Breaking:**.

Every pull request adds its changes under **Unreleased**. The release pull request moves them under the next
version, and merging it publishes that version (see [CONTRIBUTING.md](CONTRIBUTING.md#releasing)). Until the
first release, everything under Unreleased below is the work since the viewer was split out of STIR's `examples/python/projdata_viewer`.

## [Unreleased]

### Added

- **Narrow windows.** The window can now be about 770 px wide with TOF data, so it fits half of a 1920 px
  screen. When there is no room for them, the profile plots fold into a *Profiles* tab at the right edge, which
  pops them out over the window, and the image type tabs move above the sliders.
- **Light and dark switch.** A sun and moon switch at the right of the top bar changes between the two themes,
  with or without data loaded. It replaces the theme choice in the *Display* flyout; *View > Light theme* and
  `--theme` still work.
- **Viewer.** A PySide6 + pyqtgraph viewer for STIR projection data with three slice modes:
  sinogram, viewgram and tangential. The image is fixed, with no zoom or pan, and shows bin-number
  axes on the left and bottom.
- **Time of flight.** Show a single TOF bin, play the bins back, or reduce them with Sum, Mean or
  Max. Hovering shows the value and the bin indices, plus the counts-versus-TOF-bin profile of the
  line of response under the cursor.
- **Inputs.** STIR projection data (`.hs` and anything `stir.ProjData.read_from_file` opens), read
  lazily one segment and one TOF bin at a time. Also numpy `.npy`/`.npz` files, including STIR's
  own `ProjData.as_array()` export saved with `axial_counts`, and a synthetic TOF demo (`--demo`).
- **Levels.** Adaptive (per slice) or locked; a lock can be set at the global range over all
  segments and TOF bins. The Min/Max boxes accept any magnitude, including values like `2.5e-8`. There is a draggable
  histogram and a log display switch.
- **Interface.** A dark theme and a light theme whose text/background pairs are checked against
  WCAG AA contrast. Errors appear in an inline banner, there is an empty state, File > Save image,
  and a typed or pasted path box that strips quotes and expands `~`.
- **Lockable colour levels.** An *Adaptive | Locked* switch beside the colour bar (key `L`). Locked
  keeps Min/Max and the colour bar exactly constant while changing view, axial or tangential
  position, segment, TOF bin, TOF reduction or slice mode, and during playback. The log display shows the same limits
  as `log(1 + x)`.
  Typing a level or dragging the histogram keeps the lock at the new values, *Global range*
  locks at the whole data set's range, and a "Levels locked lo – hi" chip shows the state. Locking from
  the screen (toggle, `L`, a drag in the histogram) keeps the colour bar's axis where it is; typed levels
  and the global range fit it to the new limits. Loading another data set starts adaptive again; a failed
  read or load keeps the lock.
- **Keyboard.** Space plays or pauses, Left/Right step the active index and PgUp/PgDn change the
  segment. When a slider, spin box or text field has focus, the key goes to that widget instead.
  Space presses a button or check box reached with Tab; clicking one with the mouse leaves Space to play.
  Left/Right choose another option of a switch, such as Row | Column | Free, reached with Tab.
- **Log display.** A `log(1 + x)` label above the image says when the colours and levels are not counts.
- **Finding STIR.** `--stir-path`, then `STIR_PYTHON_PATH`, then the path saved in the STIR setup window, then a
  plain `import stir`. If the STIR in `STIR_PYTHON_PATH` or the saved path does not load, the next one is used.
- **Command line.** The `pet-projection-data-visualization` command and
  `python -m pet_projection_data_visualization`, with `--version`, `--demo`, `--theme`,
  `--stir-path` and the old tool's `-f FILE`.
- **Python API.** `launch(path | stir.ProjData | source)`, with `launch_GUI` kept as an alias.
- **Cache budget.** `--cache-size MIB` (default 1024) and `launch(..., cache_bytes=...)` set one memory
  budget shared by the cached segments, Sum/Mean/Max results and hovered sinograms, with least recently
  used eviction. `scripts/measure_memory.py` measures peak memory on synthetic TOF data of realistic size.
- **Versioning.** Versions are dates, `YEAR.MONTH.N`, taken from the git tag through hatch-vcs: `v2026.12.0`
  builds as `2026.12.0`, and commits after a tag build as `2026.12.1.devN+g<hash>`.
- **Continuous integration** on GitHub Actions, modelled on STIR's own CI and run only on standard
  free runners:
  - pre-commit, with STIR's generic hooks plus ruff and a strict Pyrefly type check
  - pytest with offscreen Qt on Ubuntu, macOS and Windows, Python 3.11 to 3.15
  - a real-STIR job with conda-forge `stir` and STIR's own test data
  - building the wheel and sdist and installing each into a clean environment on all three
    operating systems
  - releases by merging one pull request that is kept up to date automatically: a GitHub Release with the
    installers, whose notes come from this file
- **Installers.** One file each for Windows, macOS (Apple silicon and Intel) and Linux, with Python, Qt and
  STIR included. They need no administrator rights and can be uninstalled.
- **Tests** across the model, sources, STIR interface, view model and view, using
  stubbed and real Qt. They include architecture rules that keep the model and view model free of
  Qt and STIR, and checks that every source file carries the SPDX licence line.
- **Static typing.** The package, the CI scripts and the app build scripts are fully annotated and pass a strict
  [Pyrefly](https://pyrefly.org) type check (`preset = "strict"` plus no explicit or inferred `Any`, apart from
  one alias for the untyped SWIG `stir` module), run as a pre-commit hook. The package ships a `py.typed`
  marker, so its types are visible to users' type checkers.
- **Python 3.14 and 3.15.** Support for Python 3.14 and 3.15, tested in CI on Linux, macOS and Windows.
- **Licence.** `LICENSE` (Apache-2.0) and `NOTICE`, shipped in the sdist and the wheel.
- **Icon rail peeks and flyout content (#36, phase 2).** Hovering or focusing a rail icon shows a
  short summary beside it: the file path and format, the scanner, dimensions and TOF yes/no, the
  display settings, or the profile and animation settings. A flyout opened with a click stays open
  until you click elsewhere in the window or press Esc. Enter or Space on a focused icon opens it
  and moves the focus into it, and Esc gives the focus back. The *Data* flyout lists the
  recent files and shows whether STIR was found and where. *Settings* can hide the TOF profile plot and
  lists the keyboard shortcuts.
- **Slice toolbar with per-axis play (#36, phase 3).** The toolbar under the image has image type
  tabs (Sinogram | Viewgram | Tangential) and one compact row for each axis the image does not show:
  the segment, the fixed axis of the image type and, for TOF data, the TOF bin, each with ‹ › step
  buttons, a value box, a slider and its own play button. Any of these axes can be animated, not only
  TOF; one plays at a time, and pressing another row's play switches to it. Space plays or pauses the
  axis played last, and the toolbar says which. The TOF row holds Bin | Sum | Mean | Max; its play
  button is disabled while TOF is collapsed, with a tooltip saying why. *Settings* chooses whether
  playback loops round or bounces back at the end of an axis.
- **Profiles (#36, phase 5).** A *line profile* plot under the TOF profile, with a *Row | Column |
  Free* toggle. Row and Column read the exact bins of the image row or column through the cursor,
  named for the image type ("along tangential" on a sinogram or viewgram, the default), and a dashed
  line on the image shows that row or column, following the cursor; Free reads
  along a line you drag on the image (with handles to move its ends), interpolated, against the
  distance in bins. It shows the image as displayed (a single TOF bin, or Sum/Mean/Max), and *per
  TOF bin* adds one faint curve per TOF bin along the same line. While TOF is collapsed, the TOF
  profile is still shown, labelled as context ("TOF bins at this LOR (the image shows their Sum: …)"),
  with the collapsed value as a dashed reference line. A click on the image freezes both profiles at
  that LOR, marked on the image, while you change slices; another click or Esc releases them (key
  `F` freezes and releases from the keyboard).
- **Remembered settings (#36, phase 6).** The viewer remembers, from one session to the next, the
  window size, the heights of the profile plots, the theme, the recent files, and the colour map, log display, profile plots
  shown, line profile mode, per-TOF-bin overlay, animation speed and loop or bounce. They are kept in
  an INI file in the user's configuration folder (e.g.
  `~/.config/PETProjectionDataVisualization/viewer.ini` on Linux) and saved when the window closes.
  *Settings* can also hide the line profile; with no plot shown, the image takes the room.
- **3D scanner view (#54).** A card at the top of the plot column shows the scanner in 3D, with the lines
  of response of the current sinogram, viewgram or tangential slice, the detectors they end on, and the
  line under the cursor (or the frozen one). A viewgram is drawn with its image. Drag, the wheel and
  double-click, or the arrow keys, `+` / `-` and Home, rotate, zoom and reset it; it never changes the
  slice. It needs STIR data from a cylindrical scanner; other data shows a note, and the demo has an invented scanner.
  *Settings* hides it, and the choice is remembered. The saved heights of the plots start afresh once.
  Buttons turn it *Along axis*, to the *Side*, or to *Face view* (along the lines of the current view), and while
  a single TOF bin is shown, the part of the line it covers is drawn thicker.
- **STIR setup window.** Opening a `.hs` file when `stir` cannot be imported opens a window that
  says what is missing. It has a path box with Browse, a short how-to for conda and source builds,
  a **Test** button that tries the import and reports a Python-version mismatch, and **Save and open**. Saving
  stores the path in a per-user config file (`config.json` in the platform's config folder), which is
  read at every start. If STIR needs its library path on Linux or macOS, the viewer restarts with it.
  On Windows, STIR's `bin` and `lib` folders are registered for DLL loading.
  A path may be the STIR install prefix, its `python` folder or a conda environment.

### Security

- The viewer loads STIR and its libraries from the folder where STIR is installed, whatever folder you start it in, and
  so does the test in the STIR setup window. If you set `LD_LIBRARY_PATH` or `DYLD_LIBRARY_PATH` for STIR yourself, use
  absolute paths in it.
- On Windows, the viewer connects only to file servers that you chose. A STIR header that names a file on another
  computer is refused with a message, unless the header is on that computer too. Data next to its header in a network
  folder, or on a drive with a letter, opens as before. A path that STIR takes for another file there, because of a
  comma or letters such as "ä" in it, is refused with a message that says so.
- A STIR header without an end in its first 4 MiB is refused, because it cannot be checked. On Windows, so is one with
  a zero byte in it.
- On Windows, GE raw data (RDF9) that refers to other files is refused with a message, because those may be on a file
  server that you did not choose. GE raw data is normally complete in one file, and that opens as before.

### Fixed

- The value under the mouse, the profiles and the profile line no longer stay on a bin beside the one under the mouse after a
  step or a resize that moved the picture (#438), or when the mouse comes to rest (#439).
- The heading and the window title of a STIR file show the file name. They showed the whole path, and a long one lost
  the file name at its end, so files in one folder looked the same. The path is in the heading's tooltip and in the
  *Data set* panel (#440).
- A saved STIR whose libraries no longer fit the viewer does not stop the viewer at every start. After one start that ends without
  a window, the next one opens without those libraries and says what is wrong. The viewer also no longer restarts for a
  saved folder that STIR has left (#131).
- Reading STIR data no longer takes seconds per segment, with a frozen window, while other programs keep the processor
  busy. This was seen on Linux with STIR 6.5: each read now uses one of STIR's threads instead of all (#437).
- A STIR that closes the viewer while it is loading no longer does so every time. The next STIR file you open tests that
  STIR in a separate process first; if that fails, the viewer stays open and says why. After two closes in a row the
  viewer no longer loads that STIR until you save its folder again (#389).
- With two viewers open, the one closed last no longer overwrites the other's recent files, theme and display
  choices: the files of both are remembered, and each choice changed in either (#325).
- The number boxes for the segment, axial position, view, tangential position and TOF bin show their number
  again with PySide6 6.11.3 and 6.12.0, where they were empty (#214).
- The profile line and the mark of the frozen profiles have an outline, so they show on every part of a colour map.
  They faded on about a quarter to a third of each (#321).
- The first window fits a small laptop screen. Its slice toolbar could be below the edge (#317).
- The *Data* flyout has no empty space around its title any more when the text about STIR takes several lines (#369).
- An array with an axis of length 0 is refused with a message that names the axis (#171).
- `launch` with an object that it cannot show, such as a numpy array, says what it accepts, instead of naming a
  missing STIR method or asking for STIR (#172).
- After `launch` returns, a program that calls `processEvents()` can open its own dialogs again; the next one used to
  close at once (#394).
- A possible crash is avoided, seen in the tests on Python 3.15: when Python deleted other windows of the same program
  while a flyout was open or an arrow key was used (#361).
- The *Data set* panel says when counts above 16,777,216 (2^24) in a numpy file or array are rounded because the
  viewer shows 32-bit values; they used to be rounded without a word (#170).
- GE raw data (RDF9) opens again with STIR 6.5, which reads it without TOF. STIR's development version after 6.5
  keeps the TOF bins but crashes when it reads them, so such data is refused there with a message (#292).
- `launch` raises an error when PySide6 was first imported in another thread. With PySide6 6.12, it crashed Python (#272).
- A STIR header that ends in a backslash is refused with a message. STIR never finished reading it, and used up all
  memory (#279).
- Long labels above the image are shortened in a narrow window, with the whole text in a tooltip. They made the window
  wider for good (#275).
- A long file name in an error message goes on to the next line, instead of making the window wider for good (#312).
- TOF data whose TOF bins were all added into one is no longer called non-TOF in the *Data set* panel. STIR writes such
  data to a file as non-TOF data, so this is for `stir.ProjData` objects and files of other programs (#21).
- `launch` and the command line open a path in quotes and one that starts with `~`, and an empty path opens the viewer
  without data. A folder is refused as a folder, instead of asking for STIR (#41).
- `launch` returns when its window is closed while it is still loading or being shown, instead of never (#221).
- The error message about a TOF profile goes away once a profile can be read again (#226).
- The tooltip of a shortened title above the picture names the file on screen, not the one before it (#318).
- A file name that contains a tag, such as `scan<b>1</b>.hs`, is shown as it is in messages, summaries and
  tooltips, instead of as formatted text (#319).
- After a recent file is opened with the keyboard, Space plays the slices, instead of changing the theme. Space on
  the colour map list opens it, instead of starting to play (#315).
- Screen readers get a name for the path boxes, the metadata, the colour map list and the STIR folder box (#322).
- The *Profiles* tab, the metadata text and a flyout that scrolls show when they have the keyboard focus. Tab skips
  the image and the profile plots, where no key does anything (#363).
  Tab and Shift+Tab scroll to the control they reach.
- Tab and Shift+Tab skip the controls hidden under an open flyout or under the profile plots popped out in a narrow
  window, where Space could press a button out of sight (#416).
- Enter in the path box of the STIR setup window saves the folder, instead of opening *Browse...* (#365). Enter in
  the path box of the message about a file closes the message, instead of opening the log.

These came out of two independent code reviews, before the split from STIR:

- A failed load or slice read leaves the previous data, selection and widgets exactly as they were.
- The TOF profile under a resting cursor updates whenever the slice changes.
- Whole-number counts up to 16,777,216 (2^24) are shown with every digit in the cursor readout, the slice
  information and the profile titles; they used to be rounded to 6 digits, so neighbouring pixels could show
  the same number. The tiles under the image stay short.
- `ArraySource` shows the masked bins of a numpy masked array as NaN, and the *Data set* panel says how many there
  are. The mask used to be dropped without a word, so the hidden values set the levels, statistics and Sum (#307).
- numpy data that cannot be shown as it is gets refused with a message that says why: complex numbers (they lost
  their imaginary part), dates, text, Python objects, and values beyond ±3.4e38 (they became infinite) (#169).
- A `.npy` or `.npz` file that is damaged, or something else under that name, is called that. The message said that it
  holds "pickled data" and how to load it unsafely (#334).
- Changing a numpy array after passing it to `ArraySource` no longer changes the picture, which then disagreed with its
  statistics and levels. The array is copied; `copy=False` saves that memory (#191).
- The global level range covers every TOF bin, so levels locked to it do not change during playback.
- The `(segment, tof)` overload of `get_segment_by_view` is used, which every `ProjData` subclass
  has.
- The saved STIR folder is read when an editor added a UTF-8 byte order mark to `config.json`; the file used
  to be ignored, and the next save lost its other settings. If `config.json` is a link, saving
  writes to the file it points to instead of replacing the link (#186).
- A STIR header that names no data file, or a folder, is refused with a message that says so. On Linux it opened, and
  every slice failed with "error reading data" (#308).
- A STIR file whose folder and data file name are 1,000 bytes or longer together is refused with a message that says so.
  STIR cannot handle such a path, and it ended the viewer (#129).
- When the STIR from `STIR_PYTHON_PATH` or the saved setting does not load and another one is used, a pop-up says so.
  It also does when `launch(stir_path=...)` cannot replace the STIR that Python has already loaded. The *Data set*
  panel names the version and folder of the STIR that read the file. Only the console told before (#134).
- Two viewers that save the STIR folder at the same moment no longer share one temporary file, which could make a
  save fail or damage `config.json` (#184).
- An `.npz` file that has the same segment twice, such as `segment_1` and `segment_01` or a repeated number in
  `segment_numbers`, is refused with a message that names the segment. One of the two used to be dropped (#168).
- The TOF bins of a STIR export (an `.npz` file with `as_array`) have the same numbers as in STIR, such as -2 to 2
  for five bins. They were numbered from 0 (#167).
- STIR's own warnings about a file, which went to the console only, are listed in the *Info* panel and in the log,
  and the status bar says that there are some. When STIR cannot open a file, the message gives those reasons instead of
  "Unsupported file format". A data file that is missing or cannot be read is named in the pop-up. The Windows app
  has no console output to read STIR's warnings from, so there they are still not shown (#107).
- A STIR header that lacks a `!matrix size` line, or has it after the ring differences, is refused with a message that
  names the line. STIR crashed on such a header, which ended the viewer and any Python session that used it (#106).
- Hovering reads single sinograms or viewgrams instead of whole segments, and the caches are limited to 1 GiB
  unless `--cache-size` says otherwise.
- Memory on large TOF data: the raw and the Sum/Mean/Max caches each had their own 1 GiB, and the
  hovered sinograms none. Sum/Mean/Max and *Global range* pushed every TOF bin they read through
  the cache, evicting the segment on screen; now they keep bins and results only while there is room.
  On 33-bin synthetic data the peak went from about 2.4 GiB to 1.3 GiB.
- When STIR cannot open a file because its name or folder has a comma, the message says so. It used to name a
  file that nobody asked for, because STIR cuts the path at the first comma (#174).
- The viewer starts for a user without a home folder, as in some containers. Without `PET_PDV_CONFIG_DIR` (or
  `XDG_CONFIG_HOME`), it then runs without a log file and without saved settings (#183).
- When another Python module called `stir` is already imported, opening a STIR file says that it is not the STIR
  library and which folder it came from. The message used to be "module 'stir' has no attribute 'ProjData'" (#187).
- When there is not enough memory to read a segment from a STIR file, the viewer shows an error in almost all cases.
  Python used to crash if there was memory for STIR's copy of the segment but not for the viewer's (#128).
- `python -m pet_projection_data_visualization` no longer runs a `stir.py` that lies in the current folder, such as
  beside downloaded data. The `pet-projection-data-visualization` command never did (#182).
- A colour level that is being typed is no longer overwritten during playback, which could lock a wrong value. The same
  goes for the number boxes of the axes, where a typed `-` disappeared (#293). A number that changes in a box with the
  cursor is selected, so typing replaces it (#364).
- A number typed into the box of an axis, or into *Speed*, counts at Enter or when the focus leaves the box. Typing 12
  used to load slice 1 and then slice 12 (#299).
- *File > Save image* says where it saved the picture, and shows an error when it could not, such as in a folder
  that may not be written to. It used to say nothing in both cases. A name without a picture ending gets `.png` (#294).
- *File > Save image* during playback saves the slice that was on screen when it was chosen, not a later one (#310).
- A right-click on the colour bar no longer opens a second menu of colour maps. It changed the picture but not the
  *Colour map* list, and the name in the list was the one saved for the next session (#124).
- A right-click between the numbers and the colours of the colour bar no longer opens pyqtgraph's menu. Its *Invert*
  turned the numbers upside down but not the colours, and opening another file did not undo it. A double click there
  takes back a zoom with the wheel, as the menu's *View All* did (#311).
- The text in the status line stays when the mouse moves over the menus (#314).
- The wheel scrolls the *Settings* and *Display* flyouts in a low window also with the pointer over *Speed* or
  *Colour map*. It changed them instead. After a click on one of them, or with Tab, the wheel still changes it (#320).
- The control reached with Tab shows that it has the keyboard focus also when it is a switch, a slider, an option such as
  *Row | Column | Free*, the close button of an error message or, in the light theme, a filled button (#298).
- The *Data* flyout shows the whole path of the STIR in use on Windows. A path without spaces was cut off at the
  right edge (#300).
- The Linux app uses the system's font settings. It showed another font, often one with serifs, on every computer
  except the one that built it (#141).
- After a part of a STIR file could not be read, because the file is cut short or was out of reach for a moment, the
  rest of it can still be read. Nothing could be read until the file was opened again. The message now names the
  segment and TOF bin (#105).
- A STIR file that is written to while it is open, for example by running a script again, no longer gives a mix of old
  and new data in slices, Sum, Mean, Max, the global range and TOF profiles. The viewer keeps what it has read and says
  that the file has changed; open it again to see the new data. A file that is still being written or copied may
  not open, or stops being readable, until that is done (#104).
- A header with its `data offset in bytes` line above `!type of data := PET` opens with a pop-up that says that the
  values are wrong. STIR skips the line there, so every value comes from the wrong place, and the viewer did not say
  so. The log says how to correct the header (#289).
- A header with different values in `image scaling factor[1]` opens with a pop-up that says that some values are
  wrong. STIR uses one factor for all of the data, and the viewer did not say so (#290).
- A file with several data sets, such as time frames, energy windows, or prompts and randoms, says in the status bar
  and under *Data set* that the first one is shown, such as "data set 1 of 2" (#291).
- The caches are no longer limited to a fixed number of segments, so data that fits in `--cache-size`
  is read only once.
- `launch()` leaves the look of the Qt program that calls it alone. It replaced that program's style, colours and
  stylesheet, and did not put them back. Two open viewers can now also have different themes (#296).
- Importing `launch` no longer changes pyqtgraph's defaults, which transposed the images that the same script made
  with pyqtgraph afterwards. The viewer no longer depends on those defaults either (#295).
- Holding Page Up, Page Down, Left or Right on large data no longer keeps the viewer stepping for seconds after the
  key is released. The key presses that wait while a slice is read are now drawn as one step (#126). The same goes for
  an arrow key held on a slider or in its number box (#277).
- A level typed with thousands separators, such as `1,000`, is read as 1000 instead of 1. A decimal comma still
  works, `1,5` is 1.5 and `0,125` is 0.125, except before exactly three digits: type `2.125`, because `2,125` is 2125.
- A colour level too large to show, such as 1000 typed as Max with the log display on, is ignored, and the status bar
  says why. Switching the log display off made such a level infinite and stopped the redraw. With the log display
  on, the Max and Min boxes are now labelled `log(1 + x)` (#123).
- The pop-up about a file no longer opens, or stays open, after its window is closed, in a program that goes on after
  the close (#218). The same goes for the STIR setup window (#227).
- Ctrl-C in the terminal ends a viewer started from the command line; it printed `KeyboardInterrupt` and went on.
  As when a program is killed, the window's settings are not saved; close the window to keep them.
- Ctrl-C also stops `launch()` in a script: it closes the window, saves its settings and raises `KeyboardInterrupt`. It
  did nothing. A program that handles Ctrl-C itself keeps its own handler (#330).
- A slice with NaN or infinite values says how many it has, in a label above the image and in the slice information.
  The statistics leave them out, and used to do so without a word. *Non-zero* leaves them out too; it counted them
  as zeros (#122).
- The log, `viewer.log`, also has the errors after loading, such as a slice that could not be read, which only the
  window showed. Unexpected errors are there with the details that a bug report needs (#327).
- A TOF profile that could not be read is read again at the next mouse movement, also on the same pixel. It used to
  stay empty until the mouse moved to another pixel (#173).
- The Windows app shows the text of `--help`, `--version` and a wrong option, in the terminal that started it or
  else in a message box. It used to show nothing (#195).
- Updating or uninstalling the Windows app while it is open no longer leaves a broken installation. The installer and
  the uninstaller ask to close it first, and change nothing until then. A silent update stops with an error (#147).
- Two tests assumed POSIX paths and failed on Windows.
- A PySide6 crash during interpreter shutdown no longer fails the Linux/Python 3.11 test run.
- Python 3.11 with PySide6 6.12.0 on Linux aborted after a few seconds of playback ("deallocating None",
  exit status 134): that PySide6 release gives back references to `None`, `True` and `False` it never took.
  pip no longer installs PySide6 6.12 with Python < 3.12, and on CPython < 3.12 the viewer (and the test suite)
  make those three objects effectively immortal at start-up, as Python 3.12 does.
- conda-forge `stir` on Windows looked for its config files in the wrong folder; CI sets
  `STIR_CONFIG_DIR` to the installed tables.
- conda-forge STIR opens `.hs` files without `STIR_CONFIG_DIR`: unless it already names a folder with STIR's
  tables, the viewer points it at the tables installed with the STIR it uses.
- A `STIR_PYTHON_PATH` whose STIR does not import no longer blocks a working `stir` in the active environment;
  the viewer warns and tries the next place.
- The TOF profile plot keeps its x-axis fixed on every TOF bin of the data set (negative bins
  included). The mouse wheel and dragging zoom and pan only the counts axis, which cannot be panned
  below 0 when all counts are ≥ 0. A double-click or the "A" button fits the counts again. The
  plot's right-click menu is gone.
- Memory grew with every segment or sinogram read from a STIR file, because the arrays from STIR's
  `as_array()` (6.4.0 and 6.5.0) are never freed. The viewer now frees them. It does so only for STIR's own
  classes: `launch()` with another object that keeps the arrays it returns could crash Python (#177).
- The viewer warns when it can't check the axis order of STIR data, instead of skipping the check in silence.
- Every `launch()` from Python kept its window, its data cache (up to 1 GiB) and the open file until Python
  ended. They are now freed when the window is closed (#103).
- `launch()` now blocks until its window is closed also when a Qt event loop is already running, where it
  returned -1 at once, and no longer waits for other windows of the calling program to close (#103).
- A STIR header that does not match its data file no longer opens without a word. A data file more than 5% shorter
  than its header describes is refused. With any other
  size difference, when STIR had to guess the number format or the byte order, or when the values are impossible for
  projection data, noisy or not, it opens with a warning. A pop-up names the file, and its *Open log* button opens the
  new log file (`viewer.log` in the config folder), which explains what is wrong.
- `launch()` from a thread other than the main one raises an error that says so. It could crash Python (#127).
- Without a display on Linux, such as over SSH or in a notebook on a server, `launch()` raises a `RuntimeError` and
  the command line prints a message. Qt used to end the whole Python session (#297). The same goes for a display that
  does not answer, such as one left over from a closed SSH connection (#381).
- `launch()` accepts a `pathlib.Path` as `stir_path`, not only a string (#185).
- Closing the window stops playback. In a program that goes on after the close, the hidden window kept reading and
  drawing slices (#180).
- *Locked* on an empty slice, or any slice where every bin has the same value, no longer freezes a tiny colour
  range that showed every later slice saturated. The levels stay adaptive and the status bar says why.
- Empty slices are drawn with the levels 0 to 1, and no longer fill the console with overflow warnings.
- The Linux installer no longer asks for system libraries that are inside the app, such as `libxcb-cursor`, and
  its `apt-get` line names only the packages for libraries that are missing.
- The menu entry of the Linux app also works when the app is installed in a folder with `%`, `$`, a backslash, a
  backtick or a double quote in its name.
- An interrupted update of the Linux app no longer leaves a broken app that can be neither updated nor uninstalled:
  the installer deletes the old version only once the new one is in place, and an interrupted `--uninstall` can be
  repeated.
- The Linux installer leaves a `pet-projection-data-visualization` command from pipx or uv as it is, and says so,
  both when it installs and when it uninstalls the app; it used to replace or delete it (#194).
- Installed as root on Linux, for example with `--prefix /usr/local`, the program belongs to root. It used to belong
  to user number 1001, who could be anybody on that computer and could replace it. Install again to correct it (#145).
- Opening another file fits the counts axis of the TOF profile again. A zoom made for the previous file could leave
  the plot empty (#313).
- The path box understands a pasted `file:///...` address, as file managers and browsers copy it (#316).
- Going to a shorter segment and back by hand returns to the same axial position, as playback already did (#326).
- The path box shows the loaded file again when the file already open is opened after another path failed to load.
- The STIR setup window gives the real reason when STIR does not load: a version mismatch of another library, such as
  HDF5, is no longer called a Python mismatch, the first error is kept when the second test, with STIR's library
  folder, cannot run, and an error of several lines is shown from its start, not only its last line (#133).
- The STIR setup window shows a message for a path that is too long or a folder that may not be read; *Test* and
  *Save and open* used to do nothing (#251).
- The STIR setup window names the right Python version for a STIR in a conda environment with another Python. It said
  "Python 3.1", the name of a link that conda makes (#328).
- The STIR setup window notices that a STIR needs its library folder also when that folder is already on
  `LD_LIBRARY_PATH` (`DYLD_LIBRARY_PATH` on macOS). The saved STIR then also loads when the command is started later from
  another terminal or an icon. If you saved yours before, save it again (#329).
- The STIR setup window shows long file names and paths in full; they were cut off (#411).
- *Test* and *Save and open* no longer freeze the STIR setup window: *Cancel* works while STIR is tested, and stops the
  test. *Save and open* after a successful *Test* of the same path does not test it again (#130).
- Data compressed by a Siemens scanner is refused with a message that says so, and no longer shows as noise. STIR
  cannot uncompress it. The log says what to do.
- TOF data with more than 2,147,483,647 values in a TOF bin, such as from a Quadra at full resolution, is refused with a
  message that says so. STIR 6.5 and older, and development versions of 6.6, read every TOF bin but the first from
  the wrong place in such a file (UCL/STIR issue 1838).
- The installers contain the licence texts that were missing: those that STIR's licence refers to (Apache-2.0,
  PARAPET, LGPL-2.1), GPL-3 for Qt and the GCC libraries, the GCC exception, SQLite's, PCRE2's, and the viewer's
  own `LICENSE` and `NOTICE`. `NOTICE` no longer says that STIR is not redistributed, and building the app fails when
  a package has no licence text.

### Changed

- **Keyboard help.** The list of keys under *Profiles and settings*, and the hints that name one of them, are now made
  from the keys that are bound, so they cannot disagree. The keys of the scanner view are the last line of the list,
  and the first status line reads "Open a file or load the demo data" (#154).
- **Global range.** The window no longer freezes while the whole data set is read. The *Global range* button shows
  how far it is and cancels, which leaves the levels as they were, and other slices can be looked at meanwhile.
  Choosing other levels, another TOF mode or data set, or closing the window ends it (#125).
- **Layered look.** The viewer has depth: the image lies on one sheet, and the profile plots and the slice
  toolbar are raised above it with soft shadows, in new neutral gray (dark) and blue-gray (light) palettes
  with a teal accent. The image and the slice metrics lost their boxes, the check boxes are drawn as switches
  with a knob, and the row of 256 colour handles beside the colour bar is hidden.
- **New layout (#36, phase 1).** The left column of cards is replaced by a narrow icon rail
  (Data, Info, Display, Settings); clicking an icon opens its controls in a flyout beside it and
  clicking again closes it. The image gets most of the window, the TOF profile moves to a
  fixed-width column on its right (so what the plots show never resizes the image) (hidden for non-TOF data), and the slice controls (sinogram / viewgram /
  tangential, the indices, time of flight and Play) move to a toolbar under the image. The Data
  flyout also has a *Load demo data* button.
- **Colour levels by the colour bar, readout over the image (#36, phase 4).** The level controls
  (Adaptive | Locked, Max, Min and *Global range*) moved from the
  Display flyout to a column beside the colour bar, Max at the top and Min at the bottom like the
  bar. The cursor readout floats in a corner of the image and lists the segment, view, axial and
  tangential position, the TOF bin (or the TOF reduction) and the value; when the cursor comes close
  to it, it moves to another corner.
- `--theme` (and `launch(theme=...)`) now defaults to the theme used last, and dark the first
  time (#36, phase 6).
- Playing the TOF bins no longer works out the TOF profile again for each frame, as it does not depend on the bin
  shown. With a very small `--cache-size` that read every bin's sinogram again each time (#188).
- Moving the mouse over a viewgram of a TOF file no longer waits at every row. The TOF profile reads one viewgram
  per TOF bin, once for the whole image, instead of one sinogram per TOF bin for every row. In a tangential slice it
  reads viewgrams too, one set for each view under the mouse. A source of your own can offer `get_viewgram` for
  this; without it nothing changes (#109).
- The first sinogram or viewgram of a segment, TOF bin or Sum/Mean/Max is read on its own instead of as a whole
  segment, which takes much less time and memory. So do opening a file, choosing another segment or TOF reduction, and
  playing the TOF bins or segments. Moving on to another slice of the same segment reads the whole segment, as before (#108).
- Choosing Mean after Sum, or Sum after Mean, no longer reads the data again, whatever the `--cache-size`. The same goes
  for *Global range*. The two share one result in memory. Mean can differ from before in the last digit of its 32-bit
  values (#139).
- **Breaking:** for code that drives the view model: everything about the data set on screen
  (selection, levels, display, hover, TOF profile, playback) moved from `ViewerViewModel` to its
  projection data pane, `ViewerViewModel.pane` (a `ProjectionPaneViewModel`); for example
  `vm.set_slice_mode(...)` is now `vm.pane.set_slice_mode(...)`. File loading, the window title,
  the status line and errors stay on `ViewerViewModel`.
- **Breaking:** for code that drives the view model: the pane's `dimensions` (one `DimensionState`
  per index) became `axis_rows`, one `AxisRow` per toolbar row, so it no longer lists the axes the
  image shows (#36, phase 3). `set_playing(True)` and `toggle_play()` play the axis played last, which
  may be any toolbar axis (`play_axis`), and `can_play` is now also true for non-TOF data. New
  commands: `toggle_play_axis(dim)` and `set_play_mode(PlayMode.LOOP | PlayMode.BOUNCE)`.
- On Linux, the memory of a data set goes back to the system when another one is loaded or a viewer opened with
  `launch` is closed. Hundreds of MiB could stay with the process, which looked like a memory leak (#136).
- Opening a STIR file frees the old file's cached data before the first segment is read, except for the segment on
  screen and the TOF profile under the cursor. Both used to be in memory together, which could go well over
  `--cache-size`. A numpy file is read whole first, and the old data is freed after that (#178).
- The three level modes *Auto*, *Fixed (global range)* and *Manual* became two, *Adaptive* and
  *Locked* (`LevelMode.ADAPTIVE` / `LevelMode.LOCKED`). The global range is now the
  *Global range* button, and editing a level locks it. Toggling the log display no longer
  drops edited levels: locked levels stay locked and are mapped through the same `log(1 + x)`.
- The project was renamed from `stir-projdata-viewer`. The distribution name is
  `PETProjectionDataVisualization`, the import package is `pet_projection_data_visualization` and
  the command is `pet-projection-data-visualization`.
- `--cache-size` now limits the memory for `.npy` and `.npz` files too. Only the parts that are shown are read, so
  opening is immediate and a file larger than the memory can be opened. A count that is rounded, or a value beyond ±3.4e38,
  is reported when the slice with it is shown, not when the file is opened. The checksums in an `.npz` file are no longer
  checked. A file that is written to while it is open has to be opened again. Archives made with `np.savez_compressed` and arrays in Fortran order are still
  read whole. Segments of an `ArraySource` in memory no longer count towards the limit (#140).

[Unreleased]: https://github.com/robbietuk/PETProjectionDataVisualization/commits/main
