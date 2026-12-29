# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Robert Twyman Skelly. Originally developed in STIR (https://github.com/UCL/STIR).
"""Pure functions turning model objects into the text the view shows."""

from __future__ import annotations

import math
import os
import re
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import unquote

from ..model import (
    ARRAY_FILE_TYPES,
    FILE_TYPES,
    INTERFILE,
    NUMPY_ARCHIVE,
    NUMPY_ARRAY,
    DataFormat,
    GeometryNote,
    HeaderReport,
    ProjDataInfo,
    Selection,
    SliceImage,
    SliceMode,
    SliceStats,
    StirInUse,
    TofMode,
)

# what the view says about opening a file
OPENED_FILE_TYPES: tuple[str, ...] = FILE_TYPES  # the endings of the files, for the file dialog
PATH_PLACEHOLDER = f"path to {' / '.join(FILE_TYPES)}"
EMPTY_PAGE_HINT = (
    f"Open an Interfile header ({INTERFILE}), a {'/'.join(ARRAY_FILE_TYPES)} array, or try the synthetic TOF demo."
)
_MAX_WARNINGS = 5  # more would push the slice information far down


def _tof_bins(info: ProjDataInfo) -> str:
    if info.is_tof:
        return f"{info.num_tof_bins}  ({info.min_tof} .. {info.max_tof})"
    return f"{info.num_tof_bins}  ({'TOF, all in one bin' if info.is_single_tof_bin else 'non-TOF'})"


# labels that ``_details`` and the hover peeks share. Callers of ``ArraySource`` may use them in ``extra`` too
_FORMAT, _SCANNER = "format", "scanner"
_DATA_FORMATS = {
    DataFormat.NUMPY_ARRAY: f"numpy {NUMPY_ARRAY} (treated as segment 0)",
    DataFormat.NUMPY_SEGMENTS: f"numpy {NUMPY_ARCHIVE}",
    DataFormat.NUMPY_STIR_LAYOUT: f"numpy {NUMPY_ARCHIVE} (STIR ProjData.as_array layout)",
    DataFormat.DEMO: "synthetic",
}


def _details(info: ProjDataInfo) -> dict[str, str]:
    """What is known about the data besides its size, by label. Each label is there once: an ``extra`` of the caller
    takes the place of what the source says, but not of a warning that the values shown are not those of the data."""
    details: dict[str, str] = {}
    if info.scanner:
        details[_SCANNER] = info.scanner
    if info.timing_resolution is not None:
        details["timing resolution (ps)"] = str(info.timing_resolution)
    if info.tof_mash_factor_known:
        details["TOF mashing factor"] = str(info.tof_mash_factor)
    if info.data_format is not None:
        details[_FORMAT] = _DATA_FORMATS[info.data_format]
    if info.data_format is DataFormat.DEMO:
        details["note"] = "3 hot spots, Gaussian TOF kernel"
    details.update(info.extra)
    if info.found.rounded_counts:
        details["rounded"] = f"some counts above {_EXACT_PIXEL:,.0f}"
    if info.masked_bins:
        details["masked"] = f"{info.masked_bins:,} {'bin' if info.masked_bins == 1 else 'bins'}, shown as NaN"
    return details


def file_names(paths: Sequence[str]) -> tuple[str, ...]:
    """A short name for each of ``paths``, which are all different: the file's name and, where several have the same
    one, as many of the folders above it as it takes to tell them apart."""
    parts = [Path(path).parts for path in paths]

    def name(index: int) -> str:
        own = parts[index]
        others = parts[:index] + parts[index + 1 :]
        for count in range(1, len(own)):
            if all(own[-count:] != other[-count:] for other in others):
                return str(Path(*own[-count:]))
        return paths[index]

    return tuple(name(index) for index in range(len(paths)))


def warning_lines(info: ProjDataInfo) -> tuple[str, ...]:
    """STIR's first warnings as list items, one line each, however long."""
    texts = (warning.removeprefix("Interfile warning: ").expandtabs() for warning in info.warnings[:_MAX_WARNINGS])
    return tuple(f"- {' '.join(text.splitlines())}" for text in texts if text.strip())


