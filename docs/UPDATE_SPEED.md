# How fast the window shows another slice

A research log for [#494](https://github.com/robbietuk/PETProjectionDataVisualization/issues/494) and
[#547](https://github.com/robbietuk/PETProjectionDataVisualization/issues/547): what was tried to make a step
through the slices faster, what each change did, and why. Every attempt is here, also those that did nothing.
The first round is first; "Second round: how a game would do it", "Third round: the profile plots, drawn by
the viewer" and "Fourth round: the colour bar, drawn by the viewer" follow it.

## The result

Time from a step (a slider, a key, the wheel, playing) to the finished picture, median, in milliseconds.

| Size | Before | After | Faster |
| --- | ---: | ---: | ---: |
| `clinical`: 252 views x 344 positions, 127 axial positions, 3 segments, no TOF | 35.8 | 16.5 | 2.17x |
| `tof`: 224 x 357, 89 axial positions, 7 TOF bins | 29.5 | 17.6 | 1.68x |

The goal was 2x at both sizes. The clinical size reached it; the TOF size did not. "What is left" says where its
time goes now.

Per way of stepping:

| Way of stepping | clinical before | after | faster | tof before | after | faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sinogram, axial position | 28.1 | 11.8 | 2.37x | 26.1 | 12.6 | 2.08x |
| the same, mouse on the image | 50.8 | 21.4 | 2.37x | 35.9 | 20.3 | 1.77x |
| viewgram, view | 23.9 | 14.0 | 1.71x | 22.9 | 14.1 | 1.62x |
| the same, mouse on the image | 48.3 | 21.1 | 2.29x | 33.8 | 23.8 | 1.42x |
| sinogram, TOF bin, mouse on the image | | | | 25.6 | 15.6 | 1.64x |
| sinogram, axial, mouse, a curve per TOF bin | | | | 35.9 | 22.1 | 1.62x |

"Mouse on the image" means that the readout, the TOF profile and the line profile follow the step as well, as
they do when you scroll with the wheel over the image.

## How it is measured

```sh
QT_QPA_PLATFORM=offscreen python scripts/measure_update_time.py --size clinical   # or tof, demo
QT_QPA_PLATFORM=offscreen python scripts/measure_update_time.py --size tof --json after.json
python scripts/measure_update_time.py --compare before.json after.json
python scripts/measure_update_time.py --size tof --profile "viewgram, view, mouse on image"
```

- The script opens the real window (1320 x 840, dark theme, 3D scanner view and both profile plots shown) on
  synthetic data with Poisson noise, kept in memory. Reading a file is not part of the number: this is the cost of
  the viewer itself. STIR is not involved.
- A step is a `set_value` command on the view model, then one `processEvents()`, which repaints the window. The
  number is the median over 3 rounds of 60 steps. The overall number is the geometric mean over the ways of
  stepping.
- The script fails if a step did not change the image, or if the window's picture did not change. It prints the
  number of steps measured and the errors (0).
- Limits. Qt's offscreen platform paints with the same software painter as the desktop platforms, but it does
  not copy the picture to a screen, so a real display adds a cost per repaint that is not measured. One machine
  (4 cores, Linux, Python 3.13, PySide6 6.12, pyqtgraph 0.14, numpy 2.5). The total varies by 5 to 7 % from run
  to run, so a change of a few per cent was judged with a timer on the part it touches (the paint of one widget,
  or the command alone), which repeats within 2 %.

## Where the time went

Before, a sinogram step at the clinical size with the mouse on the image took 50 ms. The view model's own work
was a few milliseconds of that. The rest was the window: stroking the profile curves, painting the image area
twice, projecting and filling the 3D view's detector boxes, and painting the window under the plots three or four
times per step.

So the data model was never the limit. The time is Qt painting, and Python code that prepares the same things
again for every step. Four patterns came back:

1. **Work that gives the same answer every step.** The projected detector boxes, the sectors a sinogram lights,
   the axis labels. Keep the answer.
2. **Painting what has not changed.** A plot that is not opaque makes Qt repaint every widget under it. The unlit
   detector boxes are the same picture every step.
3. **One paint that causes another.** A range that settles in the middle of a paint asks for a second paint.
4. **A slow way to draw.** Qt's software painter is slow at wide, antialiased paths with many corners.

## The attempts

One change at a time, each measured against the one before, kept or reverted. "Total" is the overall number for
clinical / tof in ms.

### 1. Set the image's axis labels only when they change: no gain at first, reverted

pyqtgraph lays an axis out again when its label is set, also to the same text. Setting the labels only on a change
gave 32.6 to 34.1 ms on the first, smooth data: nothing, within the noise. The idea was right but could not be
seen in the total. It came back as attempt 5, measured with a timer on the image area alone.

### 2. Draw the profile curves as single lines: kept, 35.8 to 32.3 ms at the clinical size

`view/styling.py` `draw_in_segments`, `curve_pen`.

A profile of noisy data is a path with a corner at every bin. Qt's software painter strokes an antialiased path
that is wider than a pixel by building its outline, with a join at every corner, and filling that: 20 ms for 344
points in a test outside the viewer. pyqtgraph can draw the same curve as separate line segments (`setSegmentedLineMode("on")`), which Qt
draws one by one: 5 ms. Round caps on the pen close the small gaps that separate segments would leave at the
corners.

With the mouse on the image a step became 1.3x faster. Nothing changed for the TOF size's total: its curves have
7 points.

What looks different: at a sharp peak of a noisy profile the corner is now two round ends, not a pointed join. In
a picture of the clinical size that is about a thousand pixels of the line plot, some by more than 60 of 255
levels. On smooth data no pixel differs.

### 3. Keep the scanner's projected detector boxes: kept, 32.3 / 30.7 to 27.5 / 26.3 ms

`viewmodel/scanner_picture.py` `draw_walls`, `Walls`; `view/scanner_view.py` `_shapes_of_walls`.

The 3D view projected about 400 detector boxes to the screen for every paint, and made a Qt polygon of each.
A step changes only which boxes are lit. The projection now happens once per camera, size and scanner
(`draw_walls`), and the view keeps the polygons. 1.18x.

### 4. Look up the lit sectors of a sinogram once: kept, 27.5 / 26.3 to 25.4 / 24.9 ms

`viewmodel/scanner_scene.py` `_lit_sectors`.

To light the detectors at the ends of a sinogram's lines of response, the scene looked up the sector of each end:
252 views x 344 positions x 2 ends, about 170 000 angles, for every step. The sectors depend on the views and the
positions, not on the axial position, so the answer is the same for every sinogram of a data set. The last answer
is kept. Sinogram steps became 1.24x faster, the others stayed. The kept answer is one small array per end for the
whole program; it holds on to the last scanner's geometry until another one is asked for.

### 5. Paint the image area once, and leave its axes alone: kept, 25.4 / 24.9 to 20.4 / 20.1 ms

`view/pane.py` `_draw_image`, `_paint_levels`.

Two things made the image area paint twice per step, 8.8 ms.

- `setLabel`, `setRect` and the layout were run for every image, although they change only with the slice type or
  the data set. Each makes pyqtgraph work out and draw an axis again. They now run only when the image's shape,
  labels or place change.
- The colour bar's range follows the slice. pyqtgraph settles such a range at the start of a paint
  (`ViewBox.prepareForPaint`), and the new range then asks for another paint. Calling `prepareForPaint()` right
  after the levels are set settles it before the paint.

The image area then took 5.6 ms. 1.24x for the total.

### 6. Set the line plot's axis label only when it changes: no gain, reverted

3.91 to 3.79 ms for the plots' paint: pyqtgraph already skips an unchanged label here.

### 7. Skip the shadows when only a plot changed: reverted

The cards' shadows are repainted with whatever lies on them. Skipping that when the changed region is covered by
the cards saved about 0.6 ms (3 %), too little to see in the total, and it risked a stale shadow.

### 8. Tell Qt that the plots paint all of themselves: kept, 20.4 / 20.1 to 18.5 / 19.3 ms

`view/styling.py` `paints_all_of_itself`; `view/scanner_view.py`.

Before a widget paints, Qt paints every widget under it in the same region, unless the widget is marked opaque
(`WA_OpaquePaintEvent`). Under each plot are a card, its shadow host, the scroll area and the window: about 2 ms
per step for pixels that the plot covers anyway. The three pyqtgraph views fill their background themselves, so
they are now marked. The scanner view was see-through and now fills itself with the card's colour first.

### 9. Keep the unlit detector boxes as a picture: kept, 18.5 / 19.3 to 16.4 / about 18.0 ms

`view/scanner_view.py` `_WallShapes`, `_picture_of`.

After attempt 3 the view still filled about 350 antialiased boxes per paint (2 ms), of which a step changes a few
dozen. The unlit far wall and the unlit near wall are now two pictures (`QPixmap`), drawn again only when the
camera, the size, the scanner or the theme changes. A paint copies the two pictures and draws the lit boxes over
them. The scanner view's paint went from 4.6 to 2.2 ms.

The picture is not the same to the pixel. A lit box of the near wall, which is see-through, is drawn over its unlit
self and not in its place: its whole face differs by a few of 255 levels (half of the pixels by 6 or less in the
light theme), and edge pixels of lit boxes of both walls by up to 37. Side by side
the two cannot be told apart. Turning the camera redraws both kept pictures, which makes a turn about 10 % slower than before. At a display scale of 150 % the kept pictures can also lie half a screen pixel beside
where direct drawing would put them (edge pixels differ by up to 74 levels there); at 100 % and 200 % they do not.

### 10. Do not copy an all-finite slice for its statistics: no gain, reverted

`compute_stats` copies the finite values out of every slice. Skipping the copy when all are finite did not change
the command's time (27.2 ms summed over the six TOF cases, before and after).

### 11. Colour the scanner view's slice with one look-up per pixel: kept, 0.6 ms per viewgram step

`viewmodel/scanner_picture.py` `colour_image`.

The slice on the 3D view's panel was coloured by looking the four bytes of each pixel up in the colour table,
after three passes with `np.where`. A pixel is now looked up as one 32-bit number, in place: 1.66 to 0.28 ms for
224 x 357 bins, with the same pixels. A viewgram step's command went from 3.9 to 3.3 ms.

## What is left

A TOF viewgram step with the mouse on the image, the slowest case, now takes about 23 ms:

| Part | ms |
| --- | ---: |
| The command: the view model (2.5) and the widgets taking the new values (3) | 5.5 |
| Image area: image 0.7, colour bar 2.4, axes and labels 1, the rest inside Qt | 5 |
| The two profile plots | 4.5 |
| 3D scanner view | 2 to 3 |
| Other widgets (number boxes, chips, tiles, shadows) | 1.5 |
| Three repaint passes, layouts, events | 3 to 4 |

No part stands out any more. What I measured and did not do:

- **The axis ticks.** pyqtgraph works the ticks of an axis out again whenever its range changes, 0.9 ms each, in
  Python. The colour bar's axis changes with every slice in *Adaptive* mode, and the two profile plots' value axes
  with every profile: 1 to 3 axes per step, 4 to 12 % of a step. Two ways out, both with a cost: round the
  automatic ranges to "nice" bounds, so that noise does not move them (the axes would stand still while you
  scroll, and the curve would not always fill the plot), or write our own tick code (about 250 lines of pyqtgraph
  to keep in step).
- **Three repaints per step.** Each of the three pyqtgraph scenes repaints the window by itself. Qt offers no
  public way to join them.
- **Text.** Caching the axis labels and titles as pictures gave nothing measurable.
- **The histogram in the colour bar.** Drawing its curve in segments or without antialiasing gave nothing.

The next real gain is probably not a faster step but fewer of them: while a slider is dragged or a key repeats,
draw the image at once and the profiles, the statistics and the 3D view only for the step the user stops on.
That changes what the user sees during fast scrolling, so it is a decision, not an optimisation.

## Second round: how a game would do it

For [#547](https://github.com/robbietuk/PETProjectionDataVisualization/issues/547). The goal was another 2x,
with everything still updating together on every step. **It reached 1.07x in wall-clock time (1.11x in CPU time),
not 2x.** The small fixes are used up; the last section says what 2x takes.

| Size | Before (ms) | After (ms) | Faster | CPU before | CPU after | Faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `clinical` | 15.3 | 14.2 | 1.07x | 13.9 | 12.6 | 1.10x |
| `tof` | 15.7 | 14.8 | 1.06x | 14.5 | 13.0 | 1.12x |

"Before" is the first round as merged, measured again on the day (the machine was faster than when the table at
the top was made). A step without the mouse on the image now takes about 10 ms, one with the profiles following
18 to 21 ms. A game's frame at 60 pictures per second has 16.7 ms.

### How this round was measured

The wall-clock number of the first round drifted by up to 25 % over an afternoon on this machine, more than any
change of this round. So each change was also judged by:

- **CPU time** (`time.thread_time`) per step, the mean of the faster half of 150 steps, per way of stepping;
- **side by side**: the version before and the version after run in turn, three times each, and the best run of
  each counts. The same code against itself gave 14.11 and 14.18 ms;
- **a timer on the part** for changes under 3 %, which the whole step cannot show.

### What a game does, and what that means here

| A game | Here |
| --- | --- |
| Updates all state, then draws once per frame | Three pyqtgraph scenes each repaint the window by themselves. Measured: 0.3 ms per extra pass, and the image area is painted a second time in part (0.9 ms) in 7 of 10 steps with the mouse on it. Qt has no public way to join the passes |
| Keeps what has not changed as a picture and only copies it | Done in the first round for the unlit detector boxes. Tried for the axes in this round (attempt 14) |
| Does no layout and creates no objects per frame | Qt lays out every layout from a label up to the window when the label gets another text. Attempts 17 to 19 |
| Draws straight from the numbers, in one function | pyqtgraph keeps an item per curve, axis, label and region, each with its own Python paint call, bounds and range logic. This is the largest cost that is left: see the trial at the end |
| Moves loading off the main thread | Reading is not in this number at all (the data is in memory). See "Threads" |

### Is it Qt, or is it Python?

Both, and no single part. A sinogram step under the profiler, without and with the mouse on the image:

| Where | Share |
| --- | ---: |
| Qt's own code (C++): filling, images, lines, text, the scenes | 43 to 48 % |
| pyqtgraph's Python code | 19 to 25 % |
| The viewer's own Python code (view and view model) | 15 to 18 % |
| numpy | 9 to 10 % |
| Other Python | 6 to 7 % |

### The attempts of this round

Times are CPU ms per step at the `tof` size unless a part is named.

#### 12. Work out the camera's directions once, and project a scanner picture's shapes together: kept, 14.66 to 14.35

The 3D view's camera worked out its three directions (two cross products and a norm) for every group of shapes
it projected, five times per picture. They are now kept per pair of angles, and all shapes of a picture are
projected in one call. A small gain, at the edge of what the whole step can show.

#### 13. Leave out a card's shadow when the card hides all of what is painted: kept, 0.7 ms per step

A text that changes on a card (a statistic, a chip, a number box) is see-through, so Qt asks the widget under
the card to paint that spot, and that widget painted the shadows of all its cards there: nine stretched images
each, 3.4 times per step, 0.77 ms, for pixels that the card covers. A shadow is now left out when the painted
area lies on its card, away from the rounded corners. The first round's attempt 7 skipped the shadows in the
wrong way (by region) and was reverted; this one asks only whether the card covers the area.

#### 14. Keep the axes as pictures between paints: no gain, reverted

Qt can keep a scene item as a picture (`DeviceCoordinateCache`). On a window that does not change, the image
area's repaint went from 2.2 to 1.3 ms with all its still parts kept. In real steps it gave nothing (15.01 to
15.05): the axes that cost the time are the ones that change with every step, and for those the picture is made
and then copied, which is more work. It also moved the smoothing of the tick labels by a fraction of a pixel.

#### 15. Work out a slice's statistics without looking for values that are not numbers first: kept, 0.75 to 0.25-0.47 ms for the statistics

The statistics looked for NaN and infinity first and copied the finite values, on every slice. If the sum of a
slice is finite, none of its values can be NaN or infinite, so the search now runs only when the sum is not
finite. The sum is used again for the mean and the standard deviation, in the same order of operations as numpy,
so every number is the same to the last digit (600 random slices compared, with and without NaN, infinity,
overflow and slices that are not in one piece). The whole step cannot show it (1.04x at `tof`, 0.98x at
`clinical`, both within the noise); the function alone does. The first round's attempt 10 tried less and was
measured on the whole step only.

#### 16. Hide the mark of a frozen LOR while there is none: kept, 0.27 ms per paint of the image area

The mark is a pyqtgraph scatter item. With no point it still took part in every paint of the image area: 0.27 ms
to draw nothing. It is now hidden while nothing is frozen.

#### 17. Leave a slider row's texts and range alone when they have not changed: kept, about 0.3 ms per step

Each step set the label, three tooltips, four accessible names and the range of all three slider rows again: 22
tooltip calls per step, and Qt laid the toolbar out again for each range it was given, even the same one. A row
now takes them only when its name or range changes.

#### 18. A stop for the layout around texts that change: no gain, reverted

A label that gets another text has Qt work out its layout again, then the layout around that, up to the window:
about ten layouts, 1.3 times per step. A box without a layout between the label and its surroundings stops
that; it passes on only a size hint that changed. Built for the statistics tiles and the title, and the chip row
told its layout only of changed sizes. Looked the same pixel for pixel, and gave nothing (13.13 to 13.55, within
the noise): the box's own Python code costs what it saves, and the window was still laid out on every step,
because the chips really do change size (see 19).

#### 19. Digits of equal width on the chips and tiles: no measurable gain, not kept

"axial 41" is narrower than "axial 48" in the Inter font, so a chip changes its width by 1 to 3 pixels on every
step and the header is laid out again. With the font's equal-width digits (`tnum`) the window was laid out 0.5
times per step instead of 1.35. The time did not change measurably (13.13 to 13.04). It would stop the chips
from twitching while you scroll, which is a question of looks, not of speed.

#### 20. Axes that stay on round numbers: 4 % in a trial, not adopted

pyqtgraph works the ticks of an axis out again when its range changes: 0.9 ms each, 2.1 times per step with the
mouse on the image (11 % of such a step). With automatic ranges rounded outwards to round numbers, the ticks
were worked out 1.5 times per step and the step took 15.0 instead of 15.7 ms. Not adopted: every plot would
look different (the curve no longer fills its plot), for 4 %.

#### 21. One repaint pass per step: not possible from outside Qt

See the table above. The scenes send the window's repaint themselves, one after the other.

### Threads, reading in the background, free-threaded Python

- **Free-threaded Python cannot run the viewer today.** PySide6 6.12 only has wheels for the ordinary build
  (`abi3`); `pip` finds nothing to install on Python 3.14t. It would not help a step either: a step is one chain
  on the one thread that may touch Qt's widgets.
- **Threads in ordinary Python** can run the number work of a step side by side, because numpy lets go of the
  interpreter lock: statistics, histogram, profile and colours took 2.1 ms in a row and 1.4 ms on three threads.
  That is 0.7 ms of a 13 ms step at best, before the cost of handing the results back in the right order. Not
  done.
- **Reading in the background** does not change this number, which has no reading in it. It would remove a
  different wait: the first step to another slice of a segment reads the whole segment (0.6 to 1.2 s for a
  large file, measured for #108). That is worth its own issue.

### What 2x takes: draw the plots ourselves

A trial outside the viewer: the same 357-point curve with axes and tick labels, a new curve every frame, 254 x
180 pixels.

| Drawn by | ms per frame |
| --- | ---: |
| pyqtgraph `PlotWidget` (auto-range, axis items, curve item) | 4.1 |
| One paint event that draws axis lines, ticks, labels and the curve straight from the numbers | 1.8 |

In the viewer that is two profile plots and the colour bar (3 ms per step, the largest single part). Replacing
them would take a step with the mouse on the image from about 17 to about 11 ms and one without from about 8.5 to
about 6 ms: about 1.5x, and with it the second round would stand near 1.7x. It costs what pyqtgraph gives those
plots for free: zoom and pan with the mouse, the right-click menu with its export, the draggable region of the
colour bar. Those would have to be built again or given up, so it is a decision.

Beyond that the time is Qt's software painter itself. The step after would be to paint with the graphics card
(an OpenGL viewport), which could not be measured here: this machine has none.

## Third round: the profile plots, drawn by the viewer

The second round ended with the one thing that could still give much: draw the plots straight from their numbers
in one paint, as a game draws its frame, with no objects per axis, tick and curve that live from one picture to
the next. This round does that for the two profile plots. The colour bar still is pyqtgraph's.

### The result of this round

CPU time of one step, milliseconds, best of three runs taken in turn with the code of the second round:

| Way of stepping | clinical before | after | faster | tof before | after | faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sinogram, axial position | 9.5 | 9.4 | 1.01x | 9.2 | 9.1 | 1.00x |
| the same, mouse on the image | 18.2 | 12.8 | 1.42x | 17.4 | 13.6 | 1.28x |
| viewgram, view | 12.8 | 12.0 | 1.07x | 11.1 | 11.4 | 0.97x |
| the same, mouse on the image | 19.3 | 15.1 | 1.27x | 18.6 | 14.4 | 1.29x |
| sinogram, TOF bin, mouse on the image | | | | 12.7 | 10.6 | 1.20x |
| sinogram, axial, mouse, a curve per TOF bin | | | | 18.9 | 14.2 | 1.33x |
| all of them (geometric mean) | 14.4 | 12.2 | 1.18x | 14.1 | 12.1 | 1.17x |

Wall clock (`scripts/measure_update_time.py`, median, two runs each taken in turn): 1.09x and 1.16x for
`clinical`, 1.19x and 1.22x for `tof`; with the mouse on the image 1.17x to 1.41x.

A step without the mouse on the image has no profile to draw, so it did not change. A step with it lost 4 to
5 ms of its 18 to 19 ms. The trial of the second round said 4.1 against 1.8 ms per plot, so 4.6 ms for two: the
viewer gave what the trial promised.

### 22. One widget that paints a plot from its numbers: kept, about 5 ms of a step with a profile

**What.** `view/own_plot.py` `OwnPlot` replaces pyqtgraph's `PlotWidget` for the TOF profile and the line
profile. It is a plain `QWidget`. Its `paintEvent` fills the background, draws two axis lines, the ticks and
their numbers, the curves, the dots of the TOF profile, the marker and the reference line. Nothing is kept
between paints except the numbers of the curves and what the axes show.

**How.** All arithmetic is in `viewmodel/plot_frame.py`, without Qt, so it is tested without a window: the range
that fits a curve (with pyqtgraph's own padding, so the curves sit where they sat), ticks at 1, 2 or 5 times a
power of ten, the common power of ten of large numbers, the pixels of every point, zoom about the cursor, pan,
and the floor that keeps counts from going below 0. The main curve is drawn as it was since attempt 2: single
lines with round ends, filled into one Qt array by numpy (pyqtgraph's `PrimitiveArray`) and drawn with one
`drawLines` call. The see-through curves of *per TOF bin* are one pixel wide and drawn as one path, since single
lines of a see-through colour show twice where they meet, and Qt draws a path that thin fast.

**Why it is faster.** pyqtgraph does the same work through a `QGraphicsScene`: a `ViewBox` that settles its
range inside the paint, two `AxisItem`s that work out their ticks and keep a picture of them, a `PlotDataItem`
around a `PlotCurveItem`, an `InfiniteLine` or two, and Qt's scene index over all of them. Each is general and
each costs Python calls on every new curve. Here it is one function that knows what it draws.

**What changed for the user.** The plots look almost the same (pictures in the pull request). The numbers on the
axes can differ: the TOF axis has its ticks at the bins and none between them, and small numbers are written
as they are (0.5) where pyqtgraph wrote 500 with "(x0.001)" beside the name of the axis. With the mouse: Ctrl and
the wheel zoom around the cursor, a drag moves the curve, a double click or the "A" button fits it again, and
the TOF bins stay fixed, all as before; the double click is new for the line profile. As in pyqtgraph, the margin beside
the upright axis grows with the longest number in it, a click that slips a pixel is not a drag (or the plot would
stop following the curve), and the wheel over an axis zooms that axis alone. After a click on a plot the arrow keys go on
stepping through the slices, as before. What was gone at first is pyqtgraph's zoom by a drag with the right button; attempt 26 brought it back. Numbers
so long that they would take more than 45 % of the plot's width are cut at the left edge. That starts at about 13
characters: values that differ by less than about 1e-10 of their size, such as 1e9 and 1e9 + 0.1, which only
64-bit data can hold. The
right-click menu was switched off before this.

### 23. Keep the mark "paints all of itself" under the style sheet: kept, nothing measurable

While testing the new plot, its mark `WA_OpaquePaintEvent` (attempt 8) turned out to be gone in the real window,
and that of the 3D scanner view with it. A style sheet takes it away from every widget that it styles, when it
is first applied and at every change of theme. The tests of attempt 8 looked at a scanner view outside a window,
where no style sheet reaches it. Both widgets now set the mark again after Qt's `Polish` and `StyleChange` events
(`view/styling.py` `keep_paints_all_of_itself`), and a test looks at them in the styled window. Measured by
switching it off and on, twice each, at the TOF size: 12.91 and 12.24 ms without, 12.28 and 12.43 ms with. That
is noise: the card under such a widget is cheap to paint offscreen. It is kept because it is what attempt 8
meant to do, and a real screen may gain from it.

### What is left after this round

The colour bar (pyqtgraph's `HistogramLUTItem`) is now the largest single part of a step: about 3 ms of 9 to 12,
in every step. It can be drawn the same way, for an estimated 9.3 instead of 12.1 ms. It has more to rebuild
than the plots had: the two handles that set the levels, the histogram, the gradient, and the drag of its axis.

## Fourth round: the colour bar, drawn by the viewer

After the third round the colour bar was the largest single part of every step. This round first tried to make
pyqtgraph's colour bar cheaper where it stands, which gained nothing, and then replaced it, which did.

### The result of this round

CPU time of one step, milliseconds, best of three runs taken in turn with the code of the third round:

| Way of stepping | clinical before | after | faster | tof before | after | faster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| sinogram, axial position | 8.9 | 7.5 | 1.19x | 8.6 | 7.5 | 1.15x |
| the same, mouse on the image | 12.2 | 10.9 | 1.12x | 12.4 | 11.2 | 1.11x |
| viewgram, view | 11.2 | 9.3 | 1.21x | 10.6 | 8.8 | 1.20x |
| the same, mouse on the image | 14.5 | 12.6 | 1.14x | 13.8 | 11.9 | 1.16x |
| sinogram, TOF bin, mouse on the image | | | | 10.7 | 9.1 | 1.17x |
| sinogram, axial, mouse, a curve per TOF bin | | | | 13.2 | 11.6 | 1.14x |
| all of them (geometric mean) | 11.5 | 9.9 | 1.17x | 11.4 | 9.9 | 1.15x |

Wall clock (`scripts/measure_update_time.py`, median, one run each taken in turn): `clinical` 13.2 to 11.2 ms
(1.18x), `tof` 13.5 to 10.9 ms (1.23x). Every way of stepping gains, since every step repaints the colour bar.

Since the start of the second round, when a step took 15.3 and 15.7 ms, that is about 1.4x on the clock; in CPU
time, at the TOF size and taken in turn with the code of the second round, 14.5 to 10.2 ms (1.41x). The second
2x is not reached.

### Where the colour bar's time went

Measured at the TOF size, where a step took about 11.5 ms of CPU time, by switching parts off in the running
window. The differences are small against the drift of the machine, so each is the mean of two runs taken in
turn:

| Switched off | Saved per step |
| --- | ---: |
| the whole colour bar, hidden | 2.4 ms |
| the same, and nothing calls it | 2.9 ms |
| the strip of colours (`GradientEditorItem`) | 0.8 ms |
| the axis with its numbers | 0.6 ms |
| the level range and its two lines | 0.6 ms |
| the curve of the histogram | 0.1 ms |
| the new histogram for each slice (`imageChanged`) | 1.25 ms |

Working out the histogram costs only 0.16 ms, and the rest of `imageChanged` 0.18 ms. The other 0.9 ms of that
last row is what a changed curve sets off: the view box fits its range again, the axis gets new ticks, and all
five items paint. No single part is the expensive one. The cost is that there are five of them, each a general
item in a layout, in a scene.

### 24. Make pyqtgraph's colour bar cheaper where it stands: no gain, reverted

Three small changes in a subclass of `HistogramLUTItem`, tried together and one by one:

- **Work out the histogram ourselves and keep its counts between 0 and 1**, with the count axis fixed, so that
  the view box has no range to fit along that axis.
- **Keep the strip of colours as a picture** (`DeviceCoordinateCache` on the gradient and its children), since it
  only changes with the colour map.
- **Do not set the level range a second time** from `imageChanged`; the pane sets it right after.

A first trial, which patched the running window, seemed to save 0.4 to 0.6 ms. The real subclass did not:
11.45 and 11.08 ms against 11.27 and 11.07 ms for the third round's code, and three more pairs with and without
the second setting of the range gave 11.09 / 10.93, 10.62 / 10.79 and 10.45 / 10.39 ms. The trial had left out a
call that the real thing needs, which is why it looked better. Lesson: measure the change as it will be
committed, not a patch that stands for it.

Why nothing came of it: the level axis still has a new range at every slice in *Adaptive*, so the axis and the
view box still do all their work, and a cached strip is still an item that the scene visits and blits.

### 25. One item that paints the colour bar from its numbers: kept, 1.15x to 1.2x for every step

**What.** `view/colour_bar.py` `ColourBar` stands where pyqtgraph's `HistogramLUTItem` stood, in the same cell of
the image area's layout. It is one `GraphicsWidget` with one `paint`: the line of the axis, its ticks and
numbers, the histogram as one filled path, the fill between the levels, the two level lines, the two lines from
them to the ends of the strip, and the strip, which is a picture 1 pixel wide and 256 high, made once per colour
map and stretched.

**How.** As for the profile plots, the arithmetic is outside the view, in `viewmodel/level_bar.py`, and tested
without a window: the histogram (499 bins over at most 200 x 200 values of the slice, as pyqtgraph took them),
the range that shows the histogram and both levels, the outline of the histogram in pixels, which level a press
takes hold of, and where a drag puts it. Ticks and numbers come from `viewmodel/plot_frame.py`, which the
plots use. The item listens to the image's `sigImageChanged`, and gives the image its levels and its colour
table (512 colours from pyqtgraph's `ColorMap`).

Before building it, a stand-in was put into the running window: an item that painted about the same things, with
no mouse. It saved 1.3 and 2.0 ms of about 11 ms in two pairs of runs. Only then was the real one written. It
gives the same: 1.5 to 1.9 ms of a step.

**Why it is faster.** One item for the scene to visit, one paint, no layout inside it, no range that is settled
during the paint, no ticks kept and compared. A step sets the image, the levels and the range, and all three
only mark the one item for one repaint; a test counts that it is one.

**What changed for the user.** It looks almost the same (pictures in the pull request). The differences:

- The level line under the mouse gets wider. pyqtgraph turned it red.
- The histogram reaches exactly from the smallest to the largest value of the slice. pyqtgraph drew each bin
  at its lower edge, so the histogram ended one bin (0.2 % of the range) below the largest value.
- The colours of the image and of the 3D view can differ by one step of 255 in a channel, since the table now
  comes from pyqtgraph's `ColorMap` and no longer from its gradient editor, and the two round differently.

With the mouse, as before: a drag of a level line moves that level and stops at the other one, a drag between
the two moves both, a drag anywhere else does nothing, Ctrl and the wheel zoom the axis around the mouse, Ctrl and a drag slide it, a
double click on the histogram or the numbers fits it again, and the strip of colours takes no mouse at all. As
in pyqtgraph, the bar gets wider at once for longer numbers and narrower only when 10 pixels are spare. What was
gone at first is the zoom of the axis by Ctrl and a drag with the right button; attempt 26 brought it back.

**What the review found.** One adversarial review of this attempt confirmed the speed (1.15x and 1.19x in its
own runs) and found four things, all fixed and tested since:

- A first slice whose levels are exactly 0 and 1 (all zeros, a mask, data scaled to 0..1) ended the program.
  The bar starts with the levels 0 and 1, took those for "nothing new", and never told the image, and Qt cannot
  paint an image without levels. The image now gets the bar's levels as soon as the two meet.
- A level dragged past the end of the axis ran away in *Adaptive*: the axis followed the level, so the same
  pixel under the mouse was worth more at every move. The axis now stands still while the mouse holds a level
  and follows again at the release, unless the pane pins it there, as it does for a lock made by a drag.
- The room for the numbers was measured in the item's own font, and they were painted in the font of the image
  area, which the theme sets and which is larger. Long numbers stuck out at the left. Both use the area's font now.
- Ctrl and a drag that starts on a level or between the two slid the axis. In pyqtgraph the levels took such a
  drag, with or without Ctrl, and they do again.

It also found that the lint check had not seen the two new files before they were added to git: it reads only
files that git knows. Lesson: `git add` new files before the last run of the checks.

**Found on the way.** numpy's `histogram` fails with an `IndexError` for 32-bit values at both ends of their
type (about -3.4e38 and 3.4e38): the range between them is too wide for 32-bit arithmetic. The values are now
counted as 64-bit numbers, and a range too wide even for those gives no histogram.

**Not tested.** A real screen and a real mouse: all of this is measured and tested offscreen. A display scale
other than 100 %.

### What is left after the fourth round

A step now takes about 10 ms of CPU time and about 11 ms on the clock. The next idea was the same step once
more: one widget that paints the image, its axes and the colour bar without a `QGraphicsScene`. Before building
it, the parts were switched off in the running window (TOF size, CPU ms per step, two runs each taken in turn):

| Switched off | Step | Saved |
| --- | ---: | ---: |
| nothing | 10.06 and 10.25 | |
| the whole image area: image, axes, title, colour bar, marks | 7.69 and 8.07 | 2.2 to 2.4 ms |
| the axes and the title of the image | 10.17 and 10.53 | nothing |
| the new colour bar | 10.03 and 9.85 | 0 to 0.4 ms |
| the 3D scanner view | 9.40 and 9.44 | 0.7 ms |

So the whole image area is 2.3 ms of a step, and a widget of our own would still have to draw the image, which
is most of that. A rebuild of the image area, the largest so far (the free line with its handles and the mouse
readout live in that scene), could give 1.1x at best. It is not worth it and was not started.

The other 7.7 ms are spread over everything else that a step changes: the view model working out the slice,
its statistics and the profiles, the two profile plots, the 3D view, the chips, the sliders and their numbers,
and Qt's own work of painting a window of widgets. The first round's table of "what is left" still describes
them; none is more than about a millisecond. From here a second 2x needs a different kind of change, not a
faster way to draw one part: fewer things changing per step, or a window that is not made of Qt widgets.

### 26. Zoom by a drag with the right button, in our own plots and colour bar: kept, costs nothing

The third and fourth rounds lost one thing that pyqtgraph gave: a drag with the right button zooms. Both are
back, written in the viewer (`plot_frame.drag_zoomed`): 2 % for each pixel, as pyqtgraph zooms, around the place
where the drag began, so what was pressed stays under the mouse. On a profile plot to the right and up is
closer, beside an axis only that axis zooms, and the fixed TOF bins stay. On the colour bar it needs Ctrl, as
every change of its axis does, and up is closer.

It runs only while the mouse drags, so a step cannot be slower for it. Measured anyway, in turn with the code
before it, CPU ms per step, best of three: `tof` 11.05 and 10.74, `clinical` 11.23 and 11.37. On the clock
(median, one run each): 12.78 and 12.59 ms, 13.13 and 12.87 ms. That is the same within the noise. (The machine
was slower on this day than on the day of the fourth round's table: compare only numbers taken in turn.)

### 27. Paint on several threads: slower, not done

The idea: Qt lets only the main thread paint widgets, but any thread may paint into a picture (`QImage`). The
two profile plots, the colour bar and the 3D view are now painted by the viewer's own code from plain numbers,
so each could be painted into a picture on its own thread, side by side, and the main thread would only copy
four pictures to the window.

A trial did exactly that in the running window (TOF size, viewgram with the mouse on the image), with the real
paint code of the four parts and a picture each, 300 times, mean of the faster half:

| How | Time for the four paints |
| --- | ---: |
| one after the other, on one thread | 4.3 ms |
| on 2 threads | 8.3 to 8.7 ms |
| on 4 threads | 12.2 ms |
| on 2 and on 4 threads, with Python switching threads 50 and 500 times as often | 6.5 to 7.3 ms and 11.3 ms |

Each alone: TOF profile 0.3 ms, line profile 1.6 to 1.9 ms, colour bar 0.3 ms, 3D view 1.3 to 1.5 ms. Handing
four empty jobs to threads and back costs 0.2 ms, so the hand-over is not what makes it slow.

**Why threads make it slower.** Only one thread at a time runs Python code (the interpreter lock). A paint here
is not one long call into Qt: it is hundreds of short ones (a line, a text, a path, a polygon), with Python
between them. PySide lets go of the lock around each call into Qt and takes it again after, so with several
threads every one of those calls becomes a fight for the lock, and the threads spend their time waiting for
each other. Threads pay off where one call does long work without Python, as numpy does: that was the 0.7 ms
of the second round.

What would make painting on threads work is one of two things, neither small. A Python without the interpreter
lock, which PySide6 does not support yet. Or paint code that is one call into compiled code for each part,
which means writing the painting in C++ or handing it to the graphics card (OpenGL), no longer in Python.

## Things learned about Qt and pyqtgraph

- `QGraphicsScene` repaints its views from a queued call, and that call also sends the window's pending repaint
  at once. Three scenes are three repaint passes, and a widget that changed "at the same time" can be painted in
  another pass than the scene under it.
- A pyqtgraph `paint` method cannot be timed by replacing it on the class: Qt calls it through C++. A
  `QApplication.notify` override that times `Paint` events per widget works.
- `ViewBox` auto-range is settled in `prepareForPaint`, inside the paint. Whatever it changes is painted in the
  next pass.
- Antialiased strokes wider than one pixel are the slow path of Qt's software painter; thin lines, and separate
  segments, are not.
- A style sheet takes `WA_OpaquePaintEvent` away from the widgets it styles. Set it again after `Polish` and
  `StyleChange`, and test it in the styled window.
- A label that gets another text has every layout around it worked out again, up to the window, even when the new
  text is as large as the old one. A widget with a fixed size, or one whose parent has no layout, stops that.
- An empty pyqtgraph item is not free: it is asked to paint as long as it is visible.
- The whole step drifts more over an hour than a small change gains. CPU time, runs side by side, and a timer on
  the part are the three ways around that.
