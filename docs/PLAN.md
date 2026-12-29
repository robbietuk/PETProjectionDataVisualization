# Design decisions and roadmap

Why the viewer is built the way it is, and what is planned. [README.md](../README.md) says how to use it,
[ORIENTATION.md](ORIENTATION.md) which way up a slice is drawn, and [CHANGELOG.md](../CHANGELOG.md) what has changed.
Work and its status are in the [issues](https://github.com/robbietuk/PETProjectionDataVisualization/issues), not here.

## 1. Getting STIR

**The viewer does not declare `stir` as a dependency; it uses whichever `stir` it can import.**

`stir` is a SWIG-generated C++ extension tied to its exact build (ITK, HDF5, ROOT, parallelproj, shared
libraries). It is not on PyPI, so pip could not install it, and building it from this package would be wrong. What the
viewer needs from it is small, so it is confined to one gateway (`stir_interface/swig_gateway.py`) behind the
`ProjDataSource` protocol. Without STIR, numpy files and `--demo` still work, which also lets most tests run without it.

STIR is looked for in this order: `--stir-path`, `$STIR_PYTHON_PATH`, the path saved by the setup window, then plain
`import stir`, which finds conda-forge's. A bad `--stir-path` is an error. When one of the other two does not load, the
next one is used, and the window says so. The installers bring their own STIR.

In a conda environment, take PySide6 and pyqtgraph from conda-forge too, so that there is one copy of Qt.

Rejected: a separate process that exports the data with STIR's utilities. It loses live access to a `stir.ProjData`
in memory and has more parts that can fail.

## 2. Architecture (MVVM, strict layers)

```
stir module -> SwigStirGateway -> StirProjDataSource -> ProjDataset -> view models -> ViewerWindow
 (compiled)     stir_interface      stir_interface        model         viewmodel        view
```

* **Model** (`model/`): numpy only. `Selection` is an immutable value that holds all clamping rules. `ProjDataset` turns a
  `ProjDataSource` and a `Selection` into slices, TOF reductions, statistics and profiles. It holds no UI state.
* **STIR interface** (`stir_interface/`): `gateway.py` says what the viewer needs from STIR without STIR's types,
  `swig_gateway.py` is the only file that imports `stir`, and `source.py` adapts it to `ProjDataSource`. The same
  contract tests run against the stand-ins and real STIR.
* **View model** (`viewmodel/`): everything the window shows or does, without widgets: observable properties and
  commands. Every command is one transaction, so the view is told once, with the set of properties that changed.
  `ViewerViewModel` holds the files, title, status and errors; its `pane`, a `ProjectionPaneViewModel`, holds everything
  about the data on screen. Data sources are injected, so the view model never imports STIR.
* **View** (`view/`): forwards input to commands and redraws from properties. The bindings go through
  `BindingRegistry`, and a test fails if an observable property is not bound. Colours come from `view/theme.py`.
* **System** (`system/`): what the viewer asks of the operating system: memory, the display, files and the log. It knows no
  other layer, and only `app.py` uses it.
* **Composition root** (`app.py`): the only module that wires all of these together.

The rules are enforced by guardlint (`lint/mvvm_rules.py`) and `tests/test_architecture.py`. pyqtgraph is used instead of
matplotlib because a new slice only swaps the array and the levels, without building a figure again.

## 3. Time of flight

* STIR's TOF bin numbers are shown as they are. They are the numbers of the *mashed* bins, may be negative, and are not
  symmetric for an even count (-2 to 1), so the code uses `min_tof` and `max_tof`, never plus or minus half the count.
* Sum, Mean and Max are worked out bin by bin into one array, so they never need all of the TOF bins in memory.
  Sum is the non-TOF projection data.
* *Collapse TOF* shows that Sum and hides the TOF row and plots, for people who are used to non-TOF data (#493).
* The TOF profile shows the counts of one line of response in every TOF bin, also while the image shows a reduction.
* The viewer reads one TOF bin at a time. `ProjData.as_array()` would load all of the data at once.

## 4. Behaviour to keep

These came out of reviews, and each has tests:

* **Opening a file is all or nothing.** The new data and its first slice are read before anything is replaced. A failure
  keeps the old data on screen.
* **So is changing the slice.** A failed read keeps the previous selection, and the sliders go back to it.
* **The global range is global**: all segments and, for single bins, all TOF bins, so the scale does not jump in playback.
* **The profile follows the selection**, not only the mouse: it is worked out again for the pixel under a resting cursor.
* **The axis order is checked.** `as_array()` of a segment is compared with STIR's own `get_sinogram`. A difference
  is an error, not a wrong picture.
* **Keys go to the control with the focus** if it uses them; otherwise they are shortcuts.
* **One memory budget** (`--cache-size`) covers all cached data. What is on screen is never dropped.
* **The image has no zoom or pan**, on request.

## 5. Several data sets in one window (idea, not started)

Tracked in [#20](https://github.com/robbietuk/PETProjectionDataVisualization/issues/20); in older versions of this file,
these were sections 8 and 8a. What the design has to respect:

* Two data sets can be linked if they agree on the segments, axial positions, views and tangential positions. The model
  decides this (such as with a `ProjDataInfo.same_geometry_as`), and the window says why others can't be linked.
* TOF is separate: a TOF and a non-TOF data set can still link everything else. The TOF *bin* can be linked only
  when the number of bins and the mash factor are the same, so that a bin means the same time in both.
* Linking belongs in a new view model above the panes (one `ProjectionPaneViewModel` per data set), which applies a
  change to the other panes in one transaction. The panes don't know about each other, so there are no loops.
* Each data set keeps its own colour levels, with an option to share one range, so that a colour means the same value.
* All data sets share one memory budget. With one budget each, N data sets would need N times the memory.
* Linked panes can share the TOF reduction, and show their TOF profiles in one plot.
* Difference and ratio of two linked data sets are calculated in the model.

## 6. Other ideas and open points

* Check whether STIR has a cheaper way to the sum over the TOF bins than reading every bin.
* Reduce over a *range* of TOF bins, and show the TOF axis in ps or mm.
* Show the centre and the width of the TOF profile, perhaps with the kernel expected for the scanner.
* Save the sweep through the TOF bins as an animation.
* The viewer started inside STIR, as `examples/python/projdata_viewer` on a branch of a fork. Still to decide: remove
  that copy and point to this project from STIR, or keep both. STIR's old PyQt5 viewer is not affected.