def describe_dataset(info: ProjDataInfo) -> str:
    lines = [f"Source:      {info.path or info.name}"]
    lines += [f"{k}: {v}" for k, v in _details(info).items()]
    lines += [
        f"Segments:    {info.num_segments}  ({info.min_segment} .. {info.max_segment})",
        f"Views:       {info.num_views}  ({info.min_view} .. {info.max_view})",
        f"Tangential:  {info.num_tangential}  ({info.min_tangential} .. {info.max_tangential})",
        "Axial:       " + ", ".join(f"seg {s}: {info.num_axial(s)}" for s in info.segments),
        f"TOF bins:    {_tof_bins(info)}",
        f"Total bins:  {info.total_bins:,}  (~{info.total_bins * 4 / 1e6:.1f} MB as float32)",
    ]
    if data_set := describe_data_set(info.header):
        lines.append(f"Data set:    {data_set}  (only the first is read)")
    if wrong_values := describe_wrong_values(info.header):
        lines.append(f"Warning:     {wrong_values}")
    if size := describe_size_difference(info.header):
        lines.append(f"Data file:   {size}")
    elif info.header is not None and info.header.size_difference is None:
        lines.append("Data file:   size not checked against the header")
    if info.stir is not None and (stir := describe_stir(info.stir)):
        lines.append(f"STIR:        {stir}")
    if info.stir is not None:
        lines += [f"             not used: {' '.join(why.split())}" for why in info.stir.not_used]
    if info.warnings:
        lines += ["", "STIR's warnings:"]
    lines += warning_lines(info)
    if len(info.warnings) > _MAX_WARNINGS:
        lines.append(f"- and {len(info.warnings) - _MAX_WARNINGS} more, in the log")
    return "\n".join(lines)


def describe_stir(stir: StirInUse) -> str:
    """Version and folder of the STIR that read the data, as far as they are known."""
    version = "" if stir.version is None else ".".join(str(n) for n in stir.version)
    return ", ".join(part for part in (version, f"from {stir.folder}" if stir.folder else "") if part)


_GEOMETRY_NOTES = {
    GeometryNote.MISSING: "No scanner geometry in this data",
    GeometryNote.UNREADABLE: "The scanner geometry in this data could not be read",
    GeometryNote.NOT_CYLINDRICAL: "The 3D view supports cylindrical scanners only",
}


def describe_geometry_note(note: GeometryNote) -> str:
    """Shown in place of the 3D scanner view."""
    return _GEOMETRY_NOTES[note]


def describe_data_set(header: HeaderReport | None) -> str:
    """Which one of several data sets in the file is shown, such as "1 of 2"; empty when there is only one."""
    return f"1 of {header.data_sets:,}" if header is not None and header.data_sets > 1 else ""


def describe_wrong_values(header: HeaderReport | None) -> str:
    """Why values are wrong, for header lines that STIR does not follow; empty when there are none."""
    parts: list[str] = []
    if header is not None and header.skipped_offset:
        parts.append("The values are wrong: STIR skipped the data offset in the header.")
    if header is not None and header.scaling_factors:
        parts.append("Some values are wrong: STIR used one scaling factor for all of the data.")
    return " ".join(parts)


def describe_size_difference(header: HeaderReport | None) -> str:
    """How the data file's size differs from what the header says; empty when it does not or is unknown."""
    if header is None or not header.size_difference:
        return ""
    if header.size_difference >= 1:
        return f"{1 + header.size_difference:.1f} times as long as the header says"
    percent = 100 * abs(header.size_difference)
    amount = f"{percent:.1f}%" if percent >= 0.1 else "less than 0.1%"
    return f"{amount} {'shorter' if header.size_difference < 0 else 'longer'} than the header says"


def needs_attention(header: HeaderReport | None, misread: bool) -> bool:
    """Is it likely enough that the data is shown wrongly to interrupt the user?"""
    return misread or (
        header is not None
        and (bool(header.guesses) or bool(header.size_difference) or bool(describe_wrong_values(header)))
    )


def describe_header_check(header: HeaderReport | None, misread: bool) -> str:
    """All that the header check found, for the log; empty when there is nothing."""
    parts: list[str] = []
    if header is not None:
        for guess in header.guesses:
            why = f"has the value '{guess.found}', which STIR does not know" if guess.found else "is missing"
            parts.append(f"The header line '{guess.keyword}' {why}: STIR read the data as {guess.assumed}.")
        if header.skipped_offset:
            parts.append(
                f"The header line 'data offset in bytes' ({header.skipped_offset:,}) is not below '!type of data := "
                "PET', where STIR skips it: STIR read the data from the start of the file. Move the line below "
                f"'!type of data := PET', written as 'data offset in bytes[1] := {header.skipped_offset}'. If the "
                "data does start at the beginning of the file, the values are right: remove the line."
            )
        if header.scaling_factors:
            used, other = header.scaling_factors
            parts.append(
                "The header line 'image scaling factor[1]' has different values, such as "
                f"{used:.9g} and {other:.9g}. STIR uses only one factor for all of the data, so other parts have "
                "wrong values. Multiply the data by its factors, and then remove the line from the header."
            )
        if size := describe_size_difference(header):
            parts.append(
                f"The data file is {size}. Check the matrix sizes, the number of bytes per pixel and the data "
                "offset in the header, and that the data file is complete."
            )
    if misread:
        parts.append(
            "The values do not look like projection data: nearly all are far too large, far too small, or "
            "numbers that a wrong type gives. Check the number format and the byte order in the header."
        )
    return "\n".join(f"- {part}" for part in parts)


_FORMAT_BY_SUFFIX = {
    INTERFILE: "Interfile (read with STIR)",
    **{suffix: f"numpy {suffix}" for suffix in ARRAY_FILE_TYPES},
}


def describe_format(info: ProjDataInfo, path: str = "") -> str:
    """The data format: what the source says, else what the file name suggests, else what it is."""
    if said := _details(info).get(_FORMAT):
        return said
    suffix = Path(path).suffix.lower()
    if suffix in _FORMAT_BY_SUFFIX:
        return _FORMAT_BY_SUFFIX[suffix]
    return f"{suffix[1:]} file" if suffix else ("file" if path else "in-memory data")


def data_summary(info: ProjDataInfo | None, path: str = "") -> str:
    """The Data rail button's hover peek: where the data comes from and its format."""
    if info is None:
        return "No data loaded"
    return f"{path or info.name}\nFormat: {describe_format(info, path)}"


def dataset_summary(info: ProjDataInfo) -> str:
    """The Data set rail button's hover peek: scanner, dimensions and whether it has TOF."""
    axial = sorted({info.num_axial(s) for s in info.segments})
    axial_text = str(axial[0]) if len(axial) == 1 else f"{axial[0]}-{axial[-1]}"
    tof = f"yes, {info.num_tof_bins} bins" if info.is_tof else "yes, 1 bin" if info.is_single_tof_bin else "no"
    return "\n".join(
        [
            f"Scanner: {_details(info).get(_SCANNER) or 'not recorded'}",
            (
                f"Segments {info.num_segments}, views {info.num_views}, axial {axial_text}, "
                f"tangential {info.num_tangential}"
            ),
            f"TOF: {tof}",
        ]
    )


_SLICE_NAME = {
    SliceMode.SINOGRAM: "Sinogram",
    SliceMode.VIEWGRAM: "Viewgram",
    SliceMode.TANGENTIAL: "Tangential slice",
}


def slice_title(info: ProjDataInfo, sel: Selection) -> str:
    """The title over the image, e.g. ``Sinogram  segment 0, axial 3, TOF bin 2``."""
    fixed = sel.active_dimension
    title = f"{_SLICE_NAME[sel.slice_mode]}  segment {sel.segment}, {fixed} {sel.get(fixed)}"
    if not info.is_tof:
        return title
    if sel.tof_mode is TofMode.BIN:
        return f"{title}, TOF bin {sel.tof}"
    return f"{title}, {sel.tof_mode.name.lower()} over tof bins"


def describe_slice(title: str, image: SliceImage, stats: SliceStats) -> str:
    rows, cols = image.shape
    pixels_exact = max(abs(stats.minimum), abs(stats.maximum)) <= _EXACT_PIXEL
    total = format_count(stats.total, _EXACT_SUM if pixels_exact else _EXACT_PIXEL)
    lines = [
        f"Current slice  ({title})",
        f"shape:       {rows} x {cols}  ({image.row_axis} x {image.col_axis})",
        f"min / max:   {format_count(stats.minimum)} / {format_count(stats.maximum)}",
        f"mean / std:  {format_count(stats.mean)} / {format_count(stats.std)}",
        f"sum:         {total}",
        f"non-zero:    {100 * stats.nonzero_fraction:.1f} %",
    ]
    if stats.nonfinite:
        lines.append(f"not finite:  {stats.nonfinite} of {rows * cols}  (left out)")
    return "\n".join(lines)


_EXACT_PIXEL = 2.0**24  # float32, which the pixels are, holds every whole number up to here
_EXACT_SUM = 2.0**53  # and float64, which they are added up in, up to here


def format_count(value: float, exact_up_to: float = _EXACT_PIXEL) -> str:
    """``value`` with every digit if it is a whole number of at most ``exact_up_to``, else with 6 digits.
    Larger whole numbers may have been rounded already, so all their digits would look exact without being so."""
    return f"{value:.0f}" if value.is_integer() and abs(value) <= exact_up_to else f"{value:.6g}"


def format_pixel(image: SliceImage, row: int, col: int, value: float) -> str:
    idx = image.indices_at(row, col)
    return f"{image.row_axis} {idx[image.row_axis]}, {image.col_axis} {idx[image.col_axis]}:  {format_count(value)}"


def format_readout(
    info: ProjDataInfo, sel: Selection, image: SliceImage, row: int, col: int, value: float
) -> tuple[tuple[str, str], ...]:
    """(label, value) lines of the cursor readout: the bin under the cursor (segment, view, axial and
    tangential position, the TOF bin or reduction) and its value."""
    lor = {d: sel.get(d) for d in ("segment", "view", "axial", "tangential")}
    lor.update(image.indices_at(row, col))
    lines = [
        ("Segment", str(lor["segment"])),
        ("View", str(lor["view"])),
        ("Axial", str(lor["axial"])),
        ("Tangential", str(lor["tangential"])),
    ]
    if info.is_tof:
        lines.append(
            ("TOF bin", str(sel.tof))
            if sel.tof_mode is TofMode.BIN
            else ("TOF", f"{sel.tof_mode.name.capitalize()} of {info.num_tof_bins} bins")
        )
    lines.append(("Value", format_count(value)))
    return tuple(lines)


def format_profile_title(segment: int, view: int, axial: int, tangential: int, total: float) -> str:
    return f"segment {segment}, view {view}, axial {axial}, tangential {tangential}   (sum {format_count(total)})"


def _short(value: float) -> str:
    return "n/a" if value != value else f"{value:.4g}"


# The longest texts that ``format_metrics`` gives. Which one is the widest depends on the font, also from digit to
# digit. The pixels are float32, so an exponent has two digits.
LONGEST_METRICS = (
    "100.0 %",
    *(
        text
        for d in range(10)
        for text in (f"-{d}.{d}{d}{d}e+{d}{d}", f"-{d}.{d}{d}{d}e-{d}{d}", f"-0.000{d}{d}{d}{d}", f"{d}{d}.{d} %")
    ),
)


def format_metrics(stats: SliceStats) -> tuple[tuple[str, str], ...]:
    """(label, value) pairs for the metric tiles under the image."""
    return (
        ("Min", _short(stats.minimum)),
        ("Max", _short(stats.maximum)),
        ("Mean", _short(stats.mean)),
        ("Std", _short(stats.std)),
        ("Sum", _short(stats.total)),
        ("Non-zero", f"{100 * stats.nonzero_fraction:.1f} %"),
    )


_MODE_CHIP = {SliceMode.SINOGRAM: "Sinogram", SliceMode.VIEWGRAM: "Viewgram", SliceMode.TANGENTIAL: "Tangential"}


LOG_CHIP = "log(1 + x)"  # shown with the log display: the colour bar and the levels are not counts then


def context_chips(info: ProjDataInfo, sel: Selection) -> tuple[str, ...]:
    """Short labels naming what is on screen: mode, segment, fixed position, TOF state."""
    chips = [
        _MODE_CHIP[sel.slice_mode],
        f"segment {sel.segment}",
        f"{sel.active_dimension} {sel.get(sel.active_dimension)}",
    ]
    if info.is_tof:
        chips.append(f"TOF bin {sel.tof}" if sel.tof_mode is TofMode.BIN else f"TOF {sel.tof_mode.name.lower()}")
    return tuple(chips)


def nonfinite_chips(stats: SliceStats) -> tuple[str, ...]:
    """A chip with how many values the statistics leave out because they are NaN or infinite; none if there are none."""
    return (f"{stats.nonfinite} not finite",) if stats.nonfinite else ()


def level_caption(name: str, log_display: bool) -> str:
    """Caption of a level box (``name`` is Max or Min), with the unit when the levels are not counts."""
    return f"{name}, {LOG_CHIP}" if log_display else name


def level_not_a_number(name: str, text: str) -> str:
    """Why the text typed as a level (``name`` is Max or Min) was not used."""
    return f'Ignored {name} level "{text}": type a number, such as 1000, 2.5 or 1e-8'


def level_too_large(lo: float, hi: float, largest: float, log_display: bool) -> str:
    """Why a level range was not used. ``largest`` is the highest level in the displayed scale."""
    if log_display:
        return (
            f"Ignored level range {lo:g} .. {hi:g}: with the log display, levels are {LOG_CHIP}, at most {largest:.3g}"
        )
    return f"Ignored level range {lo:g} .. {hi:g}: levels must be within ±{largest:.2g}"


def format_level_lock(lo: float, hi: float, log_display: bool = False) -> str:
    """Chip shown while the colour levels are locked, e.g. ``Levels locked 0 – 3.86``. A limit that is
    negligible next to the other (a float32 denormal above zero, say) is shown as 0."""
    span = max(abs(lo), abs(hi))
    lo, hi = (0.0 if abs(v) < 1e-6 * span else v for v in (lo, hi))
    return f"Levels locked {lo:.4g} – {hi:.4g}" + ("  (log)" if log_display else "")


def level_chips(locked: tuple[float, float] | None, log_display: bool) -> tuple[str, ...]:
    """The chip about the colour levels: the limits if they are ``locked``, else only that the display is log."""
    if locked is not None:
        return (format_level_lock(*locked, log_display),)
    return (LOG_CHIP,) if log_display else ()


def format_number(value: float) -> str:
    """Compact text for an editable number: 6 significant digits, scientific notation when needed."""
    return f"{float(value):.6g}"


# 1,000 or -1,234,567.8. A group of thousands never starts with 0, so 0,125 is not one.
_WITH_THOUSANDS_SEPARATORS = re.compile(r"[+-]?[1-9]\d{0,2}(,\d{3})+(\.\d*)?")


def frozen_at_text(lor: dict[str, int]) -> str:
    """The status line for profiles frozen at ``lor``."""
    return "Profiles frozen at segment {segment}, view {view}, axial {axial}, tangential {tangential}".format(**lor)


def parse_number(text: str) -> float | None:
    """The finite float in ``text`` (``1e-8``, ``-3``, `` 2.5 ``), or None if it is not one.

    Commas that separate groups of three digits are thousands separators (``1,000`` is 1000). Any other single
    comma is a decimal comma (``1,5`` and ``0,125``), also in scientific notation (``1,234e-5``)."""
    try:
        text = text.strip()
        value = float(text.replace(",", "" if _WITH_THOUSANDS_SEPARATORS.fullmatch(text) else "."))
    # guardlint: ignore[exceptions/no-silent-fallback] None says that it is not a number, and the caller handles that
    except (ValueError, AttributeError):
        return None
    return value if math.isfinite(value) else None


_FILE_ADDRESS = re.compile(r"file:(?://(?P<host>[^/]*)|(?!//))(?P<path>/.*)", re.IGNORECASE | re.DOTALL)


def _path_of_address(text: str, windows: bool) -> str:
    """The path of a ``file:`` address, such as a file manager or browser copies. Any other text, and an address
    on another computer (which only Windows can open, as a network path), is returned as it is."""
    address = _FILE_ADDRESS.fullmatch(text)
    if address is None:
        return text
    host = unquote(address["host"] or "")
    remote = host.lower() not in ("", "localhost")
    if remote and not windows:
        return text
    path = unquote(address["path"], errors="surrogateescape")  # as Python writes file names that are not UTF-8
    if not windows:
        return path
    if remote:
        path = f"//{host}{path}"
    elif re.match(r"/[A-Za-z]:", path):
        path = path[1:]
    else:
        path = re.sub("^//+", "//", path)  # some programs write a network path with more slashes
    return path.replace("/", "\\")


def clean_path(text: str, windows: bool = os.name == "nt") -> str:
    """Normalise a typed or pasted path: strip whitespace and one pair of surrounding quotes, and turn a local
    ``file:`` address into its path."""
    text = (text or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        text = text[1:-1].strip()
    return _path_of_address(text, windows)
